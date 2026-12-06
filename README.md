# TDeck

A small Python app for technical directors: scheduling service cues and firing Bitfocus Companion button presses at configured times.

This project started as a calendar-focused scheduler, and still includes a calendar scheduler component under the hood.

It supports:
- A **scheduler** that watches an events JSON file and executes triggers.
- A **CLI** (`cli.py`) for starting/stopping the scheduler and managing events.
- A **Web UI** (`webui.py`) for editing events and templates in a browser.
- A **Personal Mixes** web app that lets multiple phones mix permitted AUXes through one shared DiGiCo SD9 OSC or Allen & Heath dLive MIDI/TCP connection.
- A native **Hisense / VIDAA TV service** for individual and ordered-group power, absolute volume, source selection, pairing, protocol detection, and automatic reconnect.
- A direct **Pixie Controls** web app for permission-scoped auditorium lighting, individual device faders/on-off controls, and scenes through one Pixie Plus Gateway.

## What this app does

- You define events in an `events.json`-style file (configurable via `config.json`).
- Each event has one or more **triggers**:
  - `BEFORE` (N minutes before the event)
  - `AT` (at the event time)
  - `AFTER` (N minutes after the event)
- Each trigger selects an action: Companion Button, Timer Preset, VideoHub Preset, Routing Presets, or API Call. The Calendar editor and Trigger Templates use this same order.
- VideoHub Preset selects an existing preset by stable ID. Routing Presets selects an enabled saved preset and captures its destination (a fixed preset destination cannot be overridden). Calendar/Templates editors schedule these actions under the scheduler's existing operational authority; preset configuration remains Admin-only.
- CLI JSON trigger imports preserve `preset_action: {preset, output?}` and the existing trigger ID; only preset references and a positive destination are accepted, never embedded actions. Routing Preset execution still requires the built-in scheduler.
- Scheduled Routing Presets use the built-in scheduler's private dispatcher: display and verify the image first, then run approved saved actions in order. A failed display runs no actions; an action failure stops subsequent actions. If every alternative player is busy, the least recently used alternative is replaced under the saved schedule's authority, also changing screens sharing it. Completion appears in Activity Log. Browser preset use retains confirmation and direct resource permissions; API Call triggers and service tokens cannot bypass that confirmation. Routing Presets require the built-in Web UI scheduler and are unavailable from the standalone CLI scheduler.
- Timer Preset target times already support the same service-relative values as API triggers: `$-40` means service start minus 40 minutes, `$0` the service start, and `$+15` fifteen minutes after. Before/At/After controls **when the trigger executes**, independently of the timer target. For a 10:00 service, a trigger 60 minutes Before with target `$-40` executes at 09:00 and sets the timer target to 09:20.

Companion button triggers are stored like `location/<page>/<row>/<column>/press`.

Important: store **paths**, not full URLs. The scheduler automatically prefixes Companion’s `/api/` base.

The Companion client posts to:

`http://<companion_ip>:<companion_port>/api/location/<page>/<row>/<column>/press`

## Calendar-style Schedule

**Schedule** provides month navigation and a selected-date agenda on desktop and phone. Create one-off specials or weekly series with an optional inclusive end date; skip/reinstate an individual date without pausing the series. Skipped/paused entries stay visible. Same-start-time overlaps warn without cancelling either event. Dates use the installation's local timezone, not the browser's timezone. Existing event IDs, trigger targets and action editor remain in use.

See [Schedule operator guide and isolated verification](docs/calendar-scheduling.md) for the workflow, exception semantics, API fields, recovery and test commands. Navigation and previews never execute actions. Do not run a second CLI scheduler alongside the Web UI.

## Requirements

- Windows/macOS/Linux
- **Python 3.10+** (this repo uses modern Python typing like `X | Y`)
- Bitfocus Companion running on the network (optional for testing, required for real trigger execution)

## Installation

1) Create and activate a virtual environment (recommended)

PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

2) Install dependencies

```powershell
pip install -r requirements.txt
```

That’s it—there is no separate build step.

### Web asset delivery

Templates reference bundled CSS and JavaScript through `static_asset(...)`. TDeck
computes a SHA-256 identity from each file's bytes and appends it to the URL, so a
changed file always has a different address even when its timestamp and size are
unchanged. Valid content-addressed assets are served with a one-year
`public, immutable` policy; unversioned, missing, stale, or forged asset versions
must revalidate. HTML is private and revalidated, while `/api/*` responses and live
control state are never stored.

A reverse proxy must preserve the `v` query parameter, `ETag`, `Cache-Control`, and
`Vary: Accept-Encoding` headers. It must not apply its own cache to HTML or API
responses. Do not add a service worker that caches control or device-state requests.
Marked 12.0.2 and DOMPurify 3.2.6 are pinned under `static/vendor/`, including their
upstream licenses and `THIRD_PARTY_NOTICES.md`; the API Reference therefore works
without public internet access.

## ProPresenter Props

The **Props** navigation page (`/props`) is a shared, autosaving running order.
Click **Add Preset** to open a blank native, folder-grouped library dropdown.
Nothing is preselected: selecting a mapping explicitly adds it and saves the
chosen library reference automatically. Cancel or Escape closes the picker
without changing the order. Both Props pages use native dropdown selection,
including browser type-to-select; there are no separate search fields. Displayed Prop choices sort alphabetically, case-insensitively, with exact-name then stable-ID ties. Add Preset/change-slot choices sort within each existing folder optgroup; Configure Props Add/edit ProPresenter targets also sort by their displayed names. Sorting changes presentation only, never stored organization, folder order, running presets or selected identities. The Add
button is disabled while the library is empty; Configure Props (when permitted)
provides the setup link. A failed/conflicting save leaves a readable picker and
current order; nothing is automatically retried.
Use the slot selector to change a mapping, the stacked **▲ / ▼** buttons to
move slots, or **Delete** to remove them. Positions are always 1-based and contiguous;
the order may be empty and the same library mapping may appear more than once.
Friendly names belong to the library and update all referencing slots.
Only an explicit **Trigger** click sends a command. Selection, saving and startup
never trigger or clear props. Last successfully triggered is historical feedback,
not the currently visible/active prop, and resets after a process restart.
Config endpoint saves/imports refresh endpoint-bound catalogs but retain the
trigger guard and history for the same Props storage. While a command is in
flight, additional triggers return 409 even if the endpoint changes
away and back. Reads/order edits stay responsive; the command uses its captured
endpoint and exact target, and its completion remains visible without replay.

Companion 0.5.2 adds **Trigger Individual Saved Prop** separately from **Trigger Prop Preset**. Choose one friendly saved-library mapping per action; it follows that stable ID independently of the numbered order, even when the order is empty. Add separate buttons/actions for a few dedicated Props. `POST /api/props/library/trigger` (also `/api/v1/props/library/trigger`) accepts exactly `{id,revision}` with Props browser authority or a `props` token. It rejects stale revisions (409), missing/deleted/unavailable mappings and raw resource/bulk payloads without fallback or replay. Both trigger types share the same guard and history. Individual history has `kind:"library", position:null`; numbered history has `kind:"preset"` and its position, so an individual command cannot light numbered last-success feedback.

The small **Configure Props** button opens `/props/configure`. It manages TDeck
mappings and shared collapsible folders, not ProPresenter resources. Its compact
Timers-style library panel has an **Add Prop** button: open a blank dialog, give
it a friendly name, choose an existing prop, then submit
**Add mapping** explicitly. Open, selection, Cancel and Escape do not save a new
mapping. Existing row edits autosave on change. Both dialogs isolate background
navigation and trap focus while open, including pending saves; failures keep
readable errors and reset target selection for deliberate review without retries.
A prop UUID can have only one library entry. Delete protection
requires removing every referencing slot first. Folder controls reuse the shared
catalog drag/touch/keyboard pattern; deleting a folder moves its mappings to root.

