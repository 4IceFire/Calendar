"""Calendar-only real Flask fixture, synthetic auth/files and denied hardware."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROJECT), str(PROJECT / 'tests')]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ready-file', required=True)
    args = parser.parse_args()
    ready = Path(args.ready_file).resolve()
    default = PROJECT / 'auth.db'
    before = default.stat() if default.exists() else None
    with tempfile.TemporaryDirectory(prefix='calendar-ui-', dir=os.environ.get('TMPDIR')) as directory, ExitStack() as stack:
        root = Path(directory)
        os.chdir(root)
        connect = sqlite3.connect
        def private_connect(path, *a, **kw):
            return connect(root / 'cold-auth.db' if str(path) == str(default) else path, *a, **kw)
        stack.enter_context(patch.object(sqlite3, 'connect', private_connect))
        for operation in ('connect', 'connect_ex', 'sendto'):
            stack.enter_context(patch('socket.socket.' + operation, side_effect=AssertionError('Hardware blocked in Calendar fixture')))
        stack.enter_context(patch('requests.adapters.HTTPAdapter.send', side_effect=AssertionError('HTTP blocked')))
        with patch.object(threading.Thread, 'start'):
            from test_calendar_api import CalendarApiTests, webui as web
        fixture = CalendarApiTests()
        fixture.setUp()
        allowed = {'static', 'calendar_page', 'calendar_new_page', 'calendar_edit_page',
                   'api_ui_events', 'api_get_event_ui', 'api_update_event_ui', 'api_create_event_ui',
                   'api_delete_event_ui', 'auth_ping', 'auth_touch'}
        def blocked(**kwargs):
            return web.jsonify(ok=False, error='Disabled in Calendar fixture'), 404
        for name in list(web.app.view_functions):
            if name not in allowed and not any(name == 'api_v1__' + item for item in allowed):
                web.app.view_functions[name] = blocked
        def gate():
            path = web.request.path
            if path == '/__calendar_fixture__/health':
                assert (default.stat() if default.exists() else None) == before
                return web.jsonify(fixture='tdeck-calendar-ui', isolated=True)
            if path == '/__calendar_fixture__/login':
                uid = int(web.request.args.get('uid', '1'))
                if uid not in (1, 2):
                    return web.abort(400)
                web.session.clear()
                web.session.update(_user_id=str(uid), _fresh=True, _auth_session_id=f'login-{uid}',
                                   _last_activity=int(time.time()), _csrf='initial-csrf')
                return web.jsonify(ok=True)
            if path == '/__calendar_fixture__/reset' and web.request.method == 'POST':
                fixture.path.write_text('[]')
                from package.apps.calendar import storage
                storage._events_cache.clear()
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
            assert (default.stat() if default.exists() else None) == before


if __name__ == '__main__':
    main()
