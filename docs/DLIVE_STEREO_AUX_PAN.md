# Experimental dLive stereo AUX pan

This is an **opt-in, unofficial AH-Net transport**, separate from public dLive
MIDI send levels. It defaults **off**. It does not implement matrices, main pan,
assignments, Follow/Invert changes, scenes, preamps or whole-input controls.
Existing DiGiCo and dLive MIDI level behavior is retained. Do not expose either
plain control transport to an untrusted network or bypass a site's TLS policy.

## Commissioning and setup

1. Obtain explicit engineer approval for the exact installation, firmware, AUXes
   and inputs. Use a non-live/spare path, protect listening gain and record the
   original settings. Local tests and offline Director observations are **not
   physical-audio commissioning**.
2. In Personal Mixes setup (`/config/digico`), select dLive, configure its existing
   MixRack host/MIDI port/base channel and explicit input/AUX mappings. No existing
   group grants are migrated. The AH-Net connection uses **the same host**; it
   has no independent host, credential or downgrade fallback.
3. Save the existing intended AUX/input rows, then use **Import show layout**
   with the current dLive `.tar.gz` show (at most 16 MiB). This derives internal
   slots only for already configured stereo AUXes, without creating targets or
   grants. Imported slots are read-only. Without an import, **Advanced pan mapping**
   retains manual `pan_bus_slot` (0–62, left leg; right is slot + 1). This is not
   a physical socket, MIDI note or label-derived address. Blank disables pan.
   Mono AUXes cannot carry slots; pairs cannot overlap. Manual entry alone never
   authorizes pan. Do not copy another show's layout.
4. Manually set **Follow Main Pan OFF** for independent AUX pan, and check Invert
   and routing at the console. TDeck never changes these modes. On the tested
   offline Director, Follow On and Follow+Invert On ignored independent F0
   requests; unchanged/mismatching readback must remain an **unconfirmed error**,
   not optimistic success or permission to retry/change another parameter.
5. Enable **experimental AH-Net stereo AUX pan** and confirm its TCP port
   (51321 by default). The UDP heartbeat socket is bound before TCP connects and
   advertises its actual ephemeral port. Permit this only on the approved control
   network; no firewall or device settings are modified by TDeck.
6. The original **direct method** needs at least **two independent enabled inputs
   with distinct non-off send levels** on the intended AUX. For one-input,
   equal-level or off target mixes, use the guarded imported-layout method below;
   never add unwanted audio routing merely to satisfy a fingerprint. Keep the levels separated by at least 1.1 dB
   in MIDI observations to avoid quantization/near-equality ambiguity. A linked
   stereo input pair counts as **one**, not two references. Both stereo input
   members must be enabled and have fresh independently read stereo flags before
   the right input can alias the left. A flag's high byte alone indicates
   mono/stereo (actual mono flags may be 293, not just 256); the low byte is not
   interpreted as main pan.
7. Open the AUX state/performer page to lease independent MIDI reads. Wait for
   **Observed AUX identity verified**. Every write rechecks current MIDI/AH-Net
   sessions (including matching resolved MIDI/AH-Net peer IPs), enabled route,
   a valid fresh initial pan value, current input flags,
   and fresh levels at **all 64 internal slots for both reference inputs**. Both
   sides of exactly one adjacent slot pair must match the independent MIDI AUX
   levels within 0.52 dB quantization tolerance, and that pair must be the saved
   slot. Unknown, crossed or ambiguous mappings refuse writes; there is no search
   followed by automatic retargeting.
8. Approve bounded L/C/R changes on the intended path. Verify actual console
   readback, another AUX, another input, FOH/main pan and the audible headphone
   path. Verify Follow/Invert configuration and restore the original settings.
   Repeat after show/topology/firmware changes. If readiness fails, investigate;
   do not alter levels automatically to make a guard pass.

