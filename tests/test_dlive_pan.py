"""Experimental AH-Net pan: independent literal fixtures, loopback only."""
import unittest
from test_dlive import config


class PanConfigurationTests(unittest.TestCase):
    def test_opt_in_mapping_is_preserved_and_pairs_cannot_overlap(self):
        from personal_mixes import validate_config
        raw = config(1)
        raw.update(dlive_pan_enabled=True, dlive_pan_port=51321)
        raw['dlive_auxes'][0]['pan_bus_slot'] = 32
        cfg = validate_config(raw)
        self.assertEqual(cfg['dlive_auxes'][0]['pan_bus_slot'], 32)
        self.assertTrue(cfg['dlive_pan_enabled'])
        raw['dlive_auxes'].append(dict(channel=2003, bus=3, stereo=True, pan_bus_slot=33))
        with self.assertRaisesRegex(ValueError, 'overlap'):
            validate_config(raw)

    def test_invalid_configuration_cannot_enable_mono_or_overlapping_slots(self):
        from personal_mixes import validate_config
        for value in (True, -1, 63, 1.2, '32'):
            raw = config(1)
            raw['dlive_auxes'][0]['pan_bus_slot'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_config(raw)
        raw = config(1)
        raw['dlive_auxes'] = [dict(channel=1001, bus=1, stereo=False, pan_bus_slot=32)]
        with self.assertRaises(ValueError):
            validate_config(raw)

    def test_pan_settings_are_not_exposed_in_generic_editor(self):
        from pathlib import Path
        script = (Path(__file__).resolve().parents[1] / 'static' / 'app.js').read_text()
        hidden = script.split('const hiddenKeys = new Set([', 1)[1].split(']);', 1)[0]
        self.assertIn("'dlive_pan_enabled'", hidden)
        self.assertIn("'dlive_pan_port'", hidden)

    def test_old_configuration_remains_off(self):
        from personal_mixes import validate_config
        self.assertFalse(validate_config(config(1))['dlive_pan_enabled'])


class PanFramingTests(unittest.TestCase):
    def test_flag_expiry_mid_check_refuses_cleanly_instead_of_crashing_worker(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from dlive_pan import PanTransport
        transport = PanTransport(SimpleNamespace(stale_after=10))
        with patch.object(transport, '_value', side_effect=[0, 0, None]):
            with self.assertRaises(ValueError):
                transport._canonical(2)

    def test_literal_compact_wire_and_width_rejection(self):
        from dlive_pan import compact_setter
        self.assertEqual(compact_setter(46, 0x7a00, 0x1b90, 37).hex(), 'f00001002e7a001b9000020025f7')
        for obj, handle in ((65536, 0x7a00), (46, 65536), (-1, 0x7a00)):
            with self.assertRaises(ValueError):
                compact_setter(obj, handle, 0x1b90, 37)

    def test_stream_chunking_and_rejection_not_resynchronization(self):
        from dlive_pan import Stream
        raw = bytes.fromhex('f1000100007a000000002e00001000000000020025f8')
        stream = Stream()
        self.assertEqual(stream.feed(raw[:9]), [])
        self.assertEqual(stream.feed(raw[9:]), [(0x7a00, 46, 0x1000, bytes.fromhex('0025'))])
        for bad in (b'x', raw[:-1] + b'x', bytes.fromhex('f1000200000000000000000000000000000000'),
                    bytes.fromhex('f1000100000000000000000000000000010001'), b'\xe0\xff\xff'):
            with self.subTest(bad=bad.hex()), self.assertRaises(ValueError):
                Stream().feed(bad)
        with self.assertRaises(ValueError):
            Stream().feed(b'\x00' * 131073)


class PanTransportTests(unittest.TestCase):
    def make_mixer(self, channel_count=2):
        import dlive
        import time
        from pan_desk import PanDesk
        from test_dlive import Desk
        midi, ah = Desk(), PanDesk()
        self.midi = midi
        self.addCleanup(midi.close)
        self.addCleanup(ah.close)
        cfg = config(midi.port)
        cfg.update(dlive_pan_enabled=True, dlive_pan_port=ah.port, dlive_stale_after=3)
        cfg['dlive_auxes'][0]['pan_bus_slot'] = 32
        cfg['dlive_channels'] = [dict(channel=n, enabled=True) for n in range(1, channel_count + 1)]
        midi.levels = {n: 47 if n == 1 else 87 for n in range(1, channel_count + 1)}
        mixer = dlive.DLiveMixerClient(cfg)
        self.addCleanup(mixer.close)
        mixer.start()
        from test_dlive import wait_for
        wait_for(lambda: mixer.sock is not None)
        def feed():
            mixer.request_aux_state(2002)
        feed()
        return mixer, ah, feed

    def test_close_at_session_entry_has_no_worker_exception(self):
        from unittest.mock import patch
        from dlive_pan import PanTransport
        from test_dlive import wait_for
        original = PanTransport._session
        errors = []
        def close_before_priming(transport):
            transport.close()
            return original(transport)
        with patch('threading.excepthook', side_effect=lambda args: errors.append(args.exc_value)), \
                patch.object(PanTransport, '_session', close_before_priming):
            mixer, desk, feed = self.make_mixer()
            wait_for(lambda: not mixer.pan_transport.thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(desk.writes, [])

    def test_close_during_pump_has_no_worker_exception(self):
        from unittest.mock import patch
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        transport = mixer.pan_transport
        original = transport._pump
        errors = []
        calls = []
        wait_for(lambda: len(transport.by_key) == 132)
        def closing_pump(timeout):
            result = original(timeout)
            calls.append(timeout)
            if len(calls) == 3:
                import time
                time.sleep(.03)  # make the next scheduled read batch due
                transport.close()
            return result
        with patch('threading.excepthook', side_effect=lambda args: errors.append(args.exc_value)):
            transport._pump = closing_pump
            wait_for(lambda: not transport.thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(desk.writes, [])

    def test_unfinished_subscription_priming_refuses_instead_of_queueing_a_write(self):
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        mixer.pan_transport.primed = False
        with self.assertRaisesRegex(ValueError, 'priming'):
            mixer.set_pan(2002, 1, 0)
        self.assertEqual(desk.writes, [])

    def test_request_expiring_during_dispatch_validation_has_zero_wire_writes(self):
        import threading
        import time
        from unittest.mock import patch
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        transport = mixer.pan_transport
        transport.command_timeout = .05
        original = transport._guard
        def delayed_guard(aux, channel):
            key = original(aux, channel)
            if threading.current_thread() is transport.thread:
                time.sleep(.15)
            return key
        with patch.object(transport, '_guard', side_effect=delayed_guard):
            with self.assertRaises((ValueError, TimeoutError)):
                mixer.set_pan(2002, 1, 0)
        self.assertEqual(desk.writes, [], 'Expired authorization/dispatch ticket wrote late F0')

    def test_different_resolved_peer_is_not_the_same_configured_mixrack(self):
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        with mixer.lock, mixer.pan_transport.lock:
            mixer.pan_transport.peer = '127.0.0.2'
            with self.assertRaisesRegex(ValueError, 'peer'):
                mixer.set_pan(2002, 1, 0)
        self.assertEqual(desk.writes, [])

    def test_identity_guard_uses_one_freshness_snapshot_per_level(self):
        from unittest.mock import patch
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        transport = mixer.pan_transport
        original = transport._value
        calls = []
        def expires_on_second_read(key):
            if key == ('level', 1, 0):
                calls.append(key)
                if len(calls) > 1:
                    return None
            return original(key)
        with mixer.lock, transport.lock, patch.object(transport, '_value', side_effect=expires_on_second_read):
            self.assertEqual(transport._guard(2002, 1), ('pan', 1, 32))
        self.assertEqual(len(calls), 1)
        self.assertEqual(desk.writes, [])

    def test_udp_echo_is_exact_peer_only_and_rate_bounded(self):
        import socket
        import time
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(udp.close)
        udp.bind(('127.0.0.1', 0))
        udp.settimeout(.15)
        address = ('127.0.0.1', mixer.pan_transport.udp.getsockname()[1])
        heartbeat = bytes.fromhex('e0000103e7')
        udp.sendto(heartbeat + b'x', address)
        with self.assertRaises(socket.timeout):
            udp.recvfrom(128)
        udp.sendto(heartbeat, address)
        self.assertEqual(udp.recvfrom(128)[0], heartbeat)
        spoof = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(spoof.close)
        spoof.bind(('127.0.0.2', 0))
        spoof.settimeout(.15)
        spoof.sendto(heartbeat, address)
        with self.assertRaises(socket.timeout):
            spoof.recvfrom(128)
        for _ in range(20):
            udp.sendto(heartbeat, address)
        count = 0
        end = time.monotonic() + .4
        while time.monotonic() < end:
            try:
                udp.recvfrom(128)
                count += 1
            except socket.timeout:
                pass
        self.assertLessEqual(count, 4)
        self.assertEqual(desk.writes, [])

    def test_disconnect_during_pending_command_does_not_replay_on_new_session(self):
        import socket
        import threading
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        desk.accept_writes = False
        errors = []
        def write():
            try:
                mixer.set_pan(2002, 1, 0)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=write)
        thread.start()
        wait_for(lambda: len(desk.writes) == 1)
        generation = mixer.pan_transport.generation
        desk.connections[-1].shutdown(socket.SHUT_RDWR)
        thread.join(2)
        self.assertTrue(errors)
        wait_for(lambda: mixer.pan_transport.generation > generation)
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        self.assertEqual(len(desk.writes), 1)
        self.assertEqual(mixer.aux_state(2002)['channels'][0]['pan'], .5)

    def test_actual_mono_flag_high_byte_not_whole_value_and_handle_exhaustion(self):
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        desk.flags.update({1: 293, 2: 293})
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        self.assertEqual(mixer.set_pan(2002, 1, 1), 1)
        transport = mixer.pan_transport
        with transport.lock:
            transport.next_handle = 65536
        with self.assertRaisesRegex(ValueError, 'handle space exhausted'):
            mixer.set_pan(2002, 1, 0)
        self.assertEqual(len(desk.writes), 1)

    def test_midi_disconnect_invalidates_pan_observations_not_only_readiness(self):
        import socket
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        desk.respond = False
        generation = mixer.pan_transport.generation
        mixer.sock.shutdown(socket.SHUT_RDWR)
        wait_for(lambda: mixer.pan_transport.generation > generation)
        self.assertIsNone(mixer.aux_state(2002)['channels'][0]['pan'])
        self.assertEqual(desk.writes, [])

    def test_crossed_and_ambiguous_mapping_never_retargets(self):
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        for field in ('ambiguous', 'crossed'):
            setattr(desk, field, True)
            wait_for(lambda: not mixer.aux_state(2002)['channels'][0]['panAvailable'])
            with self.assertRaisesRegex(ValueError, 'mismatched or ambiguous'):
                mixer.set_pan(2002, 1, 0)
            setattr(desk, field, False)
            wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        self.assertEqual(desk.writes, [])

    def test_stereo_input_alias_requires_both_flags_and_two_independent_references(self):
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer(3)
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        desk.flags[2] = 0
        wait_for(lambda: not mixer.aux_state(2002)['channels'][1]['panAvailable'])
        # Reference 2 became invalid; wait for fresh read-only reselection of 1/3.
        wait_for(lambda: (mixer.pan_transport._value(('flag', 2)) == 0
                          and mixer.pan_transport.references.get(2002) == (1, 3)
                          and mixer.aux_state(2002)['channels'][0]['panAvailable']), 5)
        with self.assertRaisesRegex(ValueError, 'pair is unverified'):
            mixer.set_pan(2002, 2, 0)
        desk.flags[1] = 0
        wait_for(lambda: mixer.aux_state(2002)['channels'][1]['panAvailable'])
        self.assertEqual(mixer.set_pan(2002, 2, 1), 1)
        self.assertEqual(desk.writes[-1][7:9], bytes.fromhex('1b90'))
        with mixer.lock, mixer.pan_transport.lock:
            mixer.channels[2]['enabled'] = False
            with self.assertRaisesRegex(ValueError, 'two independent'):
                mixer.set_pan(2002, 2, .5)

    def test_invalid_values_disabled_routes_and_mono_have_zero_writes(self):
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        for value in (True, float('nan'), float('inf'), -1, 1.01):
            with self.subTest(value=value), self.assertRaises(ValueError):
                mixer.set_pan(2002, 1, value)
        mixer.auxes.append(dict(channel=1001, bus=1, stereo=False, enabled=True))
        for aux, channel in ((1001, 1), (2003, 1), (2002, 128)):
            with self.subTest(aux=aux, channel=channel), self.assertRaises(ValueError):
                mixer.set_pan(aux, channel, .5)
        self.assertEqual(desk.writes, [])

    def test_silent_peer_expires_fields_then_reconnects_without_replay(self):
        import time
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        desk.respond = False
        mixer.pan_transport.freshness = .15
        wait_for(lambda: not mixer.aux_state(2002)['channels'][0]['panAvailable'])
        wait_for(lambda: len(desk.connections) > 1, 2)
        self.assertEqual(desk.writes, [])

    def test_ignored_setter_is_unconfirmed_and_pending_is_not_optimistic(self):
        import threading
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0]['panAvailable'])
        desk.accept_writes = False
        errors = []
        def write():
            try:
                mixer.set_pan(2002, 1, 0)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=write)
        thread.start()
        wait_for(lambda: bool(desk.writes))
        field = mixer.aux_state(2002)['channels'][0]
        self.assertTrue(field['panPending'])
        self.assertFalse(field['panAvailable'])
        self.assertEqual(field['pan'], .5)
        thread.join(3)
        self.assertIsInstance(errors[0], TimeoutError)
        self.assertIn('unconfirmed', mixer.aux_state(2002)['channels'][0]['panLastError'])
        self.assertEqual(len(desk.writes), 1)

    def test_literal_f0_setter_requires_observed_identity_and_returns_feedback(self):
        from test_dlive import wait_for
        mixer, desk, feed = self.make_mixer()
        wait_for(lambda: mixer.aux_state(2002)['channels'][0].get('panAvailable'), 5)
        for normalized, raw in ((0, 0), (.5, 37), (1, 74)):
            feed()
            self.assertEqual(mixer.set_pan(2002, 1, normalized), normalized)
            wire = desk.writes[-1]
            self.assertEqual(wire[:5], bytes.fromhex('f00001002e'))
            self.assertEqual(wire[7:], bytes.fromhex('1b900002') + raw.to_bytes(2, 'big') + b'\xf7')
        self.assertEqual(mixer.aux_state(2002)['channels'][0]['pan'], 1)


if __name__ == '__main__':
    unittest.main()
