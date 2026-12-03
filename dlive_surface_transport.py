"""One authorized send, bounded open receive window, then graceful close.

No application imports, retries or acknowledgement interpretation. Call cleanup
outside configuration/SQLite locks, retaining command exclusion through close.
"""
import socket
import time

HOLD_OPEN_TIMEOUT = 3.
CLEANUP_TIMEOUT = .15
DRAIN_BYTE_LIMIT = 65536


def send_once(sock, payload):
    """One nonblocking send; never retry a partial or uncertain write."""
    if sock.send(payload) != len(payload):
        raise OSError('Partial Surface write')


def finish_write(sock):
    """Match the owner-confirmed three-second live connection lifetime.

    Do not send FIN immediately: both successful live comparisons retained the
    write side while receiving. The dispatch deadline remains separate; this
    bounded hold plus cleanup adds at most3.15s, excluding OS scheduling. Cap
    discarded bytes across both phases. A peer EOF/reset can end cleanup early;
    none of these outcomes confirms the cue or causes another send.
    """
    hold_deadline = time.monotonic() + HOLD_OPEN_TIMEOUT
    remaining_bytes = DRAIN_BYTE_LIMIT
    peer_closed = False
    try:
        while remaining_bytes:
            remaining = hold_deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            data = sock.recv(min(4096, remaining_bytes))
            if not data:
                peer_closed = True
                break
            remaining_bytes -= len(data)
    except TimeoutError:
        pass
    except OSError:
        return
    # A chatty peer must not cause early FIN merely by exhausting the read cap.
    if not remaining_bytes and not peer_closed:
        time.sleep(max(0., hold_deadline - time.monotonic()))
    deadline = time.monotonic() + CLEANUP_TIMEOUT
    try:
        sock.shutdown(socket.SHUT_WR)
        while remaining_bytes and not peer_closed:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            data = sock.recv(min(4096, remaining_bytes))
            if not data:
                break
            remaining_bytes -= len(data)
    except OSError:
        pass
