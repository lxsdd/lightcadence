"""Real pinned HA runtime, real config flow and authenticated WebSocket test.

Only synthetic registry entries and test users; runs in a private, internal Docker network
container with a disposable configuration. Never loads a real light platform.
"""
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import ClientSession, web
from homeassistant import bootstrap, loader, runner
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.const import __version__ as HA_VERSION

from engine.lightcadence_engine.server import create_app
from engine.lightcadence_engine.runtime import PhysicalRuntime
from engine.lightcadence_engine.library import ProjectLibrary
from engine.lightcadence_engine.enrollment import ChromaProfile, Observation
from engine.lightcadence_engine.yeelight_lan import _decode
from test_yeelight_lan import ChromaPeer

TOKEN = "synthetic_only_" + uuid4().hex
PORT = 17842
HA_PORT = 18123
ROOT = Path(__file__).resolve().parents[1]


async def auth(session, token):
    ws = await session.ws_connect(f"http://127.0.0.1:{HA_PORT}/api/websocket")
    assert (await ws.receive_json())["type"] == "auth_required"
    await ws.send_json({"type": "auth", "access_token": token})
    assert (await ws.receive_json())["type"] == "auth_ok"
    return ws


async def command(ws, msg_id, kind, **kwargs):
    await ws.send_json({"id": msg_id, "type": kind, **kwargs})
    result = await ws.receive_json(timeout=10)
    assert result["id"] == msg_id and result["type"] == "result", result
    return result


async def issue_token(hass, name, group):
    user = await hass.auth.async_create_user(name, group_ids=[group])
    refresh = await hass.auth.async_create_refresh_token(user, client_id="http://localhost/")
    return hass.auth.async_create_access_token(refresh)


class SyntheticStatePort:
    def __init__(self, ids):
        self.states = {d: _decode("on", 60, 0xff0000) for d in ids}
        self.writes = []

    async def read(self, profile):
        return Observation(profile.device_id, profile.ha_registry_id, profile.model,
                           profile.firmware, "rgb", self.states[profile.device_id])

    async def power_off(self, profile, original):
        from dataclasses import replace
        expected=replace(original,power=False)
        current=self.states[profile.device_id]
        if current == expected: return True
        if current != original: return False
        self.writes.append((profile.device_id,expected))
        self.states[profile.device_id]=expected
        return True

    async def write(self, profile, state):
        self.writes.append((profile.device_id, state))
        self.states[profile.device_id] = state
        return True


