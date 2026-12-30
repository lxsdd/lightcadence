# Calibration assistant (first RGB comparison candidate)

The owner-local project library has additive v1 calibration objects with UUID,
revision, timestamp, name, selector (exact model, firmware, transport, optional
stable registry device ID), RGB8 goal/command anchor pairs, positive normalized
monotone brightness pairs and minimum stable intensity. Device-specific profiles
replace matching model profiles, not multiply them. Existing libraries migrate
by adding an empty collection. Corrections use inverse-distance-weighted
linear RGB deltas (exact at anchors) and piecewise linear brightness mapping.
No photometric measurement or automatic color matching is implied.

The common manager applies one correction after effect composition and live
mixing before native transport projection. No correction of captured originals,
manual native values or comparison targets. Dark targets remain dark. Profile
writes require no ordinary running sessions or pending physical admission;
raw comparison sessions remain adjustable and may save a profile. Existing
noncooperating HA/LAN clients are not locked. Stop/restore, journal, conflict
checks and generation fences are those of the existing physical runtime.

Admin panel: explicitly select two enrolled RGB lamps, apply reference RGB and
brightness, adjust second lamp, Apply comparison targets, visually compare,
record RGB/brightness points, name and save a model or per-device profile.
Stop via existing Running shows; if restore remains pending, inspect before retry.
Comparison changes are raw; target acceptance is not optical feedback. Use
several white, warm and saturated color anchors and several brightness levels.
Profile library must be configured persistent for use across restart.

Explicit native Kelvin reference comparison uses an enrolled Yeelight TCP
profile with a verified range. Compare against another native TCP Kelvin lamp
or any supported RGB lamp. Record multiple white anchors (nominal Kelvin →
native Kelvin or RGB8 command), in addition to brightness and colour anchors.
White anchor curves are interpolated in Kelvin or linear RGB respectively,
never extrapolated. RGB-only white projection requires recorded anchors; no
guessed Kelvin-to-RGB formula. Native TCP output checks the enrolled range before
sending set_scene ct. Chroma remains RGB-only for frames. A common explicit
Kelvin goal can be projected to HA color_temp_kelvin or recorded RGB/HSV
targets without sending any device or scene command. Existing ordinary RGB
effects remain RGB; explicit Kelvin scenes and timeline clips are supported
as described below. Unsaved multi-client profile draft recovery, colorimeter
support and actual hardware acceptance remain open.
Explicit dual-mode Yeelight profiles can capture and restore either native RGB
or CT state; normal TCP can also output explicit native Kelvin comparisons. Set both
ct_min_kelvin and ct_max_kelvin, omit white_kelvin, and use only owner-verified
capabilities/range. Both native properties are requested together, and only
the active mode is decoded. Unsupported or incomplete state is rejected.
No inferred model or firmware support. An already-off lamp is not flashed
to alter hidden attributes; an unconfirmed restore retains ownership. No household identifiers or values included.

## Read-only native HA target proposals

The physical authenticated command calibration_project uses the current library revision and engine instance fence. It accepts explicit nominal RGB8/brightness targets, applies the same renderer correction and uses the existing native quantization (Yeelight RGB/percent; Tuya HSV/value). The panel shows proposed HA entities JSON from a common goal or from inspected native scene targets. No scene is activated, created or modified. Existing scene targets may already include corrections: never apply a second correction without review. HA integration color-mode conversion and physical fidelity need acceptance; unsupported/zero targets are rejected. The copied proposal is not a live snapshot of any later scene or profile edits.


## Reopen a running comparison and continue recording

A second browser can explicitly reopen a running server comparison from its current reference, counterpart, RGB/Kelvin targets and brightness. Reopening is read-only, does not start a second session or send any lamp command. Saved profiles can then be loaded by ID; unsaved profile anchors remain local to the original browser. Switching to a different comparison resets the local unsaved profile draft. Successful profile saves advance the editor's revision fence and select the saved profile, so additional anchors update the same profile rather than creating duplicates. External library changes and engine instance changes still require an explicit reload. The read-only proposal is hidden after changing the common goal.

