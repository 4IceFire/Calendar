"""Loopback AH-Net peer; literal decoder independent of production framing."""
import socket
import struct
import threading


class PanDesk:
    def __init__(self):
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen()
        self.listener.settimeout(.1)
        self.port = self.listener.getsockname()[1]
        self.stop = threading.Event()
        self.connections = []
        self.connection_times = []
        self.max_observers = 0
        self.modules = {}
        self.level_values = None
        self.writes = []
        self.bindings = {}
        self.values = {}
        self.accept_writes = True
        self.respond = True
        self.ambiguous = False
        self.crossed = False
        self.flags = {}
        self.object_id = 46
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def send(self, conn, target, source, kind, payload):
        raw = struct.pack('>BHIIII', 0xf1, 1, target, source, kind, len(payload)) + payload + b'\xf8'
        conn.sendall(raw[:7])
        conn.sendall(raw[7:])

    def value(self, parameter, obj=None):
        obj = self.object_id if obj is None else obj
        module = self.modules.get(obj, 1)
        if 0x12b0 <= parameter < 0x12b8:
            return self.flags.get(8 * (module - 1) + parameter - 0x12b0 + 1, 256)
        if 0x1970 <= parameter < 0x1b70:
            slot, bus = divmod(parameter - 0x1970, 64)
            if self.level_values is not None:
                return self.level_values.get((8 * (module - 1) + slot + 1, bus), 0)
            # Exact MIDI quantized values 47 and 87 for independent reference inputs.
            places = (34, 35) if self.crossed else (32, 33)
            if bus in places or (self.ambiguous and bus in (40, 41)):
                return round(32768 + ((47 if slot == 0 else 87) * 64 / 127 - 54) * 256)
            return 0
        return self.values.get(parameter if obj == self.object_id else (obj, parameter), 37)

    def run(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            import time
            self.connections.append(conn)
            self.connection_times.append(time.monotonic())
            conn.settimeout(.1)
            pending = b''
            bindings = {}
            try:
                while not self.stop.is_set():
                    try:
                        data = conn.recv(32768)
                    except socket.timeout:
                        continue
                    if not data:
                        break
                    pending += data
                    while pending:
                        lead = pending[0]
                        if lead == 0xe0:
                            if len(pending) < 3:
                                break
                            size = 4 + int.from_bytes(pending[1:3], 'big')
                        elif lead == 0xf1:
                            if len(pending) < 19:
                                break
                            size = 20 + int.from_bytes(pending[15:19], 'big')
                        elif lead == 0xf0:
                            size = 14
                        else:
                            raise AssertionError('Unexpected frame')
                        if len(pending) < size:
                            break
                        raw, pending = pending[:size], pending[size:]
                        if lead == 0xf0:
                            self.writes.append(raw)
                            _, version, obj, handle, param, count, value, end = struct.unpack('>B6HB', raw)
                            assert version == 1 and obj in self.modules and count == 2 and end == 0xf7
                            assert bindings[handle] == (obj, param)
                            if self.accept_writes:
                                self.values[param if obj == self.object_id else (obj, param)] = value
                            continue
                        if not self.respond:
                            continue
                        if lead == 0xe0:
                            if raw[3:5] == b'\x01\x03':
                                conn.sendall(b'\xe0\x00\x04\x02\x03' + raw[5:7] + b'\xe7')
                            elif raw == bytes.fromhex('e000020403e7'):
                                conn.sendall(bytes.fromhex('e000020503e7'))
                            continue
                        _, version, target, source, kind, count = struct.unpack('>BHIIII', raw[:19])
                        payload = raw[19:-1]
                        if kind == 4:
                            module = int(payload.rstrip(b'\0').decode('latin1').rsplit(' ', 1)[1])
                            obj = self.object_id + module - 1
                            self.modules[obj] = module
                            self.send(conn, 1, 0, 2, struct.pack('>I', obj))
                        elif kind == 6:
                            _, handle, _, _, _, param, _ = struct.unpack('>HIHHHHH', payload)
                            bindings[handle] = (target, param)
                            self.bindings[handle] = (target, param)
                            self.max_observers = max(self.max_observers, len(bindings))
                        elif kind == 8:
                            self.send(conn, source, target, 0x1000, struct.pack('>H', self.value(bindings[source][1], bindings[source][0])))
            except (OSError, KeyError):
                pass
            finally:
                conn.close()

    def close(self):
        self.stop.set()
        for conn in self.connections:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.listener.close()
        self.thread.join(2)