def quota_cache_regression():
    from custom_components.lightcadence.quota_maintenance import collect_samples,parse_did
    from datetime import timezone
    from types import SimpleNamespace as N
    now=2_000_000_000
    state={"communication_budgets":{"a":{},"b":{}},
           "calibration_bindings":{d:{"model":"color4","firmware":"2.1.7_0039"} for d in ("a","b")}}
    native=N(domain="yeelight",disabled_by=None,data={"id":"0x1234"},unique_id="0x00001234")
    registry={"light.a":N(id="a",domain="light",platform="yeelight",disabled=False,hidden=False,config_entry_id="entry")}
    config=N(async_get_entry=lambda key:native if key=="entry" else None)
    row=N(did=0x1234,reachable=True,model="yeelink.light.color4",firmware="2.1.7_0039",
          checked=datetime.fromtimestamp(now-30,timezone.utc),life_s=45*86400,last_restart=None)
    records={0x1234:row}
    provider=N(data=records,_states=records,settings=N(prevent=False,repair=False),
               _acting=False,last_update_success=True,_parallel=N(_value=4),_lock=N(locked=lambda:False))
    def collect(at=now):
        return collect_samples(state,registry,config,provider,at)
    mode,rows,samples=collect()
    assert mode=="diagnostic_only" and rows=={"a":"provider_reported","b":"native_registry_unbound"}
    assert samples=={"a":{"ha_registry_id":"a","miio_did":0x1234,"model":"color4",
                        "firmware":"2.1.7_0039","uptime_seconds":45*86400,"observed_at":now-30}}
    assert collect(now+1000)[2]==samples
    for obj,attr,value,expected in (
        (provider.settings,"prevent",True,"autonomous_restart_enabled_or_unknown"),
        (provider.settings,"repair",True,"autonomous_restart_enabled_or_unknown"),
        (provider,"_acting",True,"restart_activity_unknown_or_active"),
        (provider._lock,"locked",lambda:True,"restart_activity_unknown_or_active"),
        (provider,"_lock",None,"restart_activity_unknown_or_active"),
        (provider._parallel,"_value",3,"provider_poll_active_or_unknown"),
        (provider,"last_update_success",False,"provider_cache_unavailable"),
        (native,"unique_id","0x99","native_identity_ambiguous"),
        (row,"did",999,"provider_device_unbound"),
        (row,"reachable",False,"provider_device_unreachable"),
        (row,"model","another","provider_model_or_firmware_mismatch"),
        (row,"firmware","other","provider_model_or_firmware_mismatch"),
        (row,"life_s",True,"provider_uptime_unknown"),
        (row,"last_restart",datetime.fromtimestamp(now-20,timezone.utc),"provider_restart_after_observation"),
        (row,"checked",datetime.fromtimestamp(now+1,timezone.utc),"provider_clock_invalid"),
        (row,"checked",datetime.fromtimestamp(now),"provider_uptime_unknown")):
        old=getattr(obj,attr)
        setattr(obj,attr,value)
        _,status,empty=collect()
        assert status["a"]==expected and empty=={},(attr,status)
        setattr(obj,attr,old)
    for value in (True,None,-1,0,2**32,"0x100000000"," 1","1.0","",[], "0x0"):
        assert parse_did(value) is None
    assert parse_did("0x00001234")==4660
    from custom_components.lightcadence.quota_maintenance import build_fleet_plan,project_fleet_plan
    from datetime import timedelta
    def evidence(status,life,age=20,source="provider_did_matched_reported"):
        return {"uptime_status":status,"reported_uptime_seconds":life,"sample_age_seconds":age,
                "sample_source":source,"provider_status":"provider_reported",
                "reboot_authorized":False,"maintenance_blockers":["restart_not_authorized"]}
    rows={"first":evidence("reported_maintenance_due",49*86400),
          "second":evidence("reported_maintenance_due",45*86400),
          "overflow":evidence("reported_overflow_window",4294968),
          "stale":evidence("stale",49*86400,901),
          "forged":evidence("reported_maintenance_due",49*86400,20,"caller_reported"),
          "low":evidence("reported_below_preventive_threshold",1),
          "other":evidence("risk_unestablished",123)}
    result={"quota_maintenance_review":{"automatic_restart_enabled":False,"devices":rows},
            "maintenance_holds":[{"device_id":"first"}],
            "maintenance_attempts":[{"device_id":"second","binding_matches":True,
                                     "outcome":"verified","dispatched_at":now-60}]}
    clock=datetime.fromtimestamp(now,timezone.utc).replace(hour=4)
    facts={d:{"observed_at":int(clock.timestamp())-r["sample_age_seconds"]} for d,r in rows.items()}
    facts["first"].update(reported_power="off",native_ha_entry_loaded=True)
    facts["second"].update(reported_power="on")
    plan=build_fleet_plan(result,facts,clock)
    assert plan["preventive_review_order"]==["first","second"],plan
    assert plan["overflow_attention"]==["overflow"] and plan["counts"]["unknown"]==2,plan
    assert plan["window_open"] and not plan["automatic_restart_enabled"]
    assert "native_ha_writer_loaded" in plan["devices"]["first"]["blockers"]
    assert "external_guard_manual_path_unfenced" in plan["devices"]["first"]["blockers"]
    assert "another_or_existing_maintenance_hold" in plan["devices"]["first"]["blockers"]
    assert "maintenance_history_unresolved_or_cooldown" in plan["devices"]["second"]["blockers"]
    assert "cached_power_not_off" in plan["devices"]["second"]["blockers"]
    assert not build_fleet_plan(result,facts,clock+timedelta(hours=2))["window_open"]
    assert plan["devices"]["stale"]["seconds_until_rollover_if_continuous"] is None
    # SH-QA-01: actual observation expiry, not review age; mixed fresh/stale.
    stamp=int(clock.timestamp())
    fixtures={"old":evidence("reported_maintenance_due",49*86400,899),
              "boundary":evidence("reported_maintenance_due",48*86400,900),
              "new":evidence("reported_maintenance_due",45*86400,0)}
    fs={d:{"observed_at":stamp-r["sample_age_seconds"],"reported_power":"off",
           "provider_reported_immune":True} for d,r in fixtures.items()}
    rp=build_fleet_plan({"quota_maintenance_review":{"automatic_restart_enabled":False,"devices":fixtures}},fs,clock)
    assert project_fleet_plan(rp,stamp)["counts"]["preventive_due"]==3
    one=project_fleet_plan(rp,stamp+1)
    assert one["preventive_review_order"]==["old","new"] and one["expired_observations"]==1,one
    two=project_fleet_plan(rp,stamp+2)
    assert two["preventive_review_order"]==["new"] and two["expired_observations"]==2,two
    assert two["counts"]["unknown"]==2 and two["devices"]["old"]["sample_age_seconds"]==901
    assert two["devices"]["old"]["reported_power"]=="unknown"
    assert not two["devices"]["old"]["provider_reported_immune"]
    assert two["devices"]["old"]["seconds_until_rollover_if_continuous"] is None
    assert "observation_expired" in two["devices"]["old"]["blockers"]
    assert project_fleet_plan(rp,stamp+900)["preventive_review_order"]==["new"]
    for invalid in (stamp-1,stamp+901):
        try:
            project_fleet_plan(rp,invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid review clock accepted")
    assert rp["counts"]["preventive_due"]==3 and rp["devices"]["old"]["reported_power"]=="off"
    # The HA loopback roundtrip may itself cross the sample expiry boundary.
    delayed=build_fleet_plan({"quota_maintenance_review":{"automatic_restart_enabled":False,"devices":fixtures}},fs,clock+timedelta(seconds=2))
    assert delayed["preventive_review_order"]==["new"],delayed
    print("PASS_QUOTA_GUARD_CACHE_BINDING_AND_POLL_FENCES_AND_FLEET_PLAN_AND_OBSERVATION_EXPIRY")


async def quota_monitor_regression(hass):
    from custom_components.lightcadence.quota_monitor import QuotaMonitor,EVENT
    from time import time
    events=[]
    arrived=asyncio.Event()
    def listener(event):
        events.append(event.data)
        arrived.set()
    remove=hass.bus.async_listen(EVENT,listener)
    provider=SimpleNamespace(entry_id="synthetic-provider",runtime_data=object())
    calls=[]
    count=[1]
    fail=[False]
    clock=[int(time())]
    async def collector(_hass,_client):
        calls.append(True)
        if fail[0]:
            raise ValueError("synthetic stale review")
        return {"instance_id":"synthetic","provider_status":"diagnostic_only",
                "fleet_plan":{"mode":"diagnostic_plan_only","automatic_restart_enabled":False,
                    "reviewed_at":clock[0],"window_open":False,"counts":{"preventive_due":count[0]},
                    "preventive_review_order":["synthetic"] if count[0] else [],
                    "overflow_attention":[],"devices":{"synthetic":{
                        "classification":"preventive_due","observed_at":clock[0]-899,
                        "sample_age_seconds":899,"reported_power":"off","provider_reported_immune":False,
                        "seconds_until_rollover_if_continuous":123,"blockers":["restart_not_authorized"]}} if count[0] else {}}}
    monitor=QuotaMonitor(hass,object(),collector,clock=lambda:clock[0])
    monitor._provider=lambda:provider
    try:
        monitor.start()
        monitor.request()
        monitor.request()
        async with asyncio.timeout(5):
            await arrived.wait()
        assert len(calls)==1 and len(events)==1,(calls,events)
        assert monitor.snapshot("synthetic")["fleet_plan"]["counts"]["preventive_due"]==1
        clock[0]+=1
        assert monitor.snapshot("synthetic")["fleet_plan"]["counts"]["preventive_due"]==1
        clock[0]+=1
        assert monitor.snapshot("synthetic")["fleet_plan"]["counts"]["preventive_due"]==0
        assert monitor.snapshot("synthetic")["fleet_plan"]["expired_observations"]==1
        assert len(calls)==1
        clock[0]-=3
        assert monitor.snapshot("synthetic")["status"]=="stale_review"
        clock[0]+=1
        assert monitor.snapshot("old")["status"]=="stale_review"
        await monitor.review()
        await hass.async_block_till_done()
        assert len(events)==1
        count[0]=0
        arrived.clear()
        await monitor.review()
        async with asyncio.timeout(5):
            await arrived.wait()
        assert len(events)==2 and not events[-1]["automatic_restart_enabled"]
        provider.runtime_data=object()
        assert monitor.snapshot("synthetic")["status"]=="stale_review"
        await monitor.review()
        fail[0]=True
        try:
            await monitor.review()
        except ValueError:
            pass
        else:
            raise AssertionError("failed manual review accepted")
        assert monitor.snapshot("synthetic")=={"status":"review_unavailable","automatic_restart_enabled":False}
    finally:
        await monitor.stop()
        remove()
    assert monitor.closed and monitor._interval is None and monitor._delay is None
    monitor.request()
    assert monitor._delay is None
    print("PASS_NATIVE_QUOTA_MONITOR_COALESCING_AND_UNLOAD")


async def maintenance_authority_regression(session):
    from contextlib import asynccontextmanager
    from datetime import timezone,timedelta
    from dataclasses import replace
    import hashlib
    import json
    import struct
    from aiohttp.test_utils import TestServer
    from custom_components.lightcadence.client import EngineClient
    from custom_components.lightcadence.maintenance_authority import (
        run_authority,verified_miio_class,RawMiioChannel,guard_quiescence,GuardAuthority)
    from engine.lightcadence_engine.recovery import RecoveryJournal

    # Exercise strict original-client extension without copying or importing
    # the external provider. Its original transport remains independently
    # subject to provider version/licensing/hardware acceptance.
    class Base:
        _expected_did=0x1234
        did=0x1234
        _token=b"x"*16
        plain=b'{"id":7,"result":{"life":12}}'
        calls=[]
        def _decrypt(self,_data):
            return self.plain
        async def send(self,method,params,retries):
            self.calls.append((method,params,retries))
            return ["ok"]
    hardened=verified_miio_class(Base)()
    def packet(did=0x1234,length=48,damage=False):
        head=struct.pack(">HHIII",0x2131,length,0,did,123)
        body=b"z"*16
        digest=hashlib.md5(head+hardened._token+body).digest()
        return head+(b"!"*16 if damage else digest)+body
    assert hardened._read(packet(),7)=={"life":12}
    for wire in (packet(did=99),packet(length=49),packet(damage=True),packet()[:-1]):
        try:
            hardened._read(wire,7)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid miIO response accepted")
    for plain in (b'{"id":true,"result":0}',b'{"id":7,"id":7,"result":1}',
                  b'{"id":8,"result":1}',b'{"id":7,"error":{},"result":1}'):
        hardened.plain=plain
        try:
            hardened._read(packet(),7)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid miIO payload accepted")
    for method,params,retries in (("miIO.reboot",None,1),("set_power",["on"],0)):
        try:
            await hardened.send(method,params,retries)
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe miIO call accepted")
    assert not hardened.calls

    class RawPeer:
        _expected_did=0x1234
        did=0x1234
        life=45*86400
        fw="2.1.7_0039"
        calls=[]
        async def hello(self):
            return self.did
        async def send(self,method,params=None,retries=0):
            assert retries==0
            self.calls.append(method)
            if method=="miIO.info":
                return {"model":"yeelink.light.color4","fw_ver":self.fw,"life":self.life}
            if method=="get_prop":
                return ["off"]
            if method=="miIO.reboot":
                return ["ok"]
            raise AssertionError(method)
    raw=RawPeer()
    binding={"device_id":"lamp","ha_registry_id":"synthetic-ha","model":"color4","firmware":"2.1.7_0039"}
    clock=[datetime(2026,1,1,4,0,tzinfo=timezone.utc)]
    channel=RawMiioChannel(raw,binding,0x1234,lambda:clock[0].timestamp())
    assert (await channel.read_uptime(binding))["uptime_seconds"]==45*86400
    raw.life=None
    try:
        await channel.read_uptime(binding)
    except ValueError:
        pass
    else:
        raise AssertionError("missing life accepted")
    raw.life=45*86400
    raw.fw="other"
    try:
        await channel.read_uptime(binding)
    except ValueError:
        pass
    else:
        raise AssertionError("wrong firmware accepted")
    raw.fw=binding["firmware"]
    raw.calls.clear()
    # The reviewed Guard's actual asyncio primitives are held, not a boolean
    # assertion. Native isolation remains an independent context.
    coordinator=SimpleNamespace(_lock=asyncio.Lock(),_parallel=asyncio.Semaphore(4),
        _acting=False,last_update_success=True,settings=SimpleNamespace(prevent=False,repair=False))
    current=[True]
    native=[False]
    created=[]
    @asynccontextmanager
    async def native_fence(expected):
        assert expected==binding and not native[0]
        native[0]=True
        try:
            yield
        finally:
            native[0]=False
    def scoped_channel(expected):
        assert native[0] and coordinator._lock.locked() and coordinator._parallel._value==0
        created.append(True)
        return RawMiioChannel(raw,expected,0x1234,lambda:clock[0].timestamp())
    guarded=GuardAuthority(coordinator,lambda:current[0],native_fence,scoped_channel)
    async with coordinator._lock:
        try:
            async with guarded.exclusive(binding):
                raise AssertionError("foreign Guard restart not excluded")
        except ValueError:
            pass
    async with coordinator._parallel:
        try:
            async with guarded.exclusive(binding):
                raise AssertionError("foreign Guard poll not excluded")
        except ValueError:
            pass
    assert not created and not raw.calls and not native[0]
    queued=None
    try:
        async with guarded.exclusive(binding) as guarded_channel:
            assert isinstance(guarded_channel,RawMiioChannel)
            assert coordinator._lock.locked() and coordinator._parallel._value==0
            queued=asyncio.create_task(coordinator._lock.acquire())
            await asyncio.sleep(0)
            assert not queued.done()
        raise AssertionError("queued restart handback accepted")
    except OSError:
        pass
    finally:
        if queued is not None:
            await queued
            coordinator._lock.release()
    assert not native[0] and coordinator._parallel._value==4 and not coordinator._lock.locked()
    try:
        async with guarded.exclusive(binding):
            current[0]=False
        raise AssertionError("provider replacement accepted")
    except OSError:
        pass
    assert coordinator._parallel._value==4 and not native[0]
    current[0]=True
    assert not raw.calls
    # A restart requires a fresh due/off observation inside this channel.
    no_sample=RawMiioChannel(raw,binding,0x1234,lambda:clock[0].timestamp())
    try:
        await no_sample.restart(binding)
    except ValueError:
        pass
    else:
        raise AssertionError("unobserved restart accepted")
    assert not raw.calls
    authority=SyntheticStatePort(["lamp"])
    authority.states["lamp"]=replace(authority.states["lamp"],power=False)
    authority.maintenance_did_matches=lambda p,did:did==0x1234
    profile=ChromaProfile("lamp","synthetic-ha","color4","2.1.7_0039","127.0.0.1",.03,12345)
    secret="synthetic_authority_"+"y"*32
    with tempfile.TemporaryDirectory() as directory:
        journal=RecoveryJournal(directory,{"lamp":"synthetic"})
        runtime=PhysicalRuntime([profile],authority,enabled=True,journal=journal)
        record=runtime.physical.reserve_maintenance("lamp")
        class Provider:
            locked=False
            fail_release=True
            @asynccontextmanager
            async def exclusive(self,expected):
                assert expected==binding and not self.locked
                self.locked=True
                try:
                    yield self
                finally:
                    self.locked=False
                    if self.fail_release:
                        raise OSError("synthetic release failure")
            async def read_uptime(self,expected):
                assert self.locked
                return await channel.read_uptime(expected)
            async def restart(self,expected):
                assert self.locked
                disk=json.loads((Path(directory)/"recovery-v1.json").read_text())
                assert disk["maintenance"]["lamp"]["phase"]=="dispatch_uncertain"
                await channel.restart(expected)
                clock[0]+=timedelta(seconds=10)
                raw.life=5
        provider=Provider()
        async with TestServer(create_app(TOKEN,runtime,maintenance_authority_token=secret,
                                         maintenance_clock=lambda:clock[0])) as server:
            client=EngineClient(session,server.port,TOKEN,True)
            try:
                await run_authority(client,secret,instance_id=runtime.instance_id,record_id=record,
                                    binding=binding,operation="execute",provider=provider)
            except OSError:
                pass
            else:
                raise AssertionError("release failure accepted")
            for _ in range(50):
                if not runtime.physical._reserved:
                    break
                await asyncio.sleep(.01)
            assert not provider.locked and not runtime.physical._reserved
            assert journal.maintenance_history["lamp"]["outcome"]=="uncertain"
            assert raw.calls.count("miIO.reboot")==1
            provider.fail_release=False
            result=await run_authority(client,secret,instance_id=runtime.instance_id,record_id=record,
                                       binding=binding,operation="reconcile",provider=provider)
            assert result=="verified" and not journal.maintenance_snapshot(),result
            assert raw.calls.count("miIO.reboot")==1 and not provider.locked
            assert not authority.writes
    print("PASS_PRIVATE_MAINTENANCE_AUTHORITY_TRANSPORT_AND_STRICT_MIIO_RESPONSE")


async def ha_service_authority_regression(hass,registry,entry_id):
    """Actual HA service dispatch and state events; no real light platform."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.core import Context
    from homeassistant.components.light import LightEntity, ColorMode
    from homeassistant.components.light.const import DATA_COMPONENT
    from custom_components.lightcadence.ha_service_authority import HABinding,HAServiceAuthority
    from custom_components.lightcadence.ha_output import ReportedLight
    devices=dr.async_get(hass)
    device=devices.async_get_or_create(config_entry_id=entry_id,
                                      identifiers={("lightcadence","synthetic-ha-output-authority")})
    calls=[]
    control={"mode":"normal","owned":True}
    entered=asyncio.Event()
    release=asyncio.Event()

    class SyntheticDimmer(LightEntity):
        _attr_name="Synthetic HA Output Authority"
        _attr_unique_id="synthetic-ha-output-authority"
        _attr_should_poll=False
        _attr_is_on=True
        _attr_color_mode=ColorMode.BRIGHTNESS
        _attr_supported_color_modes={ColorMode.BRIGHTNESS}
        _attr_brightness=100

        async def async_turn_on(self,**kwargs):
            assert "brightness" in kwargs
            calls.append(kwargs["brightness"])
            mode=control["mode"]
            if mode=="silent":
                return
            if mode=="fail":
                raise HomeAssistantError("synthetic service failure")
            if mode=="slow":
                entered.set()
                await release.wait()
            self._attr_brightness=kwargs["brightness"]
            if mode=="foreign":
                self.async_set_context(Context())
            self.async_write_ha_state()

    # HA registers native light services without a platform. Exercise the
    # actual entity-component service, not a replacement of light.turn_on.
    component=hass.data[DATA_COMPONENT]
    assert hass.services.has_service("light","turn_on")
    light=SyntheticDimmer()
    await component.async_add_entities([light])
    row=registry.async_get(light.entity_id)
    assert row is not None and component.get_entity(row.entity_id) is light
    row=registry.async_update_entity(row.entity_id,device_id=device.id)
    binding=HABinding(row.id,row.entity_id,device.id,row.platform,row.unique_id,("brightness",))
    await hass.async_block_till_done()

    def state(brightness):
        light._attr_brightness=brightness
        light.async_set_context(Context())
        light.async_write_ha_state()
    authority=HAServiceAuthority(hass,lambda b,l: control["owned"] and b==binding and l=="fixture-lease",
                                 confirmation_timeout=.04)
    old=ReportedLight(True,"brightness",100)
    new=ReportedLight(True,"brightness",140)
    try:
        state(100)
        assert await authority.apply(binding,"wrong",old,new)=="refused"
        assert await authority.apply(binding,"fixture-lease",new,old)=="refused"
        assert await authority.apply(binding,"fixture-lease",old,old)=="unchanged_reported"
        assert not calls
        assert await authority.apply(binding,"fixture-lease",old,new)=="ha_reported"
        assert len(calls)==1 and hass.states.get(row.entity_id).attributes["brightness"]==140
        assert await authority.apply(binding,"fixture-lease",new,old)=="ha_reported"
        assert len(calls)==2
        for mode in ("silent","fail","foreign"):
            control["mode"]=mode
            state(100)
            before=len(calls)
            assert await authority.apply(binding,"fixture-lease",old,new)=="unconfirmed"
            assert len(calls)==before+1
        state(100)
        control["mode"]="slow"
        pending=asyncio.create_task(authority.apply(binding,"fixture-lease",old,new))
        await asyncio.wait_for(entered.wait(),2)
        assert await authority.apply(binding,"fixture-lease",old,new)=="refused"
        pending.cancel()
        await asyncio.sleep(0)
        assert not pending.done()
        assert await authority.apply(binding,"fixture-lease",old,new)=="refused"
        release.set()
        try:
            await pending
            assert False,"cancelled transaction must propagate cancellation after settling"
        except asyncio.CancelledError:
            pass
        assert not authority._busy
        assert hass.states.get(row.entity_id).attributes["brightness"]==140
        control["mode"]="normal"
        control["owned"]=False
        before=len(calls)
        assert await authority.apply(binding,"fixture-lease",new,old)=="refused"
        # Compose the HA executor into the original PhysicalSessions,
        # not a second scheduler or service path. The durable journal uses
        # a synthetic exact binding; no production profile is installed.
        from engine.lightcadence_engine.enrollment import PhysicalSessions
        from engine.lightcadence_engine.ha_reported import HAReportedDimmer,dimmer_state,reported_brightness
        from engine.lightcadence_engine.recovery import RecoveryJournal
        from engine.lightcadence_engine.effects import Effect,EffectKind
        from engine.lightcadence_engine.sessions import StopPolicy,Phase,Conflict,SessionError
        profile=HAReportedDimmer(row.id,row.id,binding_sha256=binding.binding_sha256)
        control["mode"]="normal"
        state(100)
        engine=None
        lease_authority=HAServiceAuthority(hass,
            lambda b,l: b==binding and engine is not None and engine.ha_lease(profile.device_id)==l,
            confirmation_timeout=.2)
        class Bridge:
            async def read(self,p,lease):
                assert p==profile
                return dimmer_state(lease_authority.observe(binding,lease).brightness)
            async def apply(self,p,lease,expected,target):
                assert p==profile
                return await lease_authority.apply(binding,lease,
                    ReportedLight(True,"brightness",reported_brightness(expected)),
                    ReportedLight(True,"brightness",reported_brightness(target)))
        with tempfile.TemporaryDirectory(prefix="ha-dimmer-session-") as directory:
            journal=RecoveryJournal(directory,{profile.device_id:"synthetic-dimmer-binding"})
            engine=PhysicalSessions([profile],None,enabled=True,journal=journal,ha_authority=Bridge())
            effect=Effect(EffectKind.STATIC,brightness=140/255,color=(1.,1.,1.))
            device_id=profile.device_id
            try:
                before=len(calls)
                try:
                    await engine.start("bad","zone",[device_id],Effect(EffectKind.RAINBOW))
                    assert False,"unsupported dynamic effect"
                except SessionError:
                    pass
                assert len(calls)==before and not journal.records
                session=await engine.start("good","zone",[device_id],effect)
                assert engine.manager.owner(device_id)==session.id and device_id in journal.records
                assert len(calls)==before
                try:
                    await engine.start("conflict","zone",[device_id],effect)
                    assert False,"second owner"
                except Conflict:
                    pass
                engine.tick()
                await engine.output.drain()
                assert calls[before:]==[140] and light.brightness==140
                stopped=await engine.stop(session.id,session.revision)
                assert stopped.phase is Phase.STOPPED
                assert calls[before:]==[140,100] and light.brightness==100
                assert not journal.records and engine.manager.owner(device_id) is None
                second=await engine.start("uncertain","zone",[device_id],effect)
                control["mode"]="silent"
                engine.tick()
                await engine.output.drain()
                assert len(calls)==before+3
                stopped=await engine.stop(second.id,second.revision)
                # The failed frame left the original 100/255 HA-reported
                # brightness unchanged; rechecking it does not issue any apply.
                assert stopped.phase is Phase.STOPPED
                assert engine.manager.owner(device_id) is None and not journal.records
                assert len(calls)==before+3
            finally:
                await engine.close()
            records=RecoveryJournal.read_records(Path(directory)/"recovery-v1.json")
            assert device_id not in records
        print("HA_RUNTIME_DIMMER_SHARED_ENGINE_SESSION=PASS")
        # Repeat through the real loopback HTTP/WebSocket boundary with
        # the original PhysicalRuntime and an explicit, separate HA channel.
        from engine.lightcadence_engine.server import create_configured_app,RUNTIME
        from custom_components.lightcadence.ha_channel import HAChannelWorker,HAChannelConnection,enrolled_dimmer_bindings
        from custom_components.lightcadence.client import EngineClient
        from custom_components.lightcadence import start_entry_ha_channel,stop_entry_ha_channel
        state(100)
        control["mode"]="normal"
        with tempfile.TemporaryDirectory(prefix="ha-channel-session-") as directory:
            root=Path(directory)
            channel_token="synthetic_channel_"+uuid4().hex
            (root/"token").write_text(TOKEN)
            (root/"ha-token").write_text(channel_token)
            (root/"devices.json").write_text(json.dumps({"schema_version":1,"owner_hardware_test":True,
                "devices":[{"ha_registry_id":"fixture-native","model":"synthetic","firmware":"1",
                    "host":"127.0.0.2","interval":.02,"lan_id":"0x1234"}]}))
            (root/"ha-profiles.json").write_text(json.dumps({"schema_version":1,"owner_hardware_test":True,
                "devices":[{"ha_registry_id":profile.device_id,"transport":"ha_reported_dimmer",
                    "interval":1.,"binding_sha256":binding.binding_sha256}]}))
            app,_=create_configured_app({"LIGHTCADENCE_MODE":"physical_candidate",
                "LIGHTCADENCE_TOKEN_FILE":str(root/"token"),
                "LIGHTCADENCE_DEVICE_FILE":str(root/"devices.json"),
                "LIGHTCADENCE_JOURNAL_DIR":directory,
                "LIGHTCADENCE_HA_PROFILE_FILE":str(root/"ha-profiles.json"),
                "LIGHTCADENCE_HA_CHANNEL_TOKEN_FILE":str(root/"ha-token")})
            runtime=app[RUNTIME]
            channel=runtime.ha_channel
            journal=runtime.physical.journal
            assert set(runtime.enrolled_devices)=={"fixture-native",profile.device_id}
            host=web.AppRunner(app,access_log=None)
            await host.setup()
            site=web.TCPSite(host,"127.0.0.1",0)
            await site.start()
            port=host.addresses[0][1]
            url=f"http://127.0.0.1:{port}/v1/ha-channel"
            task=None
            try:
                async with ClientSession() as client:
                    headers={"Authorization":"Bearer "+TOKEN,"X-LightCadence-HA-Channel":channel_token}
                    async with client.get(url,headers={"Authorization":"Bearer "+TOKEN}) as denied:
                        assert denied.status==401
                    assert runtime.state()["device_transports"][profile.device_id]["kind"]=="ha_reported_dimmer"
                    before_channel=len(calls)
                    try:
                        await runtime.physical.start("no-peer","zone",[profile.device_id],effect)
                        assert False,"no channel must refuse admission"
                    except OSError:
                        pass
                    assert len(calls)==before_channel and not journal.records
                    async with client.ws_connect(url,headers=headers,max_msg_size=4096) as wrong:
                        await wrong.send_json({"kind":"hello","devices":{profile.device_id:"0"*64}})
                        response=await wrong.receive()
                        assert response.type in (__import__("aiohttp").WSMsgType.CLOSE,__import__("aiohttp").WSMsgType.CLOSED)
                    async with asyncio.timeout(2):
                        while channel.socket is not None:
                            await asyncio.sleep(.01)
                    assert not channel.retired and not channel.connected and len(calls)==before_channel
                    engine_client=EngineClient(client,port,TOKEN,True)
                    entry=SimpleNamespace(data={"token":TOKEN},options={})
                    snapshot=await engine_client.state()
                    assert snapshot["ha_channel"]=={"configured":True,"connected":False,"retired":False}
                    assert enrolled_dimmer_bindings(hass,snapshot)==(binding,)
                    assert snapshot["ha_extension_profiles"]==[{"ha_registry_id":binding.registry_id,"transport":"ha_reported_dimmer","binding_sha256":binding.binding_sha256,"interval":profile.interval}]
                    from custom_components.lightcadence.catalog import prepare_dimmer_batch
                    selection=[{"id":binding.registry_id,"binding_sha256":binding.binding_sha256}]
                    empty={**snapshot,"enrolled_devices":["fixture-native"],"device_transports":{"fixture-native":{"kind":"chroma_v2"}}}
                    empty.pop("ha_channel")
                    empty.pop("ha_extension_profiles")
                    proposal=prepare_dimmer_batch(hass,empty,selection)
                    assert proposal["devices"]==[{"ha_registry_id":binding.registry_id,"transport":"ha_reported_dimmer","binding_sha256":binding.binding_sha256,"interval":1.}]
                    for bad_state,bad_rows in ((snapshot,selection),(empty,selection*2),(empty,[{**selection[0],"binding_sha256":"0"*64}])):
                        try:
                            prepare_dimmer_batch(hass,bad_state,bad_rows)
                            assert False,"invalid batch must be refused"
                        except ValueError:
                            pass
                    print("HA_RUNTIME_DIMMER_BATCH_PREPARE=PASS")
                    await start_entry_ha_channel(hass,entry,engine_client,snapshot)
                    assert engine_client.ha_channel is None and engine_client.ha_channel_status=="not_configured"
                    entry.options={"ha_channel_token":"wrong_"+"a"*32}
                    await start_entry_ha_channel(hass,entry,engine_client,snapshot)
                    assert engine_client.ha_channel is None and not channel.connected and not channel.retired
                    entry.options={"ha_channel_token":channel_token}
                    await start_entry_ha_channel(hass,entry,engine_client,snapshot)
                    assert engine_client.ha_channel_status=="connected" and channel.connected
                    assert (await engine_client.state())["ha_channel"]["connected"]
                    assert len(calls)==before_channel
                    # An explicitly unloaded, idle entry may connect again;
                    # neither connection is allowed to perform a lamp write.
                    await stop_entry_ha_channel(engine_client)
                    async with asyncio.timeout(2):
                        while channel.socket is not None:
                            await asyncio.sleep(.01)
                    assert not channel.retired and len(calls)==before_channel
                    await start_entry_ha_channel(hass,entry,engine_client,await engine_client.state())
                    assert engine_client.ha_channel_status=="connected" and channel.connected
                    try:
                        async with client.get(url,headers=headers) as duplicate:
                            assert duplicate.status==409
                        show=await runtime.physical.start("channel","zone",[profile.device_id],effect)
                        runtime.tick()
                        await runtime.physical.output.drain()
                        assert calls[before_channel:]==[140]
                        stopped=await runtime.physical.stop(show.id,show.revision)
                        assert stopped.phase is Phase.STOPPED and calls[before_channel:]==[140,100]
                        assert not journal.records
                        show=await runtime.physical.start("channel-loss","zone",[profile.device_id],effect)
                        runtime.tick()
                        await runtime.physical.output.drain()
                        assert calls[before_channel:]==[140,100,140]
                        # Stop cannot confirm the restore after peer loss.
                        # The engine retains the existing lease and journal.
                        await stop_entry_ha_channel(engine_client)
                        async with asyncio.timeout(2):
                            while channel.socket is not None:
                                await asyncio.sleep(.01)
                    finally:
                        await stop_entry_ha_channel(engine_client)
                    assert channel.retired and not channel.connected
                    stopped=await runtime.physical.stop(show.id,show.revision)
                    assert stopped.phase is Phase.STOPPING
                    assert runtime.manager.owner(profile.device_id)==show.id and profile.device_id in journal.records
                    async with client.get(url,headers=headers) as denied:
                        assert denied.status==409
                    assert calls[before_channel:]==[140,100,140]
            finally:
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
                await host.cleanup()
            assert profile.device_id in RecoveryJournal.read_records(Path(directory)/"recovery-v1.json")
        print("HA_RUNTIME_DIMMER_LOOPBACK_CHANNEL=PASS")
        print("HA_RUNTIME_HA_CHANNEL_ENTRY_LIFECYCLE=PASS")
        control["owned"]=True
        registry.async_update_entity(row.entity_id,disabled_by=er.RegistryEntryDisabler.USER)
        assert await authority.apply(binding,"fixture-lease",new,old)=="refused"
        assert len(calls)==before_channel+3
    finally:
        release.set()
        await hass.async_block_till_done()
        if component.get_entity(row.entity_id) is not None:
            await component.async_remove_entity(row.entity_id)
        if registry.async_get(row.entity_id) is not None:
            registry.async_remove(row.entity_id)
        if devices.async_get(device.id) is not None:
            devices.async_remove_device(device.id)
        assert hass.services.has_service("light","turn_on")
    print("HA_RUNTIME_SERVICE_AUTHORITY=PASS")


async def physical_path(hass, session, admin, ordinary, old_entry, registry, a, b):
    quota_cache_regression()
    await quota_monitor_regression(hass)
    await maintenance_authority_regression(session)
    # Real HA WebSocket/config flow, original physical runtime, loopback peers,
    # synthetic state authority only. No real HA light platform or hardware.
    await hass.config_entries.async_remove(old_entry)
    registry.async_update_entity(a.entity_id, disabled_by=None)
    c = registry.async_get_or_create("light", "demo", "not-enrolled",
                                    suggested_object_id="not_enrolled")
    from homeassistant.helpers import area_registry as ar
    area = ar.async_get(hass).async_create("Synthetic living room")
    registry.async_update_entity(a.entity_id, area_id=area.id)
    registry.async_update_entity(c.entity_id, area_id=area.id)
    fixture = SimpleNamespace(chroma_messages=[])
    peers = []
    engine = None
    storage = tempfile.TemporaryDirectory(prefix="lightcadence-ha-library-")
    try:
        for _ in (a, b):
            peer, _protocol = await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: ChromaPeer(fixture), local_addr=("127.0.0.1", 0))
            peers.append(peer)
        profiles = [ChromaProfile(d.id, d.id, "synthetic", "1", "127.0.0.1", .03,
                                  peer.get_extra_info("sockname")[1])
                    for d, peer in zip((a, b), peers, strict=True)]
        authority = SyntheticStatePort([a.id, b.id])
        runtime = PhysicalRuntime(profiles, authority, enabled=True)
        runtime.library.close()
        runtime.library = ProjectLibrary(storage.name)
        engine = web.AppRunner(create_app(TOKEN, runtime), access_log=None)
        await engine.setup()
        port = 17843
        await web.TCPSite(engine, "127.0.0.1", port).start()
        flow = await hass.config_entries.flow.async_init("lightcadence", context={"source": "user"})
        assert flow["type"] == "form", flow
        flow = await hass.config_entries.flow.async_configure(flow["flow_id"],
            {"port": port, "token": TOKEN, "physical_candidate": False})
        assert flow["errors"] == {"base": "cannot_connect"}, flow
        flow = await hass.config_entries.flow.async_configure(flow["flow_id"],
            {"port": port, "token": TOKEN, "physical_candidate": True})
        assert flow["type"] == "create_entry", flow
        entry_id = flow["result"].entry_id
        await hass.async_block_till_done()
        assert flow["result"].state.value == "loaded"
        start = {"op": "start", "request_id": "physical", "zone_id": "two-lamp",
                 "devices": [a.id, b.id], "effect": {"kind": "rainbow"},
                 "instance_id": runtime.instance_id}
        async with await auth(session, ordinary) as ws:
            denied = await command(ws, 1, "lightcadence/physical", entry_id=entry_id, payload=start)
            assert not denied["success"] and denied["error"]["code"] == "unauthorized", denied
            denied = await command(ws, 2, "call_service", domain="lightcadence", service="turn_off",
                                   service_data={"entity_id": a.entity_id})
            assert not denied["success"], denied
            denied_hold=await command(ws,89,"lightcadence/physical",entry_id=entry_id,
                                      payload={"op":"maintenance_hold","instance_id":runtime.instance_id,"device_id":a.id})
            assert not denied_hold["success"] and denied_hold["error"]["code"]=="unauthorized",denied_hold
            review_denied = await command(ws, 90, "lightcadence/quota_maintenance",entry_id=entry_id)
            assert not review_denied["success"] and review_denied["error"]["code"]=="unauthorized",review_denied
            assert not authority.writes
        # A disabled enrollment must be visible diagnostically but not selectable.
        registry.async_update_entity(b.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
        async with await auth(session, admin) as diagnostic:
            cat = await command(diagnostic, 1, "lightcadence/catalog")
            assert cat["success"], cat
            assert {l["id"] for l in cat["result"]["lights"]} == {a.id}
            rows = {row["id"]: row for row in cat["result"]["enrollment"]}
            assert set(rows) == {a.id, b.id}
            assert rows[b.id]["status"] == "disabled"
            assert rows[a.id]["entity_id"] == a.entity_id
            from custom_components.lightcadence.catalog import enrollment_report
            missing = enrollment_report(hass, {"missing-synthetic-id"})
            assert missing == [{"id": "missing-synthetic-id", "entity_id": None,
                               "name": None, "status": "missing_registry",
                               "shared_ha_device": False, "observation": None}]
            assert not fixture.chroma_messages and not authority.writes
        registry.async_update_entity(b.entity_id, disabled_by=None)
        async with await auth(session, admin) as ws:
            cat = await command(ws, 1, "lightcadence/catalog")
            assert cat["success"] and cat["result"]["physical_output_enabled"], cat
            assert {l["id"] for l in cat["result"]["lights"]} == {a.id, b.id}
            all_lights = {l["id"]: l for l in cat["result"]["spatial_lights"]}
            assert all(all_lights[l["id"]]==l for l in cat["result"]["lights"])
            assert all_lights[a.id]["transport"]["kind"]=="chroma_v2"
            assert "transport" not in all_lights[c.id]
            assert all_lights[a.id]["area_name"] == area.name
            assert all_lights[a.id]["area_id"] == area.id
            assert all_lights[c.id]["area_name"] == area.name
            assert all_lights[c.id]["platform"] == "demo"
            assert c.id not in {l["id"] for l in cat["result"]["lights"]}
            assert all_lights[a.id]["setup"]["configured"]
            assert all_lights[a.id]["setup"]["configured_transport"]=="chroma_v2"
            assert all_lights[a.id]["setup"]["configured_controls"]=={
                "source":"enrolled_profile","controls":["brightness","rgb"],"static_only":False}
            assert all_lights[c.id]["setup"]["configured_controls"] is None
            assert all_lights[a.id]["setup"]["suggested_route"] is None
            assert not all_lights[c.id]["setup"]["configured"]
            assert all_lights[c.id]["setup"]["suggested_route"]=="ha_output"
            assert all_lights[c.id]["setup"]["configured_transport"] is None
            from custom_components.lightcadence.catalog import (
                declared_light_modes, device_setup_catalog, physical_catalog,
                configured_light_controls, visible_light_bindings, dimmer_binding, light_device_counts)
            # One registry snapshot per physical catalog, no duplicated registry
            # queries for names, setup, enrollment or visible selection.
            with patch("custom_components.lightcadence.catalog.er.async_get",return_value=registry) as getter:
                live,spatial,report=physical_catalog(hass,runtime.state())
                assert getter.call_count==1
                assert {l["id"] for l in live}=={a.id,b.id}
                assert {l["id"] for l in report}=={a.id,b.id}
                assert next(l for l in spatial if l["id"]==a.id)["setup"]["configured_controls"]["controls"]==["brightness","rgb"]
            assert visible_light_bindings(hass)[a.id]==a.entity_id
            assert configured_light_controls({"kind":"tuya_v35"})["controls"]==["brightness","rgb"]
            assert configured_light_controls({"kind":"yeelight_tcp","dual_mode":True,"ct_min_kelvin":1700,"ct_max_kelvin":6500})["controls"]==["brightness","rgb","color_temp"]
            fixed=configured_light_controls({"kind":"yeelight_tcp","white_kelvin":3000,"ct_min_kelvin":3000,"ct_max_kelvin":3000})
            assert fixed["controls"]==["brightness"] and fixed["white_kelvin"]==3000
            assert configured_light_controls({"kind":"ha_reported_dimmer"})["static_only"] is True
            assert configured_light_controls({"kind":"unknown"}) is None
            probe=SimpleNamespace(attributes={"supported_color_modes":["rgb","unknown","rgb","color_temp"],
                                               "private":"never-project"})
            cap=declared_light_modes(probe,SimpleNamespace(capabilities={"supported_color_modes":["onoff"]}))
            assert cap=={"source":"ha_state","color_modes":["color_temp","rgb"]},cap
            cap=declared_light_modes(SimpleNamespace(attributes={"supported_color_modes":"rgb"}),
                                     SimpleNamespace(capabilities={"supported_color_modes":["brightness"]}))
            assert cap=={"source":"ha_registry","color_modes":["brightness"]},cap
            assert declared_light_modes(None,SimpleNamespace(capabilities={}))=={"source":"unknown","color_modes":[]}
            assert device_setup_catalog(hass,[{**all_lights[c.id],"entity_id":"light.stale"}],set(),{})==[]
            from custom_components.lightcadence.catalog import prepare_dimmer_batch
            for selection in ([],[{"id":a.id,"binding_sha256":"a"*64}],
                              [{"id":c.id,"binding_sha256":"a"*64}]):
                try:
                    prepare_dimmer_batch(hass,runtime.state(),selection)
                    assert False,"invalid enrollment must be refused"
                except ValueError:
                    pass
            # Large synthetic declared dimmer fleet; no arbitrary 256 ceiling,
            # no device I/O, and hidden siblings still prevent duplicate binding.
            fixtures=[SimpleNamespace(id=f"synthetic-{i}",entity_id=f"light.synthetic_{i}",
                domain="light",device_id=f"device-{i}",platform="demo",unique_id=f"unique-{i}",
                hidden=False,disabled=False,capabilities={"supported_color_modes":["brightness"]})
                for i in range(300)]
            fake=SimpleNamespace(states=SimpleNamespace(get=lambda entity:None))
            fake_registry=SimpleNamespace(entities={e.id:e for e in fixtures})
            counts=light_device_counts(fixtures)
            selection=[{"id":e.id,"binding_sha256":dimmer_binding(fake,e,fixtures,counts=counts).binding_sha256} for e in fixtures]
            with patch("custom_components.lightcadence.catalog.er.async_get",return_value=fake_registry):
                proposal=prepare_dimmer_batch(fake,{"physical_output_enabled":True,"enrolled_devices":[],"device_transports":{}},selection)
                assert len(proposal["devices"])==300
                retained={**proposal["devices"][0],"interval":2.}
                baseline={"physical_output_enabled":True,"enrolled_devices":[retained["ha_registry_id"]],
                          "device_transports":{retained["ha_registry_id"]:{"kind":"ha_reported_dimmer","interval_seconds":2.}},
                          "ha_channel":{"configured":True},"ha_extension_profiles":[retained]}
                appended=prepare_dimmer_batch(fake,baseline,selection[1:])
                assert appended["devices"]==[retained,*proposal["devices"][1:]]
                for bad in ({**baseline,"ha_extension_profiles":[]},
                            {**baseline,"ha_extension_profiles":[{**retained,"binding_sha256":"0"*64}]},
                            {**baseline,"ha_extension_profiles":[{**retained,"interval":1.}]},
                            {**baseline,"library":{"floorplans":[{"features":[{"related_device_ids":[selection[1]["id"]]}]}]}}):
                    try:
                        prepare_dimmer_batch(fake,bad,selection[1:])
                        assert False,"unsafe extension must be refused"
                    except ValueError:
                        pass
                hidden=SimpleNamespace(**{**vars(fixtures[0]),"id":"hidden-sibling","hidden":True})
                fake_registry.entities[hidden.id]=hidden
                try:
                    prepare_dimmer_batch(fake,{"physical_output_enabled":True,"enrolled_devices":[],"device_transports":{}},selection)
                    assert False,"shared hidden sibling must block admission"
                except ValueError:
                    pass
            assert not fixture.chroma_messages and not authority.writes
            print("HA_RUNTIME_DEVICE_SETUP_CATALOG=PASS")
            print("HA_RUNTIME_REUSED_PROFILE_AND_300_DEVICE_BATCH=PASS")
            from custom_components.lightcadence.ha_output import (
                capture_reported_light, reported_restore_intent, matches_reported_light,
                reported_setup_review, ReportedLight)
            def reported(power="on", **attrs):
                return SimpleNamespace(state=power,attributes=attrs)
            cases=(
                ("onoff",{},None,{}),
                ("brightness",{"brightness":123},None,{"brightness":123}),
                ("white",{"brightness":123},None,{"white":123}),
                ("color_temp",{"brightness":123,"color_temp_kelvin":3200},3200,{"brightness":123,"color_temp_kelvin":3200}),
                ("rgb",{"brightness":123,"rgb_color":[1,2,3]},(1,2,3),{"brightness":123,"rgb_color":(1,2,3)}),
                ("hs",{"brightness":123,"hs_color":[120.5,50]},(120.5,50),{"brightness":123,"hs_color":(120.5,50)}),
                ("xy",{"brightness":123,"xy_color":[.2,.3]},(.2,.3),{"brightness":123,"xy_color":(.2,.3)}),
                ("rgbw",{"brightness":123,"rgbw_color":[1,2,3,4]},(1,2,3,4),{"brightness":123,"rgbw_color":(1,2,3,4)}),
                ("rgbww",{"brightness":123,"rgbww_color":[1,2,3,4,5]},(1,2,3,4,5),{"brightness":123,"rgbww_color":(1,2,3,4,5)}),
            )
            for mode,attrs,color,intent in cases:
                sample=reported(color_mode=mode,**attrs)
                snapshot=capture_reported_light(sample,[mode])
                assert snapshot==ReportedLight(True,mode,attrs.get("brightness"),color)
                assert reported_restore_intent(snapshot)==("turn_on",intent)
                assert matches_reported_light(snapshot,sample,[mode])
                assert reported_setup_review(sample,[mode])=={"status":"reported_snapshot","reason":None}
                assert not matches_reported_light(snapshot,reported("unavailable"),[mode])
                if mode!="onoff":
                    assert reported_setup_review(reported("off",color_mode=mode,**attrs),[mode])["reason"]=="off_latent_state_unknown"
                    assert not matches_reported_light(snapshot,reported(color_mode=mode,**{**attrs,"brightness":124}),[mode])
            off=capture_reported_light(reported("off"),["onoff"])
            assert reported_restore_intent(off)==("turn_off",{})
            assert not matches_reported_light(off,reported("on"),["onoff"])
            for sample,modes,reason in (
                (None,["onoff"],"unavailable"),
                (reported(),[],"capabilities_unknown"),
                (reported(effect="rainbow"),["onoff"],"effect_active"),
                (reported(color_mode="rgb"),["brightness"],"mode_unknown"),
                (reported(color_mode="brightness",brightness=True),["brightness"],"incomplete_brightness"),
                (reported(color_mode="rgb",brightness=100,rgb_color=[1,2,256]),["rgb"],"incomplete_color"),
                (reported(color_mode="hs",brightness=100,hs_color=[float("nan"),50]),["hs"],"incomplete_color"),
                (reported(color_mode="xy",brightness=100,xy_color=[.2]),["xy"],"incomplete_color"),
                (reported(color_mode="color_temp",brightness=100,color_temp_kelvin=3200,min_color_temp_kelvin=3500),["color_temp"],"incomplete_color"),
            ):
                assert reported_setup_review(sample,modes)=={"status":"blocked","reason":reason}
            assert all_lights[c.id]["setup"]["ha_reported_review"]["status"]=="blocked"
            assert not fixture.chroma_messages and not authority.writes
            print("HA_RUNTIME_REPORTED_LIGHT_CONTRACT=PASS")
            await ha_service_authority_regression(hass,registry,entry_id)

        import base64
        import math
        import struct
        frame=base64.b64encode(struct.pack("<"+"h"*2048,*(round(16000*math.sin(2*math.pi*94*i/48000)) for i in range(2048)))).decode("ascii")
        opened={"op":"open","instance_id":runtime.instance_id}
        before_audio_writes=len(authority.writes)
        async with await auth(session,ordinary) as forbidden_audio:
            denied=await command(forbidden_audio,1,"lightcadence/browser_audio",entry_id=entry_id,payload=opened)
            assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
        async with await auth(session,admin) as audio_ws:
            denied=await command(audio_ws,1,"lightcadence/browser_audio",entry_id=entry_id,payload={**opened,"instance_id":"old"})
            assert not denied["success"],denied
            result=await command(audio_ws,2,"lightcadence/browser_audio",entry_id=entry_id,payload=opened)
            assert result["success"],result
            sid=result["result"]["source_id"]
            packet={"op":"frame","instance_id":runtime.instance_id,"source_id":sid,"sequence":0,"pcm":frame}
            async with await auth(session,admin) as other_audio:
                denied=await command(other_audio,1,"lightcadence/browser_audio",entry_id=entry_id,payload=packet)
                assert not denied["success"],denied
                denied=await command(other_audio,2,"lightcadence/browser_audio",entry_id=entry_id,payload=opened)
                assert not denied["success"],denied
            denied=await command(audio_ws,3,"lightcadence/browser_audio",entry_id=entry_id,payload={**packet,"pcm":"bad"})
            assert not denied["success"],denied
            accepted=await command(audio_ws,4,"lightcadence/browser_audio",entry_id=entry_id,payload=packet)
            assert accepted["success"] and accepted["result"]=={"accepted":True},accepted
            assert runtime.audio.sources[sid].sequence==0
            bands=runtime.audio.sources[sid].features.bands
            assert bands[0]>.25 and bands[1]<.03 and bands[2]<.03,bands
            denied=await command(audio_ws,5,"lightcadence/browser_audio",entry_id=entry_id,payload=packet)
            assert not denied["success"],denied
            closed=await command(audio_ws,6,"lightcadence/browser_audio",entry_id=entry_id,payload={"op":"close","instance_id":runtime.instance_id,"source_id":sid})
            assert closed["success"] and sid not in runtime.audio.sources,closed
        # The Windows adapter uses this same authenticated native HA route.
        line_open={**opened,"kind":"line_input"}
        async with await auth(session,ordinary) as forbidden_line:
            denied=await command(forbidden_line,1,"lightcadence/browser_audio",entry_id=entry_id,payload=line_open)
            assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
        async with await auth(session,admin) as line_ws:
            result=await command(line_ws,1,"lightcadence/browser_audio",entry_id=entry_id,payload=line_open)
            assert result["success"],result
            sid=result["result"]["source_id"]
            assert runtime.audio.sources[sid].kind=="ha_line_input"
            async with await auth(session,admin) as other_line:
                denied=await command(other_line,1,"lightcadence/browser_audio",entry_id=entry_id,payload=opened)
                assert not denied["success"],denied
            silence={"op":"frame","instance_id":runtime.instance_id,"source_id":sid,"sequence":0,"pcm":base64.b64encode(bytes(4096)).decode("ascii")}
            accepted=await command(line_ws,2,"lightcadence/browser_audio",entry_id=entry_id,payload=silence)
            assert accepted["success"],accepted
            await asyncio.sleep(.045)
            accepted=await command(line_ws,3,"lightcadence/browser_audio",entry_id=entry_id,payload={**silence,"sequence":1,"pcm":frame})
            assert accepted["success"],accepted
            from engine.lightcadence_engine.effects import Effect, EffectKind
            beat=Effect(EffectKind.AUDIO_BEAT,audio_source=sid,brightness=.5)
            onset=runtime.audio.sources[sid].beat_at
            assert onset is not None
            assert beat.render(0,0,runtime.audio.signal(sid,onset)).brightness==.5
            assert abs(beat.render(0,0,runtime.audio.signal(sid,onset+.3)).brightness-.04)<1e-9
            closed=await command(line_ws,4,"lightcadence/browser_audio",entry_id=entry_id,payload={"op":"close","instance_id":runtime.instance_id,"source_id":sid})
            assert closed["success"] and sid not in runtime.audio.sources,closed
        # Exact HA WebSocket and engine route, native UNIX socket, real
        # subprocess generating silence (never ALSA or physical device I/O).
        import sys
        sys.path.insert(0,str(ROOT/"deployment"/"capture"))
        from capture_broker import Broker,listen
        client=hass.data["lightcadence"][entry_id]
        ctrl=client.dj_capture
        with tempfile.TemporaryDirectory() as capture_tmp:
            socket=Path(capture_tmp)/"dj.sock"
            ctrl.socket_path=str(socket)
            broker=Broker(lambda:[sys.executable,"-u","-c","import sys,time\nwhile True:\n sys.stdout.buffer.write(bytes(4096));sys.stdout.buffer.flush();time.sleep(.043)"])
            service=await listen(socket,broker)
            try:
                async with await auth(session,ordinary) as forbidden_capture:
                    denied=await command(forbidden_capture,1,"lightcadence/dj_capture",entry_id=entry_id,payload={"op":"status"})
                    assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
                async with await auth(session,admin) as capture_ws:
                    status=await command(capture_ws,1,"lightcadence/dj_capture",entry_id=entry_id,payload={"op":"status"})
                    assert status["success"] and status["result"]["broker_state"]=="idle" and broker.active is None,status
                    denied=await command(capture_ws,2,"lightcadence/dj_capture",entry_id=entry_id,payload={"op":"start","profile":"dj_usb","consent":False})
                    assert not denied["success"],denied
                    started=await command(capture_ws,3,"lightcadence/dj_capture",entry_id=entry_id,payload={"op":"start","profile":"dj_usb","consent":True})
                    assert started["success"],started
                for _ in range(120):
                    if ctrl.phase=="running" and ctrl.frames_confirmed>=3:break
                    await asyncio.sleep(.05)
                assert ctrl.phase=="running" and ctrl.frames_confirmed>=3,ctrl.status()
                async with await auth(session,admin) as refreshed_capture:
                    status=await command(refreshed_capture,1,"lightcadence/dj_capture",entry_id=entry_id,payload={"op":"status"})
                    assert status["success"] and status["result"]["phase"]=="running",status
                    denied=await command(refreshed_capture,2,"lightcadence/browser_audio",entry_id=entry_id,payload=line_open)
                    assert not denied["success"],denied
                    stopped=await command(refreshed_capture,3,"lightcadence/dj_capture",entry_id=entry_id,payload={"op":"stop"})
                    assert stopped["success"] and stopped["result"]["cleanup"]=="confirmed",stopped
                assert broker.active is None and client.browser_audio is None
            finally:
                await ctrl.stop()
                service.close();await service.wait_closed();await broker.shutdown()
                ctrl.socket_path="/config/.lightcadence-capture-ipc/dj.sock"
        print("HA_RUNTIME_DJ_CAPTURE_NATIVE=PASS")
        print("HA_RUNTIME_LINE_INPUT_BEAT=PASS")
        assert len(authority.writes)==before_audio_writes
        print("HA_RUNTIME_BROWSER_PCM_SOURCE_OWNERSHIP=PASS")

        async with await auth(session, admin) as review_ws:
            review = await command(review_ws,1,"lightcadence/quota_maintenance",entry_id=entry_id)
            assert review["success"] and review["result"]["provider_status"]=="provider_not_loaded",review
            assert review["result"]["quota_maintenance_review"]["automatic_restart_enabled"] is False
            assert review["result"]["fleet_plan"]["mode"]=="diagnostic_plan_only"
            service_review = await hass.services.async_call("lightcadence","review_quota_maintenance",{},blocking=True,return_response=True)
            assert service_review["provider_status"]=="provider_not_loaded",service_review
            assert service_review["fleet_plan"]["automatic_restart_enabled"] is False
            from engine.lightcadence_engine.recovery import RecoveryJournal
            with tempfile.TemporaryDirectory() as hold_dir:
                journal=RecoveryJournal(hold_dir,{a.id:"synthetic-a",b.id:"synthetic-b"})
                runtime.physical.journal=journal
                authority.maintenance_did_matches=lambda p,did:True
                try:
                    hold={"op":"maintenance_hold","instance_id":runtime.instance_id,"device_id":a.id}
                    result=await command(review_ws,2,"lightcadence/physical",entry_id=entry_id,payload=hold)
                    assert result["success"],result
                    record=result["result"]["maintenance_holds"][0]["record_id"]
                    denied=await command(review_ws,3,"lightcadence/physical",entry_id=entry_id,payload=start)
                    assert not denied["success"] and denied["error"]["code"]=="device_conflict",denied
                    result=await command(review_ws,4,"lightcadence/physical",entry_id=entry_id,
                        payload={"op":"maintenance_cancel_unused","instance_id":runtime.instance_id,
                            "device_id":a.id,"record_id":record,"no_restart_attempted":True})
                    assert result["success"] and not result["result"]["maintenance_holds"],result
                finally:
                    del authority.maintenance_did_matches
                    runtime.physical.journal=None
                    journal.close()
            snapshot=await command(review_ws,5,"lightcadence/state",entry_id=entry_id)
            assert snapshot["success"] and snapshot["result"]["quota_monitor"]["status"]=="provider_not_loaded",snapshot
            assert not fixture.chroma_messages and not authority.writes
        async with await auth(session, admin) as ws:
            cat = await command(ws, 1, "lightcadence/catalog")
            assert cat["success"] and cat["result"]["physical_output_enabled"], cat
            denied = await command(ws, 2, "lightcadence/preview", entry_id=entry_id, payload=start)
            assert not denied["success"] and denied["error"]["code"] == "incompatible_engine"
            denied = await command(ws, 3, "lightcadence/physical", entry_id=entry_id,
                                   payload={**start, "instance_id": "old"})
            assert not denied["success"] and denied["error"]["code"] == "stale_instance"
            denied = await command(ws, 4, "lightcadence/physical", entry_id=entry_id,
                                   payload={**start, "devices": [c.id]})
            assert not denied["success"] and denied["error"]["code"] == "invalid_request"
            assert fixture.chroma_messages == [] and not authority.writes
            # Native HA bridge: refuse before acquiring any physical transport,
            # expose only selected participant index and allowlisted reason.
            from custom_components.lightcadence.client import admission_message
            original_read = authority.read
            async def refused_read(profile):
                if profile.device_id == b.id:
                    raise OSError("device reported native TCP quota rejection")
                return await original_read(profile)
            authority.read = refused_read
            try:
                async with await auth(session, admin) as refusal_ws:
                    refused = await command(refusal_ws, 1, "lightcadence/physical", entry_id=entry_id, payload=start)
                assert not refused["success"] and refused["error"]["code"] == "admission_refused", refused
                assert json.loads(refused["error"]["message"]) == {"admission_failures": [
                    {"participant": 1, "phase": "state_read", "reason": "native_quota_rejected"}]}, refused
                assert a.id not in refused["error"]["message"] and b.id not in refused["error"]["message"]
                # The same allowlisted participant contract also covers the
                # ordinary two-lamp calibration admission.
                calibration_refusal={"op":"calibration_start","request_id":"calibration-refused",
                    "instance_id":runtime.instance_id,"devices":[a.id,b.id],"reference":a.id,
                    "targets":{d:{"rgb":[255,128,64],"brightness":.5} for d in (a.id,b.id)}}
                async with await auth(session,admin) as calibration_ws:
                    rejected=await command(calibration_ws,1,"lightcadence/physical",entry_id=entry_id,payload=calibration_refusal)
                assert not rejected["success"] and rejected["error"]==refused["error"],rejected
                print("HA_RUNTIME_CALIBRATION_ADMISSION_REFUSAL=PASS")
                assert not fixture.chroma_messages and not authority.writes
                assert not runtime.manager.snapshots() and not runtime.physical._reserved
            finally:
                authority.read = original_read
            changed={"device_id":b.id,"phase":"transport_acquire","reason":"tuya_snapshot_changed"}
            for op in ("start","scene_start","calibration_start"):
                safe=admission_message({"error":"transport_unavailable","admission_failures":[changed]},{**start,"op":op})
                assert json.loads(safe)=={"admission_failures":[{"participant":1,"phase":"transport_acquire","reason":"tuya_snapshot_changed"}]}
            print("HA_RUNTIME_TUYA_SNAPSHOT_CHANGE_DIAGNOSTIC=PASS")
            valid = {"device_id": b.id, "phase": "state_read", "reason": "native_quota_rejected"}
            for rows in ([{**valid, "device_id": "unselected"}],
                         [{**valid, "reason": "private transport details"}],
                         [{**valid, "phase": "unknown"}],
                         [valid, valid], [{**valid, "raw": "private details"}], []):
                assert admission_message({"error": "transport_unavailable", "admission_failures": rows}, start) is None
            assert admission_message({"error": "transport_unavailable"}, start) is None
            assert admission_message({"error": "transport_unavailable", "admission_failures": [valid]},
                                     {**start, "op": "stop"}) is None
            began = await command(ws, 5, "lightcadence/physical", entry_id=entry_id, payload=start)
            assert began["success"], began
            s = began["result"]["sessions"][0]
            assert set(s["devices"]) == {a.id, b.id} and s["phase"] == "running"
            manual = {"op": "manual_set", "request_id": "rgb", "device_id": a.id,
                      "instance_id": runtime.instance_id,
                      "state": {"power": True, "rgb": [64, 128, 255], "brightness_pct": 71}}
            # A registry rebind or a new show between rendering and dispatch
            # must not turn a direct gesture into a takeover.
            async with await auth(session,admin) as guard_ws:
                direct = {**manual, "request_id": "guarded", "require_unleased": True,
                          "expected_entity_id": a.entity_id}
                mismatch = await command(guard_ws, 1, "lightcadence/physical", entry_id=entry_id,
                                         payload={**direct, "expected_entity_id": b.entity_id})
                assert not mismatch["success"] and mismatch["error"]["code"] == "invalid_selection", mismatch
                conflict = await command(guard_ws, 2, "lightcadence/physical", entry_id=entry_id, payload=direct)
                assert not conflict["success"] and conflict["error"]["code"] == "device_conflict", conflict
                assert not authority.writes and runtime.manager.owner(a.id) == s["id"]
            result = await command(ws, 6, "lightcadence/physical", entry_id=entry_id, payload=manual)
            assert result["success"] and result["result"]["manual_result"] == "confirmed", result
            after = result["result"]["sessions"][0]
            assert after["devices"] == [b.id] and after["phase"] == "running"
            replay = await command(ws, 7, "lightcadence/physical", entry_id=entry_id, payload=manual)
            assert replay["success"] and len(authority.writes) == 1
            assert authority.states[a.id] == _decode("on", 71, 0x4080ff)
            off = {"op": "manual_off", "request_id": "off", "device_id": a.id,
                   "instance_id": runtime.instance_id}
            result = await command(ws, 8, "lightcadence/physical", entry_id=entry_id, payload=off)
            assert result["success"] and result["result"]["manual_result"] == "confirmed", result
            assert authority.states[a.id] == _decode("off", 71, 0x4080ff)
            # Verify the same direct native power command used by the home UI.
            async with await auth(session,admin) as power_ws:
                on={**off,"op":"manual_on","request_id":"panel-power-on"}
                result=await command(power_ws,1,"lightcadence/physical",entry_id=entry_id,payload=on)
                assert result["success"] and result["result"]["manual_result"]=="confirmed",result
                assert authority.states[a.id]==_decode("on",71,0x4080ff)
                replay=await command(power_ws,2,"lightcadence/physical",entry_id=entry_id,payload=on)
                assert replay["success"] and len(authority.writes)==3
                result=await command(power_ws,3,"lightcadence/physical",entry_id=entry_id,payload={**off,"request_id":"panel-power-off-again"})
                assert result["success"] and authority.states[a.id]==_decode("off",71,0x4080ff)
                dim={**off,"op":"manual_brightness","request_id":"panel-brightness","brightness_pct":43,
                     "require_unleased":True,"expected_entity_id":a.entity_id}
                # A slow but successful native read/write/readback must not
                # be truncated by the shorter generic HA bridge timeout.
                original_write=authority.write
                async def slow_manual_write(profile,state):
                    await asyncio.sleep(6.1)
                    return await original_write(profile,state)
                with patch.object(authority,"write",new=slow_manual_write):
                    result=await command(power_ws,4,"lightcadence/physical",entry_id=entry_id,payload=dim)
                assert result["success"] and result["result"]["manual_result"]=="confirmed",result
                assert result["result"]["manual_observation"]["device_id"]==a.id
                assert authority.states[a.id]==_decode("on",43,0x4080ff)
                # Reconciliation crosses native HA authentication and exact
                # entity binding. The result is a fresh read, never a replay.
                writes_before=len(authority.writes)
                async with await auth(session,admin) as recheck_ws:
                    check={**dim,"recheck_only":True}
                    fresh=await command(recheck_ws,1,"lightcadence/physical",entry_id=entry_id,payload=check)
                    assert fresh["success"] and fresh["result"]["manual_recheck"]["matches"] is True,fresh
                    denied=await command(recheck_ws,2,"lightcadence/physical",entry_id=entry_id,payload={**check,"request_id":"missing-readback"})
                    assert not denied["success"],denied
                    denied=await command(recheck_ws,3,"lightcadence/physical",entry_id=entry_id,payload={**check,"expected_entity_id":b.entity_id})
                    assert not denied["success"],denied
                assert len(authority.writes)==writes_before
                print("HA_RUNTIME_MANUAL_READONLY_RECHECK=PASS")
                # Restore the previous test fixture through its normal API.
                result=await command(power_ws,5,"lightcadence/physical",entry_id=entry_id,payload={**manual,"request_id":"panel-rgb-again"})
                assert result["success"] and authority.states[a.id]==_decode("on",71,0x4080ff)
                result=await command(power_ws,6,"lightcadence/physical",entry_id=entry_id,payload={**off,"request_id":"panel-off-final"})
                assert result["success"] and authority.states[a.id]==_decode("off",71,0x4080ff)
                receipt=await command(power_ws,7,"lightcadence/state",entry_id=entry_id)
                assert receipt["success"] and receipt["result"]["manual_receipts"][a.id]=={
                    "request_id":"panel-off-final","op":"manual_off","outcome":"confirmed"},receipt
                print("HA_RUNTIME_MANUAL_LATE_RECEIPT_AND_TIMEOUT_BUDGET=PASS")
                print("HA_RUNTIME_ORDINARY_LIGHT_CONTROLS=PASS")
            # An explicit HA automation action uses the same engine reservation,
            # not a second LAN writer. Invalid and unenrolled actions do not detach.
            for service, data in (("turn_on", {"entity_id": c.entity_id}),
                                  ("set_rgb", {"entity_id": b.entity_id, "rgb_color": [True, 0, 0], "brightness_pct": 40})):
                denied = await command(ws, 9 if service == "turn_on" else 10, "call_service",
                                       domain="lightcadence", service=service, service_data=data)
                assert not denied["success"], denied
            assert runtime.manager.owner(b.id) == s["id"]
            assert len(authority.writes) == 7
            turned_on = await command(ws, 11, "call_service", domain="lightcadence", service="turn_on",
                                      service_data={"entity_id": a.entity_id})
            assert turned_on["success"], turned_on
            assert authority.states[a.id] == _decode("on", 71, 0x4080ff)
            await hass.services.async_call("lightcadence", "set_rgb",
                {"entity_id": b.entity_id, "rgb_color": [16, 32, 64], "brightness_pct": 45},
                blocking=True)
            assert authority.states[b.id] == _decode("on", 45, 0x102040)
            assert runtime.manager.owner(b.id) is None
            assert runtime.manager.snapshot(s["id"]).phase.value == "stopped"
            stopped = await command(ws, 12, "lightcadence/physical", entry_id=entry_id,
                payload={"op": "stop", "session_id": s["id"], "revision": runtime.manager.snapshot(s["id"]).revision,
                         "instance_id": runtime.instance_id})
            assert stopped["success"] and stopped["result"]["sessions"][0]["phase"] == "stopped", stopped
            assert authority.states[a.id] == _decode("on", 71, 0x4080ff)
            assert authority.states[b.id] == _decode("on", 45, 0x102040)
            assert [d for d, _ in authority.writes].count(a.id) == 8
            assert [d for d, _ in authority.writes].count(b.id) == 1
            # Saved scene actions run through the real HA service registry
            # and the original physical admission/stop transaction.
            zone = runtime.library
            zone.command({"op": "library_save", "revision": 0, "kind": "zones", "id": None,
                          "value": {"name": "Synthetic automation", "devices": [a.id]}})
            zid = zone.snapshot()["zones"][0]["id"]
            zone.command({"op": "library_save", "revision": 1, "kind": "scenes", "id": None,
                          "value": {"name": "Synthetic saved", "zone_id": zid,
                                    "effect": {"kind": "static", "period_seconds": 4, "brightness": .5,
                                               "color": [1,0,0], "width": .25}, "stop_policy": "restore"}})
            saved_id = zone.snapshot()["scenes"][0]["id"]
            review_body={"op":"scene_review","instance_id":runtime.instance_id,"library_revision":2,"scene_id":saved_id,"devices":[a.id],"elapsed":0.}
            before_review=len(authority.writes)
            async with await auth(session,admin) as review_ws:
                reviewed=await command(review_ws,1,"lightcadence/physical",entry_id=entry_id,payload=review_body)
                assert reviewed["success"] and reviewed["result"]["saved_scene_review"]["sample_clear"],reviewed
                stale=await command(review_ws,2,"lightcadence/physical",entry_id=entry_id,payload={**review_body,"library_revision":1})
                assert not stale["success"] and stale["error"]["code"]=="stale_revision",stale
            async with await auth(session,ordinary) as review_ws:
                denied=await command(review_ws,1,"lightcadence/physical",entry_id=entry_id,payload=review_body)
                assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
            assert len(authority.writes)==before_review and runtime.manager.owner(a.id) is None
            # No switch entity exists until the administrator explicitly selects a scene.
            assert not [e for e in er.async_entries_for_config_entry(registry, entry_id) if e.domain == "switch"]
            options = await hass.config_entries.options.async_init(entry_id)
            assert options["type"] == "form", options
            options = await hass.config_entries.options.async_configure(options["flow_id"],
                {"scene_switches": [saved_id]})
            assert options["type"] == "create_entry", options
            await hass.async_block_till_done()
            switches = [e for e in er.async_entries_for_config_entry(registry, entry_id) if e.domain == "switch"]
            assert len(switches) == 1, switches
            switch_id = switches[0].entity_id
            assert hass.states.get(switch_id).state == "off"
            before = len(authority.writes)
            original_a = authority.states[a.id]
            async with await auth(session, ordinary) as nonadmin:
                refused = await command(nonadmin, 1, "call_service", domain="lightcadence",
                    service="start_scene", service_data={"scene_id": saved_id})
                assert not refused["success"], refused
            assert runtime.manager.owner(a.id) is None
            denied = await command(ws, 13, "call_service", domain="lightcadence",
                service="start_scene", service_data={"scene_id": "unknown"})
            assert not denied["success"], denied
            assert len(authority.writes) == before
            async with await auth(session, ordinary) as nonadmin:
                refused = await command(nonadmin, 2, "call_service", domain="switch",
                    service="turn_on", service_data={"entity_id": switch_id})
                assert not refused["success"], refused
            assert runtime.manager.owner(a.id) is None
            turned_on = await command(ws, 14, "call_service", domain="switch", service="turn_on",
                                      service_data={"entity_id": switch_id})
            assert turned_on["success"], turned_on
            assert hass.states.get(switch_id).state == "on"
            owner = runtime.manager.owner(a.id)
            repeated = await command(ws, 15, "call_service", domain="switch", service="turn_on",
                                     service_data={"entity_id": switch_id})
            assert repeated["success"] and runtime.manager.owner(a.id) == owner, repeated
            assert owner is not None
            snapshot = next(s for s in runtime.state()["sessions"] if s["id"] == owner)
            assert snapshot["scene_origin"]["scene_id"] == saved_id
            # The loopback UDP peer records frames, not native state changes.
            # Explicitly model a changed lamp to exercise actual restore I/O.
            authority.states[a.id]=_decode("on",33,0x123456)
            assert authority.states[a.id]!=original_a
            # Library deletion must not prevent stopping an already started scene.
            zone.command({"op": "library_delete", "revision": 2, "kind": "scenes",
                          "id": saved_id, "value": None})
            stopped = await command(ws, 16, "call_service", domain="switch",
                service="turn_off", service_data={"entity_id": switch_id})
            assert stopped["success"], stopped
            assert runtime.manager.owner(a.id) is None
            assert authority.states[a.id] == original_a
            assert len(authority.writes) == before + 1
            assert hass.states.get(switch_id).state == "unavailable"
            await hass.services.async_call("lightcadence", "stop_scene", {"scene_id": saved_id}, blocking=True)
            assert len(authority.writes) == before + 1
            # Actual HA admin WebSocket, synthetic peers only: comparison uses
            # the original lease/stop path and projection does not write.
            comparison = {"op":"calibration_start","request_id":"visual-comparison",
                "instance_id":runtime.instance_id,"devices":[a.id,b.id],"reference":a.id,
                "targets":{a.id:{"rgb":[255,255,255],"brightness":.5},
                           b.id:{"rgb":[240,245,255],"brightness":.4}}}
            async with await auth(session, ordinary) as nonadmin:
                denied = await command(nonadmin, 1, "lightcadence/physical",
                    entry_id=entry_id,payload=comparison)
                assert not denied["success"] and denied["error"]["code"] == "unauthorized", denied
            originals = dict(authority.states)
            begun = await command(ws, 17, "lightcadence/physical",entry_id=entry_id,payload=comparison)
            assert begun["success"], begun
            compare = next(s for s in begun["result"]["sessions"] if s.get("comparison") and s["phase"]=="running")
            assert compare["comparison"]["reference"] == a.id
            assert runtime.manager.owner(a.id) == compare["id"]
            adjusted = await command(ws, 18, "lightcadence/physical",entry_id=entry_id,
                payload={"op":"calibration_adjust","instance_id":runtime.instance_id,"session_id":compare["id"],
                         "revision":compare["revision"],"targets":comparison["targets"]})
            assert adjusted["success"], adjusted
            before_projection = len(authority.writes)
            proposal = await command(ws, 19, "lightcadence/physical",entry_id=entry_id,
                payload={"op":"calibration_project","instance_id":runtime.instance_id,
                         "revision":runtime.library.data["revision"],"devices":[a.id,b.id],
                         "targets":comparison["targets"]})
            assert proposal["success"], proposal
            assert proposal["result"]["calibration_projection"]["targets"][a.id]["ha"]["rgb_color"] == [255,255,255]
            assert len(authority.writes) == before_projection
            bindings=runtime.device_bindings
            profile={"name":"Synthetic draft","selector":{**bindings[b.id],"device_id":b.id},
                     "points":[],"brightness":[],"minimum":0}
            draft={"op":"library_save","kind":"calibration_drafts","instance_id":runtime.instance_id,
                   "revision":runtime.library.data["revision"],"id":None,
                   "value":{"name":profile["name"],"reference":a.id,"device":b.id,
                            "reference_binding":bindings[a.id],"profile":profile,"targets":comparison["targets"],"source":None}}
            async with await auth(session, ordinary) as nonadmin:
                denied=await command(nonadmin,1,"lightcadence/physical",entry_id=entry_id,payload=draft)
                assert not denied["success"],denied
            saved=await command(ws, 20,"lightcadence/physical",entry_id=entry_id,payload=draft)
            assert saved["success"],saved
            assert saved["result"]["library"]["calibration_drafts"][0]["profile"] == profile
            assert len(authority.writes) == before_projection
            stopped = await command(ws, 21, "lightcadence/physical",entry_id=entry_id,
                payload={"op":"stop","instance_id":runtime.instance_id,"session_id":compare["id"],
                         "revision":runtime.manager.snapshot(compare["id"]).revision})
            assert stopped["success"], stopped
            assert runtime.manager.owner(a.id) is None and runtime.manager.owner(b.id) is None
            assert authority.states == originals
            scenes=await command(ws,22,"lightcadence/ha_scenes")
            sid=next(row["id"] for row in scenes["result"] if row["entity_id"]=="scene.synthetic_rgb_import")
            inspected=await command(ws,23,"lightcadence/ha_scene_inspect",entry_id=entry_id,scene_id=sid)
            assert inspected["success"],inspected
            args={"entry_id":entry_id,"scene_id":sid,"fingerprint":inspected["result"]["fingerprint"],
                  "instance_id":runtime.instance_id,"revision":runtime.library.data["revision"]}
            before=len(authority.writes)
            denied=await command(ws,24,"lightcadence/ha_scene_project",**{**args,"fingerprint":"0"*64})
            assert not denied["success"] and denied["error"]["code"]=="stale_revision",denied
            review=await command(ws,25,"lightcadence/ha_scene_project",**args)
            assert review["success"] and review["result"]["complete"],review
            assert review["result"]["targets"][b.id]["status"]=="projected",review
            assert len(authority.writes)==before
            async with await auth(session,ordinary) as nonadmin:
                denied=await command(nonadmin,1,"lightcadence/ha_scene_project",**args)
                assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
                denied=await command(nonadmin,2,"lightcadence/ha_scene_compare",**args,request_id="ab",on_only=True)
                assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
            denied=await command(ws,26,"lightcadence/ha_scene_compare",**args,request_id="ab",on_only=False)
            assert not denied["success"],denied
            begun=await command(ws,27,"lightcadence/ha_scene_compare",**args,request_id="ab",on_only=True)
            assert begun["success"],begun
            ab=next(s for s in begun["result"]["sessions"] if s["phase"]=="running")
            assert ab["comparison"]["variant"]=="A" and ab["devices"]==[b.id],ab
            switched=await command(ws,28,"lightcadence/physical",entry_id=entry_id,
                payload={"op":"calibration_scene_switch","instance_id":runtime.instance_id,"session_id":ab["id"],"revision":ab["revision"],"variant":"B"})
            assert switched["success"],switched
            ab=next(s for s in switched["result"]["sessions"] if s["id"]==ab["id"])
            assert ab["comparison"]["variant"]=="B",ab
            stopped=await command(ws,29,"lightcadence/physical",entry_id=entry_id,
                payload={"op":"stop","instance_id":runtime.instance_id,"session_id":ab["id"],"revision":ab["revision"]})
            assert stopped["success"],stopped
            assert authority.states==originals
            off_id=next(row["id"] for row in scenes["result"] if row["entity_id"]=="scene.synthetic_off_import")
            inspection=await command(ws,30,"lightcadence/ha_scene_inspect",entry_id=entry_id,scene_id=off_id)
            assert inspection["success"],inspection
            off_args={**args,"scene_id":off_id,"fingerprint":inspection["result"]["fingerprint"]}
            review=await command(ws,31,"lightcadence/ha_scene_project",**off_args)
            assert review["success"] and review["result"]["targets"][b.id]["off_comparison_supported"],review
            started=await command(ws,32,"lightcadence/ha_scene_compare",**off_args,request_id="off-only",on_only=False)
            assert started["success"],started
            off=next(s for s in started["result"]["sessions"] if s["phase"]=="running")
            assert off["comparison"]["targets"][b.id]["power_off"] is True,off
            await runtime.physical.output.drain()
            assert authority.states[b.id].power is False
            stopped=await command(ws,33,"lightcadence/physical",entry_id=entry_id,
                payload={"op":"stop","instance_id":runtime.instance_id,"session_id":off["id"],"revision":off["revision"]})
            assert stopped["success"],stopped
            assert authority.states==originals
            hs_id=next(row["id"] for row in scenes["result"] if row["entity_id"]=="scene.synthetic_hs_import")
            before_hs=len(authority.writes)
            hs=await command(ws,34,"lightcadence/ha_scene_inspect",entry_id=entry_id,scene_id=hs_id)
            assert hs["success"] and not hs["result"]["importable"],hs
            assert hs["result"]["projection_targets"][0]["raw"]=={"hs":[120,100],"brightness":128/255},hs
            assert hs["result"]["projection_targets"][0]["original"]["hs_color"]==[120,100],hs
            projected=await command(ws,35,"lightcadence/ha_scene_project",**{**args,"scene_id":hs_id,"fingerprint":hs["result"]["fingerprint"]})
            assert projected["success"] and projected["result"]["complete"],projected
            assert len(authority.writes)==before_hs and authority.states==originals
            target={"state":"on","color_mode":"hs","hs_color":[120,100],"brightness":128}
            value={"name":"Synthetic draft","source_schema":"lightcadence-handoff.v1","devices":[{"key":"d","entity_id":b.entity_id,"related_entity_ids":[],"source_registry_id":None,"binding":{"id":b.id,"entity_id":b.entity_id}}],"scenes":[{"key":"s","name":"Scene","original":{"d":target},"targets":{"d":target}}]}
            body={"op":"scene_draft_review","instance_id":runtime.instance_id,"revision":runtime.library.data["revision"],"value":value,"scene_key":"s"}
            draft=await command(ws,36,"lightcadence/physical",entry_id=entry_id,payload=body)
            assert draft["success"] and draft["result"]["scene_draft_review"]["complete"],draft
            assert len(authority.writes)==before_hs and authority.states==originals
            ab={**body,"op":"scene_draft_ab_start","fingerprint":draft["result"]["scene_draft_review"]["fingerprint"],
                "request_id":"draft-ab-native","include_off":False}
            async with await auth(session,ordinary) as denied_ws:
                denied=await command(denied_ws,1,"lightcadence/physical",entry_id=entry_id,payload=ab)
                assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
            rejected=await command(ws,37,"lightcadence/preview",entry_id=entry_id,payload=ab)
            assert not rejected["success"] and rejected["error"]["code"]=="incompatible_engine",rejected
            value["devices"][0]["binding"]["entity_id"]="light.wrong"
            rejected=await command(ws,38,"lightcadence/physical",entry_id=entry_id,payload=ab)
            assert not rejected["success"] and rejected["error"]["code"]=="invalid_selection",rejected
            value["devices"][0]["binding"]["entity_id"]=b.entity_id
            rejected=await command(ws,39,"lightcadence/physical",entry_id=entry_id,payload={**ab,"fingerprint":"0"*64})
            assert not rejected["success"] and rejected["error"]["code"]=="stale_revision",rejected
            assert len(authority.writes)==before_hs and authority.states==originals
            started=await command(ws,40,"lightcadence/physical",entry_id=entry_id,payload=ab)
            assert started["success"],started
            compared=next(s for s in started["result"]["sessions"] if s["phase"]=="running")
            assert compared["comparison"]["variant"]=="A" and compared["devices"]==[b.id],compared
            stopped=await command(ws,41,"lightcadence/physical",entry_id=entry_id,payload={
                "op":"stop","instance_id":runtime.instance_id,"session_id":compared["id"],"revision":compared["revision"]})
            assert stopped["success"],stopped
            assert next(s for s in stopped["result"]["sessions"] if s["id"]==compared["id"])["phase"]=="stopped"
            assert authority.states==originals
            assert runtime.library.data["scene_drafts"]==[]
            print("HA_RUNTIME_DRAFT_AB_ADMISSION_RESTORE=PASS")
            # Real authenticated HA path for independent calibration copy.
            before_copy=len(authority.writes)
            model={"name":"Synthetic shared model","selector":bindings[b.id],
                   "points":[{"goal":[255,255,255],"command":[240,245,255]}],
                   "brightness":[],"minimum":0}
            save_model={"op":"library_save","kind":"calibrations","instance_id":runtime.instance_id,
                        "revision":runtime.library.data["revision"],"id":None,"value":model}
            model_result=await command(ws,42,"lightcadence/physical",entry_id=entry_id,payload=save_model)
            assert model_result["success"],model_result
            original_model=next(row for row in model_result["result"]["library"]["calibrations"] if row["name"]==model["name"])
            copied={**model,"name":"Synthetic individual","selector":{**bindings[b.id],"device_id":b.id},
                    "points":[{"goal":[255,255,255],"command":[241,245,255]}]}
            save_copy={**save_model,"revision":runtime.library.data["revision"],"value":copied}
            async with await auth(session,ordinary) as denied_ws:
                denied=await command(denied_ws,1,"lightcadence/physical",entry_id=entry_id,payload=save_copy)
                assert not denied["success"],denied
            accepted=await command(ws,43,"lightcadence/physical",entry_id=entry_id,payload=save_copy)
            assert accepted["success"],accepted
            assert next(row for row in accepted["result"]["library"]["calibrations"] if row["id"]==original_model["id"])==original_model
            duplicate=await command(ws,44,"lightcadence/physical",entry_id=entry_id,
                                    payload={**save_copy,"revision":runtime.library.data["revision"]})
            assert not duplicate["success"],duplicate
            projected=await command(ws,45,"lightcadence/physical",entry_id=entry_id,payload={
                "op":"calibration_project","instance_id":runtime.instance_id,"revision":runtime.library.data["revision"],
                "devices":[a.id,b.id],"targets":{d:{"rgb":[255,255,255],"brightness":.5} for d in (a.id,b.id)}})
            assert projected["success"],projected
            assert projected["result"]["calibration_projection"]["targets"][a.id]["ha"]["rgb_color"]==[240,245,255]
            assert projected["result"]["calibration_projection"]["targets"][b.id]["ha"]["rgb_color"]==[241,245,255]
            assert len(authority.writes)==before_copy and authority.states==originals
            print("HA_RUNTIME_INDIVIDUAL_CALIBRATION_COPY_NO_IO=PASS")
            before_new=len(authority.writes)
            create={"op":"scene_draft_create","instance_id":runtime.instance_id,"revision":runtime.library.data["revision"],
                    "name":"New synthetic scene","bindings":[{"id":b.id,"entity_id":b.entity_id}]}
            async with await auth(session,ordinary) as denied_ws:
                denied=await command(denied_ws,1,"lightcadence/physical",entry_id=entry_id,payload=create)
                assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
            rejected=await command(ws,46,"lightcadence/physical",entry_id=entry_id,payload={
                **create,"bindings":[{"id":b.id,"entity_id":"light.wrong"}]})
            assert not rejected["success"] and rejected["error"]["code"]=="invalid_selection",rejected
            created=await command(ws,47,"lightcadence/physical",entry_id=entry_id,payload=create)
            assert created["success"],created
            new=created["result"]["prepared_scene_draft"]
            new["scenes"][0]["targets"]["light-1"]={"state":"off"}
            report=await command(ws,48,"lightcadence/physical",entry_id=entry_id,payload={
                "op":"scene_draft_review","instance_id":runtime.instance_id,"revision":create["revision"],
                "value":new,"scene_key":"scene"})
            assert report["success"],report
            result=report["result"]["scene_draft_review"]
            assert result["native_entities"]=={b.entity_id:{"state":"off"}} and not result["comparison_ready"],result
            assert len(authority.writes)==before_new and authority.states==originals
            # Saved mixed scenes go through the ordinary HA action, not the A/B path.
            create_fixed={**create,"revision":runtime.library.data["revision"],"name":"Synthetic fixed",
                          "bindings":[{"id":a.id,"entity_id":a.entity_id},{"id":b.id,"entity_id":b.entity_id}]}
            async with await auth(session,admin) as fixed_ws:
                fixed_draft=await command(fixed_ws,1,"lightcadence/physical",entry_id=entry_id,payload=create_fixed)
                assert fixed_draft["success"],fixed_draft
                value=fixed_draft["result"]["prepared_scene_draft"]
                value["scenes"][0]["targets"]["light-1"]={"state":"off"}
                saved=await command(fixed_ws,2,"lightcadence/physical",entry_id=entry_id,payload={
                    "op":"library_save","kind":"scene_drafts","id":None,"revision":create_fixed["revision"],
                    "instance_id":runtime.instance_id,"value":value})
                assert saved["success"],saved
                row=saved["result"]["library"]["scene_drafts"][-1]
                review_payload={"op":"scene_draft_review","instance_id":runtime.instance_id,
                                "revision":saved["result"]["library"]["revision"],"value":value,"scene_key":"scene"}
                review=await command(fixed_ws,3,"lightcadence/physical",entry_id=entry_id,payload=review_payload)
                assert review["success"] and review["result"]["scene_draft_review"]["publish_ready"],review
                publish={**review_payload,"op":"scene_draft_publish","draft_id":row["id"],
                         "draft_revision":row["revision"],"fingerprint":review["result"]["scene_draft_review"]["fingerprint"]}
                fixed=await command(fixed_ws,4,"lightcadence/physical",entry_id=entry_id,payload=publish)
                assert fixed["success"],fixed
                fixed_id=fixed["result"]["published_scene_id"]
                published=next(s for s in fixed["result"]["library"]["scenes"] if s["id"]==fixed_id)
                assert published["draft_source"]=={"draft_id":row["id"],"draft_revision":row["revision"],"scene_key":"scene"}
                async with await auth(session,admin) as update_ws:
                    current_review={**review_payload,"revision":fixed["result"]["library"]["revision"]}
                    checked=await command(update_ws,1,"lightcadence/physical",entry_id=entry_id,payload=current_review)
                    assert checked["success"],checked
                    update={**publish,"revision":current_review["revision"],"fingerprint":checked["result"]["scene_draft_review"]["fingerprint"],"replace_scene_id":fixed_id}
                    revised=await command(update_ws,2,"lightcadence/physical",entry_id=entry_id,payload=update)
                    assert revised["success"] and revised["result"]["published_scene_id"]==fixed_id,revised
                    updated=next(s for s in revised["result"]["library"]["scenes"] if s["id"]==fixed_id)
                    assert updated["revision"]==2 and updated["zone_id"]==published["zone_id"]
                    assert len(revised["result"]["library"]["scenes"])==len(fixed["result"]["library"]["scenes"])
                print("HA_RUNTIME_FIXED_SCENE_UPDATE_IDENTITY=PASS")
                assert len(authority.writes)==before_new and authority.states==originals
                # Refusal through the original saved-scene API: exact replay
                # returns the same diagnostic even after the authority recovers.
                refused_payload={"op":"scene_start","request_id":"fixed-admission-refused",
                    "instance_id":runtime.instance_id,"scene_id":fixed_id,
                    "library_revision":runtime.library.data["revision"],"devices":[a.id]}
                original_read=authority.read
                reads=[]
                async def refused_fixed_read(profile):
                    reads.append(profile.device_id)
                    raise OSError("device reported native TCP quota rejection")
                authority.read=refused_fixed_read
                async with await auth(session,admin) as refusal_ws:
                    try:
                        refused=await command(refusal_ws,1,"lightcadence/physical",entry_id=entry_id,payload=refused_payload)
                        assert not refused["success"] and refused["error"]["code"]=="admission_refused",refused
                        assert json.loads(refused["error"]["message"])=={"admission_failures":[
                            {"participant":0,"phase":"state_read","reason":"native_quota_rejected"}]},refused
                        assert reads==[a.id]
                    finally:
                        authority.read=original_read
                    replay=await command(refusal_ws,2,"lightcadence/physical",entry_id=entry_id,payload=refused_payload)
                    assert not replay["success"] and replay["error"]==refused["error"],replay
                    changed=await command(refusal_ws,3,"lightcadence/physical",entry_id=entry_id,
                        payload={**refused_payload,"library_revision":refused_payload["library_revision"]+1})
                    assert not changed["success"] and changed["error"]["code"]=="invalid_request",changed
                assert runtime.manager.owner(a.id) is None and not runtime.physical._reserved
                assert len(authority.writes)==before_new and authority.states==originals
                print("HA_RUNTIME_SAVED_SCENE_REFUSAL_REPLAY=PASS")
                started=await command(fixed_ws,5,"call_service",domain="lightcadence",service="start_scene",
                                      service_data={"scene_id":fixed_id})
                assert started["success"],started
                assert runtime.manager.owner(a.id) is not None and runtime.manager.owner(b.id) is None
                await runtime.physical.output.drain()
                assert authority.states[a.id].power is False and authority.states[b.id]==originals[b.id]
                stopped_fixed=await command(fixed_ws,6,"call_service",domain="lightcadence",service="stop_scene",
                                            service_data={"scene_id":fixed_id})
                assert stopped_fixed["success"] and authority.states==originals,stopped_fixed
            print("HA_RUNTIME_FIXED_SCENE_PUBLISH_START_RESTORE=PASS")
            # Explicit timed start is exercised through the real HA action registry.
            # Fixed synthetic wall time avoids a real date or clock dependency.
            stamp="2030-01-02T03:00:00+00:00"
            epoch=datetime.fromisoformat(stamp).timestamp()
            runtime.wall_clock=lambda:epoch+1.
            leaf={"kind":"static","period_seconds":4,"brightness":.5,"color":[1,.5,.1],"width":.25}
            timed_effect={**leaf,"kind":"timeline","loop":False,"auto_end":True,"tracks":[{
                "name":"Synthetic timed track","devices":[a.id],"clips":[{"start":0,"duration":900,
                "fade_in":0,"fade_out":0,"keyframes":[],"layer":{"effect":leaf,"opacity":1,"blend":"over"}}]}]}
            zone.command({"op":"library_save","revision":zone.data["revision"],"kind":"scenes","id":None,
                          "value":{"name":"Synthetic timed automation","zone_id":zid,"effect":timed_effect,"stop_policy":"restore"}})
            timed_id=next(row["id"] for row in zone.snapshot()["scenes"] if row["name"]=="Synthetic timed automation")
            async with await auth(session,admin) as review_ws:
                reviewed=await command(review_ws,1,"lightcadence/physical",entry_id=entry_id,payload={
                    "op":"scene_review","instance_id":runtime.instance_id,"scene_id":timed_id,
                    "library_revision":zone.data["revision"],"devices":[a.id],"elapsed":0.})
                assert reviewed["success"],reviewed
                fingerprint=reviewed["result"]["saved_scene_review"]["content_fingerprint"]
                assert len(fingerprint)==64,fingerprint
                timed_data={"scene_id":timed_id,"start_at":stamp,"latest_start_seconds":30.,"occurrence_id":"synthetic-timed",
                            "expected_content_fingerprint":fingerprint}
                refused=await command(review_ws,2,"call_service",domain="lightcadence",service="start_scene",
                                      service_data={**timed_data,"expected_content_fingerprint":"0"*64})
                assert not refused["success"] and runtime.manager.owner(a.id) is None,refused
            before_timed=len(authority.writes)
            for msg_id,data in ((49,{**timed_data,"start_at":"2030-01-02T03:01:00Z"}),
                                (50,{**timed_data,"start_at":"2030-01-02T02:59:00Z"}),
                                (51,{k:v for k,v in timed_data.items() if k!="occurrence_id"})):
                refused=await command(ws,msg_id,"call_service",domain="lightcadence",service="start_scene",service_data=data)
                assert not refused["success"],refused
            assert len(authority.writes)==before_timed and runtime.manager.owner(a.id) is None
            async with await auth(session,ordinary) as denied_ws:
                denied=await command(denied_ws,1,"call_service",domain="lightcadence",service="start_scene",service_data=timed_data)
                assert not denied["success"],denied
            accepted=await command(ws,52,"call_service",domain="lightcadence",service="start_scene",service_data=timed_data)
            assert accepted["success"],accepted
            timed_session=next(s for s in runtime.state()["sessions"] if s["phase"]=="running")
            assert timed_session["scene_origin"]["timing"]["start_at_utc"]==stamp,timed_session
            assert timed_session["scene_origin"]["content_fingerprint"]==fingerprint,timed_session
            assert timed_session["timeline"]["clock_locked"] and timed_session["timeline"]["playhead"]>=1.,timed_session
            stopped=await command(ws,53,"call_service",domain="lightcadence",service="stop_scene",service_data={"scene_id":timed_id})
            assert stopped["success"],stopped
            assert runtime.manager.owner(a.id) is None and authority.states==originals
            refused=await command(ws,54,"call_service",domain="lightcadence",service="start_scene",service_data=timed_data)
            assert not refused["success"] and runtime.manager.owner(a.id) is None,refused
            print("HA_RUNTIME_ABSOLUTE_TIMED_SCENE_ACTION=PASS")
        # Run the same native simulation acceptance while the physical engine is still loaded.
        await simulation_path(hass,session,admin,ordinary,a,physical_entry=entry_id,authority=authority)
        from custom_components.lightcadence import async_setup_entry
        from custom_components.lightcadence.client import active_clients
        entry = hass.config_entries.async_get_entry(entry_id)
        client = hass.data["lightcadence"][entry_id]
        monitor = client.quota_monitor
        original_unload = type(hass.config_entries).async_unload_platforms
        writes_before = list(authority.writes)

        async def assert_workspace_closed():
            assert entry_id not in active_clients(hass)
            async with await auth(session,admin) as ws:
                for n,kind,args in (
                    (1,"lightcadence/catalog",{"workspace":"primary"}),
                    (2,"lightcadence/state",{"entry_id":entry_id}),
                    (3,"lightcadence/physical",{"entry_id":entry_id,"payload":start}),
                    (4,"call_service",{"domain":"lightcadence","service":"turn_off",
                                       "service_data":{"entity_id":a.entity_id}}),
                    (5,"lightcadence/ha_scenes",{"entry_id":entry_id}),
                    (6,"lightcadence/quota_maintenance",{"entry_id":entry_id})):
                    denied = await command(ws,n,kind,**args)
                    assert not denied["success"],denied
            assert authority.writes == writes_before

        async def refused_unload(_manager,_entry,_platforms):
            await assert_workspace_closed()
            return False

        # A refused unload reopens exactly the previous ready workspace.
        from custom_components.lightcadence import async_unload_entry
        with patch.object(type(hass.config_entries),"async_unload_platforms",refused_unload):
            assert not await async_unload_entry(hass,entry)
        assert active_clients(hass)[entry_id] is client and not monitor.closed

        async def checked_unload(manager,unloading_entry,platforms):
            await assert_workspace_closed()
            return await original_unload(manager,unloading_entry,platforms)

        with patch.object(type(hass.config_entries),"async_unload_platforms",checked_unload):
            assert await hass.config_entries.async_unload(entry_id)
        assert monitor.closed and entry_id not in hass.data["lightcadence"]

        # A real loopback client authenticates before platform forwarding. Inject
        # only the failure at that native HA boundary, after internal registration.
        failed = []
        async def failed_forward(_manager,_entry,_platforms):
            failed.append(hass.data["lightcadence"][entry_id])
            await assert_workspace_closed()
            raise RuntimeError("synthetic platform setup failure")

        with patch.object(type(hass.config_entries),"async_forward_entry_setups",failed_forward):
            try:
                await async_setup_entry(hass,entry)
            except RuntimeError as exc:
                assert str(exc) == "synthetic platform setup failure"
            else:
                raise AssertionError("platform failure was not propagated")
        assert len(failed)==1 and failed[0].quota_monitor.closed
        assert entry_id not in hass.data["lightcadence"]
        await assert_workspace_closed()
        # The same entry can be set up again without stale workspace admission.
        assert await hass.config_entries.async_setup(entry_id)
        assert active_clients(hass)[entry_id] is not client
        assert await hass.config_entries.async_unload(entry_id)
        assert authority.writes == writes_before
        print("HA_RUNTIME_WORKSPACE_LIFECYCLE_FENCE=PASS")
        try:
            await hass.services.async_call("lightcadence", "turn_off", {"entity_id": a.entity_id}, blocking=True)
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("unloaded engine accepted an action")
    finally:
        if engine is not None:
            await engine.cleanup()
        for peer in peers:
            peer.close()
        storage.cleanup()
    await hass.config_entries.async_remove(entry_id)
    print("HA_RUNTIME_PHYSICAL_MODE_COOPERATIVE_HANDOVER=PASS")


async def simulation_path(hass, session, admin, ordinary, real_light, *, physical_entry=None, authority=None):
    from engine.lightcadence_engine.simulation import runtime_for
    # Deliberately overlapping entity name, but disjoint synthetic registry ID.
    virtual="sim-"+"a"*64
    reference={"primary":[{"id":virtual,"entity_id":real_light.entity_id,"name":"SIM reference","available":True,"area_id":None}],"aliases":[]}
    with tempfile.TemporaryDirectory(prefix="lightcadence-ha-simulation-") as directory:
        runtime=runtime_for(directory,reference,native=True)
        engine=web.AppRunner(create_app(TOKEN,runtime),access_log=None)
        await engine.setup()
        try:
            port=17844
            await web.TCPSite(engine,"127.0.0.1",port).start()
            flow=await hass.config_entries.flow.async_init("lightcadence",context={"source":"user"})
            for physical,simulation,error in ((True,True,"invalid_config"),(False,False,"cannot_connect"),(True,False,"cannot_connect")):
                flow=await hass.config_entries.flow.async_configure(flow["flow_id"],{"port":port,"token":TOKEN,"physical_candidate":physical,"simulation":simulation})
                assert flow["errors"]=={"base":error},flow
            flow=await hass.config_entries.flow.async_configure(flow["flow_id"],{"port":port,"token":TOKEN,"simulation":True})
            assert flow["type"]=="create_entry",flow
            entry=flow["result"]
            eid=entry.entry_id
            await hass.async_block_till_done()
            assert entry.state.value=="loaded"
            client=hass.data["lightcadence"][eid]
            assert client.simulation and not client.physical and getattr(client,"quota_monitor",None) is None
            before=hass.states.get(real_light.entity_id)
            payload={"op":"start","request_id":"sim-ha","zone_id":"study","devices":[virtual],"effect":{"kind":"rainbow"},"instance_id":runtime.instance_id}
            async with await auth(session,ordinary) as ws:
                for i,kind,args in ((1,"lightcadence/catalog",{}),(2,"lightcadence/simulation",{"entry_id":eid,"payload":payload})):
                    denied=await command(ws,i,kind,**args)
                    assert not denied["success"] and denied["error"]["code"]=="unauthorized",denied
            async with await auth(session,admin) as ws:
                cat=(await command(ws,1,"lightcadence/catalog",workspace="simulation"))["result"]
                assert cat["native_simulation"] and cat["simulation_only"] and not cat["physical_output_enabled"]
                assert [l["id"] for l in cat["lights"]]==[virtual],cat
                for i,kind,args in ((2,"lightcadence/physical",{"entry_id":eid,"payload":payload}),(3,"lightcadence/preview",{"entry_id":eid,"payload":payload}),(4,"lightcadence/quota_maintenance",{"entry_id":eid}),(5,"lightcadence/ha_scenes",{"entry_id":eid}),(6,"lightcadence/ha_scene_inspect",{"entry_id":eid,"scene_id":"untrusted"})):
                    denied=await command(ws,i,kind,**args)
                    assert not denied["success"] and denied["error"]["code"]=="incompatible_engine",denied
                for i,bad in ((7,{**payload,"devices":[real_light.id]}),(8,{**payload,"instance_id":"old"}),(9,{"op":"maintenance_hold","device_id":virtual,"instance_id":runtime.instance_id})):
                    denied=await command(ws,i,"lightcadence/simulation",entry_id=eid,payload=bad)
                    assert not denied["success"],denied
                denied=await command(ws,10,"call_service",domain="lightcadence",service="turn_off",service_data={"entity_id":real_light.entity_id})
                if physical_entry is None:
                    assert not denied["success"],denied
                else:
                    assert denied["success"],denied
                    assert authority.states[real_light.id].power is False
                    assert not runtime.manager.snapshots()
                physical_baseline=list(authority.writes) if authority is not None else None
                result=await command(ws,11,"lightcadence/simulation",entry_id=eid,payload=payload)
                assert result["success"],result
                state=result["result"]
                assert state["simulation_only"] and state["output_mode"]=="simulation" and not state["physical_output_enabled"]
                show=state["sessions"][0]
                stopped=await command(ws,12,"lightcadence/simulation",entry_id=eid,payload={"op":"stop","instance_id":runtime.instance_id,"session_id":show["id"],"revision":show["revision"]})
                assert stopped["success"] and stopped["result"]["sessions"][0]["phase"]=="stopped",stopped
                assert hass.states.get(real_light.entity_id)==before
                if physical_entry is not None:
                    assert authority.writes==physical_baseline
                    primary=await command(ws,13,"lightcadence/catalog",workspace="primary")
                    assert primary["success"] and primary["result"]["entries"]==[physical_entry] and primary["result"]["physical_output_enabled"],primary
                    assert virtual not in {l["id"] for l in primary["result"]["lights"]}
                    native=await command(ws,14,"lightcadence/ha_scenes",entry_id=physical_entry)
                    assert native["success"],native
                    rejected=await command(ws,15,"lightcadence/simulation",entry_id=physical_entry,payload=payload)
                    assert not rejected["success"] and rejected["error"]["code"]=="incompatible_engine",rejected
                else:
                    missing=await command(ws,13,"lightcadence/catalog",workspace="primary")
                    assert not missing["success"] and missing["error"]["code"]=="not_found",missing
            assert await hass.config_entries.async_unload(eid)
            await hass.config_entries.async_remove(eid)
            async with await auth(session,admin) as ws:
                gone=await command(ws,1,"lightcadence/catalog",workspace="simulation")
                assert not gone["success"] and gone["error"]["code"]=="not_found",gone
                if physical_entry is not None:
                    retained=await command(ws,2,"lightcadence/catalog",workspace="primary")
                    assert retained["success"] and retained["result"]["entries"]==[physical_entry],retained
        finally:
            await engine.cleanup()
    print("HA_RUNTIME_NATIVE_SIMULATION_ISOLATION=PASS")


async def main():
    if os.environ.get("LIGHTCADENCE_TEST_HA_TARGET") == "2026.12.4":
        assert HA_VERSION == "2026.12.4", HA_VERSION
    else:
        assert HA_VERSION == "2026.11.2", HA_VERSION
    engine = web.AppRunner(create_app(TOKEN), access_log=None)
    await engine.setup()
    await web.TCPSite(engine, "127.0.0.1", PORT).start()
    try:
        with tempfile.TemporaryDirectory(prefix="lightcadence-ha-") as config:
            shutil.copytree(ROOT / "custom_components" / "lightcadence",
                            Path(config) / "custom_components" / "lightcadence")
            hass = HomeAssistant(config)
            loader.async_setup(hass)
            hass.config.skip_pip = True
            try:
                result = await bootstrap.async_from_config_dict({
                    "homeassistant": {"name": "Synthetic CI", "latitude": 0, "longitude": 0,
                                      "elevation": 0, "unit_system": "metric", "time_zone": "UTC"},
                    "http": {"server_host": "127.0.0.1", "server_port": HA_PORT},
                    "websocket_api": {}, "config": {}, "frontend": {},
                    "scene": [{"id": "synthetic_rgb_import", "name": "Synthetic RGB import",
                               "entities": {"light.synthetic_b": {"state": "on", "color_mode": "rgb", "rgb_color": [64, 128, 255], "brightness": 120}}},
                              {"id": "synthetic_off_import", "name": "Synthetic off import",
                               "entities": {"light.synthetic_b": {"state": "off"}}},
                              {"id": "synthetic_mixed_import", "name": "Synthetic mixed import",
                               "entities": {"light.synthetic_b": {"state": "on", "color_mode": "color_temp", "color_temp_kelvin": 3000, "brightness": 128},
                                            "light.synthetic_renamed": {"state": "off"}}},
                              {"id": "synthetic_hs_import", "name": "Synthetic HS import",
                               "entities": {"light.synthetic_b": {"state": "on","color_mode":"hs","hs_color":[120,100],"brightness":128}}}],
                }, hass)
                assert result is hass, "HA bootstrap failed"
                await hass.async_start()
                admin = await issue_token(hass, "Synthetic admin", GROUP_ID_ADMIN)
                ordinary = await issue_token(hass, "Synthetic user", GROUP_ID_USER)
                flow = await hass.config_entries.flow.async_init("lightcadence", context={"source": "user"})
                assert flow["type"] == "form", flow["type"]
                flow = await hass.config_entries.flow.async_configure(flow["flow_id"],
                    {"port": PORT, "token": "wrong_" + "x" * 32})
                assert flow["errors"] == {"base": "invalid_auth"}
                flow = await hass.config_entries.flow.async_configure(flow["flow_id"],
                    {"port": PORT, "token": TOKEN})
                assert flow["type"] == "create_entry", flow["type"]
                entry_id = flow["result"].entry_id
                await hass.async_block_till_done()
                assert flow["result"].state.value == "loaded", flow["result"].state
                duplicate = await hass.config_entries.flow.async_init("lightcadence", context={"source": "user"})
                assert duplicate["type"] == "form"
                duplicate=await hass.config_entries.flow.async_configure(duplicate["flow_id"],{"port":PORT,"token":TOKEN})
                assert duplicate["type"]=="abort" and duplicate["reason"]=="already_configured",duplicate

                registry = er.async_get(hass)
                a = registry.async_get_or_create("light", "demo", "synthetic-a",
                                                 suggested_object_id="synthetic_a")
                b = registry.async_get_or_create("light", "demo", "synthetic-b",
                                                 suggested_object_id="synthetic_b")
                disabled = registry.async_get_or_create("light", "demo", "synthetic-disabled",
                    suggested_object_id="synthetic_disabled", disabled_by=er.RegistryEntryDisabler.USER)
                hidden = registry.async_get_or_create("light", "demo", "synthetic-hidden",
                    suggested_object_id="synthetic_hidden", hidden_by=er.RegistryEntryHider.USER)
                sensor = registry.async_get_or_create("sensor", "demo", "synthetic-sensor",
                                                      suggested_object_id="synthetic_sensor")
                hass.states.async_set(a.entity_id, "on", {"friendly_name": "Synthetic A",
                    "color_mode": "rgb", "rgb_color": (64, 128, 255), "brightness": 120})
                hass.states.async_set(b.entity_id, "off", {"friendly_name": "Synthetic B"})
                async with ClientSession() as session:
                    async with await auth(session, admin) as ws:
                        panels = await command(ws, 1, "get_panels")
                        panel = panels["result"]["lightcadence"]
                        assert panel["config"]["_panel_custom"]["name"] == "lightcadence-ha-panel"
                        assert "lightcadence-simulation" not in panels["result"]
                        import hashlib
                        module_url=panel["config"]["_panel_custom"]["module_url"]
                        async with session.get(f"http://127.0.0.1:{HA_PORT}/lightcadence_assets/panel.js") as asset:
                            assert asset.status == 200
                            bundle=await asset.read()
                            assert b"lightcadence-panel" in bundle
                        assert module_url==f"/lightcadence_assets/{hashlib.sha256(bundle).hexdigest()}/panel.js"
                        async with session.get(f"http://127.0.0.1:{HA_PORT}{module_url}") as asset:
                            assert asset.status==200 and await asset.read()==bundle
                        catalog = await command(ws, 2, "lightcadence/catalog")
                        assert catalog["success"], catalog
                        assert catalog["result"]["entries"] == [entry_id]
                        assert {x["id"] for x in catalog["result"]["lights"]} == {a.id, b.id}
                        assert not catalog["result"]["physical_output_enabled"]
                        by_id = {x["id"]: x["observation"] for x in catalog["result"]["lights"]}
                        assert by_id[a.id] == {"source": "ha_cache", "status": "cached_rgb",
                            "power": True, "color_mode": "rgb", "rgb": [64, 128, 255], "brightness": 120}
                        assert by_id[b.id]["power"] is False
                        assert by_id[b.id]["rgb"] is None
                        assert by_id[b.id]["status"] == "unsupported_or_unknown_mode"
                        from custom_components.lightcadence.catalog import cached_light_state
                        hass.states.async_set(b.entity_id, "on", {"color_mode": "rgb",
                            "rgb_color": (0, 1, 2), "brightness": 10, "effect": "rainbow"})
                        assert cached_light_state(hass.states.get(b.entity_id))["status"] == "effect_active"
                        hass.states.async_set(b.entity_id, "on", {"color_mode": "color_temp",
                            "rgb_color": (0, 1, 2), "brightness": 10})
                        assert cached_light_state(hass.states.get(b.entity_id))["rgb"] is None
                        hass.states.async_set(b.entity_id, "on", {"color_mode": "color_temp",
                            "color_temp_kelvin": 3200, "brightness": 100})
                        observation = cached_light_state(hass.states.get(b.entity_id))
                        assert observation["status"] == "cached_kelvin" and observation["kelvin"] == 3200
                        hass.states.async_set(b.entity_id, "on", {"color_mode": "hs",
                            "hs_color": (32.5, 60), "brightness": 100})
                        observation = cached_light_state(hass.states.get(b.entity_id))
                        assert observation["status"] == "cached_hs" and observation["hs"] == [32.5, 60]
                        hass.states.async_set(b.entity_id, "on", {"color_mode": "hs",
                            "hs_color": (361, 60), "brightness": 100})
                        assert cached_light_state(hass.states.get(b.entity_id))["status"] == "incomplete_hs"

                        hass.states.async_set(b.entity_id, "on", {"color_mode": "rgb", "brightness": 10})
                        assert cached_light_state(hass.states.get(b.entity_id))["status"] == "incomplete_rgb"
                        hass.states.async_set(b.entity_id, "unavailable")
                        assert cached_light_state(hass.states.get(b.entity_id))["power"] is None
                        renamed = registry.async_update_entity(a.entity_id, new_entity_id="light.synthetic_renamed")
                        assert renamed.id == a.id
                        catalog = await command(ws, 3, "lightcadence/catalog")
                        assert any(x["id"] == a.id and x["entity_id"] == renamed.entity_id
                                   for x in catalog["result"]["lights"])
                        payload = {"op": "start", "request_id": "ha-test", "zone_id": "test",
                                   "devices": [a.id, b.id], "effect": {"kind": "rainbow"}}
                        for bad in ("unknown", disabled.id, hidden.id, sensor.id):
                            denied = await command(ws, 4 + ("unknown", disabled.id, hidden.id, sensor.id).index(bad),
                                "lightcadence/preview", entry_id=entry_id,
                                payload={**payload, "devices": [a.id, bad]})
                            assert not denied["success"] and denied["error"]["code"] == "invalid_selection"
                        try:
                            await hass.services.async_call("lightcadence", "turn_off", {"entity_id": renamed.entity_id}, blocking=True)
                        except HomeAssistantError:
                            pass
                        else:
                            raise AssertionError("preview accepted physical action")
                        refused = await command(ws, 8, "lightcadence/physical", entry_id=entry_id, payload=payload)
                        assert not refused["success"] and refused["error"]["code"] == "incompatible_engine"
                        empty = await command(ws, 9, "lightcadence/state", entry_id=entry_id)
                        assert empty["result"]["sessions"] == []
                        started = await command(ws, 10, "lightcadence/preview", entry_id=entry_id, payload=payload)
                        assert started["success"], started
                        snapshot = started["result"]["sessions"][0]
                        assert set(snapshot["devices"]) == {a.id, b.id}
                        assert started["result"]["physical_output_enabled"] is False
                        # Geometry and zones use the original admin bridge and
                        # stable registry references, including renamed lights.
                        instance = empty["result"]["instance_id"]
                        saved = await command(ws, 11, "lightcadence/preview", entry_id=entry_id,
                            payload={"op": "library_save", "instance_id": instance, "revision": 0,
                                     "kind": "zones", "id": None, "value": {"name": "Synthetic spatial zone", "devices": [a.id, b.id]}})
                        assert saved["success"], saved
                        zid = saved["result"]["library"]["zones"][0]["id"]
                        def feature(id, kind, points, device=None, zone=None):
                            return {"id": id, "kind": kind, "name": id, "points": points,
                                    "device_id": device, "zone_id": zone}
                        floor = {"op": "library_save", "instance_id": instance, "revision": 1, "kind": "floorplans",
                                 "id": None, "value": {"name": "Synthetic floor", "width": 10, "height": 8,
                                 "features": [feature("a", "lamp", [[0,0]], a.id),
                                              feature("b", "lamp", [[8,0]], b.id),
                                              feature("path", "effect_path", [[0,0],[10,0]], zone=zid)]}}
                        for n, bad in enumerate((disabled.id, hidden.id, sensor.id, "unknown")):
                            invalid = {**floor, "value": {**floor["value"], "features":
                                [feature("bad", "lamp", [[0,0]], bad)]}}
                            denied = await command(ws, 12+n, "lightcadence/preview", entry_id=entry_id, payload=invalid)
                            assert not denied["success"] and denied["error"]["code"] == "invalid_selection", denied
                        floor["value"]["source_scale"]={"view_box":[0,0,100,80],"meters_per_unit":.1,"measured":False}
                        reviewed=[{"id":a.id,"entity_id":renamed.entity_id},{"id":b.id,"entity_id":b.entity_id}]
                        async with await auth(session,admin) as import_ws:
                            for n, bad in enumerate((floor,{**floor,"identity_review":[{"id":a.id,"entity_id":a.entity_id},reviewed[1]]},
                                                   {**floor,"identity_review":[reviewed[0],reviewed[0]]}),1):
                                denied=await command(import_ws,n,"lightcadence/preview",entry_id=entry_id,payload=bad)
                                assert not denied["success"] and denied["error"]["code"]=="invalid_selection",denied
                        floor["identity_review"]=reviewed
                        saved = await command(ws, 16, "lightcadence/preview", entry_id=entry_id, payload=floor)
                        assert saved["success"], saved
                        assert saved["result"]["library"]["spatial_paths"][0]["positions"] == {a.id: 0., b.id: .8}
                        assert saved["result"]["sessions"] == [snapshot]
                        stale = await command(ws, 17, "lightcadence/preview", entry_id=entry_id, payload=floor)
                        assert not stale["success"] and stale["error"]["code"] == "stale_revision", stale
                        scenes = await command(ws, 18, "lightcadence/ha_scenes")
                        assert scenes["success"], scenes
                        native = {row["entity_id"]: row for row in scenes["result"]}
                        rgb_id = native["scene.synthetic_rgb_import"]["id"]
                        off_id = native["scene.synthetic_off_import"]["id"]
                        before_b = hass.states.get(b.entity_id)
                        inspection = await command(ws, 19, "lightcadence/ha_scene_inspect", entry_id=entry_id, scene_id=rgb_id)
                        assert inspection["success"], inspection
                        target = inspection["result"]
                        assert target["importable"] and target["targets"] == [{"device_id": b.id, "entity_id": b.entity_id, "rgb": [64,128,255], "brightness": 120}], target
                        unsupported = await command(ws, 20, "lightcadence/ha_scene_inspect", entry_id=entry_id, scene_id=off_id)
                        assert unsupported["success"] and unsupported["result"]["importable"], unsupported
                        assert unsupported["result"]["projection_targets"][0]["raw"] == {"state":"off"}, unsupported
                        args = {"entry_id": entry_id, "scene_id": rgb_id, "fingerprint": target["fingerprint"],
                                "instance_id": instance, "revision": 2, "name": "Imported synthetic RGB"}
                        changed = await command(ws, 21, "lightcadence/ha_scene_import", **{**args, "fingerprint": "0"*64})
                        assert not changed["success"] and changed["error"]["code"] == "stale_revision", changed
                        hs_id = native["scene.synthetic_hs_import"]["id"]
                        hs = await command(ws, 22, "lightcadence/ha_scene_inspect", entry_id=entry_id, scene_id=hs_id)
                        assert hs["success"] and not hs["result"]["importable"], hs
                        imported = await command(ws, 23, "lightcadence/ha_scene_import", **args)
                        assert imported["success"], imported
                        lib = imported["result"]["library"]
                        assert lib["revision"] == 3 and len(lib["zones"]) == 2 and len(lib["scenes"]) == 1
                        assert lib["scenes"][0]["ha_source"]["registry_id"] == rgb_id
                        assert lib["zones"][-1]["devices"] == [b.id]
                        assert imported["result"]["sessions"] == [snapshot]
                        assert hass.states.get(b.entity_id) == before_b
                        repeated = await command(ws, 24, "lightcadence/ha_scene_import", **args)
                        assert not repeated["success"] and repeated["error"]["code"] == "stale_revision"
                        denied_hs = await command(ws, 25, "lightcadence/ha_scene_import", **{**args, "revision": 3, "scene_id": hs_id, "fingerprint": hs["result"]["fingerprint"]})
                        assert not denied_hs["success"], denied_hs
                        off_saved = await command(ws, 26, "lightcadence/ha_scene_import", **{**args, "revision": 3, "name": "Off copy", "scene_id": off_id, "fingerprint": unsupported["result"]["fingerprint"]})
                        assert off_saved["success"], off_saved
                        off_scene = off_saved["result"]["library"]["scenes"][-1]
                        assert off_scene["effect"]["mixed_targets"][b.id] == {"red":0., "green":0., "blue":0., "brightness":0., "power_off":True}, off_scene
                        mixed_id = native["scene.synthetic_mixed_import"]["id"]
                        mixed = await command(ws, 27, "lightcadence/ha_scene_inspect", entry_id=entry_id, scene_id=mixed_id)
                        assert mixed["success"] and mixed["result"]["importable"], mixed
                        mixed_saved = await command(ws, 28, "lightcadence/ha_scene_import", **{**args, "revision": 4, "name": "Mixed copy", "scene_id": mixed_id, "fingerprint": mixed["result"]["fingerprint"]})
                        assert mixed_saved["success"], mixed_saved
                        imported_library = mixed_saved["result"]["library"]
                        assert imported_library["revision"] == 5 and len(imported_library["scenes"]) == 3, imported_library
                        fixed = imported_library["scenes"][-1]
                        assert fixed["effect"]["kind"] == "mixed_static", fixed
                        assert fixed["effect"]["mixed_targets"][b.id] == {"red":1., "green":1., "blue":1., "brightness":128/255, "kelvin":3000}, fixed
                        assert fixed["effect"]["mixed_targets"][a.id]["power_off"] is True, fixed
                        assert fixed["stop_policy"] == "restore"
                        assert mixed_saved["result"]["sessions"] == [snapshot]
                        assert hass.states.get(b.entity_id) == before_b
                    async with await auth(session, ordinary) as ws:
                        panels = await command(ws, 1, "get_panels")
                        assert "lightcadence" not in panels["result"] and "lightcadence-simulation" not in panels["result"]
                        for i, kind, args in [
                            (2, "lightcadence/catalog", {}),
                            (3, "lightcadence/state", {"entry_id": entry_id}),
                            (4, "lightcadence/preview", {"entry_id": entry_id, "payload": payload}),
                            (5, "lightcadence/physical", {"entry_id": entry_id, "payload": payload}),
                            (6, "lightcadence/preview", {"entry_id": entry_id, "payload": floor}),
                            (7, "lightcadence/ha_scenes", {}),
                            (8, "lightcadence/ha_scene_inspect", {"entry_id": entry_id, "scene_id": rgb_id}),
                            (9, "lightcadence/ha_scene_import", args),
                        ]:
                            denied = await command(ws, i, kind, **args)
                            assert not denied["success"] and denied["error"]["code"] == "unauthorized", denied
                    async with await auth(session, admin) as ws:
                        reconnect = await command(ws, 1, "lightcadence/state", entry_id=entry_id)
                        assert reconnect["result"]["sessions"] == [snapshot]
                        assert reconnect["result"]["library"] == imported_library
                        # Disable a selected light while preview is running.
                        # Stop must remain possible after the catalog changes.
                        registry.async_update_entity(renamed.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
                        stopped = await command(ws, 2, "lightcadence/preview", entry_id=entry_id,
                            payload={"op": "stop", "session_id": snapshot["id"], "revision": snapshot["revision"]})
                        assert stopped["success"] and stopped["result"]["sessions"][0]["phase"] == "stopped"
                        assert stopped["result"]["targets"] == {}
                        # A local related light remains visible in the read-only catalog,
                        # but cannot acquire an independent show lease, even after a rename.
                        registry.async_update_entity(renamed.entity_id, disabled_by=None)
                        alias = registry.async_get_or_create("light", "demo", "synthetic-related",
                                                            suggested_object_id="synthetic_related")
                        # This is a new manually drawn floor, not the earlier imported draft.
                        grouped = {**{k:v for k,v in floor.items() if k!="identity_review"}, "revision": imported_library["revision"], "value": {"name":"Grouped floor", "width":10,"height":8,
                            "features":[{**feature("primary","lamp",[[1,1]],a.id),"related_device_ids":[alias.id]}]}}
                        rejected = await command(ws, 3, "lightcadence/preview", entry_id=entry_id,
                            payload={**grouped,"value":{**grouped["value"],"features":[
                                {**grouped["value"]["features"][0],"related_device_ids":[disabled.id]}]}})
                        assert not rejected["success"] and rejected["error"]["code"] == "invalid_selection", rejected
                        added = await command(ws, 4, "lightcadence/preview", entry_id=entry_id, payload=grouped)
                        assert added["success"] and added["result"]["library"]["revision"] == imported_library["revision"] + 1, added
                        grouped_revision = added["result"]["library"]["revision"]
                        alias2 = registry.async_update_entity(alias.entity_id, new_entity_id="light.synthetic_related_renamed")
                        assert alias2.id == alias.id
                        hass.states.async_set(alias2.entity_id,"on",{"color_mode":"hs","hs_color":(90.,50.),"brightness":100})
                        cache = await command(ws, 5, "lightcadence/catalog")
                        row = next(x for x in cache["result"]["lights"] if x["id"] == alias.id)
                        assert row["observation"]["status"] == "cached_hs", row
                        rejected = await command(ws, 6, "lightcadence/preview", entry_id=entry_id,
                            payload={**payload,"request_id":"related","devices":[alias.id]})
                        assert not rejected["success"] and rejected["error"]["code"] == "invalid_request", rejected
                        before = await command(ws, 7, "lightcadence/state", entry_id=entry_id)
                        assert before["result"]["sessions"] == stopped["result"]["sessions"]
                        source={"schema":"lightcadence-handoff.v1","status":"LOCAL_PRIVATE_REVIEW_ONLY_NOT_LIBRARY_IMPORT","devices":[{"local_key":"one","primary_entity_id":b.entity_id,"related_entity_ids":[],"ha_registry_id":None}],"native_scenes":[{"id":"s","name":"Synthetic","entities":{b.entity_id:{"state":"off"}}}],"scene_matrix":[{"local_key":"one","primary_entity_id":b.entity_id,"null_means":"absent","targets":{"s":{"state":"off"}}}]}
                        prepare={"op":"scene_draft_prepare","instance_id":instance,"revision":grouped_revision,"document":source,"name":"Synthetic draft"}
                        async with await auth(session,admin) as draft_ws:
                            result=await command(draft_ws,1,"lightcadence/preview",entry_id=entry_id,payload=prepare)
                            assert result["success"],result
                            value=result["result"]["prepared_scene_draft"]
                            assert value["devices"][0]["binding"] is None
                            value["devices"][0]["binding"]={"id":b.id,"entity_id":b.entity_id}
                            saved=await command(draft_ws,2,"lightcadence/preview",entry_id=entry_id,payload={"op":"library_save","kind":"scene_drafts","instance_id":instance,"revision":grouped_revision,"id":None,"value":value})
                            assert saved["success"] and saved["result"]["library"]["revision"]==grouped_revision+1,saved
                            draft_revision = saved["result"]["library"]["revision"]
                            review=await command(draft_ws,3,"lightcadence/preview",entry_id=entry_id,payload={"op":"scene_draft_review","instance_id":instance,"revision":draft_revision,"value":value,"scene_key":"s"})
                            assert review["success"] and review["result"]["scene_draft_review"]["targets"]["one"]["status"]=="preview_only",review
                            assert review["result"]["sessions"]==before["result"]["sessions"]
                        assert await hass.config_entries.async_unload(entry_id)
                        missing = await command(ws, 8, "lightcadence/state", entry_id=entry_id)
                        assert not missing["success"] and missing["error"]["code"] == "not_found"
                    await physical_path(hass, session, admin, ordinary, entry_id, registry, renamed, b)
                    await simulation_path(hass, session, admin, ordinary, b)
                print("HA_RUNTIME_CONFIG_FLOW_AUTH_REGISTRY_RENAME_RECONNECT_STOP=PASS\\nHA_RUNTIME_ADMIN_PANEL_ASSET=PASS")
            finally:
                await hass.async_stop()
    finally:
        await engine.cleanup()


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=runner.create_event_loop)
