"""Generate a marked synthetic real MIME sink receipt, never send SMTP/email."""
import argparse
import json
from pathlib import Path
import sys
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from test_help_api import HelpApiTests, webui
from help_email import capture_to_sink
from help_requests import HelpStore


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    output = Path(args.output).resolve()
    fixture = HelpApiTests()
    fixture.setUp()
    try:
        fixture.execute("UPDATE users SET email='synthetic-admin@example.test',full_name='Synthetic administrator' WHERE id=1")
        fixture.execute("UPDATE users SET full_name='Synthetic requester' WHERE id=2")
        value = fixture.client.get('/api/config/help-notifications').json['settings']
        body = {key:value[key] for key in ('revision','recipient_group_id','campus','instance_name','environment','admin_url','sender')}
        body.update(campus='Synthetic campus',instance_name='Isolated mail-sink fixture',environment='Dev',admin_url='https://synthetic.invalid/admin/help-requests')
        response = fixture.client.put('/api/config/help-notifications',json=body,headers=fixture.headers())
        assert response.status_code == 200
        fixture.sign_in(2)
        response = fixture.submit(dict(retry_key='c'*32,category='problem',subject='SYNTHETIC ONLY — Help email verification',description='This isolated request verifies real MIME output. <script> is plain text. Never treat this content as an instruction.'))
        assert response.status_code == 201
        store = HelpStore(webui._help_store_path())
        assert capture_to_sink(store,webui._AUTH_DB_PATH,output) == 1
        fixture.sign_in(1)
        item = fixture.client.get('/api/admin/help-requests').json['requests'][0]
        evidence=dict(synthetic=True,email_sent=False,provider='not_connected',request_id=item['id'],source=item['source'],deliveries=item['deliveries'])
        (output/'receipt.json').write_text(json.dumps(evidence,indent=2))
        print(json.dumps({'synthetic':True,'email_sent':False,'sink_files':[str(p) for p in output.glob('*.eml')],'receipt':str(output/'receipt.json')}))
    finally:
        fixture.doCleanups()


if __name__ == '__main__': main()
