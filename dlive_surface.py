"""One-shot Surface cue recall. No MixRack fallback, queue, acknowledgement or replay."""
import ipaddress
import socket
import sqlite3
import threading
import time
from contextlib import contextmanager, closing
from api_security import authenticate_service_token_snapshot
from dlive_surface_transport import send_once, finish_write

BUSY = threading.Lock()
CONFIG_REVISION = 0  # Mutated only under the shared configuration lock.
CONNECT_TIMEOUT = .75
TOTAL_TIMEOUT = 1.0


def surface_ip(value):
    if type(value) is not str:
        raise ValueError('Surface IP must be text; blank disables cue recall')
    if not value:
        return ''
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        raise ValueError('Surface requires a literal IP address (no hostname, port or URL)') from None
    if '%' in value or ip.is_unspecified or ip.is_multicast:
        raise ValueError('Surface requires a unicast IP address without a zone')
    return str(ip)


@contextmanager
def configuration_lock(web, deadline):
    lock = web._media_operation_lock
    if not lock.acquire(timeout=max(0., deadline - time.monotonic())):
        raise TimeoutError('Surface recall configuration deadline')
    try:
        yield
    finally:
        lock.release()


def snapshot(cfg):
    if any(key.startswith('dlive_surface_') and key != 'dlive_surface_ip' for key in cfg):
        raise ValueError('Only plain Surface TCP 51328 is supported; secure or alternate port settings are not accepted')
    if cfg.get('personal_mix_provider') != 'dlive' or cfg.get('dlive_enabled') is not True:
        raise ValueError('Enable dLive in Personal Mixes setup first')
    host = surface_ip(cfg.get('dlive_surface_ip', ''))
    if not host:
        raise ValueError('Configure the explicit Surface IP in Personal Mixes setup first')
    channel = cfg.get('dlive_midi_channel', 1)
    if type(channel) is not int or not 1 <= channel <= 12:
        raise ValueError('The base MIDI channel must be an integer from 1 to 12')
    return host, channel, CONFIG_REVISION


