# dLive Surface cue recall (Companion 0.9.0 server dependency)

This local server change is required before the new Companion action can work.
It does not install the Companion module or deploy/activate the server.

## Commissioning contract

In Config → Personal Mixes, select/enable dLive using the existing mappings and
base MIDI channel, then explicitly set **Optional Surface IP for Companion cue
recall**. The new `dlive_surface_ip` defaults blank/disabled and accepts a literal
unicast IP only (no DNS lookup, URL, port, credentials or raw MIDI). The separate
MixRack host remains the owner of existing personal-mix/strip controls. Saving
only the Surface IP preserves the existing provider client and all other config;
normal setup forms retain existing merge/validation rules. Generic config saves
cannot change this protected key. Config ZIP import clears it and disables dLive
pending explicit local setup; import never executes a cue or grants permissions.

The only supported target is **Surface plain TCP 51328**. MixRack ports 51325/51327
and Surface TLS51329 have different roles/security; there is no role fallback,
alternate-port override, TLS handshake or downgrade. Do not weaken site security.

In Scene Manager, select **Surface MIDI** and confirm the starting Cue's assigned
**Recall ID, 0–1999**. This is not necessarily its Scene number; place/assign the
starting Scene in a Cue List as needed. The action sends exactly one recall. The
owner's existing embedded scene chain, dimmer-only recall filters, timing and
three-flash logic remain desk-owned. Explicit Surface IP + Recall ID is operator
commissioning, not live target identity proof. No scene-name/current-cue getter
is invented.

## HTTP / token contract

`POST /api/dlive/surface/cues/<recall_id>/recall` and its `/api/v1` alias accept
exactly JSON `{}` and no query parameters. The path uses canonical decimal 0–1999
(no sign, float, leading zero or client-coerced array/bool/string body ID).

Require normal authentication enabled and a Bearer service token with explicit
`dlive_scene_recall`. Existing `dlive_control`, `digico`, `read`, `config` and
`admin` scopes do not grant this capability. Existing wildcard semantics still
apply; no real token is automatically created or expanded. Browser sessions,
auth-disabled/legacy-anonymous users, scheduler and delegated/internal actions
are denied. The module continues to use its native secret field. No credentials
are accepted in the action body or operation logs.

For Recall ID128, restrict the token's canonical `allowed_paths` to:

```
POST /api/dlive/surface/cues/128/recall
```

Add only separately needed existing read/action paths/scopes. Both spellings
normalize to this target-specific path. Changing the Recall ID requires an
explicit compatible grant, not permission inherited from strip controls.

A successful response is `{ok:true,targetMode:"surface",recallId:128,
confirmed:false,status:"SentUnconfirmed"}`. It means a five-byte write was sent,
not physical confirmation, completion of the scene chain or current cue state.
There is no proven authoritative acknowledgement here. Busy/config superseded
requests reject without a write; transport errors/partial writes are uncertain.
Never automatically replay after loss, timeout, redirect, reconnect or uncertainty.
The operator must inspect the desk/output before another deliberate recall.

## Transport and lifecycle

One process-wide nonblocking reservation, no queue. Capture immutable Surface IP,
base channel, provider/config generation and authenticated token identity/permission
snapshot. Connect once outside general config/storage locks, with a 750ms connect
limit and one-second dispatch deadline. Reacquire the configuration lock within
that deadline; reject any relevant setup/import revision, including A→B→A/no-op
setup saves. Reauthenticate current credential/scopes/path constraints immediately
before the single nonblocking `send` under a short SQLite token-write reservation.
Token revocation/rotation/permission changes therefore cannot race that dispatch.
No acknowledgement wait, reconnect worker or retry. After a full send,
`dlive_surface_transport.finish_write` keeps the write side OPEN while discarding
unsolicited MIDI for three seconds, matching both owner-confirmed live tests
(including the test with no startup wait). Immediate FIN plus150ms drain was
insufficient on the actual Surface; successful Windows loopback alone did not
establish physical acceptance. Only after this open interval does it issue
`SHUT_WR` and drain for up to another150ms. EOF/reset can end cleanup earlier.
Reads are capped at65,536bytes across both phases; a saturated peer does not
force early FIN. No received data is interpreted as an acknowledgement.

