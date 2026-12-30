"""Explicit, directed Yeelight LAN state authority for the existing Chroma runtime.

The discovery reply binds the configured identity to the configured TCP endpoint.
This is device-reported LAN identity, not cryptographic authentication. No
network scans, cache fallback, speculative retries or per-frame TCP operations.
Default deployment remains preview-only.
"""
import asyncio
from contextlib import asynccontextmanager, contextmanager
from collections import deque
from colorsys import hsv_to_rgb
from dataclasses import dataclass, replace
import json
from math import isfinite
import re
import socket
from time import monotonic

from .chroma import ChromaV2Adapter, _srgb, _unique_pairs, scene_parameters
from .calibration import native_ct_command
from .effects import LightTarget, linear_channel
from .enrollment import ChromaProfile, Observation
from .runtime import PhysicalRuntime
from .output import CapacityDeferred
from .sessions import DeviceState

_SEARCH = b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1982\r\nMAN: "ssdp:discover"\r\nST: wifi_bulb\r\n\r\n'
_PROPERTIES = ["power", "bright", "rgb", "color_mode", "flowing", "music_on"]
_ID = re.compile(r"0x[0-9a-fA-F]{1,16}")
# Public normal-LAN quota; max restore sequence = fresh read + transaction
# (read, set_scene, set_power) + independent verification read.
DEVICE_TCP_LIMIT = 144
CONNECTION_TCP_LIMIT = 60
CONTROL_HEADROOM = 5


class LanStateError(OSError):
    """Safe error without device-provided content, addresses or identifiers."""


class LanDisconnected(LanStateError):
    """EOF or known closed normal TCP connection, not invalid protocol data."""


class NativeQuotaError(LanStateError):
    """Correlated native quota rejection, not a local capacity denial."""


class LocalQuotaDeferred(LanStateError, CapacityDeferred):
    """Local rolling-window refusal, distinct from a native quota response."""


class NativeCommandBudget:
    """One bounded rolling TCP attempt ledger per explicitly bound device.

    Reserve an entire state transaction before I/O, charge actual attempts
    (including uncertain delivery), release only unused capacity. Continuous
    output leaves room for the original worst-case restore path.
    """
    def __init__(self, external_reserve, clock=monotonic):
        if type(external_reserve) is not int or not 0 <= external_reserve <= DEVICE_TCP_LIMIT-CONTROL_HEADROOM:
            raise ValueError("invalid explicit external TCP reserve")
        self.external_reserve = external_reserve
        self.clock = clock
        self.attempts = deque()
        self.reserved = 0
        self.rejected = 0
        self.native_quota_rejections = 0
        self.last_native_quota_at = None
        self.admission_rejected = 0

    def note_native_quota(self):
        self.native_quota_rejections += 1
        self.last_native_quota_at = self.clock()

    def admission_hold_seconds(self):
        if self.last_native_quota_at is None:
            return 0.
        return max(0., 60. - (self.clock() - self.last_native_quota_at))

    def require_admission(self, count):
        # A new show/manual command is optional; a stop/recovery is not.
        # This is not a diagnosis of a firmware lockup or a scheduled retry.
        if self.admission_hold_seconds() > 0:
            self.admission_rejected += 1
            raise NativeQuotaError("new native admission held after device quota rejection")
        self.require(count)

    @property
    def limit(self):
        return DEVICE_TCP_LIMIT-self.external_reserve

    def _prune(self):
        now = self.clock()
        while self.attempts and now-self.attempts[0] >= 60.:
            self.attempts.popleft()
        return now

    def require(self, count, *, continuous=False):
        self._prune()
        limit = self.limit-(CONTROL_HEADROOM if continuous else 0)
        if len(self.attempts)+self.reserved+count > limit:
            self.rejected += 1
            # Only committed attempts have a known expiry. Do not infer a
            # deadline from in-flight reservations, or delay explicit state
            # transactions. The continuous caller must check again at expiry.
            needed = len(self.attempts)+count-limit
            if continuous and 0 < needed <= len(self.attempts):
                raise LocalQuotaDeferred("local aggregate TCP command budget exhausted",
                                         self.attempts[needed-1]+60.)
            raise LanStateError("local aggregate TCP command budget exhausted")

    @contextmanager
    def reserve(self, count, *, continuous=False):
        self.require(count,continuous=continuous)
        remaining = count
        self.reserved += count
        def consume():
            nonlocal remaining
            if remaining <= 0:
                raise LanStateError("native transaction exceeded its reservation")
            now = self._prune()
            self.attempts.append(now)
            self.reserved -= 1
            remaining -= 1
        try:
            yield consume
        finally:
            self.reserved -= remaining

    def snapshot(self):
        self._prune()
        return {"window_seconds":60,"native_device_limit":DEVICE_TCP_LIMIT,
                "native_connection_limit":CONNECTION_TCP_LIMIT,
                "local_limit":self.limit,"external_reserve":self.external_reserve,
                "external_traffic_observed":False,"control_headroom":CONTROL_HEADROOM,
                "continuous_limit":self.limit-CONTROL_HEADROOM,
                "attempts":len(self.attempts),"reserved":self.reserved,
                "remaining":self.limit-len(self.attempts)-self.reserved,
                "rejected":self.rejected,
                "native_quota_rejections":self.native_quota_rejections,
                "admission_hold_seconds":self.admission_hold_seconds(),
                "admission_rejected":self.admission_rejected}