### Explicit white scenes and timeline clips

The existing scene and timeline editors accept a `white` leaf with explicit integer `kelvin` (1700–6500), canonical linear RGB placeholder `[1,1,1]`, and normalized brightness. The placeholder is not an inferred RGB white. Native TCP white or measured RGB white anchors are resolved by the common post-composition correction. Preview displays the nominal Kelvin, not a simulated optical colour. A white layer or clip must use Over and be exclusive on its lamp for its authored interval; disjoint lamps and adjacent/nonoverlapping clips remain supported. Opacity, fade, keyframes and live gains change brightness without flattening Kelvin to RGB. Mixed-mode overlap is rejected before lease acquisition; all authored white goals (including future clips) must resolve using the enrolled range and recorded anchors before any physical admission reads. Native TCP fades may quantize to off, while RGB transports retain their existing dark mapping. No optical equivalence or RGB-to-Kelvin blend is claimed. Hardware validation remains separate.


## Transport-aware visual recording

Accepting a comparison target in the engine is not evidence that either lamp
received it. The panel now blocks recording until both lamps have a current
session/generation transport outcome of submitted or natively deduplicated.
Missing, stale and failed transport outcomes block recording. A successful
outcome is still unverified physical light; the user must visually compare
both lamps before recording. No additional device reads, writes or automatic
reconnects are introduced. This is a panel recording guard, not a prohibition
on importing or editing already known calibration values in the library.


## Explicit native CT exclusion ranges

Owner-recorded unsafe native Kelvin/brightness-percent rectangles can be saved
in a calibration profile (inclusive bounds). No default ranges or hardware
measurements are invented. This first implementation supports enrolled native
Yeelight TCP CT only, not Paulmann BLE or RGB exclusions. Model restrictions
remain effective alongside an individual correction. The normal output guard
uses the same native CT quantization as the TCP adapter, after calibration and
composition; a blocked frame is not submitted, is counted separately, retains
the lease, and may leave the previous physical state unchanged. It is not an
automatic off or a guarantee about optical behavior. Valid subsequent frames
may continue. Raw comparisons and read-only HA projections reject excluded
commands. Known excluded native on-state manual/restore/recovery writes are
refused; an unconfirmed restore retains ownership. No external HA/LAN clients
are intercepted. Stop a flickering comparison immediately; do not intentionally
reproduce unsafe combinations. Actual native BLE support and real hardware
qualification require a separate approved integration and evidence.

The original TCP state transaction also guards an energizing intermediate
`set_scene` during an OFF restore. If the excluded attributes differ, that
transaction returns unconfirmed rather than briefly energizing the excluded
combination. A pure power-off of already matching attributes remains allowed.


## Guided anchor coverage

The existing comparison form now offers optional RGB colour, brightness and
native Kelvin reference steps. RGB suggestions include neutral, warm, cool and
saturated colours at 50%; brightness suggestions are 25/50/75%. Native Kelvin
steps use the intersection of enrolled ranges (or the reference range for an
RGB counterpart), endpoints and midpoint; no overlap means manual comparison.
Preparing a step only stages fields, never starts, adjusts or records a
comparison. Existing anchors seed matching commands; no invented Kelvin-to-RGB
conversion. The user reviews and explicitly applies every step, checks both
lamps, and records the matching anchor type after current transport submission.
Coverage is derived from recorded goals and resumes from a loaded saved
profile; it is not a measurement of optical quality or safe operating ranges.
Unsaved anchors remain browser-local. Invalid monotone curves, black anchors
and incompatible white anchors are flagged before saving. No new device
communication or storage surface is introduced.


## Explicit inactive calibration checkpoints

