# Explicit Home Assistant saved-scene actions

The existing physical candidate configuration exposes `lightcadence.start_scene`
and `lightcadence.stop_scene`. Use the saved scene UUID shown in the library.
No existing HA scene is modified or imported, and no entity is automatically
exposed to Google Home. Preview engines reject physical actions. Direct user
actions require an active administrator; HA-owned automation context is supported
as with the original cooperating lamp actions.

Example automation action (replace the illustrative UUID with an actual saved
scene ID at installation time):

```yaml
action: lightcadence.start_scene
data:
  scene_id: "00000000-0000-4000-8000-000000000000"
```

For audio effects, supply `audio_source_name` matching exactly one live source.
For a spatial path supply both `floorplan_id` and `path_id`. Otherwise the zone's
stored order is used. The engine validates the whole-library revision, resolves
the saved effect and stop policy, and rejects stale or mismatching selections
before device admission. The original output coordinator owns all writes.
No automatic retry is performed on a failed or uncertain request. Successful
same-instance replay of the original engine request returns the existing session
without reacquiring devices, including after that session stopped.

Stop using `lightcadence.stop_scene` with the same scene UUID. Only a session
explicitly started from that scene can match; no match is a no-op, multiple
matches require individual session control. Stopping still works after a scene
was edited/deleted; provenance belongs to the launched session. Manual detach,
recovery and stop policy are unchanged. Panel quick starts are independent
editor launches, not saved-scene actions. No actual hardware validation yet.


## Absolute-time one-shot scene launch

The existing `lightcadence.start_scene` action accepts three optional fields **together**:
`start_at` (timezone-aware ISO 8601), `latest_start_seconds` (owner-selected nonnegative finite tolerance, strictly shorter than the timeline), and `occurrence_id` (owner-selected stable identity shared by alternative scenes for one event).
Use an explicitly configured HA time trigger at the desired start; this does not install an automation or pre-arm a future event. An early request is rejected without consuming the occurrence. A late request outside its window is rejected, never restarted from zero. The server maps the supplied absolute start to its existing monotonic timeline at admission, rechecks the deadline after physical preparation, and uses the existing renderer and lease/restore path. A clock-locked timeline cannot be paused or sought; Stop, individual manual takeover and other sessions remain available. No relative clock shift from client reconnects or a subsequent wall-clock correction. A trusted host clock at admission is required; this is not optical synchronization or clock-quality measurement.

Only non-looping auto-end timelines with a healthy persistent library are accepted. Before attempting admission, the engine creates a durable exclusive local occurrence receipt keyed by the canonical UTC instant and occurrence ID. A failed or uncertain attempt is intentionally consumed, not replayed; a new request ID, process restart or alternative scene with the same occurrence does not authorize replay. Same-instance identical successful requests return the existing session. No automatic resume after restart; existing recovery rules apply to interrupted device state. Keep the receipt with the protected owner-local library; no scene or HA configuration is written by this timing feature. This first implementation does not pre-arm schedules or decide a user's allowed lateness, and no hardware timing is qualified by synthetic tests.

The primary saved-scene page can select a currently live audio source for a saved audio scene and submit the original instance/revision-fenced scene_start request. The reviewed saved-show editor can prepare the existing absolute-time HA action as selectable text for a persistent, compatible seconds-based, non-audio one-shot restore timeline with explicit markers. The operator supplies a full ISO date/offset, permitted lateness and shared occurrence identity; nominal cue times are calculated from the saved timeline. No automation or time trigger is installed, no implicit source selection, no real-time clock check or hardware proof. Recheck the HA timezone and exact date/time trigger before separately authorized activation.
