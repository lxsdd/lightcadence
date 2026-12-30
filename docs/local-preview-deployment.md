# Owner-local preview preparation and offline HA code switch

This is a development tool, not a release, installation candidate, or hardware
qualification. It prepares an explicitly selected full Git commit locally.
No packages/images are published and no service is started by the tool.

## Prepare and verify

On a separate build workspace with Python 3.12+, Git, Node/npm and Docker
Compose v2 available, after owner approval for the local build:

```sh
python3 deployment/prepare_preview.py prepare --repo . --sha FULL_COMMIT_SHA --destination /absolute/local/staging/new-build
python3 deployment/prepare_preview.py verify /absolute/local/staging/new-build
```

The destination must not exist and must be outside the checkout. The tool
builds the original Lit panel from a Git archive of exactly that commit,
not local uncommitted files. The sealed directory contains only the engine,
HA integration including its built panel, preview Compose and optional
library overlay, Dockerfile, Docker ignore file and generated frontend lock.
The SHA-256 manifest covers the actual prepared bytes, identifies the source
commit and records Node/npm versions. It is local integrity checking, not
a signature, provenance attestation or proof of bit-reproducible builds.
Until a source lockfile and wheel hashes are committed, dependency resolution
can differ between preparation environments; retain the actual prepared
directory and local image for a rollback rather than rebuilding it.

## Deployment boundary and preview-only local operation

Use the normal Compose file from the verified directory. Create a distinct
owner-local token file, readable by UID 10001, outside the source/staging
directory. Set LIGHTCADENCE_TOKEN_PATH to its absolute path. Do not put a
token in Git, CLI arguments, CI or the browser. The optional library overlay
uses a separately provisioned owner-local library directory owned by UID
10001. It is not included in the code build. Keep the engine port loopback-only.
With owner approval, build the image locally from this exact directory using
Docker Compose; record and retain the image ID. Use the default preview mode
and a matching HA preview config entry. The hardware overlay is intentionally
absent from the staged preview build. No hardware tests are enabled.

## Offline HA integration code activation and rollback

This command only installs integration code. It does not stop HA, change
its config entries, start an engine, modify devices, or touch HA storage.
Actual use requires separate owner permission. Stop all active sessions
and resolve pending restoration/recovery before stopping the engine and HA.
Back up HA configuration, LightCadence library and journal independently.
Use an existing HA custom_components directory. With HA stopped:

```sh
python3 deployment/prepare_preview.py activate-ha /absolute/local/staging/new-build --config /absolute/ha-config --ha-stopped
```

For an upgrade specify the retained, verified previous build and a separate,
existing backup directory on the same filesystem:

```sh
python3 deployment/prepare_preview.py activate-ha /absolute/local/staging/new-build --config /absolute/ha-config --ha-stopped --previous /absolute/local/staging/old-build --backup-dir /absolute/local/code-backups
```

The existing integration's bytes must match the previous manifest (runtime
Python cache is ignored). Unknown local edits, missing/modified payloads and
symlinks are refused. The old code is renamed to a unique backup, then the
prepared integration directory is renamed into place. A failed second rename
attempts to restore the previous directory; a process/power interruption
between renames may require manual recovery from the retained backup.
There is no automatic HA restart or health-check-triggered rollback.

For code rollback, stop HA and engine again, verify both retained builds,
and call activate-ha with old-build as target and new-build as previous.
Retain both local engine images and switch the engine back to the matching
old image/configuration manually. Inspect library/journal schema compatibility
before any downgrade; this tool never rewrites or resets those data files.
HA version compatibility, real OMV install, image rollback, data migration
and crash durability must still be accepted. Never use a code rollback as a
substitute for a pending physical-device recovery.

## Explicit local hardware-test preparation (no activation)

Prepare with the same full source SHA and `--hardware-candidate` in a separate
staging directory. The sealed mode is `hardware_candidate` and the manifest
requires the exact hardware overlay. The regular preview remains unchanged.
Verification, offline activation and previous-code backup rules remain the
same. No profile, journal, token, library, or actual local configuration is
copied into the bundle. Only with separate owner approval, provide the
existing owner-local token, verified enrolled device JSON and distinct
persistent recovery and library directories readable/writable as appropriate
by UID 10001, then use the three explicit Compose files (base, hardware-test,
library). HA configuration must select physical candidate mode and the same
loopback port/token. The preparation and CI do not start this stack or send
hardware commands. Stop/restore and inspect recovery before shutdown or
rollback. See hardware-test-boundary.md for enrollment requirements. The
calibration assistant supports enrolled RGB lamps and native Kelvin comparison
on explicitly enrolled Yeelight TCP devices with verified CT ranges.