Permissions → Groups has top-level **Props** access (edit/rearrange/add/remove and
trigger) and subordinate **Configure Props** inside the Props tab (library,
folders). Configure requires Props access, combining grants across groups.
Admin has all access; neither grant is assigned automatically to other groups.
Library, order editing and catalog refresh APIs are browser-session only.
Automation can read/trigger using a `props` service-token scope; generic `read`
tokens can read but cannot trigger. These endpoints never use anonymous legacy access.

Props now always triggers the selected prop directly. Missing/unavailable targets
fail closed. There is no clearing, fallback or automatic retry. Existing
`propresenter_ip`/`propresenter_port` apply. Timer compatibility/wait settings
are retired independently; Props execution is unchanged. Discovery reads only `/v1/props`; commands use
`/v1/prop/{uuid}/trigger`. No resource creation, editing or deletion is sent.
The user reported direct Props working with ProPresenter **17.1**; this agent
has not independently reproduced that hardware test. Isolated fixture results
are not claims of compatibility with every ProPresenter version.

Configure entry and **Refresh catalog** start a nonblocking, single-flight
refresh with shared last-successful data, stale/error status and failure backoff.
Operational reads also refresh when the five-minute snapshot expires. An outage
retains choices but disables triggering until a successful refresh. Activity Log
records mutations, catalog completion and trigger success/failure, without secrets.
Revision checks reject stale saves/triggers; browser requests are serialized and
stale asynchronous reads cannot overwrite newer edits. Re-read after an uncertain
response; never replay an uncertain trigger.

`props.py` stores version-2 `props.json` atomically next to the configured config
file (override with `TDECK_PROPS_FILE`); limits are 500 mappings, slots and folders,
120-character friendly/folder names and 1 MiB storage. Corruption fails closed,
not an empty/reset catalog. Config export/import includes **Props library and
running order**; imports validate and atomically replace it with a fresh revision.
Legacy version-1 storage is fully validated, then normalized in memory to
`{id,name,prop_uuid}` mappings. GET never rewrites it. The next deliberate
library/order save or Props import persists version 2 with a fresh revision,
removing only retired `macro_uuid` references while preserving stable library
IDs, exact names/prop UUID spelling, duplicate order slots and canonical folders.
Malformed legacy data fails closed rather than being reset. Back up the original
file before rollout; no startup migration sends a device command.

Macros support, selectors, toggle, discovery, execution and settings routes are
removed. The legacy `propresenter_props_use_macros` config key is inert and omitted
from Config reads; normalized config saves/imports strip it. For installed
Companion 0.5.0 compatibility, Props GET keeps a deprecated constant
`use_macros:false`. Trigger POST uses `{position,revision}` and also accepts only
an optional exact boolean `use_macros:false`; true, null and other values fail.
Reload an old browser before library edits: old `macro_uuid` save payloads are
rejected. Content-hashed assets and revalidated HTML deliver the updated UI.
Group grants travel with Users database.
Runtime catalog and last-trigger feedback are not exported. Keep local Props
storage ignored by Git and out of Docker builds.

