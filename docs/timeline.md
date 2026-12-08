# Timeline Studio, initial seconds-based editing

Timeline is another immutable Effect in the existing scene, zone, session and
lease pipeline. A track contains an ordered list of clips. Tracks and clips
are composited in listed order, bottom to top, using the existing linear-light
over/add/max rules. Overlap plus fade envelopes permits layered transitions
without a second device writer. Each clip starts its effect clock at its own
start, with duration, fade-in/out and opacity keys (linear, hold, smooth;
outgoing curve on each key). Keys outside the clip or non-increasing times
are rejected. Audio clips share one explicitly selected live source; persisted
templates never store live source IDs. Spatial coordinates are frozen at start.
Timeline duration is the latest clip end. Looping wraps on server monotonic
time; one-shot playback goes dark at end and retains leases until explicit Stop
so the existing restore/hold/off rules remain authoritative. No automatic replay.
The UI exposes track/clip/key editing and a proportional visual time ruler;
playhead telemetry is server-derived. Pause/resume and explicit seek are
revisioned, instance-fenced session actions. The same lease remains owned;
the monotonic timeline clock freezes on pause and resumes from the frozen
position. Audio-reactive targets freeze the latest band values on pause
and use current live bands after resume; seek does not seek external audio.
Old queued frames are invalidated by generation; an already-submitted
physical frame cannot be recalled, and transport submission is not optical
confirmation. A seek to the end of a looping timeline wraps to zero.
One-shot end still requires Stop. No per-track target masks, tempo/marker
maps, recorded audio or hardware synchronization claimed.


## Target masks and optional end action

A layer or timeline track can omit its devices field to target the entire
selected zone or specify a nonempty ordered list of stable registry IDs.
Masks cannot reference outside the chosen zone; the union of actual layers
or nonempty tracks must cover the selected devices. Validation happens
before device I/O or lease acquisition. Changes to a stored zone that would
invalidate a scene are rejected. Detach still removes the actual lease; a
mask cannot re-enroll a detached lamp. Missing masks in existing presets
retain their previous semantics. Clip-local masks are not supported.

The optional auto_end flag is valid only on a non-looping timeline. Default
remains the previous dark target and explicit Stop. With auto_end enabled,
the monotonic end (including a seek while playing or resume at the end)
fences queued output and initiates the existing stop policy once. Pause at
the end does not release the lease until resumed. HOLD retains the last
submitted light state, not a guaranteed optical state at the exact endpoint.
RESTORE/OFF require the original confirmed stop/readback path; an uncertain
stop remains STOPPING and can only be retried explicitly. Already submitted
frames and external LAN/HA clients are not fenced by the local engine.
Preview only releases virtual leases. No new hardware evidence.

## Local review candidate files

The existing panel opens an explicitly inactive candidate JSON in browser memory. A selected candidate must have a complete unique participant list, exact current primary registry identities, complete explicit track masks, restore policy and physical_admission=false. No partial filtering or implicit variant selection. The original effect-template review validates the remapped complete definition and exact duration before replacing the existing editor; no start, save, HA scene write or scheduler. Review the zone and save explicitly using the original library actions. Registry ID takes precedence over an old entity name; an unresolved stable ID never falls back to another entity. The original compatibility/preflight, lease, manual handover and stop contracts remain authoritative. Private file content never enters repository fixtures. The existing scene draft preparation also accepts already prepared unbound original/target matrices with unchanged original evidence.

Receiver transfer includes the exact qualified local candidate parser and document-replacement/selection fixes. The native simulation-specific 104-clip persistence and restart paths were subsequently reconciled; both current routes retain the shared simulation implementation and regression suite. No owner composition or physical admission; performance NOT_MEASURED.

## Inactive source clock review

When a local candidate provides `art_direction.suggested_wall_clock_start`,
the import dialog derives each original marker and nominal end at the explicit
source offset, checking real calendar dates, strict marker order, bounds,
clock-labelled marker agreement and one-shot auto-end RESTORE. A missing
suggestion is not guessed; invalid or already-bound suggestions are marked
blocked. This is purely browser-local source arithmetic, not an engine clock
check or an installed schedule. The candidate effect alone follows the original
engine review path; art metadata is not sent. Editing the staged timeline does
not change the original source clock report. No tolerance or occurrence ID is
chosen, and no physical admission or optical timing is implied. Fixed offset
arithmetic does not model timezone transitions; validate the actual local clock
and zone before separately authorized use. Original browser regression covers
positive marker and end arithmetic, disagreement, impossible date, looping
candidate, selection changes and zero network commands during clock review.

## Unsaved timeline frame rehearsal

