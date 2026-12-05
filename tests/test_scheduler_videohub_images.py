"""Typed calendar VideoHub image execution through the real fake-device coordinator."""
import time
from datetime import date, datetime, time as civil_time
from unittest.mock import patch

from package.apps.calendar.models import Event, TimeOfTrigger, TriggerJob, TypeofTime, WeekDay
from package.apps.calendar.scheduler import ClockScheduler
import test_videohub_companion_images as fixture


class SchedulerVideoHubImageTests(fixture.CompanionImageTests):
    def setUp(self):
        super().setUp()
        self.scheduler = ClockScheduler(internal_action_executor=self.webui._execute_scheduler_internal_action)
        self.scheduler_log = self.stack.enter_context(
            patch('package.apps.calendar.scheduler._activity_log_scheduler_event'))

    def job(self, selection=None, kind='videohub_preset'):
        trigger = TimeOfTrigger(0, TypeofTime.AT, uid='image-cue', actionType=kind,
                                preset_action=selection or {'preset': self.preset['id']})
        event = Event('Fixture service', 41, WeekDay.Saturday, date(2026, 12, 5),
                      civil_time(14, 40), False, [trigger])
        occurrence = datetime(2026, 12, 5, 14, 40)
        return TriggerJob(occurrence, event, occurrence, 0, trigger)

    def terminal(self):
        self.assertEqual(len(self.webui._videohub_image_jobs), 1)
        identity, (_, _, manager) = next(iter(self.webui._videohub_image_jobs.items()))
        deadline = time.monotonic() + 3
        while manager.active_job() is not None and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertIsNone(manager.active_job(), 'Coordinator did not terminate')
        return manager.get_job(identity)

    def test_two_images_do_not_clobber_first_or_keep_on_second_load_failure(self):
        self.backend.upsert_preset(self.cfg, {'id': self.preset['id'], 'name': 'Two images', 'routes': [
            {'output': 1, 'routing_preset': self.source['id']}, {'output': 2, 'input': 7},
            {'output': 3, 'input': None}, {'output': 4, 'routing_preset': self.source['id']}]})
        def fail_second():
            if len(self.media.calls) == 2:
                self.media.failure = 'second load failed'
        self.media.before_complete = fail_second
        self.assertTrue(self.scheduler._handle_trigger(self.job()))
        job = self.terminal()
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(job['imagesCompleted'], 1)
        self.assertTrue(job['partial'])
        self.assertEqual(self.hub.routing, [5, 7, 3, 4])
        self.assertEqual([call['player'] for call in self.media.calls], [2, 4])
        self.actions.assert_not_called()

    def test_image_job_owner_cannot_be_polled_by_browser_token_or_generic_scheduler(self):
        self.assertTrue(self.scheduler._handle_trigger(self.job()))
        job = self.terminal()
        path = f"/api/videohub/presets/{self.preset['id']}/jobs/{job['id']}"
        self.assertEqual(self.client.get(path).status_code, 403)
        _, headers = self.token()
        self.assertEqual(self.other.get(path, headers=headers).status_code, 403)
        self.assertFalse(self.webui._execute_scheduler_internal_action({'method': 'GET', 'path': path}, self.job()))

    def test_invalid_typed_jobs_and_selections_cannot_mint_capability(self):
        dispatch = self.webui._execute_scheduler_internal_action
        payload = {'actionType': 'videohub_preset', 'preset_action': {'preset': self.preset['id']}}
        self.assertFalse(dispatch(payload))
        for value in (True, False, '1', 1.0, 0, -1, [], {}, None):
            with self.subTest(preset=value):
                job = self.job({'preset': value})
                self.assertFalse(dispatch({'actionType': 'videohub_preset', 'preset_action': {'preset': value}}, job))
                self.assertFalse(self.scheduler._handle_trigger(job))
        for change in ('index_bool', 'index_negative', 'index_other', 'trigger_other', 'disabled',
                       'inactive', 'selection_mismatch', 'generic_job', 'bool_saved_id'):
            with self.subTest(change=change):
                job = self.job()
                candidate = {'actionType': 'videohub_preset', 'preset_action': {'preset': self.preset['id']}}
                if change == 'index_bool': job.trigger_index = False
                if change == 'index_negative': job.trigger_index = -1
                if change == 'index_other': job.trigger_index = 1
                if change == 'trigger_other': job.event.times = []
                if change == 'disabled': job.trigger.enabled = False
                if change == 'inactive': job.event.active = False
                if change == 'selection_mismatch': candidate['preset_action']['preset'] = self.preset['id'] + 1
                if change == 'generic_job': job.trigger.actionType = 'api'
                if change == 'bool_saved_id': job.trigger.preset_action['preset'] = True
                self.assertFalse(dispatch(candidate, job))
        self.assertFalse(dispatch({**payload, 'outputs': [1]}, self.job()))
        self.assertEqual(self.hub.writes, [])
        self.assertEqual(self.media.calls, [])
        self.assertEqual(self.webui._videohub_image_jobs, {})

    def test_generic_api_direct_http_and_nested_actions_have_no_image_capability(self):
        dispatch = self.webui._execute_scheduler_internal_action
        action = {'method': 'POST', 'path': self.path,
                  'body': {'actionType': 'videohub_preset', 'preset_action': {'preset': self.preset['id']},
                           '_tdeck_scheduler_principal': {'type': 'scheduler'}}}
        for job in (None, self.job(kind='api'), self.job()):
            self.assertFalse(dispatch(action, job))
        response = self.other.post(self.path, json=action['body'], headers={'X-TDeck-Scheduler': 'true'})
        self.assertEqual(response.status_code, 401)
        self.assertFalse(self.dispatch_action({**action, 'label': 'Nested'}, self.source, {'source': 'system'}))
        self.assertEqual(self.other.post('/api/v1' + self.path[4:], json=action['body']).status_code, 401)
        self.assertEqual(self.hub.writes, [])
        self.assertEqual(self.media.calls, [])
        self.actions.assert_not_called()

    def test_preflight_invalid_images_and_missing_preset_have_zero_writes_and_safe_codes(self):
        from contextlib import nullcontext
        original = self.library.get
        for kind in ('disabled', 'deleted', 'temporary', 'missing_metadata', 'missing_file'):
            with self.subTest(kind=kind):
                source = self.store.save({'name': 'Invalid', 'media_id': self.image['id'],
                                          'enabled': kind != 'disabled'})
                self.backend.upsert_preset(self.cfg, {'id': self.preset['id'], 'name': 'Invalid', 'routes': [
                    {'output': 2, 'input': 7}, {'output': 1, 'routing_preset': source['id']}]})
                if kind == 'deleted': self.store.delete(source['id'], source['revision'])
                if kind == 'temporary':
                    context = patch.object(self.library, 'get', side_effect=lambda identity: {**original(identity), 'temporary': True})
                elif kind == 'missing_metadata':
                    context = patch.object(self.library, 'get', side_effect=KeyError('private-backend-response'))
                elif kind == 'missing_file':
                    context = patch.object(self.library, 'asset_status', return_value={'file_missing': True})
                else:
                    context = nullcontext()
                with context:
                    self.assertFalse(self.scheduler._handle_trigger(self.job()))
        self.assertFalse(self.scheduler._handle_trigger(self.job({'preset': 99999})))
        rejected = [c for c in self.log.call_args_list if c.args[0] == 'scheduler.videohub.rejected']
        self.assertEqual(len(rejected), 6)
        self.assertTrue(all(c.kwargs['details']['http_status'] in (400, 404) for c in rejected))
        self.assertTrue(all(c.kwargs['details']['code'] in ('invalid_preset_or_image', 'not_found') for c in rejected))
        self.assertNotIn('private-backend-response', str(rejected))
        self.assertEqual(self.hub.writes, [])
        self.assertEqual(self.media.calls, [])
        self.assertEqual(self.webui._videohub_image_jobs, {})

    def test_scheduler_start_error_logs_only_fixed_status_and_code(self):
        with patch.object(self.library, 'get', side_effect=ValueError('private-server-response-secret')):
            self.assertFalse(self.scheduler._handle_trigger(self.job()))
        self.assertNotIn('private-server-response-secret', str(self.log.call_args_list))
        rejected = [c for c in self.log.call_args_list if c.args[0] == 'scheduler.videohub.rejected']
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0].kwargs['details']['code'], 'invalid_preset_or_image')
        self.assertEqual(self.hub.writes, [])
        self.assertEqual(self.media.calls, [])

    def test_busy_reservation_rejects_before_device_factory(self):
        from media_routing import video_routing_guard
        with video_routing_guard(), patch.object(self.webui, 'get_videohub_client_from_config') as factory:
            self.assertFalse(self.scheduler._handle_trigger(self.job()))
            factory.assert_not_called()
        record = [c for c in self.log.call_args_list if c.args[0] == 'scheduler.videohub.rejected'][-1]
        self.assertEqual(record.kwargs['details']['http_status'], 409)
        self.assertEqual(record.kwargs['details']['code'], 'busy')
        self.assertEqual(self.media.calls, [])
        self.assertEqual(self.hub.writes, [])

    def test_numeric_only_success_and_readback_failure_keep_synchronous_behavior(self):
        self.backend.upsert_preset(self.cfg, {'id': self.preset['id'], 'name': 'Numeric', 'routes': [
            {'output': 2, 'input': 7}, {'output': 3, 'input': None}]})
        self.assertTrue(self.scheduler._handle_trigger(self.job()))
        self.assertEqual(self.hub.routing, [1, 7, 3, 4])
        self.assertEqual(self.webui._videohub_image_jobs, {})
        self.hub.fail_readback = True
        self.hub.routing[1] = 2
        self.assertFalse(self.scheduler._handle_trigger(self.job()))
        self.assertEqual(self.media.calls, [])
        self.actions.assert_not_called()

    def test_acceptance_is_info_and_later_failure_is_partial_without_replay_or_raw_error(self):
        self.media.immediate = False
        self.assertTrue(self.scheduler._handle_trigger(self.job()))
        deadline = time.monotonic() + 2
        while self.media.callback is None and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertIsNotNone(self.media.callback)
        self.assertEqual(self.scheduler_log.call_args.kwargs['status'], 'info')
        self.assertFalse(any(c.args[0] == 'videohub.preset.apply' for c in self.log.call_args_list))
        self.media.failure = 'sensitive-server-body-secret'
        self.media.complete()
        outcome = self.terminal()
        self.assertEqual(outcome['status'], 'failed')
        self.assertTrue(outcome['partial'])
        self.assertEqual(self.hub.routing, [1, 7, 3, 4])
        self.assertEqual(len(self.media.calls), 1)
        self.actions.assert_not_called()
        terminal = [c for c in self.log.call_args_list if c.args[0] == 'videohub.preset.apply']
        self.assertEqual(len(terminal), 1)
        self.assertEqual(terminal[0].kwargs['status'], 'failure')
        self.assertEqual(terminal[0].kwargs['source'], 'scheduler')
        self.assertEqual(terminal[0].kwargs['details'].get('code'), 'partial_failure')
        self.assertNotIn('sensitive-server-body-secret', str(self.log.call_args_list))

    def test_shared_player_refusal_happens_before_numeric_writes(self):
        self.hub.routing = [1, 5, 6, 4]
        self.backend.upsert_preset(self.cfg, {'id': self.preset['id'], 'name': 'Shared', 'routes': [
            {'output': 1, 'routing_preset': self.source['id']}, {'output': 4, 'input': 7}]})
        self.assertTrue(self.scheduler._handle_trigger(self.job()))
        self.assertEqual(self.terminal()['status'], 'failed')
        self.assertEqual(self.hub.writes, [])
        self.assertEqual(self.hub.routing, [1, 5, 6, 4])
        self.assertEqual(self.media.calls, [])
        self.actions.assert_not_called()

    def test_queued_job_captures_clients_config_resources_and_attribution(self):
        import threading
        from media_routing import MediaRoutingManager
        from test_videohub_ignore import FakeVideoHub
        from test_media_routing import FakeMedia
        entered, release = threading.Event(), threading.Event()
        original = MediaRoutingManager._run_batch
        def held(manager, *args):
            entered.set()
            if not release.wait(3):
                raise AssertionError('Fixture release timed out')
            return original(manager, *args)
        hub_a, media_a = self.hub, self.media
        hub_b, media_b = FakeVideoHub(), FakeMedia()
        current = [hub_a, media_a]
        # Both real factories are deliberately mutable, as during config reload.
        with patch.object(self.webui, 'get_videohub_client_from_config', side_effect=lambda *a, **k: current[0]), \
                patch('package.apps.videohub.app.get_videohub_client_from_config', side_effect=lambda *a, **k: current[0]), \
                patch('atem_media.get_atem_media_manager', side_effect=lambda *a, **k: current[1]), \
                patch.object(MediaRoutingManager, '_run_batch', held):
            try:
                job = self.job()
                self.assertTrue(self.scheduler._handle_trigger(job))
                self.assertTrue(entered.wait(1))
                current[:] = [hub_b, media_b]
                self.cfg['videohub_ip'] = '192.0.2.99'
                self.cfg['atem_media_destinations'] = []
                self.backend.upsert_preset(self.cfg, {'id': self.preset['id'], 'name': 'Changed',
                    'routes': [{'output': 4, 'input': 8}]})
                self.store.save({'name': 'Disabled later', 'media_id': self.image['id'], 'enabled': False},
                                self.source['id'], self.source['revision'])
                job.event.id = 99
                job.trigger.uid = 'changed-after-admission'
                self.login(3)
            finally:
                release.set()
            outcome = self.terminal()
        self.assertEqual(outcome['status'], 'succeeded', outcome)
        self.assertEqual(hub_a.routing, [5, 7, 3, 4])
        self.assertEqual(len(media_a.calls), 1)
        self.assertEqual(hub_b.writes, [])
        self.assertEqual(media_b.calls, [])
        record = [c for c in self.log.call_args_list if c.args[0] == 'videohub.preset.apply'][0]
        self.assertEqual(record.kwargs['source'], 'scheduler')
        self.assertEqual(record.kwargs['actor_username'], 'Scheduler')
        self.assertEqual(record.kwargs['details']['event_id'], 41)
        self.assertEqual(record.kwargs['details']['trigger_uid'], 'image-cue')

    def test_typed_mixed_preset_reaches_real_coordinator_terminal_success(self):
        self.assertTrue(self.scheduler._handle_trigger(self.job()))
        job = self.terminal()
        self.assertEqual(job['status'], 'succeeded', job)
        self.assertEqual(job['imagesCompleted'], 1)
        self.assertEqual(self.hub.routing, [5, 7, 3, 4])
        self.assertEqual(self.media.calls, [{'media_id': self.image['id'], 'player': 2}])
        self.assertEqual(self.hub.writes, [{'routes': [(1, 6)], 'monitoring': False}])
        self.actions.assert_not_called()
        records = [c for c in self.log.call_args_list if c.args[0] == 'videohub.preset.apply']
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].kwargs['source'], 'scheduler')
        self.assertEqual(records[0].kwargs['details']['event_id'], 41)
        self.assertEqual(records[0].kwargs['details']['id'], job['id'])
        self.assertEqual(records[0].kwargs['status'], 'success')
        self.assertEqual(self.scheduler_log.call_args.kwargs['status'], 'info')


# Reuse setup/helpers, not the inherited Companion/browser test methods.
for _name in dir(fixture.CompanionImageTests):
    if _name.startswith('test_'):
        setattr(SchedulerVideoHubImageTests, _name, None)
