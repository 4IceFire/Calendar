"""Standalone one-shot transport primitives; no application/config imports.

Call send_once only inside the caller's validated dispatch reservation. After a
full send, release all config/storage reservations before finish_write. Keep the
caller's command exclusion until the socket context has closed. No received data
is an acknowledgement, and cleanup errors cannot establish command failure.
"""
import socket
import time

CLEANUP_TIMEOUT = .15
DRAIN_BYTE_LIMIT = 65536


def send_once(sock, payload):
    """One nonblocking send, never sendall/retry after a partial/uncertain write."""
    if sock.send(payload) != len(payload):
        raise OSError('Partial Surface write')


def finish_write(sock):
    """Best-effort FIN then discard unsolicited data, bounded by time AND bytes.

    This separate 150ms cleanup budget starts after dispatch, including when the
    dispatch deadline has just expired. It is not readback/physical confirmation.
    The caller owns final close, including on partial send and auth rejection.
    """
    deadline = time.monotonic() + CLEANUP_TIMEOUT
    remaining_bytes = DRAIN_BYTE_LIMIT
    try:
        sock.shutdown(socket.SHUT_WR)
        while remaining_bytes:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            data = sock.recv(min(4096, remaining_bytes))
            if not data:
                break
            remaining_bytes -= len(data)
    except OSError:
        # EOF, timeout/reset and half-close errors all leave the send unconfirmed.
        # Never turn cleanup uncertainty into a second command or a definite fail.
        pass
