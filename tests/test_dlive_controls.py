"""Desk strip controls: independent wire fixtures, loopback only."""
import socket
import threading
import time
import unittest
from test_dlive import config, wait_for


class StripDesk:
    def __init__(self):
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen()
        self.listener.settimeout(.1)
        self.port = self.listener.getsockname()[1]
        self.stop = threading.Event()
        self.connections = []
        self.messages = []
        self.writes = []
        self.values = {}
        self.respond = True
        self.accept_writes = True
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self.connections.append(conn)
            conn.settimeout(.1)
            pending = b''
            try:
                while not self.stop.is_set():
                    try:
                        data = conn.recv(4096)
                    except socket.timeout:
                        continue
                    if not data:
                        break
                    pending += data
                    while pending:
                        if pending[0] == 0xf0:
                            end = pending.find(b'\xf7')
                            if end < 0:
                                break
                            size = end + 1
                        else:
                            size = 9 if pending[0] & 0xf0 == 0xb0 else 6
                        if len(pending) < size:
                            break
                        msg, pending = pending[:size], pending[size:]
                        self.messages.append(msg)
                        reply = b''
                        if msg[0] == 0xf0:
                            body = msg[8:-1]
                            if len(body) == 3 and body[1] == 1:
                                reply = msg[:8] + bytes([body[0], 2, body[2]]) + b'Fake\xf7'
                            elif len(body) == 5 and body[1:4] == b'\x05\x0b\x17':
                                value = self.values.get((body[0], body[4], 'level'), 107)
                                reply = bytes([0xb0 | body[0], 99, body[4], 98, 23, 6, value])
                            elif len(body) == 4 and body[1:3] == b'\x05\x09':
                                value = self.values.get((body[0], body[3], 'mute'), 63)
                                reply = bytes([0x90 | body[0], body[3], value, body[3], 0])
                        else:
                            self.writes.append(msg)
                            if self.accept_writes:
                                field = 'level' if msg[0] & 0xf0 == 0xb0 else 'mute'
                                self.values[(msg[0] & 15, msg[2] if field == 'level' else msg[1], field)] = msg[8] if field == 'level' else msg[2]
                        if reply and self.respond:
                            conn.sendall(reply[:2])
                            conn.sendall(reply[2:])
            except OSError:
                pass
            finally:
                conn.close()

    def disconnect(self):
        for conn in self.connections:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self):
        self.stop.set()
        self.disconnect()
        self.listener.close()
        self.thread.join(2)


class StripControlTests(unittest.TestCase):
    def setUp(self):
        from dlive import DLiveMixerClient
        self.desk = StripDesk()
        self.addCleanup(self.desk.close)
        self.mixer = DLiveMixerClient(config(self.desk.port))
        self.addCleanup(self.mixer.close)
        self.mixer.start()
        wait_for(lambda: self.mixer.status()['connected'])

    def test_input_fader_uses_nrpn_not_send_and_never_optimistic_state(self):
        self.desk.respond = False
        self.mixer.set_strip_level('input', 1, -12)
        wait_for(lambda: bool(self.desk.writes))
        self.assertEqual(self.desk.writes, [bytes.fromhex('b3 63 00 b3 62 17 b3 06 53')])
        state = self.mixer.strip_state('input', 1)
        self.assertIsNone(state['level'])
        self.desk.respond = True
        wait_for(lambda: self.mixer.strip_state('input', 1)['level'] is not None)
        self.assertAlmostEqual(self.mixer.strip_state('input', 1)['level'], 83 * 64 / 127 - 54)

    def test_literal_target_boundaries_and_fader_endpoints(self):
        for kind, number, status, note in [('input', 128, 0xb3, 127),
                ('mono_aux', 62, 0xb5, 61), ('stereo_aux', 31, 0xb5, 94),
                ('main', 6, 0xb7, 53), ('dca', 24, 0xb7, 77)]:
            for db, wire in [(-150, 0), (10, 127), (0, 107)]:
                self.mixer.set_strip_level(kind, number, db)
                expected = bytes([status, 99, note, status, 98, 23, status, 6, wire])
                wait_for(lambda: expected in self.desk.writes)
        for kind, number, db in [('input', 0, 0), ('input', 129, 0), ('main', 7, 0),
                ('stereo_aux', 32, 0), ('dca', True, 0), ('send', 1, 0),
                ('input', 1, True), ('input', 1, float('nan')), ('input', 1, float('inf')),
                ('input', 1, '0'), ('input', 1, -151), ('input', 1, 11)]:
            with self.assertRaises(ValueError):
                self.mixer.set_strip_level(kind, number, db)

    def test_mute_unknown_stale_fragmented_and_disconnect_no_replay(self):
        with self.assertRaisesRegex(ValueError, 'Fresh'):
            self.mixer.set_strip_mute('dca', 24, 'toggle')
        wait_for(lambda: self.mixer.strip_state('dca', 24)['mute'] is False)
        self.mixer.set_strip_mute('dca', 24, 'toggle')
        wait_for(lambda: bytes.fromhex('97 4d 7f 97 4d 00') in self.desk.writes)
        wait_for(lambda: self.mixer.strip_state('dca', 24)['mute'] is True)
        self.desk.respond = False
        self.mixer.stale_after = .1
        time.sleep(.12)
        self.assertIsNone(self.mixer.strip_state('dca', 24)['mute'])
        before = len(self.desk.writes)
        with self.assertRaises((ValueError, ConnectionError)):
            self.mixer.set_strip_mute('dca', 24, 'toggle')
        self.desk.disconnect()
        wait_for(lambda: not self.mixer.status()['connected'])
        self.desk.respond = True
        self.mixer.stale_after = 2
        wait_for(lambda: self.mixer.status()['connected'])
        self.assertEqual(len(self.desk.writes), before)

    def test_personal_master_and_strip_writes_invalidate_shared_observation(self):
        wait_for(lambda: self.mixer.strip_state('stereo_aux', 2)['mute'] is False)
        wait_for(lambda: self.mixer.aux_state(2002)['master']['mute'] is False)
        self.desk.respond = False
        self.mixer.set_strip_mute('stereo_aux', 2, True)
        self.assertIsNone(self.mixer.aux_state(2002)['master']['mute'])
        self.desk.respond = True
        wait_for(lambda: self.mixer.strip_state('stereo_aux', 2)['mute'] is True)
        self.desk.respond = False
        self.mixer.set_master_mute(2002, True)
        self.assertIsNone(self.mixer.strip_state('stereo_aux', 2)['mute'])
        with self.assertRaises(ValueError):
            self.mixer.set_strip_mute('stereo_aux', 2, 'toggle')

    def test_uncertain_send_invalidates_mute_and_is_never_queued(self):
        wait_for(lambda: self.mixer.strip_state('input', 1)['mute'] is False)
        class Broken:
            def sendall(self, data):
                raise OSError('uncertain')
        with self.mixer.lock:
            real = self.mixer.sock
            self.mixer.sock = Broken()
            try:
                with self.assertRaises(OSError):
                    self.mixer.set_strip_mute('input', 1, 'toggle')
                self.assertIsNone(self.mixer.strip_state('input', 1)['mute'])
            finally:
                self.mixer.sock = real
        self.assertEqual(self.desk.writes, [])


