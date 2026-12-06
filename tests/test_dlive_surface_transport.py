"""Portable stdlib-only tests of the ACTUAL production transport helper.

Windows/Linux: python -m unittest discover -s tests -p test_dlive_surface_transport.py -v
Requires only this file and dlive_surface_transport.py; no webui/config/data.
Every real socket is explicitly bound/connected to loopback with ephemeral ports.
"""
import socket
import threading
import time
import unittest
from unittest.mock import patch

import dlive_surface_transport as transport

PAYLOAD = bytes.fromhex('bb0000cb32')


class FakeSocket:
    def __init__(self, chunks=(), sent=5, shutdown_error=False):
        self.events = []
        self.chunks = iter(chunks)
        self.sent = sent
        self.shutdown_error = shutdown_error

    def send(self, data):
        self.events.append(('send', bytes(data)))
        return self.sent

    def shutdown(self, how):
        self.events.append(('shutdown', how))
        if self.shutdown_error:
            raise ConnectionResetError('synthetic shutdown reset')

    def settimeout(self, seconds):
        self.events.append(('timeout', seconds))

    def recv(self, size):
        self.events.append(('recv', size))
        item = next(self.chunks, b'')
        if isinstance(item, Exception):
            raise item
        return item[:size]


class SurfaceTransportTests(unittest.TestCase):
    def test_order_single_send_then_fin_then_drain_without_extra_write(self):
        sock = FakeSocket([b'unsolicited', b''])
        transport.send_once(sock, PAYLOAD)
        transport.finish_write(sock)
        self.assertEqual(sock.events[0], ('send', PAYLOAD))
        self.assertLess(next(i for i,e in enumerate(sock.events) if e[0]=='recv'), next(i for i,e in enumerate(sock.events) if e[0]=='shutdown'))
        self.assertEqual([event for event in sock.events if event[0] == 'send'], [('send', PAYLOAD)])
        self.assertEqual(sum(event[0] == 'recv' for event in sock.events), 2)

    def test_partial_send_and_exception_never_replay(self):
        for sent in (0, 1, 4):
            with self.subTest(sent=sent):
                sock = FakeSocket(sent=sent)
                with self.assertRaises(OSError):
                    transport.send_once(sock, PAYLOAD)
                self.assertEqual(sock.events, [('send', PAYLOAD)])
        sock = FakeSocket()
        with patch.object(sock, 'send', side_effect=BlockingIOError) as send:
            with self.assertRaises(BlockingIOError):
                transport.send_once(sock, PAYLOAD)
            send.assert_called_once_with(PAYLOAD)

    def test_cleanup_timeout_reset_and_shutdown_error_do_not_change_full_send(self):
        for error in (TimeoutError(), ConnectionResetError(), BlockingIOError()):
            sock = FakeSocket([error])
            transport.send_once(sock, PAYLOAD)
            transport.finish_write(sock)
            self.assertEqual(sum(event[0] == 'send' for event in sock.events), 1)
        sock = FakeSocket(shutdown_error=True)
        transport.send_once(sock, PAYLOAD)
        transport.finish_write(sock)
        shutdown_index = next(i for i,e in enumerate(sock.events) if e[0] == 'shutdown')
        self.assertFalse(any(e[0] == 'recv' for e in sock.events[shutdown_index + 1:]))
        self.assertEqual(sum(e[0] == 'send' for e in sock.events), 1)

    def test_saturated_receive_stops_at_byte_cap(self):
        sock = FakeSocket([b'x' * 4096] * 100)
        with patch.object(transport.time, 'monotonic', return_value=10.), patch.object(transport.time, 'sleep') as sleep:
            transport.finish_write(sock)
        reads = [size for kind, size in sock.events if kind == 'recv']
        self.assertEqual(sum(reads), transport.DRAIN_BYTE_LIMIT)
        self.assertEqual(len(reads), 16)
        self.assertFalse(any(kind == 'send' for kind, _ in sock.events))

    def test_continuous_receive_stops_at_separate_wall_deadline(self):
        sock = FakeSocket([b'x'] * 100)
        with patch.object(transport.time, 'monotonic', side_effect=[10., 10.05, 10.10, 13.01, 13.02, 13.18]):
            transport.finish_write(sock)
        self.assertEqual(sum(kind == 'recv' for kind, _ in sock.events), 2)
        self.assertTrue(all(0 < value <= 3. for kind, value in sock.events if kind == 'timeout'))

    def test_real_unsolicited_peer_gets_exact_command_and_eof(self):
        for mode in ('eof', 'silent', 'streaming'):
            with self.subTest(mode=mode):
                with socket.socket() as listener:
                    listener.bind(('127.0.0.1', 0))
                    listener.listen(1)
                    listener.settimeout(2)
                    ready = threading.Event()
                    observations = []
                    errors = []

                    def peer():
                        try:
                            with listener.accept()[0] as conn:
                                conn.settimeout(5)
                                conn.sendall(bytes.fromhex('bb6300bb6201bb0600') * 8)
                                ready.set()
                                time.sleep(.04)
                                wire = b''
                                while True:
                                    chunk = conn.recv(64)
                                    if not chunk:
                                        break
                                    wire += chunk
                                observations.append((wire, 'EOF'))
                                if mode == 'silent':
                                    time.sleep(.25)
                                elif mode == 'streaming':
                                    stop = time.monotonic() + .3
                                    while time.monotonic() < stop:
                                        try:
                                            conn.sendall(b'\xbb\x06\x00')
                                        except OSError:
                                            break
                                        time.sleep(.001)
                        except BaseException as exc:
                            errors.append(repr(exc))
                            ready.set()

                    thread = threading.Thread(target=peer)
                    thread.start()
                    try:
                        with socket.create_connection(listener.getsockname(), timeout=1) as client:
                            self.assertTrue(ready.wait(1))
                            client.setblocking(False)
                            started = time.monotonic()
                            transport.send_once(client, PAYLOAD)
                            transport.finish_write(client)
                            elapsed = time.monotonic() - started
                        self.assertLess(elapsed, 3.6)
                        self.assertGreaterEqual(elapsed, 2.9)
                    finally:
                        thread.join(3)
                    self.assertFalse(thread.is_alive())
                    self.assertEqual(errors, [])
                    self.assertEqual(observations, [(PAYLOAD, 'EOF')])


if __name__ == '__main__':
    unittest.main(verbosity=2)
