"""Real auth + real MIDI/AH-Net loopback sockets. No devices or live config."""
import copy
import json
import unittest
from unittest.mock import patch
from test_dlive import wait_for


class PanApiTests(unittest.TestCase):
    def setUp(self):
        from test_dlive_webui import DLiveApiTests
        from pan_desk import PanDesk
        fixture = DLiveApiTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.cfg, self.web = fixture.cfg, fixture.webui
        self.client, self.headers = fixture.client, fixture.headers
        self.pan = PanDesk()
        self.addCleanup(self.pan.close)
        self.cfg.update(dlive_pan_enabled=True, dlive_pan_port=self.pan.port)
        self.cfg['dlive_auxes'][0]['pan_bus_slot'] = 32
        self.cfg['dlive_auxes'].append(dict(channel=1001, bus=1, stereo=False, enabled=True))
        self.cfg['dlive_channels'].append(dict(channel=2, enabled=True))
        fixture.desk.levels = {1: 47, 2: 87}

    def ready(self):
        wait_for(lambda: self.client.get('/api/digico/aux/2002/state').get_json()['channels'][0]['panAvailable'], 5)

    def post(self, aux=2002, channel=1, headers=None, value=0):
        return self.client.post(f'/api/digico/aux/{aux}/channel/{channel}/pan',
                                headers=self.headers if headers is None else headers, json=dict(value=value, final=True))

    def test_per_aux_authorization_csrf_and_origin_deny_before_any_wire_write(self):
        self.fixture.login(2)
        self.ready()
        self.web._set_group_digico_allowed_auxes(2, ['1001'])
        self.assertEqual(self.post().status_code, 403)
        self.web._set_group_digico_allowed_auxes(2, ['2002'])
        self.assertEqual(self.post(headers={}).status_code, 403)
        self.assertEqual(self.post(headers=dict(self.headers, Origin='https://attacker.invalid')).status_code, 403)
        self.assertEqual(self.post(aux=1001).status_code, 403)
        self.assertEqual(self.post(aux=2003).status_code, 403)
        self.assertEqual(self.post(channel=128).status_code, 404)
        self.assertEqual(self.pan.writes, [])

    def test_pending_no_feedback_pan_does_not_block_cached_mix_reads(self):
        import threading
        import time
        self.ready()
        writer = self.web.app.test_client()
        with self.client.session_transaction() as session:
            saved = dict(session)
        with writer.session_transaction() as session:
            session.update(saved)
        self.pan.accept_writes = False
        responses = []
        thread = threading.Thread(target=lambda: responses.append(writer.post(
            '/api/digico/aux/2002/channel/1/pan', headers=self.headers, json=dict(value=0, final=True))))
        thread.start()
        try:
            wait_for(lambda: len(self.pan.writes) == 1)
            start = time.monotonic()
            read = self.client.get('/api/digico/aux/2002/state')
            elapsed = time.monotonic() - start
            self.assertEqual(read.status_code, 200, read.get_json())
            self.assertLess(elapsed, .35, 'Cached read blocked on unconfirmed pan feedback')
            self.assertTrue(read.get_json()['channels'][0]['panPending'])
        finally:
            thread.join(3)
        self.assertEqual(responses[0].status_code, 503)
        self.assertEqual(len(self.pan.writes), 1)

    def test_switch_after_actual_dispatch_cancels_wait_without_retarget_or_replay(self):
        import threading
        import time
        import personal_mixes
        self.ready()
        old = personal_mixes.get_client(self.cfg)
        writer = self.web.app.test_client()
        with self.client.session_transaction() as session:
            saved = dict(session)
        with writer.session_transaction() as session:
            session.update(saved)
        self.pan.accept_writes = False
        responses = []
        thread = threading.Thread(target=lambda: responses.append(writer.post(
            '/api/digico/aux/2002/channel/1/pan', headers=self.headers, json=dict(value=0))))
        thread.start()
        try:
            wait_for(lambda: len(self.pan.writes) == 1)
            start = time.monotonic()
            switched = self.client.post('/api/digico/setup', headers=self.headers,
                json=dict(personal_mix_provider='digico', digico_enabled=False))
            elapsed = time.monotonic() - start
            self.assertEqual(switched.status_code, 200, switched.get_json())
            self.assertLess(elapsed, .35, 'Provider switch blocked on feedback wait')
        finally:
            thread.join(3)
        self.assertEqual(responses[0].status_code, 503)
        self.assertFalse(old.pan_transport.thread.is_alive())
        with self.assertRaises(ValueError):
            old.set_pan(2002, 1, 0)
        restored = self.client.post('/api/digico/setup', headers=self.headers,
                                   json=dict(personal_mix_provider='dlive'))
        self.assertEqual(restored.status_code, 200, restored.get_json())
        self.ready()
        self.assertEqual(len(self.pan.writes), 1)
        self.assertEqual(self.client.get('/api/digico/aux/2002/state').get_json()['channels'][0]['pan'], .5)

    def test_provider_snapshot_stays_locked_until_actual_f0_dispatch_not_queue_acceptance(self):
        import threading
        import personal_mixes
        self.ready()
        old = personal_mixes.get_client(self.cfg)
        writer, admin = self.web.app.test_client(), self.web.app.test_client()
        with self.client.session_transaction() as session:
            saved = dict(session)
        for client in (writer, admin):
            with client.session_transaction() as session:
                session.update(saved)
        reached, release, attempted, completed = (threading.Event() for _ in range(4))
        original = old.pan_transport._send
        responses, switches, errors = [], [], []
        def held_send(raw):
            if raw[:1] == b'\xf0':
                reached.set()
                if not release.wait(3):
                    raise AssertionError('F0 dispatch barrier was not released')
            return original(raw)
        def write():
            try:
                responses.append(writer.post('/api/digico/aux/2002/channel/1/pan',
                    headers=self.headers, json=dict(value=0)))
            except BaseException as exc:
                errors.append(exc)
        def switch():
            attempted.set()
            try:
                switches.append(admin.post('/api/digico/setup', headers=self.headers,
                    json=dict(personal_mix_provider='digico', digico_enabled=False)))
            except BaseException as exc:
                errors.append(exc)
            finally:
                completed.set()
        a, b = threading.Thread(target=write), threading.Thread(target=switch)
        with patch.object(old.pan_transport, '_send', side_effect=held_send):
            a.start()
            try:
                self.assertTrue(reached.wait(3))
                b.start()
                self.assertTrue(attempted.wait(1))
                self.assertFalse(completed.wait(.2), 'Provider switched before actual F0 dispatch')
                self.assertEqual(self.pan.writes, [])
            finally:
                release.set()
                a.join(3)
                if b.ident is not None:
                    b.join(3)
        self.assertFalse(errors, errors)
        self.assertEqual(switches[0].status_code, 200, switches[0].get_json())
        self.assertIn(responses[0].status_code, (200, 503))
        self.assertEqual(len(self.pan.writes), 1)
        self.assertTrue(old.stop.is_set())

    def test_unverified_identity_refusal_is_audited_without_wire_write(self):
        self.fixture.login(2)
        self.ready()
        self.pan.ambiguous = True
        wait_for(lambda: not self.client.get('/api/digico/aux/2002/state').get_json()['channels'][0]['panAvailable'])
        self.web.log_event.reset_mock()
        response = self.post()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.pan.writes, [])
        self.assertTrue(any(c.kwargs.get('status') == 'failure' for c in self.web.log_event.call_args_list))

    def test_confirmed_pan_and_unconfirmed_follow_lock_are_audited(self):
        self.fixture.login(2)
        self.ready()
        self.web.log_event.reset_mock()
        response = self.post(value=1)
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertTrue(response.get_json()['confirmed'])
        self.assertEqual(response.get_json()['value'], 1)
        self.assertTrue(any(c.kwargs.get('status') == 'success' for c in self.web.log_event.call_args_list))
        self.web.log_event.reset_mock()
        self.pan.accept_writes = False
        response = self.post(value=0)
        self.assertEqual(response.status_code, 503, response.get_json())
        self.assertIn('unconfirmed', response.get_json()['error'])
        self.assertTrue(any(c.kwargs.get('status') == 'failure' for c in self.web.log_event.call_args_list))
        self.assertFalse(any(c.kwargs.get('status') == 'success' for c in self.web.log_event.call_args_list))
        self.assertEqual(len(self.pan.writes), 2)
        self.assertEqual(self.client.get('/api/digico/aux/2002/state').get_json()['channels'][0]['pan'], 1)

    def test_token_paths_v1_mono_and_nonfinite_payloads(self):
        import api_security
        self.ready()
        self.assertEqual(self.post(aux=1001).status_code, 400)
        for value in (True, None, {}, [], 'NaN', 'Infinity', -1, 1.1):
            self.assertEqual(self.post(value=value).status_code, 400, value)
        record = api_security.create_service_token(self.web._AUTH_DB_PATH, name='Only AUX3', scopes=['digico'],
            constraints={'allowed_paths': ['POST /api/digico/aux/2003/channel/1/pan']})
        self.client = self.web.app.test_client()
        headers = {'Authorization': 'Bearer ' + record['token']}
        self.assertEqual(self.post(headers=headers).status_code, 403)
        self.assertEqual(self.pan.writes, [])
        record = api_security.create_service_token(self.web._AUTH_DB_PATH, name='Pan', scopes=['digico'],
            constraints={'allowed_paths': ['POST /api/digico/aux/2002/channel/1/pan']})
        headers = {'Authorization': 'Bearer ' + record['token']}
        self.web.log_event.reset_mock()
        response = self.client.post('/api/v1/digico/aux/2002/channel/1/pan', headers=headers, json=dict(value=0))
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertTrue(response.get_json()['confirmed'])
        self.assertTrue(any(c.kwargs.get('status') == 'success' for c in self.web.log_event.call_args_list))
        self.assertEqual(len(self.pan.writes), 1)

    def test_setup_generic_save_and_import_preserve_mapping_and_grants(self):
        import tempfile
        from pathlib import Path
        before_grants = self.web._group_settings_snapshot(2)['digico_allowed_auxes']
        response = self.client.post('/api/digico/setup', headers=self.headers,
                                    json={'dlive_auxes': self.cfg['dlive_auxes'], 'dlive_pan_enabled': True})
        self.assertEqual(response.status_code, 200, response.get_json())
        saved = self.client.get('/api/digico/setup').get_json()['config']
        self.assertEqual(saved['dlive_auxes'][0]['pan_bus_slot'], 32)
        response = self.client.post('/api/config', headers=self.headers, json=dict(dlive_pan_enabled=False, dlive_pan_port=1))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.cfg['dlive_pan_enabled'])
        self.assertEqual(self.cfg['dlive_pan_port'], self.pan.port)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'config.json'
            target.write_text(json.dumps(self.cfg))
            archive = root / 'import.zip'
            with patch.object(self.web, '_APP_ROOT', root), patch.object(self.web.utils, 'CONFIG_FILE', str(target)), patch.object(self.web, '_clear_imported_config_caches'):
                payload, _ = self.web._create_config_transport_zip(['config'], reason='test')
                archive.write_bytes(payload)
                self.web._apply_config_transport_import(archive, ['config'])
                restored = json.loads(target.read_text())
            self.assertEqual(restored['dlive_auxes'][0]['pan_bus_slot'], 32)
            self.assertFalse(restored['dlive_enabled'])
        self.assertEqual(self.web._group_settings_snapshot(2)['digico_allowed_auxes'], before_grants)
        self.assertEqual(self.pan.writes, [])

    def test_actual_factory_replacement_closes_both_transports_and_old_reference_cannot_write(self):
        import personal_mixes
        self.ready()
        old = personal_mixes.get_client(self.cfg)
        changed = copy.deepcopy(self.cfg)
        changed['dlive_auxes'][0]['pan_bus_slot'] = 34
        replacement = personal_mixes.get_client(changed)
        self.assertIsNot(replacement, old)
        self.assertFalse(old.pan_transport.thread.is_alive())
        self.assertFalse(old.thread.is_alive())
        with self.assertRaises(ValueError):
            old.set_pan(2002, 1, 0)
        self.assertFalse(replacement.aux_state(2002)['channels'][0]['panAvailable'])
        changed['personal_mix_provider'] = 'digico'
        changed['digico_enabled'] = False
        personal_mixes.get_client(changed)
        self.assertFalse(replacement.pan_transport.thread.is_alive())
        self.assertFalse(replacement.thread.is_alive())
        self.assertEqual(self.pan.writes, [])