An optional elapsed-seconds sample on the existing effect-template review
renders the exact unsaved definition with the original engine. It shares the
saved-scene nominal/calibrated row projection, with ordered device positions
only; spatial paths and audio timelines need separate review. Invalid or
out-of-duration samples are refused. No session, transport read/write,
occurrence receipt or library change. One explicit sample per request, no
polling or automatic playback. The UI invalidates the report on edits,
selection, sample time or library/engine change. Review of a single frame is
not a whole-show optical, safety or transport qualification. Original tests
exercise pre-cue, cue boundaries, end, invalid values and zero device I/O.

## Owner-local full candidate render audit

The existing native decoder and renderer can review all variants of an inactive
local JSON or explicit ZIP member without constructing a runtime, transport or
library. From an independently verified source checkout or sealed engine image
with its existing dependencies, use:

```sh
python -B -m engine.lightcadence_engine.timeline_review /absolute/local/candidates.json --sha256 FULL_INPUT_SHA256
```

Optional `--member` selects a ZIP member, never extracts files. Optional
`--reference /absolute/local/reference.zip --reference-member EXACT_MEMBER --reference-sha256 FULL_REFERENCE_SHA256`
uses the existing verified synthetic reference reader; all three options must
be supplied together. Unresolved or stable real registry IDs are not rebound
by name; related aliases are not participants. Without a reference the audit
checks source keys only. It samples each device at its clip/fade/keyframe and
marker boundaries, neighboring points and interval midpoints, converting beat
positions using the native tempo map. It prints only variant ordinals, counts,
nominal aggregate brightness, digests and pass/block status. A failed variant
is never omitted or silently reduced. No files written, no physical output,
no optical evidence, no calibration or live audio, no exhaustive continuous-time
safety guarantee. The browser source-clock review now refuses beat-based
markers rather than confusing beats with elapsed seconds. Synthetic tests only;
actual private candidate bytes remain owner-local. Performance NOT_MEASURED.

## Qualified source transfer, 8 December 2026

Donor CHAT 5ba807a5db5ea5d952b3a2130a1bd77145e09dd8: exact push 48115103825, all 16 engine-core steps passed, 231 engine and 28 browser tests, zero artifacts. Receiver AGENT parent e45ab87585ca3cc897e662a166254e0bb50a16c3: exact push 48099066541 passed. Transfer 17 explicit compatible donor blobs; each existing receiver file matches the previously reconciled CHAT baseline e22b67acfadddf59f6c6c53a21ad09f87e247682, and both added files were absent on both baseline and receiver. Keep receiver-specific calibration, HA action, deployment and quota documentation and native HA runtime assertions unchanged; retain receiver timeline provenance and append three qualified review sections. Receiver exact CI still required; no physical acceptance, private input, new task, release or installation. Independent second review and physical performance remain OPEN / NOT_MEASURED.

## Full-duration native synthetic timeline regression

Both qualified branches at 5ba807a5db5ea5d952b3a2130a1bd77145e09dd8 and
58cd3bfb5282e7057d722754ae2f9428f7ab023e passed their exact 16-step CI
48115103825 and 48118322880 (231 engine, 28 browser, zero artifacts each).
The existing browser 104-clip persistence fixture is complemented by native
simulation playback: 4 tracks x 26 clips, 900 authored seconds, two and 15
synthetic primary participants, exact masks, two-layer opacity arithmetic,
individual brightness calibration, original OFF/CT/RGB states, read-only
review, monotonic wall-clock-jump fence, explicit manual OFF at second 300,
automatic RESTORE at 900 and occurrence refusal after a library restart.
Each authored integer second runs the original runtime/renderer/output worker;
expected submissions 900 per retained participant, 301 for the detached one.
The normal simulation constructor keeps its original real-time defaults;
clock injection is only used by the native regression. No new UI or production
clock control, no physical sessions or sockets, no owner composition. Fractional
boundary checks remain read-only, not continuous-time proof; no actual 900-second
wall-clock test, optical acceptance or NAS performance measurement. Exact CI
pending, independent second review OPEN.

### Exact qualification and practical handoff

Donor 3460c6c4fb015a8850f6513ac0bc017366ad2b23, push 48121760757, 16/16 steps, 232 engine tests (including the full-duration original simulation regression), 28 browser tests, zero artifacts. Receiver 58cd3bfb5282e7057d722754ae2f9428f7ab023e previously passed 48118322880. Transfer exact two compatible code/test blobs and retain existing timeline provenance. Receiver CI required. Further generic offline stress tests are not a prerequisite for separately approved practical acceptance: use existing verified local installation and recovery evidence, inspect exact currently running source and reconcile the protected previous bundle before any update. Start with previously accepted hardware scope, expand explicit participants only after local identity/capability and exclusive handover verification; use original calibration/scene/session paths. No new device, installation, scene write or automatic maintenance authorization. Actual NAS status, physical synchronization, optical calibration, owner observation, independent second review and private composition acceptance remain OPEN. No private data in Git.
