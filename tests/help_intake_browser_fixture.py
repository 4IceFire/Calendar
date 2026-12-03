"""Loopback-only synthetic Help intake browser fixture; never run an outbox."""
import argparse
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ready-file', required=True)
    args = parser.parse_args()
    ready = Path(args.ready_file).resolve()
    with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as private:
        os.chdir(private)
        from test_help_api import HelpApiTests, webui
        from help_requests import HelpStore
        fixture = HelpApiTests()
        fixture.setUp()
        try:
            fixture.stack.enter_context(patch.object(threading.Thread, 'start'))
            store = HelpStore(webui._help_store_path())
            records = []
            for number, (subject, description, status) in enumerate([
                ('Projector image flickering', 'The foyer screen flickers intermittently. Please check the connection.\n<img src=x onerror=alert(1)> is untrusted request text.', 'new'),
                ('Access for the weekend team', 'Please review the requested operator access. No permissions have been granted.', 'in_progress'),
                ('Microphone query answered', 'Resolved fixture request kept for reference.', 'resolved'),
            ]):
                item, _ = store.submit(2, 'Fixture operator', f'{number:032x}', 'problem', subject, description)
                if status != 'new':
                    store.triage(item['id'], status, item['revision'])
                records.append(item['id'])
            cookies = {}
            for name, uid in [('admin', 1), ('operator', 2), ('page_admin_only', 3)]:
                fixture.sign_in(uid)
                cookies[name] = fixture.client.get_cookie('session').value
            from werkzeug.serving import make_server
            server = make_server('127.0.0.1', 0, webui.app, threaded=False)
            ready.write_text(json.dumps(dict(fixture='tdeck-help-intake-ui-synthetic-v1', url=f'http://127.0.0.1:{server.server_port}', cookies=cookies, ids=records)))
            def stop(*_):
                raise KeyboardInterrupt()
            signal.signal(signal.SIGTERM, stop)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
        finally:
            fixture.doCleanups()


if __name__ == '__main__':
    main()
