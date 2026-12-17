# Local development workspace — first integrated vertical slice

Use the single existing production Lit panel in the primary HA workspace.
The German quick-start navigation leads to the original live control,
library, effect/timeline editor, audio, floor, calibration, catalog and
maintenance sections; no alternate renderer or second device writer.
Expert sections retain existing functionality and their current language.
The session bar invokes the original revisioned stop operation.

Teststudio exposes existing R9/R11 templates through trial_prepare, an
authenticated read-only preparation command. It never acquires or starts
a lamp. The returned canonical request requires explicit start through
the ordinary physical start and restore route. Registry, instance,
library-revision and device selection fences remain. A diagnostic read
uses the existing admission_review, not an extra probe on every refresh.
No automatic sweep or re-execution of historical results. The fixed
bounded Color4 comparison cases do not constrain ordinary product shows.

The original output coordinator records test-only send start, sequence,
target time and the actual encoded Chroma RGB/brightness integers, with
observed successful renewal markers. Per-device count, gap distribution and
shared sequence offsets distinguish cadence evidence from lifecycle evidence.
The optional per-device window_timing includes the leading and trailing gaps
in the actual active window, including a full-window gap for zero submissions.
It is unavailable for invalid, truncated, detached or count-mismatched traces,
unknown duration or out-of-window timestamps. The existing interior max_gap_ms
keeps its meaning; old saved results remain readable and explicitly show that
full-window timing was not captured. No arbitrary optical or cadence threshold.
No optical claim. Eight unsaved completed measurements are retained in RAM;
explicit Save writes one immutable test-result UUID file under the existing
persistent library lock using its atomic write path, only while sessions are
settled. Older library-v1.json remains byte-compatible. A failed result save
does not mark the main library corrupt. History is loaded on demand, not on
every refresh; explicit local export excludes device IDs and profile identities.
Full historic import, calibrated transition attribution, complete localization,
additional physical bindings and adapters remain open.
Color4 Chroma dual-mode original-state capture now accepts native HSV
only when the correlated read supplies valid hue, saturation and brightness.
Restore uses the published Yeelight LAN set_scene HSV class, with unchanged
command reservation and independent mode/value/power readback. The existing
binding-specific native HSV journal field preserves original integer values;
RGB targets are not used to reconstruct them. No HSV streaming claim, no
forced mode change, and no new hardware acceptance. Other profiles retain
their existing admission rules. Protocol reference:
https://www.yeelight.com/download/Yeelight_Inter-Operation_Spec.pdf
(pages 6 and 14 as printed). No real device, HA
installation or scene writes in development qualification.

Prepare a complete local hardware development bundle using the existing
deployment/prepare_preview.py prepare-archive --hardware-candidate
command with independently pinned commit and tree, then verify the
sealed manifest. It includes the original engine, HA integration and
built panel. Do not copy private profiles, library, token or journals
into the bundle. Existing local configuration and previous image and
code receipts must be verified before an explicitly approved coordinated
activation. See local-preview-deployment.md and the existing SH-OPS
host mechanisms; no new updater or automatic restart. Engine-only R11
acceptance is not evidence that the full new HA panel is installed.

### Matched stationary colour controls

The Teststudio adds hold-blue and hold-red: a 24-second static colour
timeline at the same requested 25 FPS and 25% nominal brightness, with
ordinary explicit prepare/start, profile calibration, and restore. They do
not increase a rate limit, modify a calibration, or bypass admission.
Compare actual encoded values rather than assuming nominal blue or red
is what a calibrated lamp receives.

Successful Chroma renewals are captured on completion of the existing
maintenance path even when a colour submission does not follow. They are
fenced by session generation, deduplicated and bounded. These markers
describe local protocol handshakes, not lamp reception or optical timing.
A reported interruption during a stationary colour or near a renewal is
a diagnostic observation, not by itself proof of a firmware fault.

### Scoped admission errors in the native HA panel

An authenticated physical start rejected with typed admission evidence now
reaches the original panel through the HA WebSocket error response. Only
allowlisted phase/reason codes and positions in the explicitly selected
participant list cross this boundary, never raw transport exception strings
or device IDs. A validated refusal releases the pending start request in the
panel and requires explicit preparation again for a Teststudio run. Missing,
malformed or unrelated diagnostics retain the existing uncertain-outcome
path and its identical explicit retry. Running device errors are displayed
only for the matching session and generation. No extra reads, retry, network
or quota policy changes. Scope is direct physical start; other operations
retain their existing conservative outcome handling.


### Room-first primary workspace

