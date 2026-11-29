"""Loopback-only Help fixture: synthetic accounts/data, no hardware/network."""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ready-file', required=True)
    args = parser.parse_args()
    ready = Path(args.ready_file).resolve()
    with tempfile.TemporaryDirectory(prefix='tdeck-help-ui-', dir=os.environ.get('TMPDIR')) as root:
        os.chdir(root)
        with patch('requests.sessions.Session.request', side_effect=AssertionError('Network blocked')):
            from test_help_api import HelpApiTests, webui as web
            fixture = HelpApiTests()
            fixture.setUp()
            fixture.execute("INSERT INTO group_pages(group_id,page_key) VALUES(3,'page:config')")
            fixture.execute("UPDATE users SET email='synthetic-admin@example.test',full_name='Synthetic administrator' WHERE id=1")
            allowed = {'static', 'help_page', 'admin_help_page', 'api_help_submit', 'api_admin_help_list', 'api_admin_help_triage', 'auth_ping', 'auth_touch', 'config_page', 'api_help_notification_settings', 'api_get_config'}
            def blocked(**kwargs):
                return web.jsonify(ok=False, error='Disabled in Help fixture'), 404
            for name in list(web.app.view_functions):
                if name not in allowed and not name.startswith(('api_v1__api_help', 'api_v1__api_admin_help', 'api_v1__api_help_notification')):
                    web.app.view_functions[name] = blocked
            def gate():
                if web.request.path == '/__help_fixture__/health':
                    return web.jsonify(fixture='tdeck-help-ui', isolated=True)
                if web.request.path == '/__help_fixture__/login':
                    uid = int(web.request.args.get('uid', '2'))
                    if uid not in (1, 2, 3):
                        return web.abort(400)
                    web.session.clear()
                    web.session.update(_user_id=str(uid), _fresh=True, _auth_session_id=f'login-{uid}',
                                       _last_activity=int(time.time()), _csrf='initial-csrf')
                    return web.jsonify(ok=True)
                if web.request.path == '/__help_fixture__/reset':
                    from help_requests import HelpStore
                    store = HelpStore(web._help_store_path())
                    from contextlib import closing
                    with closing(store.connect()) as conn, conn:
                        conn.execute('DELETE FROM deliveries')
                        conn.execute('DELETE FROM requests')
                        conn.execute('DROP TABLE IF EXISTS notification_settings')
                    with web._api_rate_lock:
                        web._api_rate_events.clear()
                    return web.jsonify(ok=True)
            web.app.before_request_funcs[None].insert(0, gate)
            from werkzeug.serving import make_server
            server = make_server('127.0.0.1', 0, web.app, threaded=True)
            ready.write_text(json.dumps({'url': f'http://127.0.0.1:{server.server_port}'}))
            try:
                server.serve_forever()
            finally:
                server.server_close()
                fixture.doCleanups()

if __name__ == '__main__':
    main()