Tests (fakes only; never point them at real ProPresenter):

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_props*.py' -v
node --test tests/props_choices.test.cjs tests/props_history.test.cjs
# Separate terminal: uses temporary auth/data, blocks outbound traffic, chooses a free port.
.venv/bin/python tests/props_ui_harness.py --ready-file "$TMPDIR/props-ready.json"
# Set TDECK_BASE_URL to the URL in the ready file, then:
TDECK_BASE_URL=http://127.0.0.1:<fixture-port> npx playwright test tests/browser/props.spec.js --workers=1
```

## Configuration

The app reads `config.json` from the repo root.

Common keys:
- `EVENTS_FILE`: which events file to use (default: `events.json`)
- `companion_ip`: IP/hostname for Companion (default: `127.0.0.1`)
- `companion_port`: Companion HTTP port (default in code: `8000`)
- `webserver_port`: Web UI port (default: `5000`)
- `poll_interval`: seconds between file-change checks (default: `1.0`)
- `debug`: enables more verbose logging/output

### User login lockout

In **Permissions → Users**, open a user and use **Access → Automatic login lockout**
to choose whether failed passwords can lock that account. Changes save automatically.
Lockout starts enabled for existing and new users and uses the configured failed-login
threshold. Turning it off prevents future automatic lockouts; administrators can still
lock or disable the account manually. Use **Unlock account** to remove an existing lock.
Changing the switch resets the failed-login counter.

### API security

With authentication enabled, TDeck APIs are no longer anonymous merely because
the caller is on the production LAN. Browser controls use the logged-in user's
group permissions plus automatic same-origin CSRF protection. Companion and
other external automation use separately scoped Bearer service tokens whose
plaintext is shown once and whose hashes and lifecycle metadata live in
`auth.db`.

Administrators manage tokens at **Config → API Tokens**. Create a separate token
for each integration, choose only the permissions and hardware targets it needs,
and copy the secret when TDeck displays it. The page shows active, expiring,
expired, and revoked credentials together with their last-used time, and supports
atomic rotation and immediate revocation. Paste a Companion token into
Companion's existing API-token field. TDeck's built-in Calendar scheduler uses
a private in-process dispatcher, so it needs no token or environment variable.
Never put plaintext tokens in `config.json`, event JSON, URLs, or logs.

The recovery CLI is a separate process. Commands that call the running Web UI,
or the discouraged standalone `cli.py start calendar` mode, remain external API
clients and require `TDECK_INTERNAL_API_TOKEN` when authentication is enabled.
Normal `python webui.py` operation does not use that variable.

The `python cli.py service-tokens create|list|rotate|revoke` commands remain as
an emergency/recovery and automation interface, but normal token management no
longer requires the CLI. See `API_REFERENCE.md` for the complete migration
sequence, temporary expiring legacy flag, v1 endpoint aliases, limits, and
scope semantics.

### Editing token permissions and full room images

Config → API Tokens → **Edit permissions** changes existing scopes/restrictions
without issuing a new token or reconfiguring Companion. Confirm added access:
every holder of that credential gets its current permissions. Cancel makes no
change; failed edits stay in the dialog, and concurrent edits require refreshing.
Expiry/revocation are unchanged; already-dispatched work is not cancelled. Rotate
or revoke instead if the credential may have leaked.

VideoHub Presets now uses a wider desktop workspace and fits complete room images
without cropping/stretching. Preset view, room editor and monitor share the same
image coordinate canvas; existing saved percentages are retained. Portrait/wide
images fit available space and mobile markers remain inside the image. Unassigned
outputs keep their scrollable grid. No route command runs during fitting/resizing.

### VideoHub preset outputs: Keep Current Routing and images

On **VideoHub Presets** (`/videohub`), open a preset and click an output in its room.
Choose **Keep Current Routing** to save it immediately—no Confirm or Save step.
All explicit edits autosave with local Saving/Saved/error feedback. Writes are
serialized and flushed before switching presets, opening the picker, duplication
or Apply; failed drafts stay recoverable and cannot silently replace another preset.
**Duplicate**, beside the name, creates a new unlocked identity preserving routes.
**New Preset** opens one name/mode dialog: **1-to-1**, **Current Device Routing**,
or **All Keep Current Routing**. Creation uses actual verified device counts;
an unavailable/incomplete device snapshot fails rather than using fallback40.
Opening/cancelling the dialog performs no write. Restricted preset-list editors
cannot create/duplicate new identities; ask an administrator to create and grant one.
Kept outputs have a dashed marker and show **Keep Current Routing** instead of an
input number. The choice is always available, including with filtered inputs;
selecting a normal input replaces it. Cancel leaves the draft unchanged.

Keep Current Routing saves explicit `input: null`, not a snapshot of the current
input. Applying a numeric/keep-only preset from the browser, API, scheduler or
Companion leaves kept outputs alone. Other routes retain normal readback checks;
all-keep presets succeed as no-ops. IDs, folders, locks and existing access rules
are unchanged. **Current Device Routing** in New Preset snapshots actual inputs.

The input selector's distinct **Routing Preset** button opens a searchable
saved-preset picker. Selecting a preset saves immediately. This saves
an image-only reference *inside the VideoHub preset*, not a live route. Opening,
searching, selecting, cancelling and saving send no hardware commands. The edited
VideoHub output is the target even if the routing preset has another fixed output;
its catalog configuration remains unchanged. **Apply Preset** displays only its
saved image and never executes that routing preset's extra API actions.

Image-bearing presets support browser Apply (VideoHub and Routing Presets page
access, individual preset grants, CSRF/trusted origin) and Companion's existing
Apply Preset API with a `videohub`-scoped service token. Tokens retain their
allowed-path, VideoHub preset/output/input constraints and, when present,
`routing_presets`/`routing_outputs` constraints on nested image references and
selected outputs. No extra routing scope or browser grants are required for this
image-only capability. Every numeric and image target is authorized before any
hardware writes; enabled references and permanent image files must exist.
Scheduler, delegated API actions and standalone backend/CLI image-bearing Apply
remain unsupported. Ordinary numeric/keep-only automation is unchanged.

Image Apply returns **202 accepted**, not completed. Poll the returned job at
`GET /api/videohub/presets/<id>/jobs/<job_id>` (or `/api/v1/...`) using the exact
initiating token or browser session. Reads recheck current scope and resource
constraints; revoked/expired tokens cannot poll, and owners cannot read each
other's jobs. No generic media/setup/image access is granted. Never automatically
repeat an uncertain Apply POST.

An image-bearing Apply queues one asynchronous job covering all its outputs.
Numeric routes run and verify first; images then load, verify and route under one
process-wide VideoHub reservation. Each image needs an exclusive eligible player;
shared players are refused rather than silently changing kept outputs or an
earlier image. Insufficient players, upload failures or readback mismatches stop
the job with explicit partial-completion feedback. Earlier writes are not undone,
and there is no automatic replay. Check the outputs before manually applying
again. This does not isolate manually shared external feeds or other controllers.

Standalone **Routing Preset: Apply** in Companion uses the separate scoped
`/api/automation/routing-presets` catalog/trigger/job API. It executes the **full**
saved preset: confirmed image first, then approved actions in order. Add explicit
`routing_presets` scope to its service token; Config → API Tokens and CLI support
exact preset/output restrictions (`--routing-preset ID`, `--routing-output N`).
Fixed destinations cannot be overridden; optional destinations require a selected
output. Shared-player fallback is denied. Poll until terminal completion; HTTP202
is only accepted, and uncertain requests are never automatically replayed.
See `API_REFERENCE.md` → Standalone Routing Preset automation for the exact contract.

Regression and isolated fake-device browser checks:
```bash
.venv/bin/python -m unittest discover -s tests -p test_videohub_ignore.py -v
node --test tests/videohub_ignore.test.cjs
.venv/bin/python tests/videohub_ignore_ui_harness.py --ready-file <private-scratch>/vh-ignore-ready.json
# Use the loopback URL in the ready file, never staging or production:
TDECK_BASE_URL=http://127.0.0.1:<fixture-port> npx playwright test tests/browser/videohub_ignore.spec.js --workers=1
```
The browser spec requires the isolated fixture marker and runs on desktop
Chromium/Firefox/WebKit and mobile Chromium/WebKit emulations.

### Groups and testing user access

**VideoHub** presets and **Permissions → Groups** support shared folders and manual ordering.
Use **New folder**, then drag an entry's **⠿** handle onto a folder or between
rows to move and reorder it. Drop onto **No folder** to move it back out. Collapsed
folders accept drops and open afterwards. Moves appear immediately and save in
the background; failed saves restore the previous position. With a keyboard,
focus the handle, press Space, choose a position with arrow keys, then Enter to
drop or Escape to cancel. Folder headers expand/collapse and offer ordering,
rename/delete. Deleting a folder keeps its entries and moves them to **No folder**.
These folders organise whole groups, not
the permissions within a group. VideoHub organisation requires preset-edit access.
Select a group and use **Rename group** in the **Edit Group** header to rename it;
renaming keeps its ID, members and permissions. The protected Admin group cannot
be renamed and has no rename control. Preset IDs and saved references also remain unchanged.
VideoHub organisation is backed up with its presets file; group organisation is
included in the Auth DB backup/export.

In **Permissions → Groups**, select a group and tick its page access. The tabs
below show additional settings only for enabled pages. **General** contains the
idle timeout. Turning off a page hides its tab while preserving its settings.
Enable **Routing**, then use its **Routing** tab to enable **Allow selecting
media** and optionally **Allow uploading temporary media** and **Allow saving
uploads to the media library**. Media access requires Routing;
uploads additionally require media selection access. Existing saved grants are
preserved, including when the Routing tab is hidden. Manage the image library in
**Media Library** in the account menu, hardware setup in **Config → Media**, and saved routing presets in **Config → Routing presets**.
For preset access, enable **Allow using presets** in the group's Routing tab and
tick each preset that group may run. No selection means no presets; new presets
are Admin-only until assigned. Preset access does not grant general media browsing
or uploads. Grants combine across groups, and the normal output/media-input
restrictions still apply.

Routine browser API idle expiry appears as an **informational** Activity Log entry
naming the timed-out user, with their authenticated user ID/username retained and
the request IP/path stored as metadata. The expired session is still signed out,
and its API request returns HTTP 401 `session_expired`; refresh and sign in again.
Other security rejection levels are unchanged. Regression check:
`python -m unittest discover -s tests -p test_session_idle_activity.py -v`.

To test another user's experience, sign in with an account in the **Admin**
group, open **Permissions → Users → select a user**, and choose **View as user**.
The banner identifies the user being tested and provides **Return to admin**.
Controls and uploads perform real actions with that user's current permissions.
The Activity Log records the initiating administrator and the selected user,
including completion of background media jobs. No target password is required,
and the target's own sessions are unchanged.

The target must be active, unlocked, and have completed any required password
change. Account credentials cannot be changed while testing. Administrator
session revocation or loss of Admin access ends the test; changes that invalidate
the target's account also stop it. Switching identities refreshes the form
security token, so reload any other TDeck tabs before using them.

Mixer settings are managed from **Config → Personal Mixes** (`/config/digico`). They are stored in `config.json` and travel with normal config transport. dLive imports are disabled pending explicit commissioning; generic Config saves cannot switch provider or retarget dLive. See [dLive setup and commissioning](docs/DLIVE_PERSONAL_MIXES.md). Experimental stereo AUX pan defaults off and requires explicit internal bus mapping plus fresh independent MIDI/AH-Net identity checks; see [pan commissioning, observed feedback and isolated tests](docs/DLIVE_STEREO_AUX_PAN.md). Run `python tests/run_dlive_isolated.py` for relevant provider/wire/API regressions and use `tests/dlive_ui_harness.py --pan --ready-file <private-scratch>/ready.json` with `tests/browser/dlive_pan.spec.js --workers=1` for the guarded loopback browser workflow.

Hisense TVs are managed from **Config → TVs**. TDeck connects directly to each TV's VIDAA MQTT service; a separate Mosquitto broker and Companion Generic MQTT connection are not required. Normal setup only asks for a TV name, stable IP address, and the TV's MAC address. Saving automatically enables the service, while the backend handles polling, reconnects, protocol/authentication detection, and selection of installed legacy/current VIDAA support files.

TV and group order are explicit. The setup page uses a collapsible tree: each TV belongs to one group or the Ungrouped root, its group dropdown moves it between branches, and arrow buttons order siblings. Collapsed group/root rows show online totals and error counts. The visible TV name is used throughout TDeck and Companion. A slug-style internal ID is generated from that name for new TVs and retained internally so renaming a TV does not break saved Companion buttons.

Keep the TV's own MAC address for Wake-on-LAN. Newer VIDAA authentication also requires a separate, case-sensitive paired-device UUID: the Bluetooth/Wi-Fi MAC or UUID of a phone/device paired with that TV through the official VIDAA app. The paired-device UUID is not the TV MAC and appears only in the TV's contextual **Pair or repair** panel. Protocol generation is detected automatically, but TDeck cannot derive this UUID or redistribute the official app's private client key.

When TDeck or Companion successfully powers a TV off, TDeck records it as intentionally off and pauses that TV's reconnect loop. The TV page shows a normal **Off (intentional)** state and does not create an offline warning in the Activity Log. The state survives a TDeck restart; power-on, reconnect, or another control clears it so an unexpected network or authentication failure is still reported.

The TDeck Companion module exposes both group and individual targets for power, volume, source, reconnect, feedbacks, and variables.

Some newer VIDAA firmware accepts an MQTT connection but rejects pairing requests made with certificates from an older RemoteNOW/VIDAA app generation, displaying a “TV model is no longer compatible” message on the screen. That condition is not returned to TDeck over MQTT, so it cannot be inferred from the IP address or software version alone. Administrators place approved support files at `hisense_certs/vidaa_client.pem` / `.key` (legacy) and `hisense_certs/vidaa_current.pem` / `.key` (current); TDeck tries installed pairs in the appropriate order automatically. Certificate/private-key files remain local and must not be committed.

## Pixie Controls

Pixie Plus is managed from **Config → Pixie**. TDeck connects directly to one local Gateway in Disabled, Observe only, or Control enabled mode. Setup discovers physical devices and scenes, arranges devices into ordered TDeck auditoriums, keeps missing inventory records so names and permissions survive an outage, and supports automatic or administrator-overridden Dimmable/On/Off classification. Pixie credentials are retained in the ignored local `pixie_secrets.json`; the password is excluded from config export and Activity Log details.

The operator page is `/pixie`. Users with one accessible auditorium go directly to its controls; users with several see an auditorium tile chooser. Device state refreshes once per second only while an auditorium's Devices view is visible. TDeck obtains live reachability and level/on-off feedback from the authenticated Pixie Home status maps through one server-side one-second cache shared by every browser; controls continue to use the local Gateway directly. A newly commanded level is preserved while feedback catches up, rather than being overwritten by the Gateway inventory's stale setup-era value. Offline devices are shown disabled. Brief status-service interruptions retain the last result for 30 seconds and then show **Status unknown** without preventing control. Faders stream throttled changes and final values, while On/Off devices in a mixed selection react only at 0% or 100%. Scene access is configured separately.

Permissions are configured in **Permissions → Groups**. Grant the **Pixie Controls** page, then choose auditoriums, all devices or individual devices within each granted auditorium, and scenes. Multiple group grants union, but a device grant is only effective from a group that also grants its auditorium. Every Pixie read and control API enforces login, page access, auditorium/device or scene scope, and CSRF for writes. Admin remains unrestricted.

TDeck never uses the Gateway's native group-address command. A prior G3 Gateway interpreted an experimental group packet as a building-wide broadcast, so each TDeck auditorium action fans out to validated physical-device IDs only.

## Run (Web UI)

Start the Web UI server:

```powershell
python webui.py
```

It reads `webserver_port` from `config.json` and prints the URL at startup.

The Web UI also has controls to start/stop registered apps (including the calendar scheduler) from the browser.
Starting `webui.py` starts the calendar scheduler automatically. Do not also run `cli.py start calendar` for the same installation; that would create a second scheduler process and can duplicate cues.

## Routing and Record Audio default views

Admins can choose **Configure defaults** on Routing to select the default inputs and outputs, and on Record Audio to select default faders. These preferences are shared by all admins and saved in the Auth DB; no selections means all. **Show all** temporarily reveals the full selection. Other users retain their existing group access rules. Record Audio's Master is a full-width fader above Monitor, with the same volume control and meters; Monitor keeps its separate permission.

## Media library and ATEM still players

In **Routing**, choose an output, choose **Media**, then select an existing image
or open **Upload an image**. Uploads default to temporary storage and display the image
on the selected output. The page returns to the output list only after confirmed
completion. If display fails, the saved image remains available for retry.
The operator pages show images and progress; player assignments, connection
status live in **Config → Media**. Image management lives in **Media Library**,
above Config in the account menu. Saved preset setup
lives in **Config → Routing presets**.

The signal path is: **TDeck library → ATEM still slot → media player → manually
configured ATEM output/feed → VideoHub input → TV**. A still slot stores an image;
a media player selects one slot. TDeck updates the image/player and routes the
VideoHub input to the chosen output. ATEM AUX/output routing stays under your
manual control; no AUX assignment is needed in TDeck.
For ordinary Media selections, TDeck chooses a mapped player whose VideoHub input is unused by
other outputs. It can replace the image on the selected output's own exclusive
player. If every eligible player feeds another output, it refuses the request.
Different simultaneous images need different players. Images are not shared
across players automatically in this version.
Routing presets can also use a mapped player already feeding other TVs, updating
its image and adding the selected TV to that feed. Every screen already
receiving that player changes together.

### Windows setup

1. Install the [Node.js 24 LTS runtime](https://nodejs.org/en/download) on the
   TDeck server, with Node.js on the server account's PATH.
2. In the Calendar folder, using TDeck's Python environment, run:

   ```powershell
   python -m pip install -r requirements.txt
   npm ci --omit=dev
   ```

3. Restart TDeck and open **Config → Media** (`/config/atem-media`). The
   switcher address/port come from **Config → ATEM**. Uploads start disabled;
   there are no preselected players or still slots.
4. Add each player that TDeck may control, give it a useful label, and reserve
   at least two distinct still slots per player. Slot lists cannot overlap.
   Set the **VideoHub input** that already receives that media player's signal.
   Set up the ATEM output routing and cabling manually. Players, inputs and
   slot reservations must be distinct. Use displayed numbering (player 1,
   still 1, input 1). Enable media display and save. Existing players without
   a VideoHub input remain usable
   for testing in Media Library, but cannot be selected automatically for TV display.
   Previously saved AUX assignments are ignored and removed on the next Media
   setup save; existing VideoHub input mappings continue working.
   An administrator can optionally specify the trusted server Node.js
   executable in Advanced setup if PATH discovery is unavailable.
5. In **Permissions → Groups**, enable **Routing**. Inside the group's
   **Routing** tab, enable **Allow selecting media**, then optionally
   **Allow uploading temporary media** if they may upload photos.
   **Allow saving uploads to the media library** additionally permits permanent
   uploads. Their Routing allow-lists must permit the target output and at least
   one mapped VideoHub input. Media Library is a separate top-level page grant
   providing all library tools, including direct player tests, without Config
   or Routing access. Config handles setup; preset changes still require Admin.
   Admin has full access. Existing non-admin groups must be given the new library
   or permanent-save permission explicitly. Existing Media and upload grants
   remain in place but require Routing to take effect. Port access combines
   across Routing-enabled groups; a Media-only or library-only group does not
   expand it. Blank/all in any Routing group means unrestricted ports.
6. In **Media Library**, add saved images. For recurring graphics such as
   Mother's Day or Team Night, create a preset in **Config → Routing presets**
   (or select a saved image and choose **Create routing preset**).

Media Library has **Saved images** and **Temporary images** collections. Each
image shows its uploader and upload time; temporary images also show scheduled
deletion. Older uploads retain their original time and show an unknown uploader.
Managers can rename, delete, or **Keep in saved library** a temporary image.
Keeping it preserves its original attribution and makes it available in Routing.

To change an existing graphic or repair a missing file, select its entry in
**Media Library**, choose a file under **Replace image**, then explicitly select
**Replace image**. The replacement keeps the same image ID, name and routing-preset
links; it does not create a duplicate or load anything into the ATEM. Existing
presets use the new file the next time they are applied. The original uploader,
upload time and temporary/permanent retention status remain unchanged.

A **File missing** warning means the catalogue entry still exists but its image
file is absent on the server. A missing thumbnail is reported separately.
Re-upload the original or a replacement into that entry rather than deleting and
recreating it. TDeck cannot reconstruct lost image pixels from the catalogue or
an empty ATEM slot. Replacement validates the same file-size, format and pixel
limits as a new upload and is refused while a media display job is active.
Errors appear beside the replacement controls; a failed request does not retry
itself or discard your selected file.

Routing uploads start with **Temporary image** checked. Users with permanent-save
permission can untick it; other uploaders always upload temporarily. Temporary
images do not appear in the Routing picker or preset image choices. Their uploader
can still preview/display their own image, including retrying a failed display.
Other users cannot access it except through full Media Library access.

**Config → Media → Keep temporary images for (days)** defaults to **7 days**
and accepts 1–365. It applies to new uploads. TDeck checks for expiry every minute
while running and when reading/uploading media; it delays deletion during active
transfers. Deletion only removes TDeck's local files and never clears the ATEM
or changes a TV. Actual deletions are recorded in the Activity Log.


TDeck detects the connected ATEM's video mode and player/still counts, including
the distinction between 1080p59.94 and 1080p60. Images keep their aspect ratio and
are centered on an opaque black frame; no automatic cropping or stretching.
Supported uploads are JPEG, PNG, WebP, HEIC and HEIF, up to 20 MiB and 40
megapixels. Animated files are rejected. Stored PNGs have corrected orientation,
sRGB color and no embedded EXIF/location metadata.

Reserve player images and still slots for TDeck, and keep each configured
VideoHub input receiving the corresponding player. You may share that player's
signal through manually managed AUXes or other feeds. Changing the image also
updates every destination already receiving that player. TDeck does not inspect
or verify those manual signal paths; its free-player check covers only the
configured VideoHub inputs and their current VideoHub output routes.
For each load, TDeck chooses an unselected reserved slot, waits for transfer and
image-hash confirmation, then selects and verifies the player. It protects
every player's retained still selection and refuses a load when no reserved
slot is free. The display coordinator uses complete, fresh VideoHub routes to
allocate a channel, confirms the player, then routes and verifies the
selected output. Other TDeck web/API route and preset writes return a busy
response while a display is running. ATEM transfers have a three-minute deadline;
the complete display job has a 200-second deadline with bounded network calls.
Requests are never automatically replayed after reconnection or restart.

These steps are not an atomic transaction against external ATEM/VideoHub clients
or separate CLI processes. Do not change the player image, configured input feed or target output during
a display. A failed verification may follow a hardware change, so check the
output before retrying. Actual ATEM/VideoHub compatibility still needs a live test.

The library works while the ATEM is offline. Deleting a library image does not
clear the copy already in the switcher. An image referenced by a routing preset
cannot be deleted until that preset is changed or removed. Images and `index.json` live together
under `media_library/` beside the application on Windows, or `/data/media_library`
when `/data` exists on Linux. Set `TDECK_MEDIA_DIR` in the server environment to
use another durable folder. Back up this entire folder; the existing Config ZIP
does not yet include the image library. Uploaded media stays out of Git.
When switching older branches, their ignore rules may not protect this runtime
folder. Keep `media_library/` in the installation's local `.git/info/exclude`
as branch-independent protection against ordinary untracked-file cleanup.
This is not a backup and does not protect against cleanup explicitly including
ignored files or manual deletion. For stronger separation, use a durable
`TDECK_MEDIA_DIR` outside the checkout; migrate and back up existing data before
changing that setting.

### Routing presets

An administrator creates a preset under **Config → Routing presets**, choosing
its name, existing image and optional fixed VideoHub output. Leave the output as
**Ask the user to choose** to use Routing's existing permitted-output picker.
Add an optional description and ordered extra TDeck API actions, each with a
friendly description, method, local `/api/` (or `/api/v1/`) path and optional JSON
body, just like scheduler API actions. For example, a POST to `/api/timers/apply`
with `{"preset": 1}` applies timer preset 1. Saving does not run anything.

Operators choose **Routing → Presets**, select an assigned preset, choose an
output if needed, and review the image, destination and action descriptions.
Only **Confirm & apply** starts it. Fixed destinations must also be allowed by
the operator's Routing permissions. Presets can be granted separately from
general image browsing/uploading through **Permissions → Groups → Routing**.

Media and Routing Presets inspect actual VideoHub routes before uploading.
If the target is its mapped player's only receiver, TDeck replaces the image on
that player. Otherwise it chooses the least recently used eligible alternative,
preferring players that do not feed other outputs. If every alternative is busy,
the browser names the other outputs that will also show the new image and asks
for confirmation before uploading. Changed receiver assignments require another
confirmation. With no eligible alternative, display stops without uploading.
Scheduled presets may use this shared fallback under the saved schedule's authority.
Confirmed image loads, including Library player tests, update recency; restarting
TDeck resets usage history, with Config order breaking ties. An uploaded image
counts as use even if a later routing step fails. TDeck verifies the image and
route, skips redundant route writes, preserves all other VideoHub routes and
never changes manually configured ATEM AUX routing. Existing output/input grants
still apply to browser operations.

After verified image display, extra actions run once in order with
administrator-approved authority, even when the operator cannot access those
controls directly. They use private in-process authentication, so no service
token is needed or exposed to the browser. Actions use the scheduler's
operational API boundary; account, setup, credential and browser-only endpoints
cannot be delegated. Config users without protected Admin membership may view
the preset editor but cannot change presets or their actions.

If an action fails, later actions stop and the image/earlier actions remain
applied. Some APIs acknowledge an asynchronous command before the device has
finished. TDeck reports partial completion and never automatically replays the
preset; check the result before confirming a new attempt. Confirmations expire
after five minutes, are bound to the initiating session and saved preset
revision, and become invalid when TDeck restarts. Permission checks run again
when applying. Activity Log records the operator and any View as administrator.

Preset definitions live in `routing_presets.json` inside the media library
folder. Back up that folder together with `auth.db` to retain both presets and
group assignments; Config ZIP does not include the media folder. Previous
images marked as presets are imported once when this file is first created,
with no fixed output or extra actions; assign their group access before use.
Limits are 500 presets, 20 actions per preset and 32 KB per action body. One
preset/display runs at a time. There is no startup or scheduled execution of
routing presets.

The media transport uses a TDeck-managed private Node child process with pinned
[`atem-connection`](https://github.com/Sofie-Automation/sofie-atem-connection).
Its transfer support is separate from the existing PyATEMMax audio integration.
No extra HTTP service, Companion action or manually launched helper is needed.
Hardware compatibility still needs a controlled first test with your switcher's
firmware and explicitly reserved players/slots; automated tests use fakes.

If Config reports that the media worker stopped, its status includes the exit
code and a compact error from the worker when available. In the deployed
Calendar folder, check the installed worker without connecting to hardware:

```powershell
node -e "require('./atem_media_worker.cjs'); console.log('Media worker imports OK')"
```

`Cannot find module 'atem-connection'` means the Node packages are missing from
that installation. Run `npm ci --omit=dev` in the folder containing
`atem_media_worker.cjs` and `package-lock.json`, then restart TDeck. Installing
Node.js alone does not install these packages. If Python cannot import
`media_library`, install `requirements.txt` using the Python environment that
runs TDeck. Record Audio uses a separate connection; an audio connection timeout
still needs checking even after the media dependencies are repaired.

For a home demo, run `python tests/media_ui_harness.py` and open
`http://127.0.0.1:5063/routing`. Choose Foyer, Media, then an image; the simulated
display returns to the output list. Config → Media is available at
`http://127.0.0.1:5063/config/atem-media`; Media Library is at `/media-library`. Data resets when the demo stops, and
outbound hardware traffic is blocked. The demo has no sign-in or real transfers.

