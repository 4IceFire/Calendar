# Help/request v1 (local candidate)

## Using Help

Log in, open **Account menu → Help**, choose **Problem/help**, **Access request** or
**Feature suggestion**, then enter a subject (120 characters maximum) and description
(4,000 characters maximum). Choose **Send request**. Only **Your request has been
saved.** confirms durable storage; the form clears after that response. A lost
response leaves the form unchanged and locked to the pending content: choose
**Send request** again, without reloading, to retry the same submission identity.
Reloading/closing the page discards that pending identity; if a response was lost,
ask an administrator to check before submitting a fresh form.

There is no user history, status view, tracking link, conversation or attachments.
Help works for authenticated users without operational page grants. Authentication
must be enabled; anonymous/auth-disabled use, service tokens and scheduler calls
are denied. Requests never grant access. Feature suggestions remain intake until
the owner explicitly admits them through Billy; admission is not plan approval.
Never include credentials, private diagnostic dumps or session information.

## Admin intake

A protected Admin opens **Help → Admin intake** (`/admin/help-requests`). View
submitter identity, UTC submission time, description, status and each delivery's
state. Select **New**, **In progress** or **Resolved** to autosave. Stale tabs are
rejected using a monotonic revision; **Refresh** before editing again. **Older
requests** pages through batches of 100; **Refresh** returns to newest. Ordinary
`page:admin` access is insufficient. All intake APIs are browser-only and mutations
use the central session/CSRF/origin/rate gates, including `/api/v1` aliases.

`help.submit` and `help.triage` use the existing Activity Log with inferred actor;
request bodies, secrets and notification credentials are not logged. No automatic
Kanban integration exists.

## Persistence and backup

`help_requests.db` lives beside `auth.db`, separate from Config ZIP transport.
Back it up privately as a SQLite database (use SQLite backup API while running,
or copy while both app and notification runner are stopped). New POSIX files use
0600; on Windows provision a private service-account ACL on the containing folder.
Keep the database, journals and receiver secrets out of Git and web/static roots.
Request and both outbox destinations commit in one transaction. Exact retries are
unique per authenticated actor plus retry key; conflicting content gets 409.
Concurrent retries and restarts preserve deduplication. New intake is limited to
10 requests per actor per hour, additionally to the shared API write limit.

## Notification runner — NOT provisioned or deployed

The web process only saves the outbox. It never starts a sender, does network I/O
for notifications, or changes hardware. A separately supervised process runs:

```sh
python help_notifications.py --database /private/path/help_requests.db
# Or one bounded batch for an approved scheduled invocation:
python help_notifications.py --database /private/path/help_requests.db --once
```

Deployment-side secret environment (not config.json/source/logs):

- `TDECK_HELP_RECEIVER_ORIGIN`: approved HTTPS origin, no path/query/credentials.
  HTTP is accepted only for loopback fixtures; proxies and redirects are disabled.
- `TDECK_HELP_DISCORD_SECRET`, `TDECK_HELP_TELEGRAM_SECRET`: independent receiver
  route secrets.

Fixed paths are `/webhooks/tdeck-help-discord` and
`/webhooks/tdeck-help-telegram`. Hermes route settings must be deployment-owned:
`signature: generic`, `deliver_only: true`, `prompt: "{message}"`,
`mirror_to_session: false`, no scripts/skills/agent processing and no dynamic
recipient templates. The fixed Discord destination is channel
`1554430063393640518` in guild `1554420448077549630`; Telegram is existing Home
chat `8620327513`. Set `deliver: discord` / `telegram` and fixed
`deliver_extra.chat_id` accordingly. Client requests cannot choose destinations.

Messages intentionally contain only request category, opaque request ID and a
reminder to open private Admin intake. No free text or submitter name crosses the
chat boundary, preventing broadcast mentions, markup/credential leakage and prompt
injection. HMAC V2 signs `<timestamp>.<raw body>` with SHA-256; headers are
`X-Webhook-Timestamp`, hex `X-Webhook-Signature-V2`, and stable `X-Request-ID`.
The body also includes the stable delivery ID. Only a matching `200` response with
`status: delivered` and the exact `delivery_id` acknowledges delivery.

The runner claims up to 20 destinations per batch. HTTP socket timeouts are 3s;
a child-process deadline of 8s bounds DNS/TLS/headers/body too. No database lock is
held during I/O. Confirmed destinations are never replayed; explicit HTTP failures
retry with backoff (30s up to 1h). Timeout/malformed/nonreceipt/duplicate responses
and interrupted claims become **uncertain**, not success, and stop automatic
replay. A process interrupted while sending is reconciled as uncertain after its
30s lease. An administrator must inspect the actual destination before an approved
manual reconciliation; no replay/permission-grant UI is included in v1.

### Release prerequisites / discovered receiver limitation

Official Hermes webhook docs and the installed receiver implementation were
inspected on November 28, 2026. Webhooks were not provisioned in the active gateway;
this work does not enable them, restart services, change networking or claim live
Discord/Telegram delivery. A synthetic loopback receiver exercised both destinations,
success/partial failure/retry; a second test used the actual installed Hermes
adapter with an inert chat callback and real signed HTTP.

**Important:** installed Hermes records direct-delivery IDs before the target
acknowledges. A 502 followed by a same-ID retry can return `duplicate` even though
the target previously failed. The app correctly records this as uncertain. Before
release, separately authorize/provision a private authenticated receiver and
resolve/verify its durable failure/dedup receipt semantics; merely enabling the
current webhook is not proof of reliable failed-target recovery. Never fix this by
changing the delivery ID after a timeout or claiming exactly-once physical delivery.
Then wire fixed routes, secrets/TLS/network access and a supervised runner, verify
actual Discord/Telegram receipts, and test restart/recovery. These live changes and
any Hermes correction are outside this local-only feature grant.

## Isolated verification

```sh
python -m unittest discover -s tests -p 'test_help_*.py' -v
python tests/help_ui_harness.py --ready-file "$TMPDIR/help-ready.json"
# Read the loopback URL from the ready file, require /__help_fixture__/health marker:
TDECK_BASE_URL=http://127.0.0.1:PORT npx playwright test tests/browser/help.spec.js --workers=1
# Optional real installed receiver contract, no gateway/adapters/service setup:
python tests/help_hermes_contract.py --hermes-source /path/to/inspected/hermes-agent
```

Fixture authentication/storage are synthetic; cold import redirects the checkout
Auth DB and disables import-time workers. Hardware/outbound connections are blocked.
Browser checks cover all five configured projects, malicious text rendering,
durable confirmation/Admin triage, reload persistence and a genuinely committed
POST whose browser response is dropped before retry. These do not prove physical
devices, real chat delivery, owner acceptance, merge or deployment.