## Read-only check before physical calibration

From the verified hardware build directory, with the four owner-local Compose
paths already set and the matching local image built, run as the configured
container UID:

```sh
docker compose -f compose.yaml -f compose.hardware-test.yaml -f compose.library.yaml \
  run --rm --no-deps --pull never lightcadence \
  python -m engine.lightcadence_engine.server --check-config
```

This uses the production profile constructors, token and port validation, and
the original recovery/library readers. It opens no device sockets or HTTP
listener, takes no storage locks, and creates no journal/library files. It
reports only mode, counts, library persistence and hardware_qualified=false;
invalid input returns a nonzero exit with no secret, identifier or raw error.
The persistence paths must exist and be accessible to UID 10001. Provision
them separately before this check; Compose itself may create missing bind
source directories, so do not invoke it until those paths exist. A nonzero
recovery count requires inspection before an upgrade or new comparison; never
delete the recovery journal. An unmatched count indicates changed identity
binding. A persistent library and at least one native Kelvin device are
necessary for the mixed Kelvin calibration workflow, not for all RGB shows.

This advisory check does not acquire exclusive locks, prove actual write/fsync
permission, test network reachability, resolve HA entity identity, or establish
hardware support. It cannot guarantee that config files remain unchanged after
checking. The normal runtime still validates the configuration and takes its
own exclusive locks before any physical output. No installation or lamp
operation is authorized by a successful check.

## Standalone synthetic Windows workbench (development only)

The local workbench uses the original built Lit panel and original physical-
candidate engine contracts with fixed, in-memory synthetic state ports and
transports. It is not a real HA instance and cannot connect to HA or actual
lamps. The bridge exposes only the loopback browser entry and simulation
operations. All calibration anchors and transport metrics are synthetic.
Use only the dedicated synthetic library volume; do not migrate it to HA.
The ordinary preview and hardware builds remain separate. Build the original
engine and panel from the same exact checkout; the separate development-only
Dockerfile copies only the harness and the compiled panel onto the locally
built engine image. Publish the container port only to 127.0.0.1:17843.
No external service, Docker socket, host network, physical configuration or
host data directory is required. The sample floor and matrix are invented.
The volume retains explicitly saved drafts and effects across browser and
container restarts; running sessions are not resumed after engine restart.

The inactive scene matrix can now explicitly replace the existing layer or
timeline editor with reviewed nominal ON goals, leaving OFF/unchanged rows in
the inactive source. This does not save, start, or modify the original scene.
A uniquely matching ordered zone is selected; otherwise save a new zone first.
The timeline starts with editable four-second clips (not measured timing).
The common renderer applies calibration once. Saved scene sample review also
uses the existing full-domain compatibility check for declared CT exclusions.

Before saving or starting an edited effect, Validate whole prepared effect
uses the same serialized template as save and start. Engine revision and
instance fences, target masks, timing and white-mode overlap are checked by
the original decoder. Physical-candidate contracts (including the synthetic
workbench) additionally use the existing whole-domain CT/white compatibility
proof. Preview-only reports structure, not native capability. Changes to the
editor or library invalidate the displayed report. This does not start a
session, guarantee path placement, live audio or unknown optical limits.
A scene save requires the same ordered lights as its selected saved zone.
The integrated browser regression additionally restarts the isolated engine
container and checks that floor, correction profile, inactive matrix and
timeline re-open from the same real library volume without resuming sessions.

### Owner-local reference mode

With a separately mounted, read-only private ZIP at /private-reference.zip,
start the workbench with explicit --private-sha256 and --source-member.
The original handoff audit checks the matrix and companion paths. The archive
manifest must cover the source and three geometry companions. The dedicated
library marker binds the volume to the archive digest; never reuse an example
or differently bound volume. Source geometry and goals remain original local
references, whereas every registry identity, model, state, capability, anchor
and transport sample in this simulation is synthetic. The private mode uses
uniform simulated dual RGB/CT capability, not a reconstruction of actual
hardware limitations. Related entities are spatial aliases, never enrolled
show targets. A provisional positive scale must be entered explicitly. The
original scene workspace can explicitly match all unresolved exact synthetic
entity names in one undoable edit; nothing is automatically saved or started.
No private data is included in source or CI. The synthetic regression uses an
invented matrix and checks digest, alias, identity and volume mismatch fences.
Timeline edit history covers tracks, clips, timing, loop and end action, with
40 browser-local snapshots; loading a scene or replacing the editor clears
history. Explicit save is still the persistent checkpoint. Duplicate clip
copies the current clip immediately after its original; validation remains
necessary for overlaps or target compatibility.

