"""Real Flask/session Help security, private synthetic database."""
import os
import socket
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

# webui initializes its file-relative auth DB on import. Never touch checkout data.
_cold = tempfile.TemporaryDirectory(prefix='tdeck-help-import-', dir=os.environ.get('TMPDIR'))
_connect = sqlite3.connect
_project = Path(__file__).resolve().parents[1]
def _isolated_connect(path, *args, **kwargs):
    if str(path) == str(_project / 'auth.db'):
        path = Path(_cold.name) / 'auth.db'
    return _connect(path, *args, **kwargs)

with patch.object(sqlite3, 'connect', side_effect=_isolated_connect), patch.object(threading.Thread, 'start'), patch.object(socket.socket, 'connect', side_effect=AssertionError('Network blocked')):
    import test_user_impersonation as auth_fixture
webui = auth_fixture.webui
_real_log_event = webui.log_event


class HelpApiTests(unittest.TestCase):
    execute = auth_fixture.ViewAsUserTests.execute
    rows = auth_fixture.ViewAsUserTests.rows
    sign_in = auth_fixture.ViewAsUserTests.sign_in
    headers = auth_fixture.ViewAsUserTests.headers

    def setUp(self):
        auth_fixture.ViewAsUserTests.setUp(self)
        self.stack.enter_context(patch.object(webui, '_help_store_path', return_value=Path(self.temp.name) / 'help.db', create=True))
        self.log = self.stack.enter_context(patch.object(webui, 'log_event'))

    def submit(self, data=None, headers=None):
        return self.client.post('/api/help/requests', json=data or {
            'retry_key': 'a' * 32, 'category': 'problem', 'subject': 'Sound', 'description': 'Please help'},
            headers=self.headers() if headers is None else headers)

    def test_submit_without_page_grants_and_admin_private_triage(self):
        self.execute('DELETE FROM group_pages WHERE group_id=2')
        self.sign_in(2)
        self.assertEqual(self.client.get('/help').status_code, 200)
        result = self.submit()
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json, {'ok': True})
        self.assertEqual(self.submit().status_code, 200)
        self.sign_in(1)
        items = self.client.get('/api/admin/help-requests').json['requests']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['actor_id'], 2)
        self.assertEqual(items[0]['actor_name'], 'operator')
        response = self.client.patch('/api/admin/help-requests/' + items[0]['id'],
            json={'status': 'in_progress', 'revision': items[0]['revision']}, headers=self.headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/api/admin/help-requests').json['requests'][0]['status'], 'in_progress')
        self.assertTrue(any(c.args[0] == 'help.triage' for c in self.log.call_args_list))


    def test_security_denials_and_no_history_or_privilege_grants(self):
        before = self.rows('SELECT * FROM group_pages')
        self.sign_in(2)
        for path in ('/api/help/requests', '/api/help/requests/abc', '/api/v1/help/requests', '/api/admin/help-requests', '/admin/help-requests'):
            self.assertNotEqual(self.client.get(path).status_code, 200, path)
        for method in ('post', 'put', 'patch', 'delete'):
            response = getattr(self.client, method)('/api/admin/help-requests/abc', json={'status': 'resolved', 'revision': 1}, headers=self.headers())
            self.assertNotIn(response.status_code, (200, 201), method)
        for headers in ({}, {'Origin': 'http://localhost'}, {**self.headers(), 'Origin': 'https://evil.invalid'}):
            self.assertEqual(self.submit(headers=headers).status_code, 403)
        data = {'retry_key': 'a' * 32, 'category': 'access', 'subject': 'Admin please', 'description': 'Please'}
        for field, value in (('actor_id', 1), ('recipient', 'attacker'), ('is_admin', True)):
            self.assertEqual(self.submit({**data, field: value}).status_code, 400)
        self.assertEqual(self.submit(data).status_code, 201)
        self.assertEqual(self.rows('SELECT * FROM group_pages'), before)
        self.sign_in(3)  # page:admin is not protected Admin membership
        self.assertEqual(self.client.get('/api/admin/help-requests').status_code, 403)
        self.assertEqual(self.client.get('/admin/help-requests').status_code, 403)
        self.client = webui.app.test_client()
        self.assertEqual(self.submit(headers={}).status_code, 401)
        self.assertNotEqual(self.client.get('/help').status_code, 200)
        self.cfg['auth_enabled'] = False
        self.assertEqual(self.submit(headers={}).status_code, 403)
        self.assertEqual(self.client.get('/api/admin/help-requests').status_code, 403)

    def test_size_storage_failure_stale_revision_and_automation(self):
        self.sign_in(2)
        self.assertEqual(self.submit({'retry_key': 'a' * 32, 'category': 'problem', 'subject': 'S', 'description': 'x' * 40000}).status_code, 413)
        with patch.object(webui, '_help_store_path', return_value=Path(self.temp.name) / 'missing' / 'help.db'):
            self.assertEqual(self.submit().status_code, 503)
        self.assertEqual(self.submit().status_code, 201)
        self.sign_in(1)
        item = self.client.get('/api/admin/help-requests').json['requests'][0]
        path = '/api/admin/help-requests/' + item['id']
        data = {'status': 'resolved', 'revision': 1}
        self.assertEqual(self.client.patch(path, json=data, headers=self.headers()).status_code, 200)
        self.assertEqual(self.client.patch(path, json=data, headers=self.headers()).status_code, 409)
        self.assertEqual(self.client.patch(path, json={'status': 'new'}, headers=self.headers()).status_code, 400)
        from api_security import create_service_token
        token = create_service_token(webui._AUTH_DB_PATH, name='fixture', scopes=['admin', 'read'])
        plaintext = token['token']
        for path in ('/api/help/requests', '/api/admin/help-requests'):
            self.assertEqual(self.client.get(path, headers={'Authorization': 'Bearer ' + plaintext}).status_code, 403)
            self.assertFalse(webui._api_policy(path, 'POST')['service_tokens'])
            with webui.app.test_request_context(path, method='POST'):
                webui.g._tdeck_scheduler_principal = {'type': 'scheduler'}
                self.assertEqual(webui.app.full_dispatch_request().status_code, 403)


    def test_admin_can_page_older_intake_and_real_audit_attributes_actor(self):
        from help_requests import HelpStore
        from contextlib import closing
        store = HelpStore(webui._help_store_path())
        with closing(store.connect()) as conn, conn:
            conn.executemany('INSERT INTO requests(id,actor_id,actor_name,retry_key,category,subject,description,created_at) VALUES(?,?,?,?,?,?,?,?)',
                [(f'{i:032x}', i + 1000, 'synthetic', 'a'*32, 'problem', 'A', 'B', f'2026-{i:04}') for i in range(101)])
        self.assertEqual(len(self.client.get('/api/admin/help-requests?offset=100').json['requests']), 1)
        self.assertEqual(self.client.get('/api/admin/help-requests?offset=-1').status_code, 400)
        self.log.side_effect = _real_log_event
        self.sign_in(2)
        self.assertEqual(self.submit().status_code, 201)
        self.sign_in(1)
        item = self.client.get('/api/admin/help-requests').json['requests'][0]
        self.assertEqual(self.client.patch('/api/admin/help-requests/' + item['id'], json={'status': 'resolved', 'revision': 1}, headers=self.headers()).status_code, 200)
        events = self.rows("SELECT actor_user_id,action FROM activity_log WHERE action LIKE 'help.%' ORDER BY id")
        self.assertEqual(events, [{'actor_user_id': 2, 'action': 'help.submit'}, {'actor_user_id': 1, 'action': 'help.triage'}])


if __name__ == '__main__':
    unittest.main()
