"""Calendar date exceptions on real storage and scheduler; no hardware."""
import heapq
import json
import tempfile
import unittest
from datetime import date, datetime, time
from pathlib import Path
from unittest.mock import patch
from package.apps.calendar import storage, utils
from package.apps.calendar.models import Event, TimeOfTrigger, TypeofTime, WeekDay
from package.apps.calendar.scheduler import ClockScheduler, next_weekly_occurrence, push_triggers_for_occurrence


class CalendarDateTests(unittest.TestCase):
    def event(self):
        return Event('Service', 41, WeekDay.Sunday, date(2026, 12, 6), time(10), True,
                     [TimeOfTrigger(0, TypeofTime.AT, 'location/1/0/1/press', uid='stable-cue')])

    def test_skipped_date_is_not_queued_and_reinstatement_restores_it(self):
        event = self.event()
        event.skipped_dates = [date(2026, 12, 13)]
        self.assertEqual(next_weekly_occurrence(event, datetime(2026, 12, 7)), datetime(2026, 12, 20, 10))
        jobs = []
        push_triggers_for_occurrence(jobs, event, datetime(2026, 12, 13, 10), datetime(2026, 12, 7))
        self.assertEqual(jobs, [])
        event.skipped_dates = []
        self.assertEqual(next_weekly_occurrence(event, datetime(2026, 12, 7)), datetime(2026, 12, 13, 10))

    def test_storage_retains_date_bounds_exceptions_and_trigger_identity(self):
        event = self.event()
        event.end_date = date(2026, 12, 27)
        event.skipped_dates = [date(2026, 12, 13)]
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'events.json')
            storage.save_events([event], path)
            storage._events_cache.clear()  # prove disk round-trip, not the warm object cache
            loaded = storage.load_events(path)[0]
            self.assertEqual(loaded.end_date, event.end_date)
            self.assertEqual(loaded.skipped_dates, event.skipped_dates)
            self.assertEqual(loaded.id, 41)
            self.assertEqual(loaded.times[0].to_dict(), event.times[0].to_dict())

    def test_queue_rollover_skips_excluded_week_and_stops_at_end(self):
        event = self.event()
        event.end_date = date(2026, 12, 20)
        event.skipped_dates = [date(2026, 12, 13)]
        with patch.object(utils, 'get_companion', return_value=None):
            scheduler = ClockScheduler()
        scheduler._reload_needed = False
        push_triggers_for_occurrence(scheduler._heap, event, datetime(2026, 12, 6, 10), datetime(2026, 12, 6, 9))
        with patch.object(scheduler, '_handle_trigger', return_value=True):
            self.assertEqual(scheduler._fire_due_jobs(now=datetime(2026, 12, 6, 10)), 1)
            self.assertEqual(scheduler._heap[0].occurrence, datetime(2026, 12, 20, 10))
            self.assertEqual(scheduler._fire_due_jobs(now=datetime(2026, 12, 20, 10)), 1)
        self.assertEqual(scheduler._heap, [])

    def test_failed_write_keeps_original_bytes_and_cached_schedule(self):
        event = self.event()
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'events.json')
            storage.save_events([event], path)
            before = Path(path).read_bytes()
            event.skipped_dates = [date(2026, 12, 13)]
            def failed_dump(data, stream, **kwargs):
                stream.write('partial')
                raise OSError('Synthetic disk failure')
            with patch.object(storage.json, 'dump', side_effect=failed_dump), self.assertRaises(OSError):
                storage.save_events([event], path)
            self.assertEqual(Path(path).read_bytes(), before)
            self.assertEqual(storage.load_events(path)[0].skipped_dates, [])

    def test_saved_skip_blocks_already_queued_job_before_watcher_poll(self):
        event = self.event()
        with tempfile.TemporaryDirectory() as directory, patch.object(utils, 'get_companion', return_value=None), patch.object(utils, 'get_project_path', side_effect=lambda name: Path(directory) / name):
            path = str(Path(directory) / 'events.json')
            storage.save_events([event], path)
            scheduler = ClockScheduler(path)
            with patch('package.apps.calendar.scheduler.datetime') as clock:
                clock.now.return_value = datetime(2026, 12, 6, 9)
                # Scheduling helper needs the actual datetime.combine constructor.
                clock.combine = datetime.combine
                scheduler._rebuild_schedule()
            scheduler._reload_needed = False
            event.skipped_dates = [date(2026, 12, 6)]
            storage.save_events([event], path)
            with patch.object(scheduler, '_handle_trigger', return_value=True) as handler:
                self.assertEqual(scheduler._fire_due_jobs(now=datetime(2026, 12, 6, 10)), 0)
                handler.assert_not_called()
                self.assertIsNone(scheduler._last_trigger_at)

    def test_skipping_queued_series_does_not_cancel_same_time_special(self):
        event = self.event()
        special = self.event()
        special.id = 42
        special.repeating = False
        special.times[0].uid = 'special-cue'
        with tempfile.TemporaryDirectory() as directory, patch.object(utils, 'get_companion', return_value=None), patch.object(utils, 'get_project_path', side_effect=lambda name: Path(directory) / name):
            path = str(Path(directory) / 'events.json')
            storage.save_events([event, special], path)
            scheduler = ClockScheduler(path)
            with patch('package.apps.calendar.scheduler.datetime') as clock:
                clock.now.return_value = datetime(2026, 12, 6, 9)
                clock.combine = datetime.combine
                scheduler._rebuild_schedule()
            scheduler._reload_needed = False
            scheduler._heap.sort(key=lambda job: job.event.id)
            event.skipped_dates = [date(2026, 12, 6)]
            storage.save_events([event, special], path)
            with patch.object(scheduler, '_handle_trigger', return_value=True) as handler:
                self.assertEqual(scheduler._fire_due_jobs(now=datetime(2026, 12, 6, 10)), 1)
                self.assertEqual(handler.call_args.args[0].event.id, 42)

    def test_special_and_recurring_events_execute_independently(self):
        event = self.event()
        special = self.event()
        special.id = 42
        special.repeating = False
        special.name = 'Special'
        special.times[0].uid = 'special-cue'
        with tempfile.TemporaryDirectory() as directory, patch.object(utils, 'get_companion', return_value=None), patch.object(utils, 'get_project_path', side_effect=lambda name: Path(directory) / name):
            path = str(Path(directory) / 'events.json')
            storage.save_events([event, special], path)
            scheduler = ClockScheduler(path)
            with patch('package.apps.calendar.scheduler.datetime') as clock:
                clock.now.return_value = datetime(2026, 12, 6, 9)
                clock.combine = datetime.combine
                scheduler._rebuild_schedule()
            scheduler._reload_needed = False
            with patch.object(scheduler, '_handle_trigger', return_value=True) as handler:
                self.assertEqual(scheduler._fire_due_jobs(now=datetime(2026, 12, 6, 10)), 2)
                self.assertEqual({call.args[0].event.id for call in handler.call_args_list}, {41,42})
            self.assertEqual(len(scheduler._heap), 1)  # only the recurring event continues

    def test_exceptions_follow_original_dates_after_series_changes(self):
        event = self.event()
        event.skipped_dates = [date(2026, 12, 13)]
        event.day = WeekDay.Monday
        self.assertFalse(event.occurs_on(date(2026, 12, 13), include_skipped=True))
        self.assertTrue(event.occurs_on(date(2026, 12, 14)))
        event.day = WeekDay.Sunday
        self.assertFalse(event.occurs_on(date(2026, 12, 13)))
        event.active = False
        self.assertIsNone(next_weekly_occurrence(event, datetime(2026, 12, 7)))

    def test_legacy_defaults_assign_stable_ids_on_first_read(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'events.json'
            path.write_text(json.dumps([{'name':'Legacy', 'day':'Sunday', 'date':'2020-01-01',
                'time':'10:00:00', 'repeating':True, 'times':[{'typeOfTrigger':'AT','minutes':0,'buttonURL':'location/1/0/1/press'}]}]))
            first = storage.load_events(str(path))[0]
            storage._events_cache.clear()
            second = storage.load_events(str(path))[0]
            self.assertEqual(first.id, second.id)
            self.assertTrue(first.times[0].uid)
            self.assertEqual(first.times[0].uid, second.times[0].uid)
            self.assertIsNone(second.end_date)
            self.assertEqual(second.skipped_dates, [])
            self.assertEqual(next_weekly_occurrence(second, datetime(2026, 12, 7)), datetime(2026, 12, 13, 10))

    def test_end_date_inclusive_and_after_midnight_cues_follow_occurrence(self):
        event = self.event()
        event.end_date = date(2026, 12, 6)
        event.times = [TimeOfTrigger(900, TypeofTime.AFTER)]
        self.assertEqual(next_weekly_occurrence(event, datetime(2026, 12, 7)), datetime(2026, 12, 6, 10))
        event.skipped_dates = [date(2026, 12, 6)]
        self.assertIsNone(next_weekly_occurrence(event, datetime(2026, 12, 7)))
