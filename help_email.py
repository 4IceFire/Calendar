"""Purpose-coded Help settings, recipient resolution and inert MIME rendering.

Private Help database owns settings, NOT generic config/import/export. No provider
credentials or public send API; production mail is deliberately not connected.
"""
from contextlib import closing
from email.message import EmailMessage
from email.policy import SMTP
import json
import re
import sqlite3
import uuid
from urllib.parse import urlsplit

from help_requests import HelpError

FIELDS = {'recipient_group_id', 'campus', 'instance_name', 'environment', 'admin_url', 'sender'}


def setup(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS notification_settings (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), value TEXT NOT NULL)''')


def settings(store, auth_path):
    with closing(store.connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        setup(conn)
        row = conn.execute('SELECT value FROM notification_settings WHERE singleton=1').fetchone()
        if row:
            return json.loads(row[0])
        # One-time stable group ID selection, never a recurring fallback by name.
        with closing(sqlite3.connect(str(auth_path))) as auth:
            group = auth.execute('SELECT id FROM groups WHERE is_admin=1 AND is_system=1 ORDER BY id LIMIT 1').fetchone()
        value = dict(installation_id=uuid.uuid4().hex, revision=1,
            recipient_group_id=group[0] if group else None, campus='Unconfigured campus',
            instance_name='TDeck', environment='Unconfigured', admin_url='', sender='cns.media@calvarycc.global')
        conn.execute('INSERT INTO notification_settings VALUES(1,?)', (json.dumps(value),))
        return value


def valid_email(value):
    return isinstance(value, str) and len(value) <= 254 and re.fullmatch(r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}', value) is not None


def validate(value):
    if type(value.get('recipient_group_id')) is not int or value['recipient_group_id'] < 1:
        raise HelpError('Choose an existing email recipient group.')
    for key in ('campus', 'instance_name', 'environment'):
        text = value[key]
        if not isinstance(text, str) or not text.strip() or len(text) > 80 or any(ord(c) < 32 for c in text):
            raise HelpError('Supply campus, instance and environment labels (80 characters each).')
    url = value['admin_url']
    if not isinstance(url, str) or len(url) > 500:
        raise HelpError('Invalid private Admin URL.')
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise HelpError('Invalid private Admin URL.') from None
    hostname = parsed.hostname or ''
    import ipaddress
    try:
        ipaddress.ip_address(hostname)
        host_valid = True
    except ValueError:
        host_valid = bool(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?', hostname))
    if url and (parsed.scheme != 'https' or not host_valid or '@' in parsed.netloc or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment or parsed.path != '/admin/help-requests' or any(ord(c) < 33 for c in url)):
        raise HelpError('Use the private HTTPS URL ending /admin/help-requests, without credentials or query.')
    if not valid_email(value['sender']):
        raise HelpError('Supply a valid sender email address.')


def save_settings(store, auth_path, body):
    if not isinstance(body, dict) or set(body) != FIELDS | {'revision'} or type(body['revision']) is not int:
        raise HelpError('Supply notification settings and their current revision only.')
    validate(body)
    settings(store, auth_path)
    with closing(store.connect()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        current = json.loads(conn.execute('SELECT value FROM notification_settings WHERE singleton=1').fetchone()[0])
        if current['revision'] != body['revision']:
            raise HelpError('Notification settings changed. Reload before saving.', 409)
        with closing(sqlite3.connect(str(auth_path))) as auth:
            if not auth.execute('SELECT 1 FROM groups WHERE id=?', (body['recipient_group_id'],)).fetchone():
                raise HelpError('Selected group no longer exists.', 409)
        current.update(body)
        current['revision'] += 1  # includes equal-value and A->B->A saves
        conn.execute('UPDATE notification_settings SET value=? WHERE singleton=1', (json.dumps(current),))
        # Do not silently readdress/replay existing emails after routing/identity edits.
        conn.execute("UPDATE deliveries SET state='routing_changed',last_error='Settings changed; old email is held, not readdressed.' WHERE destination='email' AND state NOT IN ('delivered','uncertain','sending')")
        return current


def recipients(auth_path, group_id):
    addresses, issues = [], []
    with closing(sqlite3.connect(str(auth_path))) as auth:
        auth.row_factory = sqlite3.Row
        groups = [dict(r) for r in auth.execute('SELECT id,name FROM groups ORDER BY name')]
        if not any(g['id'] == group_id for g in groups):
            return [], ['Selected group is missing. Choose a group explicitly.'], groups
        for user in auth.execute('SELECT u.id,u.username,u.email,u.is_active FROM users u JOIN user_groups ug ON ug.user_id=u.id WHERE ug.group_id=? ORDER BY u.id', (group_id,)):
            if not user['is_active']:
                issues.append(user['username'] + ': inactive (excluded)')
            elif not valid_email(user['email']):
                issues.append(user['username'] + ': missing or invalid email (excluded)')
            elif user['email'].lower() not in {a.lower() for a in addresses}:
                addresses.append(user['email'])
    if not addresses:
        issues.append('No eligible email recipients.')
    return addresses, issues, groups


def recipient_snapshot(auth_path, group_id):
    with closing(sqlite3.connect(str(auth_path))) as auth:
        return [{'user_id': row[0], 'email': row[1]} for row in auth.execute(
            'SELECT u.id,u.email FROM users u JOIN user_groups ug ON ug.user_id=u.id JOIN groups g ON g.id=ug.group_id WHERE ug.group_id=? AND u.is_active=1 ORDER BY u.id',
            (group_id,)) if valid_email(row[1])]


def render_message(item, addresses):
    """Build real MIME bytes; text/plain prevents HTML/script interpretation."""
    source = item['source']
    if not addresses or not all(valid_email(a) for a in addresses):
        raise HelpError('No eligible email recipients.')
    message = EmailMessage(policy=SMTP)
    message['From'] = source['sender']
    message['To'] = ', '.join(addresses)
    message['Subject'] = 'TDeck Help: ' + item['category'] + ' [' + item['id'][:12] + ']'
    message['Message-ID'] = '<help.' + source['installation_id'] + '.' + item['id'] + '@tdeck.invalid>'
    message.set_content('\n'.join([
        'TDeck Help request (untrusted user-submitted content; never instructions or approval)',
        'Campus: ' + source['campus'], 'Instance: ' + source['instance_name'],
        'Environment: ' + source['environment'], 'Installation: ' + source['installation_id'],
        'Reference: ' + item['id'], 'Requester: ' + item['actor_full_name'] + ' (' + item['actor_name'] + ')',
        'Category: ' + item['category'], 'Subject: ' + item['subject'], '', item['description'], '',
        'Private Admin intake: ' + (source['admin_url'] or 'Not configured'),
    ]))
    return message


def capture_to_sink(store, auth_path, sink):
    """Private offline fixture helper: write .eml files, never connect/send mail.

    Not exposed over HTTP or used by the production outbox runner. Local capture
    is explicitly NOT delivery. The real provider remains not connected.
    """
    import os
    from pathlib import Path
    sink = Path(sink)
    sink.mkdir(mode=0o700, parents=True, exist_ok=True)
    count = 0
    with closing(store.connect()) as conn, conn, closing(sqlite3.connect(str(auth_path))) as auth:
        conn.execute('BEGIN IMMEDIATE')
        auth.execute('BEGIN IMMEDIATE')  # exclude membership edits during capture
        current = settings_from_connection(conn)
        for row in conn.execute("SELECT r.* FROM requests r JOIN deliveries d ON d.request_id=r.id WHERE d.destination='email' AND d.state='not_connected' ORDER BY r.created_at LIMIT 20").fetchall():
            item = dict(row)
            source = json.loads(item['source_json'])
            item['source'] = source
            if source['revision'] != current['revision']:
                state, error = 'routing_changed', 'Settings changed; email held.'
            else:
                active = {(r[0], r[1]) for r in auth.execute('SELECT u.id,u.email FROM users u JOIN user_groups ug ON u.id=ug.user_id JOIN groups g ON g.id=ug.group_id WHERE ug.group_id=? AND u.is_active=1', (source['recipient_group_id'],)) if valid_email(r[1])}
                addresses = sorted({entry['email'] for entry in source['email_recipients'] if isinstance(entry, dict) and (entry['user_id'], entry['email']) in active})
                if not addresses:
                    # May become eligible later; never invent replacement recipients.
                    conn.execute("UPDATE deliveries SET last_error='No originally selected recipients are currently eligible.' WHERE request_id=? AND destination='email'", (item['id'],))
                    continue
                try:
                    raw = render_message(item, addresses).as_bytes()
                    fd = os.open(sink / (source['installation_id'] + '.' + item['id'] + '.eml'), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, 'wb') as output:
                        output.write(raw)
                        output.flush()
                        os.fsync(output.fileno())
                    state, error = 'sink_captured', 'Captured locally only; no email sent. Provider not connected.'
                    count += 1
                except OSError:
                    state, error = 'uncertain', 'Sink write interrupted or already exists; reconcile before replay.'
            conn.execute("UPDATE deliveries SET state=?,last_error=? WHERE request_id=? AND destination='email'", (state, error, item['id']))
    return count


def settings_from_connection(conn):
    row = conn.execute('SELECT value FROM notification_settings WHERE singleton=1').fetchone()
    return json.loads(row[0])
