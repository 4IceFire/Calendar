"""Run Help/security regressions with private cwd/auth and denied hardware I/O."""
import ipaddress
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
connect, sendto = socket.socket.connect, socket.socket.sendto


def loopback(address):
    if not isinstance(address, tuple):
        return True  # local Unix-domain socket
    try:
        return ipaddress.ip_address(address[0]).is_loopback
    except ValueError:
        return address[0] == 'localhost'


def safe_connect(sock, address):
    if not loopback(address):
        raise AssertionError('Non-loopback network blocked in Help runner')
    return connect(sock, address)


def safe_sendto(sock, data, *args):
    if not loopback(args[-1]):
        raise AssertionError('Non-loopback UDP blocked in Help runner')
    return sendto(sock, data, *args)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='tdeck-help-regressions-', dir=os.environ.get('TMPDIR')) as root:
        os.chdir(root)
        with patch.object(socket.socket, 'connect', safe_connect), patch.object(socket.socket, 'sendto', safe_sendto), patch('requests.adapters.HTTPAdapter.send', side_effect=AssertionError('Requests network blocked')):
            import test_help_api  # cold-import storage redirection + stopped workers
            names = sys.argv[1:] or ['test_help_api', 'test_help_requests', 'test_help_notifications', 'test_help_email', 'test_help_relay', 'test_help_notification_review', 'test_api_security', 'test_user_impersonation', 'test_frontend_compatibility', 'test_admin_default_views', 'test_config_navigation']
            suite = unittest.TestLoader().loadTestsFromNames(names)
            outcome = unittest.TextTestRunner(verbosity=2).run(suite)
            sys.exit(not outcome.wasSuccessful())
