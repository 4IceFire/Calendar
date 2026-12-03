"""Private intake archive/count contracts using real isolated sessions/storage."""
import unittest
from contextlib import closing
import test_help_api as fixture
from help_requests import HelpStore

webui = fixture.webui


class HelpIntakeUITests(unittest.TestCase):
    setUp = fixture.HelpApiTests.setUp
    execute = fixture.HelpApiTests.execute
    rows = fixture.HelpApiTests.rows
    sign_in = fixture.HelpApiTests.sign_in
    headers = fixture.HelpApiTests.headers

    def seed(self, statuses):
        store = HelpStore(webui._help_store_path())
        with closing(store.connect()) as conn, conn:
            conn.executemany('INSERT INTO requests(id,actor_id,actor_name,retry_key,category,subject,description,created_at,status) VALUES(?,?,?,?,?,?,?,?,?)',
                             [(f'{i:032x}', i + 100, 'Fixture requester', f'{i:032x}', 'problem', f'Request {i}', 'Private fixture text', f'2026-12-03T00:{i:04}', status)
                              for i, status in enumerate(statuses, 1)])
        return store

    def test_resolved_requests_are_filed_away_and_can_be_reopened(self):
        self.seed(['new', 'in_progress', 'resolved'])
        response = self.client.get('/api/admin/help-requests')
        self.assertEqual(response.status_code, 200)
        self.assertEqual({x['status'] for x in response.json['requests']}, {'new', 'in_progress'})
        self.assertEqual(response.json['counts'], {'new': 1, 'in_progress': 1, 'resolved': 1, 'active': 2})
        archive = self.client.get('/api/admin/help-requests?view=resolved').json['requests']
        self.assertEqual(len(archive), 1)
        item = archive[0]
        saved = self.client.patch('/api/admin/help-requests/' + item['id'], json={'status': 'new', 'revision': item['revision']}, headers=self.headers())
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(self.client.get('/api/admin/help-requests?view=resolved').json['requests'], [])
        summary = self.client.get('/api/admin/help-requests/summary')
        self.assertEqual(summary.json, {'ok': True, 'counts': {'new': 2, 'in_progress': 1, 'resolved': 0, 'active': 3}})
        # A stale tab must not re-file the reopened record.
        self.assertEqual(self.client.patch('/api/admin/help-requests/' + item['id'], json={'status': 'resolved', 'revision': item['revision']}, headers=self.headers()).status_code, 409)

    def test_filtering_happens_before_pagination_and_summary_is_global(self):
        self.seed(['new'] * 3 + ['resolved'] * 105)
        data = self.client.get('/api/admin/help-requests').json
        self.assertEqual(len(data['requests']), 3)
        self.assertFalse(data['has_more'])
        archive = self.client.get('/api/admin/help-requests?view=resolved').json
        self.assertEqual(len(archive['requests']), 100)
        self.assertTrue(archive['has_more'])
        self.assertEqual(len(self.client.get('/api/admin/help-requests?view=resolved&offset=100').json['requests']), 5)
        self.assertEqual(archive['counts']['new'], 3)
        self.assertEqual(archive['counts']['resolved'], 105)
        for query in ('view=unknown', 'offset=-1', 'offset=not-a-number'):
            self.assertEqual(self.client.get('/api/admin/help-requests?' + query).status_code, 400)

    def test_badge_and_summary_follow_the_existing_protected_admin_boundary(self):
        self.seed(['new', 'in_progress', 'resolved'])
        self.assertIn(b'id="help-intake-alert-badge"', self.client.get('/help').data)
        for user in (2, 3):  # page:admin alone is NOT protected Admin membership.
            self.sign_in(user)
            self.assertNotIn(b'id="help-intake-alert-badge"', self.client.get('/help').data)
            self.assertNotIn(b'help_badge.js', self.client.get('/help').data)
            for route in ('/api/admin/help-requests/summary', '/api/v1/admin/help-requests/summary'):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn('counts', response.json)
        self.sign_in(1)
        from api_security import create_service_token
        token = create_service_token(webui._AUTH_DB_PATH, name='fixture-only', scopes=['admin', 'read'])['token']
        self.assertEqual(self.client.get('/api/admin/help-requests/summary', headers={'Authorization': 'Bearer ' + token}).status_code, 403)
        self.cfg['auth_enabled'] = False
        self.assertEqual(self.client.get('/api/admin/help-requests/summary').status_code, 403)
        self.assertNotIn(b'id="help-intake-alert-badge"', self.client.get('/').data)


if __name__ == '__main__':
    unittest.main()
