"""One-time host provisioner called only by sealed R30 installer.

No audio capture or HA container reconfiguration. Existing /config bind is
reused. The original LightCadence activation remains a separate transaction;
new capture-only resources can be removed on failed activation.
"""
import json
import os
import pwd
import grp
import re
import stat
import subprocess
import sys
import hashlib
from pathlib import Path

NAME="lightcadence-dj-capture"
UNIT=Path("/etc/systemd/system")/(NAME+".service")
CODE=Path("/opt")/NAME
CONF=Path("/etc/lightcadence")
PROFILE=CONF/"dj-capture-profile.json"
ALIAS="/run/lightcadence-capture-ipc"
SELECTOR="plughw:CARD=CODEC,DEV=0"
FILES=("capture_broker.py","capture_service.py","LightCadence_DJ_LineIn_R24.py")


def run(*args):
    return subprocess.check_output(args,stderr=subprocess.STDOUT,text=True,timeout=45).strip()


def require(ok,reason):
    if not ok:raise RuntimeError(reason)


def protected(path,*,owner=0):
    st=path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid==owner and not st.st_mode&0o022,"CAPTURE_UNPROTECTED_DIRECTORY")
    return st


def write_new(path,data,mode,uid=0,gid=0):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as file:
        os.fchown(file.fileno(),uid,gid)
        os.fchmod(file.fileno(),mode)
        file.write(data)
        file.flush();os.fsync(file.fileno())


def unit_text(ipc,identity):
    require(re.fullmatch(r"/[A-Za-z0-9_./-]+",str(ipc)) is not None,"CAPTURE_INVALID_IPC_PATH")
    require(re.fullmatch(r"[0-9]+:[0-9]+",identity) is not None,"CAPTURE_INVALID_IPC_ID")
    return f"""[Unit]
Description=LightCadence DJ capture (starts idle)
After=local-fs.target
[Service]
Type=simple
User={NAME}
Group={NAME}
SupplementaryGroups=audio
UMask=0077
Environment=LC_CAPTURE_IPC_ID={identity}
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/usr/bin/python3 -B {CODE}/capture_service.py
BindPaths={ipc}:{ALIAS}
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths={ALIAS}
RestrictAddressFamilies=AF_UNIX
KillMode=control-group
TimeoutStopSec=15
Restart=no
[Install]
WantedBy=multi-user.target
"""


def preflight(ha_config,source,hashes,*,approve=False):
    require(os.geteuid()==0,"CAPTURE_ROOT_REQUIRED")
    require(approve is True,"CAPTURE_EXPLICIT_PROFILE_CONSENT_REQUIRED")
    require(Path("/usr/bin/python3").is_file() and Path("/usr/bin/ffmpeg").is_file(),"CAPTURE_EXISTING_DEPENDENCIES_REQUIRED")
    config=Path(ha_config)
    require(config.resolve(strict=True)==config,"CAPTURE_CONFIG_SYMLINK")
    for parent in (*reversed(config.parents),config):protected(parent)
    info=json.loads(run("docker","inspect","homeassistant"))[0]
    mounts=[m for m in info.get("Mounts",[]) if m["Destination"]=="/config"]
    require(len(mounts)==1 and mounts[0]["Type"]=="bind" and mounts[0]["Source"]==str(config),"CAPTURE_HA_BIND_MISMATCH")
    require(run("docker","exec","homeassistant","python","-c","import os;print(os.geteuid())")=="0","CAPTURE_HA_UID_UNSUPPORTED")
    for n in FILES:
        p=source/n
        require(p.is_file() and not p.is_symlink() and hashlib.sha256(p.read_bytes()).hexdigest()==hashes[n],"CAPTURE_SOURCE_HASH")
    # Exact current enumerated capture endpoint; no sound read or FFmpeg capture.
    sys.path.insert(0,str(source))
    from capture_broker import ApprovedProfile
    import LightCadence_DJ_LineIn_R24 as r24
    rows=[r for r in r24.list_alsa_devices("/usr/bin/ffmpeg") if r.selector==SELECTOR]
    require(len(rows)==1 and "USB" in rows[0].label.upper(),"CAPTURE_UCA202_UNIQUE_SELECTOR_REQUIRED")
    proc=Path("/proc/asound");cards=[p for p in proc.glob("card*") if p.name[4:].isdigit() and (p/"id").is_file() and (p/"id").read_text().strip()=="CODEC"]
    require(len(cards)==1,"CAPTURE_CARD_AMBIGUOUS")
    sysdev=(Path("/sys/class/sound")/cards[0].name/"device").resolve(strict=True)
    usb=next((p for p in (sysdev,*sysdev.parents) if (p/"idVendor").is_file() and (p/"idProduct").is_file()),None)
    require(usb is not None,"CAPTURE_USB_IDENTITY_MISSING")
    # /proc PCM labels often say only "USB Audio". The actual USB device
    # product descriptor, not that generic PCM label, supplies the identity.
    product=(usb/"product").read_text().strip() if (usb/"product").is_file() else ""
    require("CODEC" in product.upper() or "UCA202" in product.upper(),"CAPTURE_USB_PRODUCT_UNCONFIRMED")
    profile=dict(selector=SELECTOR,label=rows[0].label,usb_vendor=(usb/"idVendor").read_text().strip(),usb_product=(usb/"idProduct").read_text().strip(),usb_port=usb.name)
    ApprovedProfile(**profile).argv()
    print("LC_CAPTURE_PROFILE_OBSERVED",json.dumps(profile,ensure_ascii=False),flush=True)
    return config,profile


