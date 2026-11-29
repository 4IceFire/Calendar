"""TDeck-owned durable notify-only ingress; no agent entrypoint or chat composer.

Deploy separately on the privileged Billy side only after approval. Registry is a
private file binding each source key to its stable instance and display/link data.
The upstream Hermes routes MUST be deliver_only, no mirroring, fixed destinations.
"""
from contextlib import closing
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re
import socket
import sqlite3
import threading
import time

from help_notifications import ROUTES, bounded_send

TARGETS = {'discord': '1554430063393640518', 'telegram': '8620327513'}
FIELDS = {'event_type', 'installation_id', 'request_id', 'category', 'destination', 'delivery_id'}


class Relay:
    def __init__(self, path, registry, upstream):
        self.path, self.registry, self.upstream = str(path), registry, upstream
        keys = [source['secret'] for source in registry.values()]
        if not all(isinstance(key, str) and key for key in keys) or len(set(keys)) != len(keys):
            raise ValueError('Each installation must have its own source key.')
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
        with closing(self.connect()) as conn, conn:
            conn.execute('CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, state TEXT NOT NULL, target TEXT NOT NULL)')
            conn.execute("UPDATE receipts SET state='uncertain' WHERE state='sending'")

    def connect(self):
        return sqlite3.connect(self.path, timeout=3)

    def validate(self, body):
        if not isinstance(body, dict) or set(body) != FIELDS or not all(isinstance(v, str) for v in body.values()):
            raise ValueError('Invalid typed event')
        if body['event_type'] != 'tdeck.help.v1' or body['category'] not in ('problem', 'access', 'feature') or body['destination'] not in TARGETS:
            raise ValueError('Invalid event type or destination')
        if not all(re.fullmatch('[a-f0-9]{32}', body[key]) for key in ('installation_id', 'request_id')):
            raise ValueError('Invalid source/event identity')
        if body['delivery_id'] != body['installation_id'] + '.' + body['request_id'] + '-' + body['destination']:
            raise ValueError('Mismatched correlation identity')
        source = self.registry.get(body['installation_id'])
        if not source:
            raise ValueError('Unprovisioned source')
        return source

    def deliver(self, body):
        source = self.validate(body)
        fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        identity = body['delivery_id']
        with closing(self.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT fingerprint,state,target FROM receipts WHERE id=?', (identity,)).fetchone()
            if row:
                if row[0] != fingerprint or row[2] != TARGETS[body['destination']]:
                    raise ValueError('Identity payload conflict')
                return ('uncertain' if row[1] == 'sending' else row[1]), identity
            if conn.execute('SELECT COUNT(*) FROM receipts').fetchone()[0] >= 10000:
                raise ValueError('Receipt capacity reached; operator maintenance required')
            conn.execute("INSERT INTO receipts VALUES(?,?,'sending',?)", (identity, fingerprint, TARGETS[body['destination']]))
        # Labels/URL are provisioned server-side; browser/HTTP cannot impersonate
        # another campus or inject a link/mention through an event payload.
        def plain(text):
            return str(text).replace('@', '＠').replace('<', '‹').replace('>', '›').replace('\n', ' ').replace('\r', ' ')[:160]
        message = ('TDeck Help · ' + plain(source['campus']) + ' · ' + plain(source['instance_name']) +
                   ' · ' + plain(source['environment']) + '\n' + body['category'] + ' request ' + body['request_id'] +
                   '\nInstallation ' + body['installation_id'] + '\nPrivate Admin: ' + source['admin_url'])
        try:
            state, _ = self.upstream(body['destination'], identity, message)
            if state != 'delivered':
                state = 'uncertain'  # upstream 502 does not prove non-delivery
        except Exception:
            state = 'uncertain'
        with closing(self.connect()) as conn, conn:
            conn.execute('UPDATE receipts SET state=? WHERE id=?', (state, identity))
        return state, identity


def make_server(relay, port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # never log request bodies, auth or source registry

        def setup(self):
            super().setup()
            self.connection.settimeout(3)
            self.deadline = threading.Timer(12, self.expire)
            self.deadline.daemon = True
            self.deadline.start()

        def expire(self):
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        def finish(self):
            self.deadline.cancel()
            super().finish()

        def do_POST(self):
            try:
                length = int(self.headers.get('Content-Length', '-1'))
                if not 0 < length <= 2048 or self.headers.get('Transfer-Encoding'):
                    raise ValueError('Invalid length')
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ValueError('Incomplete body')
                body = json.loads(raw)
                source = relay.validate(body)
                stamp = self.headers.get('X-Webhook-Timestamp', '')
                if abs(time.time() - int(stamp)) > 300:
                    raise ValueError('Expired signature')
                expected = hmac.new(source['secret'].encode(), stamp.encode() + b'.' + raw, hashlib.sha256).hexdigest()
                if not source['secret'] or not hmac.compare_digest(expected, self.headers.get('X-Webhook-Signature-V2', '')):
                    raise ValueError('Signature mismatch')
                if self.path != '/webhooks/' + ROUTES[body['destination']] or self.headers.get('X-Request-ID') != body['delivery_id']:
                    raise ValueError('Source/route/identity mismatch')
                state, identity = relay.deliver(body)
                data = json.dumps({'status': state, 'delivery_id': identity}).encode()
                self.send_response(200 if state == 'delivered' else 503)
            except (ValueError, KeyError, TypeError, sqlite3.Error, OSError):
                data = b'{"status":"rejected"}'
                self.send_response(400)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    return HTTPServer(('127.0.0.1', port), Handler)


def verify_upstream_route(route, destination):
    if (not isinstance(route, dict) or route.get('deliver') != destination
            or route.get('deliver_only') is not True or route.get('mirror_to_session', False)
            or route.get('signature') != 'generic' or route.get('prompt') != '{message}'
            or route.get('deliver_extra') != {'chat_id': TARGETS[destination]}
            or route.get('profile') not in (None, '', 'default')
            or any(route.get(key) for key in ('script', 'filters', 'coalesce', 'cron_job', 'skills'))):
        raise ValueError('Upstream route is not the approved fixed notify-only target.')


def main():
    import argparse
    from pathlib import Path
    from help_email import validate
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', required=True)
    parser.add_argument('--database', required=True)
    parser.add_argument('--port', type=int, default=8645)
    parser.add_argument('--hermes-source', required=True, help='Read-only installed Hermes source, on the privileged delivery host')
    args = parser.parse_args()
    path = Path(args.registry)
    if os.name != 'nt' and path.stat().st_mode & 0o077:
        raise SystemExit('Registry must be private (0600).')
    registry = json.loads(path.read_text())
    for identity, source in registry.items():
        if not re.fullmatch('[a-f0-9]{32}', identity) or len(source['secret']) < 32:
            raise SystemExit('Invalid source key/identity.')
        # Reject unsafe links/labels even in privileged provisioning.
        validate(dict(source, recipient_group_id=1, sender='cns.media@calvarycc.global'))
        if not source['admin_url']:
            raise SystemExit('Private Admin URL must be provisioned.')
    import sys
    sys.path.insert(0, str(Path(args.hermes_source).resolve()))
    from gateway.config import load_gateway_config, Platform
    from gateway.platforms.webhook import WebhookAdapter
    def upstream(destination, delivery_id, message):
        config = load_gateway_config().platforms.get(Platform.WEBHOOK)
        if not config or not config.enabled:
            raise ValueError('Webhook platform not enabled; no send attempted.')
        adapter = WebhookAdapter(config)
        adapter._reload_dynamic_routes()  # read-only; never connects/starts gateway
        route = adapter._routes.get(ROUTES[destination])
        verify_upstream_route(route, destination)
        secret = route.get('secret') or adapter._global_secret
        return bounded_send('http://127.0.0.1:' + str(config.extra.get('port', 8644)),
            secret, destination, delivery_id, {'_relay_message': message})
    server = make_server(Relay(args.database, registry, upstream), args.port)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
