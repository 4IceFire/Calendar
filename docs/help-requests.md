# Help requests, Billy alerts and automatic Help email

## Users: submit and confirm

Open **Account menu → Help**, choose **Problem/help**, **Access request** or
**Feature suggestion**, and enter a subject (120 characters) and description
(4,000 characters). **Send request** confirms only after durable storage. The
confirmation is **Your request has been saved.** The form then clears.

If the response is lost, keep the form and choose **Send request** again to retry
its same identity. Do not reload and submit a new form until an Admin checks for
the original. There is no user history, tracking/status API, conversation or
attachment feature. Requests never grant access, run equipment, wake an agent,
auto-reply or enter the backlog. Do not include passwords, tokens or private logs.
Authentication must be enabled; anonymous, service-token and scheduler use is denied.

## Protected Admin: configure this installation

On **Config**, expand **Help notifications and email**. This section and its
browser-only API require protected Admin membership; `page:config` or `page:admin`
alone is insufficient. It has its own **Save notification settings** button;
ordinary **Save Changes** does not own these settings.

- **Email recipient group** initially selects the existing protected Admin group's
  stable ID, once. Choose another existing group if desired. Selection does not
  create groups, change membership or grant/revoke permissions. Renaming retains
  selection; deleting it displays a missing-group warning, never an Admin fallback.
- Set **Campus name**, **Instance display name** and **Environment label** for this
  installation. Defaults say **Unconfigured campus**, **TDeck**, **Unconfigured**;
  the application does not guess a campus or assert Production/Dev.
- **Nominated sender** defaults to `cns.media@calvarycc.global`. This is configuration,
  not proof of mailbox ownership, provider access or send permission.
- **Private Admin URL** must be an authenticated private HTTPS address ending
  `/admin/help-requests`, without query, fragment, userinfo or credentials. TDeck
  validates its shape, not its private reachability: the release operator verifies
  routing/authentication. Do not supply a public intake or bypass link.
- **Installation identity** is server-generated and read-only. Preserve it when
  restoring this same installation. Do not clone its private Help DB into another
  independent installation: an independent fresh Help DB generates a different ID.

The section reports eligible-recipient count and inactive, missing/invalid-address,
missing-group or no-recipient problems. Addresses come from current active members'
saved profiles. Notification settings never modify users or memberships. Saves use
a monotonic revision, including equal-value/ABA saves. A stale tab retains its draft
and must **Reload** before saving; reapply intended edits to the new revision.

**Email is not connected — pending IT setup.** This candidate has no mailbox/provider
connection or real send implementation. There is no composer, arbitrary-send API,
inbox reader, template/workflow builder, weekly digest or incident email service.
Billy chat delivery separately requires the approved privileged relay/runner setup
below; this Config section does not provision credentials or assert chat delivery.

## Protected Admin intake

Open **Account menu → Admin intake** or **Help → Admin intake**
(`/admin/help-requests`). **Active** is the default view and contains **New** and
**In progress** requests. Choosing **Resolved** autosaves and files the request in
the separate **Resolved** view; it does not delete any request or delivery record.
Open that view and choose **New** or **In progress** to return a request to Active.
The view counts include all matching requests, not just the current page.

Cards show the subject, a labelled status, authenticated requester, category and
submission time in the browser's local date/time format. **Request and delivery
details** expands source/installation, correlation ID and channel states. Legacy
requests honestly say **source not recorded**. Failed saves retain the original
status and report the error beside its control; stale revisions require Refresh.
**Refresh** reloads newest; **Older requests** and **Newer requests** page in batches
of 100 within the selected view. `page:admin` alone is not protected Admin.

Protected intake admins also see a **grey new-Help-request count** beside the log
notification and in the account menu. It counts requests whose status is **New**,
not unread requests: opening intake does not acknowledge them. Counts refresh
every 15 seconds while the tab is visible and after intake status changes. Marking
a request In progress or Resolved removes it from the new count; reopening as New
adds it again. Zero counts are hidden. An unavailable count is hidden rather than
retaining an old value. Non-admins receive neither the badge nor its polling script;
the summary API independently enforces the same protected browser-admin boundary.