@dataclass(frozen=True, slots=True)
class LanBinding:
    profile: ChromaProfile
    lan_id: str
    tcp_port: int = 55443
    discovery_port: int = 1982
    external_reserve_per_minute: int = 0

    def __post_init__(self):
        if (not isinstance(self.profile, ChromaProfile)
                or not isinstance(self.lan_id, str)
                or not _ID.fullmatch(self.lan_id)):
            raise ValueError("explicit Yeelight protocol identity required")
        if self.profile.transport == "yeelight_tcp" and self.profile.port != self.tcp_port:
            raise ValueError("TCP output endpoint must match the state binding")
        if type(self.external_reserve_per_minute) is not int or not 0 <= self.external_reserve_per_minute <= DEVICE_TCP_LIMIT-CONTROL_HEADROOM:
            raise ValueError("invalid explicit external TCP reserve")
        for port in (self.tcp_port, self.discovery_port):
            ChromaV2Adapter(self.profile.device_id, self.profile.host, port)


def _decode(power, brightness, rgb):
    if power not in ("on", "off") or not 1 <= brightness <= 100 or not 0 <= rgb <= 0xffffff:
        raise LanStateError("invalid RGB state")
    return DeviceState(power == "on", LightTarget(
        linear_channel(rgb >> 16), linear_channel(rgb >> 8 & 255), linear_channel(rgb & 255), brightness / 100))


def _decode_ct(power, brightness, kelvin, profile):
    if (power not in ("on", "off") or not 1 <= brightness <= 100
            or not profile.ct_min_kelvin <= kelvin <= profile.ct_max_kelvin):
        raise LanStateError("invalid CT state")
    return DeviceState(power == "on", LightTarget(1, 1, 1, brightness / 100), kelvin)


def _decode_hsv(power, brightness, hue, saturation):
    """Preserve native integer H/S/brightness, not an RGB roundtrip.

    The existing journal HSV string stores hue / per-mille saturation /
    per-mille value. For this identity-bound Yeelight profile the latter
    is the independent native brightness. The RGB target is only an
    approximate display/render representation; the raw integer state is
    the restoration authority. Tuya interpretation remains unchanged.
    """
    if (power not in ("on","off") or any(type(v) is not int for v in (brightness,hue,saturation))
            or not 1<=brightness<=100 or not 0<=hue<=359 or not 0<=saturation<=100):
        raise LanStateError("invalid native HSV state")
    rgb = hsv_to_rgb(hue/360,saturation/100,1.)
    native = f"{hue:04x}{saturation*10:04x}{brightness*10:04x}"
    return DeviceState(power=="on",LightTarget(
        *(linear_channel(round(v*255)) for v in rgb),brightness/100),native_hsv=native)