The owner-local v1 library migrates additively to a separate calibration_drafts
collection. One draft per ordered lamp pair (maximum 64), with exact enrollment
bindings, staged raw targets, profile anchors and optional active source profile
ID/revision. Drafts are not compiled into active corrections or exclusions and
never create/adjust a comparison or send a lamp command. Checkpoints require a
named, structurally valid partial profile; invalid unfinished anchor edits are
not saved. They use the existing authenticated library CAS and atomic storage;
volatile deployments lose drafts on engine restart. Reopen explicitly in another
browser, inspect staged values, apply and record using existing transport fences.
A changed enrollment blocks reopening; a changed/missing source profile blocks
active profile save until the user loads the current profile or starts a new
editor draft. Saving an active profile is separate and retains the checkpoint;
update or delete it explicitly. The source revision and whole-library fence
prevent silent UI overwrite. No autosave, no inferred measurement, no new
network or device privileges. Native capability and safety validation remains
mandatory at activation and output. Draft deletion never deletes an active profile.


## Whole native scene calibration review

The existing read-only HA inspection adds a separate projection view for
explicit RGB-on, Kelvin-on and power-off states. The original RGB-on import
contract remains unchanged. Off is preserved as power only; hidden attributes
are not replayed. Unsupported, unenrolled, related or ambiguous targets are
reported, never silently dropped from a complete export. Admin-only scene
projection re-inspects the native scene and checks its fingerprint, engine
instance and library revision. The engine reuses the same single-target
native projection as the pair assistant, reports each row and its active
profile ID/revision/scope, and preserves off rows without device commands.
Unresolved white mappings, safety exclusions or unsupported source rows block
complete export; supported rows may still be reviewed. No scene activation,
scene write, device I/O, or automatic reapplication of already calibrated
values. The proposal is a point-in-time review, not a live synchronization.


## Enrollment coverage and staged pair A/B

The physical state snapshot contains revision-keyed calibration coverage for all
configured devices, including exact model/individual profile precedence,
explicit saved RGB/brightness anchors, white goals, suggested RGB and brightness
gaps, cumulative model/device exclusion counts and compatible/incompatible
checkpoints. Unmatched profiles and missing-device drafts are reported. This
is not an optical quality score or a claim that suggested targets are safe.
The existing panel shows it without extra polling or network probes.
After a current common-goal projection, A stages the uncorrected goal on the
comparison lamp (only when its native input mode allows it), and B stages the
active correction (RGB rounded to raw RGB8; not necessarily bit-identical to
continuous output). Both leave the reference fields unchanged, emit no commands
and require explicit Start/Apply through the original raw comparison lease,
transport status and restoration path. For RGB-only Kelvin targets no guessed
baseline is offered. No automatic A/B switching, full-scene physical A/B, or
optical acceptance. Changing CT exclusion ranges or moving a restricted selector
requires all comparisons/shows to stop, so an active raw comparison cannot be
left energizing a newly excluded combination by a profile edit.


## Explicit scene A/B session (ON targets only)

A native scene projection includes eligibility for an uncorrected raw A and
calibrated B on each ON target. Both must be representable and safe before
admission. RGB-only Kelvin targets have no native A and are blocked. Explicit
admin Start re-inspects the scene fingerprint and library revision. Saved OFF
targets are intentionally left untouched, not turned off or leased; the UI
labels this partial physical comparison and requires the explicit ON-only
operation. Unsupported source rows block admission. The engine freezes both
variants using the same profile projection and original raw comparison lease,
original state journal, output coordinator and restore path. Start selects A;
revisioned A/B switches invalidate pending frames and never reacquire detached
lamps. Pair adjustment cannot mutate these variants. Profile edits are blocked
until the scene comparison stops. Reconnect uses the live session snapshot,
with current-generation transport status, no automatic switching or optical
claim. Full scene activation including OFF targets remains separate.


## Explicit including-OFF scene comparison

