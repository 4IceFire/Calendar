"""Calendar regressions: private cwd/auth, stopped import workers, denied hardware."""
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='calendar-regressions-', dir=os.environ.get('TMPDIR')) as directory:
        root = Path(directory)
        os.chdir(root)
        connect = sqlite3.connect
        default = ROOT / 'auth.db'
        before = default.stat() if default.exists() else None
        def private_connect(path, *args, **kwargs):
            if str(path) == str(default):
                path = root / 'import-auth.db'
            return connect(path, *args, **kwargs)
        with patch.object(sqlite3, 'connect', private_connect), patch.object(socket.socket, 'connect', side_effect=AssertionError('Hardware blocked')), patch.object(socket.socket, 'connect_ex', side_effect=AssertionError('Hardware blocked')), patch.object(socket.socket, 'sendto', side_effect=AssertionError('Hardware blocked')), patch('requests.adapters.HTTPAdapter.send', side_effect=AssertionError('HTTP blocked')):
            with patch.object(threading.Thread, 'start'):
                import webui
            webui._AUTH_DB_PATH = root / 'import-auth.db'
            suite = unittest.TestLoader().loadTestsFromNames(sys.argv[1:] or ['test_calendar_dates'])
            result = unittest.TextTestRunner(verbosity=2).run(suite)
        after = default.stat() if default.exists() else None
        assert before == after, 'Checkout auth DB changed'
        sys.exit(not result.wasSuccessful())
