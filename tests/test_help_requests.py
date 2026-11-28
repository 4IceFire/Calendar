"""Help persistence contract; no production data or network."""
import tempfile
import unittest
from pathlib import Path


class HelpStoreTests(unittest.TestCase):
    def test_durable_submit_and_retry_have_one_request_and_two_destinations(self):
        import help_requests
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'help.db'
            store = help_requests.HelpStore(path)
            args = (2, 'operator', 'a' * 32, 'problem', 'Sound', 'Please help')
            first, created = store.submit(*args)
            self.assertTrue(created)
            again, created = help_requests.HelpStore(path).submit(*args)
            self.assertFalse(created)
            self.assertEqual(first['id'], again['id'])
            items = store.list_requests()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]['actor_id'], 2)
            self.assertEqual({d['destination'] for d in items[0]['deliveries']}, {'discord', 'telegram'})
            self.assertEqual(items[0]['status'], 'new')


    def test_validation_conflicting_retry_and_rate_limit(self):
        import help_requests
        with tempfile.TemporaryDirectory() as root:
            store = help_requests.HelpStore(Path(root) / 'help.db')
            for values in [('bad', 'subject', 'body'), ('problem', '', 'body'),
                           ('problem', 'x' * 121, 'body'), ('access', 'subject', 'x' * 4001)]:
                with self.assertRaises(help_requests.HelpError):
                    store.submit(2, 'operator', 'a' * 32, *values)
            store.submit(2, 'operator', 'a' * 32, 'problem', 'A', 'B')
            with self.assertRaises(help_requests.HelpError) as error:
                store.submit(2, 'operator', 'a' * 32, 'problem', 'Different', 'B')
            self.assertEqual(error.exception.status, 409)
            for i in range(9):
                store.submit(2, 'operator', f'{i:032x}', 'feature', 'A', 'B')
            with self.assertRaises(help_requests.HelpError) as error:
                store.submit(2, 'operator', 'b' * 32, 'feature', 'A', 'B')
            self.assertEqual(error.exception.status, 429)
            self.assertFalse(store.submit(2, 'operator', 'a' * 32, 'problem', 'A', 'B')[1])


    def test_admin_pagination_does_not_hide_older_requests(self):
        import help_requests
        from contextlib import closing
        with tempfile.TemporaryDirectory() as root:
            store = help_requests.HelpStore(Path(root) / 'help.db')
            with closing(store.connect()) as conn, conn:
                conn.executemany('INSERT INTO requests(id,actor_id,actor_name,retry_key,category,subject,description,created_at) VALUES(?,?,?,?,?,?,?,?)',
                    [(f'{i:032x}', i, 'synthetic', 'a'*32, 'problem', 'A', 'B', f'2026-{i:04}') for i in range(201)])
            self.assertEqual(len(store.list_requests()), 100)
            self.assertEqual(len(store.list_requests(offset=200)), 1)

    def test_private_file_and_concurrent_retries(self):
        import help_requests
        import os
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'help.db'
            mask = os.umask(0)
            try:
                store = help_requests.HelpStore(path)
            finally:
                os.umask(mask)
            if os.name == 'posix': self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: store.submit(2, 'operator', 'a'*32, 'access', 'A', 'B'), range(2)))
            self.assertEqual(sum(created for _, created in results), 1)
            self.assertEqual(len(store.list_requests()), 1)


if __name__ == '__main__':
    unittest.main()