`help.submit`, `help.triage` and `help.settings` use the Activity Log. Request bodies,
addresses, credential values and private notification configuration are not audit
payloads. All browser writes retain central CSRF/origin/rate/size checks and v1 aliases.

## Storage, migration and imports

`help_requests.db` lives beside `auth.db`. It contains private requests, channel
outbox rows and the singleton notification settings. It is NOT generic `config.json`,
ordinary Config ZIP data, a static asset or a user-history API. Keep DB/journals out
of source/static roots; use private service-account ACLs (new POSIX DBs use 0600).
Back it up privately with SQLite backup or while app and sender are stopped.

New submissions save authenticated requester full name/username, source settings,
and original eligible **user ID + address** snapshots plus Discord, Telegram and
not-connected email rows transactionally. Current membership, activation and the
same user's same address are rechecked before local mail capture. Removed users,
changed/reassigned addresses and new members cannot become replacement recipients.
A settings revision change holds older unsent emails as `routing_changed`; they
are not silently readdressed or replayed. No catch-up mailing is enabled here.

Migration is additive. It does not invent legacy provenance, add legacy email rows,
or drain existing owner requests. The default sender skips legacy source-less rows
entirely. `include_legacy=True` exists only as an internal explicit contract-test/
reconciliation option, not an enabled CLI switch. Existing pending Dev requests
need separate owner authorization before any processing.

Config imports accept only server-known item IDs with matching paths/kinds and
prevalidate directory members. Aliases cannot overwrite or export private Help
storage or SQLite sidecars, even through configurable file names. Users-database
restore requires protected Admin and clears the recipient selection/increments the
notification revision **before** restore, including on subsequent restore failure.
The import and dedicated settings editor serialize through restore; after completion
an Admin explicitly selects recipients from the restored identities. Generic Config
save/import cannot restore private instance routing. Custom-path exports from another
installation may need to be recreated with matching supported target paths; rejected
paths are not silently written somewhere else.

## Notify-only transport — local code, NOT activated by this change

The Flask process only commits the outbox; it never starts a sender or sends chat/mail.
A separately supervised privileged sender uses `help_notifications.py --database
/private/path/help_requests.db [--once]`. Its environment supplies
`TDECK_HELP_RECEIVER_ORIGIN` (HTTPS, or HTTP loopback only) and
`TDECK_HELP_DISCORD_SECRET` / `TDECK_HELP_TELEGRAM_SECRET`. For this typed relay,
both values are that installation's unique registry source key; the signed body
binds each destination. Hermes upstream route secrets remain separate and stay
only on the privileged relay host. Keep these
outside TDeck config/API/data/logs/source, in privileged process-secret provisioning.
Never copy bot/provider credentials into TDeck data.

The typed signed body contains only `tdeck.help.v1`, installation/request/category,
destination and a fixed `<installation>.<request>-<channel>` delivery identity.
HMAC V2 signs `<timestamp>.<raw body>`. The relay also binds the signed destination
and delivery ID to the URL and `X-Request-ID`; neither can be changed independently.
No user description, username, email recipient list or browser-selected link crosses
that transport or its child-process pipe.

`help_relay.py` is a **separate TDeck-owned privileged ingress**, not a Hermes runtime
patch. It binds loopback only. For remote installations, approved private authenticated
TLS ingress/routing must terminate in front of it; do not expose its raw HTTP port.
Its private 0600 registry maps each installation ID to a distinct strong source secret,
campus, instance, environment and verified private Admin URL. These labels/links are
receiver-owned provisioning, not arbitrary event payload fields. Keep registry labels
in step with deliberately approved Config changes. A source key cannot claim another
provisioned installation. Registry/receipt DB are private delivery-host files.

CLI (requires a separately authorized service setup, not a command to run blindly):

```sh
python help_relay.py --registry /private/path/sources.json \
  --database /private/path/help-receipts.db --port 8645 \
  --hermes-source /path/to/installed/hermes-agent
```

The relay reads the installed effective Hermes configuration/routes without starting
an adapter/gateway. Before each upstream send it requires the exact fixed route,
`signature: generic`, `deliver_only: true`, `prompt: "{message}"`, no session
mirroring, scripts, skills, cron jobs, filters, coalescing or profile override, and
an exact `deliver_extra` containing only its fixed `chat_id`:

