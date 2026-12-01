"""Guarded layout fallback on real loopback MIDI and AH-Net peers."""
import unittest
from test_dlive import Desk, config, wait_for
from test_dlive_show import show
from pan_desk import PanDesk


class LayoutPanTests(unittest.TestCase):
    def make_mixer(self, channels=2, target_only=False):
        from dlive_show import import_layout
        from personal_mixes import validate_config
        from dlive import DLiveMixerClient, decode_level
        midi, ah = Desk(), PanDesk()
        self.addCleanup(midi.close)
        self.addCleanup(ah.close)
        cfg = config(midi.port)
        cfg.update(dlive_pan_enabled=True, dlive_pan_port=ah.port, dlive_stale_after=10,
                   dlive_request_interval=.025,
                   dlive_auxes=[dict(channel=2000+n, bus=n, stereo=True, enabled=True) for n in (1, 2, 3)],
                   dlive_channels=[dict(channel=n, enabled=True) for n in range(1, channels+1)])
        midi.level = 0
        for n, name in enumerate((b'Lower', b'Target', b'Upper')):
            midi.names[(5, 64+n)] = name + b'\0\0'
        ah.level_values = {}
        for aux, levels in ((1, (47, 87)), (2, (47, 0)), (3, (67, 107))):
            for c, value in enumerate(levels, 1):
                midi.send_levels[(c, 63+aux)] = value
                for slot in (2*(aux-1), 2*(aux-1)+1):
                    ah.level_values[(c, slot)] = 0 if value == 0 else round(32768 + decode_level(value)*256)
        mixer = DLiveMixerClient(validate_config(import_layout(cfg, show())))
        self.addCleanup(mixer.close)
        mixer.start()
        for n in ((2002,) if target_only else (2001, 2002, 2003)):
            mixer.request_aux_state(n)
        return mixer, midi, ah

    def test_fallback_missing_or_conflicting_evidence_denies_without_writes(self):
        import copy
        import time
        mixer, midi, ah = self.make_mixer(channels=4)
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        t = mixer.pan_transport
        with mixer.lock, t.lock:
            observed, levels = copy.deepcopy(t.observed), copy.deepcopy(mixer.observed)
            names = dict(mixer.name_observations)
            auxes = copy.deepcopy(mixer.auxes)
            layout = copy.deepcopy(mixer.config['dlive_show_layout'])
            cases = {
                'missing right target leg': lambda: t.observed.pop(('level', 1, 3)),
                'wrong right target level': lambda: t.observed.update({('level', 1, 3): (1, time.monotonic(), time.time())}),
                'off target with nonzero AH-Net legs': lambda: mixer.observed.update({(2002, 1): (-150, time.time())}),
                'stale target MIDI': lambda: mixer.observed.update({(2002, 1): (-30, time.time()-11)}),
                'missing anchor scan': lambda: t.observed.pop(('level', 1, 63)),
                'ambiguous anchor': lambda: t.observed.update({('level', c, s): observed[('level', c, 0)] for c in (1, 2) for s in (10, 11)}),
                'disabled upper anchor': lambda: mixer.auxes[2].update(enabled=False),
                'anchor wrong imported slot': lambda: mixer.auxes[2].update(pan_bus_slot=6),
                'fallback only upper anchor': lambda: mixer.observed.update({(2003, 2): (mixer.observed[(2003, 1)][0], time.time())}),
                'missing real target name': lambda: mixer.name_observations.pop((5, 65)),
                'changed anchor name': lambda: mixer.name_observations.update({(5, 66): ('Renamed', time.monotonic(), mixer.sock)}),
                'stale target name': lambda: mixer.name_observations.update({(5, 65): ('Target', time.monotonic()-11, mixer.sock)}),
                'old socket target name': lambda: mixer.name_observations.update({(5, 65): ('Target', time.monotonic(), object())}),
                'blank imported target name': lambda: mixer.config['dlive_show_layout']['names'].__setitem__(1, ''),
                'duplicate imported target name': lambda: mixer.config['dlive_show_layout']['names'].__setitem__(0, 'Target'),
                'contradictory sufficient direct data': lambda: mixer.observed.update({(2002, 2): (-10, time.time())}),
            }
            for name, mutate in cases.items():
                with self.subTest(name=name):
                    mutate()
                    with self.assertRaises(ValueError):
                        t._guard(2002, 1)
                    t.observed = copy.deepcopy(observed)
                    mixer.observed = copy.deepcopy(levels)
                    mixer.name_observations = dict(names)
                    mixer.auxes = copy.deepcopy(auxes)
                    mixer.config['dlive_show_layout'] = copy.deepcopy(layout)
        self.assertEqual(ah.writes, [])

    def test_fallback_ignored_setter_remains_unconfirmed_without_replay(self):
        mixer, midi, ah = self.make_mixer(target_only=True)
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        ah.accept_writes = False
        with self.assertRaises(TimeoutError):
            mixer.set_pan(2002, 1, 1)
        self.assertEqual(len(ah.writes), 1)
        field = mixer.aux_state(2002)['channels'][0]
        self.assertEqual(field['pan'], .5)
        self.assertIn('unconfirmed', field['panLastError'])

    def test_equal_and_off_target_levels_and_both_stereo_alias_members(self):
        from dlive import decode_level
        mixer, midi, ah = self.make_mixer(channels=4)
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        for value in (47, 0):
            for c in (1, 2):
                midi.send_levels[(c, 65)] = value
                for s in (2, 3):
                    ah.level_values[(c, s)] = 0 if value == 0 else round(32768 + decode_level(value)*256)
            wait_for(lambda: mixer.observed[(2002, 1)][0] == decode_level(value) and
                     mixer.aux_state(2002)['channels'][0]['panAvailable'], 5)
            self.assertEqual(mixer.set_pan(2002, 1, 1), 1)
        ah.flags.update({3: 0, 4: 0})
        wait_for(lambda: mixer.pan_transport._value(('flag', 3)) == 0 and mixer.pan_transport._value(('flag', 4)) == 0, 5)
        for channel in (3, 4):
            self.assertEqual(mixer.set_pan(2002, channel, 0), 0)
        self.assertEqual(len(ah.writes), 4)
        self.assertEqual(ah.writes[-1][7:9], ah.writes[-2][7:9])

    def test_explicit_close_clears_session_tagged_name_observations(self):
        mixer, midi, ah = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        self.assertTrue(mixer.name_observations)
        mixer.close()
        from dlive import HEADER
        mixer._receive(HEADER + bytes([5, 2, 65]) + b'LateName\xf7')
        self.assertEqual(mixer.name_observations, {})

    def test_reconnect_does_not_authorize_using_retained_display_names(self):
        import socket
        mixer, midi, ah = self.make_mixer(target_only=True)
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        old = mixer.sock
        midi.names[(5, 65)] = None
        old.shutdown(socket.SHUT_RDWR)
        wait_for(lambda: mixer.sock is not None and mixer.sock is not old, 5)
        wait_for(lambda: mixer.pan_transport.primed, 8)
        self.assertEqual(mixer.names[(5, 65)], 'Target')
        self.assertNotIn((5, 65), mixer.name_observations)
        self.assertFalse(mixer.aux_state(2002)['channels'][0]['panAvailable'])
        with self.assertRaises(ValueError):
            mixer.set_pan(2002, 1, 1)
        midi.names[(5, 65)] = b'Target'
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 6)
        self.assertEqual(ah.writes, [])

    def test_name_change_cancels_pending_confirmation_without_replay(self):
        import threading
        from dlive import HEADER
        mixer, midi, ah = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        ah.accept_writes = False
        errors = []
        def write():
            try:
                mixer.set_pan(2002, 1, 1)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=write)
        thread.start()
        try:
            wait_for(lambda: bool(ah.writes))
            mixer._receive(HEADER + bytes([5, 2, 65]) + b'Changed\xf7')
            thread.join(.4)
            self.assertFalse(thread.is_alive(), 'Semantic name change left old confirmation waiting')
            self.assertIsInstance(errors[0], ValueError)
        finally:
            thread.join(3)
        self.assertEqual(len(ah.writes), 1)

    def test_queued_canonical_target_change_refuses_without_retargeting_f0(self):
        from collections import deque
        import time
        mixer, midi, ah = self.make_mixer(channels=4)
        wait_for(lambda: mixer.aux_state(2002)['channels'][3]['panAvailable'], 8)
        transport = mixer.pan_transport
        class HeldQueue(deque):
            def append(inner, command):
                # Exact enqueue seam: other independent references remain 1/2.
                for c in (3, 4):
                    transport.observed[('flag', c)] = (0, time.monotonic(), time.time())
                super().append(command)
        transport.queue = HeldQueue()
        with self.assertRaisesRegex(ValueError, 'identity changed|target changed'):
            mixer.set_pan(2002, 4, 1)
        self.assertEqual(ah.writes, [])

    def test_queued_name_aba_cancels_but_same_name_refresh_is_not_new_identity(self):
        from collections import deque
        from dlive import HEADER
        mixer, midi, ah = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        epoch = mixer.name_epoch
        mixer._receive(HEADER + bytes([5, 2, 65]) + b'Target\0\xf7')
        self.assertEqual(mixer.name_epoch, epoch)
        class HeldQueue(deque):
            def append(inner, command):
                mixer._receive(HEADER + bytes([5, 2, 65]) + b'Changed\xf7')
                mixer._receive(HEADER + bytes([5, 2, 65]) + b'Target\xf7')
                super().append(command)
        mixer.pan_transport.queue = HeldQueue()
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            mixer.set_pan(2002, 1, 1)
        self.assertEqual(ah.writes, [])

    def test_only_target_demand_keeps_internal_anchor_reads_fresh_past_freshness(self):
        import time
        mixer, midi, ah = self.make_mixer(target_only=True)
        mixer.demand_ttl = 1.0
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        end = time.monotonic() + 11
        while time.monotonic() < end:
            state = mixer.aux_state(2002)
            self.assertEqual(state['aux']['channel'], 2002)
            self.assertTrue(state['channels'][0]['panAvailable'], state['channels'][0]['panReadiness'])
            time.sleep(.1)
        self.assertEqual(mixer.set_pan(2002, 1, 1), 1)
        self.assertEqual(len(ah.writes), 1)

    def test_single_input_target_uses_two_other_bracketing_direct_anchors(self):
        mixer, midi, ah = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 8)
        state = mixer.aux_state(2002)['channels'][0]
        self.assertIn('model-based', state['panReadiness'])
        self.assertEqual(mixer.set_pan(2002, 1, 1), 1)
        self.assertEqual(len(ah.writes), 1)
        self.assertEqual(ah.writes[0][7:9], bytes.fromhex('1b72'))