The primary HA panel groups visible registered lights using the HA area
registry (entity assignment takes precedence over device assignment). Room
selection only filters cards. The overview intentionally does not list every
lamp until a room or All Lights is selected; saved local scenes remain visible.
A lamp card opens the existing manual editor without sending a command; newly
selected lamps start with their valid HA-cached RGB/brightness/Kelvin values
when available, otherwise clearly editable defaults. A saved scene card stages
its existing editor and does not start it. The original effect preflight and
explicit start remain mandatory. The four daily work areas are separated from
advanced tools; the legacy standalone test workspace retains its full menu.
Unenrolled lights remain visible with a path to device details. The HA platform
label is not a manufacturer/transport attestation. Tuya integration names can
explain a missing local profile but never infer protocol version, datapoints,
credentials or device capabilities; no config file or HA registry is written.


### Simple saved-scene playback (primary native workspace)

Selecting a saved local scene opens a focused playback page, not the effect
editor. It shows the scene name, nominal colour preview, saved master level,
exact participant names and saved stop policy. Selection sends no output.
Explicit Play submits the existing scene_start command with engine instance,
library revision, scene ID and exact ordered membership, not editor fields.
The server resolves the saved scene using its existing revisioned launch
contract. Missing/unavailable/unenrolled, leased, or recovery/maintenance-
blocked participants prevent the simple start. Audio-dependent scenes still
use the editor for explicit source selection. A changed library requires
reselection. Successful starts move to the existing running view; saved-scene
names replace opaque zone IDs in running titles. Uncertain replies retain the
same request, reachable from the global playback bar; manual discard requires
explicit review confirmation, never stops or replays output. No automatic
retry. Existing original output/lease/restore authority is unchanged.
Browser regression exercises the built native component at desktop, tablet and
mobile sizes, selection without commands, stale library and lease refusal,
identical explicit retry, stop, and manual editor target separation. Synthetic
browser inputs are not visual or optical hardware acceptance.


### Primary workspace status and recovery guidance

The primary HA workspace now presents its connection banner, update action,
ordinary command responses, manual readback and running/stop actions in
German. Existing structured API states remain the source of truth. A stop
response with phase stopping is explicitly incomplete; only a stopped phase
indicates that the selected stop behavior completed. Neither a submitted
command nor native state readback is optical confirmation. A missing session
in a response is not itself proof of restored physical light. Recovery
choices explicitly describe retaining current light versus restoring the
recorded original. Uncertain manual requests remain accessible in the global
session bar; identical explicit retry preserves the original request, and
manual discard in the primary panel requires an explicit acknowledgement of
checking the affected lamp. Discard performs no light action. Existing
standalone test workspace messages and transport/lease semantics remain.
Responsive production-component regression covers pending/completed stop,
confirmed/unconfirmed manual readback, uncertain identical manual retry and
navigation back to the outstanding request. No optical or owner visual
acceptance is inferred. Advanced editor and diagnostic localization remains
incomplete.


### Guided visual scene authoring in the primary panel

The existing scene-draft component is presented first under Szenen. The
German guided view uses the original draft, binding, revision, review, undo,
redo and save methods, not a second store. A new authored scene starts with
all selected lights unchanged. Explicit colour or white-mode choice stages
white RGB or 2700 K at a nominal 50% (unless a valid existing level can be
retained). Colour picker and integer percentage input map to the existing
native 1–255 nominal brightness representation; imported values remain exact
until edited. Black is not a valid ON RGB target. OFF, unchanged and nominal
ON are separate; switching modes is an explicit edit. Missing enrollment is
visible and review remains authoritative, not a hardware attestation. Duplicate
names include their entity identity. Saved inactive drafts and old matrix,
import, exact registry mapping and A/B tools remain accessible. Active scene
and group management is in a separate disclosure. Saving an inactive draft
never activates it or modifies a HA scene. The existing ON-only staging
explicitly excludes OFF and unchanged targets; it is not a full scene launch.
Browser regressions at desktop and mobile widths check four distinct target
semantics, undo/redo, reviewed exact values, inactive save and stale revision
fence; no physical operation or visual owner acceptance is implied.


### Independent Review II: P0 participant and partial-comparison fences

