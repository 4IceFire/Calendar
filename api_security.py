"""Service-token storage and validation for the TDeck HTTP API.

The module is deliberately independent from Flask so the web application and
``calendarctl`` can share the same token lifecycle implementation.  Only a
SHA-256 digest is stored; the high-entropy plaintext token is returned once at
creation time and cannot be recovered from ``auth.db``.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable


SERVICE_TOKEN_SCOPES = (
    "read",
    "timers",
    "props",
    "videohub",
    "routing_presets",
    "tvs",
    "atem",
    "propresenter",
    "ccb",
    "pixie",
    "digico",
    "dlive_control",
    "dlive_scene_recall",
    "calendar",
    "config",
    "admin",
)

SERVICE_TOKEN_CONSTRAINT_KEYS = (
    "allowed_paths",
    "tv_targets",
    "videohub_outputs",
    "videohub_inputs",
    "videohub_presets",
    "atem_sources",
    "routing_presets",
    "routing_outputs",
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: datetime | None = None) -> str:
    return (value or _utc_now()).isoformat(timespec="seconds")


def _parse_timestamp(value: str | None) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def token_digest(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def normalize_scopes(scopes: Iterable[str]) -> list[str]:
    values = {str(scope or "").strip().lower() for scope in scopes}
    values.discard("")
    unknown = sorted(values - set(SERVICE_TOKEN_SCOPES) - {"*"})
    if unknown:
        raise ValueError(f"Unknown service-token scope(s): {', '.join(unknown)}")
    if "*" in values:
        return ["*"]
    return sorted(values)


def normalize_constraints(constraints: dict | None) -> dict:
    raw = constraints if isinstance(constraints, dict) else {}
    unknown = sorted(set(raw) - set(SERVICE_TOKEN_CONSTRAINT_KEYS))
    if unknown:
        raise ValueError(f"Unknown service-token constraint(s): {', '.join(unknown)}")
    result: dict[str, list] = {}
    for key in ("allowed_paths", "tv_targets", "atem_sources"):
        values = sorted({str(item or "").strip() for item in (raw.get(key) or []) if str(item or "").strip()})
        if key == "allowed_paths":
            for value in values:
                method, separator, path = value.partition(" ")
                if not separator or method.upper() not in {"GET", "POST", "PUT", "PATCH", "DELETE"} or not path.startswith("/api/"):
                    raise ValueError("allowed_paths entries must look like 'POST /api/timers/apply'")
            values = [value.split(" ", 1)[0].upper() + " " + value.split(" ", 1)[1] for value in values]
        if values:
            result[key] = values
    for key in ("videohub_outputs", "videohub_inputs", "videohub_presets"):
        values = sorted({int(item) for item in (raw.get(key) or []) if int(item) > 0})
        if values:
            result[key] = values
    for key in ('routing_presets', 'routing_outputs'):
        if key not in raw:
            continue
        import re
        values = raw[key]
        if not isinstance(values, list) or not values:
            raise ValueError(f'{key} must be a nonempty explicit list; omit it for unrestricted access.')
        if key == 'routing_presets':
            if any(not isinstance(item, str) or not re.fullmatch(r'[a-f0-9]{32}', item) for item in values):
                raise ValueError('routing_presets needs exact saved preset IDs.')
        elif any(type(item) is not int or not 1 <= item <= 4096 for item in values):
            raise ValueError('routing_outputs needs positive integer ports up to 4096.')
        result[key] = sorted(set(values))
    return result


def ensure_service_token_schema(db_path: str | Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS service_tokens (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              description TEXT,
              token_prefix TEXT NOT NULL,
              token_hash TEXT NOT NULL UNIQUE,
              scopes_json TEXT NOT NULL,
              created_at TEXT NOT NULL,
              created_by TEXT,
              expires_at TEXT,
              last_used_at TEXT,
              revoked_at TEXT,
              revoked_by TEXT,
              constraints_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(service_tokens)").fetchall()}
        if "constraints_json" not in columns:
            conn.execute("ALTER TABLE service_tokens ADD COLUMN constraints_json TEXT NOT NULL DEFAULT '{}'")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_service_tokens_prefix "
            "ON service_tokens(token_prefix)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_service_tokens_active "
            "ON service_tokens(revoked_at, expires_at)"
        )
        conn.commit()
    finally:
        conn.close()


def create_service_token(
    db_path: str | Path,
    *,
    name: str,
    scopes: Iterable[str],
    description: str = "",
    created_by: str = "CLI",
    expires_at: str | None = None,
    expires_in_days: int | None = None,
    constraints: dict | None = None,
) -> dict:
    token_name = str(name or "").strip()
    if not token_name:
        raise ValueError("Token name is required")
    scope_list = normalize_scopes(scopes)
    constraint_values = normalize_constraints(constraints)
    if not scope_list:
        raise ValueError("At least one scope is required")
    if expires_at and expires_in_days is not None:
        raise ValueError("Use either expires_at or expires_in_days, not both")
    expiry = _parse_timestamp(expires_at)
    if expires_at and expiry is None:
        raise ValueError("expires_at must be an ISO-8601 timestamp")
    if expires_in_days is not None:
        days = int(expires_in_days)
        if days <= 0:
            raise ValueError("expires_in_days must be positive")
        expiry = _utc_now() + timedelta(days=days)
    if expiry is not None and expiry <= _utc_now():
        raise ValueError("Token expiry must be in the future")

    # The independently random prefix allows safe identification without
    # exposing any useful portion of the bearer secret.
    prefix = secrets.token_hex(6)
    plaintext = f"tdk_{prefix}_{secrets.token_urlsafe(32)}"
    digest = token_digest(plaintext)
    ensure_service_token_schema(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(
            """
            INSERT INTO service_tokens(
              name,description,token_prefix,token_hash,scopes_json,created_at,
              created_by,expires_at,constraints_json
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                token_name,
                str(description or "").strip() or None,
                prefix,
                digest,
                json.dumps(scope_list),
                _timestamp(),
                str(created_by or "CLI").strip() or "CLI",
                _timestamp(expiry) if expiry else None,
                json.dumps(constraint_values, sort_keys=True),
            ),
        )
        conn.commit()
        token_id = int(cur.lastrowid)
    finally:
        conn.close()
    return {
        "id": token_id,
        "name": token_name,
        "description": str(description or "").strip(),
        "token_prefix": prefix,
        "scopes": scope_list,
        "created_at": _timestamp(),
        "expires_at": _timestamp(expiry) if expiry else None,
        "constraints": constraint_values,
        "token": plaintext,
    }