An optional separate Start operation includes saved OFF rows. Both variants use
an explicit power-only target, distinct from black or zero brightness. The same
lease captures complete original state and journals it before any output; OFF
participants do not acquire a streaming transport. A one-shot conditional
native power-off transaction compares fresh state to the captured state (or
already-correct OFF state), writes only power, then independently observes the
complete expected OFF snapshot. No automatic retry on uncertainty. Subsequent
frames and A/B switches deduplicate the confirmed OFF intent without polling;
external writers remain outside the lease. Stop uses existing exact restore and
retains unresolved recovery on failure; unchanged originals need no write.
The original ON-only operation remains available. Full comparison requires an
explicit supported OFF target and all scene rows supported. No black-frame
substitution, hidden-color write during OFF, or hardware claim.


## Integrated floor and scene review workspace

The existing floor editor can display original and calibrated native HA scene
projection rows on saved floor geometry, using the same revision, instance and
scene fingerprint fence as the native review. RGB swatches show target hue,
not physical brightness; Kelvin and OFF are explicit text, and blocked or
unplaced rows remain visible. Missing placements never invent coordinates.
Draft geometry, changed saved floor revision, engine restart or stale library
revision hides the projection. No new geometry store, color math or device I/O.
A selected saved primary lamp can stage its ID in the existing calibration
assistant, with a second explicit editor action; no automatic replacement of
unsaved anchors, no reference inference, no command. Existing comparison leases
and native capability checks remain authoritative. Zone membership and active
profile name are shown for the selected lamp. Unsupported transports (including
unenrolled BLE/relay targets) do not gain any new control path. Known CT safety
exclusions and all native comparison restrictions remain in the engine; no
assumed flicker thresholds or household identifiers are supplied.


## Saved LightCadence scene sample review

The existing saved-scene resolver is shared by admission and a read-only
physical-candidate scene_review operation. It checks revision, exact zone and
optional path membership, uses the original ordered/path coordinates and
original Effect.render at an explicit nonnegative elapsed time, then the same
runtime calibration and native CT guard. All declared white goals receive the
existing capability check. Reports distinguish missing enrollment, blocked
samples, active profile, cadence/transport and advisory current lease/recovery
status. No request ledger, session, journal, hardware read or write is created.
Audio uses the original fallback bands, not captured audio. The result is a
point-in-time sample, not proof of admission, transport, optical output or safety
throughout a timeline. Dark render targets do not mean power OFF. The panel
can display the sample on the same saved floor; changes of scene, time, path,
instance or library revision invalidate it. Native HA proposals and saved
LightCadence scene samples remain distinct, with no automatic reapplication.


## Whole-effect compatibility (declared CT safety domain)

Unlike sample review, the same physical admission path now checks a conservative
whole-domain envelope before any state read or transport acquisition. All
exclusive explicit white spans are enumerated, including arbitrarily short or
late clips, authored keyframe maxima, fades (bounded by one), loops, tempo maps,
and all live group/master gains in [0,1]. RGB composites use the renderer's
normalized brightness bound; fixed-white RGB uses its native Kelvin and that
bound. Existing white mapping and monotone calibration curves are reused. The
positive calibration floor may exclude unreachable low levels. Conservative
native integer-percent bounds are tested against the existing cumulative model
and device CT guard. Zero output does not energize a CT command. An envelope
intersection blocks admission even if a more precise analysis might prove the
combination unreachable. Per-frame guard and original restore guard remain
independent. No time-grid scanning or duration-dependent sample count.

The saved-scene report separates current sampled targets from this full-domain
compatibility result. It covers declared native CT exclusions and white mapping
compatibility, not unknown flicker limits, real hardware transitions, external
writers, power/restore behavior or optical safety. RGB-only devices with no CT
command are not asserted physically safe. Missing enrollment or incompatible
white mapping blocks admission. Existing profile-edit fencing protects admitted
shows against changed profiles; existing raw comparison preflight is unchanged.


## Explicit HS scene targets

