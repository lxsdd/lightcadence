# Spatial workspace, first vertical delivery

The same engine library contains floorplans (one named floor per object), with
meter dimensions, point lamps, path strips, polygons for rooms/furniture/zones,
wall/opening lines and zone-linked effect paths. No hardcoded home geometry.
Zone shapes do not create walls. Paths are open polylines; strips remain one
physical device (arc-length midpoint), not invented independently controllable
segments. Height/elevation, polygon topology checks and multi-floor show paths
are future work.

The engine projects each placed lamp to the nearest point along the selected
effect path and normalizes its cumulative arc length. Missing placements prevent
selection of that path; no arbitrary ordering fallback. Existing session starts
carry these explicit positions, so subsequent geometry edits cannot change a
running show. Multiple paths per zone are supported. Edits never send lamp
commands. Each floor is a revisioned library object; existing v1 files without
floorplans are migrated in memory and persisted on the next explicit save.
Storage and permissions are unchanged.

The responsive SVG editor is part of the same HA panel. Drafts are local until
explicit save; stale library revisions cannot overwrite another client's edits.
Use pointer drawing/vertex movement or numeric coordinates; keep room polygons
and separate functional zones. Real Companion/HA and device acceptance pending.

## View and geometry editing

The SVG view has local zoom (fit through 32x), an explicit pan mode for pointer/touch and directional keyboard-accessible buttons, and a meter grid whose spacing adapts to scale. The view does not change saved coordinates, revision, undo history or active sessions. Pointer coordinates use the current SVG inverse screen transform; panning uses the transform captured at gesture start. Fit resets only the view. No wheel interception. Selected geometry names and vertices can be edited, including insertion of segment midpoints and removal down to the minimum valid vertex count. Point lamps remain single points. All geometry changes use the existing draft undo/redo and explicit save. This is still 2D, without independent LED segments, topology validation or physical calibration.


## Local schematic import

The original floor editor accepts a local SVG and a confirmed position-review JSON with schematic_svg_units, measured=false, matching viewBox, furniture paths and confirmed devices. Use an explicit positive meters-per-SVG-unit factor; no measured dimensions are inferred. The source scale remains recorded. Inspect the shape list and map every shape by 1-based index to room, zone, furniture, wall, opening, effect_path, or explicit ignore (decoration or duplicated furniture). Only simple rect, polygon, polyline, line and straight M/L/H/V/Z paths are supported; flatten transforms, curves and nested viewports explicitly. Active SVG is rejected; raw SVG is never inserted. HTML previews are not imported or executed. Map each entity to a unique current HA registry ID, including related_entity_ids; aliases share a placement, and only its primary light belongs to imported zones. Point positions remain points; a strip requires explicitly confirmed points and kind strip. Draft preparation sends no command; Save floor atomically creates the floor and any new zones, or refuses conflicting names/members, invalid geometry, or stale library revision. Existing zones with identical membership can be reused; no existing scene is changed. Saved data is owner-local. The floor can select a shape's lights in the original show controls, without starting a show. The cache display is distinct from engine targets; refresh while the floor is open, RGB swatches and numeric Kelvin/HS/brightness are HA cached observations, not photometry. Missing/unavailable entities remain distinguishable. Real source SVG compatibility and physical acceptance are separate.


Related entity groups are explicit and consistent across saved floors. A related entity cannot acquire an independent LightCadence lease or be calibrated/manual-controlled independently; native scene import flags related targets for review rather than silently translating them. Existing saved scenes/zones are not rewritten. Editing a floor containing a related group requires stopped sessions and no pending admission/recovery. Other HA or vendor controls are not intercepted. In physical mode the spatial catalog can show cached states for non-enrolled registry lights; only enrolled primary targets may be used for control. Select on floor is an explicit mode, separate from drawing and panning, with keyboard-accessible shape selection; the event only populates the existing controls. RGB and HS swatches visualize cached color; CT stays numeric, not an optical measurement.


## Imported registry identity review

Local schematic JSON rejects duplicate decoded object keys. Optional per-row
`registry_id` and parallel `related_registry_ids` must exactly match the current
catalog (no fallback to names or reassigning an entity ID). Legacy entity-only
source rows remain supported, but every resolved primary/related registry ID
and entity ID must be explicitly reviewed before a new imported floor can save.
Unavailable registered lights remain valid geometry; this is not physical
identity verification. Existing zones must match ordered membership, not merely
sets, and case-ambiguous imported zone names are rejected. The browser fences
the review against the current draft identities, engine instance and library
revision. The authenticated HA bridge independently verifies exact live registry
identity coverage before forwarding a new source-scale floor save; review
metadata is stripped rather than persisted as a parallel identity store.
No device command, automatic name match, scene write or real household data.

## Inactive scene matrix editing history

The existing private scene-draft editor has browser-local Undo/Redo for target,
name and registry-binding changes, a single reversible restore of all original
targets in the selected scene, and filters for changed targets or unresolved /
stale bindings. Review and save still cover the complete matrix, not the
filtered rows. Each effective edit invalidates the displayed review; history
navigation never restores an old projection. The latest 40 local edit snapshots
are retained to bound browser memory; this is not a lamp or scene limit.
An explicit save/reload clears local history and uses the existing revisioned
engine library as the sole persistent authority. Undoing back to the saved
value is clean; an unsaved imported draft still requires an explicit save.
No device command, HA scene write or automatic persistence is added.

## Unscaled source review before a floor draft

The existing local import area accepts the mapping JSON as a file or text and
can display the validated source geometry in original SVG units without a
metric scale or any HA registry records. Both source review and actual import
use the same structural parser. The view consists only of safe numeric
vertices and escaped labels; imported markup is not rendered. It is not a
library draft, has no generated registry bindings or metric dimensions, and
cannot be saved or used for light selection. Source changes invalidate the
review. The usual explicit scale, live registry resolution, ordered zone
membership, identity confirmation and revision fences still apply to actual
import and save. No owner data is included in source or CI fixtures.
