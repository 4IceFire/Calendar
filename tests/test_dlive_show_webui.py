"""Dedicated layout authority uses real auth and isolated configuration."""
import copy
import unittest
from test_dlive_show import show


class ShowApiTests(unittest.TestCase):
    def setUp(self):
        from test_dlive_webui import DLiveApiTests
        fixture = DLiveApiTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.cfg, self.web = fixture.cfg, fixture.webui
        self.client, self.headers = fixture.client, fixture.headers

    def upload(self, blob=None, headers=None):
        return self.client.post('/api/digico/setup/show-layout', data=show() if blob is None else blob,
            content_type='application/gzip', headers=self.headers if headers is None else headers)

    def test_import_requires_config_browser_csrf_origin_and_rejects_malformed_bytes(self):
        import api_security
        self.assertEqual(self.upload(headers={}).status_code, 403)
        self.assertEqual(self.upload(headers=dict(self.headers, Origin='https://bad.invalid')).status_code, 403)
        self.assertEqual(self.upload(blob=b'bad gzip').status_code, 400)
        self.fixture.login(2)
        self.assertEqual(self.upload().status_code, 403)
        record = api_security.create_service_token(self.web._AUTH_DB_PATH, name='not layout authority', scopes=['digico'])
        self.client = self.web.app.test_client()
        self.assertEqual(self.upload(headers={'Authorization': 'Bearer '+record['token']}).status_code, 403)
        self.assertNotIn('dlive_show_layout', self.cfg)

    def test_binding_change_revokes_and_config_zip_never_restores_layout_authority(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        self.assertEqual(self.upload().status_code, 200)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root/'config.json'
            target.write_text(json.dumps(self.cfg))
            archive = root/'import.zip'
            with patch.object(self.web, '_APP_ROOT', root), patch.object(self.web.utils, 'CONFIG_FILE', str(target)), patch.object(self.web, '_clear_imported_config_caches'):
                payload, _ = self.web._create_config_transport_zip(['config'], reason='test')
                archive.write_bytes(payload)
                self.web._apply_config_transport_import(archive, ['config'])
                restored = json.loads(target.read_text())
            self.assertFalse(restored['dlive_enabled'])
            self.assertIsNone(restored['dlive_show_layout'])
        self.assertEqual(self.client.post('/api/digico/setup', headers=self.headers,
            json={'dlive_midi_channel': 5}).status_code, 200)
        self.assertIsNone(self.cfg['dlive_show_layout'])
        self.assertEqual(self.cfg['dlive_auxes'][0]['pan_bus_slot'], 2)

    def test_import_preserves_unrelated_config_and_presentation_exactly(self):
        original = copy.deepcopy(self.cfg)
        original['dlive_channels'][0]['custom_future_field'] = 'retain me'
        original['dlive_channels'][0]['label'] = '  Existing label  '
        self.cfg.clear()
        self.cfg.update(copy.deepcopy(original))
        self.assertEqual(self.upload().status_code, 200)
        actual = copy.deepcopy(self.cfg)
        actual.pop('dlive_show_layout')
        actual['dlive_auxes'][0].pop('pan_bus_slot')
        self.assertEqual(actual, original)

    def test_authorized_import_clear_are_non_actuating_and_setup_cannot_forge_authority(self):
        self.assertEqual(self.upload().status_code, 200)
        layout = copy.deepcopy(self.cfg['dlive_show_layout'])
        self.assertEqual(self.cfg['dlive_auxes'][0]['pan_bus_slot'], 2)
        forged = dict(layout, names=['Forged', 'Target', 'Upper'])
        response = self.client.post('/api/digico/setup', headers=self.headers, json={'dlive_show_layout': forged})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.cfg['dlive_show_layout'], layout)
        self.assertEqual(self.client.post('/api/digico/setup', headers=self.headers,
                         json={'dlive_show_layout': layout}).status_code, 200)
        self.assertEqual(self.client.post('/api/config', headers=self.headers,
                         json={'dlive_show_layout': forged}).status_code, 200)
        self.assertEqual(self.cfg['dlive_show_layout'], layout)
        response = self.client.delete('/api/digico/setup/show-layout', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.cfg['dlive_show_layout'])
        self.assertEqual(self.cfg['dlive_auxes'][0]['pan_bus_slot'], 2)
        self.assertFalse(any(m.startswith(bytes.fromhex('f00001')) for m in self.fixture.desk.messages))
