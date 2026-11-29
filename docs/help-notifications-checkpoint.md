# Help notifications/email — local candidate checkpoint

Task `t_10a7c9bf`, owner grant `1576383210823221392`, local-development exception
November 29, 2026 Australia/Brisbane. Branch `feat/help-notifications-email`,
worktree `/home/icefire4/apps/tdeck-help-notifications-dev`, base
`c6e1b68f8ed425525b09ad26f1b57a705a7ec26d`. Exact resulting commit is recorded in the
native human-review handoff; this document belongs to that commit.

## Implemented locally

- Protected Admin Config: existing group selector, one-time stable Admin default,
  recipient eligibility/issues, per-installation source labels, nominated sender,
  private Admin URL and server-generated installation identity; monotonic revisions.
- Private source/requester snapshots and transactional three-channel outbox for new
  Help requests. Submit-only/no-user-history and protected Admin triage preserved.
- Purpose-coded real MIME plus private `.eml` sink. Recipient snapshots bind user ID
  and address and recheck current membership/active/address. Routing changes hold
  old emails; no silent readdressing. Provider remains **not connected**.
- Typed authenticated event transport, source/route/header identity binding,
  TDeck-owned privileged durable notify-only relay, fixed upstream destinations,
  byte/process/framing limits and conservative uncertainty/no downstream replay.
  Installed Hermes runtime unchanged; no agent/cron/skill processing accepted.
- Canonical Config import/export bindings and private DB/sidecar/alias guards.
  Protected Admin auth restore invalidates routing before restore; settings editor
  serializes through success/failure. Private Help settings never generic Config data.
- Additive legacy migration: no fabricated provenance/new legacy emails; default
  sender holds existing source-less records without processing them.
- AGENTS, operator docs and README updated together. Original Help checkpoint stays
  preserved as prior-phase history, not the current notification-phase status.

## Actual verification

Evidence under ignored `test-results/help-notifications/`:

- **34 fresh focused Help tests passed**, 132.436s (`help-final.log`): API/storage,
  configuration/import boundaries, recipients, MIME sink, sender/relay, identity,
  duplicates/restart, migration, uncertainty and reviewer regressions.
- **70 selected security/frontend/Config regressions passed**, 333.407s
  (`security-regressions.log`). This earlier wider pass remains reused evidence for
  unchanged auth/impersonation/frontend/default-view boundaries, not a claimed new
  full-repository run. It overlaps the focused tests; do not add counts together.
- **15 fresh browser checks passed** in one final run across Chromium, Firefox,
  WebKit, mobile Chromium and mobile WebKit (`browser-final.log`, `browser-final/`).
  Config save/reload, stale tab preservation, 320px geometry, non-Admin denial,
  Help confirmation/lost-response dedup, literal hostile text and Admin triage.
  Final desktop Config and mobile Admin screenshots inspected. Existing shared
  header clipping/technical Advanced-field crowding is not a new Help redesign.
- **Actual installed Hermes receiver compatibility passed** over signed loopback
  HTTP with inert callbacks, including durable relay and cached-failure duplicate
  handling (`hermes-contract-final.log`). Not a real Discord/Telegram receipt.
- **Real MIME sink captured one marked synthetic email**, no provider/SMTP send
  (`mail-sink/*.eml`, `mail-sink/receipt.json`, `email_sent:false`). Sink state is
  `sink_captured`, not delivered; provider remains not connected.
- Sender/relay CLI help exercised. Git whitespace check clean. Added-line static
  scan found no os.system/shell=True/pickle/eval patterns; source reviewed separately.
- Owned isolated fixtures stopped via tracked process manager. No shared service
  was restarted or changed.

## Independent review and retained failed attempts

The first independent review found archive ID/path alias bypasses, a restore/settings
race, upstream cron/skills exclusion gaps, oversized sender IPC and address-only
recipient replacement. Desired-invariant regressions reproduced the concrete failures;
fixes now pass. A fresh broad review found no further concrete authorization/import/
private-data/recipient/agent boundary issues, but reproduced truncated HTTP framing
being accepted. A real truncated-Content-Length regression failed before the narrow
framing fix. Final independent narrow review passed after nine additional in-memory
HTTPResponse cases; no remaining concrete findings were returned.

Earlier failures remain honestly separate: first receiver-contract attempt used an
interpreter without aiohttp; the actual Hermes interpreter passed. One focused run
had a nonexistent mock target and then an invalid synthetic import manifest; corrected
fixture checks passed. Initial all-browser run had six WebKit dependency-launch failures
and nine passes; private inspected browser libraries/software Mesa allowed actual
WebKit execution, and the final full 15-browser run passed. RED/failure logs remain in
this evidence directory; they are not represented as successful runs.

## Boundaries and next owner action

**Local implementation only; awaiting human review.** No push, PR, merge, deployment,
production/equipment access, real messages, mailbox login/consent, live secrets/routes,
platform enablement or gateway restart. Original Help candidate and Dev preview remain
untouched. No existing owner pending request/outbox has been drained or relabelled.

After review, the parent may seek/execute separately scoped Dev publication and a
bounded clearly synthetic real-chat activation test. Active effective Hermes webhook
configuration was absent during read-only inspection. Provisioning may therefore need
platform enablement and a gateway interruption/restart: explain and obtain approval
before that operation. Approve private relay/source registry/TLS/supervision and exact
fixed destinations first; never use old pending owner records as test replay data.

Calvary IT mailbox/provider/access is deliberately external to this phase. Real email
provider implementation/send still needs verification and separate authorization.
No weekly/incident email, general composer/inbox access, autonomous actions or backlog
admission is included. Sunday production lock and all production release approvals
remain unchanged. Do not mark this card owner-accepted/done to free the queue.