For browser checks, install tools with `npm ci`, run the demo, then in another
terminal set `TDECK_BASE_URL=http://127.0.0.1:5063` and run
`npx playwright test tests/browser/media.spec.js tests/browser/media_config.spec.js --workers=1`.

## DiGiCo Personal Mixes

Personal Mixes now has a selectable Allen & Heath dLive provider while retaining
the existing performer layout and group tabs. DiGiCo remains the default and
the following OSC instructions remain applicable to that provider. See
[dLive setup, supported capabilities, API and commissioning](docs/DLIVE_PERSONAL_MIXES.md)
and [implementation/test evidence](DLIVE_IMPLEMENTATION_STATUS.md). dLive supports
mono/stereo AUX send levels and AUX master level/mute (API), with manual bus
mapping and asynchronous readback. Per-send mute/pan, input meters, ME-1 and TLS
authentication are explicitly unsupported; whole-input mutes are never a
personal-send substitute.

TDeck can act as the one remote device connected to a DiGiCo console while serving a separate browser mixer to multiple worship-team devices. The desk-side connection is standard OSC over UDP; browsers use TDeck's normal HTTP server and do not open their own desk sockets.

Setup:

1. Open **Config → Personal Mixes** and select **DiGiCo SD / Quantum**.
2. Enable the integration and enter the SD9 IP and OSC port (normally `9000`).
3. Choose a free local UDP listen port (default `8000`). Allow that UDP port through the TDeck computer's firewall when using native iPad/OSC relay devices.
4. Wait for discovery to report the input-channel and AUX counts.
5. Use **AUXes** and **Channels** to set visibility, labels and icons (plus AUX colours). Drag the shared ⠿ handles to reorder AUXes or move channels within/between named groups. For keyboard movement, focus a handle, press Space, choose a destination with the arrows, then Enter; Escape cancels. **New group**, **Rename**, **Delete** and group up/down controls manage performer tabs. Deleting a group moves its channels to **Ungrouped**, never deletes inputs or changes physical numbers. Changes are local drafts until **Save & Restart**; reload after saving to verify. Existing legacy headings are presented as groups without writing a startup migration. Empty groups remain in setup but do not create empty performer tabs.
6. In **Permissions → Groups**, grant **Personal Mixes** and optionally select which AUXes that group may control. No AUX selection means all enabled AUXes.
7. Team members open `/personal-mixes`, sign in, and choose their assigned mix.