The direct all-slot uniqueness guard fails closed for all-off/equal sends.
The imported-layout method can support those legitimate target states only with
its additional live evidence. Both methods deny stale/partial/conflicting evidence
or excessive configured polling load.
Enable only the inputs/AUXes actually needed and verify refresh capacity on the
real console. Increasing a stale timeout is not commissioning. The worker shares
paced batches among all browsers; browser frequency does not add connections or
network reads. Pan subscriptions are read continuously while explicitly enabled. Full 64-slot
level scans are restricted to the selected two fingerprint references per AUX
(shared reference inputs are scanned once). Pan and mono/stereo flags remain
observed for every enabled input. A reference-ID change invalidates the session,
cancels queued/pending commands without replay and requires a fresh scan on a
new connection; old reference subscriptions are not accumulated. Production-default
capacity regressions cover 128 inputs with two and six AUXes, including twelve
different fingerprint inputs across six AUXes, beyond the ten-second freshness
window. The timeout is not widened to hide load.

## Imported model-based layout with live checks

This is a reverse-engineered **contiguous ordinal-preserving stereo AUX model**,
`left(n) = bankBase + 2*(n-1)`, not a vendor guarantee or live `MixConfig` getter.
The parser recomputes bank base from counts and requires show version 14,
MixConfig v1 (13 bytes, supported tail/counts/64-leg bounds), current snapshot
65535 Input Mixer v3 header agreement, and the supported stereo AUX name record
v1 (32 storage slots, **not** 32 allocated AUXes). Only compact validated counts
encoding, allocated names, archive SHA-256 and exact host/MIDI-port/AH-Net-port/
base-channel binding are retained. Scene bodies and the uploaded archive are
never saved/extracted. TAR links/extensions, duplicates, noncanonical paths,
unsupported required names/versions and bounded expansion/count overflow reject.
Parsing uses uploaded bytes and standard library only; no server paths or Unix
file-open flags are required, including on Windows.

Fallback is eligible **only when target MIDI evidence lacks two fresh independent
canonical distinct non-off references**. Enough direct references always require
the original full 64-slot unique proof; a missing/mismatched/ambiguous direct
scan may never be bypassed by fallback. Fallback requires all of:

- A currently valid imported binding and derived expected target slot.
- Two **other enabled** stereo AUXes in that bank, one strictly below and one
  strictly above the target ordinal. Each must independently pass the original
  fresh two-reference 64-slot proof at its expected imported slot. No same-side
  anchoring, extrapolation, recursive/fallback anchors or automatic retargeting.
- Fresh real MIDI names at typed AUX addresses for target and both anchors,
  exact imported names after protocol trailing-NUL padding only. Participating
  imported names must be nonblank and unique. UI labels and retained display
  names are not evidence. Name observations carry the actual socket identity,
  clear on disconnect/replacement, and refresh periodically on the shared worker.
- The actual target canonical input's fresh MIDI level must match **both** fresh
  AH-Net mapped legs within 0.52 dB. MIDI off requires both raw legs zero. Off
  correlation is not an independent fingerprint. Both stereo input members must
  remain enabled with fresh pair flags.

Only the target's normal state request is needed. It renews bounded internal
read-only MIDI leases for existing candidate anchors; those leases do not renew
one another after target demand ends. No other AUX data or grants are exposed to
scoped performers. AH-Net scans all 64 levels only for deduplicated direct
references; other enabled inputs collect just configured mapped legs, preserving
production freshness and 128-input capacity. All browsers share the workers.

The full evidence is checked again at actual F0 dispatch. Captured canonical
input/slot changes reject rather than retarget. Semantic name changes, including
ABA, cancel old queued/pending work; identical-name freshness refreshes do not
advance identity. Import/replace/revoke and normal provider/binding/remap changes
close the old client and cancel its tickets. Actual dispatch remains inside the
existing authorization/provider/config lock; confirmation remains outside it on
a new post-dispatch handle with the unchanged 16-observer cap and no replay.
Unobserved mixer-side changes within the freshness window remain a limitation of
**both** methods; neither proves perfect instantaneous topology detection.

**Revoke layout proof** removes only imported authority and retains current manual/
derived mappings for the original direct-only path. Connection/base-channel
changes revoke and require reimport. Ordinary setup cannot inject/replace layout
metadata (identical roundtrips are allowed); general Config saves preserve it.
Config ZIP restore always drops layout authority and leaves dLive disabled.
Import/revoke never sends F0, changes a level, creates AUX rows or grants access.
A successful import proves offline file consistency, not hardware completion.