def provision(ha_config,source,hashes,*,approve=False):
    config,profile=preflight(ha_config,source,hashes,approve=approve)
    ipc=config/".lightcadence-capture-ipc"
    # Never overwrite existing service/profile/account or remove a foreign socket.
    for p in (CODE,UNIT,PROFILE,ipc):
        require(not p.exists() and not p.is_symlink(),"CAPTURE_EXISTING_RESOURCE_REFUSED")
    for lookup in (pwd.getpwnam,grp.getgrnam):
        try:lookup(NAME)
        except KeyError:pass
        else:raise RuntimeError("CAPTURE_EXISTING_ACCOUNT_REFUSED")
    created=[];account=False;group=False;service=False
    def rollback():
        nonlocal service
        if service:
            run("systemctl","disable","--now",NAME+".service")
            service=False
        for p in reversed(created):
            if p.is_file():p.unlink()
            elif p.is_dir():p.rmdir()
        run("systemctl","daemon-reload")
        if account:run("userdel",NAME)
        if group:run("groupdel",NAME)
    try:
        # Dedicated no-login identity, only audio supplementary group.
        run("groupadd","--system",NAME);group=True
        run("useradd","--system","--gid",NAME,"--no-create-home","--shell","/usr/sbin/nologin",NAME);account=True
        uid=pwd.getpwnam(NAME).pw_uid;gid=grp.getgrnam(NAME).gr_gid
        grp.getgrnam("audio")
        CODE.mkdir(mode=0o755);created.append(CODE);os.chmod(CODE,0o755)
        for n in FILES:
            dest=CODE/n;write_new(dest,(source/n).read_bytes(),0o644);created.append(dest)
        if not CONF.exists():
            CONF.mkdir(mode=0o750);os.chown(CONF,0,gid);os.chmod(CONF,0o750);created.append(CONF)
        else:
            protected(CONF)
            require(CONF.stat().st_mode&0o001 or (CONF.stat().st_gid==gid and CONF.stat().st_mode&0o010),"CAPTURE_CONFIG_PARENT")
        write_new(PROFILE,json.dumps({"schema":1,**profile}).encode()+b"\n",0o640,0,gid);created.append(PROFILE)
        ipc.mkdir(mode=0o750);created.append(ipc);os.chown(ipc,uid,gid);os.chmod(ipc,0o750)
        st=protected(ipc,owner=uid)
        write_new(UNIT,unit_text(ipc,f"{st.st_dev}:{st.st_ino}").encode(),0o644);created.append(UNIT)
        run("systemd-analyze","verify",str(UNIT))
        run("systemctl","daemon-reload")
        service=True
        run("systemctl","enable","--now",NAME+".service")
        # Actual HA container reaches the mapped inode via existing /config.
        # STATUS only. No FFmpeg capture start.
        probe="import socket,time\nfor i in range(40):\n try:\n  with socket.socket(socket.AF_UNIX) as s:\n   s.settimeout(.5);s.connect('/config/.lightcadence-capture-ipc/dj.sock');s.sendall(b'LC1 STATUS\\n');assert s.recv(64)==b'IDLE\\n';print('IDLE');break\n except OSError:time.sleep(.2)\nelse:raise SystemExit(1)"
        require(run("docker","exec","homeassistant","python","-c",probe)=="IDLE","CAPTURE_HA_NATIVE_IPC_REFUSED")
        print("LC_CAPTURE_NATIVE_IPC_IDLE_PASS",flush=True)
        return rollback
    except BaseException:
        rollback()
        raise
