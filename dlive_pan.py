"""Experimental, opt-in dLive AH-Net AUX pan transport.

Independently implemented from observed offline Director wire facts. Not a
vendor-supported API. This module never changes topology, assignments or levels.
MIDI remains the independent authority for AUX identity; ambiguous identity denies
writes. One worker owns TCP/UDP, all I/O, subscriptions and non-replayed commands.
"""
from collections import deque
import math
import select
import socket
import struct
import threading
import time


def frame(target, source, kind, payload=b''):
    return struct.pack('>BHIIII', 0xf1, 1, target, source, kind, len(payload)) + payload + b'\xf8'


def compact_setter(obj, handle, parameter, value):
    if any(type(v) is not int or not 0 <= v <= 65535 for v in (obj, handle, parameter, value)):
        raise ValueError('AH-Net compact IDs/values must fit unsigned 16 bits')
    if not 0 <= value <= 74:
        raise ValueError('Pan must be 0–74')
    return struct.pack('>B6HB', 0xf0, 1, obj, handle, parameter, 2, value, 0xf7)


class Stream:
    """Bounded length framing; reject rather than resynchronize corrupt sessions."""
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        if len(self.buffer) > 131072:
            raise ValueError('AH-Net receive buffer limit')
        result = []
        while self.buffer:
            lead = self.buffer[0]
            if lead == 0xf1:
                if len(self.buffer) < 19:
                    break
                _, version, target, source, kind, count = struct.unpack('>BHIIII', self.buffer[:19])
                if version != 1 or count > 65536:
                    raise ValueError('Invalid AH-Net header')
                size, end = count + 20, 0xf8
            elif lead == 0xe0:
                if len(self.buffer) < 3:
                    break
                count = int.from_bytes(self.buffer[1:3], 'big')
                if count > 64:
                    raise ValueError('Oversized AH-Net handshake')
                size, end = count + 4, 0xe7
            elif lead == 0xf0:
                if len(self.buffer) < 11:
                    break
                count = int.from_bytes(self.buffer[9:11], 'big')
                if count > 4096:
                    raise ValueError('Oversized AH-Net compact frame')
                size, end = count + 12, 0xf7
            else:
                raise ValueError('Unknown AH-Net frame')
            if len(self.buffer) < size:
                break
            raw = bytes(self.buffer[:size])
            del self.buffer[:size]
            if raw[-1] != end:
                raise ValueError('Invalid AH-Net trailer')
            if lead == 0xf1:
                result.append((target, source, kind, raw[19:-1]))
        return result


class _RenewSession(ConnectionError):
    """Read-only renewal: discard subscriptions, never replay a command."""