## Observation and API contract

Existing `page:digico_mixer`, namespaced dLive AUX IDs, per-AUX group authorization,
CSRF/trusted origin, `digico` token scope and token path constraints are retained.
Setup remains on the existing Config-browser-only pipeline. Generic config saves
cannot replace protected dLive settings. Setup saves and validated config transport
preserve `pan_bus_slot`; import still leaves dLive disabled until explicit local
activation. No non-admin grants are automatically added.

- `GET /api/digico/aux/<auxID>/state` (and `/api/v1/...`) returns per-input `pan`
  in 0..1 only from valid fresh received observations. `panAvailable` is separate
  from level availability; `panStale`, `panObservedAt`, `panAgeMs`,
  `panFreshForMs`, `panReadiness`, `panPending` and `panLastError` distinguish
  freshness, readiness, pending and persistent command failure. Pan observations
  are not made fresh by TCP/UDP heartbeat or browser polling. With pan enabled,
  state does not use the MIDI-only unchanged-revision shortcut.
- `POST /api/digico/aux/<auxID>/channel/<input>/pan` accepts `{ "value": 0.5 }`
  (optional existing `final`). Normalize 0 / 0.5 / 1 to actual raw 0 / 37 / 74;
  other values round to the nearest of the 75 observed hardware positions.
  Reject booleans, nonfinite values and values outside 0..1. MIDI send levels
  and their public codec are unchanged.
- A successful pan response is **observed matching readback**:
  `{ "ok": true, "value": 0.5, "confirmed": true }`, not mere TCP acceptance.
  An idempotent matching value proves observed state, not physical actuation or
  audible behavior. All dLive pan successes are audited, including token calls
  without `final`; guard refusals and unconfirmed failures are audited too.
- A guard refusal returns 400; unauthorized/absent resources retain existing
  403/404 behavior. Disconnection or failure to obtain matching readback returns
  503 with an explicit error. The bounded confirmation budget is 1.5 seconds;
  **never automatically replay** an uncertain request. Read current state and
  obtain deliberate operator intent for any subsequent change.
- Internal control is two-phase: `begin_pan` returns a captured session ticket only
  after the worker's actual single F0 send, while the API still holds atomic
  authorization/provider/config scope. The private typed continuation then releases
  the global configuration lock and calls `finish_pan` to wait for observations
  on that same client. Cached mix reads and provider replacement remain responsive
  during the 1.5-second feedback budget; closing/replacing the provider cancels
  its old wait without transferring or replaying the command. Unfinished initial
  subscription priming refuses writes instead of queueing behind discovery; an
  expired dispatch ticket is checked again immediately before F0. The HTTP response
  remains observed confirmation or an explicit error, never queue acceptance.
- Only a final performer pan change is sent; drag previews are not hardware
  commands. The control immediately shows Pending and disables during dispatch.
  Read replies predating a mutation are discarded, and browser monotonic expiry
  disables pan if state reads stall. Healthy polls do not erase the field's last
  failed command; a later confirmed pan command clears that error.

### Dedicated non-actuating layout API

`POST /api/digico/setup/show-layout` accepts raw gzip show bytes, bounded to 16 MiB
before parsing. `DELETE` at the same path revokes layout authority. Both have
`/api/v1/...` aliases, require an authenticated Config browser session plus CSRF
and trusted origin, and deny service-token, scheduler and auth-disabled authority.
Responses contain `{ok, layout}` (compact metadata or null), never scene data.
Unsupported archives/metadata return 400; oversized upload returns 413. Current
layout metadata is visible to Config setup, not the scoped performer state API.

## Independently implemented wire behavior

`dlive_pan.py` uses one bounded TCP/UDP worker, serialized per-session registry
lookups, dynamic current object IDs and subscription handles >= 0x6000. It rejects
wide IDs/handles instead of truncating to compact fields. Invalid framing drops
the session; silent readback expires and reconnects without replaying commands.
Provider recreation/remapping closes both transports and invalidates observations.
MIDI session replacement also invalidates the cross-transport identity session.

