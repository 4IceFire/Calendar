"""Independent-review desired invariants. All identities/data are synthetic."""
from contextlib import closing
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

import test_help_api as help_fixture
webui = help_fixture.webui


class ReviewBoundaryTests(unittest.TestCase):
    setUp = help_fixture.HelpApiTests.setUp
    execute = help_fixture.HelpApiTests.execute
    rows = help_fixture.HelpApiTests.rows
    sign_in = help_fixture.HelpApiTests.sign_in
    headers = help_fixture.HelpApiTests.headers
    submit = help_fixture.HelpApiTests.submit
    def test_manifest_cannot_alias_protected_databases(self):
        from help_requests import HelpStore
        from help_email import settings
        original = settings(HelpStore(webui._help_store_path()), webui._AUTH_DB_PATH)
        self.execute("INSERT INTO group_pages(group_id,page_key) VALUES(3,'page:config')")
        self.sign_in(3)
        users = self.rows('SELECT id,username,password_hash,email FROM users')
        for identity,path,kind,member in (
            ('events','auth.db','file','auth.db'),
            ('events','help_requests.db','file','help_requests.db'),
            ('unknown','help_requests.db','file','help_requests.db'),
            ('videohub_room_images','videohub_room_images','directory','videohub_room_images/../auth.db'),
        ):
            raw=io.BytesIO()
            with zipfile.ZipFile(raw,'w') as archive:
                archive.writestr('manifest.json',json.dumps({'format':'tdeck-config-transport','items':[dict(id=identity,path=path,kind=kind)]}))
                archive.writestr('payload/'+member,b'not a real database')
            raw.seek(0)
            response=self.client.post('/api/config/import/inspect',data={'file':(raw,'synthetic.zip')},headers=self.headers())
            self.assertEqual(response.status_code,400,(identity,path,response.json))
        self.assertEqual(self.rows('SELECT id,username,password_hash,email FROM users'),users)
        self.assertEqual(settings(HelpStore(webui._help_store_path()),webui._AUTH_DB_PATH),original)

    def test_auth_restore_invalidates_selection_even_if_backup_fails(self):
        from help_requests import HelpStore
        from help_email import settings
        store=HelpStore(webui._help_store_path())
        before=settings(store,webui._AUTH_DB_PATH)
        raw=io.BytesIO()
        with zipfile.ZipFile(raw,'w') as archive:
            archive.writestr('manifest.json',json.dumps({'format':'tdeck-config-transport','items':[dict(id='auth_db',path='auth.db',kind='file')]}))
            archive.writestr('payload/auth.db',webui._AUTH_DB_PATH.read_bytes())
        raw.seek(0)
        snapshot=raw.getvalue()
        with patch.object(webui,'_APP_ROOT',webui._AUTH_DB_PATH.parent):
            inspected=self.client.post('/api/config/import/inspect',data={'file':(raw,'synthetic.zip')},headers=self.headers())
            self.assertEqual(inspected.status_code,200,inspected.json)
            with patch.object(webui,'_create_pre_import_backup',side_effect=OSError('Synthetic backup failure')):
                response=self.client.post('/api/config/import/apply',json={'token':inspected.json['token'],'items':['auth_db']},headers=self.headers())
                self.assertEqual(response.status_code,500)
        after=settings(store,webui._AUTH_DB_PATH)
        self.assertIsNone(after['recipient_group_id'])
        self.assertEqual(after['revision'],before['revision']+1)
        self.assertEqual(after['installation_id'],before['installation_id'])
        raw=io.BytesIO(snapshot)
        with patch.object(webui,'_APP_ROOT',webui._AUTH_DB_PATH.parent), patch.object(webui,'_create_pre_import_backup',return_value=None), patch.object(webui,'_clear_imported_config_caches'):
            inspected=self.client.post('/api/config/import/inspect',data={'file':(raw,'synthetic.zip')},headers=self.headers())
            self.assertEqual(inspected.status_code,200)
            response=self.client.post('/api/config/import/apply',json={'token':inspected.json['token'],'items':['auth_db']},headers=self.headers())
            self.assertEqual(response.status_code,200,response.json)
        self.assertIsNone(settings(store,webui._AUTH_DB_PATH)['recipient_group_id'])
        self.assertEqual(settings(store,webui._AUTH_DB_PATH)['revision'],before['revision']+2)

    def test_export_cannot_alias_private_help_database(self):
        from help_requests import HelpStore
        HelpStore(webui._help_store_path())
        self.cfg['EVENTS_FILE'] = 'help.db'
        with patch.object(webui,'_APP_ROOT',webui._help_store_path().parent):
            with self.assertRaises(ValueError): webui._create_config_transport_zip(['events'],reason='synthetic')

    def test_settings_reads_serialize_with_restore(self):
        started, release, completed = threading.Event(),threading.Event(),threading.Event()
        errors=[]
        def paused(*args):
            started.set()
            release.wait(5)
            return [],None
        client=webui.app.test_client()
        self.sign_in(1,client)
        def restore():
            try: webui._apply_config_transport_import(Path(self.temp.name)/'unused.zip',[])
            except Exception as e: errors.append(e)
        def read():
            try:
                with webui.app.test_request_context('/api/config/help-notifications'):
                    response=webui.api_help_notification_settings()
                    if response.status_code!=200: errors.append(response.status_code)
            finally: completed.set()
        with patch.object(webui,'_help_authenticated',return_value=True), patch.object(webui,'_apply_config_transport_import_locked',side_effect=paused):
            importer=threading.Thread(target=restore)
            reader=threading.Thread(target=read)
            importer.start()
            self.assertTrue(started.wait(3))
            reader.start()
            try: self.assertFalse(completed.wait(.3),'settings must not observe mid-restore identities')
            finally:
                release.set(); importer.join(5); reader.join(5)
        self.assertTrue(completed.is_set())
        self.assertEqual(errors,[])

    def test_reassigned_address_is_not_original_recipient(self):
        from help_requests import HelpStore
        from help_email import capture_to_sink
        self.execute("UPDATE users SET email='original@example.test' WHERE id=1")
        self.execute('INSERT INTO user_groups(user_id,group_id) VALUES(3,1)')
        self.sign_in(2)
        self.assertEqual(self.submit().status_code,201)
        self.execute("UPDATE users SET email='new@example.test' WHERE id=1")
        self.execute("UPDATE users SET email='original@example.test' WHERE id=3")
        self.assertEqual(capture_to_sink(HelpStore(webui._help_store_path()),webui._AUTH_DB_PATH,Path(self.temp.name)/'sink'),0)