The optional **iPad / OSC Relay** tab recreates WebMixer's native OSC proxy behavior. Only explicitly configured device IPs can send packets through TDeck to the desk. Leave the device list empty when everyone uses the web page.

Operational notes:

- Run only one TDeck/OSCWebMixer instance on the configured local UDP port.
- A low-rate heartbeat keeps desk status accurate while nobody is moving a fader.
- Choose a group in the horizontal tab strip directly below **Mixing / Change / Desk online** to show only its inputs. Swipe/scroll the strip for more groups; both the header and tabs remain available while scrolling a long mix. With a keyboard, Tab enters the selected group tab; Left/Right wraps through groups and Home/End selects the first/last group. Tab then enters the selected panel and its controls. Group selection is local navigation, not a device command; old collapsed-section preferences are ignored. The selected group remains selected when changing AUXes or receiving polling updates. An empty input configuration shows a message instead of empty group tabs.
- Personal-mix faders stream coalesced updates while they move and send a final value when released.
- Every channel has a mute/unmute control that reads its initial state from the selected AUX before it can be changed.
- Personal Mix polling uses revision-only responses while a mix is unchanged, and hidden browser tabs stop polling. Fader writes remain immediate and do not wait for the read poll.
- Set request spacing to `0.025` for the fastest initial AUX-value loading. Higher values reduce desk query traffic but take proportionally longer to populate uncached mixes.
- Mixer writes and AUX permissions are enforced by the server API, not only by the browser UI.
- Diagnostics show binding errors, discovery progress, last desk packet age, packet counts, relay traffic and OSC parse errors.
- If a phone cannot load, verify it can open another TDeck page first, then check the DiGiCo diagnostics. A phone loading the page does not consume extra SD9 bandwidth; the backend shares one desk cache and UDP socket.
- Permissions and Routing render from cached/fallback hardware metadata while slow ATEM or VideoHub refreshes run in background threads, preventing hardware timeouts from holding a page request open.
- Integration status indicators share one background refresh across browsers and the periodic monitor, keeping the previous result while hardware checks run. ATEM is marked offline after three failed refreshes; additional browsers do not multiply probes or connection attempts.