- Registry name: `Input Mixer Module, Number NN` (one object per eight inputs).
- F1 envelope: `F1 u16BE(1) u32BE(target) u32BE(source) u32BE(kind)
  u32BE(payloadLength) payload F8`.
- Pan parameter: `0x1b70 + 64*((input-1)%8) + bus_slot`.
- Level identity parameter: `0x1970 + same_offset`; zero is off, otherwise
  `(raw - 32768) / 256` dB. These are read-only identity checks.
- Mono/stereo input flag: `0x12b0 + ((input-1)%8)`; require fresh flags on both
  odd/even members before stereo aliasing.
- Setter: **compact F0**, not F1:
  `F0 u16BE(1) u16BE(object) u16BE(handle) u16BE(parameter)
  u16BE(2) u16BE(rawPan) F7`.
  Independent literal fixture:
  `f00001002e7a001b9000020025f7` (object46, handle0x7a00, input1 slot32, raw37).
  Object46 and slot32 are **evidence examples**, not firmware-fixed addresses.
- After the single setter, create a **new subscription handle and GET** for that
  exact parameter. Only matching feedback on this post-dispatch handle confirms
  the command, excluding pre-dispatch GET replies and local optimistic echoes.
  Handles are never reused within a session. At most **16 additional confirmation
  observers** are allowed on a connection. After the last command is confirmed or
  becomes explicitly unconfirmed, the worker closes TCP/UDP and renews only read
  subscriptions, waiting at least one second (or the longer configured retry
  interval) before reconnecting. Controls remain unavailable until fresh identity
  proof is rebuilt; no F0 is replayed. Reference reselection uses the same paced
  renewal policy. This bounds old callbacks without inventing an unsubscribe
  opcode. Compact-ID exhaustion still fails closed without truncation. Physical
  console subscription cleanup/rate behavior remains a commissioning check.
- UDP echoes only exact `e0000103e7` from the resolved connected peer IP, back to
  that sender port, bounded to 10 echoes/second and bounded receive size. It does
  not refresh pan/identity observations.

No unlicensed client code is incorporated. Source-visible optimistic setters and
73-as-maximum claims were not adopted. Independent parent bench evidence from
**offline Director 2.12 Rev94091**, supplied November 29, 2026, established successful
0/37/74 changes on two mono inputs and two stereo AUXes, no other changes among
128 send-pan fields, restoration, Follow/Invert refusal, and unchanged displayed
FOH Main pan arc during AUX changes. That is offline GUI/readback evidence, **not
physical audio or final TDeck-provider integration acceptance**. Parent separately
owns the real Director integration and independent code review.

## Isolated local verification

```sh
python tests/run_dlive_isolated.py test_dlive_pan test_dlive_pan_webui test_dlive_pan_capacity
# Includes new pan plus relevant existing dLive / DiGiCo / frontend regressions:
python tests/run_dlive_isolated.py
npm ci --ignore-scripts
python tests/dlive_ui_harness.py --layout --ready-file /private/scratch/layout-ready.json
# New import + scoped one-input fallback + revoke workflow, all five projects:
TDECK_BASE_URL=http://127.0.0.1:PORT npx playwright test tests/browser/dlive_layout.spec.js --workers=1
python tests/dlive_ui_harness.py --pan --ready-file /private/scratch/pan-ready.json
# Read its actual loopback URL and verify /__dlive_fixture__/health first:
TDECK_BASE_URL=http://127.0.0.1:PORT npx playwright test tests/browser/dlive_pan.spec.js --workers=1
```

The harness uses temporary auth/config, real loopback MIDI/AH-Net sockets and
blocked non-loopback/HTTP hardware traffic. Never point fixture writes at staging
or production. All five Playwright projects are required. On the authoring host,
source the existing private `~/.local/share/billy-browser/tdeck-env.sh` to use
userspace browser libraries; no system dependency installation is needed there.
For unchanged pan-off behavior, run `dlive.spec.js` with the same harness **without
`--pan`**. Existing DiGiCo browser tests use their separate personal-mix-tabs
fixture. See the parent handoff for actual commands/results and remaining gates.