The existing native scene inspection and scene projection/comparison path also
accepts explicit HA `color_mode: hs` with finite hue 0..360 and saturation
0..100, keeping the original HS and brightness in the inspection. The engine
normalizes hue 360 to 0, converts HSV with value=1 to nearest sRGB8, and applies
the existing linear-light conversion and independent brightness/calibration.
Mixed raw fields, unknown modes, active manufacturer effects and invalid HS
are rejected; no color-mode guess. The A/B baseline is the normalized color
intent, not an exact native-HS protocol replay. Legacy RGB-only scene copying
is unchanged; HS/CT/OFF require the more expressive scene review path. No new
transport capability or physical acceptance is implied.


## Inactive scene matrices from a private handoff

The owner-local library includes a separate inactive `scene_drafts` collection
with an additive migration. It is not a launchable scene, effect or profile.
The review-only handoff adapter cross-checks every explicit matrix cell against
its original native scene, requires unique source identities, rejects missing
cells and unaccounted scene entities, and initializes all registry bindings to
null. It keeps original and editable target columns separate, preserving absent
(null), explicit OFF, RGB, HS and native CT. Original source identities and
cells cannot be rewritten during draft edits. Explicit registry bindings are
checked against the current HA catalog and primary-device rules; unknown or
unenrolled devices cannot gain physical output. Review uses the existing scene
projection and safety guard, or nominal preview if no physical engine exists.
No device commands, scene writes, activation or inferred geometry, profiles or
hardware measurements. Source evidence outside the scene matrix remains in the
original private handoff, not in public source or CI.

The responsive private scene draft workspace reads the selected JSON locally and
sends only matrix evidence to the owner-local engine after explicit Prepare.
Each light has an explicit stable registry selector, with related entities
excluded from primary choices. The original target is immutable and separately
visible; edited target mode, native brightness and RGB/HS/Kelvin fields can be
changed or restored individually. Unknown values remain unresolved. Review
of unsaved edits uses the original native projection, with instance/revision
and local edit invalidation, and can feed the existing saved floor views. The
calibration assistant can be staged for mapped enrolled lamps without starting a
comparison. Save/reopen/delete affect only the inactive local library. This
workspace deliberately does not start physical A/B sessions or publish HA scenes;
existing explicitly authorized native-scene A/B remains separate.

## Private, read-only handoff qualification

From an exact local source checkout, run `python -m engine.lightcadence_engine.handoff_review <source.json>`
or supply a private ZIP plus `--member <exact-json-member>` and optionally an
independently obtained `--sha256 <digest>`. The command does not extract files,
start an engine, create a library or open a network connection. It validates
source JSON using the same actual matrix importer, checks structural zone and
original-action comparison coverage, reports source validation-case statuses,
checks archive CRC and referenced geometry companions, and prints aggregate
counts/digests only. An absent expected digest is not a trusted-origin check.
It does not execute textual acceptance cases, prove original action semantic
equivalence, qualify SVG browser import, derive geometry scale, import hardware
calibration/safety ranges or establish device acceptance. Those remain explicit
separate evidence checks. Raw household files must stay private and outside
public GitHub and CI.

## Private draft A/B compatibility review

The existing read-only scene draft operation separately checks original A
(raw, not corrected twice) and edited B (common calibration and native
projection). `comparison_ready` requires at least one pair with both explicit
sides, and every non-unchanged pair to resolve to a primary enrolled identity
and pass the existing native comparison validator. Unchanged on just one side
cannot be replaced with OFF or an invented state. OFF requires the existing
power-only path. An edited Kelvin goal can use recorded RGB white anchors on
an RGB-only device; A still requires a supported raw original target. The
ordinary native proposal completeness is independent of A/B compatibility.
Per-light reasons are visible in the matrix and existing floor review. Preview
mode is nominal-only; the check never reads devices, starts a comparison,
acquires leases, modifies a scene or certifies optical safety. A physical draft
A/B start path is deliberately not introduced by this change.