The original one-second dispatch/auth deadline is unchanged. Hold plus cleanup
adds at most3.15s outside configuration/media and SQLite locks; BUSY is retained
through final close. Terminal post-send audit gets a fresh150ms budget, because
the old dispatch deadline has elapsed. Post-send audit failures cannot turn a
sent command into a definite failure or trigger a replay. The combined budgets
are4.3s excluding admission/OS scheduling; Companion's default request timeout
is5000ms. Custom shorter HTTP timeouts can still report an uncertain result;
never retry automatically. Other mixer reads/controls remain independent.
One dedicated socket prevents strip traffic from interleaving with the five-byte
Bank Select / Program Change. A short send is uncertain and is never completed
or replayed; this lifecycle follows only a full single send.

## Runtime diagnostic trace

`surface-runtime-v1` adds only bounded transport metadata to the existing private
Activity Log details: configured destination, actual connected local/peer socket
addresses, MIDI channel, submitted five-byte `wire_hex`, socket class and measured
connect/post-send/open durations. It records no credential, Authorization header
or received MIDI contents. `wire_hex` describes the submitted payload, not a
packet capture or proof of physical recall. This trace does not alter the cue,
authorization, connection lifetime, response, or retry policy. Retain it only as
needed to compare the failing normal caller with the working direct tests.

## Vendor evidence

Allen & Heath, **dLive MIDI Over TCP/IP Protocol V2.0**, publisher document:
`https://www.allen-heath.com/content/uploads/2024/06/dLive-MIDI-Over-TCP-Protocol-V2.0.pdf`.
The publisher PDF was recovered in full via a browser fetch (HTTP200,
`application/pdf`, valid `%PDF-` header; 176977 bytes, SHA-256
`aca9e637a54912e560f14f18c42ad7d481f77b3172d3c2cabd684d36b309c253`).
Its full extracted text was read, including:
- TCP setup p1: Surface plain51328/TLS51329 versus MixRack plain51325/TLS51327;
  MIDI base channel definition on p1.
- Cue List Recall (Surface Only), p5: 2000 user-assignable Recall IDs, bank0..15,
  offset0..127 and `BN 00 RR CN SS`, with `N` base MIDI channel minus one;
  `RR = RecallID // 128`, `SS = RecallID % 128`.
- Scene Recall (MixRack Only), pp4–5: the separate Scene1–500 role is not this action.

Earlier non-browser requests were blocked (403); archive recovery returned an
interstitial, not a valid PDF, and was rejected. The successful live-publisher
browser retrieval is retained as `vendor-dlive-midi-v2.pdf` in the evidence folder.
The publisher's official Scene Manager article also distinguishes Surface MIDI
from MixRack MIDI:
`https://support.allen-heath.com/api/v2/help_center/en-gb/articles/39796743431697.json`.
No forum issue or third-party module is treated as the vendor wire contract.

Independent literal fixtures (base channel1) are `0: b0 00 00 c0 00`,
`127: b0 00 00 c0 7f`, `128: b0 00 01 c0 00`, `1999: b0 00 0f c0 4f`.
The loopback peer imports no production encoder and sends no acknowledgement.

## Verification / remaining site work

Backend: `TMPDIR=<private-scratch> <project-python> tests/run_dlive_isolated.py test_dlive_surface_transport test_dlive_surface test_activity_audit_deadline`.
The stdlib-only helper and portable tests can be copied alone to a private Windows
loopback workspace (no webui, secrets, configuration or databases). From that
workspace root: `python -m unittest discover -s tests -p test_dlive_surface_transport.py -v`.
These exercise the same `send_once` / `finish_write` used by the actual endpoint,
including unsolicited traffic, EOF, silent/streaming peers, byte/time saturation,
partial send and reset. Windows acceptance and real Surface root cause/physical
result remain independent gates; Linux loopback does not prove those outcomes.
The normal combined dLive/pan/provider/security suites remain applicable.
Rendered setup: `tests/browser/dlive_surface.spec.js` against the marked loopback
`tests/dlive_ui_harness.py`, all five Playwright projects, one worker.
Companion tests in its own repo cover the compiled action and extracted packaged
entrypoint via actual installed SDK1.14.1 IPC → authenticated Flask → independent
loopback Surface TCP51328, including dropped real HTTP replies and zero replay.

These are local simulations, not a live recall or hardware acceptance. The owner
reports three flashes already work from a desk SoftKey; that report is not our
network proof. Surface IP, MIDI receive/base channel, Recall ID, cue-list mapping,
scene filters/embedded sequence and physical three-flash result still require
owner commissioning under separate live-control approval.
