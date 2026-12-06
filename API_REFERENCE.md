# API Reference (WebUI)

This document lists the HTTP API endpoints implemented by the Flask Web UI server (`webui.py`).

## Basics

- Base URL: `http://<host>:<port>`
- Port: configured by `webserver_port` in `config.json` (default typically `5000`)
- Auth: authenticated browser session or scoped Bearer service token when `auth_enabled` is true
- Format: JSON (unless otherwise noted)

## dLive Surface cue recall (Companion 0.9.0 dependency)

`POST /api/dlive/surface/cues/<recall_id>/recall` (also `/api/v1/...`)
accepts exactly JSON `{}` with canonical decimal Recall ID0–1999 and no query.
Requires enabled authentication plus service-token `dlive_scene_recall`; normal
wildcard semantics apply. Strip/personal-mix/read/admin scopes, browser cookies,
legacy-anonymous/auth-disabled and internal/scheduler principals do not grant it.
Constrain one target with `POST /api/dlive/surface/cues/128/recall` in normalized
`allowed_paths`; the same restriction protects the versioned alias.

Protected browser Personal Mixes setup owns optional `dlive_surface_ip`, a literal
unicast IP, default blank/disabled. Generic saves preserve it; config import clears
it and disables dLive. The sole target is Surface plain TCP51328 using the existing
base MIDI channel. No client destination/raw bytes, TLS/alternate ports, MixRack
fallback, scene enumeration or automatic replay. A Surface Cue Recall ID may differ
from the Scene number; commission it in Scene Manager → Surface MIDI.

Success: `{ok:true,targetMode:"surface",recallId:128,confirmed:false,status:"SentUnconfirmed"}`.
This is one five-byte Bank Select/Program Change write, not physical confirmation
or scene-chain completion. One nonqueued command at a time; busy/changed config
rejects, failed/uncertain send is never retried. Current token authority and config
revision are revalidated at the actual write. Normal strip controls/polling do not
require this scope/Surface setting. See `docs/dlive-surface-cue-recall.md` for
protocol provenance, commissioning and the loopback-only test contract.

## Props library and running order

Every path below also has `/api/v1/props...` aliases returning
`X-TDeck-API-Version: 1`. Browser writes require CSRF and trusted origin;
standard API request-size/rate limits apply. No anonymous legacy bypass exists.
`page:props` grants running-order editing and triggering. `page:props_configure`
is subordinate to Props, with union-group semantics and full Admin access.
No new non-admin grants are assigned automatically. Library/order saves and catalog-refresh writes
are browser-only. Tokens use `props` for triggers and `props` or `read` for reads;
path constraints still apply. Never retry an uncertain trigger.

| Method and path | Access | Request / response |
| --- | --- | --- |
| `GET /api/props` | Props session or read/props token | `{ok,version:2,revision,library,order,organization,presets,catalog,use_macros:false,last_triggered}`. Each preset has 1-based `position`, stable library `id`, friendly `name`, `prop_uuid`, `available`, and nullable `unavailable_reason`. Empty order and repeated library IDs are valid. |
| `PUT /api/props/order` | Props browser session | Exact JSON `{revision,order:["<library UUID>",...]}`. Returns complete state with a fresh revision. Reorder/removal shifts positions, never library UUIDs. |
| `PUT /api/props/library` | Configure Props browser session | Exact JSON `{revision,library:[{id,name,prop_uuid}],organization:{folders:[{id,name,order?}],items:[{id,folderId,order?}]}}`. Library IDs are canonical lowercase UUIDs; external prop UUIDs are hyphenated UUID strings with supplied case preserved. One mapping per distinct PP prop UUID. New/changed targets must exist in a successful current catalog; unchanged unavailable mappings may be retained. Organization contains each library ID once. Referenced mappings cannot be deleted. Returns complete state with a fresh revision. |
| `POST /api/props/catalog/refresh` | Configure Props browser session | No payload required. Returns cached state immediately and starts one background refresh, subject to backoff; poll GET for completion. Never triggers. |
| `POST /api/props/trigger` | Props browser session or props token | Exact canonical JSON `{position:<positive integer>,revision:"<GET revision>"}`. Returns `{ok:true,last_triggered:{kind:"preset",position,id,name,revision,mode:"prop",at}}` only after successful PP HTTP response. One direct prop, no clearing, fallback or replay. |
| `POST /api/props/library/trigger` | Props browser session or props token | Exact JSON `{id:"<saved library UUID>",revision:"<GET revision>"}`. Triggers one saved mapping independently of the running order (even when empty). Returns `{ok:true,last_triggered:{kind:"library",position:null,id,name,revision,mode:"prop",at}}`. Raw ProPresenter targets, lists, extra fields, missing/deleted mappings and unavailable targets are rejected. Stale revision or another command in progress returns 409; no retry. |

`library` contains canonical mapping fields plus availability. `order` contains
stable IDs; `presets` resolves numbered slots. Organization is presentation
metadata, never authorization. TDeck selectors alphabetize displayed names case-insensitively with exact-name/identity ties, inside existing folder groups; storage and running-order positions remain unchanged. `catalog` contains only `props:[{uuid,name}]`,
plus `stale`, `refreshing`, `sampledAt`, `ageMs`, `lastError` and
`consecutiveFailures`. First reads may be empty/stale while refreshing. Discovery
never requests a Macros catalog. Failed refresh retains last-successful data and
fails closed for triggering; expiry refreshes are shared and nonblocking.

`last_triggered` is null initially and otherwise historical successful HTTP
acceptance, not actual active visibility. Its mode is always `prop`; `kind` is `preset` with a numbered position or `library` with `position:null`. Individual commands never match numbered-preset success feedback. Clients may accept older numbered history without `kind`. Failed or
uncertain commands retain the previous record. Feedback must compare revision
and position, not merely library ID; order changes invalidate positional
feedback. Restart resets this process-local record. Endpoint config saves/imports
replace the catalog/client, not storage-scoped command guards/history. Further
triggers return 409 during in-flight hardware I/O even across A → B → A endpoint
changes. Reads and order edits stay nonblocking; the accepted target and endpoint
are captured atomically with revision validation and never remapped or replayed.

### Retired Macros compatibility and migration

There is no Props settings endpoint or enabled execution mode. The old config
key `propresenter_props_use_macros` is inert, omitted from Config reads, and
stripped on normalized config save/import. Timer compatibility/wait settings are
retired independently (see Timers); Props behavior is not changed by that removal. For installed Companion 0.5.0, GET retains a deprecated constant
`use_macros:false` and trigger POST optionally accepts that exact boolean false
field. True, null, numeric/string values and unknown fields are rejected, not
interpreted as modes. Companion 0.5.1 sends only `{position,revision}`; it rejects
older enabled-mode servers and non-direct history before triggering.

Storage reads fully validate version-1 documents (including legacy `macro_uuid`
values) and normalize to version 2 in memory without writing. Deliberate
library/order saves and validated imports persist `{id,name,prop_uuid}` only,
with a fresh revision and unchanged stable IDs, names, prop UUID spelling,
ordered references and canonical folder metadata. Corrupt legacy data fails
closed, never resets. Old browser library payloads with retired fields are
rejected; reload before editing. No migration triggers a device action.

Companion 0.5.2 polls state and offers separate numbered-preset and individual saved-library actions. The latter sends one stable library ID plus its snapshot revision, never a raw PP resource; add separate buttons/actions for a few dedicated Props. Numbered action/option IDs and feedbacks are unchanged. Older app snapshots without a library retain numbered support, and an unsupported individual endpoint fails without fallback. Module integration sends the selected position or library ID plus its snapshot revision.
A 409 requires read refresh but fails the original action: never remap or retry.
Network/timeout/502 outcomes remain uncertain. The user reported direct Props
working on ProPresenter 17.1; the agent has not reproduced that hardware test,
and fake-hardware tests do not establish compatibility with other versions.