def _state_parameters(state, profile):
    if not isinstance(state, DeviceState):
        raise ValueError("invalid device state")
    if state.native_hsv is not None:
        if not profile.yeelight_hsv_snapshot:
            raise ValueError("native HSV state not enrolled")
        hue,sat,bright = (int(state.native_hsv[i:i+4],16) for i in (0,4,8))
        if sat%10 or bright%10:
            raise ValueError("native HSV state not exactly representable")
        if _decode_hsv("on" if state.power else "off",bright//10,hue,sat//10) != state:
            raise ValueError("native HSV snapshot inconsistent")
        return ["hsv",hue,sat//10,bright//10]
    if state.kelvin is None:
        if profile.white_kelvin is not None:
            raise ValueError("explicit CT state required")
        rgb, bright = _encode(state)
        return ["color", rgb, bright]
    if profile.ct_min_kelvin is None:
        raise ValueError("CT not enrolled")
    bright = round(state.target.brightness * 100)
    if _decode_ct("on" if state.power else "off", bright, state.kelvin, profile) != state:
        raise ValueError("CT state not exactly representable")
    return ["ct", state.kelvin, bright]


def _encode(state):
    if not isinstance(state, DeviceState) or state.kelvin is not None or state.native_hsv is not None:
        raise ValueError("invalid RGB state")
    t = state.target
    rgb = 0
    for channel in (t.red, t.green, t.blue):
        rgb = rgb * 256 + round(_srgb(channel) * 255)
    bright = round(t.brightness * 100)
    # Never report a quantized state as an exact original-state restoration.
    if not 1 <= bright <= 100 or _decode("on" if state.power else "off", bright, rgb) != state:
        raise ValueError("state not exactly representable by RGB LAN protocol")
    return rgb, bright


def _capabilities(raw, binding):
    if len(raw) > 8192:
        raise LanStateError("oversized discovery reply")
    try:
        lines = raw.decode("ascii").split("\r\n")
        if lines[0] != "HTTP/1.1 200 OK":
            raise ValueError
        headers = {}
        for line in lines[1:]:
            if not line:
                continue
            key, value = line.split(":", 1)
            key = key.strip().lower()
            if key in headers:
                raise ValueError
            headers[key] = value.strip()
        p = binding.profile
        if (headers["id"].lower() != binding.lan_id.lower()
                or headers["model"] != p.model or headers["fw_ver"] != p.firmware
                or headers["location"] != f"yeelight://{p.host}:{binding.tcp_port}"
                or not ({"get_prop", "set_scene", "set_power"} |
                        ({"set_ct_abx"} if p.ct_min_kelvin is not None else set())) <= set(headers["support"].split())):
            raise ValueError
    except (KeyError, ValueError, UnicodeError):
        raise LanStateError("discovery identity or capabilities mismatch") from None


class _Connection:
    def __init__(self, reader, writer, before_call=None, on_native_quota=None):
        self.reader, self.writer = reader, writer
        self.request_id = 0
        self.before_call = before_call
        self.on_native_quota = on_native_quota

    async def call(self, method, params):
        if self.before_call is not None:
            self.before_call()
        self.request_id += 1
        data = {"id": self.request_id, "method": method, "params": params}
        self.writer.write(json.dumps(data, separators=(",", ":")).encode("ascii") + b"\r\n")
        await self.writer.drain()
        while True:
            raw = await self.reader.readline()
            if not raw:
                raise LanDisconnected("LAN connection closed")
            if not raw.endswith(b"\r\n"):
                raise LanStateError("incomplete LAN response")
            try:
                obj = json.loads(raw, object_pairs_hook=_unique_pairs)
            except (ValueError, UnicodeError, RecursionError):
                raise LanStateError("invalid LAN response") from None
            if not isinstance(obj, dict):
                raise LanStateError("invalid LAN response")
            if obj.get("method") == "props" and "id" not in obj:
                continue  # unsolicited state is not a response or confirmation
            if type(obj.get("id")) is not int or obj["id"] != self.request_id:
                raise LanStateError("LAN request rejected or response uncorrelated")
            error = obj.get("error")
            if ("result" not in obj and isinstance(error, dict)
                    and type(error.get("code")) is int and error["code"] == -1
                    and error.get("message") == "client quota exceeded"):
                if self.on_native_quota is not None:
                    self.on_native_quota()
                raise NativeQuotaError("device reported native TCP quota rejection")
            if "error" in obj or not isinstance(obj.get("result"), list):
                raise LanStateError("LAN request rejected or response uncorrelated")
            return obj["result"]

    async def state(self, profile):
        ct = profile.white_kelvin is not None
        properties = (["power", "bright", "rgb", "ct", "color_mode", "flowing", "music_on"]
                      if profile.dual_mode else
                      ["power", "bright", "ct", "color_mode", "flowing", "music_on"] if ct else _PROPERTIES)
        if profile.yeelight_hsv_snapshot:
            # One correlated read; no extra command or probe. RGB/CT may
            # legitimately leave the HSV fields empty.
            properties = properties + ["hue","sat"]
        result = await self.call("get_prop", properties)
        if len(result) != len(properties) or not all(isinstance(v, str) for v in result):
            raise LanStateError("incomplete LAN state")
        if profile.dual_mode:
            power, bright, rgb, kelvin, mode, flowing, music = result[:7]
            ct = mode == "2"
            color = kelvin if ct else rgb
        else:
            power, bright, color, mode, flowing, music = result
        # Distinguish modes using the same single correlated get_prop.
        # Never normalize an unknown original or interrupt an external writer.
        if flowing not in ("0","1") or music not in ("0","1"):
            raise LanStateError("invalid native mode flags")
        if flowing == "1" and music == "1":
            raise LanStateError("native flow and music mode active")
        if flowing == "1":
            raise LanStateError("native flow mode active")
        if music == "1":
            raise LanStateError("native music mode active")
        if mode == "3":
            if not profile.yeelight_hsv_snapshot:
                raise LanStateError("native HSV state not supported")
            hue,sat = result[7:]
            if not all(re.fullmatch(r"[0-9]{1,3}",v) for v in (bright,hue,sat)):
                raise LanStateError("invalid native HSV state")
            return _decode_hsv(power,int(bright),int(hue),int(sat))
        if mode not in ("1","2"):
            raise LanStateError("unknown native color mode")
        if mode != ("2" if ct else "1"):
            raise LanStateError("native color mode not enrolled")
        if not re.fullmatch(r"[0-9]{1,3}", bright) or not re.fullmatch(r"[0-9]{1,8}", color):
            raise LanStateError("invalid LAN state")
        if ct:
            return _decode_ct(power, int(bright), int(color), profile)
        return _decode(power, int(bright), int(color))

    async def apply(self, method, params):
        if await self.call(method, params) != ["ok"]:
            raise LanStateError("LAN write not acknowledged")


class YeelightLanStatePort:
    """Fresh directed discovery + low-rate TCP transactions, no HA cache.

    Readback is a separate device query through read(), not the write ACK.
    All connections are short-lived to avoid occupying HA's TCP client quota.
    A failure is propagated, never retried automatically. External LAN races
    and spoofing remain possible; hardware acceptance is separate.
    """

    def __init__(self, bindings, *, timeout=2.0, clock=monotonic):
        bindings = tuple(bindings)
        if (not bindings or any(not isinstance(b, LanBinding) for b in bindings)
                or isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not isfinite(timeout) or timeout <= 0):
            raise ValueError("invalid LAN bindings or timeout")
        for key in (lambda b: b.profile.device_id, lambda b: b.profile.ha_registry_id,
                    lambda b: int(b.lan_id, 16), lambda b: (b.profile.host, b.tcp_port)):
            if len({key(b) for b in bindings}) != len(bindings):
                raise ValueError("duplicate LAN binding")
        self._bindings = {b.profile.device_id: b for b in bindings}
        self._locks = {d: asyncio.Lock() for d in self._bindings}
        self._timeout = timeout
        self._ct_allowed = None
        self._budgets = {b.profile.device_id:NativeCommandBudget(b.external_reserve_per_minute,clock) for b in bindings}

    def set_ct_guard(self, guard):
        self._ct_allowed = guard

    def _binding(self, profile):
        b = self._bindings.get(profile.device_id)
        if b is None or b.profile != profile:
            raise LanStateError("profile not explicitly bound")
        return b

    def budget(self, profile):
        self._binding(profile)
        return self._budgets[profile.device_id]

    def budget_snapshot(self, profile):
        return self.budget(profile).snapshot()

    def maintenance_did_matches(self, profile, did):
        # Numeric protocol identity, not IP or name. No network operation.
        return type(did) is int and 0 < did <= 0xffffffff and int(self._binding(profile).lan_id,16) == did

    def check_capacity(self, profile, operation):
        # Admission includes the original snapshot plus a full stop/restore;
        # OFF comparison also has one read/power/readback transaction.
        needed = {"start":1+CONTROL_HEADROOM,"off_start":4+CONTROL_HEADROOM,"manual":CONTROL_HEADROOM}[operation]
        self.budget(profile).require_admission(needed)

    async def _probe(self, b):
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            # Devices may send discovery replies from a different UDP port.
            # Keep the request directed and filter by the configured source IP
            # before applying the existing full identity/capability fence.
            deadline = loop.time() + self._timeout
            await loop.sock_sendto(sock, _SEARCH, (b.profile.host, b.discovery_port))
            while loop.time() < deadline:
                raw, peer = await loop.sock_recvfrom(sock, 8193)
                if peer[0] != b.profile.host:
                    continue
                _capabilities(raw, b)
                return
            raise TimeoutError("directed discovery deadline expired")

    @asynccontextmanager
    async def _transaction(self, profile, commands):
        binding = self._binding(profile)
        async with self._locks[profile.device_id]:
            try:
                with self.budget(profile).reserve(commands) as consume:
                    async with asyncio.timeout(self._timeout):
                        await self._probe(binding)
                        reader, writer = await asyncio.open_connection(
                            profile.host, binding.tcp_port, family=socket.AF_INET, limit=8192)
                        try:
                            yield _Connection(reader, writer, consume,
                                              self.budget(profile).note_native_quota)
                        finally:
                            writer.close()
                            await writer.wait_closed()
            except (OSError, TimeoutError, ValueError) as exc:
                if isinstance(exc, LanStateError):
                    raise
                raise LanStateError("LAN transaction unavailable or invalid") from None

    async def read(self, profile):
        async with self._transaction(profile,1) as conn:
            state = await conn.state(profile)
        return Observation(profile.device_id, profile.ha_registry_id, profile.model,
                           profile.firmware, profile.snapshot_mode(state), state)

    async def power_off(self, profile, original):
        """Power only, conditional on the captured complete state; never set_scene."""
        async with self._transaction(profile,2) as conn:
            current = await conn.state(profile)
            if current == replace(original,power=False):
                return True
            if current != original or not current.power:
                return False
            await conn.apply("set_power", ["off","sudden",0])
            return True

    async def write(self, profile, state):
        return await self.write_checked(profile, state, None)

    async def write_checked(self, profile, state, validate):
        # Reject unsupported/quantized manual targets without touching the device.
        params = _state_parameters(state, profile)
        async with self._transaction(profile,3) as conn:
            current = await conn.state(profile)
            if validate is not None:
                observed = Observation(profile.device_id, profile.ha_registry_id, profile.model,
                                       profile.firmware, profile.snapshot_mode(current), current)
                if validate(observed) is not True:
                    return False
            if current == state:
                return True
            if not state.power and not current.power:
                # Do not flash an already-off lamp to change hidden attributes.
                return False
            if (state.power or current.target != state.target or current.kelvin != state.kelvin
                    or current.native_hsv != state.native_hsv):
                # An OFF target can still require set_scene first. Guard the
                # actual energizing command, not just the final power flag.
                if params[0] == "ct" and self._ct_allowed is not None and not self._ct_allowed(profile.device_id, (params[1], params[2])):
                    return False
                await conn.apply("set_scene", params)
            if not state.power:
                await conn.apply("set_power", ["off", "sudden", 0])
            return True


class YeelightTcpOutput:
    """Explicit normal-LAN output, not music mode or a Chroma fallback.

    One persistent directed connection per acquired device. No per-frame state
    query or command retry. Explicit coordinator recovery may prove a fresh
    connection against exact native state after a classified transient fault. The normal protocol has a 60/minute
    per-connection command quota; reserve the full rolling minute before sending.
    Other clients and state transactions also count toward the device-wide quota.
    """
    def __init__(self, profile, authority, clock):
        if profile.transport != "yeelight_tcp":
            raise ValueError("normal TCP profile required")
        self.profile = profile
        self.authority = authority
        self.clock = clock
        self.connection = None
        self.attempts = deque()
        self.last = None
        self._ack_state = None
        self._ack_command = None
        self._attempt_state = None
        self._failed_command = None
        self._recoverable = False
        self.external_state = False

    def _disconnect(self):
        if self.connection is not None:
            # The output coordinator drains the in-flight request before close.
            # No future command is scheduled here.
            self.connection.writer.close()
            self.connection = None
        self.last = None

    def close(self):
        self._disconnect()
        self._ack_state = self._ack_command = self._attempt_state = self._failed_command = None
        self._recoverable = self.external_state = False

    def recovery_deadline(self):
        if not self._recoverable or self._ack_state is None:
            return None
        now = self.clock()
        budget = self.authority.budget(self.profile)
        budget._prune()
        while self.attempts and now-self.attempts[0]>=60.:
            self.attempts.popleft()
        needed = len(budget.attempts)+budget.reserved+1-(budget.limit-CONTROL_HEADROOM)
        local_due = budget.attempts[needed-1]+60. if 0<needed<=len(budget.attempts) else now
        connection_due = self.attempts[0]+60. if len(self.attempts)>=CONNECTION_TCP_LIMIT else now
        return max(now+15.,now+budget.admission_hold_seconds(),local_due,connection_due)

    async def recover(self, current):
        """Read-only new connection; use exactly the enrolled endpoint and state.
        No command can be issued here other than get_prop. No retry on doubt.
        """
        if not current() or not self._recoverable or self._ack_state is None:
            return False
        p = self.profile
        binding = self.authority._binding(p)
        conn = None
        self._recoverable = False
        try:
            async with self.authority._locks[p.device_id]:
                budget = self.authority.budget(p)
                if budget.admission_hold_seconds():
                    return False
                # Preserve all original rolling attempts, reserve stop headroom.
                with budget.reserve(1, continuous=True) as consume:
                    async with asyncio.timeout(self.authority._timeout):
                        if not current():
                            return False
                        await self.authority._probe(binding)
                        if not current():
                            return False
                        reader, writer = await asyncio.open_connection(
                            p.host, binding.tcp_port, family=socket.AF_INET, limit=8192)
                        conn = _Connection(reader, writer, consume, budget.note_native_quota)
                        if not current():
                            return False
                        # Count the read in both device and connection budgets.
                        now=self.clock()
                        while self.attempts and now-self.attempts[0]>=60.:
                            self.attempts.popleft()
                        if len(self.attempts)>=CONNECTION_TCP_LIMIT:
                            return False
                        self.attempts.append(now)
                        observed = await conn.state(p)
                        if not current():
                            return False
                        if observed not in (self._ack_state, self._attempt_state):
                            self.external_state = True
                            raise LanStateError("recovery state changed externally")
                        self._ack_state = observed
                        self.connection, conn = conn, None
                        self.connection.before_call = None
                        # The failed command is never replayed, even if a fresh
                        # frame requests the identical value. A changed target
                        # may be sent normally after a new render.
                        if observed == self._attempt_state:
                            self._ack_command = self._failed_command
                        self.last = self._ack_command
                        self._attempt_state = None
                        return True
        except LanStateError as exc:
            if str(exc) in ("native flow mode active","native music mode active",
                            "native flow and music mode active"):
                self.external_state = True
            raise
        finally:
            if conn is not None:
                conn.writer.close()

    async def acquire(self):
        if self.connection is not None:
            raise LanStateError("TCP output already acquired")
        binding = self.authority._binding(self.profile)
        async with self.authority._locks[self.profile.device_id]:
            async with asyncio.timeout(self.authority._timeout):
                await self.authority._probe(binding)
                reader, writer = await asyncio.open_connection(
                    self.profile.host, binding.tcp_port, family=socket.AF_INET, limit=8192)
                self.connection = _Connection(reader, writer,
                                              on_native_quota=self.authority.budget(self.profile).note_native_quota)
        self.last = None
        self._ack_state = self._ack_command = self._attempt_state = self._failed_command = None
        self._recoverable = self.external_state = False
        # Keep the rolling local attempt history across acquisitions; never
        # treat reconnect as a way to bypass command quotas.

    def terminal_failure(self):
        return self.connection is None or self.connection.writer.is_closing()

    async def maintain(self):
        if self.terminal_failure():
            if self._ack_state is not None and self.connection is not None:
                self._disconnect()
                self._recoverable = True
            raise LanDisconnected("TCP output unavailable; explicit stop required")

    async def send_frame(self, frame):
        await self.maintain()
        if frame.device_id != self.profile.device_id:
            raise LanStateError("frame does not match enrolled device")
        from .effects import KelvinTarget
        p = self.profile
        if isinstance(frame.target, KelvinTarget) and (p.ct_min_kelvin is None or
                not p.ct_min_kelvin <= frame.target.kelvin <= p.ct_max_kelvin):
            raise LanStateError("native Kelvin frame outside enrolled range")
        ct = native_ct_command(frame.target, p.white_kelvin)
        if ct is None:
            method, params = "set_scene", scene_parameters(frame.target)[:3]
        else:
            k, level = ct
            method, params = (("set_scene", ["ct", k, level]) if level
                              else ("set_power", ["off", "sudden", 0]))
        command = (method, params)
        if command == self.last or command == self._failed_command:
            return False
        if method == "set_scene":
            expected = (_decode("on",params[2],params[1]) if params[0] == "color"
                        else _decode_ct("on",params[2],params[1],p))
        else:
            expected = replace(self._ack_state,power=False) if self._ack_state is not None else None
        now = self.clock()
        while self.attempts and now - self.attempts[0] >= 60.0:
            self.attempts.popleft()
        if len(self.attempts) >= CONNECTION_TCP_LIMIT:
            raise LocalQuotaDeferred("normal TCP local command quota reached",self.attempts[0]+60.)
        # A local quota denial is not a failed wire write and does not close
        # the persistent connection. An attempted wire write is never refunded.
        with self.authority.budget(p).reserve(1,continuous=True) as consume:
            consume()
            self.attempts.append(now)
            self._attempt_state = expected
            try:
                async with asyncio.timeout(self.authority._timeout):
                    await self.connection.apply(method, params)
            except BaseException as exc:
                self._recoverable = isinstance(exc,(TimeoutError,ConnectionError,LanDisconnected,NativeQuotaError))
                self._failed_command = command
                self._disconnect()
                raise
        self.last = self._ack_command = command
        self._failed_command = None
        self._ack_state = expected
        self._attempt_state = None
        return True


def compose_lan_candidate(bindings, *, enabled=False, timeout=2.0, journal=None, ha_profiles=(), ha_authority=None):
    """Explicit composition for future owner-approved use; opens no sockets.

    No change to the installed preview CLI or HA service routing.
    """
    if enabled is not True:
        raise ValueError("physical candidate requires explicit opt-in")
    bindings = tuple(bindings)
    port = YeelightLanStatePort(bindings, timeout=timeout)
    def transport(profile, clock):
        if profile.transport == "yeelight_tcp":
            return YeelightTcpOutput(profile, port, clock)
        return ChromaV2Adapter(profile.device_id, profile.host, profile.port, clock=clock)
    return PhysicalRuntime([b.profile for b in bindings]+list(ha_profiles), port, enabled=True, journal=journal,
                           transport_factory=transport,ha_authority=ha_authority)
