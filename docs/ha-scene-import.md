# Read-only native HA scene import

The admin-only native scene browser reads registry scene identities and loaded
HomeAssistantScene definitions (isolated version-sensitive platform adapter,
qualified only on the tested HA runtime). No activation, file reads or writes,
or current lamp-state inference. Vendor scenes without a native definition,
dynamic scenes, missing/disabled/hidden/unregistered lights, nonlight members,
ambiguous modes and device effects are not silently approximated.

Complete explicit nonblack RGB and positive brightness, explicit supported Kelvin
and positive brightness, and explicit OFF are importable. HS remains review-only
because conversion does not establish native equivalence. Physical mode requires
every member to be enrolled. No partial imports. Device-specific transport and
restore capability are still checked when playback is explicitly requested.

Inspect, review, and explicitly import a new independent local zone and preset
in one library CAS transaction. Pure RGB retains the compatible layered static
format; mixed RGB/Kelvin/OFF uses the existing fixed mixed-static scene format.
OFF is power-only, not a black RGB frame. All imports preserve restore policy.
HA source registry ID and normalized definition fingerprint record original
provenance, not a live link. Recheck definition and current library revision/
engine instance before saving. No HA service call, scene mutation or automatic
start; existing LightCadence presets are never overwritten.