Errors: `400 {ok:false,error}` for invalid fields/targets/limits or referenced
deletion; `409` stale revision or in-flight trigger; `502` PP trigger failed or
unknown; `503` corrupt/unreadable storage. Removed settings paths are 404. Central
security also uses 401/403/413/429. Activity Log records mutations, catalog
completion and explicit trigger outcomes without secrets.

## Shared Admin default views

`PUT /api/admin/default-views/routing` accepts `{"inputs":[1,2],"outputs":[3]}`; `PUT /api/admin/default-views/audio` accepts `{"sources":["master","1"]}`. Both require a protected Admin browser session and the normal CSRF/origin checks; service tokens and scheduler dispatch are denied. Responses are `{ok:true, preferences:{...}}`. Port IDs are positive integers and audio IDs are strings; empty lists mean all. These shared display preferences persist in the Auth DB and never modify resource permissions. Show all is temporary page state. Non-admin pages ignore these preferences.

## Media library and ATEM players

These endpoints are browser-session only, including their `/api/v1/...` aliases.
Service tokens and scheduler calls are denied. Mutations require the usual CSRF
and same-origin checks. Image numbers in configuration and responses are 1-based.

| Method and path | Access | Contract |
| --- | --- | --- |
| `GET /api/media` | Routing Media, Media Library or Config | `{ok, items, permissions}`; each item has `id`, `name`, `preset`, dimensions, size, `created_at`, `temporary`, `expires_at`, `url`, `thumbnail_url`, `file_missing` and `thumbnail_missing`. Missing flags describe on-disk asset availability, not ATEM still-slot state. Defaults to saved images. `?collection=temporary` and uploader fields (`uploaded_by`, `uploaded_by_id`) require Media Library access. |
| `POST /api/media/upload` | Media Library, or Routing Media + upload | Multipart `file`, optional `name` and string `temporary` (`true` by default); `false` additionally requires `page:media_save` or Media Library; returns `201 {ok, item}`. JPEG/PNG/WebP/HEIC/HEIF, 20 MiB, 40 MP. Saving does not display the image. |
| `POST /api/media/<id>/replace` | Media Library | Multipart `file` plus optional CSRF only; returns `200 {ok, item}`. Replaces or repairs the PNG and thumbnail in the existing entry, preserving its ID, name, preset references, original upload attribution/time and retention status. Same file/format/pixel/storage limits as upload; 409 while any media job is active. Saving never displays the replacement or issues hardware commands. |
| `PATCH /api/media/<id>` | Media Library | JSON `name`, boolean `preset` and/or boolean `keep`; `keep: true` promotes a temporary image without changing its upload attribution/time; returns `{ok, item}`. |
| `DELETE /api/media/<id>` | Media Library | Removes the local image. Active displays/loads and references from saved routing presets return 409. Does not clear ATEM stills. |
| `POST /api/media/display` | Routing + Media | JSON `{"media_id":"<id>","output":1}` with optional signed `shared_confirmation` from a pending job; returns `202 {ok,job}`. Validates output and mapped input against the user's Routing allow-lists. Server chooses the player/input; arbitrary overrides are rejected. ATEM AUX routing is never changed. |
| `GET /api/media/display/<job_id>` | Routing + Media, allowed output | `{ok,job}` with `id`, `mediaId`, `output`, `status`, `message`, `error`; `confirmation_required` also includes a signed `shared_confirmation` and message naming affected outputs. No internal diagnostics. |
| `GET /api/atem/media/state` | Config or Media Library | Cached connection, detected format/capacity, configured destinations, players/stills/AUXes and current/last ATEM `job`. An offline state is a successful HTTP read. |
| `POST /api/atem/media/load` | Media Library | Administrative player test. JSON `{"media_id":"<id>","player":2}`; returns `202 {ok, job}`. Does not route a TV. |
| `GET /api/config/atem-media` | Config | `{ok, config}` with `atem_media_enabled`, `atem_media_node_path`, `atem_media_destinations` and `media_temporary_retention_days` (7 by default, integer 1–365). Obsolete destination `aux` values are omitted from the response without changing saved configuration. |
| `PUT /api/config/atem-media` | Config | Partial configuration object with those keys only. Executable-path changes additionally require Admin. Destinations are `{player,label,slots,videohub_input}` with at least two exclusive still slots. Omitting the VideoHub input preserves a test-only player. Players, inputs and slots must be distinct. ATEM output routing is managed manually; legacy `aux` values are ignored and removed on save. |

Display statuses are `queued`, `preparing`, `loading`, `routing`, `succeeded`,
`failed`; 202 only means queued. Completion requires image/hash, player selection
and VideoHub readback. The mapped VideoHub input must not feed other outputs.
ATEM output routing and the feed into that input are maintained manually;
destinations already sharing a media player also see its new image. The
200-second display deadline wraps a maximum 180-second ATEM transfer. Only recent
32 job records are retained in memory; restart does not repeat requests. While a
display owns routing, normal VideoHub route/preset writes and raw player tests
return 409 immediately. External controllers are not part of that reservation.

The existing ATEM test job also uses `uploading` and `selecting` statuses and
includes player/slot details for Config and Media Library. Saved image URLs require
Routing Media, Media Library or Config and return PNGs with private/no-store caching.
Temporary images are readable/displayable only by their authenticated uploader
with current Routing upload permission or a Media Library manager. They are never
listed in the normal picker and cannot be attached to presets until promoted.
Expired images return 404; background cleanup deletes their local files, leaving
ATEM stills unchanged. Retention changes affect only new uploads. Validation returns 400,
missing media/jobs 404, oversized uploads 413 and storage/runtime failures 503.
`page:media` permits browsing and selecting existing images and requires
`page:routing`. Both it and optional `page:media_upload` are edited inside the
group's Routing tab; operator uploads require Routing + Media + upload access.
Preset-only users may read image URLs only for their accessible saved routing
presets, without gaining access to the full library. The `preset` image field is
retained for legacy compatibility; new presets use the APIs below.
The legacy `page:media_load` and `page:media_manage` keys
are ignored; management requires the independent `page:media_library` grant.
`page:media_save` is a Routing option requiring Media + upload and allows saving
new uploads permanently. Media Library managers can also upload permanently.

## Routing presets

These APIs and their v1 aliases require a browser session; even full-scope
service tokens and the scheduler are denied. Writes enforce CSRF and same-origin
checks. Operator access requires `page:routing`, `page:routing_presets`, an
individual `preset:<id>` grant and permitted output/mapped media input. General
Media access is not required. Grants are assigned in Permissions → Groups → Routing.