Review pin CHAT 1c5246403ae212681fceb23137479e0648f2ad06; separate
AGENT 31632e68cdb6c42c94de6227749ab94c16d4e4b8. R2-001/002/003
are addressed in the existing primary and shared editor paths. Pending manual
writes (including an unconfirmed readback response) remain attached to their
request and instance. New editor starts that intersect that device are refused;
other existing conservative start gates remain. No replay across an instance
change. Explicit same-request retry, stop and recovery remain available where
the authoritative current instance and operation permit; manual discard is
an explicit visual-check decision in the primary panel. No persistence of
browser pending request state across a new browser instance is asserted.
Ordered intended participants are retained through catalog updates. Missing
or rebound IDs invalidate preparation until the user expressly confirms the
current selection; unavailable lamps block start, never silently shrink it.
Engine instance changes also invalidate a prepared editor selection. Saved
scene starts retain their existing library and server membership fences.
The guided pair assistant uses the original session reference and union of
owned and detached participants. Partial takeover prevents further pair
apply/record and guided active-profile changes; local stop uses the remaining
session ID and current revision, including STOPPING retry. Recovery and
instance fences remain; no changes to the raw expert/API profile exception.
R2-008: an empty default new guided profile cannot activate; meaningful partial
anchors, explicit non-default minimum/exclusions, and loaded profiles remain
possible. R2-009: guided author selection uses the existing primary light
filter; full catalog remains for imported binding review. Stale choices can
be cleared explicitly. No guessed identities, transport changes, new store,
automatic starts or real hardware access. Browser and native synthetic engine
regression additions cover retained participants, missing/rebound identity,
uncertain manual state, engine restart, both partial pair takeovers, pending
stop, restore only retained ownership, and alias exclusion. These are source
changes and proposed regressions; exact recipient CI and independent review
of this new delta must be evaluated separately. Actual physical and visual
acceptance remains open. R2-004/005/006 and the remaining product/operations
findings are not addressed by this block.


### Review II: persistent spatial intent and reviewed saved-show content

R2-005: the existing library accepts an optional scene spatial_path reference.
The save command supplies only the floorplan and path IDs; the engine computes
and stores its geometry fingerprint (path coordinates, ordered participants,
and their lamp/strip placements). Legacy edits omit the field and preserve
an existing saved path; explicit null removes it. Missing paths, changed
geometry and conflicting runtime path overrides refuse saved-scene resolution,
not ordered-lamp fallback. Unrelated floor features need not invalidate a
path. The same resolver serves review, quick play and native HA start_scene.
The existing editor reopens and retains the saved path; a changed path must
be consciously reviewed and saved again. No second renderer or geometry store.

R2-006: the existing saved-scene review returns content_fingerprint (SHA-256,
versioned input contract), also recorded in scene_origin on accepted launch.
It covers scene/zone identity, ordered membership, the resolved authored effect
(including timing and explicit audio source ID), stop policy, resolved path
geometry/positions, enrolled model/firmware/transport descriptions and relevant
model plus individual calibration rows. An unrelated library revision does
not itself change it; the ordinary current library CAS still applies.
Passing expected_content_fingerprint to scene_start or the existing HA
start_scene action checks the resolved content before occurrence consumption,
reservation, state reads or transport acquisition. A mismatched or invalid
fingerprint cannot create a new session. Existing exact-request and durable
one-shot receipt replay semantics remain. No automatic scheduling or launch.
The optional field preserves legacy actions; the owner must explicitly use
it for a frozen rehearsal. It is not a source/image/installation attestation,
physical identity proof beyond existing enrollment, live audio guarantee or
optical acceptance. A separately verified local installation and actual
rehearsal remain required. Geometry hashing cost on NAS is NOT_MEASURED.

R2-010 partial: the primary show editor now includes its own saved-group,
new-group, load-show, save-as-new, update and saved-scene sample controls,
using the existing library operations and renderer. The read-only review
shows the content fingerprint for HA and permits explicit selection of a
reviewed non-audio saved scene whose saved path matches the review. The
following quick-play action transmits the expected fingerprint, not editor
values. A sample is not a complete safety or physical rehearsal. The native
HA timing path, source identity proof, fully creative timeline workflow,
mixed ON/OFF/unchanged draft activation, and real owner acceptance remain
separate. No private floorplan or owner scene is shipped by these changes.


### Review II: freshness and readable primary actions

R2-007: the primary HA panel coalesces known light-state updates into its existing
catalog read (minimum two seconds), with a five-second fallback for registry
changes, unchanged hass objects and clients without a states map. No new timer,
LAN probe or physical command is introduced. Existing floorplan cadence and
standalone/simulation refresh semantics are retained. The time shown is local
receipt time, not the age of HA's underlying physical observation. The primary
panel marks missing/stalled state replies, last-known session count, catalog
receipt and all old values explicitly; a still-running request is not a new
confirmed state. A pending read is not multiplied when it stalls. Reconnect
accepts authoritative state without replaying commands. A saved-scene stop via
existing HA lightcadence.stop_scene is only an alternative when HA can still
reach the engine and resolves a unique session, not a guaranteed independent
emergency path. Browser regressions exercise cached updates, disconnect, stalled
read, reconnect and absence of commands. Native NAS load is NOT_MEASURED.