### Local file audio preview

The standalone workbench offers explicit browser-local file selection and
playback. The browser decodes at 48 kHz, mixes channels to mono PCM16 and
forwards only the newest 2048-sample frame while one request is outstanding.
The existing AudioHub and original renderer handle the signal. No recording,
mic permission, real HA connection, or audio service is introduced. There is
one workbench-owned file source; stop/close releases it, and an explicitly
requested release handles an orphaned browser. The file selection is bounded
at 64 MiB for this browser-decoding path. This is not a streaming media library,
WASAPI capture, Android capture, or verified playback-clock synchronization.
The synthetic CI tone is generated in memory and never published as an artifact.

### Isolated native simulation and 104-clip regression

The shared original simulation authority and transport are used by the standalone workbench and native engine. The authenticated loopback engine registers `/v1/simulation` only for this mode, reports `physical_output_enabled=false`, and rejects real device configuration, physical or preview routes and private maintenance authority composition. Its separate library marker binds to the verified owner-local archive digest. Config check is read-only. Source reference data is never copied into this repository. The native HA client/panel mode and dedicated installation composition are still required before an HA deployment; never connect the physical integration to a simulation endpoint. The original 104-clip workbench import/persistence/restart regressions are transferred from qualified donor 4564990e6616349b8f31c64ef177735c4c81efb1. Receiver CI required. Real optical performance NOT_MEASURED.

### Native HA simulation entry

The existing single-entry HA config flow now offers an explicit mutually exclusive `simulation` choice. A simulation entry authenticates only to `/v1/simulation`, uses the engine's isolated synthetic catalog instead of HA's real registry, and never forwards physical actions, switches, native HA scene imports, or quota monitoring. Admin-only WebSocket commands preserve engine-instance and revision fences. The common panel identifies the simulation and uses the same scene/timeline/calibration controls with virtual output. This is a source candidate, not an installed environment. Existing preview and physical entry data remain valid; concurrent real and simulation entries are not supported in this slice. Dedicated installation composition, real owner archive acceptance and independent review remain open; physical performance NOT_MEASURED.

### Concurrent native workspaces

A primary preview/physical entry retains the legacy `local_engine` identity. A second isolated simulation entry uses `local_simulation` and a distinct port. Both use the same production Lit module with separate admin-only HA panels and immutable workspace-scoped catalogs; disconnecting one never chooses the other. The legacy unscoped catalog returns the primary when both exist. HA services select exactly one physical client, never the simulation, and native scene reads can be entry-scoped. The simulation has no switch platform, Guard monitor or real registry actions. Existing primary entry IDs, scene-switch IDs and library paths are not migrated. Original single-mode tests remain and real HA/desktop-browser coexistence regressions cover identity collisions and unload. Separate Compose packaging and protected owner-local installation still require qualification and approval. No optical performance measured.

### Workspace lifecycle admission fence

The internal client registry also serves native switch platform setup, so its presence alone is not evidence that a workspace is ready. External HA WebSocket and service routing now selects only ready clients. During setup the workspace is not routable; failed or cancelled setup removes the reservation and stops the diagnostic monitor. During unload new requests are denied before platform teardown; a refused platform unload restores previous readiness, and successful unload removes the client before stopping the monitor. Service and native-scene paths recheck readiness after their state read before dispatch. Already dispatched engine requests remain subject to the existing engine lease/session fences; this is not remote cancellation or a hardware guarantee. Native HA regression injects platform failure/refusal at the original boundary, exercises authenticated commands during transitions and verifies re-setup and zero synthetic physical writes. Performance NOT_MEASURED; independent second review and hardware acceptance remain open.

### Sealed separate simulation Compose project

New preview and hardware-candidate bundles include the same integrity-sealed
`compose.simulation.yaml`. Historic sealed builds without this file remain
verifiable as rollback references; never substitute an unsealed composition.
The simulation file is standalone (project `lightcadence-simulation`), not an
overlay to merge with the existing primary service. It uses the original engine
image/build and the explicit simulation mode at loopback port 17844; the primary
port 17842 and primary Compose files are unchanged. The owner must supply five
simulation-specific settings: LIGHTCADENCE_SIM_TOKEN_PATH (different random token
from primary), LIGHTCADENCE_SIM_REFERENCE_PATH (original read-only private ZIP),
LIGHTCADENCE_SIM_REFERENCE_MEMBER, LIGHTCADENCE_SIM_REFERENCE_SHA256, and
LIGHTCADENCE_SIM_LIBRARY_PATH (dedicated existing empty or correctly marked
simulation directory). Use absolute local paths and verify the archive digest;
never reuse the primary library, recovery directory or a parent/child of either.
Only the reference and token are mounted read-only and the dedicated simulation
library read-write; no physical device configuration or recovery journal is
mounted. All bind sources must already exist, with the original UID/GID 10001
permissions. No host paths are created by Compose. The runtime verifies the
archive and library marker; the marker does not establish host path separation,
so the protected owner-local preflight must check actual path identities before
any start. Host networking is required for the existing HA loopback client; it
is not an OS-level network sandbox. The simulation runtime uses only synthetic
transport and the HTTP server binds 127.0.0.1. No published ports or device
transport is configured. A port collision must be resolved explicitly.