Relevant configuration keys:

- `digico_enabled`, `digico_ip`, `digico_port`
- `digico_listen_address`, `digico_listen_port`
- `digico_request_interval`, `digico_retry_interval`, `digico_stale_after`
- `digico_auxes`, `digico_channels`, `digico_external_devices`

## Run (CLI)

List available apps:

```powershell
python cli.py apps
```

Start the calendar scheduler in the foreground:

```powershell
python cli.py start calendar
```

Start the calendar scheduler in the background (writes `calendar.pid`):

```powershell
python cli.py start calendar --background
```

Stop a background scheduler:

```powershell
python cli.py stop
```

## Managing events (CLI)

List events:

```powershell
python cli.py list
```

Show an event:

```powershell
python cli.py show 1
```

Add an event with triggers (examples):

```powershell
python cli.py add --name "Sunday Service" --day Sunday --date 2025-12-28 --time 10:00:00 --repeating \
  --trigger 10,BEFORE,location/1/0/1/press \
  --trigger 0,AT,location/1/0/2/press
```

Enable/disable an event:

```powershell
python cli.py disable 1
python cli.py enable 1
```

Manually fire a trigger immediately:

```powershell
python cli.py trigger 1 --which 1
```

For the full CLI reference, see `CLI_REFERENCE.md`.

Tip: for button presses, use `location/<page>/<row>/<column>/press` (or in the Web UI you can enter a short form like `1/0/1`, which it converts to `location/1/0/1/press`).

## Events file format

By default, events are stored in `events.json` (or whatever `EVENTS_FILE` points to). Each entry looks like:

```json
{
  "id": 1,
  "name": "Sunday Service",
  "day": "Sunday",
  "date": "2025-12-28",
  "time": "10:00:00",
  "repeating": true,
  "active": true,
  "times": [
    {"minutes": 10, "typeOfTrigger": "BEFORE", "buttonURL": "location/1/0/1/press"},
    {"minutes": 0,  "typeOfTrigger": "AT",     "buttonURL": "location/1/0/2/press"}
  ]
}
```

Notes:
- `minutes` is always a non-negative integer. The `BEFORE`/`AFTER` meaning comes from `typeOfTrigger`.
- If `active` or `id` are missing, the loader will fill reasonable defaults.

## Outputs and logs

- `calendar.log`: rolling log file (POST successes/failures and connectivity notes)
- `calendar_triggers.json`: snapshot of upcoming scheduled triggers (written by the scheduler)
- `calendar.pid`: pidfile used by `python cli.py stop` when running in background

