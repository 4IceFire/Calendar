"""Production-default 128-input AH-Net capacity and observer bounds."""
import time
import unittest
from test_dlive import Desk, config, wait_for
from pan_desk import PanDesk


class PanCapacityTests(unittest.TestCase):
    def _capacity(self, aux_count, distinct_pairs=False):
        from dlive import DLiveMixerClient
        midi, ah = Desk(), PanDesk()
        self.addCleanup(midi.close)
        self.addCleanup(ah.close)
        cfg = config(midi.port)
        cfg.update(dlive_pan_enabled=True, dlive_pan_port=ah.port,
                   dlive_stale_after=10, dlive_request_interval=.025)
        cfg['dlive_channels'] = [dict(channel=n, enabled=True) for n in range(1, 129)]
        cfg['dlive_auxes'] = [dict(channel=2002+i, bus=2+i, stereo=True, enabled=True,
                                   pan_bus_slot=2*i) for i in range(aux_count)]
        ah.level_values = {}
        if distinct_pairs:
            midi.level = 0
        for index, aux in enumerate(cfg['dlive_auxes']):
            pair = (2*index+1, 2*index+2) if distinct_pairs else (1, 2)
            for channel, value in zip(pair, (20+8*index, 60+8*index)):
                midi.send_levels[(channel, 0x40 + aux['bus'] - 1)] = value
                raw = round(32768 + (value * 64 / 127 - 54) * 256)
                for slot in (2*index, 2*index+1):
                    ah.level_values[(channel, slot)] = raw
        mixer = DLiveMixerClient(cfg)
        self.addCleanup(mixer.close)
        mixer.start()
        maximum_read = 0
        def ready():
            nonlocal maximum_read
            start = time.monotonic()
            states = [mixer.aux_state(a['channel']) for a in cfg['dlive_auxes']]
            maximum_read = max(maximum_read, time.monotonic()-start)
            return all(c['panAvailable'] and c['pan'] == .5 for s in states for c in s['channels'])
        wait_for(ready, 12)
        # Real default freshness, no accelerated loop or widened expiry.
        end = time.monotonic() + 11
        while time.monotonic() < end:
            self.assertTrue(ready(), 'Healthy 128-input/six-AUX pan proof expired')
            time.sleep(.2)
        transport = mixer.pan_transport
        with transport.lock:
            scanned_inputs = {key[1] for key in transport.by_key if key[0] == 'level'}
            binding_count = len(transport.bindings)
        expected = set(range(1, 2*aux_count+1)) if distinct_pairs else {1, 2}
        self.assertEqual(scanned_inputs, expected)
        self.assertLessEqual(binding_count, 128 + 128*aux_count + 64*len(expected))
        self.assertLess(maximum_read, .5)
        self.assertEqual(mixer.set_pan(2002, 128, 1), 1)
        self.assertEqual(len(ah.writes), 1)
        self.assertEqual(int.from_bytes(ah.writes[0][3:5], 'big'), 61)
        print('PAN CAPACITY 128 inputs /', aux_count, 'AUXes: references=', sorted(scanned_inputs),
              'bindings=', binding_count, 'max all-AUX state read seconds=', maximum_read)

    def test_128_inputs_six_auxes_remain_fresh_beyond_production_stale_window(self):
        self._capacity(6)

    def test_128_inputs_two_auxes_keep_production_freshness(self):
        self._capacity(2)

    def test_128_inputs_six_auxes_with_twelve_independent_fingerprint_inputs(self):
        self._capacity(6, distinct_pairs=True)

    def test_128_inputs_six_aux_layout_fallback_only_target_demand_stays_fresh(self):
        from dlive import DLiveMixerClient, decode_level
        from dlive_show import import_layout
        from test_dlive_show import show
        midi, ah = Desk(), PanDesk()
        self.addCleanup(midi.close)
        self.addCleanup(ah.close)
        cfg = config(midi.port)
        cfg.update(dlive_pan_enabled=True, dlive_pan_port=ah.port, dlive_stale_after=10,
                   dlive_request_interval=.025, dlive_channels=[dict(channel=c) for c in range(1,129)],
                   dlive_auxes=[dict(channel=2000+n, bus=n, stereo=True) for n in range(1,7)])
        midi.level = 0
        ah.level_values = {}
        names = tuple('Aux'+str(n) for n in range(1,7))
        for n in range(1,7):
            midi.names[(5,63+n)] = names[n-1].encode()
            pair = ((1, 47),) if n == 3 else ((2*n-1, 20+8*n), (2*n, 60+8*n))
            for c, value in pair:
                midi.send_levels[(c,63+n)] = value
                for side in (2*(n-1),2*(n-1)+1):
                    ah.level_values[(c,side)] = round(32768+decode_level(value)*256)
        mixer = DLiveMixerClient(import_layout(cfg, show(names=names, config=bytes.fromhex('01000000000006000100000117'))))
        self.addCleanup(mixer.close)
        mixer.start()
        maximum_read = 0
        def ready():
            nonlocal maximum_read
            start = time.monotonic()
            state = mixer.aux_state(2003)
            maximum_read = max(maximum_read, time.monotonic()-start)
            return all(c['panAvailable'] for c in state['channels'])
        wait_for(ready, 18)
        end = time.monotonic()+11
        while time.monotonic() < end:
            self.assertTrue(ready())
            time.sleep(.2)
        transport = mixer.pan_transport
        self.assertLessEqual(len(transport.bindings), 128+768+10*64+118*12)
        self.assertLess(maximum_read, .5)
        self.assertEqual(mixer.set_pan(2003,128,1), 1)
        self.assertEqual(len(ah.writes),1)
        print('LAYOUT CAPACITY 128 inputs / 6 AUXes, target-only demand: bindings=', len(transport.bindings), 'max target read seconds=', maximum_read)

    def test_reference_reselection_discards_old_scans_and_refuses_until_fresh_proof(self):
        from test_dlive_pan import PanTransportTests
        fixture = PanTransportTests()
        self.addCleanup(fixture.doCleanups)
        mixer, ah, feed = fixture.make_mixer(3)
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 5)
        generation = mixer.pan_transport.generation
        ah.level_values = {(n, slot): round(32768 + (value*64/127-54)*256)
                           for n, value in ((1, 47), (2, 87), (3, 47)) for slot in (32, 33)}
        fixture.midi.levels.update({1: 0, 3: 47})
        wait_for(lambda: mixer.pan_transport.generation > generation, 5)
        with self.assertRaises(ValueError):
            mixer.set_pan(2002, 1, 0)
        self.assertEqual(ah.writes, [])
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 5)
        with mixer.pan_transport.lock:
            scanned = {key[1] for key in mixer.pan_transport.by_key if key[0] == 'level'}
        self.assertEqual(scanned, {2, 3})
        self.assertLessEqual(ah.max_observers, 4+3+128)
        self.assertEqual(mixer.set_pan(2002, 1, 0), 0)
        self.assertEqual(len(ah.writes), 1)

    def test_confirmation_observers_are_bounded_by_paced_read_only_session_renewal(self):
        from test_dlive_pan import PanTransportTests
        fixture = PanTransportTests()
        self.addCleanup(fixture.doCleanups)
        mixer, ah, feed = fixture.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 5)
        transport = mixer.pan_transport
        self.assertEqual(transport.confirmation_budget, 16)
        before = len(ah.connections)
        values = (0, 1) * 8
        for value in values:
            self.assertEqual(mixer.set_pan(2002, 1, value), value)
        wait_for(lambda: len(ah.connections) > before, 4)
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'], 4)
        self.assertLessEqual(ah.max_observers, 132+16)
        self.assertEqual(len(ah.writes), len(values), 'Renewal replayed a control')
        self.assertGreaterEqual(ah.connection_times[-1] - ah.connection_times[-2], 1)
        self.assertEqual(mixer.aux_state(2002)['channels'][0]['pan'], values[-1])


if __name__ == '__main__':
    unittest.main()
