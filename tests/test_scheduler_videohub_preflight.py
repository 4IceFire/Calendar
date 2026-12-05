"""Allocation exhaustion and redacted preflight failures before any writes."""
from unittest.mock import patch
import test_scheduler_videohub_images as fixture


class SchedulerVideoHubPreflightTests(fixture.SchedulerVideoHubImageTests):
    def test_three_exclusive_images_two_players_reject_before_numeric_writes(self):
        self.backend.upsert_preset(self.cfg, {'id': self.preset['id'], 'name': 'Exhaust capacity', 'routes': [
            {'output': 1, 'routing_preset': self.source['id']},
            {'output': 2, 'input': 7},
            {'output': 3, 'routing_preset': self.source['id']},
            {'output': 4, 'routing_preset': self.source['id']}]})
        before = list(self.hub.routing)
        self.assertTrue(self.scheduler._handle_trigger(self.job()))
        outcome = self.terminal()
        self.assertEqual(outcome['status'], 'failed')
        self.assertEqual(outcome['code'], 'preflight_failed')
        self.assertFalse(outcome['partial'])
        self.assertEqual(outcome['imagesCompleted'], 0)
        self.assertEqual(self.hub.routing, before)
        self.assertEqual(self.hub.writes, [])
        self.assertEqual(self.media.calls, [])
        self.actions.assert_not_called()

    def test_preflight_device_read_error_is_redacted_in_scheduler_audit(self):
        with patch.object(self.hub, 'get_routing_state_strict', side_effect=OSError('PRIVATE-DEVICE-BODY-SECRET')):
            self.assertTrue(self.scheduler._handle_trigger(self.job()))
            outcome = self.terminal()
        self.assertEqual(outcome['status'], 'failed')
        self.assertFalse(outcome['partial'])
        self.assertEqual(outcome['code'], 'preflight_failed')
        self.assertEqual(self.hub.writes, [])
        self.assertEqual(self.media.calls, [])
        self.assertNotIn('PRIVATE-DEVICE-BODY-SECRET', str(self.log.call_args_list))
        terminal = [c for c in self.log.call_args_list if c.args[0] == 'videohub.preset.apply']
        self.assertEqual(len(terminal), 1)
        self.assertEqual(terminal[0].kwargs['status'], 'failure')
        self.assertEqual(terminal[0].kwargs['details']['code'], 'preflight_failed')
        self.actions.assert_not_called()


for _name in dir(fixture.SchedulerVideoHubImageTests):
    if _name.startswith('test_'):
        setattr(SchedulerVideoHubPreflightTests, _name, None)