## Draft matrix registry binding and controlled A/B session

The existing matrix editor can stage exact HA registry matches in one undoable
edit. An existing binding or supplied stable registry ID takes precedence over
the old entity name, including a rename of that same ID. Only a source with
no stable identity may use an exact current entity ID. Ambiguous, reserved,
missing or related source aliases are not guessed or reassigned. No implicit
save, enrollment or output; the current HA registry is checked again by the
original bridge at explicit review/save/admission.

The read-only draft review includes a digest binding exact draft contents,
engine instance, library revision and selected scene. A separate explicit
draft A/B start revalidates the entire matrix, current registry identities,
digest and native compatibility before using the existing raw scene comparison
lease. A is original raw intent; B is the edited nominal goal with common
calibration applied once. Both unchanged sides are omitted. An unchanged
target on only one side or differing ON/OFF sides blocks admission. Matching
OFF sides require the separately labelled including-OFF operation, with
existing one-shot power-only transport and journal. No new output path or HA
scene write. Stop uses the existing RESTORE path and A/B switches reuse the
same lease. A stale digest or revision is rejected, not silently re-reviewed
for admission. An uncertain result requires inspecting running sessions; no
automatic retry. This is source/software capability, not actual lamp approval.

## Authored static scenes and complete read-only scene proposals

The same inactive matrix editor now prepares an independent new scene from
explicit current registry identity pairs. The authored schema
lightcadence-authored-scene.v1 records no captured or imported original:
all original cells are null, all goals initially unchanged, one scene per
draft. Stable source identity is immutable, and the same registry, primary
light and library CAS checks apply. No automatic import, activation or save.
Older builds do not understand this new authored schema: preserve the older
library and use a separate backup before any upgrade/downgrade.

Batch edits can set selected goals OFF, leave them unchanged, or copy a
structurally valid existing goal. The selected set is explicit, including
filtered-out rows, and one undo entry covers each batch. No inferred target,
measurement, native mode or safety limit. A/B is not available for a new
authored scene without an imported baseline.

The original scene review now provides complete nominal and, in physical
mode only, calibrated/native entity maps. Explicit OFF remains a power-only
state and unchanged cells are omitted. Empty or unresolved nominal maps are
not exported; any blocked or unenrolled explicit row suppresses the complete
native map. Read-only JSON remains fenced by current draft, library revision,
engine instance and registry bindings. It is not a live HA scene, does not
apply or save any HA configuration, and is not hardware or optical evidence.

## Individual refinement without re-recording shared anchors

Baseline a184566847cb575dfb2a3cc47124c796831e2d24; CI 48039845256
all mandatory steps SUCCESS/zero artifacts. Targeted review of calibration.ts,
calibration.py, runtime library admission and original regression callers.
Precise sRGB8 per-channel controls stage raw comparison commands only.
Keyboard arrows change one integer channel, preserving the reference,
other channels and independent brightness. Explicit Start/Apply and
current-generation Record remain mandatory. Copying a saved model profile
to one selected lamp stages an independent selector with the saved RGB,
brightness and white anchors and minimum. Unsaved model edits are replaced;
stale source/library or an existing individual profile blocks the copy.
The model remains unchanged and CT exclusions remain cumulative rather than
being copied as individually observed evidence. Explicit original library
CAS save required. Original browser and engine persistence/projection and
cumulative safety regressions included. No new transport, device I/O, guessed
calibration or scene writes. Performance NOT_MEASURED: no physical comparison;
zero device commands while staging and no re-entry of saved anchors.
Independent second review and actual hardware/installation acceptance OPEN.

Real HA regression also exercises admin-only independent profile creation,
unchanged shared profile, duplicate refusal and distinct read-only projections.

## Review-to-calibration handoff

