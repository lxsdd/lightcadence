# Explicit local Tuya 3.5 RGB candidate

The existing physical runtime can mix explicitly enrolled Chroma, Yeelight TCP
and Tuya LAN 3.5 profiles. This is a candidate, not hardware qualification.
The public MIT-licensed TinyTuya v1.21.0 library is used as a pinned dependency,
not vendored code. Its pinned source constructor, send retry control and
set_multiple_values fallback were reviewed. The crypto stack and dependencies
are pinned; full distribution/license/security qualification remains open.
No scans, cloud calls, automatic key extraction, writes to HA configuration,
or automatic device selection. Only the standard twelve-hex-digit HSV format
(H 0..360, S and V 0..1000), explicit colour mode and boolean power are supported.

Owner-local existing read-only device file: use transport tuya_v35, explicit
ha_registry_id, model, firmware, host (local IPv4), interval, lan_id (actual
Tuya device ID), optionally tcp_port (6668 by default), and a tuya object
with local_key (16 Latin-1 bytes), power_dp, mode_dp, colour_dp (distinct
integer IDs). These must come from verified device documentation/inspection,
never guessed. Protect the owner-local file, never commit it. No real IDs or
keys belong in examples or diagnostics. Model and firmware are configured
metadata, not freshly attested by the device. Authentication with the local
key and matching supported DPs is not a guarantee of physical identity.

All per-device blocking library operations run outside the asyncio render
loop and settle before ownership release, even on cancellation. Output uses
one persistent authenticated connection, one command batch, coalesced
quantized targets and no retries/reconnect after uncertainty. State readback
is a separate fresh transaction, not ACK or cache. Native HSV is saved
losslessly (including hue at zero saturation) in the existing recovery
journal. Manual RGB targets are quantized once before detaching; white/scene
mode and incomplete snapshots are refused. Never power on an already-off
device just to change hidden attributes. Actual device acceptance, datapoint
maps, colour/brightness calibration, physical timing, failure/recovery
and coexistence with external clients are still required.

## Additive local enrollment preflight

Before a separately approved integration, the existing `--check-config`
command accepts an optional `--baseline-device-file` pointing to the explicit
original device file. `LIGHTCADENCE_DEVICE_FILE` points to the independently
prepared candidate file. Both files stay owner-local. This is an optional
read-only comparison, never a new startup or installation path. It validates
both complete configurations with the original constructors, requires every
existing parsed binding (including identity, transport, endpoints, cadence,
capabilities and credentials) to remain identical, and permits only new
explicit Tuya bindings. Duplicate physical hosts and incomplete/invalid
profiles are refused by the existing constructors. The result adds counts
of unchanged and added devices only; no profile contents, identifiers or
secrets. The normal persistence/recovery review remains part of the existing
preflight. A valid configuration is not permission to install or operate it.
No device discovery, status request, state write, file write, lock creation,
restart or credentials acquisition. Original file and journal remain untouched.

Read-only admission review and explicit direct physical start now distinguish
unsupported colour mode, missing declared datapoints, invalid boolean power,
invalid native HSV and unavailable status. The existing diagnostic allowlist
and localized Teststudio messages are reused. The additional refusal reasons
never relax exact state capture, support other colour modes, send a command,
or imply optical/device acceptance. The actual native Tuya device still needs
an owner-approved configuration and bounded coexistence/restore qualification.


## Explicit inactive candidate preparation and acquisition-state fence

The existing engine CLI also accepts `--prepare-tuya-extension` with three
absolute paths: `--baseline-device-file` (current original),
`--tuya-profile-file` (one explicitly supplied, verified Tuya profile row or an array of such rows),
`--candidate-device-file` (new path in a protected local directory).
No HA configuration extraction, credentials discovery, network, engine start,
restart, existing file replacement or persistence journal operation. The same
startup parser and additive comparator validate the complete proposed file;
only after validation is a private 0600 file published with an atomic
no-overwrite link. Keep secret-containing inputs and output in private local
application storage, not a shared download folder or a repository. Use the
existing `--check-config --baseline-device-file` on that candidate before an
independently authorized installation. Reports contain only counts and
explicit inactive status, not identities, keys or endpoint details.

The existing Tuya transport acquisition already reads a fresh complete native
state on the persistent socket. Previously this second read was discarded.
It must now exactly match the earlier power and native HSV snapshot before
publishing a lease. A changed snapshot refuses the start, closes acquired
transports, and removes only the newly prepared recovery records via the
existing settled admission cleanup. No output, extra status round trip or
automatic retry. A scoped diagnostic identifies the selected participant.
This catches changes between the two native reads; it does not lock Tuya Local,
prove exclusive access during a show, or eliminate later external writers.
The already existing power-only path retains its separate comparison guard.
Actual local profile preparation, exclusive handover, hardware read/restore,
and optical calibration still require the appropriate owner-local scope.


## Shared native batch preparation

Use `--prepare-device-extension` with `--baseline-device-file`,
`--device-profiles-file` (nonempty JSON array of explicit verified native
profiles) and `--candidate-device-file`. Supported transports are
`chroma_v2`, `yeelight_tcp` and `tuya_v35`. The same startup parser and
additive identity fence validate all rows before publishing a private inactive
candidate. One invalid or conflicting row refuses the whole batch. The report
contains only counts by transport. The legacy Tuya-only path remains strict.

Use `--check-config --native-extension --baseline-device-file` for the
mixed native comparison. This does not discover credentials, activate a
configuration, restart a service, perform device I/O, provide HA service
output, implement a UI wizard or grant hardware qualification.


## Static native readback for practical single-light acceptance

A regular non-comparison static Tuya session now verifies each changed
positive RGB/brightness target with one separate native status transaction
on the existing authenticated persistent socket. The complete reported
power and HSV state must equal the quantized target. A matching SDK
acknowledgement alone is insufficient. A mismatch or failed transaction
closes the transport, fences further output without replay, and retains
the existing session and restoration journal. An explicit stop continues
to use the original independently verified restoration path.

No additional read is issued for an identical deduplicated target,
dynamic effects, comparison adjustments or zero-value output. The engine
exposes the last point-in-time result for the current session generation;
the panel distinguishes this from optical confirmation and does not
claim continuous physical state. This supports the already authorized
Tresen RGB/brightness acceptance but is not itself a hardware test or
proof of exclusive control against external Tuya clients. The synthetic
SDK regression covers matching readback, successful ACK without changed
state, no repeat/reconnect after uncertainty, journal retention and
restore, and unchanged dynamic status-read count.

The static verification path also covers explicit two-lamp reference calibration (not scene A/B or dynamic effects). Changed positive quantized targets are read once. An unchanged target in a new comparison generation carries its prior confirmed readback generation, with no extra status call, and is labelled as previously confirmed. The calibration UI gates anchor recording on this evidence for Tuya, while still requiring visual judgment. Failure leaves the existing recovery path intact. Actual Tresen acceptance remains separate.
