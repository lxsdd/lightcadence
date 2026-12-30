"""One-profile service review; idle on process launch. Requires writer deployment."""
import asyncio
import json
import os
import signal
import stat
from pathlib import Path
from capture_broker import ApprovedProfile,Broker,listen

# Proposed fixed deployment paths; no browser or network input can change them.
PROFILE=Path("/etc/lightcadence/dj-capture-profile.json")
SOCKET=Path("/run/lightcadence-capture-ipc/dj.sock")

def load_profile():
    fd=os.open(PROFILE,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"r",encoding="utf-8") as file:
        meta=os.fstat(file.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid!=0 or meta.st_mode&0o022 or meta.st_size>4096:
            raise ValueError("unprotected_profile")
        record=json.load(file)
    required={"schema","selector","usb_vendor","usb_product","usb_port","label"}
    if not isinstance(record,dict) or set(record)!=required or type(record["schema"]) is not int or record["schema"]!=1:
        raise ValueError("invalid_profile")
    if any(not isinstance(record[key],str) or not record[key] or len(record[key])>256
           for key in required-{"schema"}):
        raise ValueError("invalid_profile")
    return ApprovedProfile(**{k:v for k,v in record.items() if k!="schema"})

async def serve(profile):
    # The systemd bind alias must still refer to the exact inode inspected
    # at deployment. A renamed or substituted host path never opens capture.
    expected=os.environ.get("LC_CAPTURE_IPC_ID","")
    meta=SOCKET.parent.lstat()
    if (expected!=f"{meta.st_dev}:{meta.st_ino}" or not stat.S_ISDIR(meta.st_mode)
            or meta.st_uid!=os.geteuid() or meta.st_gid!=os.getegid() or meta.st_mode&0o027):
        raise ValueError("unverified_capture_ipc")
    broker=Broker(profile.argv)
    server=await listen(SOCKET,broker)
    inode=SOCKET.lstat()
    stop=asyncio.Event()
    loop=asyncio.get_running_loop()
    for sig in (signal.SIGTERM,signal.SIGINT):
        loop.add_signal_handler(sig,stop.set)
    try:
        # No capture until exact start handshake from protected socket.
        async with server:
            await stop.wait()
    finally:
        server.close()
        await server.wait_closed()
        clean=await broker.shutdown()
        try:
            now=SOCKET.lstat()
            if stat.S_ISSOCK(now.st_mode) and (now.st_dev,now.st_ino)==(inode.st_dev,inode.st_ino):
                SOCKET.unlink()
        except FileNotFoundError:
            pass
        if not clean:
            raise RuntimeError("capture_cleanup_unconfirmed")

if __name__=="__main__":
    os.umask(0o077)
    asyncio.run(serve(load_profile()))