def _row_to_public_dict(row: sqlite3.Row) -> dict:
    try:
        scopes = normalize_scopes(json.loads(str(row["scopes_json"] or "[]")))
    except Exception:
        scopes = []
    invalid_constraints = False
    try:
        constraints = normalize_constraints(json.loads(str(row["constraints_json"] or "{}")))
    except Exception:
        constraints = {}
        invalid_constraints = True
    now = _utc_now()
    expiry = _parse_timestamp(row["expires_at"])
    return {
        "id": int(row["id"]),
        "name": str(row["name"] or ""),
        "description": str(row["description"] or ""),
        "token_prefix": str(row["token_prefix"] or ""),
        "scopes": scopes,
        "constraints": constraints,
        "created_at": str(row["created_at"] or ""),
        "created_by": str(row["created_by"] or ""),
        "expires_at": str(row["expires_at"] or ""),
        "last_used_at": str(row["last_used_at"] or ""),
        "revoked_at": str(row["revoked_at"] or ""),
        "revoked_by": str(row["revoked_by"] or ""),
        "expired": bool(expiry and expiry <= now),
        "active": not invalid_constraints and not bool(row["revoked_at"]) and not bool(expiry and expiry <= now),
        "invalid_constraints": invalid_constraints,
    }


def list_service_tokens(db_path: str | Path) -> list[dict]:
    ensure_service_token_schema(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM service_tokens ORDER BY id ASC"
        ).fetchall()
        return [_row_to_public_dict(row) for row in rows]
    finally:
        conn.close()


