"""Synthetic notification configuration/API vertical regressions."""
import unittest
import test_help_api as help_fixture
webui = help_fixture.webui


class HelpEmailTests(unittest.TestCase):
    setUp = help_fixture.HelpApiTests.setUp
    execute = help_fixture.HelpApiTests.execute
    rows = help_fixture.HelpApiTests.rows
    sign_in = help_fixture.HelpApiTests.sign_in
    headers = help_fixture.HelpApiTests.headers
    submit = help_fixture.HelpApiTests.submit
    def test_admin_config_default_persistence_and_submit_snapshot(self):
        response = self.client.get('/api/config/help-notifications')
        self.assertEqual(response.status_code, 200)
        settings = response.json['settings']
        self.assertEqual(settings['recipient_group_id'], 1)
        self.assertEqual(settings['campus'], 'Unconfigured campus')
        self.assertEqual(response.json['email_status'], 'not_connected')
        self.assertTrue(response.json['recipient_issues'])
        before = self.rows('SELECT * FROM user_groups')
        body = {key: settings[key] for key in ('revision', 'recipient_group_id', 'campus', 'instance_name', 'environment', 'admin_url', 'sender')}
        body.update(campus='Synthetic campus', environment='Dev', admin_url='https://synthetic.tail.test/admin/help-requests')
        saved = self.client.put('/api/config/help-notifications', json=body, headers=self.headers())
        self.assertEqual(saved.status_code, 200, saved.json)
        self.assertEqual(self.client.put('/api/config/help-notifications', json=body, headers=self.headers()).status_code, 409)
        self.sign_in(2)
        self.assertEqual(self.submit().status_code, 201)
        self.sign_in(1)
        item = self.client.get('/api/admin/help-requests').json['requests'][0]
        self.assertEqual(item['source']['campus'], 'Synthetic campus')
        self.assertEqual(item['source']['installation_id'], settings['installation_id'])
        self.assertEqual({d['destination'] for d in item['deliveries']}, {'discord', 'telegram', 'email'})
        self.assertEqual(next(d for d in item['deliveries'] if d['destination'] == 'email')['state'], 'not_connected')
        self.assertEqual(self.rows('SELECT * FROM user_groups'), before)


    def test_config_ui_and_auth_import_are_admin_only(self):
        self.assertIn(b'help-notification-settings', self.client.get('/config').data)
        self.execute("INSERT INTO group_pages(group_id,page_key) VALUES(3,'page:config')")
        self.sign_in(3)
        self.assertNotIn(b'id="help-notification-settings"', self.client.get('/config').data)
        self.assertEqual(self.client.get('/api/config/help-notifications').status_code, 403)
        self.assertEqual(self.client.put('/api/config/help-notifications', json={}, headers=self.headers()).status_code, 403)
        response = self.client.post('/api/config/import/apply', json={'token':'synthetic', 'items':['auth_db']}, headers=self.headers())
        self.assertEqual(response.status_code, 403)

    def test_group_identity_rename_delete_and_missing_addresses(self):
        from help_email import settings, recipients, save_settings
        from help_requests import HelpStore
        store = HelpStore(webui._help_store_path())
        original = settings(store, webui._AUTH_DB_PATH)
        self.execute("UPDATE groups SET name='Renamed Admin' WHERE id=1")
        self.assertEqual(settings(store, webui._AUTH_DB_PATH)['recipient_group_id'], 1)
        self.execute("UPDATE users SET email='valid@example.test' WHERE id=1")
        self.assertEqual(recipients(webui._AUTH_DB_PATH, 1)[0], ['valid@example.test'])
        self.execute("UPDATE users SET email='broken' WHERE id=1")
        self.assertEqual(recipients(webui._AUTH_DB_PATH, 1)[0], [])
        body = {key: original[key] for key in ('revision','recipient_group_id','campus','instance_name','environment','admin_url','sender')}
        body['recipient_group_id'] = 2
        saved = save_settings(store, webui._AUTH_DB_PATH, body)
        self.execute('DELETE FROM groups WHERE id=2')
        self.assertEqual(settings(store, webui._AUTH_DB_PATH)['recipient_group_id'], 2)
        self.assertIn('missing', recipients(webui._AUTH_DB_PATH, 2)[1][0])
        self.assertEqual(saved['installation_id'], original['installation_id'])

    def test_routing_change_and_removed_members_never_readdress_old_mail(self):
        from help_email import capture_to_sink, settings, save_settings
        from help_requests import HelpStore
        from pathlib import Path
        self.execute("UPDATE users SET email='original@example.test' WHERE id=1")
        self.sign_in(2)
        self.assertEqual(self.submit().status_code, 201)
        store = HelpStore(webui._help_store_path())
        self.execute("UPDATE users SET email='replacement@example.test' WHERE id=1")
        sink = Path(self.temp.name) / 'sink'
        self.assertEqual(capture_to_sink(store, webui._AUTH_DB_PATH, sink), 0)
        value = settings(store, webui._AUTH_DB_PATH)
        body = {key: value[key] for key in ('revision','recipient_group_id','campus','instance_name','environment','admin_url','sender')}
        save_settings(store, webui._AUTH_DB_PATH, body)
        self.execute("UPDATE users SET email='original@example.test' WHERE id=1")
        self.assertEqual(capture_to_sink(store, webui._AUTH_DB_PATH, sink), 0)
        self.assertEqual(store.list_requests()[0]['deliveries'][1]['state'], 'routing_changed')

    def test_settings_deny_spoof_csrf_and_automation(self):
        response = self.client.get('/api/config/help-notifications').json
        body = {key: response['settings'][key] for key in ('revision','recipient_group_id','campus','instance_name','environment','admin_url','sender')}
        for key,value in (('installation_id','2'*32), ('recipient','attacker@example.test'), ('secret','nope')):
            self.assertEqual(self.client.put('/api/config/help-notifications',json=dict(body, **{key:value}), headers=self.headers()).status_code, 400)
        for headers in ({}, {**self.headers(),'Origin':'https://evil.invalid'}):
            self.assertEqual(self.client.put('/api/config/help-notifications',json=body,headers=headers).status_code, 403)
        self.assertEqual(self.client.put('/api/v1/config/help-notifications',json=body,headers=self.headers()).status_code, 200)
        from api_security import create_service_token
        token = create_service_token(webui._AUTH_DB_PATH, name='synthetic',scopes=['admin','read'])['token']
        self.assertEqual(self.client.get('/api/config/help-notifications',headers={'Authorization':'Bearer '+token}).status_code, 403)
        for key,value in (('campus','<@everyone>'),('admin_url','https://evil.invalid/admin/help-requests?token=x'),('admin_url','https://evil<@everyone>/admin/help-requests'),('admin_url','https://host.invalid:bad/admin/help-requests'),('sender','x\r\nBcc:evil@example.test')):
            if key == 'campus': continue  # labels are untrusted display data, escaped at delivery
            self.assertEqual(self.client.put('/api/config/help-notifications',json=dict(body, **{key:value}),headers=self.headers()).status_code, 400)

    def test_generic_save_and_config_restore_cannot_change_private_settings(self):
        from unittest.mock import patch
        from help_email import settings
        from help_requests import HelpStore
        import json, zipfile
        from pathlib import Path
        store = HelpStore(webui._help_store_path())
        original = settings(store, webui._AUTH_DB_PATH)
        self.execute("INSERT INTO group_pages(group_id,page_key) VALUES(3,'page:config')")
        self.sign_in(3)
        with patch.object(webui.utils,'save_config'), patch.object(webui.utils,'reload_config'), patch.object(webui,'_apply_logging_config'):
            result = self.client.post('/api/config',json={'recipient_group_id':3, 'help_notifications':{'admin_url':'https://evil.invalid'}},headers=self.headers())
            self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(settings(store,webui._AUTH_DB_PATH),original)
        root=Path(self.temp.name)
        archive=root/'config.zip'
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('manifest.json',json.dumps({'format':'tdeck-config-transport','version':1,'items':[{'id':'config','kind':'file','path':'config.json'}]}))
            z.writestr('payload/config.json',json.dumps({'recipient_group_id':3,'help_notifications':{'admin_url':'https://evil.invalid'}}))
        with patch.object(webui,'_APP_ROOT',root), patch.object(webui,'_clear_imported_config_caches'), patch.object(webui,'_create_pre_import_backup',return_value=None):
            webui._apply_config_transport_import(archive,['config'])
        self.assertEqual(settings(store,webui._AUTH_DB_PATH),original)

    def test_local_sink_rechecks_members_and_holds_old_routing(self):
        from help_email import capture_to_sink
        from help_requests import HelpStore
        from pathlib import Path
        self.execute("UPDATE users SET email='admin@example.test',full_name='Synthetic Admin' WHERE id=1")
        self.sign_in(2)
        self.assertEqual(self.submit().status_code, 201)
        store = HelpStore(webui._help_store_path())
        sink = Path(self.temp.name) / 'mail-sink'
        self.assertEqual(capture_to_sink(store, webui._AUTH_DB_PATH, sink), 1)
        self.assertEqual(len(list(sink.glob('*.eml'))), 1)
        message = next(sink.glob('*.eml')).read_text()
        self.assertIn('admin@example.test', message)
        self.assertIn('Please help', message)
        self.assertIn('operator', message)
        self.assertEqual(capture_to_sink(store, webui._AUTH_DB_PATH, sink), 0)
        self.sign_in(2)
        self.assertEqual(self.submit({'retry_key': 'b'*32, 'category': 'access', 'subject': 'S', 'description': 'PRIVATE'}).status_code, 201)
        self.execute('UPDATE users SET is_active=0 WHERE id=1')
        self.assertEqual(capture_to_sink(store, webui._AUTH_DB_PATH, sink), 0)
        self.assertEqual(len(list(sink.glob('*.eml'))), 1)


if __name__ == '__main__':
    unittest.main()
