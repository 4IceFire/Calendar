"""Bounded outbox runner, separate from Flask/hardware workers.

No LLM, request text, client-selected destination, gateway setup or service changes.
"""
import argparse
from contextlib import closing
import hashlib
import hmac
import ipaddress
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from help_requests import DESTINATIONS, HelpStore

ROUTES = {target: 'tdeck-help-' + target for target in DESTINATIONS}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send(base_url, secret, destination, delivery_id, item):
    parsed = urllib.parse.urlsplit(base_url)
    try:
        loopback = ipaddress.ip_address(parsed.hostname or '').is_loopback
    except ValueError:
        loopback = parsed.hostname == 'localhost'
    if (parsed.scheme != 'https' and not (parsed.scheme == 'http' and loopback)) or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
        return 'failed', 'Receiver must be an HTTPS origin (HTTP allowed only on loopback).'
    if not secret:
        return 'failed', 'Receiver secret not provisioned.'
    # Never forward free text/diagnostics/identity: prevents credentials, markup,
    # mentions and prompt injection crossing the chat boundary.
    message = 'TDeck Help: ' + item['category'] + ' request ' + item['id'] + '. Review the private Admin intake in TDeck.'
    raw = json.dumps({'message': message, 'delivery_id': delivery_id, 'event_type': 'tdeck.help'}, separators=(',', ':')).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), stamp.encode() + b'.' + raw, hashlib.sha256).hexdigest()
    req = urllib.request.Request(base_url.rstrip('/') + '/webhooks/' + ROUTES[destination], data=raw, headers={
        'Content-Type': 'application/json', 'X-Webhook-Timestamp': stamp,
        'X-Webhook-Signature-V2': signature, 'X-Request-ID': delivery_id}, method='POST')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=3) as response:
            # Complete a size-limited receipt, including fragmented packets. The
            # enclosing sender process deadline bounds even a drip-fed body.
            payload = json.loads(response.read(4097))
            if response.status == 200 and payload.get('status') == 'delivered' and payload.get('delivery_id') == delivery_id:
                return 'delivered', ''
            return 'uncertain', 'Receiver did not confirm delivery; duplicate/accepted is not a delivery receipt.'
    except urllib.error.HTTPError as error:
        code = error.code
        error.close()
        return 'failed', 'Receiver HTTP ' + str(code) + '; not acknowledged.'
    except Exception:
        # Do not record exception text: URLs, secrets and platform diagnostics
        # can be present in transport exceptions. A timeout may have delivered.
        return 'uncertain', 'No valid delivery receipt; delivery may have occurred. Reconcile before replay.'


def bounded_send(base_url, secret, destination, delivery_id, item):
    # A process deadline also bounds DNS/TLS and drip-fed HTTP headers. Secret
    # travels on a private stdin pipe, never argv, logs or repository config.
    import subprocess
    import sys
    from pathlib import Path
    try:
        child = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--send-one'],
            input=json.dumps([base_url, secret, destination, delivery_id, item]),
            capture_output=True, text=True, timeout=8, check=True,
            **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}))
        state, error = json.loads(child.stdout)
        if state not in ('delivered', 'failed', 'uncertain'):
            raise ValueError('Invalid sender result')
        return state, error
    except Exception:
        return 'uncertain', 'Sender deadline or process failure; delivery may have occurred. Reconcile before replay.'


def drain_once(store, *, base_url, secrets):
    """Claim at most 20 destinations; never hold a DB lock during network I/O."""
    processed = 0
    now = time.time()
    with closing(store.connect()) as conn, conn:
        conn.execute("UPDATE deliveries SET state='uncertain',last_error='Worker interrupted; reconcile before replay.' WHERE state='sending' AND next_attempt<?", (now,))
    for _ in range(20):
        with closing(store.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("SELECT d.*,r.category,r.id FROM deliveries d JOIN requests r ON r.id=d.request_id WHERE d.state IN ('pending','failed') AND d.next_attempt<=? ORDER BY r.created_at,d.destination LIMIT 1", (time.time(),)).fetchone()
            if row is None:
                break
            item = dict(row)
            conn.execute("UPDATE deliveries SET state='sending',attempts=attempts+1,next_attempt=? WHERE delivery_id=?", (time.time() + 30, item['delivery_id']))
        state, error = bounded_send(base_url, secrets.get(item['destination'], ''), item['destination'], item['delivery_id'], item)
        with closing(store.connect()) as conn, conn:
            conn.execute('UPDATE deliveries SET state=?,last_error=?,next_attempt=? WHERE delivery_id=? AND state=\'sending\'',
                         (state, error, time.time() + min(3600, 30 * 2 ** min(item['attempts'], 7)), item['delivery_id']))
        processed += 1
    return processed


def main():
    import sys
    if sys.argv[1:] == ['--send-one']:
        # Internal pipe protocol, not an HTTP endpoint or client input surface.
        print(json.dumps(send(*json.loads(sys.stdin.read(8192)))))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, help='Private help_requests.db path; never auth.db')
    parser.add_argument('--once', action='store_true', help='Drain one bounded batch then exit')
    args = parser.parse_args()
    store = HelpStore(args.database)
    while True:
        drain_once(store, base_url=os.environ.get('TDECK_HELP_RECEIVER_ORIGIN', ''),
                   secrets={target: os.environ.get('TDECK_HELP_' + target.upper() + '_SECRET', '') for target in DESTINATIONS})
        if args.once:
            return
        time.sleep(10)


if __name__ == '__main__':
    main()
