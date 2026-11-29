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
3. For each intended **stereo** AUX, enter its manually commissioned internal
   `pan_bus_slot` (0–62, left member; right is slot + 1). This is **not the AUX
   ordinal**, MIDI note, physical socket or a label-derived number. Blank means
   no pan control. Pairs may not overlap, including disabled mappings. Mono AUX
   mappings cannot carry a pan slot. Never copy another show's slot layout.
4. Manually set **Follow Main Pan OFF** for independent AUX pan, and check Invert
   and routing at the console. TDeck never changes these modes. On the tested
   offline Director, Follow On and Follow+Invert On ignored independent F0
   requests; unchanged/mismatching readback must remain an **unconfirmed error**,
   not optimistic success or permission to retry/change another parameter.
5. Enable **experimental AH-Net stereo AUX pan** and confirm its TCP port
   (51321 by default). The UDP heartbeat socket is bound before TCP connects and
   advertises its actual ephemeral port. Permit this only on the approved control
   network; no firewall or device settings are modified by TDeck.
6. Provide at least **two independent enabled inputs with distinct non-off send
   levels** on each intended AUX. Keep the levels separated by at least 1.1 dB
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

The all-slot uniqueness guard deliberately fails closed for common all-off/equal
sends, stale MIDI data, partial AH-Net reads or excessive configured polling load.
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
