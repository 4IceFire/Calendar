"""Real loopback HTTP sender receipts; synthetic requests only."""
from contextlib import closing
import hashlib
import hmac
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from help_requests import HelpStore


class NotificationTests(unittest.TestCase):
    def test_partial_failure_retry_does_not_replay_acknowledged_destination(self):
        import help_notifications
        receipts = []
        fail = {'telegram': True}
        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                raw = self.rfile.read(int(self.headers['Content-Length']))
                stamp = self.headers['X-Webhook-Timestamp']
                expected = hmac.new(b'fixture-secret', stamp.encode() + b'.' + raw, hashlib.sha256).hexdigest()
                assert hmac.compare_digest(expected, self.headers['X-Webhook-Signature-V2'])
                assert abs(time.time() - int(stamp)) < 300
                body = json.loads(raw)
                target = self.path.rsplit('-', 1)[-1]
                receipts.append((target, body, self.headers['X-Request-ID']))
                status = 502 if fail.get(target) else 200
                self.send_response(status); self.send_header('Content-Type', 'application/json'); self.end_headers()
                self.wfile.write(json.dumps({'status': 'error' if status == 502 else 'delivered', 'delivery_id': self.headers['X-Request-ID']}).encode())
        server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            with tempfile.TemporaryDirectory() as root:
                store = HelpStore(Path(root) / 'help.db')
                store.submit(2, '@everyone', 'a' * 32, 'problem', 'token=SECRET', 'password=SECRET')
                options = {'base_url': f'http://127.0.0.1:{server.server_port}', 'secrets': {'discord': 'fixture-secret', 'telegram': 'fixture-secret'}}
                help_notifications.drain_once(store, **options)
                states = {d['destination']: d['state'] for d in store.list_requests()[0]['deliveries']}
                self.assertEqual(states, {'discord': 'delivered', 'telegram': 'failed'})
                fail['telegram'] = False
                with closing(store.connect()) as conn, conn: conn.execute('UPDATE deliveries SET next_attempt=0')
                help_notifications.drain_once(store, **options)
                self.assertEqual([r[0] for r in receipts], ['discord', 'telegram', 'telegram'])
                self.assertEqual(receipts[1][2], receipts[2][2])
                self.assertNotIn('SECRET', json.dumps(receipts))
                self.assertNotIn('@everyone', json.dumps(receipts))
                self.assertTrue(all(d['state'] == 'delivered' for d in store.list_requests()[0]['deliveries']))
        finally:
            server.shutdown(); server.server_close(); thread.join(2)


    def test_nonreceipt_duplicate_and_worker_crash_remain_uncertain(self):
        import help_notifications
        from unittest.mock import patch
        import io
        class Response(io.BytesIO):
            status = 200
        item = {'id': 'a' * 32, 'category': 'access'}
        for status in ('duplicate', 'accepted'):
            response = Response(json.dumps({'status': status, 'delivery_id': 'delivery'}).encode())
            with patch('urllib.request.OpenerDirector.open', return_value=response):
                state, _ = help_notifications.send('http://127.0.0.1:1', 'fixture-secret', 'discord', 'delivery', item)
                self.assertEqual(state, 'uncertain')
        with tempfile.TemporaryDirectory() as root:
            store = HelpStore(Path(root) / 'help.db')
            store.submit(2, 'operator', 'a' * 32, 'access', 'A', 'B')
            with closing(store.connect()) as conn, conn:
                conn.execute("UPDATE deliveries SET state='sending',next_attempt=0")
            self.assertEqual(help_notifications.drain_once(store, base_url='', secrets={}), 0)
            self.assertTrue(all(d['state'] == 'uncertain' for d in store.list_requests()[0]['deliveries']))

    def test_fragmented_receipt_is_read_completely_before_acknowledging(self):
        import help_notifications
        receipts = []
        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, format, *args): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                receipts.append(body['delivery_id'])
                raw = json.dumps({'status': 'delivered', 'delivery_id': body['delivery_id']}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw[:12]); self.wfile.flush()
                time.sleep(0.15)  # Ordinary packet fragmentation, well inside all deadlines.
                self.wfile.write(raw[12:]); self.wfile.flush()
        server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            state, _ = help_notifications.bounded_send(
                f'http://127.0.0.1:{server.server_port}', 'fixture-secret', 'discord',
                'fragmented-delivery', {'id': 'a' * 32, 'category': 'problem'})
            self.assertEqual(state, 'delivered')
            self.assertEqual(receipts, ['fragmented-delivery'])
        finally:
            server.shutdown(); server.server_close(); thread.join(2)


    def test_drip_fed_receipt_still_obeys_real_process_deadline(self):
        import help_notifications
        stop = threading.Event()
        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, format, *args): pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.send_header('Content-Length', '10000')
                self.end_headers()
                try:
                    while not stop.is_set():
                        self.wfile.write(b' '); self.wfile.flush()
                        stop.wait(0.1)  # Keeps each socket read alive beyond the process deadline.
                except (BrokenPipeError, ConnectionResetError):
                    pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            started = time.monotonic()
            state, _ = help_notifications.bounded_send(
                f'http://127.0.0.1:{server.server_port}', 'fixture-secret', 'discord',
                'drip-delivery', {'id': 'a' * 32, 'category': 'problem'})
            self.assertEqual(state, 'uncertain')
            self.assertLess(time.monotonic() - started, 12)
        finally:
            stop.set(); server.shutdown(); server.server_close(); thread.join(2)

    def test_dns_or_tls_cannot_exceed_absolute_worker_deadline(self):
        import help_notifications
        import subprocess
        from unittest.mock import patch
        with patch('subprocess.run', side_effect=subprocess.TimeoutExpired(['synthetic'], 8)):
            state, message = help_notifications.bounded_send('https://receiver.invalid', 'secret', 'discord', 'delivery', {'id': 'a'*32, 'category': 'problem'})
            self.assertEqual(state, 'uncertain')
            self.assertNotIn('secret', message)


if __name__ == '__main__': unittest.main()
