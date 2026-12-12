# Communication architecture contract

Normative extension to the existing LightCadence engine and product architecture.
Applies to calibration, scenes, timeline, effects and audio-reactive shows; no
second scheduler, state authority, transport writer or management layer.

| Principle | Required behavior |
| --- | --- |
| Event-driven first | Prefer native notifications and subscribed state deltas. Bounded reads only for initialization, reconciliation or protocols without reliable notifications; no per-frame polling. |
| Filter early | Filter at the earliest supported kernel/socket/protocol boundary, then validate identity, generation and schema before dispatch. No extra capture privileges merely for diagnostics. |
| Connection reuse | Reuse an authorized connection/session while valid; protocol quotas and exclusive HA coordination take precedence. No reconnect to evade limits. |
| Single source of truth | SessionManager owns leases, generation and render intent; existing state port owns confirmed device observations. Submission is not confirmation. Unknown stays unknown. |
| Latest value wins | Replace only pending continuous values for the same physical device and lease. Never replace an in-flight transaction or discrete command. |
| Deduplication | Preserve request-ID/revision guards. Suppress equivalent continuous outputs only where native quantization, validity and protocol semantics permit; never suppress required keepalive, renewal, stop or restore. |
| Backpressure | One pending frame and one in-flight operation per device; measured profile cadence, bounded protocol timeouts and no catch-up bursts. A slow device cannot block unrelated devices. |
| Fail-safe | Invalidate old generations at stop/seek/handover; retain lease when cleanup or restore is uncertain. No stale replay after failure; reconnect only if the existing adapter policy permits. |
| Observability | Measure monotonic submission duration, successive latency difference, queue age, depth, discards and communication errors; distinguish transport submission from independently confirmed state and physical light. |
| Least privilege | Existing authenticated local paths only; no new privileges, credentials, raw captures or external listeners. Synthetic tests use no real devices. |

## Protocol-specific obligations

* Yeelight normal TCP: existing exclusive output lease, command quota and persistent
  transport while valid; do not reconnect on uncertain commands or quota errors.
  State transactions remain separate bounded operations only as required by the
  established HA ownership/coordination contract.
* Chroma UDP: preserve handshake/token acquisition, renewal, endpoint and reply
  correlation; do not deduplicate or split these exchanges. UDP send is unverified.
* Tuya: retain the existing authenticated persistent transport and complete
  multi-DPS command sequences under the device lock. No automatic reconnect
  after uncertain writes. No cloud fallback.
* BLE/other HA integrations: use supported native event/notification and existing
  state/transport interfaces after provenance and qualification; no parallel
  implementation, unqualified event claims, or blanket polling removal.
* Across adapters, serialize ordered multi-part transactions as an indivisible
  output operation. Never coalesce stop/restore, authentication, session control,
  or partial sequences. A fresh target after a permitted reconnect is not replay.

## Evidence and diagnostics

The existing SessionManager mailbox records overwritten and invalidated frames
per active lease (reset on release); OutputCoordinator records process-lifetime
counters for configured devices, queue depth (0/1), in-flight worker (0/1),
successful submission duration/max, absolute difference from the previous
successful submission duration (not optical jitter), queue age at submission,
prepare/send errors, unconfirmed stop and cleanup failures. No unbounded sample
history. The authenticated physical-candidate state response exposes these
metrics separately from transport status. No automatic per-frame HA recorder
events. Failed preparation discards pending values from the same generation;
a subsequent frame is required before sending again. This does not authorize
automatic reconnect of TCP or Tuya.

Regression gates: original mailbox pressure, stop invalidation, failed
preparation/recovery with fresh frame, transport error and latency accounting;
retain original lease, unknown-state, protocol/sequence and stop tests.
Future adapter-specific qualification must measure p50/p95/p99, loss, native
feedback, reconnect and actual optical timing against a comparable baseline.
No hardware or deployment acceptance is implied by synthetic or loopback tests.


Native TCP and Tuya duplicate suppression reports a distinct
deduplicated_unverified outcome through the original profiled adapter;
deduplicated frames increment a separate counter and are not measured as
transport submissions or latency samples. The Chroma UDP path remains
unchanged; no unsupported delivery guarantee or suppression policy is inferred.


Transport diagnostics now include nearest-rank p50/p95/p99 for submission
latency, queue age at submission, and absolute consecutive submission latency
variation. Each configured device retains only the latest 256 successful
submission samples, process-local. Empty distributions are null; the initial
jitter sample is absent. Native duplicates, blocked frames and errors are not
samples. Lifetime counts and maximum remain distinct from the recent window.
The authenticated panel renders a read-only collapsed diagnostics section using
the existing state response, with no additional polling or device I/O. These
statistics are transport timings, not optical performance or loss estimates.


