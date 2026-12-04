"""Real authenticated Calendar API against synthetic files only (use isolated runner)."""
import json
import threading
from datetime import date
from pathlib import Path
from unittest.mock import patch
import unittest
import test_user_impersonation as fixture
webui = fixture.webui


class CalendarApiTests(unittest.TestCase):
    execute = fixture.ViewAsUserTests.execute
    rows = fixture.ViewAsUserTests.rows
    sign_in = fixture.ViewAsUserTests.sign_in
    headers = fixture.ViewAsUserTests.headers

    def setUp(self):
        fixture.ViewAsUserTests.setUp(self)
        self.path = Path(self.temp.name) / 'events.json'
        self.path.write_text('[]')
        self.cfg['EVENTS_FILE'] = str(self.path)
        self.stack.enter_context(patch.object(webui, 'log_event'))
        from package.apps.calendar import planning
        class FixtureDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 12, 3)
        self.stack.enter_context(patch.object(planning, 'date', FixtureDate))
        self.payload = {'name': 'Service', 'day': 'Sunday', 'date': '2026-12-06', 'time': '10:00',
                        'repeating': True, 'end_date': '2026-12-27',
                        'times': [{'uid': 'stable-cue', 'actionType': 'companion', 'buttonURL': 'location/1/0/1/press', 'typeOfTrigger': 'AT', 'minutes': 0}]}

    def create(self, **changes):
        response = self.client.post('/api/ui/events', json={**self.payload, **changes}, headers=self.headers())
        self.assertEqual(response.status_code, 200, response.json)
        return response.json['id']

    def test_create_edit_bounds_and_month_preview_preserve_identity(self):
        ident = self.create()
        value = self.client.get(f'/api/events/{ident}').json
        self.assertEqual(value.get('end_date'), '2026-12-27')
        self.assertEqual(value['times'][0]['uid'], 'stable-cue')
        result = self.client.get('/api/ui/events?month=2026-12')
        self.assertEqual(result.status_code, 200)
        self.assertEqual([x['date'] for x in result.json['occurrences']], ['2026-12-06','2026-12-13','2026-12-20','2026-12-27'])
        self.assertIn('today', result.json)
        self.assertIn('timezone', result.json)

    def test_occurrence_skip_reinstate_preserves_series_and_special_event_overlap(self):
        ident = self.create()
        path = f'/api/events/{ident}'
        response = self.client.put(path, json={'occurrence': {'date': '2026-12-13', 'skipped': True}}, headers=self.headers())
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(self.client.get(path).json.get('skipped_dates'), ['2026-12-13'])
        # An ordinary editor save never discards independently saved occurrence exceptions.
        self.assertEqual(self.client.put(path, json={'name': 'Renamed'}, headers=self.headers()).status_code, 200)
        self.assertEqual(self.client.get(path).json.get('skipped_dates'), ['2026-12-13'])
        self.create(name='Special', repeating=False, date='2026-12-20', end_date=None)
        preview = self.client.get('/api/ui/events?month=2026-12').json
        same_time = [o for o in preview['occurrences'] if o['date'] == '2026-12-20']
        self.assertEqual(len(same_time), 2)
        self.assertTrue(all(o['overlap'] for o in same_time))
        self.assertEqual(self.client.put(path, json={'occurrence': {'date': '2026-12-13', 'skipped': False}}, headers=self.headers()).status_code, 200)
        self.assertEqual(self.client.get(path).json['skipped_dates'], [])

    def test_invalid_saves_never_change_persisted_file(self):
        ident = self.create()
        before = self.path.read_bytes()
        for changes in ({'end_date':'2026-12-01'}, {'end_date':'garbage'}, {'end_date':False}, {'date':'bad'}, {'day':'Funday'},
                        {'active':'false'}, {'times':'invalid'}, {'times':[True]},
                        {'occurrence':{'date':'2026-12-14','skipped':True}},
                        {'occurrence':{'date':'2026-12-13','skipped':'false'}}, {'skipped_dates': []}):
            response = self.client.put(f'/api/events/{ident}', json=changes, headers=self.headers())
            self.assertEqual(response.status_code, 400, (changes, response.json))
            self.assertEqual(self.path.read_bytes(), before)

    def test_two_simultaneous_date_skips_compose_without_lost_updates(self):
        from package.apps.calendar import storage
        ident = self.create()
        clients = [webui.app.test_client(), webui.app.test_client()]
        for client in clients:
            self.sign_in(1, client=client)
        at_save, release, second_started, second_done = (threading.Event() for _ in range(4))
        responses = []
        original = storage.save_events
        def paused_save(events, path):
            if threading.current_thread().name == 'first-calendar-writer':
                at_save.set()
                if not release.wait(5):
                    raise AssertionError('Test failed to release first save')
            return original(events, path)
        def write(index, selected):
            if index:
                second_started.set()
            response = clients[index].put(f'/api/events/{ident}',
                json={'occurrence':{'date':selected,'skipped':True}}, headers=self.headers(clients[index]))
            responses.append(response.status_code)
            if index:
                second_done.set()
        with patch.object(storage, 'save_events', side_effect=paused_save):
            first = threading.Thread(target=write, args=(0,'2026-12-13'), name='first-calendar-writer')
            second = threading.Thread(target=write, args=(1,'2026-12-20'))
            first.start()
            self.assertTrue(at_save.wait(5))
            second.start()
            try:
                self.assertTrue(second_started.wait(5))
                self.assertFalse(second_done.wait(.1))
            finally:
                release.set()
                first.join(5)
                second.join(5)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(responses, [200,200])
        self.assertEqual(self.client.get(f'/api/events/{ident}').json['skipped_dates'], ['2026-12-13','2026-12-20'])

    def test_bad_months_v1_and_invalid_creates_are_nonmutating(self):
        self.create()
        before = self.path.read_bytes()
        for month in ('2026-00', '2026-13', '2026-1', 'nonsense'):
            self.assertEqual(self.client.get('/api/ui/events?month=' + month).status_code, 400)
        for body in (None, [], [True], {'name':2}, {**self.payload, 'end_date':'2026-01-01'}):
            self.assertEqual(self.client.post('/api/ui/events', json=body, headers=self.headers()).status_code, 400)
            self.assertEqual(self.path.read_bytes(), before)
        response = self.client.get('/api/v1/ui/events?month=2026-12')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json['occurrences']), 4)

    def test_corrupt_storage_is_not_reported_as_an_empty_schedule(self):
        self.path.write_text('{broken')
        self.assertEqual(self.client.get('/api/ui/events?month=2026-12').status_code, 503)
        self.assertEqual(self.client.get('/api/ui/events').status_code, 503)
        self.assertEqual(self.path.read_text(), '{broken')

    def test_existing_permissions_csrf_origin_and_scheduler_denial(self):
        ident = self.create()
        path = f'/api/events/{ident}'
        payload = {'occurrence': {'date':'2026-12-13','skipped':True}}
        before = self.path.read_bytes()
        for headers in ({}, {'Origin':'http://localhost'}, {**self.headers(), 'Origin':'https://evil.invalid'}):
            self.assertEqual(self.client.put(path, json=payload, headers=headers).status_code, 403)
        self.sign_in(2)
        self.assertEqual(self.client.get('/api/ui/events?month=2026-12').status_code, 403)
        self.assertEqual(self.client.put(path, json=payload, headers=self.headers()).status_code, 403)
        with webui.app.test_request_context(path, method='PUT', json=payload):
            webui.g._tdeck_scheduler_principal = {'type':'scheduler'}
            self.assertEqual(webui.app.full_dispatch_request().status_code, 403)
        self.assertEqual(self.path.read_bytes(), before)