Baseline 418f79b2f1fc7429140d9f8384f1d89bd9b60319, exact CI
48044245241 all mandatory steps passed, zero artifacts. The inactive scene
matrix can now explicitly stage one reviewed ON goal in the existing
calibration assistant. Use only the server's nominal linear-light target,
not its calibrated/native proposal; round RGB to the existing comparison
sRGB8 input and preserve nominal brightness. The original source and edited
scene are unchanged. A blocked native projection may still supply a valid
nominal goal (e.g. missing white anchors). OFF, unchanged, missing or
ambiguous enrollment, invalid targets, brightness below the comparison's
existing 1% minimum, stale review/instance/revision and private-reference
mode cannot stage a goal. Editing or re-reviewing the matrix clears pending
selection; after explicit consumption the form is a copy, not a live link.
Existing active comparison cannot be replaced. Choose a reference explicitly.
Native Kelvin outside the counterpart range requires manual entry; RGB-only
white retains the editable raw RGB command without guessing a conversion.
No device command until original explicit Start/Apply, no profile save or
scene write. Browser regression verifies nominal versus corrected values,
review invalidation, explicit reference selection, OFF and zero commands.
Engine uses existing qualified scene review/projection and calibration API;
no new backend action or transport. NOT_MEASURED: physical performance and
optical acceptance; independent second review remains open.

CI repair 48045279594: 25/26 browser cases passed; new scene-goal fixture
omitted required hardware_qualified:false, correctly rejected by original
panel API admission. Correct fixture only; preserve all assertions and gates.


## Reference-bound measurement editing

Newly recorded pair measurements retain the selected reference registry ID and
its current model/firmware/transport binding in the editor. Reopened inactive
checkpoints use their saved reference binding. Switching to another reference,
or changing the reference binding, blocks recording and both active-profile
and checkpoint saves while measured anchors remain. Selecting the original
matching reference restores editing; anchors are not silently discarded.
Explicit new profile/device selection resets the editing fence. Legacy active
profiles do not store reference provenance, so loading one cannot attest the
reference used for its historical anchors; new recordings establish the local
fence only. This is an editor guard, not a new persistent active-profile schema
or optical measurement. No device I/O, automatic comparison, scene write or
change to the restore path is introduced.

## Guided primary HA calibration

In the primary German workspace, the original calibration assistant now
exposes the comparison sequence and proposed anchors directly, not behind
an expert disclosure. Steps stage form values only; no automatic sweep or
transport command. A staged anchor identifies its type and enables only its
matching record action while that goal and level remain selected. Recording
still requires matching current-generation transport submission and a human
visual check. The same page exposes an explicit revisioned Stop for the
selected comparison and a retry for an unfinished restore. Active-profile
save in this workspace waits until that pair's session is stopped; an inactive
checkpoint remains available. Changing the comparison device via the pair
selector with anchors requires an explicit discard action; saved data is not
deleted. Existing model/profile operations remain in the original assistant.
The original standalone tests retain the previous manual workflow. Reference
binding is local editor/checkpoint provenance, not retroactive proof of older
active profiles. No native mode expansion, new light commands, inferred
Tuya parameters, calibration measurements, or scene writes. Actual UI visual
acceptance and optical calibration remain separate.

## Practical native device calibration

In the primary device management view an enrolled, independent supported lamp can be staged directly as the comparison lamp. The same saved revision, engine identity and HA entity binding fence apply. Staging and selecting named approximate white tones do not send commands. Existing measurement anchors must be explicitly preserved or cleared before changing the comparison lamp. Native white reference/adjustment uses the shared palette and capability-bounded gradient; exact Kelvin remains in advanced details. RGB-only counterpart colours are still chosen visually, never guessed. For explicitly started reference-lamp calibration, changed positive Tuya targets now use one separate exact native status read after command submission on the existing socket. The editor only enables recording when the current target has been natively confirmed on Tuya; unchanged quantized targets carry prior readback generation, not a new measurement. Other transport submission states are not upgraded to optical confirmation. A mismatch fences further transport output and retains restoration. No background scan, dynamic-effect polling or additional device ownership path.