## Troubleshooting

- If triggers are not firing, confirm the scheduler is running and the event is `active=true`.
- Check the scheduler's real worker/queue health from PowerShell:
  ```powershell
  Invoke-RestMethod http://127.0.0.1:5000/api/scheduler_status | ConvertTo-Json -Depth 4
  ```
  `healthy` should be `true`; confirm `next_trigger_due`, `next_trigger_event`, `queued_triggers`, and `last_trigger_success`. This reports a stopped worker or file watcher as unhealthy.
- If you see Companion connectivity errors:
  - verify `companion_ip` and `companion_port` in `config.json`
  - ensure Companion’s HTTP API is enabled/reachable
  - check `calendar.log` for POST results

- If Personal Mixes shows **Waiting for desk**:
  - confirm the SD9 remote-control IP and OSC port on both the console and TDeck
  - confirm no other process is using `digico_listen_port`
  - check Windows Firewall for the configured UDP listen port
  - use **Config → DiGiCo Mixer → Diagnostics** to identify the missing discovery request and last socket error

Run the deterministic scheduler reliability regression (including independent 8 AM and 10 AM repeating services) with:

```powershell
python -m unittest discover -s tests -p "test_scheduler_reliability.py" -v
```

## Tests

Run the OSC codec, desk-simulator integration and protected web API tests with:

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

For Help notifications/email, use the project Flask test interpreter with
`python tests/run_help_isolated.py`. This selected regression runner redirects
cold-import auth storage, uses private temporary data/cwd and blocks hardware and
non-loopback network. Browser fixture:
`PYTHONPATH=.:tests python tests/help_ui_harness.py --ready-file <private-scratch>/help-ready.json`.
Require its `/__help_fixture__/health` marker, set `TDECK_BASE_URL` to that loopback
URL, then run `npx playwright test tests/browser/help.spec.js tests/browser/help_settings.spec.js --workers=1`
across all five projects. `tests/help_mail_sink_fixture.py --output <private-scratch>/mail-sink`
produces marked synthetic real `.eml` files only, never sends mail.
`tests/help_hermes_contract.py --hermes-source <installed-source>` exercises the actual
installed receiver using inert callbacks (requires its Hermes/aiohttp interpreter).
See `docs/help-requests.md` for private Config/group/identity ownership, durable
notify-only transport and separately approved live activation/IT prerequisites.
Neither fixture/browser passes nor a sink capture mean live chat/email delivery.

For Personal Mixes regressions without checkout-auth changes or real hardware:

```sh
python tests/run_personal_mix_tabs_isolated.py test_digico test_digico_webui test_frontend_compatibility test_api_security test_client_telemetry
npm ci --ignore-scripts
node --test tests/*.test.cjs
python tests/personal_mix_tabs_ui_harness.py --ready-file <private-scratch>/mix-tabs-ready.json
# In another terminal, set TDECK_BASE_URL to the URL in that ready file:
npx playwright test tests/browser/personal_mix_tabs.spec.js --workers=1
```

The browser harness uses a loopback ephemeral port, temporary synthetic users/data,
and a fake DiGiCo desk. It blocks outbound HTTP and socket writes before application
import, redirects the default checkout auth database during cold import, and disables
unrelated routes. Tests require its `tdeck-personal-mix-tabs` marker, a successful
reset and unchanged checkout-auth metadata. Use all five browser projects: desktop
Chromium/Firefox/WebKit and mobile Chromium/WebKit emulations. Tests cover ordered
single-group visibility, deep-scroll sticky position, 320px contained tab overflow,
keyboard access, empty/unnamed/repeated headings, polling/readback, AUX selection,
actual fake-device level/pan/mute writes and permission denials. Startup, selection
and navigation must perform no device writes. The Python runner blocks non-loopback
sockets and HTTP, retaining loopback UDP for its desk and external-relay simulators.
Keep fixture data/ready files under private scratch storage (on Linux, `$TMPDIR`)
and never point these tests at shared staging or production hardware.

For group editor browser checks, run `python tests/permissions_ui_harness.py`.
This uses a temporary database and simulated catalogs, with outbound hardware
traffic blocked. Open `http://127.0.0.1:5064/admin/permissions?tab=groups` or, in a
second terminal, run:

```powershell
$env:TDECK_BASE_URL = "http://127.0.0.1:5064"
npx playwright test tests/browser/group_permissions.spec.js --workers=1
```

The test fixture marker is required before changing groups; use a unique
`--output` directory if OneDrive holds an earlier test artifact open.

To exercise View as user with real browser authentication and simulated media
devices, run `python tests/permissions_ui_harness.py --view-as` instead. Open
`http://127.0.0.1:5065/admin/users/2` and sign in with the fixture-only account
`fixture-admin` / `fixture-password`. For automated checks, set
`TDECK_BASE_URL=http://127.0.0.1:5065` and run
`npx playwright test tests/browser/view_as.spec.js --workers=1`. This mode uses
temporary users/media and blocks outbound hardware traffic.

For Routing presets, run `python tests/permissions_ui_harness.py --presets`.
Open `http://127.0.0.1:5066/admin/users/2` with the same fixture-only admin
credentials, or sign in as `media-operator` / `fixture-password` to test assigned
presets without general Media access. This includes simulated image display and
an authenticated local API action. From a second terminal:

```powershell
$env:TDECK_BASE_URL = "http://127.0.0.1:5066"
npx playwright test tests/browser/routing_presets.spec.js --workers=1
python -m unittest discover -s tests -p test_routing_presets.py -v
```

### Cross-browser page and failure tests

To check these changes without hardware, run `python -m unittest discover -s tests -p test_admin_default_views.py -v`. Start `python tests/default_views_ui_harness.py` in another terminal, set `TDECK_BASE_URL=http://127.0.0.1:5068`, and run `npx playwright test tests/browser/default_views.spec.js --workers=1` for all five supported browser projects. The fixture uses temporary users/data and fake devices.

The Playwright suite exercises Chromium, Firefox, WebKit, mobile Chromium and mobile WebKit. Routing and Record Audio use intercepted device-state responses, including outage/recovery and hidden-tab polling checks, and never issue live hardware-control commands. The general page smoke is read-only.

Install the separate browser-test dependency and browser binaries on a development or CI machine:

```powershell
npm install
npm run test:browser:install
```

Start an isolated local TDeck instance, then run:

```powershell
$env:TDECK_BASE_URL = "http://127.0.0.1:5000"
$env:TDECK_USERNAME = "browser-test-user"       # only when auth is enabled
$env:TDECK_PASSWORD = "set-this-in-a-CI-secret" # only when auth is enabled
npm run test:browser
```

Use an account whose page grants match the pages being tested. Override the comma-separated smoke list with `TDECK_SMOKE_PATHS`. A non-loopback URL is rejected unless `TDECK_ALLOW_REMOTE_BROWSER_TESTS=1` is explicitly set; use that override only for an approved staging/test server, not the production control server. `TDECK_IGNORE_HTTPS_ERRORS=1` is available for a staging certificate that the test runner has not yet trusted.

Browser `error` and `unhandledrejection` events are reported as rate-limited `client.error` warnings in the Activity Log. Reports contain only a sanitized message/stack, route, source path, browser User-Agent, build ID and correlation ID. Unknown payload fields, query strings and common secret values are discarded. Set `TDECK_BUILD_ID` to the deployed commit or release identifier so reports can be matched to a release; a local content-derived ID is used when it is unset.