class PanTransport:
    def __init__(self, owner):
        self.owner = owner
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.tcp = self.udp = None
        self.midi_socket = None
        self.primed = False
        self.reference_plan = {}
        self.references = {}
        self.confirmation_budget = 16
        self.confirmation_count = 0
        self.renewal_interval = 1.0
        self.generation = 0
        self.observed = {}
        self.bindings = {}
        self.by_key = {}
        self.objects = {}
        self.queue = deque()
        self.pending = None
        self.next_handle = 0x6000
        self.sequence = 0
        self.last_error = ''
        self.command_errors = {}
        self.freshness = owner.stale_after
        self.command_timeout = 1.5

    def start(self):
        with self.lock:
            if self.stop.is_set() or (self.thread and self.thread.is_alive()):
                return
            self.thread = threading.Thread(target=self._run, name='dlive-aux-pan', daemon=True)
            self.thread.start()

    def close(self):
        self.stop.set()
        with self.lock:
            for sock in (self.tcp, self.udp):
                if sock:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    sock.close()
            self._invalidate('Pan transport stopped')
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(3)

    def midi_changed(self):
        # A MIDI replacement invalidates the cross-transport identity generation.
        # Let the worker own teardown/reconnect; no commands are transferred.
        with self.lock:
            if self.tcp:
                try:
                    self.tcp.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def names_changed(self):
        # Called under owner.lock: semantic changes (including ABA), not same-name
        # freshness refresh, cancel captured work without reconnecting or replay.
        with self.lock:
            for command in list(self.queue) + ([self.pending] if self.pending else []):
                command['error'] = ValueError('Pan name identity changed; command cancelled, not replayed')
                self.command_errors[(command['aux'], command['channel'])] = str(command['error'])
                command['dispatched'].set()
                command['done'].set()
            self.queue.clear()
            self.pending = None

    def _invalidate(self, error):
        self.primed = False
        self.references.clear()
        self.generation += 1
        self.tcp = self.udp = None
        self.observed.clear()
        self.bindings.clear()
        self.by_key.clear()
        self.objects.clear()
        self.last_error = error[:200]
        for command in list(self.queue) + ([self.pending] if self.pending else []):
            command['error'] = ConnectionError('Pan disconnected; command not replayed')
            self.command_errors[(command['aux'], command['channel'])] = str(command['error'])
            command['dispatched'].set()
            command['done'].set()
        self.queue.clear()
        self.pending = None

    def _value(self, key):
        entry = self.observed.get(key)
        if self.tcp and entry and time.monotonic() - entry[1] <= self.freshness:
            return entry[0]
        return None

    def _canonical(self, channel):
        flag = self._value(('flag', channel))
        if flag is None:
            raise ValueError('Awaiting input mono/stereo identity')
        if flag >> 8 == 1:
            return channel
        left = channel if channel % 2 else channel - 1
        pair_flags = [self._value(('flag', c)) for c in (left, left + 1)]
        if flag >> 8 != 0 or any(value is None or value >> 8 != 0 for value in pair_flags):
            raise ValueError('Input stereo pair is unverified')
        if not all(self.owner.route_enabled_aux_input(c) for c in (left, left + 1)):
            raise ValueError('Both members of stereo input must be enabled')
        return left

    def _guard(self, aux, channel):
        """Caller holds owner.lock then self.lock through validation and dispatch."""
        owner = self.owner
        item = owner._aux(aux)
        if not owner.route_enabled(aux, channel) or not item.get('stereo') or 'pan_bus_slot' not in item:
            raise ValueError('Pan requires an enabled explicitly mapped stereo AUX/input')
        if (not self.tcp or not owner.sock or owner.sock is not self.midi_socket
                or self.stop.is_set() or owner.stop.is_set()):
            raise ValueError('Pan/MIDI disconnected; awaiting observations')
        if not self.primed:
            raise ValueError('Awaiting AH-Net subscription priming; no pan command queued')
        if owner.sock.getpeername()[0] != self.peer:
            raise ValueError('MIDI and AH-Net resolved peer identities differ; refusing pan')
        canonical = self._canonical(channel)
        slot = item['pan_bus_slot']
        pan_key = ('pan', canonical, slot)
        pan = self._value(pan_key)
        if pan is None or not 0 <= pan <= 74:
            raise ValueError('Awaiting valid initial AUX pan observation')
        # Enough fresh independent MIDI references MUST take the original direct
        # path. Incomplete/mismatched/ambiguous scans cannot fall back around it.
        if len(self._reference_candidates().get(aux, ())) == 2:
            self._direct_identity(aux)
        else:
            self._layout_identity(aux, canonical)
        if self.confirmation_count >= self.confirmation_budget:
            raise ValueError('Pan observer budget reached; awaiting read-only session renewal')
        if self.pending or self.queue:
            raise ValueError('Pan command pending observed confirmation')
        return pan_key

    def _direct_identity(self, aux):
        """Original complete two-independent-reference proof; never recurse."""
        owner = self.owner
        slot = owner._aux(aux)['pan_bus_slot']
        numbers = self.references.get(aux, ())
        references = []
        now = time.time()
        for number in numbers:
            if not owner.route_enabled(aux, number):
                raise ValueError('Identity needs two independent enabled inputs with distinct non-off MIDI levels')
            if self._canonical(number) != number:
                raise ValueError('Fingerprint input identity changed; awaiting fresh reference scan')
            midi, stamp = owner.observed.get((aux, number), (None, None))
            if midi is None or midi <= -90 or not stamp or now - stamp > self.freshness:
                raise ValueError('Identity needs two independent enabled inputs with distinct non-off MIDI levels')
            references.append((number, midi))
        if len(references) != 2 or abs(references[0][1] - references[1][1]) < 1.1:
            raise ValueError('Identity needs two independent enabled inputs with distinct non-off MIDI levels')
        candidates = []
        # Require complete fresh evidence across all 64 slots, not just a match
        # at the configured address. Missing/ambiguous alternatives fail closed.
        levels = {number: [self._value(('level', number, s)) for s in range(64)]
                  for number, _ in references}
        if any(raw is None for values in levels.values() for raw in values):
            raise ValueError('Awaiting fresh 64-slot independent identity scan')
        for candidate in range(63):
            if all((raw := levels[number][side]) != 0 and
                   abs((raw - 32768) / 256 - midi) <= .52
                   for number, midi in references for side in (candidate, candidate + 1)):
                candidates.append(candidate)
        if candidates != [slot]:
            raise ValueError('Configured AUX slot identity mismatched or ambiguous; never retargeting')
        return True

    def _layout_identity(self, aux, canonical):
        from dlive_show import validate_layout, slots
        owner = self.owner
        layout = validate_layout(owner.config.get('dlive_show_layout'), owner.config)
        if layout is None:
            raise ValueError('Identity needs two independent enabled inputs with distinct non-off MIDI levels; no imported layout')
        mapping = slots(layout)
        target = owner._aux(aux)
        ordinal = target['bus']
        if mapping.get(ordinal) != target['pan_bus_slot']:
            raise ValueError('Imported layout target mapping changed')
        def named(item):
            name = layout['names'][item['bus']-1]
            if not name or layout['names'].count(name) != 1:
                raise ValueError('Participating imported AUX names must be nonblank and unique')
            observed = owner.name_observations.get(owner._destination(item))
            if (not observed or observed[2] is not owner.sock or
                    time.monotonic() - observed[1] > self.freshness or observed[0] != name):
                raise ValueError('Awaiting fresh actual MIDI AUX names matching imported layout')
        named(target)
        anchors = []
        for item in owner.auxes:
            n = item.get('bus')
            if (item['channel'] == aux or not item.get('enabled', True) or not item.get('stereo')
                    or mapping.get(n) != item.get('pan_bus_slot')):
                continue
            try:
                named(item)
                self._direct_identity(item['channel'])
                anchors.append(n)
            except ValueError:
                continue
        if not any(n < ordinal for n in anchors) or not any(n > ordinal for n in anchors):
            raise ValueError('Layout needs two OTHER fresh directly proven strictly bracketing stereo AUX anchors and names')
        midi, stamp = owner.observed.get((aux, canonical), (None, None))
        if midi is None or not stamp or time.time() - stamp > self.freshness:
            raise ValueError('Awaiting fresh canonical target MIDI level')
        legs = [self._value(('level', canonical, s)) for s in (target['pan_bus_slot'], target['pan_bus_slot']+1)]
        if any(raw is None for raw in legs) or not all(
                raw == 0 if midi <= -90 else raw != 0 and abs((raw - 32768)/256 - midi) <= .52 for raw in legs):
            raise ValueError('Target MIDI level must match BOTH fresh imported AH-Net legs')

    def _reference_candidates(self):
        """Worker selects two independent MIDI fingerprints per AUX, no I/O.

        The plan contains input IDs only, never readiness. A changed plan forces
        a fresh session and complete fresh level proof before any write.
        """
        owner = self.owner
        result = {}
        now = time.time()
        for aux in owner.auxes:
            if not aux.get('enabled', True) or not aux.get('stereo') or 'pan_bus_slot' not in aux:
                continue
            chosen, seen = [], set()
            for channel in owner.channels:
                if not channel.get('enabled', True):
                    continue
                try:
                    number = self._canonical(channel['channel'])
                except ValueError:
                    continue
                if number in seen:
                    continue
                seen.add(number)
                midi, stamp = owner.observed.get((aux['channel'], number), (None, None))
                if midi is None or midi <= -90 or not stamp or now - stamp > self.freshness:
                    continue
                if any(abs(midi - value) < 1.1 for _, value in chosen):
                    continue
                chosen.append((number, midi))
                if len(chosen) == 2:
                    result[aux['channel']] = tuple(number for number, _ in chosen)
                    break
        return result

    def state(self, aux, channel):
        with self.owner.lock, self.lock:
            try:
                key = self._guard(aux, channel)
                ready = True
                message = ('Observed AUX identity verified' if len(self._reference_candidates().get(aux, ())) == 2
                           else 'Imported model-based layout with live bracketing anchors, names and target levels')
            except ValueError as exc:
                ready, message = False, str(exc)
                try:
                    item = self.owner._aux(aux) or {}
                    key = ('pan', self._canonical(channel), item.get('pan_bus_slot'))
                except ValueError:
                    key = None
            entry = self.observed.get(key)
            raw = self._value(key) if self.owner.sock is self.midi_socket and self.owner.sock else None
            valid = raw is not None and 0 <= raw <= 74
            return dict(pan=raw / 74 if valid else None, panAvailable=ready,
                        panObservedAt=entry[2] if entry else None, panStale=not valid,
                        panAgeMs=max(0, (time.monotonic() - entry[1]) * 1000) if entry else None,
                        panFreshForMs=self.freshness * 1000, panReadiness=message,
                        panPending=bool(self.pending or self.queue),
                        panLastError=self.command_errors.get((aux, channel), ''))

    def begin_pan(self, aux, channel, normalized):
        if isinstance(normalized, bool) or not math.isfinite(float(normalized)) or not 0 <= float(normalized) <= 1:
            raise ValueError('Pan must be finite, from 0 (L) to 1 (R)')
        raw = int(float(normalized) * 74 + .5)
        with self.owner.lock, self.lock:
            key = self._guard(aux, channel)
            command = dict(aux=aux, channel=channel, key=key, value=raw,
                           generation=self.generation, midi=self.owner.sock, name_epoch=self.owner.name_epoch,
                           done=threading.Event(), dispatched=threading.Event(),
                           deadline=time.monotonic() + self.command_timeout)
            self.queue.append(command)
        if not command['dispatched'].wait(self.command_timeout + .2):
            # Expired queued work is rejected before F0 dispatch, never replayed.
            raise TimeoutError('Pan dispatch unconfirmed; do not replay automatically')
        if 'error' in command:
            raise command['error']
        return command

    def finish_pan(self, command):
        # Captured ticket/client only. No provider/global configuration locks here.
        remaining = max(0, command['deadline'] - time.monotonic()) + .2
        if not command['done'].wait(remaining):
            raise TimeoutError('Pan unconfirmed; do not replay automatically')
        if 'error' in command:
            raise command['error']
        return command['result'] / 74

    def set_pan(self, aux, channel, normalized):
        return self.finish_pan(self.begin_pan(aux, channel, normalized))

    def _send(self, data):
        with self.lock:
            if not self.tcp or self.stop.is_set():
                raise ConnectionError('AH-Net disconnected')
            self.tcp.sendall(data)

    def _subscribe(self, key, obj, parameter, primary=True):
        handle = self.next_handle
        if handle > 65535 or not 0 < obj <= 65535:
            raise ValueError('Unsupported wide AH-Net object/handle; reconnect required')
        self.next_handle += 1
        self.bindings[handle] = (obj, parameter, key)
        if not primary:
            self.confirmation_count += 1
        if primary:
            self.by_key[key] = handle
        self._send(frame(obj, 1, 6, struct.pack('>HIHHHHH', 0, handle, 0, 0x1000, 0, parameter, 1)))
        self._send(frame(obj, handle, 8))
        return handle

    def _pump(self, timeout):
        with self.lock:
            tcp, udp = self.tcp, self.udp
        if tcp is None or udp is None:
            if self.stop.is_set():
                return []
            raise ConnectionError('AH-Net session invalidated')
        ready, _, _ = select.select([tcp, udp], [], [], timeout)
        messages = []
        for sock in ready:
            if sock is udp:
                raw, address = sock.recvfrom(128)
                now = time.monotonic()
                if address[0] == self.peer and raw == bytes.fromhex('e0000103e7') and now - self.last_echo >= .1:
                    sock.sendto(raw, address)
                    self.last_echo = now
            else:
                raw = sock.recv(32768)
                if not raw:
                    raise ConnectionError('AH-Net peer closed connection')
                messages.extend(self.stream.feed(raw))
                self.last_tcp_rx = time.monotonic()
        with self.lock:
            for target, source, kind, payload in messages:
                binding = self.bindings.get(target)
                if kind == 0x1000 and len(payload) == 2 and binding and source == binding[0]:
                    value = int.from_bytes(payload, 'big')
                    self.sequence += 1
                    self.observed[binding[2]] = (value, time.monotonic(), time.time())
                    command = self.pending
                    if command and command.get('confirmation') == target and command['value'] == value:
                        self.command_errors.pop((command['aux'], command['channel']), None)
                        command['result'] = value
                        command['done'].set()
                        self.pending = None
        return messages

    def _lookup(self, module):
        self._send(frame(0, 1, 4, f'Input Mixer Module, Number {module:02d}'.encode('latin1') + b'\0'))
        end = time.monotonic() + 1.5
        while not self.stop.is_set() and time.monotonic() < end:
            for target, source, kind, payload in self._pump(.025):
                if target == 1 and source == 0 and kind in (2, 3):
                    if kind == 3 or len(payload) != 4:
                        raise ValueError('AH-Net input module lookup failed')
                    obj = int.from_bytes(payload, 'big')
                    if not 0 < obj <= 65535:
                        raise ValueError('Unsupported wide AH-Net object ID')
                    return obj
        raise TimeoutError('AH-Net input lookup timed out')

    def _session(self):
        self.stream = Stream()
        self.last_echo = 0
        self.last_tcp_rx = time.monotonic()
        self.next_handle = 0x6000
        with self.lock:
            if self.stop.is_set() or self.udp is None:
                return
            self.confirmation_count = 0
            self.references = dict(self.reference_plan)
            reference_inputs = frozenset(n for pair in self.references.values() for n in pair)
            udp_port = self.udp.getsockname()[1]
        self._send(bytes.fromhex('e000040103') + struct.pack('>H', udp_port) + b'\xe7')
        self._send(bytes.fromhex('e000020403e7'))
        channels = {c['channel'] for c in self.owner.channels if c.get('enabled', True)}
        # Read partner flags even if disabled; never infer stereo from adjacency.
        flags = channels | {c + 1 if c % 2 else c - 1 for c in channels}
        objects = {}
        for module in sorted({(c + 7) // 8 for c in flags}):
            objects[module] = self._lookup(module)
        with self.lock:
            if self.stop.is_set():
                return
            self.objects = dict(objects)
        specs = []
        for c in sorted(flags):
            specs.append((('flag', c), objects[(c + 7) // 8], 0x12b0 + (c - 1) % 8))
        for c in sorted(channels):
            obj, offset = objects[(c + 7) // 8], 64 * ((c - 1) % 8)
            if c in reference_inputs:
                for slot in range(64):
                    specs.append((('level', c, slot), obj, 0x1970 + offset + slot))
            for aux in self.owner.auxes:
                if aux.get('enabled', True) and aux.get('stereo') and 'pan_bus_slot' in aux:
                    slot = aux['pan_bus_slot']
                    if self.owner.config.get('dlive_show_layout') and c not in reference_inputs:
                        for side in (slot, slot + 1):
                            specs.append((('level', c, side), obj, 0x1970 + offset + side))
                    specs.append((('pan', c, slot), obj, 0x1b70 + offset + slot))
        # Bounded paced batches shared by all browsers; no per-request I/O.
        for start in range(0, len(specs), 16):
            if self.stop.is_set():
                return
            with self.lock:
                for key, obj, parameter in specs[start:start + 16]:
                    self._subscribe(key, obj, parameter)
            due = time.monotonic() + max(.01, self.owner.spacing)
            while not self.stop.is_set() and time.monotonic() < due:
                self._pump(min(.01, max(0, due - time.monotonic())))
        with self.lock:
            if self.stop.is_set():
                return
            self.primed = True
        cursor, last_poll = 0, 0
        while not self.stop.is_set():
            self._pump(.01)
            now = time.monotonic()
            if now - self.last_tcp_rx > self.freshness:
                raise TimeoutError('AH-Net readback timed out')
            with self.owner.lock, self.lock:
                if self.stop.is_set():
                    return
                candidates = self._reference_candidates()
                if candidates != self.references:
                    self.reference_plan = candidates
                    raise _RenewSession('Fingerprint references changed; renewing fresh identity observations')
                if self.pending and now >= self.pending['deadline']:
                    self.pending['error'] = TimeoutError('Pan unconfirmed by independent readback; no replay')
                    self.pending['done'].set()
                    self.last_error = str(self.pending['error'])
                    self.command_errors[(self.pending['aux'], self.pending['channel'])] = self.last_error
                    self.pending = None
                if self.confirmation_count >= self.confirmation_budget and not self.pending:
                    raise _RenewSession('Pan observer budget reached; renewing read-only subscriptions')
                if self.queue:
                    command = self.queue.popleft()
                    try:
                        if now >= command['deadline'] or command['generation'] != self.generation or command['midi'] is not self.owner.sock:
                            raise ValueError('Pan request expired or session changed; not replayed')
                        key = self._guard(command['aux'], command['channel'])
                        if key != command['key'] or command['name_epoch'] != self.owner.name_epoch:
                            raise ValueError('Pan target/name identity changed after enqueue; never retargeting')
                        handle = self.by_key[key]
                        obj, parameter, _ = self.bindings[handle]
                        # Reserve confirmation handle before the single write.
                        if self.next_handle > 65535:
                            raise ValueError('AH-Net handle space exhausted; reconnect required')
                        if time.monotonic() >= command['deadline']:
                            raise ValueError('Pan dispatch ticket expired; no F0 sent')
                        self.pending = command
                        self._send(compact_setter(obj, handle, parameter, command['value']))
                        # Release the API's authorization/provider lock only after
                        # the actual single F0 write, not merely queue acceptance.
                        command['dispatched'].set()
                        # New handle AFTER dispatch excludes pre-dispatch GET replies
                        # and optimistic echoes from confirming an ignored setter.
                        command['confirmation'] = self._subscribe(key, obj, parameter, primary=False)
                    except (OSError, ValueError) as exc:
                        command['error'] = exc
                        command['dispatched'].set()
                        self.command_errors[(command['aux'], command['channel'])] = str(exc)
                        command['done'].set()
                        self.pending = None
                        if isinstance(exc, OSError):
                            raise
                if specs and now - last_poll >= max(.01, self.owner.spacing):
                    for _ in range(min(16, len(specs))):
                        handle = self.by_key[specs[cursor][0]]
                        self._send(frame(self.bindings[handle][0], handle, 8))
                        cursor = (cursor + 1) % len(specs)
                    last_poll = now

    def _run(self):
        while not self.stop.is_set():
            tcp = udp = None
            renewing = False
            try:
                # Same configured host as MIDI. No secondary host or downgrade.
                udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                udp.bind(('', 0))
                tcp = socket.create_connection((self.owner.config['dlive_ip'], int(self.owner.config.get('dlive_pan_port', 51321))), timeout=1)
                tcp.settimeout(.25)
                with self.lock:
                    if self.stop.is_set():
                        return
                    self.tcp, self.udp = tcp, udp
                    self.peer = tcp.getpeername()[0]
                    self.midi_socket = self.owner.sock
                    self.generation += 1
                self._session()
            except _RenewSession as exc:
                renewing = True
                with self.lock:
                    self.last_error = str(exc)[:200]
            except (OSError, ValueError) as exc:
                with self.lock:
                    self.last_error = str(exc)[:200]
            finally:
                with self.lock:
                    self._invalidate(self.last_error or 'Pan disconnected')
                for sock in (tcp, udp):
                    if sock:
                        sock.close()
            self.stop.wait(max(self.owner.retry, self.renewal_interval) if renewing else self.owner.retry)
