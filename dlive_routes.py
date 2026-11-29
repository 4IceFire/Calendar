"""Token-only, bounded console-strip controls on the existing dLive transport."""
import math
from dlive import DLiveMixerClient


def register(web):
    def strip(kind, number, operation):
        # Also fail closed when normal browser authentication is disabled or an
        # internal dispatcher is used. No personal-mix/browser grant escalation.
        principal = getattr(web.g, 'api_principal', {})
        if principal.get('type') != 'service_token':
            return web._api_json_error(403, 'forbidden', 'A dlive_control service token is required.')
        limits = DLiveMixerClient.STRIP_TYPES.get(kind)
        if not limits or not 1 <= number <= limits[2]:
            return web._api_json_error(400, 'invalid_target', 'Unsupported strip type or number.')
        body = None
        if operation != 'state':
            body = web.request.get_json(silent=True)
            if not isinstance(body, dict) or set(body) != {'value'}:
                return web._api_json_error(400, 'invalid_payload', 'Supply exactly one value field.')
            value = body['value']
            if operation == 'level':
                if type(value) not in (int, float) or not -150 <= value <= 10 or not math.isfinite(value):
                    return web._api_json_error(400, 'invalid_level', 'Level must be finite, -150 to +10 dB.')
            elif type(value) is not bool and value != 'toggle':
                return web._api_json_error(400, 'invalid_mute', 'Mute must be boolean or toggle.')
        # Existing setup lock binds authorization/provider/config/client through
        # dispatch. No new connection, queue, or alternate desk endpoint.
        with web._media_operation_lock:
            cfg = web.utils.get_config()
            if cfg.get('personal_mix_provider') != 'dlive':
                return web._api_json_error(409, 'wrong_provider', 'Select dLive in Personal Mixes setup first.')
            client = web._get_digico_client_from_config()
            if not isinstance(client, DLiveMixerClient):
                return web._api_json_error(503, 'unavailable', 'dLive transport unavailable.')
            if operation == 'state':
                return web.jsonify(client.strip_state(kind, number))
            details = dict(type=kind, number=number, operation=operation)
            try:
                requested = (client.set_strip_level(kind, number, body['value']) if operation == 'level'
                             else client.set_strip_mute(kind, number, body['value']))
            except ValueError as exc:
                web.log_event(action='dlive.strip.' + operation, status='failure', source='companion',
                              summary='dLive strip command rejected', details=details)
                return web._api_json_error(409, 'state_unavailable', str(exc))
            except OSError:
                web.log_event(action='dlive.strip.' + operation, status='failure', source='companion',
                              summary='dLive strip command failed or uncertain; not replayed', details=details)
                return web._api_json_error(503, 'unconfirmed', 'Command failed or uncertain; not queued or retried.')
            web.log_event(action='dlive.strip.' + operation, status='info', source='companion',
                          summary='dLive strip command sent; physical result unconfirmed', details=details)
            return web.jsonify(ok=True, requested=requested, confirmed=False)

    for operation, method in [('state', 'GET'), ('level', 'POST'), ('mute', 'POST')]:
        def handler(kind, number, operation=operation):
            return strip(kind, number, operation)
        web.app.add_url_rule('/api/dlive/strips/<kind>/<int:number>/' + operation,
                             endpoint='dlive_strip_' + operation, view_func=handler, methods=[method])