- Discord `tdeck-help-discord` → `1554430063393640518`.
- Telegram `tdeck-help-telegram` → `8620327513`.

It sends concise receiver-owned origin/category/reference/private Admin-link text,
never personal request content. Labels escape mention/markup characters. No agent
entrypoint is called. The installed gateway's live route/destination/platform state
must still be verified during authorized activation, not inferred from file presence.

The relay commits a durable per-channel claim/fingerprint before its **one** upstream
attempt. A matching delivered receipt is stored and returned again for an identical
retry without another send. Conflicting content is rejected. Sending claims found
on restart become uncertain; ambiguous failures remain uncertain permanently until
explicit reconciliation. The ledger is capped at 10,000 identities and is never
pruned automatically into replay permission. Plan maintenance before reaching the cap.

Installed Hermes direct-delivery dedup is process-local and inserts IDs before target
acknowledgement: a failed-target same-ID retry can return `duplicate`, not success.
The relay does not turn duplicate/accepted/ignored/502 into delivered, retry downstream,
or change IDs to escape uncertainty. Exactly-once platform delivery cannot be proven
across a crash between the platform send and durable receipt. **Uncertain** is honest;
inspect actual target receipts before any separately approved reconciliation.

TDeck sender batches at most 20 destinations; sockets are bounded at 3 seconds and
child execution at 8 seconds, complete receipts at 4096 bytes, IPC at 8192 bytes.
Relay request bodies are capped at 2048 bytes, socket reads at 3 seconds and each
connection has a 12-second absolute deadline; downstream execution is process-bounded.
Redirects/proxy inheritance are disabled. Confirmed or uncertain rows do not auto-replay.
Unacknowledged pre-send/auth 4xx failures back off; ambiguous 5xx do not auto-retry.
A slow/queued relay response may leave the sender uncertain even if the relay later
commits delivered; reconcile the same identity/ledger, never manufacture a new ID.

## Local mail sink and verification

`help_email.render_message` builds real text/plain MIME messages with the requester,
request, origin and Admin reference. `capture_to_sink` is a private offline fixture
helper writing private `.eml` files; it has no browser/API/production-runner entrypoint
and makes no SMTP/provider connection. `sink_captured` means **captured locally only,
not sent**. Production remains `not_connected` regardless of sink results.

Use the app test interpreter (Flask required) and private TMPDIR. The focused runner
cold-imports with redirected auth storage, temporary cwd and denied non-loopback/
hardware traffic:

```sh
python tests/run_help_isolated.py
python tests/help_ui_harness.py --ready-file "$TMPDIR/help-ready.json"
# Require the /__help_fixture__/health marker and use its loopback URL only:
TDECK_BASE_URL=http://127.0.0.1:PORT npx playwright test \
  tests/browser/help.spec.js tests/browser/help_settings.spec.js --workers=1
# Use an interpreter with installed Hermes/aiohttp dependencies for this contract:
python tests/help_hermes_contract.py --hermes-source /path/to/installed/hermes-agent
```

Tests use marked synthetic accounts/data, inert receiver callbacks and real signed
loopback HTTP/MIME. Browser checks cover all five configured projects, save/reload,
stale tabs, 320px layout, permission hiding, Help confirmation, literal hostile text
and private triage. Local receiver compatibility is not a live chat receipt.

## Activation prerequisites — separate approval required

No preview, production, mailbox, live route/secret or gateway/service was changed by
this local phase. Publish Dev only after review/explicit parent approval. Before any
live notification, separately provision/approve the private relay, source registry,
fixed deliver-only Hermes routes/platforms, TLS/private reachability, supervision and
bounded clearly synthetic real-chat test. If enabling webhooks requires a gateway
restart/interruption, scope and approve that interruption first. Preserve the three
existing owner Dev requests; do not use them as automatic replay test data.

IT must confirm nominated mailbox/provider/access and permitted sender operation
before a separately authorized provider implementation or real email send. No weekly
summary, incident-analysis email, inbox reading or general-purpose send capability
is implied by any of these prerequisites. All production/Sunday-release rules remain.