def register(web):
    def recall(recall_id):
        principal = getattr(web.g, 'api_principal', {})
        if not web._auth_enabled() or principal.get('type') != 'service_token':
            return web._api_json_error(403, 'forbidden', 'A dlive_scene_recall service token and enabled authentication are required.')
        # Strict decimal path and empty JSON object: no alternative ID, raw bytes,
        # endpoint or actor may be supplied by the client.
        if len(recall_id) > 4 or not recall_id.isascii() or not recall_id.isdecimal() or str(int(recall_id)) != recall_id or not 0 <= int(recall_id) <= 1999:
            return web._api_json_error(400, 'invalid_recall_id', 'Use the Surface Recall ID from 0 to 1999, not a Scene number.')
        if web.request.args or web.request.get_json(silent=True) != {}:
            return web._api_json_error(400, 'invalid_payload', 'Supply an empty JSON object only.')
        path = '/api/dlive/surface/cues/' + recall_id + '/recall'
        if not BUSY.acquire(blocking=False):
            return web._api_json_error(409, 'busy', 'A Surface recall is already in progress; commands are not queued.')
        try:
            deadline = time.monotonic() + TOTAL_TIMEOUT
            try:
                with configuration_lock(web, deadline):
                    captured = snapshot(web.utils.get_config())
                    identity = principal['id']
                    permissions = (principal['scopes'], principal['constraints'])
            except ValueError as exc:
                return web._api_json_error(409, 'surface_unavailable', str(exc))
            except TimeoutError:
                return web._api_json_error(503, 'deadline', 'Surface recall deadline expired; nothing sent.')
            host, channel, _ = captured
            number = int(recall_id)
            payload = bytes((0xb0 | (channel - 1), 0, number // 128, 0xc0 | (channel - 1), number % 128))
            details: dict[str, object] = dict(targetMode='surface', recallId=number, configured_host=host,
                           midi_channel=channel, wire_hex=payload.hex(' '), trace='surface-runtime-v1')
            # Literal IP avoids unbounded DNS. A dedicated connection means this
            # indivisible five-byte payload cannot interleave with strip traffic.
            family = socket.AF_INET6 if ':' in host else socket.AF_INET
            try:
                with socket.socket(family, socket.SOCK_STREAM) as sock:
                    sock.settimeout(min(CONNECT_TIMEOUT, max(.001, deadline - time.monotonic())))
                    socket_started = time.monotonic()
                    sock.connect((host, 51328))
                    details['connect_ms'] = round((time.monotonic() - socket_started) * 1000, 3)
                    details['socket_type'] = type(sock).__module__ + '.' + type(sock).__name__
                    try:
                        peer, local = sock.getpeername(), sock.getsockname()
                        details.update(peer_host=peer[0], peer_port=peer[1], local_host=local[0], local_port=local[1])
                    except OSError:
                        pass  # Diagnostics must not change dispatch behaviour.
                    sock.setblocking(False)
                    # Only the final nonblocking write is under shared config and
                    # token-write coordination; connect never blocks cached reads.
                    with configuration_lock(web, deadline):
                        try:
                            unchanged = captured == snapshot(web.utils.get_config())
                        except ValueError:
                            unchanged = False
                        if not unchanged or time.monotonic() >= deadline:
                            return web._api_json_error(409, 'configuration_changed', 'Surface setup changed or deadline expired; nothing sent.')
                        with closing(sqlite3.connect(str(web._AUTH_DB_PATH),
                                     timeout=min(.05, max(0., deadline - time.monotonic())))) as guard:
                            guard.set_progress_handler(lambda: int(time.monotonic() >= deadline), 100)
                            guard.execute('BEGIN IMMEDIATE')
                            authorization = web.request.headers.get('Authorization', '').partition(' ')[2].strip()
                            record, _ = authenticate_service_token_snapshot(guard, authorization)
                            if (not web._auth_enabled() or record is None or record['id'] != identity
                                    or (record.get('scopes', []), record.get('constraints', {})) != permissions
                                    or not web.token_allows(record['scopes'], 'dlive_scene_recall', read_only=False)):
                                return web._api_json_error(403, 'authorization_changed', 'Surface recall authorization is no longer valid; nothing sent.')
                            denied = web._api_service_token_constraint_error(record, path, 'POST')
                            if denied is not None:
                                return denied
                            if time.monotonic() >= deadline:
                                raise TimeoutError('Surface recall send deadline')
                            send_started = time.monotonic()
                            send_once(sock, payload)
                    # Separate bounded cleanup budget, outside BOTH reservations.
                    # BUSY remains held through drain and final socket close.
                    finish_write(sock)
                    details['after_send_ms'] = round((time.monotonic() - send_started) * 1000, 3)
                    details['socket_ms'] = round((time.monotonic() - socket_started) * 1000, 3)
            except (OSError, sqlite3.Error):
                web.log_event(action='dlive.surface.recall', status='failure', source='companion',
                              summary='Surface cue recall failed or uncertain; not replayed', details=dict(details, result='FailedUncertain'), deadline=deadline)
                return web._api_json_error(503, 'unconfirmed', 'Recall failed or uncertain; not retried. Check the desk before another deliberate recall.')
            # Dispatch is complete. Its one-second admission deadline must not
            # discard audit after the separate, physically verified open window.
            # Audit failure cannot turn an already-sent command into a definite
            # command failure (or invite a replay).
            try:
                web.log_event(action='dlive.surface.recall', status='info', source='companion',
                              summary='Surface cue recall sent; physical result unconfirmed',
                              details=dict(details, result='SentUnconfirmed'), deadline=time.monotonic() + .15)
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning('Surface recall sent; terminal audit unavailable (%s)', type(exc).__name__)
            return web.jsonify(ok=True, targetMode='surface', recallId=number, confirmed=False, status='SentUnconfirmed')
        finally:
            BUSY.release()

    web.app.add_url_rule('/api/dlive/surface/cues/<recall_id>/recall', endpoint='dlive_surface_recall',
                         view_func=recall, methods=['POST'])