## Shared local normal-TCP command budget

Every Yeelight binding shares one process-local rolling 60-second ledger across
its state authority (including Chroma state reads/restore) and normal TCP
streaming connection. Native cap 144 device-wide and the existing 60-message
streaming connection limit are independent. Each state transaction reserves
its maximum command count before discovery; actual native attempts, including
failed/uncertain writes, consume capacity; unused reservation is released.
Normal streaming leaves five commands of headroom (fresh snapshot, up to three
restore transaction commands, independent readback). Admission checks capacity
for snapshot and restore, plus one-shot OFF work if selected; manual admission
checks five slots before detaching. State transactions can still exhaust the
budget; an unconfirmed restore retains the existing lease/recovery behavior.
No automatic retries, reconnects or quota evasion. Local reserve denial is not
a wire failure. The optional owner-local Yeelight binding field
`external_reserve_per_minute` is an integer 0..139 (default 0, not a measured HA
reserve). This subtracts explicit capacity from the native cap; it is not
measurement or coordination of external HA clients. The panel exposes usage,
headroom and denials using its existing state snapshot, without device polls.
The rolling history is process-local and lost on restart; firmware quota
windows and other writers are not known. No claim of actual device-wide
compliance, external traffic reservation or optical acceptance.


A correlated native `-1 / client quota exceeded` rejection is now counted
separately from local reservation denials and other errors. For 60 seconds
after the latest observed rejection, new show and manual admissions are
blocked before device I/O; no timer starts or retries a command. Explicit
stop/restore and recovery retain their existing reserved transaction path
and may still fail if the device rejects them. The diagnostic fields
`native_quota_rejections`, `admission_hold_seconds` and
`admission_rejected` are process-local, not a device-wide or persistent
firmware lockup diagnosis. An uncorrelated reply or unrelated -1 error
does not establish native quota exhaustion. The UDP RGB path remains
independent of the normal streaming quota, but its TCP state admission and
restore are not assumed exempt. No automatic reboot or fallback.


## Terminal transport fence and actual submission cadence — 8 December 2026

Baseline `44a57d572c1f7628c4be524fb3759bd99fe2be49` exact
engine-core run 48034379077 completed successfully, including native HA.
Review findings in output.py: _send set next_due before potentially slow
preparation; subsequent frame could run before a full profiled interval
after actual submission. A closed native transport also continued to
schedule failed workers each render tick. Corrections use the existing
coordinator and original Chroma, Yeelight TCP and Tuya adapter states:
pace from submission start, and latch terminal failure to the acquired
owner until successful stop or explicit handover. Never reopen on render
or generation changes. Temporary quota/capacity refusal is not terminal.
Other devices remain independent. Stop/restore and journal semantics
unchanged. A visible diagnostic distinguishes terminal fence from a
transient error. No UDP deduplication (unconfirmed delivery) or new driver.
Tests exercise slow preparation, 15-device synthetic fleet, 100 further
ticks after terminal failure, explicit new ownership and original UDP
late-renewal failure. Deterministic work-count acceptance: two preparation
calls for the failing device (initial successful call, first failure),
zero subsequent attempts; unaffected peers continue 102 frames. No
hardware timing improvement claimed (NOT_MEASURED). Independent second
review, real optical/HA handover qualification and native external writer
fence remain open. No production activation or device writes.


## Recovery binding fence and no-op restore — 8 December 2026

Baseline 2a36762c21955fd9f753614054a3e50c6d576f82, exact engine-core
48035055737 all steps passed, zero artifacts. Review of original
enrollment.py ProfiledChroma.apply_stop / PhysicalSessions._check_recovery,
recovery.py, runtime.py, panel.ts and original regression callers.
High: an orphaned recovery record for an old registry key did not block
new admission under a different key. It may still refer to the same lamp.
New starts, manual admission and direct journal add fail closed across
enrolled devices while any recorded binding is unmatched. Explicit
recovery of an otherwise valid matched record remains possible; no
unmatched record may be silently removed or reassigned. The UI shows the
global admission block, and saved-scene/maintenance reviews report it.
Medium: restore of an already identical, freshly observed full state
made an unnecessary native write transaction and readback. The original
identity/supported-state/safety checks remain; skip only if exact state
already matches. After lost ACK a new explicit stop reads first; if the
state differs it follows the original write and independent readback.
No automatic retry. Journal cleanup only after confirmed completion.
No new transport, registry write or behavior change for external HA clients.