Known failures from browser-injected reader, night-mode and wallet scripts (`__firefox__`, `DarkReader`, and the specific `window.ethereum.selectedAddress = undefined` error) are filtered before they create new Activity Log entries. The browser filter prevents these reports from using its error-report allowance; the server also filters reports from already-open pages. Errors pointing to TDeck's `/static/` scripts, unrelated errors and generic `Script error.` messages remain visible. Existing log history is retained. Run the isolated telemetry checks with `node --test tests/client_telemetry.test.cjs` and `python -m unittest discover -s tests -p "test_client_telemetry.py" -v`.

## ProPresenter timers (optional)

This project can also act as a small “glue” service between Bitfocus Companion and ProPresenter timers:

- You maintain a list of timer presets in the Web UI (each has a name + time).
- When you save presets, the app writes the names to Companion custom variables:
  - Variable names are `companion_timer_name` + `1..N` (e.g. `timer_name_1`, `timer_name_2`, ...)
  - Variable values are formatted like: `timer_name_1: 08:15am`
- Companion buttons call the app endpoint to apply a preset (always 1-based) which sets and starts the configured ProPresenter timer.

### Timers Setup

1) Configure the app (config.json)

- `propresenter_ip`: ProPresenter host
- `propresenter_port`: ProPresenter API port
- `propresenter_timer_index`: which ProPresenter timer/clock to update
- Timer applies run **set → confirm saved target → reset → start**, stopping at the first failed step. ProPresenter on macOS can acknowledge a PUT before its timer model changes; resetting immediately can lose that edit. TDeck polls read-only timer details for at most the client timeout (normally two seconds), checking the original UUID and requested target before proceeding. Immediate confirmation adds no fixed delay; confirmation failure never retries a write or sends reset/start. Old `propresenter_is_latest` and `propresenter_timer_wait_*_ms` keys remain inert and removed on config load/save/import; no legacy stop/wait settings are restored.
- `stream_start_preset`: (optional) 1-based TDeck timer preset used for Stream Start
- `stream_delay_preset`: independent 1-based **internal TDeck preset** used for Stream Delay (`0` = unselected); both selections follow moves/deletes
- `companion_ip` / `companion_port`: Companion host/port
- `companion_timer_name`: prefix for Companion timer-name variables (default: `timer_name_`)

2) Configure presets in the Web UI

- Run the Web UI: `python webui.py`
- Open the Timers page: `http://127.0.0.1:<webserver_port>/timers`
- Add/update **Name** and **Time** rows; explicit edits auto-save.

Presets are stored in `timer_presets.json`.

Stage message setup (same page):
- In the **Stage Message** section, choose which preset represents your stream start time.
- The UI shows a preview like `STREAM 9:30AM` and has buttons to send/clear the message.
- Stream Delay has its own preset selector and signed minute adjustment, wrapping midnight.
  **Update Timer** is checked by default. **Delay Stream** saves the selected preset's
  current persisted time plus the adjustment, then applies **that preset** through
  the normal timer/Companion path and sends `STREAM DELAY - 9:35AM`.
- Uncheck **Update Timer** for message only: no preset write, timer action or Companion command.
  Changing selectors, editing minutes, startup and reload never apply a preset.
- Feedback reports saved, applied and message outcomes separately. A failed apply/message
  does not undo the saved time. Reload after an uncertain request or stale-edit conflict;
  there is no automatic retry. A repeated explicit click adds to the newly persisted time.
  The editor and structural/keyboard controls freeze while pending drafts flush and execution
  completes; selection is re-read after flush so a pending move cannot target another preset.
  Each explicit click has a fresh operation ID; duplicate requests do not replay commands,
  including zero/full-day adjustments. The bounded 24-hour cache is process-local (not retained
  across restart). Reads/config imports remain responsive during device I/O; the original
  captured preset and endpoints (including queued Companion variable writes) finish without
  switching targets or automatic replay. Timer applies, update-and-apply and direct timer
  controls share a nonblocking process-local reservation; contention returns 409 before
  commands or update-and-apply storage changes. Checked-delay tokens need both timers
  mutation and apply path authority; message-only permissions are unchanged.

Timer transport uses the vendor's documented `/version`, `GET/PUT /v1/timer/{id}`
and `GET /v1/timer/{id}/reset|start`. The PUT preserves the full returned identity
including its required UUID; countdown-to-time uses seconds plus `am`/`pm`.
Failure diagnostics identify method/path and HTTP status or exception class, not
raw response bodies. See https://openapi.propresenter.com/ (the timer schema references
an identity requiring UUID, name and index). Synthetic tests cover delayed model
publication, immediate confirmation, identity changes, malformed/unavailable reads,
confirmation timeout and stopping the apply sequence before reset/start on failure.
They do not prove physical stage-display output.

Isolated timer regression runner (temporary storage; outbound requests/sockets blocked):
`python tests/run_timers_isolated.py test_propresenter_timer_confirmation test_timers_direct test_stream_delay test_stream_delay_update`.
Actual JavaScript handler regressions: `node --test tests/timers_stream_delay.test.cjs`.
Browser fixture: `python tests/timers_ui_harness.py --ready-file <scratch>/timers-ready.json`.
Use a Playwright Python environment to run
`python tests/timers_browser_check.py --ready-file <scratch>/timers-ready.json --artifacts <scratch>/timer-evidence --browser all`.
It requires the marked loopback fixture and verifies desktop Chromium/Firefox/WebKit,
mobile Chromium/WebKit emulation, independent persistence, explicit repeated apply,
message-only mode, partial failures, stale revision rejection and no startup commands.
Optional `TDECK_BROWSER_CHROMIUM`, `TDECK_BROWSER_FIREFOX`, `TDECK_BROWSER_WEBKIT`
select already installed executables; private Linux libraries may use command-scoped
`LD_LIBRARY_PATH`. Never substitute a staging URL or production configuration.

3) Configure Companion

- Create custom variables for as many timers as you want to display:
  - `timer_name_1`, `timer_name_2`, `timer_name_3`, ...
- Create buttons whose text uses those custom variables (so the button labels update after you save presets).
- For each button, add actions in this order:
  1. (Optional) “Set Custom Variable” if you want to track state in Companion
  2. “HTTP Request” to trigger the preset (details below)

### Correct Companion API Call To Trigger A Timer

Endpoint (Web UI):

- Method: `POST`
- URL: `http://<app_host>:<webserver_port>/api/timers/apply`
- Header: `Content-Type: application/json`
- Body:
```json
{"TimerIndex": 1}
```

Notes:
- `preset` is ALWAYS 1-based (`1` selects the first preset).
- You can also send it as a query param (still using POST): `.../api/timers/apply?preset=1`
- For compatibility with some Companion setups, the API also accepts `TimerIndex` (case-insensitive):
  - body: `{"TimerIndex": 1}`
  - query: `.../api/timers/apply?TimerIndex=1`

Quick test from PowerShell:

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:5000/api/timers/apply" -ContentType "application/json" -Body '{"preset":1}'
```

### Stage Message (Stream Start)

Endpoint (Web UI):

- Method: `POST`
- URL: `http://<app_host>:<webserver_port>/api/propresenter/stage/stream_start`
- Body: none required

This uses the configured stream-start preset to send a stage display message like `STREAM START 9:30AM`.

Clear the stage message:

- Method: `POST`
- URL: `http://<app_host>:<webserver_port>/api/propresenter/stage/clear`

This repo also includes a small ProPresenter HTTP API client focused on timer control.

Example:

```python
from propresentor import ProPresenter

pp = ProPresenter(host="127.0.0.1", port=50001)

# List configured timers
timers = pp.list_timers()

# Start/stop/reset by name, UUID, or index
pp.start_timer("Countdown Timer")
pp.increment_timer("Countdown Timer", -10)  # subtract 10s
pp.stop_timer("Countdown Timer")
pp.reset_timer("Countdown Timer")

# Read current timer values/states
current = pp.get_current_timer_times()
```
