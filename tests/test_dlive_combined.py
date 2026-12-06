"""Combined console-strip and stereo AUX pan contract; real auth/loopback only."""
import unittest

from test_dlive import wait_for


class CombinedDLiveTests(unittest.TestCase):
    def setUp(self):
        from test_dlive_pan_webui import PanApiTests
        fixture = PanApiTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.web = fixture.web
        self.client = fixture.client
        self.fixture.ready()

    def token(self, scopes, paths):
        import api_security
        self.assertIn('dlive_control', api_security.SERVICE_TOKEN_SCOPES)
        record = api_security.create_service_token(
            self.web._AUTH_DB_PATH, name='Combined loopback fixture', scopes=scopes,
            constraints={'allowed_paths': paths})
        return {'Authorization': 'Bearer ' + record['token']}

    def test_scopes_and_path_constraints_do_not_cross_pan_and_console_strips(self):
        strip = '/api/v1/dlive/strips/stereo_aux/2'
        pan = '/api/v1/digico/aux/2002/channel/1/pan'
        anon = self.web.app.test_client()
        self.assertEqual(anon.get(strip + '/state').status_code, 401)
        strip_headers = self.token(['dlive_control'], [
            'GET /api/dlive/strips/stereo_aux/2/state',
            'POST /api/dlive/strips/stereo_aux/2/level'])
        pan_headers = self.token(['digico'], ['POST /api/digico/aux/2002/channel/1/pan'])
        self.assertEqual(anon.get(strip + '/state', headers=strip_headers).status_code, 200)
        for headers in (strip_headers,
                        self.token(['dlive_control'], ['POST /api/digico/aux/2002/channel/1/pan']),
                        self.token(['read'], ['POST /api/digico/aux/2002/channel/1/pan'])):
            self.assertEqual(anon.post(pan, headers=headers, json={'value': 0}).status_code, 403)
        # Allow the opposite family's exact paths so a path denial cannot hide a
        # scope regression. Check path-only denial separately with pan_headers.
        digico_on_strip = self.token(['digico'], [
            'GET /api/dlive/strips/stereo_aux/2/state',
            'POST /api/dlive/strips/stereo_aux/2/level'])
        for headers in (pan_headers, digico_on_strip):
            self.assertEqual(anon.get(strip + '/state', headers=headers).status_code, 403)
            self.assertEqual(anon.post(strip + '/level', headers=headers,
                                       json={'value': -12}).status_code, 403)
        self.assertEqual(anon.post(strip + '/mute', headers=strip_headers,
                                   json={'value': True}).status_code, 403)
        self.fixture.fixture.login(2)
        self.assertEqual(self.client.post(strip + '/level', headers=self.fixture.headers,
                                         json={'value': -12}).status_code, 403)
        self.assertEqual(self.fixture.pan.writes, [])
        self.assertFalse(any(m[:1] in (b'\xb5', b'\x95')
                             for m in self.fixture.fixture.desk.messages))

    def test_shared_midi_strip_and_personal_send_keep_independent_pan_feedback(self):
        import personal_mixes
        mixer = personal_mixes.get_client(self.fixture.cfg)
        transport = mixer.pan_transport
        anon = self.web.app.test_client()
        strip = '/api/v1/dlive/strips/stereo_aux/2'
        headers = self.token(['dlive_control'], [
            'GET /api/dlive/strips/stereo_aux/2/state',
            'POST /api/dlive/strips/stereo_aux/2/level',
            'POST /api/dlive/strips/stereo_aux/2/mute'])
        wait_for(lambda: anon.get(strip + '/state', headers=headers).get_json()['mute'] is False)
        state = self.client.get('/api/digico/aux/2002/state').get_json()
        self.assertTrue(state['capabilities']['pan'])
        self.assertFalse(state['capabilities']['sendOn'])
        before_pan = state['channels'][0]['pan']
        self.assertIsNotNone(state['channels'][0]['level'])
        for operation, value, raw in [
                ('level', -12, 'b5 63 41 b5 62 17 b5 06 53'),
                ('mute', True, '95 41 7f 95 41 00')]:
            response = anon.post(strip + '/' + operation, headers=headers, json={'value': value})
            self.assertEqual(response.status_code, 200, response.get_json())
            self.assertFalse(response.get_json()['confirmed'])
            wait_for(lambda: bytes.fromhex(raw) in self.fixture.fixture.desk.messages)
        self.assertEqual(self.fixture.pan.writes, [])
        self.assertIs(personal_mixes.get_client(self.fixture.cfg), mixer)
        self.assertIs(mixer.pan_transport, transport)
        self.assertEqual(self.client.get('/api/digico/aux/2002/state').get_json()['channels'][0]['pan'], before_pan)
        # A console mute never becomes per-send mute; pan retains its independent proof.
        rejected = self.client.post('/api/digico/aux/2002/channel/1/on',
                                    headers=self.fixture.headers, json={'value': True})
        self.assertEqual(rejected.status_code, 400)
        result = self.fixture.post(value=1)
        self.assertEqual(result.status_code, 200, result.get_json())
        self.assertTrue(result.get_json()['confirmed'])
        self.assertEqual(len(self.fixture.pan.writes), 1)
        result = self.client.post('/api/digico/aux/2002/channel/1/level',
                                  headers=self.fixture.headers, json={'value': -12, 'final': True})
        self.assertEqual(result.status_code, 200, result.get_json())
        wait_for(lambda: any(m.startswith(bytes.fromhex('f0 00 00 1a 50 10 01 00 03 0d'))
                             for m in self.fixture.fixture.desk.messages))
        # Losing MIDI invalidates both strip values and AH-Net commissioning.
        with mixer.lock:
            sock = mixer.sock
            mixer.sock = None
            transport.midi_changed()
            self.assertIsNone(mixer.strip_state('stereo_aux', 2)['mute'])
            self.assertFalse(transport.state(2002, 1)['panAvailable'])
            mixer.sock = sock
        changed = dict(self.fixture.cfg, dlive_pan_enabled=False)
        replacement = personal_mixes.get_client(changed)
        self.assertIsNot(replacement, mixer)
        self.assertFalse(replacement.capabilities['pan'])
        self.assertIsNone(replacement.strip_state('stereo_aux', 2)['mute'])
        with self.assertRaises(ConnectionError):
            mixer.set_strip_level('stereo_aux', 2, 0)
        with self.assertRaises(ValueError):
            mixer.set_pan(2002, 1, 0)
        self.assertEqual(len(self.fixture.pan.writes), 1)