| Method and path | Access | Contract |
| --- | --- | --- |
| `GET /api/config/routing-presets` | Config | `{ok, presets, images, outputs}` for the Config editor. |
| `POST /api/config/routing-presets` | Config + Admin | Saves `{name, description, media_id, output, enabled, actions}`; `output: null` asks the user to choose. Returns `201 {ok, preset}` with immutable `id` and new `revision`. |
| `PUT /api/config/routing-presets/<id>` | Config + Admin | Full preset configuration plus current `revision`; rejects stale edits. |
| `DELETE /api/config/routing-presets/<id>` | Config + Admin | JSON `{revision}`. Active preset/display jobs block configuration writes with 409. |
| `GET /api/routing/presets` | Routing + Presets | `{ok, presets}` filtered to enabled, assigned presets and permitted fixed outputs. Returns display fields and thumbnails, never API bodies. |
| `POST /api/routing/presets/<id>/prepare` | Individual preset access | JSON `{revision, output}` with optional signed `shared_confirmation` from a pending job. Validates setup/access and returns a signed `confirmation_token`, `execution_id`, preset, output label and action descriptions. Does not operate hardware. |
| `POST /api/routing/presets/<id>/apply` | Individual preset access | JSON `{confirmation_token}` only. Returns `202 {ok, job}` after current access/setup checks. User-supplied actions or output overrides are rejected. |
| `GET /api/routing/presets/jobs/<id>` | Initiating session + preset/output access | `{ok, job}` with `id`, `presetId`, `name`, `output`, `status`, `message`, `imageDisplayed`, `actionsCompleted`. |

An action is `{label, method, path, body}`: a friendly label, GET/POST/PUT/PATCH/DELETE,
existing local `/api/` or `/api/v1/` path, and optional JSON body (not for GET).
Limits: 500 presets, 20 actions per preset, 32 KB per action body, 64 KB per preset.
No external URLs or custom headers are accepted. Extra actions run through private
in-process authentication after verified media display, with administrator-approved
authority, irrespective of the operator's direct control grants. The scheduler's
operational policy excludes account/configuration/credential/browser-only APIs.

Media and preset display reuse an exclusive current player, otherwise select the
least recently used eligible free alternative, then a shared alternative if all
are busy. A shared current player is excluded from alternatives. No alternative
means failure without uploading. Browser jobs pause as `confirmation_required`
with a `message` naming affected outputs and an opaque `shared_confirmation`.
After explicit confirmation, ordinary Media resubmits `{media_id, output,
shared_confirmation}` to `/api/media/display`; presets prepare a new confirmation
with that value and apply normally. Tokens bind the session, image, output and
exact allocation, expire after five minutes/restart and cannot bypass current
permissions. Changed shared receivers require a fresh warning before upload.
Only private saved scheduler execution permits unattended shared fallback.
Confirmed loads update process-wide recency, including Library tests; Config
order breaks ties after restart. No ATEM AUX routes are changed.

Confirmation tokens expire in five minutes and bind the session, preset revision,
output and execution ID. They also expire on server restart. A retried confirmation
cannot repeat an execution; poll its job after an uncertain apply response instead
of submitting a new confirmation automatically. States are `loading`, `confirmation_required`, `actions`,
`succeeded`, `failed`. Actions run in order and stop at the first failure without
rollback; a device API may accept a command asynchronously. Partial results remain
visible in job status and Activity Log. No actions run on preset save or startup.

## Standalone Routing Preset automation

Separate from the browser-only confirmation endpoints above. All three endpoints
also have `/api/v1/` aliases and require a Bearer token with explicit
`routing_presets` scope (`*` is administrator-wide); `read` and `videohub` do not
implicitly grant it. Browser sessions, scheduler and saved-action principals are
denied. Never use the browser `/prepare` or `/apply` flow for Companion.

- `GET /api/automation/routing-presets` returns `{ok:true,presets:[...],
  execution_window_seconds:300,execution_epoch:<hex64>}`. Each entry contains
  `id` and `revision` (opaque hex32), `name`, `description`, `output` (positive
  integer or **null**), `enabled` (boolean), and `unavailable_reason` (**null**
  or `"disabled"`). No images, secrets or action bodies are exposed.
- `POST /api/automation/routing-presets/<id>/trigger` requires exact JSON
  `{revision,execution_id,issued_at,execution_epoch}` plus optional `output`.
  Revision and freshly random execution ID are hex32; issued_at is integer Unix
  seconds, at most 300 seconds old or 30 seconds ahead. Use the catalog epoch.
  For a fixed destination omit output (null is also accepted); any differing
  output is rejected. For an optional destination choose integer output 1–4096;
  real coordinator device-count validation still applies. Returns HTTP202
  `{ok:true,job:{id,presetId,name,output,status,message,imageDisplayed,actionsCompleted}}`.
- `GET /api/automation/routing-presets/jobs/<execution_id>` returns that job
  only to its exact initiating token identity and current resource constraints.
  States are `loading`, `actions`, `succeeded`, `failed`. **202 is not success**.

Constraints `routing_presets:[hex32...]` and `routing_outputs:[positive integer...]`
are optional; omitted means unrestricted. If present they must be nonempty valid
lists—empty, null, all and malformed forms reject rather than widen access.
Existing `allowed_paths`, `videohub_outputs` and `videohub_inputs` also apply.
The catalog filters preset/fixed-output constraints; optional outputs are checked
at trigger. Revoked/expired/rotated/corrupt tokens fail authentication. Completion
Activity Log and delegated actions include token identity and name, never plaintext.

The real MediaRoutingManager requires an **exclusive eligible player** for
unattended display; shared fallback is refused without uploads or receiver changes.
Only confirmed image/player/route success permits immutable saved actions, in order.
First action failure stops remaining actions, retains partial completion, and
never rolls back or automatically repeats. Jobs are bounded, process-local and
owner-scoped. The runner retains up to 500 recent jobs for 600 seconds (longer
than request validity). Same execution identity/owner/preset/revision/output returns
the existing job; conflicting reuse returns 409. A server epoch change invalidates
old requests. After an uncertain POST, **poll the existing execution ID, never
re-POST or generate another ID automatically**. Missing jobs after restart/expiry
mean unknown outcome; inspect outputs before a new explicit action.

Errors: 401 token authentication, 403 scope/owner/constraints, 400 invalid fields,
fixed override or setup, 404 deleted/disabled/missing execution, 409 stale revision,
expired epoch/time, execution conflict or busy. Existing 413/429 limits remain.
VideoHub Companion Apply also supports nested image-only references using the
existing `videohub` scope; see Presets: apply below. That capability never runs
the referenced Routing Preset's saved actions.

## Administrator user testing

`POST /admin/users/<id>/view-as` starts an interactive browser view using the
target's current page and resource permissions. `POST /auth/view-as/stop`
returns to the initiating administrator. These are HTML form routes with 303
redirects, not token APIs; both require same-origin requests, a valid `_csrf`
form token, and a current login in the protected Admin group. Nested testing
is rejected. The target must be active, unlocked, and not awaiting a password
change. Each transition rotates CSRF.

The original login/session remains in place. The selected user's own sessions
are unchanged. Target permission checks apply to API calls and uploads, which
perform real actions; account credential changes are blocked. The server checks
administrator authority/session and target account/session version on each
request. Invalid target state ends testing without running the pending write.
Activity events include both the administrator and target under `details.view_as`.

## API authentication and migration

TDeck applies an explicit, fail-closed policy to every `/api` endpoint when
`auth_enabled` is true. A newly added endpoint is denied until it is assigned a
server-side capability policy.

- Browser reads require a logged-in session and the page permission associated
  with that API. Browser writes additionally require `X-CSRF-Token` and a
  same-origin `Origin` or `Referer`. The bundled `api_client.js` adds the CSRF
  header to same-origin API writes automatically.
- Automation uses `Authorization: Bearer <service-token>`. A service token does
  not use cookies or CSRF. Tokens are stored as SHA-256 hashes in `auth.db`; the
  plaintext is displayed only once.
- `/api/v1/...` is a stable alias for every documented `/api/...` route and
  returns `X-TDeck-API-Version: 1`. Existing `/api/...` routes remain during the
  migration so saved Companion action option IDs and URLs keep working.
