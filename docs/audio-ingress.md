# Local PCM audio analysis

The existing engine accepts explicitly opened local streams through its authenticated
loopback API. No capture permission, audio hardware, player integration, cloud or
recording is enabled automatically. A local adapter must provide signed 16-bit
little-endian mono PCM at 48 kHz, 2048 samples per frame. This is a v1 wire format,
not a limit on lamp count, show duration or output cadence. The optional
`python -m engine.lightcadence_engine.pcm_sender --token-file LOCAL_FILE --name NAME`
reads authorized raw PCM from stdin; it never opens capture devices or plays audio.
Do not supply private audio to CI or commit local tokens.

Each source has a server-issued ID and instance fence, ordered sample-clock
sequence, no queued raw audio, current feature snapshot, source loss and conservative
beat/BPM estimate. Hann-window NumPy real FFT produces RMS bass/mid/treble.
The shared session renderer uses the selected source once per session tick.
Different zones can use independent sources. Loss fades into a low static spatial
color state; explicit close removes the source. Silence does not invent beats.
The existing HA state bridge exposes only features, not PCM, and the responsive
panel offers a source selector and analysis status.

The initial timing uses sequence-derived source time and engine arrival freshness;
it is not a synchronized playback clock. Actual latency, music tempo accuracy,
capture connectors, resampling, Sendspin/Music Assistant, WASAPI and Android
permissions remain to be qualified. No real audio capture or lamp operation has
been tested. Generated tones and onsets test the original DSP and HTTP/render path.

## Explicit Linux digital monitor or microphone adapter

On the same Linux host/monotonic clock domain as the engine, with an existing
PulseAudio or PipeWire Pulse-compatible server and installed `parec`, an owner
can choose a concrete already authorized source. The adapter does not install
packages, enumerate devices automatically, change routing, or run inside HA.
Use `pactl list short sources` locally to identify the source. For a monitor:

```sh
python -m engine.lightcadence_engine.pulse_capture --token-file LOCAL_FILE --name NAME --kind pulse_monitor --device EXPLICIT_SINK.monitor
```

For a microphone, use `--kind pulse_microphone --device EXPLICIT_SOURCE`.
Run only after the owner's capture authorization. The selected source is
converted by the existing audio server to mono s16le 48 kHz; no additional
engine dependency, container privileges, socket mount or public port.
See https://manpages.debian.org/bookworm/pulseaudio-utils/parec.1.en.html for
parec options. No captured PCM is written to disk. Ctrl-C ends capture.
The capture reader keeps only the latest frame for HTTP; it drops superseded
frames rather than letting a slow HTTP connection build a queue. Sequence gaps
reset onset analysis. The server rejects stale/future/backward read timestamps,
uses read-time freshness for fade and exposes read-to-engine delay and smoothed
transport jitter. This is a same-host pipe-read clock, not a hardware timestamp;
PulseAudio/PipeWire internal buffers, sound output latency and optical lamp
latency are excluded. No actual source or playback-clock qualification yet.
A remote Windows/Android adapter, Sendspin presentation clock and real hardware
measurements require additional work; the original stdin wire format is unchanged.

## Native HA local music file

The primary Musik view now accepts an explicitly selected local audio file and plays it on the current browser device. It adapts the already tested workbench WebAudio decoding and latest-frame PCM algorithm to the original authenticated HA/loopback ingress. Selection alone opens nothing. Explicit playback decodes at 48 kHz, mixes current 2048 samples to mono s16le, sends at most one outstanding frame, skips old frames, and does not send the filename or original file. The browser file limit is 64 MiB; decoded buffers over 256 MiB are rejected after decoding (not a guarantee of decoder memory use). HA admin authentication, exact engine instance and one connection-owned source, strict frame size/sequence, no token to browser, and one expiring browser_file source per engine are required. No generic forwarding or public engine port. Browser disconnect, suspended playback or request failure stops the local player where observable; source inactivity fades to existing ambient and retires the source after five seconds on the next snapshot, open or frame, even after an uncertain open/close. Other local audio adapters are unaffected. No new lamp command or automatic show starts; select the live source in the existing show or saved playback. No recording by LightCadence, microphone permission, remote Cast capture, automatic speaker routing, or verified playback clock/optical alignment. Synthetic browser and HA tests do not establish use of the owner's speakers or lamps.