class StripApiTests(unittest.TestCase):
    def setUp(self):
        from test_dlive_webui import DLiveApiTests
        fixture = DLiveApiTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.web = fixture.webui
        self.client = fixture.client

    def token(self, scopes, constraints=None):
        import api_security
        token = api_security.create_service_token(self.web._AUTH_DB_PATH, name='Strip fixture',
                                                  scopes=scopes, constraints=constraints)
        return {'Authorization': 'Bearer ' + token['token']}

    def test_dedicated_scope_not_personal_mix_or_browser_and_real_wire(self):
        path = '/api/v1/dlive/strips/input/1'
        anon = self.web.app.test_client()
        self.assertEqual(anon.post(path + '/level', json={'value': -12}).status_code, 401)
        for uid in (1, 2):
            self.fixture.login(uid)
            self.assertEqual(self.client.post(path + '/level', headers=self.fixture.headers,
                                             json={'value': -12}).status_code, 403)
        self.client = anon
        for scope in ('digico', 'read'):
            self.assertEqual(anon.get(path + '/state', headers=self.token([scope])).status_code, 403)
        headers = self.token(['dlive_control'])
        # Swap only fake desk, retaining real process-wide provider factory.
        self.fixture.desk.close()
        desk = StripDesk()
        self.addCleanup(desk.close)
        self.fixture.cfg['dlive_port'] = desk.port
        self.assertEqual(anon.get(path + '/state', headers=headers).status_code, 200)
        wait_for(lambda: anon.get(path + '/state', headers=headers).get_json()['mute'] is False)
        response = anon.post(path + '/level', headers=headers, json={'value': -12})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertFalse(response.get_json()['confirmed'])
        wait_for(lambda: bytes.fromhex('b3 63 00 b3 62 17 b3 06 53') in desk.writes)
        self.assertEqual(anon.post(path + '/mute', headers=headers, json={'value': 'toggle'}).status_code, 200)
        wait_for(lambda: bytes.fromhex('93 00 7f 93 00 00') in desk.writes)
        narrow = self.token(['dlive_control'], {'allowed_paths': ['GET /api/dlive/strips/input/1/state']})
        self.assertEqual(anon.get(path + '/state', headers=narrow).status_code, 200)
        self.assertEqual(anon.get('/api/v1/dlive/strips/input/2/state', headers=narrow).status_code, 403)
        self.assertEqual(anon.post(path + '/level', headers=narrow, json={'value': 0}).status_code, 403)
        self.assertFalse(self.web._execute_scheduler_internal_action({
            'path': '/api/dlive/strips/input/1/mute', 'method': 'POST', 'json': {'value': True}}))
        self.assertTrue(any(c.kwargs.get('action') == 'dlive.strip.level' for c in self.web.log_event.call_args_list))

    def test_huge_finite_integer_is_rejected_without_transport(self):
        path = '/api/dlive/strips/input/1/level'
        anon = self.web.app.test_client()
        response = anon.post(path, headers=self.token(['dlive_control']), json={'value': 10 ** 400})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.fixture.desk.messages)

    def test_payload_validation_provider_and_auth_disabled_fail_closed(self):
        path = '/api/dlive/strips/input/1/level'
        anon = self.web.app.test_client()
        headers = self.token(['dlive_control'])
        for body in ({'value': True}, {'value': '0'}, {'value': None}, {'value': 11},
                     {'value': -151}, {'value': float('nan')}, [], {'value': 0, 'actor': 'Admin'}):
            self.assertEqual(anon.post(path, headers=headers, json=body).status_code, 400, body)
        self.fixture.cfg['personal_mix_provider'] = 'digico'
        self.assertEqual(anon.post(path, headers=headers, json={'value': 0}).status_code, 409)
        self.fixture.cfg['auth_enabled'] = False
        self.assertEqual(anon.post(path, headers=headers, json={'value': 0}).status_code, 403)
        self.assertFalse(self.fixture.desk.messages)
