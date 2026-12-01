"""Registered raw-upload invariants; synthetic archives and loopback only."""
import copy
import io
import threading
import unittest
from unittest.mock import patch

from test_dlive_show import show


class UploadAdmissionTests(unittest.TestCase):
    def setUp(self):
        import webui
        self.real_touch_session = webui._touch_current_user_session
        from test_dlive_webui import DLiveApiTests
        self.fixture = DLiveApiTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.web, self.cfg = self.fixture.webui, self.fixture.cfg
        self.client, self.headers = self.fixture.client, self.fixture.headers

    def clone_client(self):
        client = self.web.app.test_client()
        with self.client.session_transaction() as session:
            identity = dict(session)
        with client.session_transaction() as session:
            session.update(identity)
        return client

    def held_upload(self, action, *, seam='body', expected=200):
        import dlive_show
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        errors, results = [], {}
        uploader, competing = self.clone_client(), self.clone_client()
        blob = show()

        def hold():
            entered.set()
            if not release.wait(5):
                raise AssertionError('Upload seam timed out')

        class HeldBody(io.BytesIO):
            def read(self, *args):
                hold()
                return super().read(*args)

            def readinto(self, *args):
                hold()
                return super().readinto(*args)

        parse = dlive_show.parse_show

        def held_parse(data):
            hold()
            return parse(data)

        def upload():
            try:
                results['upload'] = uploader.post('/api/digico/setup/show-layout', headers=self.headers,
                    content_type='application/gzip', environ_overrides={
                        'wsgi.input': HeldBody(blob) if seam == 'body' else io.BytesIO(blob),
                        'CONTENT_LENGTH': str(len(blob))})
            except BaseException as exc:
                errors.append(exc)

        def compete():
            try:
                action(competing)
            except BaseException as exc:
                errors.append(exc)
            finally:
                finished.set()

        upload_thread, action_thread = threading.Thread(target=upload), threading.Thread(target=compete)
        with patch.object(dlive_show, 'parse_show', side_effect=held_parse if seam == 'parse' else parse):
            upload_thread.start()
            try:
                self.assertTrue(entered.wait(2), 'Actual registered POST did not reach seam')
                action_thread.start()
                self.assertTrue(finished.wait(.8), 'Unfinished upload blocked competing operation')
            finally:
                release.set()
                upload_thread.join(6)
                if action_thread.ident is not None:
                    action_thread.join(6)
        self.assertFalse(upload_thread.is_alive())
        self.assertFalse(action_thread.is_alive())
        self.assertFalse(errors, errors)
        self.assertEqual(results['upload'].status_code, expected, results['upload'].get_json())

    def test_held_body_and_parse_keep_cached_reads_and_ordinary_controls_responsive(self):
        def action(client):
            self.assertEqual(client.get('/api/digico/aux/2002/state').status_code, 200)
            response = client.post('/api/digico/aux/2002/channel/1/level', headers=self.headers,
                                   json={'value': -12, 'final': True})
            self.assertEqual(response.status_code, 200, response.get_json())
        for seam in ('body', 'parse'):
            with self.subTest(seam=seam):
                self.held_upload(action, seam=seam)

    def test_unrelated_generic_save_composes_without_cancelling_upload(self):
        def action(client):
            response = client.post('/api/config', headers=self.headers,
                json={'upload_concurrent_note': 'retain this edit', 'dlive_ip': 'ignored.invalid',
                      'dlive_show_layout': {'forged': True}})
            self.assertEqual(response.status_code, 200, response.get_json())
        self.held_upload(action)
        self.assertEqual(self.cfg['upload_concurrent_note'], 'retain this edit')
        self.assertNotEqual(self.cfg['dlive_ip'], 'ignored.invalid')
        self.assertIn('mixConfigHex', self.cfg['dlive_show_layout'])

    def test_unrelated_inactive_digico_setup_composes_without_cancelling_upload(self):
        def action(client):
            response = client.post('/api/digico/setup', headers=self.headers, json={'digico_ip': '127.0.0.9'})
            self.assertEqual(response.status_code, 200, response.get_json())
        self.held_upload(action)
        self.assertEqual(self.cfg['digico_ip'], '127.0.0.9')
        self.assertIsNotNone(self.cfg['dlive_show_layout'])

    def test_relevant_accepted_equal_and_aba_setup_writers_supersede_admission(self):
        from personal_mixes import DEFAULTS
        original = copy.deepcopy(self.cfg)
        changes = {'dlive_ip': 'localhost', 'dlive_port': self.fixture.desk.port + 1,
                   'dlive_pan_port': 51322, 'dlive_midi_channel': 2,
                   'personal_mix_provider': 'digico', 'dlive_enabled': False,
                   'dlive_pan_enabled': True,
                   'dlive_auxes': [dict(original['dlive_auxes'][0], label='new label')],
                   'dlive_channels': [dict(original['dlive_channels'][0], label='new input')]}
        for key, alternate in changes.items():
            for mode in ('equal', 'aba', 'changed'):
                with self.subTest(key=key, mode=mode):
                    self.cfg.clear()
                    self.cfg.update(copy.deepcopy(original))
                    def action(client):
                        values = [original.get(key, DEFAULTS.get(key))] if mode == 'equal' else [alternate]
                        if mode == 'aba':
                            values.append(original.get(key, DEFAULTS.get(key)))
                        for value in values:
                            response = client.post('/api/digico/setup', headers=self.headers, json={key: value})
                            self.assertEqual(response.status_code, 200, response.get_json())
                    self.held_upload(action, expected=409)
                    self.assertIsNone(self.cfg.get('dlive_show_layout'))

    def test_competing_profile_import_and_revoke_supersede_admission(self):
        for method in ('POST', 'DELETE'):
            with self.subTest(method=method):
                def action(client):
                    response = client.open('/api/v1/digico/setup/show-layout', method=method,
                        headers=self.headers, content_type='application/gzip', data=show(names=('Other', 'Name', 'Bank')) if method == 'POST' else None)
                    self.assertEqual(response.status_code, 200, response.get_json())
                self.held_upload(action, expected=409)
                if method == 'POST':
                    self.assertEqual(self.cfg['dlive_show_layout']['names'], ['Other', 'Name', 'Bank'])
                else:
                    self.assertIsNone(self.cfg['dlive_show_layout'])

    def test_config_restore_supersedes_upload_and_cannot_create_profile_authority(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target, archive = root / 'config.json', root / 'restore.zip'
            target.write_text(json.dumps(self.cfg))
            with patch.object(self.web, '_APP_ROOT', root), patch.object(self.web.utils, 'CONFIG_FILE', str(target)), patch.object(self.web, '_clear_imported_config_caches'):
                payload, _ = self.web._create_config_transport_zip(['config'], reason='test')
                archive.write_bytes(payload)
                def action(client):
                    self.web._apply_config_transport_import(archive, ['config'])
                self.held_upload(action, expected=409)
                restored = json.loads(target.read_text())
            self.assertIsNone(restored['dlive_show_layout'])
            self.assertFalse(restored['dlive_enabled'])

    def test_permission_revoked_mid_upload_denies_fresh_commit(self):
        self.web._set_group_pages(2, ['page:digico_mixer', 'page:config'])
        self.fixture.login(2)
        def action(client):
            self.web._set_group_pages(2, ['page:digico_mixer'])
        self.held_upload(action, expected=403)
        self.assertIsNone(self.cfg.get('dlive_show_layout'))

    def test_raw_aliases_reject_before_form_or_file_parsing(self):
        from flask import Request
        for path in ('/api/digico/setup/show-layout', '/api/v1/digico/setup/show-layout'):
            for headers, expected in (({}, 403), (dict(self.headers, Origin='https://bad.invalid'), 403), (self.headers, 415)):
                with self.subTest(path=path, expected=expected), patch.object(Request, '_load_form_data') as form:
                    response = self.client.post(path, headers=headers, data={'_csrf': 'ignore-csrf', 'file': (io.BytesIO(b'x'), 'show.gz')})
                    self.assertEqual(response.status_code, expected, response.get_json())
                    form.assert_not_called()

    def test_valid_gzip_unknown_length_fragmentation_truncation_and_stream_bound(self):
        import random
        limit = 16 * 1024 * 1024
        valid = show()
        oversized = show(extra=(('Show/Noise.dat', random.Random(0).randbytes(limit)),))
        self.assertGreater(len(oversized), limit)
        class Fragmented(io.BytesIO):
            def read(self, size=-1):
                return super().read(min(size, 37))
        for path in ('/api/digico/setup/show-layout', '/api/v1/digico/setup/show-layout'):
            for data, stream_type, expected in ((valid, io.BytesIO, 200), (valid, Fragmented, 200),
                                                 (valid[:-1], io.BytesIO, 400), (oversized, io.BytesIO, 413)):
                stream = stream_type(data)
                with self.subTest(path=path, size=len(data), fragmented=stream_type is Fragmented):
                    response = self.client.post(path, headers=self.headers, content_type='application/gzip',
                        environ_overrides={'wsgi.input': stream, 'CONTENT_LENGTH': '', 'wsgi.input_terminated': True})
                    self.assertEqual(response.status_code, expected, response.get_json())
                    self.assertLessEqual(stream.tell(), limit + 1)
            # Complete gzip bytes are insufficient if HTTP framing is truncated.
            response = self.client.post(path, headers=self.headers, content_type='application/gzip',
                environ_overrides={'wsgi.input': io.BytesIO(valid), 'CONTENT_LENGTH': str(len(valid) + 1)})
            self.assertEqual(response.status_code, 400)

    def test_equal_profile_roundtrip_also_supersedes_upload(self):
        response = self.client.post('/api/digico/setup/show-layout', headers=self.headers,
                                    content_type='application/gzip', data=show())
        self.assertEqual(response.status_code, 200, response.get_json())
        layout = copy.deepcopy(self.cfg['dlive_show_layout'])
        def action(client):
            response = client.post('/api/digico/setup', headers=self.headers, json={'dlive_show_layout': layout})
            self.assertEqual(response.status_code, 200, response.get_json())
        self.held_upload(action, expected=409)
        self.assertEqual(self.cfg['dlive_show_layout'], layout)

    def test_session_and_current_auth_configuration_are_rechecked_at_commit(self):
        self.web._set_group_pages(2, ['page:digico_mixer', 'page:config'])
        self.fixture.login(2)
        def revoke_session(client):
            conn = self.web._db()
            try:
                conn.execute('UPDATE users SET session_version=session_version+1 WHERE id=2')
                conn.commit()
            finally:
                conn.close()
        conn = self.web._db()
        try:
            conn.execute('INSERT INTO user_sessions(id,user_id,created_at,last_seen_at,session_version) VALUES (?,?,?,?,?)',
                         ('fixture-2', 2, self.web._now_str(), self.web._now_str(), 0))
            conn.commit()
        finally:
            conn.close()
        with patch.object(self.web, '_touch_current_user_session', side_effect=self.real_touch_session):
            self.held_upload(revoke_session, expected=403)
        self.assertIsNone(self.cfg.get('dlive_show_layout'))
        self.fixture.login(2)
        def disable_auth(client):
            self.cfg['auth_enabled'] = False
        self.held_upload(disable_auth, expected=403)
        self.assertIsNone(self.cfg.get('dlive_show_layout'))
