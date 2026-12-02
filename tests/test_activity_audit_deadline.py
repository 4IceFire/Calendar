"""Desired invariant: terminal audit cannot lazily wait on browser-actor DB reads."""
import inspect
import socket
import sqlite3
import threading
import time
import unittest
from contextlib import closing
from unittest.mock import patch

class ActivityAuditDeadlineTests(unittest.TestCase):
    def fixture(self):
        from test_dlive_surface import SurfaceApiTests
        f = SurfaceApiTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        return f

    def first_user(self, f):
        with closing(sqlite3.connect(str(f.web._AUTH_DB_PATH))) as conn:
            return conn.execute(
                'SELECT id,username FROM users ORDER BY id LIMIT 1').fetchone()

    def test_healthy_cookie_actor_and_surface_payload_persist_with_deadline(self):
        from test_dlive import wait_for
        f = self.fixture()
        uid, username = self.first_user(f)
        with f.client.session_transaction() as state:
            state.update(_user_id=str(uid), _fresh=True)
        original = f.web._user_record
        calls = []
        def record(user_id):
            calls.append(user_id)
            return original(user_id)
        with patch.object(f.web, 'log_event', f.real_log_event), patch.object(f.web, '_user_record', record):
            result = f.client.post('/api/dlive/surface/cues/128/recall', json={},
                                   headers=f.token(['dlive_scene_recall']))
        self.assertEqual(result.status_code, 200, result.get_json())
        wait_for(lambda: len(f.surface.wires) == 1)
        self.assertEqual(f.surface.wires, ['b0 00 01 c0 00'])
        self.assertGreaterEqual(len(calls), 1)
        with closing(f.web._db()) as conn:
            row = conn.execute("SELECT * FROM activity_log WHERE action='dlive.surface.recall' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertGreater(row['id'], 0)
        self.assertEqual((row['actor_user_id'], row['actor_username'], row['actor_display']), (uid, username, username))
        self.assertIn('SentUnconfirmed', row['details_json'])
        self.assertIsNone(f.web._activity_actor_deadline.get())
        print('HEALTHY_ACTOR persistedId=' + str(row['id']) + ' realUserRecordCalls=' + str(len(calls)), flush=True)

    def test_healthy_impersonation_and_details_are_preserved(self):
        import json
        f = self.fixture()
        uid, username = self.first_user(f)
        context = {'admin_id': uid, 'admin_username': username,
                   'target_id': 999, 'target_username': 'isolated-target'}
        with f.web.app.test_request_context('/api/audit-fixture'):
            f.web.g._view_as_context = context
            event = f.real_log_event('fixture.impersonation', details={'kept': 'value'},
                                     deadline=time.monotonic() + 1)
        assert event is not None
        self.assertGreater(event['id'], 0)
        self.assertEqual(event['actor_user_id'], uid)
        self.assertEqual(event['actor_display'], username + ' as isolated-target')
        with closing(f.web._db()) as conn:
            row = conn.execute('SELECT details_json FROM activity_log WHERE id=?', (event['id'],)).fetchone()
        self.assertEqual(json.loads(row[0]), {'kept': 'value', 'view_as': context})

    def test_ordinary_logging_waits_for_real_database_and_live_publication(self):
        f = self.fixture()
        uid, username = self.first_user(f)
        guard = sqlite3.connect(str(f.web._AUTH_DB_PATH), timeout=0)
        guard.execute('BEGIN EXCLUSIVE')
        lock = f.web._activity_live_lock
        lock.acquire()
        results, errors = [], []
        entered = threading.Event()
        original = f.web._user_record
        def record(user_id):
            entered.set()
            return original(user_id)
        def worker():
            try:
                with f.web.app.test_request_context('/audit-ordinary'):
                    f.web.session['_user_id'] = str(uid)
                    results.append(f.real_log_event('fixture.ordinary'))
            except BaseException as exc:
                errors.append(repr(exc))
        thread = threading.Thread(target=worker)
        try:
            with patch.object(f.web, '_user_record', record):
                thread.start()
                self.assertTrue(entered.wait(2))
                time.sleep(.15)
                self.assertTrue(thread.is_alive(), 'ordinary user read must retain SQLite waiting')
                guard.close()
                time.sleep(.15)
                self.assertTrue(thread.is_alive(), 'ordinary publication must wait for the live lock')
                lock.release()
                thread.join(3)
        finally:
            guard.close()
            if lock.locked():
                lock.release()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)
        self.assertEqual(len(results), 1)
        event = results[0]
        assert event is not None
        self.assertGreater(event['id'], 0)
        self.assertEqual((event['actor_user_id'], event['actor_username']), (uid, username))
        self.assertIn(event, f.web._activity_live_events)
        with closing(f.web._db()) as conn:
            self.assertEqual(conn.execute('PRAGMA busy_timeout').fetchone()[0], 5000)
            self.assertEqual(conn.execute('SELECT actor_user_id FROM activity_log WHERE id=?', (event['id'],)).fetchone()[0], uid)

    def test_actor_deadline_context_is_thread_local_and_reset_after_exception(self):
        f = self.fixture()
        entered, release = threading.Event(), threading.Event()
        results, errors = [], []
        original = f.web._activity_current_actor
        worker = None
        def actor():
            if threading.current_thread() is worker and not entered.is_set():
                with closing(f.web._db()) as conn:
                    results.append(('bounded', conn.execute('PRAGMA busy_timeout').fetchone()[0]))
                entered.set()
                if not release.wait(3):
                    raise AssertionError('actor cleanup watchdog')
                raise RuntimeError('actor preparation failure')
            return original()
        def request():
            try:
                with self.assertRaisesRegex(RuntimeError, 'actor preparation failure'):
                    f.real_log_event('fixture.actor-error', deadline=time.monotonic() + 2)
                self.assertIsNone(f.web._activity_actor_deadline.get())
                with closing(f.web._db()) as conn:
                    results.append(('reset', conn.execute('PRAGMA busy_timeout').fetchone()[0]))
                event = f.real_log_event('fixture.after-error')
                assert event is not None
                results.append(('persisted', event['id'] > 0))
            except BaseException as exc:
                errors.append(repr(exc))
        worker = threading.Thread(target=request)
        try:
            with patch.object(f.web, '_activity_current_actor', actor):
                worker.start()
                self.assertTrue(entered.wait(2))
                self.assertIsNone(f.web._activity_actor_deadline.get())
                with closing(f.web._db()) as conn:
                    self.assertEqual(conn.execute('PRAGMA busy_timeout').fetchone()[0], 5000)
                event = f.real_log_event('fixture.concurrent-ordinary')
                assert event is not None
                self.assertGreater(event['id'], 0)
                release.set()
                worker.join(3)
        finally:
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertFalse(errors, errors)
        self.assertEqual(results, [('bounded', 0), ('reset', 5000), ('persisted', True)])

    def test_group_lookup_after_real_user_read_shares_actor_deadline(self):
        f = self.fixture()
        uid, username = self.first_user(f)
        guard = sqlite3.connect(str(f.web._AUTH_DB_PATH), timeout=0)
        original_user = f.web._user_record
        original_groups = f.web._get_user_access_snapshot
        calls = []
        def record(user_id):
            row = original_user(user_id)
            guard.execute('BEGIN EXCLUSIVE')
            return row
        def groups(user_id):
            calls.append(user_id)
            return original_groups(user_id)
        try:
            with f.web.app.test_request_context('/audit-groups'):
                f.web.session['_user_id'] = str(uid)
                with patch.object(f.web, '_user_record', record), patch.object(f.web, '_get_user_access_snapshot', groups):
                    start = time.monotonic()
                    event = f.real_log_event('fixture.groups', deadline=start + .25)
                    elapsed = time.monotonic() - start
        finally:
            guard.close()
        assert event is not None
        self.assertEqual(calls, [uid], 'exercise the real group SQL path too')
        self.assertLess(elapsed, 1)
        self.assertEqual(event['id'], 0, 'writer-blocked audit is not durable')
        self.assertEqual((event['actor_user_id'], event['actor_username']), (uid, username))
        self.assertIsNone(f.web._activity_actor_deadline.get())
        print('ACTOR_GROUP_SQL elapsedSeconds=' + str(elapsed) + ' persisted=0 realGroupCalls=' + str(len(calls)), flush=True)

    def test_actor_sql_progress_is_bounded_and_connections_close(self):
        f = self.fixture()
        connections = []
        original_connect = sqlite3.connect
        def connect(*args, **kwargs):
            conn = original_connect(*args, **kwargs)
            connections.append(conn)
            return conn
        original = f.web._activity_current_actor
        def actor():
            # Execute a genuine long SQLite query in the same preparation context.
            with closing(f.web._db()) as conn:
                conn.execute('WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n WHERE x<100000000) SELECT sum(x) FROM n').fetchone()
            return original()
        start = time.monotonic()
        with patch('sqlite3.connect', connect), patch.object(f.web, '_activity_current_actor', actor):
            with self.assertRaisesRegex(sqlite3.OperationalError, 'interrupted'):
                f.real_log_event('fixture.actor-progress', deadline=start + .05)
        self.assertLess(time.monotonic() - start, 1)
        self.assertIsNone(f.web._activity_actor_deadline.get())
        self.assertGreater(len(connections), 0)
        for conn in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute('SELECT 1')

    def test_expired_actor_connection_closes_and_restores_context(self):
        f = self.fixture()
        uid, _ = self.first_user(f)
        connections = []
        original_connect = sqlite3.connect
        original_user = f.web._user_record
        calls = []
        def connect(*args, **kwargs):
            conn = original_connect(*args, **kwargs)
            connections.append(conn)
            return conn
        def record(user_id):
            calls.append(user_id)
            return original_user(user_id)
        with f.web.app.test_request_context('/audit-expired'):
            f.web.session['_user_id'] = str(uid)
            with patch('sqlite3.connect', connect), patch.object(f.web, '_user_record', record):
                event = f.real_log_event('fixture.expired', deadline=time.monotonic() - 1)
        assert event is not None
        self.assertGreaterEqual(len(calls), 1)
        self.assertEqual(event['id'], 0, 'expired audit must not claim persistence')
        self.assertIsNone(event['actor_user_id'])
        self.assertIsNone(f.web._activity_actor_deadline.get())
        for conn in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute('SELECT 1')

    def test_terminal_audit_lazy_browser_actor_obeys_dispatch_deadline(self):
        from test_dlive_surface import SurfaceApiTests
        f=SurfaceApiTests();f.setUp();self.addCleanup(f.doCleanups)
        self.assertTrue(inspect.isfunction(f.real_log_event))
        original_user_record=f.web._user_record
        self.assertTrue(inspect.isfunction(original_user_record))
        with closing(sqlite3.connect(str(f.web._AUTH_DB_PATH))) as c:
            user_id=c.execute('SELECT id FROM users ORDER BY id LIMIT 1').fetchone()[0]
        # A valid Bearer token may coexist with an ordinary signed browser cookie.
        # API admission takes Bearer authority; Flask-Login's user remains lazy.
        with f.client.session_transaction() as session:
            session['_user_id']=str(user_id)
            session['_fresh']=True
        headers=f.token(['dlive_scene_recall'])
        entered,release=threading.Event(),threading.Event()
        results,errors,actor_calls=[],[],[]
        original_connect=socket.socket.connect
        def connect(sock,address):
            if threading.current_thread() is worker and address==('127.0.0.1',51328):
                entered.set()
                if not release.wait(3):raise AssertionError('held connect watchdog')
            return original_connect(sock,address)
        def user_record(uid):
            actor_calls.append(uid)
            query_started=time.monotonic()
            try:
                return original_user_record(uid)
            except sqlite3.Error as exc:
                print('INDEPENDENT_LAZY_ACTOR_SQL elapsedSeconds='+str(time.monotonic()-query_started)+' error='+str(exc),flush=True)
                raise
        def request():
            try:results.append(f.client.post('/api/dlive/surface/cues/128/recall',json={},headers=headers))
            except BaseException as e:errors.append(repr(e))
        worker=threading.Thread(target=request)
        guard=None
        started=time.monotonic()
        try:
            with patch('socket.socket.connect',connect),patch.object(f.web,'log_event',f.real_log_event),patch.object(f.web,'_user_record',user_record):
                worker.start();self.assertTrue(entered.wait(3))
                guard=sqlite3.connect(str(f.web._AUTH_DB_PATH),timeout=0)
                guard.execute('BEGIN EXCLUSIVE')
                release.set();worker.join(8)
                elapsed=time.monotonic()-started
        finally:
            release.set()
            if guard is not None:guard.close()
            worker.join(3)
        self.assertFalse(worker.is_alive());self.assertFalse(errors,errors)
        self.assertEqual(len(results),1)
        self.assertEqual(results[0].status_code,503,results[0].get_json())
        self.assertFalse(any(f.surface.wires))
        self.assertGreaterEqual(len(actor_calls),1,'lazy actor must use the real SQLite user-record path')
        print('INDEPENDENT_LAZY_ACTOR elapsedSeconds='+str(elapsed)+' status='+str(results[0].status_code)+' userRecordCalls='+str(len(actor_calls))+' wire='+repr(f.surface.wires),flush=True)
        self.assertLess(elapsed,1.5,'deadline-aware audit must also bound lazy actor resolution, not only the final INSERT/live buffer')
