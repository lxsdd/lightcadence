# Yeelight quota maintenance — read-only evidence review

Normal-LAN command budget and firmware uptime are different problems. Preserve
the original per-connection 60/minute and device-wide 144/minute attempt ledger,
including reads and restore reserve. A correlated native quota rejection is a
real rejection, not proof of firmware overflow; a local budget denial is not a
device error. The process-local budget cannot account for every external client.

Research references (not a hardware certification):
- [Yeelight firmware timer discussion](https://forum.yeelight.com/t/topic/15756):
  hypothesized 32-bit millisecond rollover at 2^32 ms (~49.71 days).
- [Yeelight Quota Guard reference](https://github.com/Nebur692/ha-yeelight-quota-guard/tree/d85e04b1a110175ec62aaa81a5eddea9082ab07d):
  developer-reported miIO recovery, 45-day preventive threshold. No code copied.
  This does not independently prove Color4 lockup cause or safe reboot behavior.

The existing authenticated physical engine command path accepts
`quota_maintenance_review` with `instance_id` and `samples` keyed by enrolled
Yeelight device identity. A sample contains only `ha_registry_id`, `model`,
`firmware`, `uptime_seconds` (nonnegative integer, explicitly converted by the
caller) and `observed_at` (Unix seconds, integer). Missing observations remain
unknown; a mismatched binding, invalid value or future timestamp rejects the
request. The 15-minute freshness policy is a software review choice, not a
device timing specification. Other firmware/model combinations remain
unestablished, not exempt. Samples are caller-reported, not direct authenticated
miIO observations; a low or wrapped counter does not prove a healthy device.
The review does not cache or persist samples and does not send any command.

The risk-profile review marks reported Color4 2.1.7_0039 uptime at 45 days as due,
and at/above the hypothesized rollover as a separate risk status. It reports
existing native rejection counts/hold and current local lease/reservation
conflicts without diagnosing firmware lockup. Active show or pending local
operation, unresolved/unavailable recovery, unverified external coordination,
unverified device uptime and missing restart authorization are blockers.
The response always has automatic restart disabled and reboot authorization
false. No miIO/token transport, HA schedule, external coordination proof or
restart action is implemented by this review. A review is not an execution
ticket.

Next distinct gates: authorized diagnostic-only identity-bound miIO uptime
provider and counter semantics; durable evidence across engine restart; a
single HA-owned maintenance authority coordinating with the existing device
leases and external writers; explicit owner-approved one-device maintenance
trial with acknowledged reboot, independently verified uptime and unchanged
power/color behavior, and post-restart LAN check. No blind retries, no
automatic power-on, no maintenance during a show, no cloud dependency or
parallel transport writers. Live device and installation acceptance are separate.

## Native HA cache integration (no additional device traffic)

The reviewed Quota Guard 1.2.0 already obtains miIO.info.life, DID, model,
firmware and original checked time. Its default repair and prevention are both
true; require both false, no restart in progress and all four original polling
semaphore slots idle before reading its mutable cache. Version/internal shape
changes fail closed. No provider installation, forced refresh or token read.
Core native Yeelight registry/config-entry identity must agree with the
provider row. Engine independently matches numeric miIO DID to LAN ID. Neither
IP nor friendly name is identity. No DID, address or token in review responses.
The original observation time is preserved; no fresh timestamp on cache read.
No guarantee of authenticated current device state, hardware acceptance or
installed provider SHA. Missing, stale, mismatched and unavailable stay unknown.

The administrator WebSocket lightcadence/quota_maintenance and response-only HA
action lightcadence.review_quota_maintenance share the instance-fenced report.
The existing responsive panel exposes a read-only review and rejects stale
engine responses. The provider owns monitoring and persistence; reading an
unchanged provider cache after engine restart does not invent a fresh observation.
No automatic HA schedule or restart is installed. No independent new storage
or parallel miIO driver. The existing external provider and real HA/Loft hardware
remain unqualified. An enforceable common maintenance lease (including the
external guard and native HA writers) and owner-approved controlled restart
trial remain prerequisites to preventive automatic restart.

## Durable local maintenance exclusion (reservation only)

The existing RecoveryJournal owns one maintenance reservation at a time.
The native admin physical commands maintenance_hold (device_id) and
maintenance_cancel_unused (device_id, record_id, no_restart_attempted=true)
are instance-fenced. No automatic reservation or restart is scheduled. Hold
admission requires an enrolled Yeelight state port with durable journal,
no active or pending local show/manual/recovery operation and no unresolved
recovery. Acquisition does not detach a running show. The existing physical
admission checks block new show/calibration/manual/recovery access to the
reserved device before network I/O. Unrelated devices remain usable after
acquisition. Changed or removed binding blocks new admissions globally
until the original binding is reconciled. The same lock, atomic replace and
fsync protect both state recovery and maintenance. An active hold uses schema
v2 in the existing journal file so old readers fail closed; an explicitly
cancelled unused hold returns to v1. Read-only preflight reports reservation
counts without changing the journal. No timeout or engine restart clears it.

Cancellation requires the exact record and explicit assertion that no
restart/external maintenance was attempted. It is not proof of device state
or successful reboot. Do not use this as authorization to run an external
reboot. No dispatch route exists. Future dispatch must durably transition away
from reserved_no_dispatch before any possible external I/O; this cancellation
cannot clear such a phase. Native HA light services, external Guard restart
buttons, and OEM apps do not yet honor this exclusion. The reviewed Guard also
treats missing life as zero in its restart check; never accept that as verified
recovery. A cooperating exclusive external writer, fresh identity-bound uptime,
confirmed power/colour and budgeted LAN readback remain necessary before
automatic preventive maintenance.

## Internal preventive execution transaction (not enabled in HA or deployment)

The original physical session manager now has an internal executor and a
read-only reconciliation path. The injected authority must provide an actual
exclusive writer context and fresh authenticated raw miIO observations. No
such production provider is wired and no HTTP/WS reboot operation exists.
The executor requires matching Color4 2.1.7_0039, positive due uptime below
rollover, off state in both native LAN and miIO, fresh observations, an
explicit timezone-aware 03:00–05:00 window and no other active local operation
at dispatch. It persists dispatch_uncertain and the original complete native
state before one possible restart. History shares the recovery lock and
atomic journal (v3); it blocks repeat attempts within six hours, including
across restart. Older engines reject v3 even after a verified attempt; any
future downgrade with such history needs explicit offline reconciliation.

Lost reply, cancellation or disagreement retain the hold. Reconciliation
cannot dispatch again. Only fresh positive raw uptime with a boot epoch at
or after the recorded dispatch and an independent identical LAN state can
clear the hold, after successful exit from the exclusive writer context.
No automatic power/colour restoration or retry is attempted. These timing
thresholds are conservative software policies, not hardware proof. The
current external Guard cache is not the execution authority; the adapter
also rejects its manual restart lock and observations superseded by a
restart. An actual cooperating HA-owned executor, hardware and security
qualification and owner approval remain necessary before activation.

## Automatic native HA diagnostic fleet planning (no dispatch)

The existing read-only report now contains a diagnostic fleet plan: only a
fresh DID-matched provider sample can enter the reported preventive order;
higher reported uptime is reviewed first, with a stable tie break. Samples
already at/above rollover are a separate attention category, not automatic
repair candidates. Unknown/stale/unmatched evidence is not healthy. A
conditional remaining-time estimate assumes continuous uptime and does not
establish future device state. Local HA timezone determines the advisory
03–05 window. Cached power, loaded native HA entry, active journal holds and
recent/unresolved attempts add explicit blockers; none establishes a common
writer lock. Provider-reported immunity is only advisory. Every plan has
restart disabled and is never an execution ticket.

A native HA lifecycle monitor coalesces changes to existing Guard entities;
a fifteen-minute HA-only review catches unchanged observations and late
provider loads. It never adds provider coordinator listeners, forces a
refresh, reads tokens or issues device commands. Without a loaded provider
it makes no scheduled engine review. The only review traffic is authenticated
loopback engine access; manual review uses the same serialized coordinator.
Meaningful changes emit lightcadence_quota_maintenance_reviewed with counts
and window status (no credentials or device endpoints). The panel shows
cached review age/order and refuses to treat an old engine/provider or stale
snapshot as current. Unload removes timers/listeners and cancels pending
background review. This is automatic diagnosis/planning, not autonomous
maintenance. Native HA, OEM and original Guard restart routes remain
unfenced; a production cooperating execution authority is still required.

## Private backend authority bridge and strict miIO response extension

The original physical maintenance transaction can now use a separately
injected backend authority over the existing authenticated loopback listener.
A second distinct secret and exact engine instance/record/device are
required; a normal HA panel credential is insufficient. The optional route
is not registered by normal deployment or simulation, and there is no HA
service, config option or scheduler that activates it. One connection serves
one transaction, with strict message order, bound identity, bounded message
size and deadlines. The backend context must establish actual exclusive
ownership before acknowledging acquire, and exit it successfully before
acknowledging release. Lost transport, malformed responses, failure to
release or a lost restart acknowledgement never permit automatic replay.
Reconcile is read-only and cannot dispatch. The existing journal remains
authoritative. The bridge does not prove that the backend owns the lamp.

The reviewed external Guard d85e04b1a110175ec62aaa81a5eddea9082ab07d
MiioDevice._read checks decrypted JSON request ID but does not check the
response header length, header DID or keyed MD5 checksum. An original-code
extension validates these plus strict UTF-8/JSON, duplicate keys and integer
request ID, and confines the inherited send path to single-attempt info,
power read and reboot. No provider code copied, imported or installed; actual
version/licensing and transport/hardware acceptance remain separate. Raw
observations bind model, firmware, DID, power and actual integer life; no
missing-life-to-zero conversion and no power writes. The backend still needs
a real exclusive owner context and a protected credential source.

HA core 2026.11.2 Yeelight device.py schedules delayed forced updates and
light.py schedules power checks. __init__.py schedules listener stop as a
separate task on unload. Therefore merely observing NOT_LOADED or unloading
a config entry does not establish that all native LAN writers have drained.
Do not monkeypatch Core or intercept broad HA services, disable registry
entities, or treat an owner's boolean as proof of exclusivity. Production
activation requires separately approved and tested per-device writer
isolation with unchanged registry/Matter identities; OEM clients remain
outside the local lease. No actual device activity is enabled by this block.


## Architecture review and corrections — 8 December 2026

Baseline: `0e635747a8cbc605a15dbf54388865209a861d6f`; exact engine-core
run 47942028920 completed successfully, including original HA runtime;
zero artifacts. This is a targeted end-to-end maintenance-path review,
not a complete product/independent second-lane review.

| Finding / original path | Severity | Reproduction / correction |
| --- | --- | --- |
| engine quota_maintenance._verify | High | A boot with uptime >180 s could never be reconciled, even with an unchanged original state after a longer HA outage. Bound the observed boot epoch to the persisted dispatch plus 180 s instead of the age of the boot; reject a later unrelated boot and skip LAN read when evidence cannot match. A compatible boot epoch is not proof of causation. |
| HA maintenance_authority.run_authority | High | A second read before dispatch, or a release followed by a verified result without all phases, could be accepted. Enforce phase ordering and all mandatory messages; bind verified to the completed execute/reconcile path. |
| HA maintenance_authority.RawMiioChannel.restart | High | Direct use without a fresh due/off raw observation could dispatch. Require the exact supported model/FW, fresh bound observation and due/off before the one attempt. |
| HA quota_monitor.review | Medium | A failed manual refresh could leave the older cached positive plan visible until timeout. Invalidate the report/source on failure through the same review path. |
| External Guard coordinator and HA native writer | High / OPEN | Guard 1.2.0 uses an asyncio Lock for restart and four semaphore slots for polling; actual guarded context now acquires both without waiting, refuses busy/replaced provider and competing queued restart on release. This is not a native Yeelight fence. |

The GuardAuthority composes its real reviewed lock primitives with a separate
native per-device context and scoped RawMiioChannel factory. It is not
registered or activated in normal deployment; synthetic tests exercise
acquire/exit, busy refusal, pending foreign restart and replacement without
reading credentials or issuing device I/O. Original Guard license at pinned
SHA is MIT; no copied provider implementation. The lock protects only the
reviewed coordinator instance; native HA and OEM writers are outside it.
A queued foreign restart is not cancelled by LightCadence, and cannot be
silently treated as an uncontested handback. Actual protected provider and
native writer fence remain OPEN. The native HA 2026.11.2 source lacks a
supported per-device drain/lease hook in its reviewed unload/update path.
No Core monkeypatch, registry migration, network privilege, host firewall
or new daemon is introduced. A production fence needs a separately approved
solution and real scoped acceptance. Performance NOT_MEASURED: no comparable
physical devices or host traffic in CI; the negative boot cases assert
absence of the independent LAN read rather than a latency improvement.


## Independent review correction and donor exchange — 8 December 2026

Baseline 88fb25ae2bafd9062ac6b2df10d79421a8e654b0, exact CI
47943116245 all steps passed, zero artifacts. Independent SH-QA-01 /
LC-QUOTA-FRESHNESS-01 identified original observation expiry being extended
by review age. The HA adapter now carries the actual original observation
timestamp into the plan; a synchronous projection of the retained report
recomputes counts/order, degrades expired power/immunity/rollover evidence
to unknown and never extrapolates a new threshold crossing. No extra
device or provider polling, no execution tickets, no changes to native
or Guard writer fences. Manual UI evidence is explicitly historical,
never a second current fleet plan. Window/blocker labels reflect review
time rather than asserting a current maintenance window. Native tests
cover 899+1/899+2, 900+1, 0+900, mixed fresh/expired observations, clock
reversal and an observation expiring during the loopback roundtrip.
Browser tests exercise a stale or unavailable backend on the same instance.

Independent AGENT donor 5dd27c038f0cdba94ac66273d02eb2820b6cc862, exact
receiving CI 47947685649, job 147077321836 all steps passed, zero artifacts.
Only its independently improved deployment/test_source_archive.py is
imported: the negative wrong-tree case uses a real protected parent and
requires the actual Git tree mismatch rather than any earlier ValueError.
Other donor paths are already shared with CHAT; no duplicate implementation.
Receiving CI is separate. This is a targeted correction, not overall DoD.
Performance NOT_MEASURED: no comparable device/host traffic in CI; tests
assert no additional collector call when cached samples expire.
Production native HA per-device exclusion, actual protected provider
and hardware qualification remain open.