- `/videohub/monitor` now requires normal VideoHub page access because its live
  state API is authenticated; it is no longer a silently broken public shell.

Available token scopes are `read`, `timers`, `videohub`, `tvs`, `atem`,
`propresenter`, `props`, `ccb`, `pixie`, `digico`, `dlive_control`, `calendar`, `config`, and `admin`.
`read` permits read-only calls across ordinary resource APIs (not token-only
`dlive_control` strip reads or full Routing Preset automation); a resource scope permits
that resource's reads and writes. Avoid `*` unless a tightly constrained
internal automation genuinely spans every capability.

Administrators normally create and maintain tokens at **Config → API Tokens**.
The page provides scoped creation, optional path/device restrictions, expiry and
last-used visibility, one-click copy, atomic rotation, and revocation. Plaintext
is shown only after creation or rotation and is cleared when the one-time dialog
closes. Service tokens cannot call these management APIs, so even an `admin`
Bearer token cannot mint or revoke credentials.

The CLI remains available for recovery and automation when the Web UI cannot be
used. To create a Companion token from the TDeck folder:

```powershell
python cli.py service-tokens create "Companion Production" `
  --scope read --scope timers --scope videohub --scope tvs --scope ccb `
  --expires-in-days 365
```

Copy the printed token immediately into the existing **API token** field on the
Companion TDeck connection. TDeck cannot display it again. CLI lifecycle
commands never relist plaintext:

```powershell
python cli.py service-tokens list
python cli.py service-tokens rotate <id-or-prefix> --expires-in-days 365
python cli.py service-tokens revoke <id-or-prefix>
```

Optional least-privilege constraints can limit both actions and targets:

```powershell
python cli.py service-tokens create "Foyer TVs" `
  --scope read --scope tvs `
  --allow-path "GET /api/tvs" `
  --allow-path "POST /api/tvs/*/power" `
  --tv-target foyer-display --expires-in-days 180

python cli.py service-tokens create "Auditorium Router" `
  --scope videohub --allow-path "POST /api/videohub/route" `
  --videohub-output 1 --videohub-output 2 `
  --videohub-input 3 --videohub-input 4 --expires-in-days 180