R2-012: shared primary action backgrounds use a bounded darkened HA accent with
white foreground, including the guided calibration button. A white accent is the
brightest possible result (#666; theoretical contrast 5.74:1), with a fixed
fallback for browsers without color-mix. Important native summary targets use
the existing 44px minimum. Browser assertions measure the actual enabled save
button under the two reviewed blue accents and a white accent. Full theme,
zoom, contrast and owner visual acceptance remain separate.


### Review II: fixed mixed scenes from reviewed drafts

R2-004: explicit publication of an already saved and re-reviewed draft revision
creates a fixed scene and its active zone in one existing local library transaction.
Nominal ON targets (RGB/white) and explicit OFF are separate from unchanged rows;
unchanged identities remain in the saved effect but never become lease participants.
Publication requires matching draft content, revision and review fingerprint plus
native target preflight for a physical candidate. It performs no device or HA
scene writes. A later ordinary scene_start uses the same scene UUID, fingerprint,
lease, recovery journal, output correction, explicit power-only path and restore
as existing scenes; fixed scenes require restore and have no mixer, spatial path
or timed timeline. Generic effect editing cannot overwrite a fixed scene: edit
its draft and publish a new copy. No automatic start, live hardware acceptance or
claim of measured NAS performance. The previous ON-only staging and A/B paths
remain independent. Native HA action uses existing scene_start and stop_scene.


### Review II: render work follows current leases, not stopped history

R2-013: the existing owner map is the authoritative live render index. Preview
and physical runtime tick paths no longer copy historical or STOPPING session
snapshots. Physical admission/stop/restore, idempotency, retained history and
explicit full state responses keep the existing contracts. Pending trial traces
are checked separately so a last-lamp manual handover still finalizes evidence
without falsely claiming restore. Regression fixtures count original snapshot
construction at 0/32/128/512 historical sessions with a live lease and a fenced
STOPPING lease. This is a deterministic work-count regression, not NAS CPU,
network jitter, wall-time or memory-use evidence; full state JSON still retains
history and is not bounded by this change.


### Review II: saved-scene admission diagnostics and replay

R2-015: saved-scene start uses the same scoped, allowlisted admission diagnostics
as direct start. HA returns participant positions only. Settled typed refusals
are replayed by exact request body in the current engine instance without
repeating physical admission; uncertain, changed or in-flight requests do not
become a refusal. Timed occurrence receipts remain consumed. The original
primary panel shows affected lamp names, phase, reason and explicit next
steps locally on the scene page; unknown/malformed errors and later generic
conflicts after an uncertain attempt retain the exact retry fence. No automatic
retry, restart, device conversion or calibration-value inference is added.


### Review II: compact primary workspace on mobile

R2-011: the native primary panel places current session status, pending-request
and stop/recovery actions before navigation, without changing the existing
standalone/simulation workspace ordering. The physical-mode warning has a
permanent concise summary and expandable full limitations. The primary panel
uses compact two-column navigation on small containers, retains 44 CSS pixel
minimum actions, and provides a direct in-page jump to saved light moods from
the overview, including when many rooms or lamps are listed. Selection and
navigation remain read-only. Original bundle browser regressions use 12 rooms,
16 scenes, 390/320 CSS pixel widths and a 2x CSS zoom layout; assert no horizontal
overflow, reachable first room, reachable scene shortcut, focus, disclosure,
explicit stop and zero implicit light commands. These are browser layout
fixtures, not practical HA device acceptance or a real browser zoom claim.


### Primary calibration: explicit next action and uncertain admission

Native primary UI keeps the current comparison request in the same existing
start fence until a confirmed response, a scoped settled refusal, or conscious
discard after checking the lights. It blocks other new commands while that
request is unresolved (explicit stop/recovery remain available), allows only
an explicit retry with identical targets and ID within the same engine
instance, and does not replay a request after restart. The fence is in-memory
for the current panel lifetime, not a durable recovery journal. HA reuses the
existing allowlisted participant-only diagnostics for calibration start.
The guided comparison now displays the next action, lamp names, native vs
RGB white output, and form-only brightness adjustments. The suggested values
remain unqualified, no Kelvin-to-RGB guess or automatic apply is introduced.


### Fixed scenes: explicit revision, stable HA identity

New fixed scenes record the source draft ID/revision and scene key. Opening
Edit in primary playback selects only that exact source, never a name match,
and refuses to replace unsaved edits. A fresh saved and reviewed source may
explicitly replace the linked scene using its existing UUID and incremented
revision. Duplicate default publication and cross-source replacement are
rejected. Current playback and in-flight physical admission block replacement;
no device commands occur. Identical membership reuses the zone; changed
membership allocates a new zone without altering any previous group or floor
references. Old scenes without provenance remain playable and are not guessed
or migrated. Deleted drafts do not invalidate existing saved scenes. Timed
fingerprint checks continue to cover the actual effect and participants.


### Guided multi-light editing

The primary scene designer exposes the existing batch edit and history paths
without requiring expert mode. Selection names and counts are explicit, and
select-all applies only to the current draft. Copying an existing nominal goal
preserves its complete mode/colour/brightness or explicit OFF/unchanged intent.
A separate brightness-only action accepts only valid ON targets for every
selected row; it never silently changes power or fills missing goals. Each
actual batch change is one undo transaction, invalidates the previous review,
and sends no commands. Browser regressions exercise desktop and mobile,
selection boundaries, exact RGB transfer, brightness-only changes, OFF,
undo restoration, unselected CT and zero implicit commands.


### Guided timeline phase workflow

The primary HA panel uses the original timeline model and editor. A compact
chronological overview shows duration, track membership, effect, brightness
and fade durations; sorting the overview does not change composition order.
Phase selection opens the existing inspector. Explicit phase copy at the
track end retains the authored clip fields, and a one-unit symmetric fade
shortcut is bounded to half the clip duration. These are authoring defaults,
not physical safety thresholds. The original undo/redo history handles each
change. For seconds-based non-audio timelines without a spatial path, selecting
a phase start or midpoint stages an exact read-only sample in the existing
engine validation section; it never sends a command until explicit validation.
Beat-based timelines retain the existing manual seconds sample; no new
clock binding or automatic conversion is inferred. No show or library write
is performed by the authoring shortcuts. Original primary desktop/mobile
browser regressions check phase timing, sample payload, undo, and no implicit
commands. Actual optics, hardware and private event composition remain open.


## Device overview and setup classification

The primary HA home view links directly to device management; the existing
additional-tools navigation remains available. The device overview shows its
catalog receipt time and marks stale state on loss of the engine connection.
The primary HA workspace now groups all visible registered light entities by
area, counts configured and unconfigured entries, and provides local text and
status filters. It distinguishes the configured native transport from an
integration-family hint for a missing profile (Yeelight / Tuya Local) or an
as-yet unavailable general HA output adapter. HA state or registry colour-mode
declarations are allowlisted and labelled as such, never assumed device
capabilities or hardware qualification. Shared HA devices are marked for
identity review; related floorplan segments are not separate controls.
No automatic enrollment, credential extraction, device I/O, HA service calls
or configuration writes are performed by this overview. A missing backend
classification remains unknown, and an unavailable engine leaves the last
received overview explicitly stale.


## Installed-UI correction: direct device page and live static control
The primary HA navigation exposes Devices as a permanent main destination and renders a normal page, not a collapsed diagnostic disclosure. Room shortcuts select the intended device search. The same panel bundle is registered at its SHA-256-specific module URL; the legacy no-cache URL remains for installer verification. This prevents a different build from reusing an identical module URL. A running static session exposes a colour palette, custom colour and brightness controls; changes use the same session revision, original lease and restoration journal. No saved preset is changed. Brightness is submitted on release, not every pointer event. Trial, comparison, stale revision, non-static and uncertain transport paths refuse the operation. Native target reports are not optical confirmation. This is a bounded first live-control implementation, not practical acceptance or the complete visual-design overhaul.

### Direct everyday light control (primary HA panel)

The overview initially lists all lamps; room filters remain optional. Selecting a lamp is read-only. For an enrolled available lamp with a valid cached ON target and brightness, changing the color picker, selecting a color preset, or committing the brightness or Kelvin input uses the existing manual request/readback path directly. Dragging only changes the local draft; release/commit sends one request, not a stream. No automatic retry or second writer. If the lamp belongs to a running session, the current target is unknown, or a request is unresolved, retain explicit application or recovery. Selection identity is fenced by entity and engine instance; reselect after a changed binding. This is a source-only UX improvement, not physical or optical qualification.

The primary manual page now offers an inline RGB color wheel with pointer selection, separate accessible hue and saturation sliders, and a warm-to-cool white slider where supported. The native color input remains available for exact input. A confirmed manual change establishes a selection-local target basis; uncertain discard clears it. Changed cached observation requires explicit application rather than silently using an obsolete target. The explicit switch-on action uses the displayed target; selection never turns on a lamp. Existing single-request/readback, lease and recovery gates remain mandatory.

The overview offers explicit on/off actions for known lamp power and one-click activation of saved scenes. A known target can be reused after a confirmed off within the same selection and instance; otherwise the on action opens the existing editor rather than inventing a target. Home power actions refuse session conflicts, recovery, maintenance, stale identity and unresolved commands. The saved-scene action uses the exact rendered library revision and existing admission checks, retaining the review view on conflict or uncertainty. No automatic replay, extra transport, or device/installation action is introduced.

Confirmed overview power actions leave the overview visible; the persistent pending-action link exposes the existing recovery view when readback is uncertain. Re-enabling a selected lamp uses a separately retained known target, not uncommitted editor inputs. Discarding an unresolved manual operation clears the retained target.

The primary overview now supports selection of multiple free enrolled RGB lamps (individually or all eligible lamps in the current room filter). Selection and target edits are read-only; explicit group activation starts one existing static session with the selected participants, color, brightness and restore policy. Live color and brightness reuse the existing session controls, not multiple independent manual commands. Fixed-white and HA-reported dimmers are excluded from this RGB group mode, conflicts and changed identities block activation, no silent subset is started after selection. Uncertain starts retain the same request and expose explicit recovery. No physical qualification is implied.

Mixed groups can include supported fixed-white Yeelight and connected HA-reported dimmers. If any selected member lacks RGB control the group switches visibly to static white [1,1,1], with shared brightness, not a promised uniform Kelvin value. RGB selection is disabled until all participants support it. The same static session and revisioned live brightness update are used; no new writer or protocol. A pending group start is retained across an engine replacement, with replay disabled and explicit inspection/discard. The browser test exercises RGB/fixed-white/dimmer membership, changed binding, exact white target, live dimming and stale-engine recovery.

The overview includes compact room filters and read-only search by lamp/room name. Group bulk selection is explicitly scoped to visible search results. Selected cards have a separate outline; color markers and text distinguish known on/off/unknown state. Eligible on lamps with a known RGB or native CT target expose a card brightness slider. Only a completed gesture submits one existing manual request, bound to the rendered identity and target; unchanged value is a no-op, unknown state and conflicts have no direct slider action. The existing editor remains for full color and white control. Browser regression verifies search, direct dimming without navigation, exact target and no writes on input or unsupported lamps.

The overview now exposes direct color for eligible lamps with a known on RGB target, an inline expandable color wheel and native CT slider for known variable-white targets. All direct adjustments share the same identity/expected-target and no-op checks with brightness, and preserve the other target components. One reusable wheel renderer is shared between the existing manual editor, the overview card, and the group target preparation; selection and group edits remain read-only until activation. Existing manual fallback and pending-request recovery are retained. The wheel has keyboard-accessible hue and saturation controls; the pointer graphic is decorative for assistive technology. No new transport or scene writer.

Scene authoring reuses the existing draft editor: searchable room-filtered lamp selection with explicit visible-only batch selection; selection persists across filters. The current overview group can seed a fresh author selection without changing or saving any scene and without overwriting dirty drafts. Batch RGB/white targets and shared brightness are edited locally in a single undoable history operation, with explicit ON intent and the existing full-matrix review/save/publish checks. The browser test checks exact filtered selection, batch RGB/white values, undo and absence of physical commands.

Guided authoring offers an explicit Save and review action. It saves the existing local draft and queues exactly one read-only review only after matching confirmed save, exact saved value, scene, identity and new library revision; any intervening identity/revision/content change cancels the queued check. Publication remains an explicit, independently gated action. Direct card inputs synchronize live disabled/value properties against the DOM and show concrete control-block reasons. The previous inline color regression is retained with state diagnostics on failure; complete CI still required.

Corrected the render failure behind the locked inline colour control: the overview brightness, overview CT and live session brightness previews formerly replaced textContent of an output containing a Lit dynamic child, destroying Lit's marker. All three now use a marker-free HTML output.value property binding and a shared local preview function. Native slider input is read-only until change; refused/no-op overview changes restore the known target. Browser regression includes successive gestures and actual updateComplete/pageerror checks at all existing desktop/mobile widths, plus cache-to-CT mode and consecutive native CT changes. No admission or recovery checks were removed. Full exact-source CI required.

Owner UX clarification 2026-12-11: colour choice is the action, not an extra Apply step. Free, identity-bound single lamps accept an explicit colour/white/brightness gesture even when the previous colour is unknown or the lamp is off; the shown target brightness is used and the native manual admission/readback contract is unchanged. Running-session transfer remains explicit. White light has named, approximate swatches and a warm-to-cool gradient in both the manual and overview paths; unsupported presets are omitted, fixed white is labelled, exact numeric Kelvin is under advanced settings. Selection and mode tabs do not issue commands. Current gesture commit is still at change/release; continuous drag coalescing and active group interaction remain separate work. Browser qualification required.

Continuous primary single-lamp control: first native input sample is sent immediately, at most one manual request is in flight, one newest target slot replaces intermediate samples, and the next start in a queued burst is delayed to at least 200 ms after the preceding start. Existing confirmed readback and instance/binding/observation checks are retained; uncertain replies discard the queued target, never retry. Navigation and lamp selection cancel queued work. Colour wheel supports pointer drag and keyboard sliders; native colour and brightness input and white gradient use the same serialized path. Overview and running group streaming remain separate; no claim of actual optical smoothness. The browser test holds the first mocked readback while issuing four more inputs, checks the first transmission before release and only the final target after confirmation.

Overview now shares the existing latest-value single-lamp stream instead of a separate writer. The active stream is fenced to home/manual view, exact engine/entry/device/entity/observation; only that lamp's colour and brightness controls stay interactive during its outstanding request. Overview RGB, wheel, brightness and white gradient send on input with one latest target slot and no release confirmation. Selection/power/recovery retain their original safeguards. A fixed-white static playback can dim its unchanged original projected colour rather than requiring it to have started as pure white. Browser regression holds real production panel replies for overview brightness and CT at existing viewport widths, checks immediate first command and final coalesced target. No continuous group implementation yet; physical latency not measured.

Running static group/show control now uses a single bounded revisioned stream: first input starts an update immediately, subsequent inputs replace one latest slot, at least 200 ms between starts inside the stream, and only the exact accepted next session revision and target permit continuation. Scope is the same entry/engine/session, exact participant identities and available enrolled lamps, no pending recovery/maintenance or comparison; navigation/competing commands cancel. No retries after uncertain output or stale revision. Active static RGB groups gain continuous colour wheel and native colour/brightness input; mixed native white/dimmer groups retain exact original linear colour and only brightness is adjustable. The initial group start remains an explicit acquisition/restore transaction, not repeated confirmation for edits. Actual hardware cadence and white-temperature group support are not qualified by this browser change. Browser regressions hold group replies, check immediate first sample and latest-only continuation and uncertain cancellation.

Initial common-light UX: selecting lamps or RGB/white mode does not produce light. The first deliberate colour palette, wheel, native colour or brightness gesture calls the existing exact-selection group-start transaction directly, with restore policy and same pending-request protection. The explicit on button is optional, not an Apply step. Direct controls are disabled when selection/admission guards fail. The first sample starts acquisition; the active live controls appear after confirmation; movement while initial acquisition is pending is not replayed. A group-start response from a changed engine does not clear the pending identity. Mixed fixed-white/dimmer groups remain native white with common brightness; RGB white presets are explicitly labelled RGB, not calibrated native CT. Browser tests cover direct RGB preset and brightness start, read-only selection/mode, blocked rebound and uncertain first gesture.

Native common white: when every selected enrolled lamp declares variable native CT and their ranges overlap, the existing group white tab offers the same named white swatches and warm-to-cool gradient as individual control. Selection alone is read-only. The first deliberate gesture starts one restore-protected white effect; the existing revisioned live stream carries Kelvin and brightness as a single latest-value target, no repeated Apply action. The engine validates native range and original calibration/exclusion constraints before mutation. RGB-only/fixed-white/dimmer mixtures retain the existing brightness-only white fallback, explicitly labelled; no invented common Kelvin or optical claim. Changes preserve the original lease/restore baseline, saved scene and no-replay fence. Native hardware timing and appearance remain unmeasured.

Practical show entry: the primary music page distinguishes currently active, waiting and lost sources with explicit per-source show preparation; no capture or playback control is inferred. A new primary music show requires a live signal at start (existing sessions retain the engine's loss fallback); selecting a source only opens the existing show editor. Primary show white authoring uses the existing visual white choice, with numeric Kelvin under advanced details and original engine compatibility validation. The editor explains common start prerequisites. Existing standalone contracts and source/lease/recovery fences remain; actual digital input provisioning and real synchronization require separate evidence.

Practical show composition: the overview can stage a new unsaved show from its exact selected free lamps, reusing an existing uniquely matching zone (ordered identity) where available. It carries the selected white/RGB target and brightness, resets only the unsaved editor, and keeps RESTORE as default. No output, storage write or alternate renderer. A changed participant blocks this entry. Saved-group selection is available before effect editing; music sources are reachable directly from the show editor. The primary start hint is singular, leaving identity alerts intact, and stale or incompatible spatial paths block new starts instead of advertising readiness. Original server and transport validation remain mandatory; no installed runtime acceptance inferred.

Saved music playback now selects an explicit live source on the ordinary saved-scene page, without replacing editor values or starting an unsaved effect. The choice is transient and revision/instance bound, loss blocks a new start, and an uncertain command retries the identical original payload. A reviewed persistent non-audio seconds-based one-shot restore timeline can produce an owner-local HA action with explicit ISO start, lateness and occurrence ID; the existing clock-review arithmetic displays the nominal cue times. No automation, schedule, library, device output or real audio capture is created by planning. Changing the saved revision hides the plan. Real HA scheduling, actual digital signal and optical timing remain separately accepted.

## Reuse existing device knowledge (Product First, 12 December)

The native catalog projects existing HA registry identities, HA cached states and the current enrolled engine transport profiles in one synchronous request-local snapshot after the engine read. No discovery, new device polling, second persisted catalog or guessed capability. Commands that need only visible registry membership use the identity projection instead of building every lamp's state/metadata. Count all light siblings once, including hidden/disabled entities, and reuse the exact same dimmer binding contract. HA dimmer preparation is bounded by the actual distinct registry selection, not an artificial 256-participant limit; it does not activate or write devices. The device page distinguishes declared HA modes from actual configured LightCadence controls, displays existing calibration profile provenance and places numeric native CT ranges in technical details. Native fixed-white and HA static-only restrictions are explicit. Availability, admission, live restore and optical acceptance remain separate. Known capability data is not a fresh readback.


### Direct adjustment in the explicitly started calibration session

The German primary calibration view stages all values before Start. In a
running pair, a completed colour/white/brightness control gesture, fine RGB
change, or deliberate guided-point choice sends one revision-bound
calibration_adjust through the original parent command path. Identical accepted
targets are not sent again. Slider samples are staged until the change event;
no per-sample command queue or background retry is introduced. An incomplete
response does not record a measurement, start another session, save a profile,
or bypass the existing transport-generation and Tuya readback fences. Explicit
stop retains the same restore baseline. Standalone English calibration retains
its explicit Apply workflow. Browser regression covers no command before Start,
revisioned adjustment, stale/current Tuya readback, duplicate target and stop.


### Direct music start from a saved group

The primary Music view offers an explicit start for an existing compatible
light group and an active PCM source, using the original start/restore path.
Opening the list is read-only. The new unsaved audio-spectrum session uses a
visible 50% initial brightness, independent of hidden editor values. The
instance, library revision, group participant identities, live source and
participant availability are checked again at dispatch. A missing participant,
lease, recovery hold, or incompatible dimmer/fixed-white fixture blocks the
whole quick start rather than silently dropping a lamp; the normal editor is
still available. No music capture or persistent scene mutation occurs on
selection. Browser regression covers start, exact original payload, stop and
an unavailable group; actual optical/audio synchronization is separate.

### Owner regression: isolated uncertain manual light requests

An uncertain manual request is retained by its enrolled device identity, rather than globally disabling other individual lamps. Changing the editor selection parks the exact request and its original entity binding. The affected light remains blocked until its original request is explicitly checked or discarded; other individual lamps remain available. No automatic replay, no new device output path, and no removal of recovery or maintenance fences. Multi-device admission continues to respect outstanding manual requests. The browser regression injects a lost response on A, successfully controls B, and checks A using its identical original request. The original source of the real lost response is not yet established; hardware acceptance remains open.

### Read-only late manual receipts and bounded HA timeout

The existing periodic state snapshot carries the newest manual request receipt per enrolled device (pending, confirmed or unconfirmed). A matching confirmed receipt for the same request ID, operation, engine instance and HA entity binding clears the exact local outstanding request without resending the command. Invalid brightness readback, older or unrelated receipts, pending and unconfirmed outcomes do not clear it. The original request ledger and device reservation remain authoritative. The HA bridge allows ten seconds for manual physical requests only (three native two-second transactions plus overhead); other budgets remain unchanged. Tests cover a held native write and read-only state snapshots, unchanged old-ID replay, brightness receipt identity, a delayed real HA runtime bridge request and late browser confirmation with zero extra writes. No actual lamp latency or optical outcome inferred.