class SenderReviewTests(unittest.TestCase):
    def test_large_recipient_snapshot_never_crosses_sender_pipe(self):
        import help_notifications
        import subprocess
        source=dict(installation_id='1'*32,email_recipients=['address'+str(i)+'@example.test' for i in range(1000)],campus='A'*80)
        observed=[]
        def child(*args,**kwargs):
            observed.append(json.loads(kwargs['input']))
            self.assertLessEqual(len(kwargs['input'].encode()),8192)
            return subprocess.CompletedProcess(args,0,stdout=json.dumps(['delivered','']))
        with patch('subprocess.run',side_effect=child):
            state,_=help_notifications.bounded_send('http://127.0.0.1:1','synthetic','discord','1'*32+'.'+'2'*32+'-discord',dict(id='2'*32,category='problem',source_json=json.dumps(source)))
        self.assertEqual(state,'delivered')
        self.assertNotIn('email_recipients',json.dumps(observed))

    def test_agent_cron_and_skill_routes_are_not_notify_only(self):
        from help_relay import verify_upstream_route
        route=dict(deliver='discord',deliver_only=True,signature='generic',deliver_extra={'chat_id':'1554430063393640518'},prompt='{message}')
        for change in ({'cron_job':'job'},{'skills':['untrusted']}):
            with self.assertRaises(ValueError): verify_upstream_route(dict(route,**change),'discord')


if __name__=='__main__': unittest.main()
