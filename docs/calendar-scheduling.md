# Schedule: calendar planning

## Plan an event

You need the existing **Schedule** page permission. Scheduling delegates the saved actions to TDeck's scheduler; viewing dates or opening the editor never runs actions.

1. Open **Schedule**. Use the previous/next month buttons or **Today**.
2. Select a date. On phones, its agenda appears below the month; desktop shows it alongside.
3. Choose **Add event on this date**. The date and suggested repeat weekday are filled in.
4. Enter a name and installation-local time. For a one-off special, leave **Repeats** at **Does not repeat (one-off)**. For a weekly series, choose **Weekly on selected day**, check **Repeat on**, and optionally enter **End date (optional, inclusive)**.
5. Add the required triggers using the existing Companion, Timer, Record Audio, preset or API controls. Before/At/After still determines execution relative to the event start; timer target expressions are separate.
6. Choose **Create Event**. Schedule returns to the selected date. Verify the event and its trigger count. An event with zero triggers does not send commands.

All dates and times use the installation's operating-system timezone (including its configured `TZ`, where supported), the same wall clock used by the scheduler. The timezone label is shown above the calendar. A phone in another timezone does not shift the planned event date or time. This feature does not add a separate per-event timezone setting or alter existing daylight-saving behavior.

## Skip just one occurrence

1. Select the occurrence's date, today or in the future.
2. In that event's agenda entry, choose **Skip this date**.
3. Wait for **Saved.** The entry now says **Skipped** and stays visible after refresh.
4. To restore it, choose **Reinstate this date** and verify it says **Scheduled** (or remains paused if the whole series is paused).

A skip belongs to that event's **start date**, not to the date on which a Before/After trigger would execute. It suppresses all still-pending cues for that occurrence, including cues across midnight. It cannot undo cues already dispatched and does not replay missed cues on reinstatement. Plan exceptions before the earliest Before cue. Skipping one event does not suspend the entire day or another event.

**Edit series** changes the whole recurring event. Saved skips remain attached to their original dates if you change the weekday, start date, end date or time; they do not move to a replacement date. They apply again if that original date becomes an occurrence later. An end date includes the last matching event start date, even if its After cues fall on the next day. Leave the end date blank for no end.

## Specials, overlaps and whole-series controls

- Specials coexist with recurring events. **Same-time overlap** flags two or more active, unskipped events with exactly the same event start date/time; neither silently overrides the other. This is not duration-based or trigger-offset/device-conflict detection. Check **Upcoming Triggers** and the saved action targets when planning simultaneous cues.
- Expand **All events and series (including past or paused)** to edit old/off-month events, pause/enable the entire series/event, or delete it. Pausing is separate from skipping a date. Delete requires confirmation and removes the event plus its date exceptions.
- Month counts include paused/skipped entries. The selected date agenda provides the exact names, status and actions. Use **Refresh** to pick up another operator's saves; this page does not autosave drafts or continuously poll.

## VideoHub preset cues with images

Use the existing **VideoHub preset** trigger and select the saved preset. Numeric routes, nested Routing Preset images and **Ignore — keep current routing** entries execute together; no new control, service token or human login is needed for the built-in scheduler. Nested references use only their saved permanent image, on the output selected in the VideoHub preset. They do **not** execute the referenced Routing Preset's extra actions or change its saved destination.

At execution TDeck validates the saved typed event/trigger selection, captures the preset/configuration, image-only selections and device clients, and preflights all resources. Under the existing write reservation it projects numeric routing and checks that every image can use an exclusive player before issuing writes. Busy reservations, invalid/missing/disabled images and unavailable exclusive players stop safely; the nested-image path never silently overrides a shared player. Standalone Routing Preset cues retain their separate saved-action behavior.

An accepted/queued scheduler record is informational, **not completed display**. The later `videohub.preset.apply` Activity Log entry records success/failure with event, trigger, preset and media job identifiers and scheduler attribution. A pre-start rejection includes a bounded HTTP status/code (for example `403 / forbidden`, `404 / not_found`, `409 / busy` or `400 / invalid_preset_or_image`), not raw server response text. A worker preflight failure reports `preflight_failed`; a failure after attempts reports `partial_failure`: earlier outputs may have changed. Check actual outputs before any deliberate retry; TDeck does not undo or replay an uncertain/partially completed cue.

Saved configuration/catalog changes after acceptance do not retarget the admitted batch or replace its captured selections. Normal image-resource mutation and reservation guards still apply. Generic API triggers, client-supplied scheduler fields and nested extra actions cannot acquire this private capability. External/CLI scheduling retains normal service-token authority; it cannot acquire the built-in typed capability. Browser and Companion permissions, CSRF, token restrictions, current-resource rechecks and job ownership are unchanged.

## Errors and recovery

