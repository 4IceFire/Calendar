"""Surface-only cue recall: real Flask auth and independent loopback wire."""
import socket
import threading
import time
import unittest
from unittest.mock import patch
from test_dlive import wait_for


class SurfaceDesk:
    """Record complete connections, with no application codec or MIDI replies."""
    def __init__(self, port=0):
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(('127.0.0.1', port))
        self.port = self.listener.getsockname()[1]
        self.listener.listen()
        self.listener.settimeout(.1)
        self.wires = []
        self.unsolicited = False
        self.stop = threading.Event()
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
            with conn:
                conn.settimeout(5)
                wire = b''
                try:
                    if self.unsolicited:
                        conn.sendall(b'\xbb\x63\x00\xbb\x62\x01\xbb\x06\x00' * 8)
                        time.sleep(.04)
                    while True:
                        data = conn.recv(64)
                        if not data:
                            break
                        wire += data
                except OSError:
                    pass
                self.wires.append(wire.hex(' '))

    def close(self):
        self.stop.set()
        self.listener.close()
        self.thread.join(3)


class SurfaceApiTests(unittest.TestCase):
    def setUp(self):
        from test_dlive_webui import DLiveApiTests
        import webui
        self.real_log_event = webui.log_event
        fixture = DLiveApiTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture, self.web, self.cfg = fixture, fixture.webui, fixture.cfg
        self.client = self.web.app.test_client()
        self.surface = SurfaceDesk()
        self.addCleanup(self.surface.close)
        self.cfg['dlive_surface_ip'] = '127.0.0.1'
        self.cfg['dlive_midi_channel'] = 1
        self.contacts = []
        self.real_connect = socket.socket.connect

        def redirect(sock, address):
            self.contacts.append(address)
            if address == ('127.0.0.1', 51328):
                address = ('127.0.0.1', self.surface.port)
            return self.real_connect(sock, address)
        self.connect = self.fixture.stack.enter_context(patch.object(socket.socket, 'connect', redirect))

    def token(self, scopes=('*',), constraints=None):
        import api_security
        result = api_security.create_service_token(self.web._AUTH_DB_PATH, name='Isolated Surface',
                                                   scopes=scopes, constraints=constraints)
        return {'Authorization': 'Bearer ' + result['token']}

    def test_explicit_scene_scope_is_available_but_not_granted_to_strip_tokens(self):
        import api_security
        self.assertIn('dlive_scene_recall', api_security.SERVICE_TOKEN_SCOPES)
        denied = self.client.post('/api/dlive/surface/cues/0/recall', json={},
                                  headers=self.token(['dlive_control']))
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.surface.wires, [])

    def test_setup_owns_validated_surface_ip_and_generic_config_cannot_replace_it(self):
        admin = self.fixture.client
        response = admin.post('/api/digico/setup', json={'dlive_surface_ip': '127.0.0.2'},
                              headers=self.fixture.headers)
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(self.cfg['dlive_surface_ip'], '127.0.0.2')
        self.assertEqual(admin.post('/api/config', json={'dlive_surface_ip': '127.0.0.3'},
                                   headers=self.fixture.headers).status_code, 200)
        self.assertEqual(self.cfg['dlive_surface_ip'], '127.0.0.2')
        self.assertEqual(self.surface.wires, [])
        for value in (True, [], 'http://127.0.0.1', '127.0.0.1:51325', 'desk.local', ' 127.0.0.1', '0.0.0.0'):
            response = admin.post('/api/digico/setup', json={'dlive_surface_ip': value}, headers=self.fixture.headers)
            self.assertEqual(response.status_code, 400, value)
        self.assertIn(b'dlive-surface-ip', admin.get('/config/digico').data)

    def test_literal_boundaries_on_base_channels_are_surface_only(self):
        cases = [('0', 'b0 00 00 c0 00'), ('127', 'b0 00 00 c0 7f'),
                 ('128', 'b0 00 01 c0 00'), ('1999', 'b0 00 0f c0 4f')]
        headers = self.token(['dlive_scene_recall'])
        for prefix in ('/api', '/api/v1'):
            for recall_id, wire in cases:
                result = self.client.post(f'{prefix}/dlive/surface/cues/{recall_id}/recall', headers=headers, json={})
                self.assertEqual(result.status_code, 200, result.get_json())
        wait_for(lambda: len(self.surface.wires) == 8)
        self.assertEqual(self.surface.wires, [wire for _, wire in cases] * 2)
        self.cfg['dlive_midi_channel'] = 12
        result = self.client.post('/api/dlive/surface/cues/1999/recall', headers=headers, json={})
        self.assertEqual(result.status_code, 200)
        wait_for(lambda: len(self.surface.wires) == 9)
        self.assertEqual(self.surface.wires[-1], 'bb 00 0f cb 4f')
        self.assertEqual(self.contacts, [('127.0.0.1', 51328)] * 9)
        self.assertEqual(self.fixture.desk.messages, [])

    def test_auth_aliases_constraints_internal_and_browser_denials_send_nothing(self):
        path = '/api/dlive/surface/cues/128/recall'
        for prefix in ('/api', '/api/v1'):
            target = prefix + '/dlive/surface/cues/128/recall'
            self.assertEqual(self.client.post(target, json={}).status_code, 401)
            for scope in ('dlive_control', 'digico', 'read', 'config', 'admin'):
                response = self.client.post(target, json={}, headers=self.token([scope]))
                self.assertEqual(response.status_code, 403)
            for uid in (1, 2):
                self.fixture.login(uid)
                self.assertEqual(self.fixture.client.post(target, json={}, headers=self.fixture.headers).status_code, 403)
                self.assertEqual(self.fixture.client.post(target, json={}).status_code, 403)
            narrow = self.token(['dlive_scene_recall'], {'allowed_paths': ['POST /api/dlive/surface/cues/0/recall']})
            self.assertEqual(self.client.post(target, json={}, headers=narrow).status_code, 403)
            self.assertFalse(self.web._execute_scheduler_internal_action({'path': target, 'method': 'POST', 'json': {}}))
            action = {'path': target, 'method': 'POST', 'body': {}, 'label': 'Surface recall'}
            self.assertFalse(self.web._preset_action_permitted(action))
            with patch.object(self.web.logging.getLogger('calendar'), 'exception'):
                self.assertFalse(self.web._execute_routing_preset_action(action,
                    {'id': 'surface-test-only', 'name': 'Surface fixture'}, {}))
        scene = self.token(['dlive_scene_recall'])
        for command_path in ('/api/command', '/api/v1/command'):
            response = self.client.post(command_path, headers=scene,
                json={'path': path, 'method': 'POST', 'json': {}})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post(path, json={}, headers={'X-TDeck-Scheduler': 'true', 'X-API-Principal': 'service_token'}).status_code, 401)
        self.cfg.update(api_legacy_anonymous_enabled=True, api_legacy_anonymous_until=str(time.time() + 600))
        self.assertEqual(self.client.post(path, json={}).status_code, 403)
        self.cfg['auth_enabled'] = False
        self.assertEqual(self.client.post(path, json={}, headers=self.token(['dlive_scene_recall'])).status_code, 403)
        self.assertFalse(self.contacts)
        self.assertFalse(self.surface.wires)

    def test_strict_payload_id_provider_and_secure_config_fail_closed(self):
        path = '/api/dlive/surface/cues/128/recall'
        headers = self.token(['dlive_scene_recall'])
        for body in ([], [128], True, '128', None, {'recallId': 128}, {'recallId': True}, {'host': '127.0.0.1'}, {'bytes': [176, 0, 1, 192, 0]}, {'actor': 'Admin'}):
            result = self.client.post(path, json=body, headers=headers)
            self.assertEqual(result.status_code, 400, (body, result.get_json()))
        for recall_id in ('-1', '2000', 'true', 'false', '[]', '1.0', '01', '99999999999999999999999', '%5B1%5D'):
            result = self.client.post('/api/dlive/surface/cues/' + recall_id + '/recall', headers=headers, json={})
            self.assertEqual(result.status_code, 400, (recall_id, result.get_json()))
        self.assertEqual(self.client.post(path + '?host=127.0.0.1', json={}, headers=headers).status_code, 400)
        for key, value in [('personal_mix_provider', 'digico'), ('dlive_enabled', False), ('dlive_surface_ip', ''), ('dlive_midi_channel', True), ('dlive_midi_channel', 13)]:
            original = self.cfg[key]
            self.cfg[key] = value
            self.assertEqual(self.client.post(path, json={}, headers=headers).status_code, 409)
            self.cfg[key] = original
        for body in ({'dlive_surface_port': 51325}, {'dlive_surface_port': 51329}, {'dlive_surface_tls': True}, {'dlive_surface_ip': '127.0.0.1', 'dlive_surface_tls': True}):
            self.assertEqual(self.fixture.client.post('/api/digico/setup', json=body, headers=self.fixture.headers).status_code, 400)
        self.assertFalse(self.surface.wires)
        self.assertFalse(self.contacts)

    def held_connect(self, concurrent):
        entered, release = threading.Event(), threading.Event()
        results, errors = [], []
        original = socket.socket.connect
        worker = None
        def held(sock, address):
            if threading.current_thread() is worker and address == ('127.0.0.1', 51328):
                entered.set()
                if not release.wait(4):
                    raise AssertionError('held-connect test timed out')
            return original(sock, address)
        headers = self.token(['dlive_scene_recall'])
        def work():
            try:
                results.append(self.web.app.test_client().post('/api/dlive/surface/cues/128/recall', headers=headers, json={}))
            except BaseException as exc:
                errors.append(repr(exc))
        worker = threading.Thread(target=work)
        with patch.object(socket.socket, 'connect', held):
            worker.start()
            try:
                self.assertTrue(entered.wait(3))
                concurrent(headers)
            finally:
                release.set()
                worker.join(8)
        self.assertFalse(worker.is_alive())
        self.assertFalse(errors, errors)
        self.assertEqual(len(results), 1)
        return results[0]

    def test_surface_config_ABA_cancels_without_blocking_cached_strip_reads_or_retarget(self):
        # Surface-only edits must preserve every inactive setting and the existing client.
        import copy
        mixer = self.web._get_digico_client_from_config()
        before = copy.deepcopy(self.cfg)
        def concurrent(headers):
            started = time.monotonic()
            result = self.client.get('/api/dlive/strips/input/1/state', headers=self.token(['dlive_control']))
            self.assertEqual(result.status_code, 200)
            self.assertLess(time.monotonic() - started, .5)
            for host in ('127.0.0.2', '127.0.0.1'):
                result = self.fixture.client.post('/api/digico/setup', json={'dlive_surface_ip': host}, headers=self.fixture.headers)
                self.assertEqual(result.status_code, 200, result.get_json())
            self.assertIs(self.web._get_digico_client_from_config(), mixer)
            self.assertEqual(self.cfg, before)
        result = self.held_connect(concurrent)
        self.assertEqual(result.status_code, 409, result.get_json())
        wait_for(lambda: bool(self.surface.wires))
        self.assertEqual(self.surface.wires, [''])
        self.assertFalse(any(self.surface.wires))

    def test_revoked_or_restricted_current_token_is_rechecked_at_wire_send(self):
        import api_security
        def revoke(headers):
            record, _ = api_security.authenticate_service_token(self.web._AUTH_DB_PATH, headers['Authorization'][7:])
            result = self.fixture.client.delete('/api/config/service-tokens/' + str(record['id']), headers=self.fixture.headers)
            self.assertEqual(result.status_code, 200)
        result = self.held_connect(revoke)
        self.assertEqual(result.status_code, 403, result.get_json())
        def restrict(headers):
            record, _ = api_security.authenticate_service_token(self.web._AUTH_DB_PATH, headers['Authorization'][7:])
            result = self.fixture.client.patch('/api/config/service-tokens/' + str(record['id']), headers=self.fixture.headers,
                json={'scopes': record['scopes'], 'constraints': {'allowed_paths': ['POST /api/dlive/surface/cues/0/recall']},
                      'expected': {key: record[key] for key in ('scopes', 'constraints')}, 'confirmed': True})
            self.assertEqual(result.status_code, 200, result.get_json())
        self.assertEqual(self.held_connect(restrict).status_code, 403)
        wait_for(lambda: len(self.surface.wires) == 2)
        self.assertEqual(self.surface.wires, ['', ''])

    def test_concurrent_burst_is_rejected_not_queued(self):
        def concurrent(headers):
            start = time.monotonic()
            for _ in range(12):
                result = self.client.post('/api/dlive/surface/cues/0/recall', headers=headers, json={})
                self.assertEqual(result.status_code, 409)
                self.assertEqual(result.get_json()['error'], 'busy')
            self.assertLess(time.monotonic() - start, .8)
        result = self.held_connect(concurrent)
        self.assertEqual(result.status_code, 200, result.get_json())
        wait_for(lambda: len(self.surface.wires) == 1)
        time.sleep(.1)
        self.assertEqual(self.surface.wires, ['b0 00 01 c0 00'])

    def test_uncertain_single_send_is_never_replayed_or_acknowledged(self):
        original = socket.socket.send
        sends = []
        def uncertain(sock, data, *args):
            sends.append(bytes(data).hex(' '))
            original(sock, data, *args)
            raise OSError('Synthetic loss after single send')
        with patch.object(socket.socket, 'send', uncertain):
            result = self.client.post('/api/dlive/surface/cues/1999/recall', json={}, headers=self.token(['dlive_scene_recall']))
        self.assertEqual(result.status_code, 503)
        wait_for(lambda: bool(self.surface.wires))
        time.sleep(.1)
        self.assertEqual(sends, ['b0 00 0f c0 4f'])
        self.assertEqual(self.surface.wires, sends)
        self.assertEqual(self.contacts, [('127.0.0.1', 51328)])

    def test_total_deadline_bounds_configuration_lock_wait_and_rejects_secure_runtime_settings(self):
        import dlive_surface
        headers = self.token(['dlive_scene_recall'])
        done, started = threading.Event(), threading.Event()
        results = []
        def request():
            started.set()
            results.append(self.client.post('/api/dlive/surface/cues/0/recall', headers=headers, json={}))
            done.set()
        with patch.object(dlive_surface, 'TOTAL_TIMEOUT', .1):
            with self.web._media_operation_lock:
                thread = threading.Thread(target=request)
                thread.start()
                self.assertTrue(started.wait(2))
                bounded = done.wait(.5)
            thread.join(3)
        self.assertTrue(bounded, 'Surface request waited past its total deadline on the general config lock')
        self.assertEqual(len(results), 1)
        self.assertIn(results[0].status_code, (409, 503))
        self.cfg['dlive_surface_tls'] = True
        self.assertEqual(self.client.post('/api/dlive/surface/cues/0/recall', headers=headers, json={}).status_code, 409)
        self.assertFalse(any(self.surface.wires))

    def test_import_clears_untrusted_surface_opt_in_and_supersedes_pending_recall(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'config.json'
            target.write_text(json.dumps(self.cfg))
            archive = root / 'import.zip'
            with (patch.object(self.web, '_APP_ROOT', root),
                  patch.object(self.web.utils, 'CONFIG_FILE', str(target)),
                  patch.object(self.web, '_clear_imported_config_caches')):
                payload, _ = self.web._create_config_transport_zip(['config'], reason='test')
                archive.write_bytes(payload)
                def imported(headers):
                    items, _ = self.web._apply_config_transport_import(archive, ['config'])
                    self.assertEqual(items[0]['id'], 'config')
                    restored = json.loads(target.read_text())
                    self.assertEqual(restored['dlive_surface_ip'], '')
                    self.assertFalse(restored['dlive_enabled'])
                    self.assertEqual(restored['dlive_auxes'][0]['channel'], 2002)
                    self.cfg.clear()
                    self.cfg.update(restored)
                result = self.held_connect(imported)
                self.assertEqual(result.status_code, 409, result.get_json())
        wait_for(lambda: bool(self.surface.wires))
        self.assertEqual(self.surface.wires, [''])

    def test_provider_and_rack_api_host_changes_cancel_before_send(self):
        for body in ({'dlive_ip': '127.0.0.2'}, {'personal_mix_provider': 'digico'}):
            def change(headers):
                result = self.fixture.client.post('/api/digico/setup', json=body, headers=self.fixture.headers)
                self.assertEqual(result.status_code, 200, result.get_json())
            result = self.held_connect(change)
            self.assertEqual(result.status_code, 409, result.get_json())
        wait_for(lambda: len(self.surface.wires) == 2)
        self.assertEqual(self.surface.wires, ['', ''])

    def test_token_dispatch_reservation_connection_is_explicitly_closed(self):
        import sqlite3
        headers = self.token(['dlive_scene_recall'])
        original = sqlite3.connect
        reservations = []
        class Tracked(sqlite3.Connection):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.set_trace_callback(lambda statement: reservations.append(self) if statement == 'BEGIN IMMEDIATE' else None)
        def track(*args, **kwargs):
            return original(*args, **dict(kwargs, factory=Tracked))
        with patch.object(sqlite3, 'connect', track):
            result = self.client.post('/api/dlive/surface/cues/0/recall', json={}, headers=headers)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(reservations), 1)
        for connection in reservations:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute('SELECT 1')

    def test_index_loss_at_final_auth_is_bounded_and_does_not_repair_schema(self):
        import sqlite3
        from contextlib import closing
        def remove_index(headers):
            with closing(sqlite3.connect(str(self.web._AUTH_DB_PATH))) as conn:
                conn.execute('DROP INDEX idx_service_tokens_active')
                conn.commit()
        started = time.monotonic()
        result = self.held_connect(remove_index)
        elapsed = time.monotonic() - started
        self.assertEqual(result.status_code, 503, result.get_json())
        self.assertLess(elapsed, 1.5)
        wait_for(lambda: len(self.surface.wires) == 1)
        self.assertEqual(self.surface.wires, [''])
        from contextlib import closing
        with closing(sqlite3.connect(str(self.web._AUTH_DB_PATH))) as conn:
            self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name='idx_service_tokens_active'").fetchone())
        print('PERMANENT_SCHEMA_LOSS elapsedMs=' + str(elapsed * 1000), flush=True)

    def test_final_storage_writer_contention_including_real_audit_is_bounded(self):
        import sqlite3
        from contextlib import closing
        guard = None
        def hold_writer(headers):
            nonlocal guard
            guard = sqlite3.connect(str(self.web._AUTH_DB_PATH))
            guard.execute('BEGIN IMMEDIATE')
        started = time.monotonic()
        try:
            with patch.object(self.web, 'log_event', self.real_log_event):
                result = self.held_connect(hold_writer)
        finally:
            if guard is not None:
                guard.close()
        elapsed = time.monotonic() - started
        self.assertEqual(result.status_code, 503, result.get_json())
        self.assertLess(elapsed, 1.5, 'Failure audit must not wait five seconds behind the competing token writer')
        wait_for(lambda: len(self.surface.wires) == 1)
        self.assertEqual(self.surface.wires, [''])
        audit = self.web._activity_live_events[-1]
        self.assertEqual(audit['action'], 'dlive.surface.recall')
        self.assertEqual(audit['status'], 'failure')
        self.assertEqual(audit['id'], 0, 'Unavailable durable audit is not a persisted success')
        # Both the reservation and audit must have released their connections.
        with closing(sqlite3.connect(str(self.web._AUTH_DB_PATH), timeout=0)) as conn:
            conn.execute('BEGIN EXCLUSIVE')
        print('PERMANENT_STORAGE_CONTENTION elapsedMs=' + str(elapsed * 1000), flush=True)

    def test_table_loss_at_final_auth_is_bounded_without_recreating_table(self):
        import sqlite3
        from contextlib import closing
        def drop_table(headers):
            with closing(sqlite3.connect(str(self.web._AUTH_DB_PATH))) as conn:
                conn.execute('DROP TABLE service_tokens')
                conn.commit()
        started = time.monotonic()
        with patch.object(self.web, 'log_event', self.real_log_event):
            result = self.held_connect(drop_table)
        self.assertEqual(result.status_code, 503, result.get_json())
        self.assertLess(time.monotonic() - started, 1.5)
        wait_for(lambda: len(self.surface.wires) == 1)
        self.assertEqual(self.surface.wires, [''])
        with closing(sqlite3.connect(str(self.web._AUTH_DB_PATH), timeout=0)) as conn:
            self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name='service_tokens'").fetchone())
            self.assertEqual(conn.execute("SELECT status FROM activity_log WHERE action='dlive.surface.recall' ORDER BY id DESC LIMIT 1").fetchone()[0], 'failure')
            conn.execute('BEGIN EXCLUSIVE')

    def test_missing_schema_column_at_final_auth_is_fail_closed(self):
        import sqlite3
        from contextlib import closing
        def drop_column(headers):
            with closing(sqlite3.connect(str(self.web._AUTH_DB_PATH))) as conn:
                conn.execute('ALTER TABLE service_tokens DROP COLUMN constraints_json')
                conn.commit()
        started = time.monotonic()
        result = self.held_connect(drop_column)
        self.assertEqual(result.status_code, 503, result.get_json())
        self.assertLess(time.monotonic() - started, 1.5)
        wait_for(lambda: len(self.surface.wires) == 1)
        self.assertEqual(self.surface.wires, [''])

    def test_malformed_fresh_constraints_or_expiry_never_become_unrestricted(self):
        import sqlite3
        import api_security
        from contextlib import closing
        for field, value in [('constraints_json', '[]'), ('constraints_json', 'null'),
                             ('constraints_json', '{broken'), ('constraints_json', '{"allowed_paths":[]}'),
                             ('expires_at', 'not-a-timestamp'), ('scopes_json', '["read"]')]:
            def corrupt(headers):
                record, _ = api_security.authenticate_service_token(self.web._AUTH_DB_PATH, headers['Authorization'][7:])
                assert record is not None
                with closing(sqlite3.connect(str(self.web._AUTH_DB_PATH))) as conn:
                    conn.execute('UPDATE service_tokens SET ' + field + '=? WHERE id=?', (value, record['id']))
                    conn.commit()
            with self.subTest(field=field, value=value):
                self.assertEqual(self.held_connect(corrupt).status_code, 403)
        wait_for(lambda: len(self.surface.wires) == 6)
        self.assertFalse(any(self.surface.wires))

    def test_healthy_snapshot_and_audit_use_real_storage_with_closed_connections(self):
        import sqlite3
        from contextlib import closing
        import api_security
        headers = self.token(['dlive_scene_recall'])
        connections, statements = [], []
        original = sqlite3.connect
        class Tracked(sqlite3.Connection):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                connections.append(self)
                self.set_trace_callback(lambda sql: statements.append((self, sql)))
        def track(*args, **kwargs):
            return original(*args, **dict(kwargs, factory=Tracked))
        with patch.object(sqlite3, 'connect', track), patch.object(self.web, 'log_event', self.real_log_event):
            result = self.client.post('/api/dlive/surface/cues/128/recall', json={}, headers=headers)
        self.assertEqual(result.status_code, 200, result.get_json())
        reservation = [conn for conn, sql in statements if sql == 'BEGIN IMMEDIATE']
        self.assertEqual(len(reservation), 1)
        critical = [sql for conn, sql in statements if conn is reservation[0]]
        self.assertTrue(any('SELECT * FROM service_tokens WHERE token_hash=' in sql for sql in critical))
        self.assertFalse(any(sql.startswith(('CREATE', 'ALTER', 'UPDATE', 'INSERT')) for sql in critical), critical)
        for conn in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute('SELECT 1')
        with closing(original(str(self.web._AUTH_DB_PATH), timeout=0)) as conn:
            audit = conn.execute("SELECT status,details_json FROM activity_log WHERE action='dlive.surface.recall' ORDER BY id DESC LIMIT 1").fetchone()
            self.assertEqual(audit[0], 'info')
            self.assertIn('SentUnconfirmed', audit[1])
        wait_for(lambda: len(self.surface.wires) == 1)
        self.assertEqual(self.surface.wires, ['b0 00 01 c0 00'])
        print('REAL_HEALTHY_SNAPSHOT wireWrites=1 persistedAudit=SentUnconfirmed', flush=True)

    def test_schema_fault_does_not_hold_config_lock_against_cached_reads(self):
        import sqlite3
        from contextlib import closing
        reserved = threading.Event()
        observations, errors = [], []
        original = sqlite3.connect
        class Tracked(sqlite3.Connection):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.set_trace_callback(lambda sql: reserved.set() if sql == 'BEGIN IMMEDIATE' else None)
        def track(*args, **kwargs):
            return original(*args, **dict(kwargs, factory=Tracked))
        def cached_read():
            try:
                if not reserved.wait(3):
                    raise AssertionError('No final token reservation')
                started = time.monotonic()
                response = self.fixture.client.get('/api/digico/aux/2002/state')
                observations.append((response.status_code, time.monotonic() - started))
            except BaseException as exc:
                errors.append(repr(exc))
        reader = threading.Thread(target=cached_read)
        def remove_index(headers):
            with closing(original(str(self.web._AUTH_DB_PATH))) as conn:
                conn.execute('DROP INDEX idx_service_tokens_active')
                conn.commit()
            reader.start()
        try:
            with patch.object(sqlite3, 'connect', track):
                result = self.held_connect(remove_index)
        finally:
            if reader.ident is not None:
                reader.join(8)
        self.assertFalse(reader.is_alive())
        self.assertFalse(errors, errors)
        self.assertEqual(result.status_code, 503, result.get_json())
        self.assertEqual(len(observations), 1)
        self.assertEqual(observations[0][0], 200)
        self.assertLess(observations[0][1], .5)
        wait_for(lambda: len(self.surface.wires) == 1)
        self.assertEqual(self.surface.wires, [''])
        print('SCHEMA_FAULT_CACHED_READ elapsedMs=' + str(observations[0][1] * 1000), flush=True)

    def test_full_send_half_closes_and_drains_after_releasing_reservations(self):
        import sqlite3
        from contextlib import closing
        events = []
        self.surface.unsolicited = True
        headers = self.token(['dlive_scene_recall'])
        original_send = socket.socket.send
        original_shutdown = socket.socket.shutdown
        original_recv = socket.socket.recv
        request_thread = threading.current_thread()

        def send(sock, data, *args):
            if threading.current_thread() is request_thread:
                events.append(('send', bytes(data)))
            return original_send(sock, data, *args)

        def shutdown(sock, how):
            if threading.current_thread() is request_thread:
                events.append(('shutdown', how))
                self.assertFalse(self.web._media_operation_lock._is_owned())
                with closing(sqlite3.connect(str(self.web._AUTH_DB_PATH), timeout=0)) as conn:
                    conn.execute('BEGIN EXCLUSIVE')
                # BUSY must remain held even though broad locks have been released.
                denied = self.client.post('/api/dlive/surface/cues/0/recall', headers=headers, json={})
                self.assertEqual(denied.status_code, 409)
                self.assertEqual(denied.get_json()['error'], 'busy')
            return original_shutdown(sock, how)

        def recv(sock, size, *args):
            if threading.current_thread() is request_thread:
                events.append(('recv', size))
            return original_recv(sock, size, *args)

        with (patch.object(socket.socket, 'send', send),
              patch.object(socket.socket, 'shutdown', shutdown),
              patch.object(socket.socket, 'recv', recv)):
            response = self.client.post('/api/dlive/surface/cues/50/recall', json={}, headers=headers)
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertFalse(response.get_json()['confirmed'])
        self.assertEqual(events[0], ('send', b'\xb0\x00\x00\xc0\x32'))
        self.assertLess(next(i for i,e in enumerate(events) if e[0]=='recv'), next(i for i,e in enumerate(events) if e[0]=='shutdown'))
        self.assertTrue(any(kind == 'recv' for kind, _ in events), events)
        self.assertEqual(sum(kind == 'send' for kind, _ in events), 1)

    def test_cleanup_after_send_deadline_is_bounded_and_stays_unconfirmed(self):
        import dlive_surface
        headers = self.token(['dlive_scene_recall'])
        original = socket.socket.send
        sent = []

        def send(sock, data, *args):
            sent.append(bytes(data))
            result = original(sock, data, *args)
            # Simulate dispatch consuming the rest of its budget AFTER full send.
            time.sleep(.06)
            return result

        with (patch.object(dlive_surface, 'TOTAL_TIMEOUT', .05),
              patch.object(socket.socket, 'send', send),
              patch.object(socket.socket, 'recv', side_effect=ConnectionResetError)):
            started = time.monotonic()
            response = self.client.post('/api/dlive/surface/cues/50/recall', json={}, headers=headers)
            elapsed = time.monotonic() - started
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['status'], 'SentUnconfirmed')
        self.assertFalse(response.get_json()['confirmed'])
        self.assertEqual(sent, [b'\xb0\x00\x00\xc0\x32'])
        self.assertLess(elapsed, .5)

    def test_partial_single_send_is_uncertain_without_cleanup_or_replay(self):
        headers = self.token(['dlive_scene_recall'])
        with (patch.object(socket.socket, 'send', return_value=2) as send,
              patch.object(socket.socket, 'shutdown') as shutdown):
            response = self.client.post('/api/dlive/surface/cues/50/recall', json={}, headers=headers)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()['error'], 'unconfirmed')
        send.assert_called_once_with(b'\xb0\x00\x00\xc0\x32')
        shutdown.assert_not_called()
        self.assertEqual(self.contacts, [('127.0.0.1', 51328)])

    def test_post_send_hold_uses_fresh_bounded_audit_budget(self):
        import dlive_surface
        import sqlite3
        headers = self.token(['dlive_scene_recall'])
        with (patch.object(self.web, 'log_event', self.real_log_event),
              patch.object(dlive_surface, 'finish_write', side_effect=lambda sock: time.sleep(1.05))):
            response = self.client.post('/api/dlive/surface/cues/50/recall', json={}, headers=headers)
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['status'], 'SentUnconfirmed')
        with sqlite3.connect(str(self.web._AUTH_DB_PATH)) as c:
            row = c.execute("SELECT summary FROM activity_log WHERE action='dlive.surface.recall' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertIsNotNone(row, 'The elapsed send deadline must not discard the terminal audit')
        self.assertIn('unconfirmed', row[0])

    def test_post_send_audit_failure_never_reports_definite_command_failure(self):
        import sqlite3
        headers = self.token(['dlive_scene_recall'])
        with patch.object(self.web, 'log_event', side_effect=sqlite3.OperationalError('synthetic audit busy')):
            response = self.client.post('/api/dlive/surface/cues/50/recall', json={}, headers=headers)
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['status'], 'SentUnconfirmed')
        self.assertFalse(response.get_json()['confirmed'])
        self.assertEqual(self.contacts, [('127.0.0.1', 51328)])

    def test_runtime_trace_records_actual_wire_and_socket_lifetime(self):
        self.cfg['dlive_midi_channel'] = 12
        response = self.client.post('/api/dlive/surface/cues/50/recall', json={}, headers=self.token())
        self.assertEqual(response.status_code, 200, response.get_json())
        details = self.web.log_event.call_args.kwargs['details']
        self.assertIn('wire_hex', details, 'The real request needs a bounded transport trace')
        self.assertEqual(details['wire_hex'], 'bb 00 00 cb 32')
        self.assertEqual(details['configured_host'], '127.0.0.1')
        self.assertEqual(details['midi_channel'], 12)
        self.assertEqual(details['peer_host'], '127.0.0.1')
        self.assertEqual(details['peer_port'], self.surface.port)
        self.assertGreaterEqual(details['after_send_ms'], 2900)
        self.assertGreaterEqual(details['socket_ms'], details['after_send_ms'])
        self.assertEqual(self.contacts, [('127.0.0.1', 51328)])

    def test_literal_single_surface_recall(self):
        response = self.client.post('/api/v1/dlive/surface/cues/128/recall',
                                    json={}, headers=self.token())
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['status'], 'SentUnconfirmed')
        self.assertFalse(response.get_json()['confirmed'])
        wait_for(lambda: len(self.surface.wires) == 1)
        self.assertEqual(self.surface.wires, ['b0 00 01 c0 00'])
        self.assertEqual(self.contacts, [('127.0.0.1', 51328)])
        self.assertEqual(self.fixture.desk.messages, [])
