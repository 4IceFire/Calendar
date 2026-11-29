# dLive Companion controls: protocol evidence and local commissioning boundary

Researched 2026-11-29 using primary Allen & Heath publications only:

- V2.0 (current official protocol returned by vendor search):
  https://www.allen-heath.com/content/uploads/2024/06/dLive-MIDI-Over-TCP-Protocol-V2.0.pdf
  Page 1: firmware >=2.0, MixRack plain 51325/TLS 51327; Surface plain 51328/TLS 51329;
  base MIDI channel 1–12 (wire 0–11), offset channel selection; SysEx protocol header
  remains major/minor 1/0, independent of firmware version. Mute Note On velocity
  1..63 off, 64..127 on, velocity zero/Note Off ignored. Set sends use 127/63 then zero.
  Fader NRPN: CC99 target note, CC98 parameter 0x17, CC6 7-bit level. Read requests:
  header + channel,05,0B,17,note,F7; mute: header + channel,05,09,note,F7.
  Final reference-table page: 0..127 level mapping, formula and chart discrepancy.
- V1.9 (compatibility cross-check):
  https://www.allen-heath.com/content/uploads/2023/05/dLive-MIDI-Over-TCP-Protocol-V1.9.pdf
  Pages 1–2 and final reference table have the same selected strip offsets, fader,
  mute and readback encodings. Unlike V2.0 it does not document separate Surface
  rendezvous ports. Both document TLS authentication; this existing transport does
  not support it and rejects secure ports/settings instead of downgrading.

Chosen bounded targets: input 1–128 at N/notes0..127; mono AUX 1–62 at N+2/0..61;
stereo AUX 1–31 at N+2/64..94; main1–6 at N+4/48..53; DCA1–24 at N+4/54..77.
These maxima do not prove a site's configured topology. Input is whole-input mute,
not per-send mute. No speculative group/matrix/FX, scenes, gain, EQ or routing added.

Retain the existing provider formula: clamp floor((dB+54)*127/64), with zero as
minus infinity (-150 API sentinel); invert nonzero as LV*64/127-54. Example -12 ->
83 (0x53), 0 ->107 (0x6B), +10 ->127, -150 ->0. Vendor chart +5 lists hex74 but
dec117; the formula floors to117 (hex75). This preexisting published discrepancy
requires physical confirmation, not a second invented curve. All128 MIDI values
roundtrip in the existing codec regression.

No per-command acknowledgement/transaction ID exists in this selected protocol.
TCP write success is unconfirmed; observed reports are independent latest values,
not proof of causal actuation, audible result, mute-group/DCA interaction or sound
system safety. Received reports can race outside controllers. Shared transport locks
serialize local writes and the safe toggle's fresh observation check, but do not
provide a distributed compare-and-swap against an external desk operator.

## Safe setup and next separately authorized physical test

1. Install the matching app implementation before importing module0.7.0. Preserve
   old module action IDs/options and tokens; old personal mixes stay unchanged.
2. In protected TDeck Personal Mixes setup select/enable dLive, confirm MixRack
   network endpoint, base MIDI channel, enabled MIDI receive/transmit and explicit
   existing input/AUX mappings. Use only a site-approved plain control network;
   TLS-only installations are unsupported. Do not change this during a live service.
3. Create a service token with dlive_control; add read and scopes needed by saved
   module actions/polls separately (see module Help). Use exact normalized allowed
   paths to restrict desk targets and read/write operations. Keep token in Companion
   native secret storage; no credential in URLs/config exports/logs/source.
4. After independent security/hardware review and explicit deployment/live-test
   permission, choose a known non-live/test channel and safe isolated output. Confirm
   physical desk type/ordinal before any mutation, especially AUX mono/stereo/Main/DCA.
5. Use Monitor strip (read only); verify external fader and mute changes appear as
   received values, silence/disconnect becomes Unknown, and toggle rejects Unknown.
6. With the operator attending and audio isolated, exercise -150, a safe low level,
   0 and +10 only if explicitly safe/approved; compare MIDI quantization and the +5
   chart discrepancy. Exercise mute on/off then fresh toggle. Restore known values.
7. Disconnect/reconnect and confirm no command replay. Do not retry any uncertain
   mutation blindly. Confirm existing personal sends and saved module actions.

Local evidence covers real Flask/auth and compiled TypeScript action HTTP through
actual loopback TCP using an independent fake peer, fragmented/running-status
feedback, disconnect/stale/ignored writes. No real desk, live Companion host import,
church server, audio, TLS login or physical topology was tested or changed.
