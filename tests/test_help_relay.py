"""Private loopback transport regression; never uses a real chat adapter."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import threading
import unittest


class RelayTests(unittest.TestCase):
    def test_upstream_contract_must_bind_exact_targets_without_agent_or_mirroring(self):
        from help_relay import verify_upstream_route
        route = dict(deliver='discord', deliver_only=True, mirror_to_session=False,
                     signature='generic', deliver_extra={'chat_id':'1554430063393640518'}, prompt='{message}')
        verify_upstream_route(route, 'discord')
        for change in ({'deliver_only': False}, {'mirror_to_session':True}, {'deliver_extra':{'chat_id':'wrong'}}, {'script':'unsafe.py'}, {'prompt':'Analyze {message}'}, {'deliver':'telegram'}):
            with self.assertRaises(ValueError): verify_upstream_route(dict(route, **change), 'discord')

    def test_source_identity_collision_conflict_and_mentions(self):
        import help_relay
        import help_notifications
        with tempfile.TemporaryDirectory() as root:
            registry = {str(i)*32:dict(secret='secret'+str(i),campus='@everyone',instance_name='<@123>',environment='Dev',admin_url='https://private.invalid/admin/help-requests') for i in (1,2)}
            with self.assertRaises(ValueError):
                help_relay.Relay(Path(root)/'bad.db', {'1'*32: registry['1'*32], '2'*32: registry['1'*32]}, lambda *args: None)
            attempts=[]
            relay=help_relay.Relay(Path(root)/'relay.db',registry,lambda *args:(attempts.append(args) or ('delivered','')))
            for identity in registry:
                item=dict(id='a'*32,category='problem',source={'installation_id':identity})
                payload=help_notifications.notification_payload('discord',identity+'.'+'a'*32+'-discord',item)
                self.assertEqual(relay.deliver(payload)[0],'delivered')
                self.assertEqual(relay.deliver(payload)[0],'delivered')
                with self.assertRaises(ValueError): relay.deliver(dict(payload,category='access'))
            self.assertEqual(len(attempts),2)
            self.assertNotIn('@everyone',json.dumps(attempts))
            self.assertNotIn('<@123>',json.dumps(attempts))

    def test_real_sender_subprocess_omits_large_recipient_snapshot(self):
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        import help_notifications
        received=[]
        class Receiver(BaseHTTPRequestHandler):
            def log_message(self,format,*args): pass
            def do_POST(self):
                raw=self.rfile.read(int(self.headers['Content-Length']))
                body=json.loads(raw)
                received.append(body)
                response=json.dumps({'status':'delivered','delivery_id':body['delivery_id']}).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(response)));self.end_headers();self.wfile.write(response)
        server=ThreadingHTTPServer(('127.0.0.1',0),Receiver)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            source=dict(installation_id='1'*32,email_recipients=[dict(user_id=i,email=str(i)+'@example.test') for i in range(1000)],campus='\\'*80)
            state,_=help_notifications.bounded_send(f'http://127.0.0.1:{server.server_port}','synthetic','discord','1'*32+'.'+'2'*32+'-discord',dict(id='2'*32,category='problem',source_json=json.dumps(source)))
            self.assertEqual(state,'delivered')
            self.assertEqual(len(received),1)
            self.assertNotIn('email_recipients',json.dumps(received))
        finally:
            server.shutdown();server.server_close();thread.join(2)

    def test_http_auth_binds_source_route_header_and_typed_body(self):
        import hashlib,hmac,time
        import urllib.request,urllib.error
        import help_relay
        attempts=[]
        with tempfile.TemporaryDirectory() as root:
            registry={str(i)*32:dict(secret='key-'+str(i),campus='Synthetic',instance_name='Fixture',environment='Dev',admin_url='https://private.invalid/admin/help-requests') for i in (1,2)}
            relay=help_relay.Relay(Path(root)/'relay.db',registry,lambda *args:(attempts.append(args) or ('delivered','')))
            server=help_relay.make_server(relay)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            body=dict(event_type='tdeck.help.v1',installation_id='1'*32,request_id='a'*32,category='problem',destination='discord',delivery_id='1'*32+'.'+'a'*32+'-discord')
            def post(value,key='key-1',route='discord',header=None,stamp=None):
                raw=json.dumps(value).encode();stamp=stamp or str(int(time.time()))
                signature=hmac.new(key.encode(),stamp.encode()+b'.'+raw,hashlib.sha256).hexdigest()
                request=urllib.request.Request(f'http://127.0.0.1:{server.server_port}/webhooks/tdeck-help-'+route,data=raw,headers={'X-Webhook-Timestamp':stamp,'X-Webhook-Signature-V2':signature,'X-Request-ID':header or value['delivery_id'],'Content-Type':'application/json'})
                try:
                    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=3) as response: return response.status
                except urllib.error.HTTPError as error:
                    code=error.code;error.close();return code
            try:
                self.assertEqual(post(body,key='key-2'),400)
                self.assertEqual(post(body,route='telegram'),400)
                self.assertEqual(post(body,header='altered'),400)
                self.assertEqual(post(dict(body,message='arbitrary text')),400)
                self.assertEqual(post(body,stamp='1'),400)
                self.assertEqual(attempts,[])
                self.assertEqual(post(body),200)
                self.assertEqual(post(body),200)
                self.assertEqual(len(attempts),1)
            finally:
                server.shutdown();server.server_close();thread.join(2)

    def test_legacy_migration_preserves_rows_and_default_sender_holds_them(self):
        import sqlite3
        from help_requests import HelpStore
        import help_notifications
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'legacy.db'
            conn=sqlite3.connect(path)
            conn.executescript("CREATE TABLE requests (id TEXT PRIMARY KEY,actor_id INTEGER,actor_name TEXT,retry_key TEXT,category TEXT,subject TEXT,description TEXT,created_at TEXT,status TEXT,revision INTEGER); CREATE TABLE deliveries(request_id TEXT,destination TEXT,delivery_id TEXT,state TEXT,attempts INTEGER,next_attempt REAL,last_error TEXT,PRIMARY KEY(request_id,destination));")
            conn.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?)',('a'*32,2,'synthetic','b'*32,'problem','Preserve','Private','2026-01-01','new',4))
            conn.execute('INSERT INTO deliveries VALUES(?,?,?,?,?,?,?)',('a'*32,'discord','legacy-id','pending',0,0,''))
            conn.commit();conn.close()
            store=HelpStore(path)
            before=store.list_requests()
            self.assertIsNone(before[0]['source'])
            self.assertEqual(help_notifications.drain_once(store,base_url='http://127.0.0.1:1',secrets={}),0)
            self.assertEqual(HelpStore(path).list_requests(),before)
            self.assertEqual(before[0]['revision'],4)
            self.assertEqual(len(before[0]['deliveries']),1)

    def test_durable_source_bound_receipts_restart_and_partial_failure(self):
        import help_relay
        import help_notifications
        from help_requests import HelpStore
        with tempfile.TemporaryDirectory() as root:
            source = dict(installation_id='1'*32, campus='Synthetic', instance_name='Fixture', environment='Dev', admin_url='https://private.invalid/admin/help-requests')
            registry = {source['installation_id']: dict(source, secret='fixture-secret')}
            attempts = []
            def upstream(destination, delivery_id, message):
                attempts.append((destination, delivery_id, message))
                return ('delivered', '') if destination == 'discord' else ('uncertain', 'Ambiguous upstream failure')
            relay = help_relay.Relay(Path(root)/'relay.db', registry, upstream)
            server = help_relay.make_server(relay)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                store = HelpStore(Path(root)/'help.db')
                store.submit(2, '@everyone', 'a'*32, 'problem', 'PRIVATE', 'PRIVATE', source=source)
                options = dict(base_url=f'http://127.0.0.1:{server.server_port}', secrets={'discord':'fixture-secret','telegram':'fixture-secret'})
                help_notifications.drain_once(store, **options)
                states = {d['destination']:d['state'] for d in store.list_requests()[0]['deliveries']}
                self.assertEqual(states, {'discord':'delivered', 'telegram':'uncertain', 'email':'not_connected'})
                self.assertEqual(len(attempts), 2)
                self.assertNotIn('PRIVATE', json.dumps(attempts))
                self.assertNotIn('@everyone', json.dumps(attempts))
                self.assertIn('Synthetic', attempts[0][2])
                self.assertIn(source['admin_url'], attempts[0][2])
                relay = help_relay.Relay(Path(root)/'relay.db', registry, upstream)
                item = store.list_requests()[0]
                delivery = next(d for d in item['deliveries'] if d['destination']=='discord')
                payload = help_notifications.notification_payload('discord', delivery['delivery_id'], item)
                self.assertEqual(relay.deliver(payload)[0], 'delivered')
                self.assertEqual(len(attempts), 2)
                with self.assertRaises(ValueError): relay.deliver(dict(payload, request_id='2'*32))
            finally:
                server.shutdown(); server.server_close(); thread.join(2)


if __name__ == '__main__': unittest.main()