def revoke_service_token(
    db_path: str | Path,
    identifier: str | int,
    *,
    revoked_by: str = "CLI",
) -> dict | None:
    ensure_service_token_schema(db_path)
    raw = str(identifier or "").strip()
    if not raw:
        raise ValueError("Token ID or prefix is required")
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        if raw.isdigit():
            row = conn.execute(
                "SELECT * FROM service_tokens WHERE id=?", (int(raw),)
            ).fetchone()
        else:
            rows = conn.execute(
                "SELECT * FROM service_tokens WHERE token_prefix LIKE ?",
                (raw + "%",),
            ).fetchall()
            if len(rows) > 1:
                raise ValueError("Token prefix is ambiguous; use the numeric ID")
            row = rows[0] if rows else None
        if row is None:
            return None
        if not row["revoked_at"]:
            conn.execute(
                "UPDATE service_tokens SET revoked_at=?, revoked_by=? WHERE id=?",
                (_timestamp(), str(revoked_by or "CLI"), int(row["id"])),
            )
            conn.commit()
        updated = conn.execute(
            "SELECT * FROM service_tokens WHERE id=?", (int(row["id"]),)
        ).fetchone()
        return _row_to_public_dict(updated)
    finally:
        conn.close()


def rotate_service_token(
    db_path: str | Path,
    identifier: str | int,
    *,
    name: str | None = None,
    created_by: str = "CLI",
    expires_at: str | None = None,
    expires_in_days: int | None = None,
) -> dict | None:
    """Atomically replace an active token while preserving its permissions.

    The old token is revoked in the same SQLite transaction that stores the
    replacement.  If either operation fails, both are rolled back.  As with
    creation, the replacement plaintext is returned once and never persisted.
    """
    raw = str(identifier or "").strip()
    if not raw:
        raise ValueError("Token ID or prefix is required")
    if expires_at and expires_in_days is not None:
        raise ValueError("Use either expires_at or expires_in_days, not both")
    expiry = _parse_timestamp(expires_at)
    if expires_at and expiry is None:
        raise ValueError("expires_at must be an ISO-8601 timestamp")
    if expires_in_days is not None:
        days = int(expires_in_days)
        if days <= 0:
            raise ValueError("expires_in_days must be positive")
        expiry = _utc_now() + timedelta(days=days)
    if expiry is not None and expiry <= _utc_now():
        raise ValueError("Token expiry must be in the future")

    ensure_service_token_schema(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        if raw.isdigit():
            old_row = conn.execute(
                "SELECT * FROM service_tokens WHERE id=?", (int(raw),)
            ).fetchone()
        else:
            rows = conn.execute(
                "SELECT * FROM service_tokens WHERE token_prefix LIKE ?",
                (raw + "%",),
            ).fetchall()
            if len(rows) > 1:
                raise ValueError("Token prefix is ambiguous; use the numeric ID")
            old_row = rows[0] if rows else None
        if old_row is None:
            conn.rollback()
            return None

        previous = _row_to_public_dict(old_row)
        if not previous["active"]:
            raise ValueError("Only an active token can be rotated")
        token_name = str(name or previous["name"]).strip()
        if not token_name:
            raise ValueError("Token name is required")
        scope_list = normalize_scopes(previous["scopes"])
        constraint_values = normalize_constraints(previous.get("constraints") or {})

        prefix = secrets.token_hex(6)
        plaintext = f"tdk_{prefix}_{secrets.token_urlsafe(32)}"
        now = _timestamp()
        cur = conn.execute(
            """
            INSERT INTO service_tokens(
              name,description,token_prefix,token_hash,scopes_json,created_at,
              created_by,expires_at,constraints_json
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                token_name,
                previous["description"] or None,
                prefix,
                token_digest(plaintext),
                json.dumps(scope_list),
                now,
                str(created_by or "CLI").strip() or "CLI",
                _timestamp(expiry) if expiry else None,
                json.dumps(constraint_values, sort_keys=True),
            ),
        )
        replacement_id = int(cur.lastrowid)
        revoked_at = _timestamp()
        revoked = conn.execute(
            """
            UPDATE service_tokens
            SET revoked_at=?, revoked_by=?
            WHERE id=? AND revoked_at IS NULL
            """,
            (
                revoked_at,
                str(created_by or "CLI").strip() or "CLI",
                int(old_row["id"]),
            ),
        )
        if revoked.rowcount != 1:
            raise RuntimeError("The previous token changed while it was being rotated")
        old_updated = conn.execute(
            "SELECT * FROM service_tokens WHERE id=?", (int(old_row["id"]),)
        ).fetchone()
        replacement_row = conn.execute(
            "SELECT * FROM service_tokens WHERE id=?", (replacement_id,)
        ).fetchone()
        conn.commit()

        replacement = _row_to_public_dict(replacement_row)
        replacement["token"] = plaintext
        return {
            "previous": _row_to_public_dict(old_updated),
            "replacement": replacement,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def authenticate_service_token_snapshot(
    conn: sqlite3.Connection, plaintext: str,
) -> tuple[dict | None, str | None]:
    """Read current authority on the caller's bounded write-reservation connection.

    Never initialize/repair schema or update last-used here. The caller owns the
    transaction, busy/progress deadlines, and connection lifetime through dispatch.
    Incomplete schema is unavailable storage, not permission to scan and send.
    """
    raw = str(plaintext or "").strip()
    if not raw or len(raw) > 512:
        return None, "invalid_token"
    required = {'id', 'name', 'description', 'token_prefix', 'token_hash',
                'scopes_json', 'constraints_json', 'created_at', 'created_by',
                'expires_at', 'last_used_at', 'revoked_at', 'revoked_by'}
    columns = {row[1] for row in conn.execute('PRAGMA table_info(service_tokens)')}
    indexes = {row[1] for row in conn.execute('PRAGMA index_list(service_tokens)')}
    if not required.issubset(columns) or not {
            'idx_service_tokens_prefix', 'idx_service_tokens_active'}.issubset(indexes):
        raise sqlite3.DatabaseError('Service-token schema unavailable')
    for name, expected in (
            ('idx_service_tokens_prefix', ['token_prefix']),
            ('idx_service_tokens_active', ['revoked_at', 'expires_at'])):
        # Fixed internal index names only; no caller data enters SQL syntax.
        actual = [row[2] for row in conn.execute('PRAGMA index_info(' + name + ')')]
        if actual != expected:
            raise sqlite3.DatabaseError('Service-token schema unavailable')
    cursor = conn.execute('SELECT * FROM service_tokens WHERE token_hash=?',
                          (token_digest(raw),))
    cursor.row_factory = sqlite3.Row
    row = cursor.fetchone()
    if row is None:
        return None, 'invalid_token'
    try:
        # Use the shared strict permission validator; malformed JSON/root types
        # must never normalize into unrestricted constraints in this snapshot.
        validate_token_permissions({'scopes': json.loads(row['scopes_json']),
                                    'constraints': json.loads(row['constraints_json'])})
    except (ValueError, TypeError):
        return None, 'invalid_token'
    public = _row_to_public_dict(row)
    if public['invalid_constraints'] or (row['expires_at'] and _parse_timestamp(row['expires_at']) is None):
        return None, 'invalid_token'
    if row['revoked_at']:
        return None, 'revoked_token'
    if public['expired']:
        return None, 'expired_token'
    return public, None


def authenticate_service_token(
    db_path: str | Path,
    plaintext: str,
    *,
    update_last_used: bool = True,
) -> tuple[dict | None, str | None]:
    raw = str(plaintext or "").strip()
    if not raw or len(raw) > 512:
        return None, "invalid_token"
    ensure_service_token_schema(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM service_tokens WHERE token_hash=?", (token_digest(raw),)
        ).fetchone()
        if row is None:
            return None, "invalid_token"
        public = _row_to_public_dict(row)
        if public["invalid_constraints"]:
            return None, "invalid_token"
        if row["revoked_at"]:
            return None, "revoked_token"
        if public["expired"]:
            return None, "expired_token"
        if update_last_used:
            previous = _parse_timestamp(row["last_used_at"])
            if previous is None or (_utc_now() - previous).total_seconds() >= 60:
                now = _timestamp()
                conn.execute(
                    "UPDATE service_tokens SET last_used_at=? WHERE id=?",
                    (now, int(row["id"])),
                )
                conn.commit()
                public["last_used_at"] = now
        return public, None
    finally:
        conn.close()


class ServiceTokenConflict(ValueError):
    pass


def validate_token_permissions(value: dict) -> dict:
    if not isinstance(value, dict) or set(value) != {'scopes', 'constraints'}:
        raise ValueError('Supply scopes and constraints only.')
    scopes, constraints = value['scopes'], value['constraints']
    if not isinstance(scopes, list) or not scopes or any(not isinstance(s, str) or not s.strip() for s in scopes):
        raise ValueError('Choose at least one valid scope.')
    if not isinstance(constraints, dict):
        raise ValueError('Constraints must be an object.')
    numeric = {'videohub_outputs', 'videohub_inputs', 'videohub_presets', 'routing_outputs'}
    for key, values in constraints.items():
        if key not in SERVICE_TOKEN_CONSTRAINT_KEYS or not isinstance(values, list) or not values:
            raise ValueError('Restrictions must be nonempty explicit lists; omit a restriction for unrestricted access.')
        if key in numeric:
            if any(type(n) is not int or n <= 0 for n in values):
                raise ValueError('Port and preset restrictions need positive whole numbers.')
        elif any(not isinstance(v, str) or not v.strip() for v in values):
            raise ValueError('Restrictions need nonempty strings.')
    normalized = normalize_scopes(scopes)
    if not normalized:
        raise ValueError('Choose at least one valid scope.')
    return {'scopes': normalized, 'constraints': normalize_constraints(constraints)}


def update_service_token_permissions(db_path, token_id, *, scopes, constraints, expected):
    desired = validate_token_permissions({'scopes': scopes, 'constraints': constraints})
    expected = validate_token_permissions(expected)
    ensure_service_token_schema(db_path)
    conn = sqlite3.connect(str(db_path)); conn.row_factory = sqlite3.Row
    try:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM service_tokens WHERE id=?', (token_id,)).fetchone()
        if row is None:
            raise KeyError(token_id)
        before = _row_to_public_dict(row)
        if before['invalid_constraints']:
            raise ValueError('This token has corrupt restrictions; revoke it and create a replacement.')
        current = {key: before[key] for key in ('scopes', 'constraints')}
        if current != expected:
            raise ServiceTokenConflict('Permissions changed in another editor. Refresh before saving.')
        conn.execute('UPDATE service_tokens SET scopes_json=?, constraints_json=? WHERE id=?',
                     (json.dumps(desired['scopes']), json.dumps(desired['constraints']), token_id))
        after = _row_to_public_dict(conn.execute('SELECT * FROM service_tokens WHERE id=?', (token_id,)).fetchone())
        conn.commit()
        return current, after
    finally:
        conn.close()


def token_allows(scopes: Iterable[str], required_scope: str, *, read_only: bool) -> bool:
    granted = {str(scope or "").strip().lower() for scope in scopes}
    if "*" in granted:
        return True
    required = str(required_scope or "read").strip().lower() or "read"
    if read_only and "read" in granted:
        return True
    return required in granted
