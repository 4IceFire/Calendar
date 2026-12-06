"""Keep the write side open like both owner-confirmed live tests; no hardware."""
import socket
import threading
import time
import unittest
from unittest.mock import patch
import dlive_surface_transport as transport

class HoldOpenTests(unittest.TestCase):
    def test_fin_follows_full_hold_window_not_immediate_send(self):
        from test_dlive_surface_transport import FakeSocket, PAYLOAD
        s = FakeSocket([TimeoutError(), b''])
        with patch.object(transport.time, 'monotonic', side_effect=[10.,10.,13.,13.]), patch.object(transport.time,'sleep'):
            transport.send_once(s,PAYLOAD)
            transport.finish_write(s)
        kinds=[e[0] for e in s.events]
        self.assertLess(kinds.index('recv'), kinds.index('shutdown'))
        first_timeout=next(v for k,v in s.events if k=='timeout')
        self.assertEqual(first_timeout,3.)
        self.assertEqual([e for e in s.events if e[0]=='send'], [('send',PAYLOAD)])

    def test_actual_peer_receives_once_without_early_fin(self):
        payload=bytes.fromhex('bb0000cb32');observed=[];errors=[]
        with socket.socket() as listener:
            listener.bind(('127.0.0.1',0));listener.listen(1);listener.settimeout(5)
            def peer():
                try:
                    with listener.accept()[0] as c:
                        c.settimeout(5);c.sendall(b'\xbb\x06\x00');wire=c.recv(64)
                        started=time.monotonic();extra=c.recv(64)
                        observed.append((wire,extra,time.monotonic()-started))
                except BaseException as e:errors.append(repr(e))
            t=threading.Thread(target=peer);t.start()
            try:
                with socket.create_connection(listener.getsockname(),timeout=2) as s:
                    s.setblocking(False);transport.send_once(s,payload);transport.finish_write(s)
            finally:t.join(6)
        self.assertFalse(t.is_alive());self.assertEqual(errors,[])
        self.assertEqual(len(observed),1);self.assertEqual(observed[0][:2],(payload,b''))
        self.assertGreaterEqual(observed[0][2],2.9)
        self.assertLess(observed[0][2],4.)

if __name__=='__main__':unittest.main(verbosity=2)