With those paths verified and the exact local image built, the advisory check
is `docker compose -f compose.simulation.yaml run --rm --no-deps --pull never lightcadence-simulation python -m engine.lightcadence_engine.server --check-config`.
It must return configuration_valid and simulation_only true and hardware_qualified
false; no listener, hardware action or library mutation is authorized by this
check. Real installation and persistent owner reference acceptance still require
separate approval. CI renders the actual sealed Compose file in all three build
paths with synthetic environment values, tests each missing required setting,
checks mounts, port, privileges and no path creation, and retains original native
simulation/physical coexistence and engine no-device-I/O tests. Independent second
review and hardware acceptance OPEN; performance NOT_MEASURED.

### Read-only host binding preflight

Before any separately authorized coexistence deployment, verify the sealed bundle
and run the following from that exact bundle with the actual primary and simulation
Compose bind settings exported (not example paths):

```sh
python3 -B -m engine.lightcadence_engine.simulation_preflight --primary-mode physical_candidate
```

Use `--primary-mode preview` only for an actual primary preview with no physical
bind settings. A persistent primary library is required for this coexistence
check; an ephemeral primary is not covered. The checker requires the explicit
primary token/library and, for physical mode, device/journal paths. It rejects
relative, missing, wrong-type and symlinked sources; equal and nested paths,
shared endpoint inodes, token reuse (including equal contents), incorrect archive
digest, and unmarked nonempty or differently bound simulation libraries. The
preflight reads only the two tokens, archive digest and marker; it never prints
private paths, tokens, contents or exceptions and does not create files, run
Docker, contact HA or touch devices. Token files up to 4096 bytes are accepted
for this host check. The original container check-config must still validate
ZIP members, persistence and actual container UID access. Bind mounts that expose
subtrees through unrelated mount roots, later path replacement and incorrect or
incomplete operator-supplied primary paths are not guaranteed detectable; compare
actual primary mounts locally before using this check. It is an advisory point-in-time
check, not authorization, an atomic mount reservation or proof of network isolation.
No port probe, service start, chmod, data migration or installation is performed.
The original rollback manifest test now removes only its disposable synthetic
manifest before resealing; the production refusal to seal over an existing
manifest is unchanged. Performance NOT_MEASURED.

### Native Compose missing-bind regression

Compose's normalized JSON may omit false-valued `create_host_path` fields.
The regression now checks the explicit sealed source setting and accepts the
normalized omission only as false. The NAS archive CI also exercises the actual
sealed composition with its locally built image, an inert `/bin/true` entrypoint,
network mode `none`, synthetic existing bind sources and an isolated CI project.
A positive control must succeed; each missing source must be rejected with the
actual missing-source error and remain absent. No engine listener or device I/O,
no image pull or artifact publication. This is a Docker mount-behavior test,
not an installed simulation or real NAS acceptance.

The Compose mount probe uses an explicit CI-only `!reset null` build override,
existing local image and `pull_policy: never`, rather than the unsupported
`compose run --no-build` flag observed in exact run 48095914774. The effective
model is verified before execution (no build, no network, same three mounts).
The six host preflight regressions run early on the host as well as in the
original engine suite; they require only the standard library. The earlier
run already confirmed preview and hardware bundle preparation and all three
sealed composition configuration checks; the inert mount execution was not run.

### CHAT receiver consolidation — 8 December 2026

Transfer of the sealed simulation, native HA coexistence/lifecycle and all
original software regression paths from exact donor e45ab87585ca3cc897e662a166254e0bb50a16c3,
push 48099066541, engine-core 16/16, 216 engine tests and 28 browser tests PASS,
zero artifacts. Three additional receiver quota assertions are retained in
native HA regression. Existing CHAT calibration, quota and timeline product
documentation is retained rather than replaced by historical donor notes.
Separate receiver CI is mandatory. Hardware acceptance, independent second
review and measured physical performance remain open. No installation.
