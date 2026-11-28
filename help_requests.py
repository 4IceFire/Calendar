"""Private durable Help intake. No auth, hardware or notification I/O here."""
from contextlib import closing
from datetime import datetime, timezone
import sqlite3
import uuid

DESTINATIONS = ('discord', 'telegram')


class HelpError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class HelpStore:
    def __init__(self, path):
        self.path = str(path)
        import os
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with closing(self.connect()) as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS requests (
                    id TEXT PRIMARY KEY, actor_id INTEGER NOT NULL, actor_name TEXT NOT NULL,
                    retry_key TEXT NOT NULL, category TEXT NOT NULL, subject TEXT NOT NULL,
                    description TEXT NOT NULL, created_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new', revision INTEGER NOT NULL DEFAULT 1,
                    UNIQUE(actor_id, retry_key));
                CREATE TABLE IF NOT EXISTS deliveries (
                    request_id TEXT NOT NULL, destination TEXT NOT NULL,
                    delivery_id TEXT NOT NULL UNIQUE, state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '', PRIMARY KEY(request_id,destination));
            ''')

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=3)
        conn.row_factory = sqlite3.Row
        return conn

    def submit(self, actor_id, actor_name, retry_key, category, subject, description):
        import re
        if not isinstance(retry_key, str) or not re.fullmatch(r'[a-f0-9]{32}', retry_key):
            raise HelpError('Invalid submission identity.')
        if category not in ('problem', 'access', 'feature'):
            raise HelpError('Choose a request type.')
        for text, limit in ((subject, 120), (description, 4000)):
            if not isinstance(text, str) or not text.strip() or len(text) > limit or any(ord(c) < 32 and c not in '\n\r\t' for c in text):
                raise HelpError('Supply a subject (120 characters) and description (4000 characters).')
        subject, description = subject.strip(), description.strip()
        now = datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            previous = conn.execute('SELECT * FROM requests WHERE actor_id=? AND retry_key=?',
                                    (actor_id, retry_key)).fetchone()
            if previous:
                if (previous['category'], previous['subject'], previous['description']) != (category, subject, description):
                    raise HelpError('This submission identity already saved different content. Reload to start a new request.', 409)
                return dict(previous), False
            from datetime import timedelta
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
            if conn.execute('SELECT COUNT(*) FROM requests WHERE actor_id=? AND created_at>?', (actor_id, cutoff)).fetchone()[0] >= 10:
                raise HelpError('Too many requests. Try again in an hour.', 429)
            identity = uuid.uuid4().hex
            conn.execute('INSERT INTO requests(id,actor_id,actor_name,retry_key,category,subject,description,created_at) VALUES(?,?,?,?,?,?,?,?)',
                         (identity, actor_id, actor_name, retry_key, category, subject, description, now))
            conn.executemany('INSERT INTO deliveries(request_id,destination,delivery_id) VALUES(?,?,?)',
                             [(identity, target, identity + '-' + target) for target in DESTINATIONS])
            return dict(conn.execute('SELECT * FROM requests WHERE id=?', (identity,)).fetchone()), True

    def triage(self, identity, status, revision):
        if status not in ('new', 'in_progress', 'resolved') or type(revision) is not int or revision < 1:
            raise HelpError('Supply a valid status and current revision.')
        with closing(self.connect()) as conn, conn:
            cursor = conn.execute('UPDATE requests SET status=?,revision=revision+1 WHERE id=? AND revision=?', (status, identity, revision))
            if cursor.rowcount != 1:
                raise HelpError('Request changed. Reload before saving.', 409)

    def list_requests(self, offset=0):
        if type(offset) is not int or offset < 0:
            raise HelpError('Invalid intake page.')
        with closing(self.connect()) as conn:
            result = [dict(row) for row in conn.execute('SELECT * FROM requests ORDER BY created_at DESC,id DESC LIMIT 100 OFFSET ?', (offset,))]
            for item in result:
                item['deliveries'] = [dict(row) for row in conn.execute('SELECT * FROM deliveries WHERE request_id=? ORDER BY destination', (item['id'],))]
            return result
