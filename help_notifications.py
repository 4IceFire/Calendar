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


def notification_payload(destination, delivery_id, item):
    source = item.get('source')
    if source is None and item.get('source_json'):
        source = json.loads(item['source_json'])
    return {'event_type': 'tdeck.help.v1', 'installation_id': source['installation_id'],
            'request_id': item['id'], 'category': item['category'],
            'destination': destination, 'delivery_id': delivery_id}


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
    if destination not in ROUTES:
        return 'failed', 'Unknown notification destination.'
    if item.get('source') or item.get('source_json'):
        payload = notification_payload(destination, delivery_id, item)
    else:
        # Private privileged relay -> installed deliver-only Hermes route.
        message = item.get('_relay_message') or ('TDeck Help: ' + item['category'] + ' request ' + item['id'] + '. Review the private Admin intake in TDeck.')
        payload = {'message': message, 'delivery_id': delivery_id, 'event_type': 'tdeck.help'}
    raw = json.dumps(payload, separators=(',', ':')).encode()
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
            raw_receipt = response.read(4097)
            if len(raw_receipt) > 4096:
                return 'uncertain', 'Receipt exceeds byte limit.'
            # Sized HTTPResponse.read() can return valid-looking JSON on early
            # EOF without raising IncompleteRead. Require framing completion too.
            if getattr(response, 'length', None) not in (None, 0):
                return 'uncertain', 'Incomplete HTTP receipt framing; reconcile before replay.'
            payload = json.loads(raw_receipt)
            if response.status == 200 and payload.get('status') == 'delivered' and payload.get('delivery_id') == delivery_id:
                return 'delivered', ''
            return 'uncertain', 'Receiver did not confirm delivery; duplicate/accepted is not a delivery receipt.'
    except urllib.error.HTTPError as error:
        code = error.code
        error.close()
        # 5xx/duplicate may hide a completed or partially completed send. Never
        # blindly resend through Hermes' failed-target duplicate cache.
        return ('uncertain' if code >= 500 else 'failed'), 'Receiver HTTP ' + str(code) + '; not acknowledged.'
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
    # Project private requests down to typed chat fields before the pipe.
    # Recipient snapshots and personal request text never leave this process.
    if item.get('source') or item.get('source_json'):
        source = item.get('source') or json.loads(item['source_json'])
        item = {'id': item['id'], 'category': item['category'], 'source': {'installation_id': source['installation_id']}}
    raw = json.dumps([base_url, secret, destination, delivery_id, item])
    if len(raw.encode()) > 8192:
        return 'failed', 'Local sender envelope exceeds byte limit; no send attempted.'
    try:
        child = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--send-one'],
            input=raw,
            capture_output=True, text=True, timeout=8, check=True,
            **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}))
        state, error = json.loads(child.stdout)
        if state not in ('delivered', 'failed', 'uncertain'):
            raise ValueError('Invalid sender result')
        return state, error
    except Exception:
        return 'uncertain', 'Sender deadline or process failure; delivery may have occurred. Reconcile before replay.'


def drain_once(store, *, base_url, secrets, include_legacy=False):
    """Claim at most 20 destinations; never hold a DB lock during network I/O."""
    processed = 0
    now = time.time()
    with closing(store.connect()) as conn, conn:
        conn.execute("UPDATE deliveries SET state='uncertain',last_error='Worker interrupted; reconcile before replay.' WHERE state='sending' AND next_attempt<? AND (? OR request_id IN (SELECT id FROM requests WHERE source_json IS NOT NULL))", (now, include_legacy))
    for _ in range(20):
        with closing(store.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("SELECT d.*,r.category,r.id,r.source_json FROM deliveries d JOIN requests r ON r.id=d.request_id WHERE d.destination IN ('discord','telegram') AND (r.source_json IS NOT NULL OR ?) AND d.state IN ('pending','failed') AND d.next_attempt<=? ORDER BY r.created_at,d.destination LIMIT 1", (include_legacy, time.time())).fetchone()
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
        raw = sys.stdin.read(8193)
        if len(raw.encode()) > 8192:
            raise ValueError('Sender envelope exceeds byte limit')
        print(json.dumps(send(*json.loads(raw))))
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