- Invalid end dates and malformed saves are rejected without replacing the persisted schedule. Editor errors appear beside Save, and entered values remain available for correction.
- If an existing event cannot be loaded, saving is disabled. Refresh rather than replacing it with an empty draft.
- **Not saved** means the server rejected the write. **Save not confirmed** means the response was uncertain: refresh/read back before retrying; do not assume nothing changed. If the save succeeded but refresh failed, the message distinguishes those outcomes.
- A corrupt/unreadable schedule is reported as unavailable, not an empty calendar. Have an administrator repair or restore the events file. Do not create a replacement file merely to hide a read failure.

## Data/API and administrator notes

No new runtime dependencies or manual migration are required. Existing events keep their IDs, trigger UIDs/action payloads and enablement. Legacy missing IDs/UIDs are assigned through the existing default-upgrade path, now using atomic replacement. Back up the configured events file with the normal installation backup/Config export process. Older app versions do not enforce these new fields and may drop them on save: do not downgrade an installation relying on exceptions without preserving its file and explicitly reviewing the resulting schedule.

- Events retain their legacy array format, with optional `end_date: "YYYY-MM-DD" | null` and `skipped_dates: ["YYYY-MM-DD", ...]`. Missing fields mean unbounded/no exceptions.
- `GET /api/ui/events` remains the legacy event list. `GET /api/ui/events?month=YYYY-MM` returns `{month, today, timezone, occurrences}`; occurrence entries include saved ID, date/time, recurrence, active/skipped state and same-start-time overlap. Reads do not enqueue or execute actions.
- Existing create/update APIs accept `end_date`. Skip/reinstate uses only `PUT /api/events/<id>` with `{"occurrence":{"date":"YYYY-MM-DD","skipped":true}}` (or `false`). Do not submit `skipped_dates` in an editor save: independent occurrence writes must not be overwritten by an older series draft. `/api/v1` aliases retain the same behavior.
- Normal page/token scopes, browser CSRF/origin gates and server action validation remain in force. Internal scheduler/delegated execution is denied access to Calendar setup APIs; it still executes operational actions through the existing private dispatcher.
- Atomic file replacement protects against partial writes. A shared in-process event lock serializes web mutations, button-template event updates and scheduler admission; queued jobs recheck the persisted occurrence/trigger before dispatch. This is not a cross-process transaction: do not run another scheduler or edit the events file concurrently with the Web UI. Whole-series field edits retain existing last-save-wins behavior; individual date operations compose without replacing the exception list.

## Isolated verification

Use an installed project virtualenv with Flask, not an unrelated system Python. Never start `webui.py` directly against live configuration for these checks.

```sh
python tests/run_calendar_isolated.py test_calendar_dates test_calendar_api test_scheduler_reliability test_scheduler_presets test_scheduled_atem_audio test_frontend_compatibility test_api_security test_config_navigation test_user_impersonation
# Typed image scheduler regression: real coordinator, fake VideoHub/media.
python tests/run_calendar_isolated.py test_scheduler_videohub_images test_scheduler_presets
# Existing loopback-only Companion/browser/security regressions (no live devices).
python tests/run_help_isolated.py test_videohub_ignore test_videohub_companion_images test_media_routing test_routing_presets test_routing_preset_automation
```

The runner cold-imports with a redirected file-relative auth database, private cwd/data, stopped import workers, blocked hardware sockets/HTTP, and checkout-auth metadata checks. For disk persistence assertions, explicitly clear the storage cache before loading: a warm cache is not proof of a JSON round-trip.

Rendered acceptance uses the separately installed Python Playwright environment, existing browsers and private dependency paths where required:

```sh
# Start only the owned loopback fixture; choose private scratch/evidence paths.
TZ=Australia/Brisbane python tests/calendar_ui_harness.py --ready-file /private/scratch/calendar-ready.json
# From another terminal, using a Python environment with playwright installed:
python tests/calendar_browser_check.py --ready-file /private/scratch/calendar-ready.json --evidence /private/scratch/calendar-evidence
```

Create the evidence directory first. The fixture binds loopback port zero, requires its health marker, uses synthetic account sessions and temporary files, blocks hardware, and disables unrelated routes. Optional `TDECK_BROWSER_CHROMIUM`, `TDECK_BROWSER_FIREFOX`, `TDECK_BROWSER_WEBKIT` specify inspected installed executables if the driver/cache revisions differ; do not treat a cached directory as a successful browser launch. Tests cover desktop Chromium/Firefox/WebKit and mobile Chromium/WebKit emulation, with a Los Angeles browser timezone against Brisbane installation time; rendered create/recurrence/skip/reinstate/reload/special/series edits, bounds rejection, failed save/load recovery, pause/enable/delete, no navigation commands, permission denial, light/dark screenshots and phone overflow checks. These checks use no physical hardware and are not installation activation or owner acceptance.