```

Other constraints are `--videohub-preset` and `--atem-source`. Rotation
preserves the old token's scopes and constraints. Creation, use, scope denials,
rate limits, rotation, and revocation produce Activity Log security events
without recording plaintext credentials.

The browser management contract is administrator-session only:

- `GET /api/config/service-tokens` lists metadata and available scopes; it never
  returns a secret or stored hash.
- `POST /api/config/service-tokens` creates a token with `name`, optional
  `description`, `expires_in_days`, `scopes`, and optional `constraints`.
- `PATCH /api/config/service-tokens/<id>` edits permissions without replacing the
  credential. Exact JSON: `{scopes, constraints, expected:{scopes,constraints},
  confirmed:true}`. Browser/Admin/Config access, CSRF and trusted origin required;
  service tokens (including `*`) cannot edit themselves. Returns `{ok,token}` with
  public metadata only. Preserve token identity/hash, expiry and revocation; new
  requests use current permissions. This does not cancel dispatched work or revive
  expired/revoked tokens. Present restrictions must be nonempty valid lists; omit
  a restriction to remove it. Stale permissions snapshot returns 409, malformed or
  unconfirmed edits 400, missing token 404. Activity Log records actor and before/after
  permissions, never credential plaintext or hash.
- `POST /api/config/service-tokens/<id>/rotate` atomically stores a replacement
  and revokes the old token. It accepts `name` and `expires_in_days`.
- `DELETE /api/config/service-tokens/<id>` immediately revokes a token.

Create and rotate responses contain the new plaintext once. These routes require
an administrator's Config-capable browser session; writes also require the
normal CSRF and same-origin checks.

The built-in Calendar scheduler started by `webui.py` does not call the HTTP
listener. TDeck injects a private in-process dispatcher that runs the same API
route handlers and validation with a `scheduler` principal, so scheduled API
and timer actions need no bearer token or environment variable. This principal
cannot call Admin, Config, token-management, client-telemetry, or hardware setup
APIs, and it cannot be created through a network request.

CLI commands and a separately launched `cli.py start calendar` process are not
in-process components. If they call the secured Web UI, they remain external API
clients and read a scoped token from `TDECK_INTERNAL_API_TOKEN`. Do not run that
standalone scheduler alongside `webui.py`, because duplicate schedulers can
duplicate cues.

### Deployment migration sequence

1. Back up `auth.db` through the normal Config export.
2. Create a separate token for each external integration, such as each Companion
   connection; do not share credentials between consumers.
3. Put the Companion token in its existing API-token field. The built-in
   scheduler requires no token.
4. Restart the relevant services, verify status polling and one harmless action,
   then confirm **Last used** at **Config → API Tokens**.
5. Rotate a token to practise the recovery procedure, update the consumer with
   the newly displayed plaintext, verify it, then revoke the previous token if
   it was not rotated through TDeck's token manager.

For a short migration only, an administrator may set both fields below. The
expiry is mandatory and must be no more than 31 days in the future:

```json
{
  "api_legacy_anonymous_enabled": true,
  "api_legacy_anonymous_until": "YYYY-MM-DDTHH:MM:SS+10:00"
}
```

This flag permits only the previous Companion status/home/timer/VideoHub/TV/CCB
contract. It never permits Config, Admin, browser telemetry, ATEM, Pixie,
DiGiCo, ProPresenter, Calendar editing, or newly added endpoints. Every accepted
legacy request emits a recurring Activity Log warning. Remove the flag as soon
as all consumers show token `last used` timestamps.

Security-related limits can be adjusted with `api_max_request_bytes` (default
2 MiB), `api_upload_max_request_bytes` (default 64 MiB),
`api_write_rate_limit_per_minute` (default 600 per user/token), and the optional
exact-origin list `api_trusted_origins`. Cross-origin API access is not enabled.

### Note about `/api` in trigger editors

All HTTP API endpoints are served under `/api/...`.

When configuring a scheduled **API Call** trigger in the UI, you can enter paths like `/videohub/ping` or `videohub/ping` and the app will automatically normalize them to `/api/videohub/ping` for execution.

### Indexing conventions

- Calendar event IDs: integers assigned by the server.
- Timer preset selection for `/api/timers/apply`: **1-based** (1 selects the first preset).
- VideoHub routing:
  - `/api/videohub/route`: defaults to **1-based**, unless `zero_based=true`
  - VideoHub presets store routes using **1-based** numbers.

---

## Hisense / VIDAA TVs

TV control requires a Config-authorized browser session or a service token with
the `tvs` scope. Pairing and configuration remain restricted to Config access;
normal control endpoints are available to a scoped TDeck Companion token.

The normal **Config → TVs** workflow only requires each TV's name, IP/host, and television MAC address. Authentication mode, polling/reconnect intervals, and certificate selection are backend-managed. Legacy configuration keys remain accepted for upgrades and API compatibility.

- **GET** `/api/tvs` — list ordered TVs, ordered groups, Companion target IDs, compatible-model notes, and cached connection, power, `powerOnPending`, volume, mute, source, model, protocol, authentication, certificate-profile, and error state.
- **GET** `/api/tvs/<tv_id>/state` — get one TV's cached state.
- **POST** `/api/tvs/<tv_id>/power` with `{ "state": "on" | "off" | "toggle" }`. Power-on responses include `pending` and `confirmed`; a successful Wake-on-LAN send remains pending until VIDAA reports the TV on.
- **POST** `/api/tvs/<tv_id>/volume` with `{ "level": 20 }` for absolute volume, or `{ "action": "up" | "down" | "mute" }`.
- **POST** `/api/tvs/<tv_id>/source` with `{ "source": "HDMI1" }`. Discovered display names such as `HDMI 1` are also accepted.
- **POST** `/api/tvs/<tv_id>/reconnect` — discard the current TV connection and reconnect it.
- **GET** `/api/tv-targets/<target_id>/state` — get aggregate state for `tv:<tv_id>` or `group:<group_id>`. A legacy unprefixed TV ID is also accepted.
- **POST** `/api/tv-targets/<target_id>/power|volume|source|reconnect` — use the individual-route payloads; group commands fan out in configured member order.
- **GET/PUT** `/api/hisense/config` — protected TV configuration API used by **Config → TVs**.
- **POST** `/api/tvs/<tv_id>/pair/request` — protected; show a new PIN on the TV.
- **POST** `/api/tvs/<tv_id>/pair/submit` with `{ "pin": "1234" }` — protected; approve TDeck on the TV.

Power-on sends Wake-on-LAN using each configured MAC address. Commands are serialized per TV and each TV reconnects independently in the background. Group `connected` means every enabled member is connected; power/source/volume report a shared value only when members agree and otherwise report mixed state.

For newer dynamic authentication, each TV may also have a case-sensitive `uuid`. This is the UUID/MAC of a client device paired through the official VIDAA app; it is separate from the television's `mac`, which is used for Wake-on-LAN. Operational status exposes only `uuidConfigured`, not the UUID value.

Group membership is exclusive: a TV can belong to one ordered group or remain ungrouped. If a raw config/API payload assigns a TV to more than one group, the first group in configured order wins.

---

## Pixie Controls

Pixie endpoints are intentionally stricter than most trusted-LAN APIs. They require a logged-in TDeck session and the relevant page permission when authentication is enabled. Mutating endpoints also require the session CSRF token in `X-CSRF-Token`. Auditorium/device and scene grants are enforced server-side.

- **GET** `/api/pixie/state` — return only the auditoriums and scenes available to the current user. Add `auditorium_id=<id>` to return that auditorium's accessible devices. Add `refresh=1` to refresh local inventory first. Device `online`, `brightness`, and `on` feedback are populated from the process-wide one-second Pixie Home status cache; `online` is `null` when reachability is unavailable. `reachabilityAvailable` and `reachabilityStale` describe the status cache without affecting direct Gateway control.
- **POST** `/api/pixie/devices/brightness` with `{ "auditorium_id": "main", "device_ids": ["120", "233"], "level": 50, "final": false }` — control individually validated physical devices. On/Off devices are skipped at levels 1–99. Set `final=true` for the released/final fader value so the change is recorded in Activity Log.
- **POST** `/api/pixie/scenes/<scene_id>/activate` — activate an allowed, enabled inventory scene through the Gateway's native scene operation.
- **GET/PUT** `/api/pixie/config` — protected Config API for connection settings, auditorium/device arrangement, display names, control-type overrides, and scene ordering/visibility. PUT saves and restarts the Pixie service.
- **POST** `/api/pixie/discover` — protected, passive Gateway advertisement discovery.
- **POST** `/api/pixie/homes` — protected account-assisted Home listing used by Pixie Setup. Credentials are never returned.

`pixie_secrets.json` stores the retained account email/password locally and is ignored by Git and config export. Connection identifiers and the auditorium/device/scene arrangement live in `config.json`. Native Pixie group control is never exposed or transmitted; auditorium operations fan out as physical-device commands.

---

## Calendar

### List events (for UI)
- **GET** `/api/ui/events`
- **Returns:** JSON array of events.
- **Notes:** Reads from the configured `EVENTS_FILE`.

Event shape (simplified):
```json
{
  "id": 1,
  "name": "Sunday Service",
  "date": "2026-01-21",
  "time": "09:30:00",
  "repeating": false,
  "active": true,
  "times": [
    {"minutes": 10, "typeOfTrigger": "BEFORE", "actionType": "companion", "buttonURL": "location/1/0/1/press"},
    {"minutes": 0, "typeOfTrigger": "AT", "actionType": "api", "api": {"method": "POST", "path": "/api/videohub/presets/1/apply"}}
  ]
}
```

### Create event
- **POST** `/api/ui/events`
- **Body:** event object (similar to the shape above; `id` is assigned server-side).
- **Returns:** `{ "ok": true, "id": <new_id> }` on success.

### Get event by id
- **GET** `/api/events/<id>`
- **Returns:** single event object.

### Update event by id
- **PUT** `/api/events/<id>`
- **Body:** event fields to update.
- **Returns:** `{ "ok": true, "id": <id> }` on success.

### Delete event by id
- **DELETE** `/api/events/<id>`
- **Returns:** `{ "removed": true, "id": <id>, "name": "..." }` on success.

### Upcoming triggers (dashboard)
- **GET** `/api/upcoming_triggers`
- **Returns:** `{ now_ms, triggers: [...] }`
- **Notes:** Used by the UI to display the next few trigger actions.
- **Query:** optional `limit` (default `3`, max `500`).

### Scheduler health
- **GET** `/api/scheduler_status`
- **Returns:** scheduler worker/file-watcher liveness, last heartbeat and processed trigger, last trigger result, next queued trigger, queue size, reload state, and any worker/watcher error.
- **Notes:** `running=true` is based on the actual worker thread rather than the presence of an app object. `healthy=true` additionally requires a current heartbeat and live events/config watcher.

Trigger entry shape (simplified):
```json
{
  "due_ms": 1730000000000,
  "seconds_until": 120,
  "event": "Sunday Service",
  "event_id": 1,
  "offset_min": 10,
  "offset": "10m",
  "actionType": "companion",
  "buttonURL": "location/1/0/1/press",
  "api": null,
  "button": {"label": "Start Stream", "pattern": "1/0/1"}
}
```

---

## Timers

### Get timer settings + presets
- **GET** `/api/timers`
- **Returns:**
  - `propresenter_timer_index` (1-based index)
  - `stream_start_preset` / `stream_delay_preset` (independent 1-based internal TDeck preset selections; `0` = unselected)
  - `revision` (opaque snapshot of presets plus relevant delay/ProPresenter settings)
  - `timer_presets` (array)

### Save timer presets + ProPresenter timer index
- **POST** `/api/timers`
- **Body:**
```json
{
  "propresenter_timer_index": 1,
  "stream_start_preset": 4,
  "timer_presets": [
    {
      "time": "08:15",
      "name": "Timer 1",
      "button_presses": [{"buttonURL": "location/1/0/1/press"}]
    }
  ]
}
```
- **Notes:** Presets are persisted to `timer_presets.json` (not stored inline in `config.json`).
  - `stream_start_preset` and `stream_delay_preset` are optional independent selections. `0` clears a selection; omission preserves it unless out of range after replacement.
  - `POST /api/timers/mutate` actions `set_stream_start_preset` / `set_stream_delay_preset` take `preset` (1-based, or `0`) and save selection only. Move/delete follows both selections without device commands.

### Update one timer preset time (no full list required)
- **PATCH** (or **POST**) `/api/timers/preset`
- **Body:**
```json
{ "preset": 2, "time": "08:15" }
```
- **Notes:**
  - `preset` is **1-based** (2 means the 2nd preset in `timer_presets.json`).
  - Also accepts optional `name` to rename that preset.
  - `time` can also be relative to the event start time when called by a scheduled API trigger:
    - Example: `{ "preset": 2, "time": "$-60" }` means “event_start minus 60 minutes”.
    - The scheduler automatically injects `event_start` into internal API trigger bodies.
    - If you call this endpoint manually and use `$...`, include `event_start` (or `base_time`) as an ISO datetime:
      - Example: `{ "preset": 2, "time": "$-60", "event_start": "2026-01-25T12:00:00" }`
  - Optional: set `apply: true` to immediately apply/start that preset (same behavior as calling `/api/timers/apply` right after).
    - Example: `{ "preset": 2, "time": "08:15", "apply": true }`
  - Best-effort: updates the corresponding Companion custom variable for that preset index.

### Apply a timer preset (Companion → WebUI)
- **POST** `/api/timers/apply`
- **Input (either):**
  - JSON body: `{ "preset": 1 }`
  - Query string: `?preset=1`
- **Notes:** `preset` is always **1-based** (1 selects the first preset).
- **Returns:** JSON describing what happened (button presses fired + ProPresenter timer set/reset/start attempts). Timer sequence is always direct set → reset → start, no artificial waits; subsequent timer steps stop on failure. Legacy `ok:true` alone is not hardware success: inspect `set`, `reset`, `started`, `button_presses` and `error`/`detail`.

---

## ProPresenter Timers

These endpoints control a ProPresenter countdown timer directly (useful for scheduled API triggers).

Timer selection is either:
- `timer_id` (0-based, ProPresenter-native), OR
- `timer_index` / `propresenter_timer_index` (1-based, human-friendly)

### Set a timer to a time
- **POST** `/api/propresenter/timer/set`
- **Body:**
```json
{ "time": "08:15", "timer_index": 2, "reset": true }
```

### Start a timer
- **POST** `/api/propresenter/timer/start`
- **Body:**
```json
{ "timer_index": 2 }
```

### Stop a timer
- **POST** `/api/propresenter/timer/stop`
- **Body:**
```json
{ "timer_index": 2 }
```

### Reset a timer
- **POST** `/api/propresenter/timer/reset`
- **Body:**
```json
{ "timer_index": 2 }
```

---

## ProPresenter Stage Messages

### Send a stage message
- **POST** `/api/propresenter/stage/message`
- **Body:**
```json
{ "message": "STREAM 9:30AM" }
```
- **Notes:** Use this generic endpoint for future custom stage messages.

### Send stream-start stage message
- **POST** `/api/propresenter/stage/stream_start`
- **Body:** none required.
- **Notes:** Uses `stream_start_preset` and `timer_presets` to build a message like `STREAM 9:30AM`.

### Delay stream, optionally save and apply the selected preset
- **POST** `/api/propresenter/stage/stream_delay`
- **Body:** `{ "preset": 2, "delay_minutes": 5, "update_timer": true, "revision": "<GET /api/timers revision>", "operation_id": "<fresh per-click identifier>" }`
- `preset` is an internal TDeck preset position (not a ProPresenter timer ID). Omission uses `stream_delay_preset`, never Stream Start.
- `delay_minutes` must be a JSON integer in -1440..1440. `update_timer` must be a JSON boolean; omission defaults to **false** for compatibility with message-only API callers. The Timers UI defaults its **Update Timer** checkbox to checked and sends it explicitly.
- Checked: validate selection/time/connection/actions/revision before writes, save the adjusted preset time, apply the same preset through normal Companion + ProPresenter execution, then send the stage message. Preserve other fields/order/settings. Unchecked: send the adjusted message only, without storage/timer/Companion writes.
- Checked requests require `propresenter` **and** `timers` service-token scopes (or existing Timers browser rights). Token action constraints must also allow both `POST /api/timers/mutate` (save authority) and `POST /api/timers/apply`; message-only retains its existing authorization.
- Checked requests require the current `revision`; missing/stale revision returns **409** before writes/commands. A shared nonblocking execution reservation returns **409** for competing stream-delay execution, ordinary preset applies, update-and-apply mutations and direct ProPresenter timer set/start/stop/reset (including in-process scheduler dispatch). Busy update-and-apply requests save nothing. Nested execution in the same call chain reuses the reservation. Config/import/timer locks protect validation, immutable snapshot capture and save only, never device I/O; reads and config/import writes remain responsive. Execution and queued Companion variable sync use captured preset/settings/Companion client even across concurrent reorders or endpoint changes. Response state describes that executed snapshot, not later concurrent writes. This is process-local coordination, not a cross-process hardware transaction; do not run a second writer against the same files.
- Checked requests additionally require `operation_id`: 16–128 ASCII letters, digits, `_` or `-`. Message-only callers may omit it for backward compatibility, or supply it for deduplication. Use a fresh identifier for each explicit click (including 0 or ±1440 minutes); reuse the **same identifier and exact payload** only to obtain that operation's cached outcome. IDs are isolated by principal/browser session and bound to the payload; changed payload returns **409**, in-flight duplicates return **409**, terminal duplicates return the original result without commands. Unknown outcomes are consumed, never automatically replayed. The bounded process-local cache retains completed operations for 24 hours, up to 1024 entries; unexpired entries are not evicted (full cache returns **429** before commands). Deduplication does not survive process restart or expiry; do not retry an uncertain command beyond that window.
- Returns `saved`, `applied`, `sent`, `preset_time`, `message`, nested `apply` (timer step and Companion results), updated `timer_presets`, selections and `revision`. `applied` requires timer started and configured presses completed successfully. A partial device/message failure returns **200** with `ok:false` and honest states; storage failure returns **500**, validation **400**.
- Save is not rolled back on apply/message failure. Sending the stage message is still attempted after an apply failure. HTTP acceptance is not proof of device display. No automatic replay; obtain/read the current snapshot before another explicit click.
- Timer compatibility flag and wait keys are retired, hidden and stripped on normalized config load/save/import. Timer PUT includes the vendor-required UUID/name/index identity from the timer GET; diagnostics expose failed method/path/status or exception class.

### Clear stage message
- **POST** `/api/propresenter/stage/clear`
- **Body:** none required.

---

## VideoHub

### Ping VideoHub
- **GET** `/api/videohub/ping`
- **Returns:** `{ "ok": true|false }`
- **Errors:** `400` if `videohub_ip` isn’t configured.

### Route a single output
- **POST** `/api/videohub/route`
- **Body (preferred):**
```json
{
  "output": 1,
  "input": 3,
  "monitor": false,
  "zero_based": false
}
```
- **Notes:**
  - By default, `output`/`input` are treated as **1-based** for humans.
  - Set `zero_based=true` to pass VideoHub-native indexes.

### Get input/output labels (for dropdowns)
- **GET** `/api/videohub/labels`
- **Returns:**
```json
{
  "ok": true,
  "configured": true,
  "inputs": [{"number": 1, "label": "Camera 1"}],
  "outputs": [{"number": 1, "label": "TV 1"}]
}
```
- **Notes:** Best-effort. Falls back to numeric-only 1..40 if labels can’t be fetched.

### Get labels + current routing snapshot
- **GET** `/api/videohub/state`
- **Returns:**
```json
{
  "ok": true,
  "configured": true,
  "inputs": [{"number": 1, "label": "Camera 1"}],
  "outputs": [{"number": 1, "label": "TV 1"}],
  "routing": [4, 1, 2, 3]
}
```
- **Notes:**
  - `routing` is a 1-based list where index 0 corresponds to output #1.
  - Hardware refreshes run in the background. A cold or expired cache can return `refreshing: true` with cached/fallback data; clients may retry until it becomes false.
  - Best-effort. If routing can’t be fetched, returns an identity-style routing (1..40).

### Presets: list
- **GET** `/api/videohub/presets`
- **Returns:** `{ ok: true, presets: [...], organization: {folders: [...], items: [...]} }`. Preset IDs remain stable; folder metadata only affects display.

### Presets: folders and ordering
- **POST** `/api/videohub/presets/organization`
- Uses VideoHub preset-edit access. Body: `{folders: [{id, name}], items: [{id, folderId}]}`; array order determines display order. Supply every visible preset once; `folderId: null` means root. Hidden preset references survive restricted-editor updates. Returns `{ok, organization}`.
- Removing a folder moves its items to root in the UI; it does not delete presets, routes, grants or references. Folder changes may include locked presets because they do not edit their routing.

### Permission groups: folders and rename
- **GET/POST** `/api/admin/groups/organization` reads/saves the same folder/item shape, containing whole groups. Requires Permissions page access; writes retain normal CSRF/origin protection.
- **POST** `/api/admin/groups/<id>/rename` accepts `{name}` and updates only that group's name. IDs, memberships and grants remain unchanged. Admin cannot be renamed, and names must be non-empty, unique ignoring case, and at most 120 characters.

### Presets: create
- **POST** `/api/videohub/presets`
- **Body:**
```json
{
  "name": "Sunday Service",
  "locked": false,
  "routes": [
    {"output": 1, "input": 4, "monitoring": false},
    {"output": 2, "input": null}
  ]
}
```
- **Notes:**
  - Presets save 1-based output/input numbers; names/labels are fetched separately. An explicit `"input": null` means **Keep Current Routing** for that output (including monitoring routes). Missing inputs, zero/negative inputs and the string `"ignore"` are not Ignore values; they retain the existing invalid-route filtering behavior.
  - Ignore persists unchanged through list/update/lock/folder operations and never captures the current device input. Existing positive-input presets need no migration. The direct `/api/videohub/route` endpoint still requires a positive input; Ignore belongs only to saved presets.
  - `locked=true` prevents updates/deletes until unlocked.
  - A primary route may instead store `{ "output": 1, "routing_preset": "<opaque UUID>" }`. `input` must be absent, and monitoring is unsupported for image references. References survive save/list/update/lock/organization. Selection and storage never display images or execute actions.

### Presets: update
- **PUT** `/api/videohub/presets/<id>`
- **Body:** same as create.

### Presets: lock/unlock (prevents edits)
- **POST** `/api/videohub/presets/<id>/lock`
- **Body:**
```json
{ "locked": true }
```
- **Notes:**
  - If `locked` is omitted, the server toggles the current value.

### Presets: delete
- **DELETE** `/api/videohub/presets/<id>`

### Presets: save snapshot from device
- **POST** `/api/videohub/presets/from_device`
- **Body:**
```json
{ "name": "Default routing" }
```
- **Notes:** Pulls current routing from the configured VideoHub and saves it as a preset snapshot (outputs 1..40).

### Presets: apply (Companion → WebUI)
- **POST** `/api/videohub/presets/<id>/apply`
- **Body:** none required.
- **Returns:** `{ ok: true, result: {id, name, routes, ignored, applied: true} }`; `routes` counts real routes sent and `ignored` counts skipped entries (zero for existing presets).
- Browser, API/v1, scheduler and Companion triggers use the same backend. Ignored outputs receive no routing command; consolidated primary readback verifies only real writes. All-ignore presets are successful no-ops, even without a configured device, with normal authorization, write reservation and Activity Logging intact. Empty legacy presets retain their existing configuration check.
  This synchronous contract applies to numeric/Keep Current Routing-only presets.
- **Image-bearing presets:** browser-session Apply requires CSRF/trusted origin, VideoHub and Routing Presets page access, individual `preset:<UUID>` grants, allowed outputs and eligible mapped inputs. Companion may use the same endpoint (including v1) with a `videohub`-scoped service token, without browser grants or an additional routing scope. Enforce token `allowed_paths`, `videohub_presets`, `videohub_outputs`, `videohub_inputs`, plus any `routing_presets`/`routing_outputs` constraints on referenced IDs/selected image outputs. All references, numeric/Keep outputs, numeric inputs and eligible mapped image inputs are preflighted before writes. Every reference must be enabled with an existing permanent image file. Scheduler and delegated-action triggers return 403; standalone backend/CLI apply refuses images. Numeric automation remains unchanged; invalid references never fall back to numeric routing.
- Each selected image targets the saved VideoHub route's `output`, overriding any catalog destination only for this image-only usage. The ordinary Routing preset fixed-output restriction remains unchanged. Extra saved API actions never run, and operator request bodies cannot supply actions or images.
- **202 response:** `{ "ok": true, "job": { "id": "...", "status": "queued", "message": "...", "imagesCompleted": 0 } }`. One asynchronous reservation covers verified numeric routes followed by all image outputs. Images require exclusive players; shared-player fallback is refused, protecting Keep entries and previously displayed images. Final route/player readback must pass before success. Failures stop without rollback or automatic replay and may report partial completion. Contention returns 409.
- **GET** `/api/videohub/presets/<id>/jobs/<job_id>` polls that exact job; returns `{ "ok": true, "job": { "id", "status", "message", "imagesCompleted" } }`. Jobs are process-local, bounded and scoped to the exact initiating browser session or token ID, never shared across tokens or browser/token principals. Reads require current `videohub` control scope (not merely `read`), path/resource constraints and reference/input eligibility, or current browser grants. Revocation/expiry is enforced on every request. Unknown/expired jobs return 404; wrong owners/resources, scheduler and delegated principals return 403. This narrow job read does not grant generic media or setup access. Polling never repeats the Apply POST.
- **GET** `/api/videohub/routing-presets` is a browser-only, permission-filtered image-reference picker returning `{ "ok": true, "presets": [{ "id", "name" }] }`. It deliberately omits actions and catalog destinations, since this picker saves the edited VideoHub output. No hardware actions occur.

---

## Templates (used by Calendar + Timers UI)

### Get templates
- **GET** `/api/templates`
- **Returns:** `{ buttons: [...], triggers: [...] }`

### Button templates
- **POST** `/api/templates/button`
- **PUT** `/api/templates/button/<idx>`
- **DELETE** `/api/templates/button/<idx>`

`idx` is a **0-based array index** into the JSON file (not a stable ID).

### Trigger templates
- **POST** `/api/templates/trigger`
- **PUT** `/api/templates/trigger/<idx>`
- **DELETE** `/api/templates/trigger/<idx>`

Calendar events and trigger templates accept `actionType: "videohub_preset"` with
`preset_action: {"preset": 9}`, or `actionType: "routing_preset"` with
`preset_action: {"preset": "<saved preset ID>", "output": 2}`. Saving validates
existing presets, enabled Routing Presets, and fixed destinations. IDs remain
references; editing does not copy or change preset definitions. The
**GET** `/api/templates/preset-actions` catalogue returns compact `videohub`,
`routing`, and `outputs` arrays under Calendar/Templates access.

Routing Presets execute through a private typed built-in scheduler capability,
not an HTTP apply route. Generic API triggers, service tokens and browsers cannot
claim that authority; normal browser prepare/apply confirmation remains required.
Scheduled display is asynchronous, with image verification before saved actions
and final completion in Activity Log. Busy-player fallback proceeds under saved
schedule authority and may update other screens sharing that player.

`idx` is a **0-based array index** into the JSON file (not a stable ID).

---

## DiGiCo Personal Mixes

Unlike legacy Companion-facing APIs, every DiGiCo endpoint enforces login and page access when authentication is enabled. Mixer endpoints also enforce the current user's group AUX allow-list.

### Mixer layout and status

- **GET** `/api/digico/mixer/config`
- Returns enabled/allowed AUXes, enabled channels, snapshot, cache revision and connection status.

### Read an AUX mix

- **GET** `/api/digico/aux/<aux>/state`
- Queues desk queries and returns the currently cached channel send on/off states, levels and pans for the AUX.
- An optional `?revision=<number>` returns a compact `unchanged: true` response when the desk cache has not changed, avoiding repeated full channel payloads.

### Change a channel send

- **POST** `/api/digico/aux/<aux>/channel/<channel>/level`
- **POST** `/api/digico/aux/<aux>/channel/<channel>/pan`
- **POST** `/api/digico/aux/<aux>/channel/<channel>/on`
- Body: `{ "value": -12.5, "final": true }` for level, `{ "value": 0.5, "final": true }` for pan, or `{ "value": false, "final": true }` for send on/off.
- Level is clamped to `-150..10` dB; pan is clamped to `0..1`; on/off accepts a boolean or an equivalent `0`/`1` value. The browser uses `final` to avoid logging every intermediate fader event.

### Setup and diagnostics

- **GET / POST** `/api/digico/setup` (Config page permission)
- **POST** `/api/digico/restart` (Config page permission)
- **POST** `/api/digico/discover` (Config page permission)
- **GET** `/api/digico_status`

### Experimental dLive stereo AUX send pan and show layout

With the dLive provider and experimental pan explicitly enabled, the existing
personal-send `pan` endpoint accepts a finite JSON number in 0..1 (not a clamp;
booleans/out-of-range values reject). It emits one guarded AH-Net F0 and returns
`{ok:true, value:<observed normalized pan>, confirmed:true}` only after matching
new post-dispatch readback. Unconfirmed/disconnected writes return 503 and must
not be replayed automatically. Read state includes independent `panAvailable`,
`panStale`, `panReadiness`, `panPending`, `panLastError` and observation-age fields;
with pan enabled the unchanged-revision shortcut is disabled. Existing AUX
resource scope, browser CSRF/origin, `digico` token scope/path constraints and
provider/dispatch locks apply. Mono AUX pan remains unsupported.

The Config browser owns **POST** raw `.tar.gz` bytes (maximum 16 MiB) and
**DELETE** `/api/digico/setup/show-layout`, also under `/api/v1/...`. These are
non-actuating import/replace and revoke operations; they require authenticated
Config browser authority, CSRF and trusted origin and deny service tokens,
scheduler and auth-disabled access. Import validates bounded show/current headers
and required name records, then derives slots only for existing stereo AUX rows.
Response is `{ok:true, layout:<compact validated metadata or null>}`; no archive
or scene bodies are stored/returned. Generic setup cannot replace this authority,
general Config preserves it, and Config ZIP restore drops it and disables dLive.
Binding changes require reimport. Revoke retains mappings and the direct-only path.

An imported file alone never authorizes pan. A target without two independent
non-off direct references may use the explicitly reverse-engineered ordinal
model only with two OTHER directly proven strictly bracketing AUXes, fresh real
socket-tagged target/anchor names and actual canonical target MIDI level matching
both fresh mapped AH-Net legs. Enough direct evidence always requires the
original unique 64-slot proof, even if that proof currently conflicts or is
incomplete. See `docs/DLIVE_STEREO_AUX_PAN.md` for all lifecycle guards, archive
limits, setup and commissioning limitations. No new Companion action is added.

## dLive console strip controls (Companion 0.7.0)

These are console faders/mutes, **not personal-monitor sends**. The existing
Personal Mixes API and saved Companion actions are unchanged. Requires the matching
TDeck dLive-strip implementation; older apps return 404/denied for these new actions.

Only authenticated Bearer **service tokens** with `dlive_control` (or wildcard
`*`) can call these endpoints. `admin` alone, `read` and `digico` do not grant
strip reads or writes. Browser sessions (including Admin), scheduler, legacy
anonymous access and authentication-disabled mode are denied. No browser permission
is added. Existing request limits, per-principal write rate limits, token expiry,
revocation, activity attribution and `allowed_paths` constraints apply.

- `GET /api/v1/dlive/strips/<type>/<number>/state`
- `POST /api/v1/dlive/strips/<type>/<number>/level` — exact JSON `{ "value": -12 }`
- `POST /api/v1/dlive/strips/<type>/<number>/mute` — exact JSON
  `{ "value": true }`, `{ "value": false }` or `{ "value": "toggle" }`
- Unversioned `/api/dlive/...` aliases have the same contract. Token path constraints
  use the normalized **unversioned** path; e.g. `GET /api/dlive/strips/input/1/state`
  and `POST /api/dlive/strips/input/1/mute`. Restrict both target and operation with
  exact paths; omit unwanted operations. Do not grant broad wildcards unintentionally.

Supported types (numbers are **1-based logical desk ordinals**, not surface bank
positions): `input` 1–128, `mono_aux` 1–62, `stereo_aux` 1–31, `main` 1–6,
`dca` 1–24. These are protocol maxima, not topology discovery; confirm the desk's
actual configured bus types/ordinals before use. Whole-input mute affects the
whole input; AUX mute affects its master. No send-mute substitution, matrix/group/FX,
scene, routing, preamp or EQ controls are added.

Levels must be finite JSON numbers in -150..+10 dB. -150 is off; low values collapse
to MIDI 0 (off). Existing dLive 7-bit law is `floor((dB+54)*127/64)` clamped 0..127;
reported nonzero values decode as `LV*64/127-54`, zero as -150. Rounding means the
observed value may differ from the requested decimal. The vendor reference chart
and formula differ at some steps (notably +5); the established formula is retained,
not a newly invented curve. See `docs/dlive-companion-controls.md`.

State returns `{type, number, connected, freshnessSeconds, level, mute,
levelObservedAt, muteObservedAt, levelAgeSeconds, muteAgeSeconds}`. Values are
**received desk reports only**; unknown/stale/disconnected fields and their fresh
timestamps/ages are null. Socket connectivity alone is not field freshness. Reads
renew a bounded demand lease on the existing shared read worker; no per-request
socket or write is created. First read may be unknown until asynchronous feedback.
Toggle rejects (409) without fresh observed mute, rechecked under the transport
write lock. Disconnected/uncertain writes return 503; no buffering or replay.
Success returns `{ok:true, requested:<quantized dB or boolean>, confirmed:false}`:
it means bytes sent, **not physical confirmation**. A subsequent observed report
may confirm a value but does not prove audio output or causal command receipt.

Configure and explicitly enable the existing dLive provider in protected Personal
Mixes setup. It continues to require explicit input/AUX mappings. Plain MixRack
TCP 51325 is the default (Surface 51328 is documented by V2.0). The existing client
does **not** implement TLS/user-profile authentication: 51327/51329 and TLS settings
remain rejected, never silently downgraded. Secure the desk network and protect
Companion/TDeck tokens. No connection or mutation is triggered merely by importing
or installing the module; explicit controls require separately authorized setup.

## System / Status

### Config
- **GET** `/api/config`
- **POST** `/api/config` (merge provided keys into `config.json`)

### Status indicators
- **GET** `/api/companion_status`
- **GET** `/api/propresenter_status`
- **GET** `/api/videohub_status`
- **GET** `/api/digico_status`

---

## Activity Log

### Fetch historical activity
- **GET** `/api/activity-log`

### Fetch live activity
- **GET** `/api/activity-log/live`