Original synthetic journal/UDP, TCP loopback and browser regressions
cover re-enrollment before I/O, explicit original-binding reconciliation,
already matching restore, lost ACK and retained lease. Deterministic
same-state TCP count: baseline 3 reads/3 transactions (initial observation,
write transaction's internal state read, final readback); candidate 1
read/1 transaction, no state writes in either case. This is a source-derived
count with a new original-loopback assertion; physical latency/optics
NOT_MEASURED. Independent second review and hardware acceptance OPEN.
Production external HA writer exclusion and actual preventive restart
authority still not enabled. Existing qualified install candidate preserved.


### Exact CI repair

Run 48036427535 at c1fa3804e728658e9d51e858ce7f1b069e8abcdc:
frontend, browser, preview/hardware packaging, NAS archive, container and
compile passed; engine ran 209 tests, four failures and one error, all in
test_calibration.py. The independent synthetic authority returned ORIGINAL
for a missing map key and the recording frame adapter did not change it.
Previous restore wrote ORIGINAL into the map even when already equal.
The new no-op path correctly did not populate it, so the five tests no
longer exercised their intended changed-state restoration. Repair the
fixtures by explicitly simulating a changed native observation before
STOP and asserting exactly the original restoration write per owned lamp.
The detached comparison lamp remains in its changed state. The original
real HA switch regression likewise explicitly models the changed native
state before stop after scene deletion, retaining its exact write count.
No production logic, test exclusions, or CI gates changed in this repair.
The new no-op/uncertain-ACK and orphaned-binding regressions remain intact.
Actual receiving CI required; no physical latency or hardware claim.

## Hot-path ownership checks and unchanged diagnostic snapshots

The qualified baseline fd5344a71e30aea27249a417409fb16196859db9 (push
48106661674, 222 engine and 28 browser tests, zero artifacts) built a full
session snapshot per eligible device in pump and multiple times per send.
For a steady successful synthetic three-tick fleet, the source-derived
baseline is 12N full snapshots (4N per tick); the candidate asserts zero
in the original pump/send path for 15/32/64/128 virtual participants.
The manager exposes only the current running owner/generation, rechecked
after asynchronous preparation and before consuming the latest frame;
actual frame validation and stop/recovery locks are unchanged. Public
session serialization is unchanged; stop still obtains complete snapshots.
The terminal fence and preparation-without-frame behavior are retained.
No transport rate, renewal schedule, quotas or physical limits are changed.

Percentiles from the existing 256-sample window are cached only until the
next successful submission. Lifetime counters and mailbox observations
remain current; returned mappings cannot mutate the cache. An instrumented
regression expects 3 sorts rather than 63 for the first + 20 unchanged-window
snapshots, and 3 more after a new successful submission. These are exact
synthetic work counts, not measured CPU, physical throughput or optical
latency. CI and independent second review pending; hardware acceptance
OPEN. LC-QUOTA-FRESHNESS-01 remains covered by the existing original HA
899+1/899+2 test and live plan projection; no duplicate implementation.

## Rolling local TCP capacity deferral

Baseline 607d35367828221537f73368efef4f4c0b3949a5, exact CI
48107970749 all 16 steps passed, 225 engine and 28 browser tests, zero artifacts.
The normal TCP adapter previously raised a generic error on every eligible
frame while its known rolling command window was full. A typed local-only
refusal now carries the earliest expiry of committed attempts, not of
unresolved reservations. The existing output coordinator defers further
worker creation until that monotonic deadline. It consumes the refused frame,
keeps only the latest mailbox, and checks original limits again when capacity
becomes possible. No scheduled retry, reconnect, quota evasion, changed
native limits or extra wire request. Unknown reservation contention, actual
peer rejection, uncertain I/O and terminal transport failure keep their
existing paths. Explicit stop/restore is independent of the deferral.
The diagnostics separate local capacity wait from wire errors. Original
loopback tests exercise both aggregate and per-connection windows, 59
eligible ticks with no capacity, a fresh frame at expiry, same connection and
explicit release. Expected one local deferral instead of 59 failed send
attempts in this fixture; 0 wire attempts in both versions during the wait.
No device-wide or firmware lockup diagnosis; physical performance
NOT_MEASURED. Independent second review and hardware acceptance OPEN.

## Independent Chroma maintenance deadline

Baseline 53edbb98175d0de49ad847ccc67a68c1014fcd9c, exact CI
48109646624 (16/16, 227 engine tests, 28 browser tests, zero artifacts).
Previously the coordinator gated Chroma renewal by the frame interval;
a slower configured cadence could exceed the conservative session window.
The original transport now exposes its existing renewal deadline as a
read-only scheduling hint, including through the enrolled wrapper. The
same coordinator worker may maintain a running owned session when color
output is not yet due or no frame is queued. Maintenance cannot advance
the color cadence or submit a frame early. The actual send still checks
generation, mailbox and safety. Stop/handover drain the same worker;
expiry and failed renewal remain terminal without reconnect or replay.
No independent daemon, new wire protocol, changed expiry, or quota
policy. Loopback regressions cover 20-second color cadence, 8-second
renewal boundaries, empty mailbox, retained newest frame, stop and
confirmed restoration through the enrolled path. Synthetic timing only;
actual firmware behavior, optical timing and hardware acceptance OPEN.

## All-participant admission fence and multi-peer Chroma regression

Baseline 1611d44bdea60192affca48eb1ccb7424099eb0e, exact CI
48113031702 all 16 steps passed, 229 engine and 28 browser tests, zero artifacts.
After concurrent acquisitions settle, the existing explicit terminal hooks
receive a final synchronous check before publishing a session. A successful
individual acquisition is not proof of readiness at group publication. If any
member is terminal, existing rollback closes all acquisitions and clears the
unused original-state journal. No extra network probe, automatic reacquisition
or partial start. Power-only members have no acquired transport and are excluded.
Native loopback regressions cover staggered acquisition expiry and explicit
retry, and 15 independent localhost UDP sockets with a single renewal refusal,
14 surviving newest-frame outputs, all 15 synthetic state restores and journal
cleanup. Expected counts: 1 submitted frame on failed member, 3 on each healthy
member. Actual CI pending. No real lamp, optical or network-loss measurement;
performance NOT_MEASURED. Independent second review and hardware acceptance OPEN.


## General HA output: reported-state contract (not an active adapter)

The HA-side pure contract preserves explicitly declared on/off, brightness,
white, Kelvin, HS, XY, RGB, RGBW and RGBWW modes without converting away
native HA-visible channels. It validates ranges and exact reported-state
comparison and prepares a single-entity restore service intent, without
dispatch. Active effects, unsupported or incomplete states are refused.
An off dimmer or colour light is not safe to restore merely by restoring
power: hidden last-on settings may have changed. Such states remain blocked
until an explicit safe policy/authority exists; an on/off-only light can be
represented while off. These are HA-reported snapshots, not fresh physical
readback, command acknowledgements or hardware acceptance. The existing
device catalog explains the diagnostic for unconfigured general HA lights.
The cooperating runtime bridge, exclusive ownership, event freshness,
external-writer detection, durable restore integration and real service
dispatch remain separate unimplemented work. No alternate writer, polling,
service calls, new listener or credentials are introduced by this block.


## General HA output: cooperating service authority

The HA-side service executor accepts only an explicit single-light registry
binding and an injected synchronous lease authority. It checks the registry
identity, enabled/visible state, absence of shared light entities, expected
reported snapshot and declared mode before invoking exactly one native HA
light service. A unique service context and scoped state-change subscription
distinguish matching reported convergence from service acknowledgement.
External context changes, missing events, timeout and service failure remain
unconfirmed; no retry or fallback is dispatched. Cancellation settles the
in-flight service before the reservation is released. Identical reported
targets produce no command. Tests exercise actual HA service dispatch and
events against an isolated synthetic LightEntity registered with HA's native
light component. The regular light service is neither replaced nor removed.

This executor is not registered at startup, exposed as a new API or connected
to the engine transport yet. It requires the existing engine to supply a real
lease authority and preserve ownership/recovery on uncertain completion.
Matching HA state is not native physical confirmation; external HA writers
are not locked and some integrations do not preserve service contexts.


## General HA output: first shared-engine dimmer session

A narrow explicitly injected HA-reported dimmer profile now participates in
the original PhysicalSessions manager, reservations, output worker, cadence
and durable recovery journal. Only already-on, positive static white
brightness with RESTORE is admitted; unsupported modes, manual handover,
detach and recovery commands remain refused. No fake LAN endpoint or
separate scheduler is used. A second snapshot fences admission; frame and
restore results require the existing HA service authority's correlated
reported convergence. Uncertainty retains the lease and durable journal
without blind replay. A native HA regression composes the actual synthetic
light service, authority and original engine in one process, verifies
admission, dispatch, conflicting ownership, stop/restore and uncertain stop.

This is an injected in-process composition, not the deployed two-process
bridge or automatic enrollment. It does not expose a new API or change the
startup parser, native transports or existing owner configuration. General
HA colour modes, off-state fidelity, explicit recovery reconciliation,
runtime bridge, UI activation and physical acceptance remain open.


## General HA output: explicit loopback channel

The existing authenticated engine HTTP server may now be composed explicitly
with an HAChannel and a distinct local channel token. Normal startup only
registers the route when the explicit additive HA profile and token files are
configured. The HA peer initiates a single WebSocket to the
existing loopback listener; it must declare the exact prebound registry
identities and their exact registry binding digests, and can neither select arbitrary HA service targets nor submit
engine commands through that channel. The worker accepts only monotonic
request IDs and the narrow brightness read/apply contract. The original
PhysicalSessions reservation/owner is checked before and after each request.
Only one operation is outstanding, with a bounded response window and no
replay or automatic reconnect on peer loss; an unconfirmed restore retains the original
lease and recovery journal. No public listener or production credentials are
introduced.

PhysicalRuntime can now be explicitly composed with these dimmer profiles;
native RGB/CT calibration and scene projection are deliberately not asserted
for them. The real HA test uses the same server and actual loopback WebSocket
with synthetic binding and disposable journal. This is a network-boundary
regression in the existing isolated test container, not yet separate-process
deployment or practical hardware acceptance. Startup configuration, HA
entry lifecycle connection and owner-facing enrollment remain open.


## General HA output: additive regular engine startup

The normal CLI and read-only configuration check accept the paired optional
local HA profile file and distinct local channel-token file only in
physical-candidate mode. A separate profile document has schema version 1,
explicit owner-hardware-test flag and a nonempty devices array with registry
identity, transport `ha_reported_dimmer`, exact SHA-256 HA binding digest
and minimum one-second interval. The digest covers the versioned registry
identity, entity, HA device, platform, unique identity and brightness mode;
the HA worker checks the exact digest during handshake. A changed identity
does not silently inherit a previous recovery binding.

The existing LAN profile file and all original recovery keys are preserved.
Duplicate identities across native and HA routes are refused before startup.
Preflight performs no device I/O, creates no journal and returns counts only;
a matching digest does not establish hardware acceptance. The native test
uses the actual regular startup factory and a disposable mixed native/HA
configuration, refuses a mismatched peer, and exercises the original session
and recovery path. This block does not enable automatic connection from HA's
config-entry lifecycle, UI enrollment, other HA light modes or installation
on an owner's system. Those remain explicit separate implementation and
acceptance tasks.


## General HA output: optional native HA entry connection

The existing physical HA entry starts its configured dimmer channel after
normal platform setup and disposes it on unload or failed setup. It resolves
only explicit enrolled dimmer registry IDs, requires an unambiguous single
HA device and the declared brightness mode, and proves the exact configured
binding digest in the handshake. The existing OptionsFlow can enable/disable
the channel with its separate private token; an unchanged stored token is
not echoed into the form. Failure to connect does not disable existing
native LAN routes. The device overview distinguishes a configured HA dimmer
from a connected one and an uncertain, retired channel.

There is no automatic reconnect or replay. A normal idle close with no
pending request, HA owner/reservation or recovery record permits another
explicit entry setup (for example after editing scene switches). A lost
connection while an HA session or uncertain operation is outstanding retires
the channel for this engine instance. The worker drains an already running
service before disposing of the connection. Native regression uses the
actual configured server, local HA entry connection helper and native
synthetic LightEntity; checks missing/wrong token, idle re-setup, mixed
enrollment and active loss. This does not auto-enroll new lights or qualify
physical hardware, and does not change any installed owner configuration.


## Owner workflow: device batch preparation and single-light test

The primary device overview can select multiple eligible, not-yet-enrolled
HA brightness-only lights. The administrator-only preparation command
re-reads the current engine instance and exact registry bindings; it refuses
duplicates, changed identities and an existing HA extension. The result is
an inactive private profile document, with explicit counts and no service
calls or active configuration changes. Saving the candidate is optional and
does not authorize installation. The same registry binding validator is
used for connection and preparation. An existing extension is never
implicitly replaced.

Already enrolled and available lights can explicitly prepare a single-light
static test in the existing effect editor, choosing RESTORE by default and
30 percent brightness. Preparation does not start output, change saved
scenes or create a separate writer. The existing editor start/stop paths
retain their admission and recovery checks. Unsaved editor selection is
explicitly replaced. Native hardware and visual acceptance remain separate.