Browser-local file playback is conservatively available only on local-looking HA addresses (loopback/private or link-local IP, unqualified host, .local, .home.arpa). This is a UI guard, not a verified network route or an additional API authentication mechanism. Use the actual trusted LAN connection and do not route selected audio over a remote proxy/relay. The existing HA connection transports the current frames; LightCadence does not add its own cloud service. The browser gives up waiting on an audio RPC after three seconds and never retries a frame or opens a replacement automatically. A late underlying HA transport response is not a new authorization, and an uncertain source expires. The global session bar offers a direct route back to the file player while the source is known. A native generated bass tone now validates the original DSP bands through the actual HA bridge.

### New-start freshness, compact spectrum and block-clock tempo

A new physical or preview audio show requires an active PCM source at the existing freshness boundary, including digital silence. Waiting, lost and missing sources are refused. Physical admission checks before capture, after capture and immediately before publishing a new session. The exact already admitted request is a historical receipt, not a new start; its idempotent check remains available after source loss. Running sessions retain the existing fallback fade and do not manufacture beats. Read-only saved-scene samples still identify fallback rather than measured light.

The onset stability gate remains the median-based interval consistency check; BPM is calculated from the duration of consecutive intervals to reduce PCM block rounding error. An implicit standalone one/two-device spectrum now exposes all three bands within the existing brightness ceiling. Its initial layout is frozen on admission; explicit spatial paths, nested layers, and default groups with three or more devices retain their existing mapping. No stored definitions are changed. Tests use synthetic PCM and loopback transport only, not a claim of optical or playback synchronization.

## Windows DJ Line-In (DirectShow, explicit input)

For an external DJ mixer/controller, connect an appropriate line-level output
to an actual PC line input or USB audio interface. A headphone/microphone jack
is not automatically a line input. Keep the master playback path independent.

The optional `ha_line_input.py` adapter uses Python 3.12+, websockets 16.x and
an existing FFmpeg executable with DirectShow. Select the Windows recording
device explicitly; no playback, recording, discovery, automatic reconnect or
light commands occur. Example (replace the address and device with your own):

```powershell
python -m pip install "websockets==16.0"
& "C:\ffmpeg\bin\ffmpeg.exe" -hide_banner -list_devices true -f dshow -i dummy
python "$HOME\Downloads\ha_line_input.py" --ha "https://192.168.0.10:8123" --ffmpeg "C:\ffmpeg\bin\ffmpeg.exe" --device "Line In (USB Audio)"
```

Use a trusted local TLS certificate matching the IP, or explicitly opt in to
`--allow-insecure-lan` for HTTP only on a trusted isolated LAN (the admin token
is transmitted unencrypted there). The token is entered in a hidden prompt
and not stored. Start the adapter first; in LightCadence → Musik choose
Line-In (DJ-Audio), a configured light group and Farbshow or Beat-Akzente.
Mixed groups require explicit consent to leave white-only lights unchanged.
Stop the light session to restore its original state and Ctrl+C to close the
source. Source loss fades to ambient; no predicted beats or automatic replay.
Audio arrival is not a verified presentation clock; optical synchronization
and real Windows capture remain separate practical acceptance.

## DJ quick operation and measured line-input response

The explicit line-input source uses a dedicated measured onset analysis.
A bass envelope is the anchor when bass is present; positive, independently
thresholded mid/high transients can establish an onset on bass-poor audio.
Only observed onsets trigger an effect. Estimated tempo tolerates up to two
plausible missing intervals in a predominantly regular train, for display
only. A sequence gap resets the estimator. This does not predict beats or
establish optical synchronization. The raw three FFT RMS bands remain
unchanged; line-input light response applies a fixed square-root compression
above a small amplitude floor, with zero preserved and no cross-band copying.
The music panel displays this response and exposes raw band dBFS in tooltips.
Synthetic 136 BPM mixed-band reference and counterexamples are regression
fixtures, not a recording or measurement of any owner's music.

For a connected DJ line input, directly select free configured colour lamps
or room buttons on Musik (even when saved groups exist), set the brightness
ceiling and choose Beat-Akzente or Farbshow. Running music sessions expose
relative live intensity and stop on the same page. Direct selection is
ephemeral; no group, scene or preset is saved. Native stop restores according
to the existing session and ownership policy. No changes to unrelated views.
