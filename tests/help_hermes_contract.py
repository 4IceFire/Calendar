"""Optional contract check against an inspected installed Hermes source tree.

Runs only a local aiohttp receiver with inert delivery callback, never a gateway
or real chat adapter. Usage: python tests/help_hermes_contract.py --hermes-source PATH
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

async def exercise():
    from aiohttp import web
    from gateway.config import PlatformConfig
    from gateway.platforms.webhook import WebhookAdapter
    from gateway.platforms.base import SendResult
    from help_notifications import drain_once
    from help_requests import HelpStore
    routes = {f'tdeck-help-{target}': {'signature': 'generic', 'secret': 'synthetic-secret',
        'deliver': target, 'deliver_only': True, 'mirror_to_session': False,
        'deliver_extra': {'chat_id': 'synthetic-only'}, 'prompt': '{message}'} for target in ('discord', 'telegram')}
    adapter = WebhookAdapter(PlatformConfig(enabled=True, extra={'host': '127.0.0.1', 'port': 0, 'routes': routes}))
    receipts = []
    failures = {'telegram': True}
    async def receive(content, delivery):
        receipts.append({'destination': delivery['deliver'], 'message': content})
        return SendResult(success=not failures.get(delivery['deliver'], False))
    adapter._direct_deliver = receive
    app = web.Application()
    app.router.add_post('/webhooks/{route_name}', adapter._handle_webhook)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '127.0.0.1', 0)
    await site.start()
    try:
        port = site._server.sockets[0].getsockname()[1]
        store = HelpStore(Path(os.environ['HERMES_HOME']) / 'help.db')
        store.submit(2, '@everyone', 'a' * 32, 'feature', 'SECRET', 'SECRET')
        options = {'base_url': f'http://127.0.0.1:{port}', 'secrets': {'discord': 'synthetic-secret', 'telegram': 'synthetic-secret'}, 'include_legacy': True}
        await asyncio.to_thread(drain_once, store, **options)
        states = {d['destination']: d['state'] for d in store.list_requests()[0]['deliveries']}
        assert states == {'discord': 'delivered', 'telegram': 'uncertain'}, states
        failures.clear()
        from contextlib import closing
        with closing(store.connect()) as conn, conn:
            conn.execute('UPDATE deliveries SET next_attempt=0')
        await asyncio.to_thread(drain_once, store, **options)
        states = {d['destination']: d['state'] for d in store.list_requests()[0]['deliveries']}
        assert states == {'discord': 'delivered', 'telegram': 'uncertain'}, states
        assert len(receipts) == 2  # uncertain destination was NOT auto-replayed
        from help_notifications import send, bounded_send
        telegram_id = next(d['delivery_id'] for d in store.list_requests()[0]['deliveries'] if d['destination'] == 'telegram')
        state, _ = await asyncio.to_thread(send, options['base_url'], 'synthetic-secret', 'telegram', telegram_id, {'id': store.list_requests()[0]['id'], 'category': 'feature'})
        assert state == 'uncertain' and len(receipts) == 2  # real installed cached duplicate
        from help_relay import Relay, make_server
        import threading
        source = dict(installation_id='1'*32, campus='Synthetic campus', instance_name='Contract fixture', environment='Dev', admin_url='https://private.invalid/admin/help-requests')
        def upstream(target, identity, message):
            return bounded_send(options['base_url'], 'synthetic-secret', target, identity, {'_relay_message': message})
        relay = Relay(Path(os.environ['HERMES_HOME']) / 'relay.db', {source['installation_id']: dict(source, secret='synthetic-secret')}, upstream)
        local = make_server(relay)
        thread = threading.Thread(target=local.serve_forever, daemon=True)
        thread.start()
        try:
            typed_store = HelpStore(Path(os.environ['HERMES_HOME']) / 'typed-help.db')
            typed_store.submit(2, '@everyone', 'a'*32, 'access', 'SECRET', 'SECRET', source=source)
            typed_options = dict(base_url=f'http://127.0.0.1:{local.server_port}', secrets=options['secrets'])
            await asyncio.to_thread(drain_once, typed_store, **typed_options)
            typed_states = {d['destination']: d['state'] for d in typed_store.list_requests()[0]['deliveries']}
            assert typed_states == {'discord':'delivered', 'telegram':'delivered', 'email':'not_connected'}, typed_states
            assert len(receipts) == 4
            await asyncio.to_thread(drain_once, typed_store, **typed_options)
            assert len(receipts) == 4
        finally:
            await asyncio.to_thread(local.shutdown)
            local.server_close()
            thread.join(2)
        assert 'SECRET' not in json.dumps(receipts) and '@everyone' not in json.dumps(receipts)
        print(json.dumps({'contract': 'installed-Hermes-HMAC-v2-direct-delivery', 'receipts': receipts,
                          'after_retry': states, 'limitation': 'Hermes caches failed delivery IDs before target acknowledgement; duplicate is not a receipt.'}, indent=2))
    finally:
        await runner.cleanup()

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--hermes-source', required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(args.hermes_source).resolve()))
    with tempfile.TemporaryDirectory(prefix='help-hermes-contract-', dir=os.environ.get('TMPDIR')) as root:
        os.environ['HERMES_HOME'] = root
        asyncio.run(exercise())
