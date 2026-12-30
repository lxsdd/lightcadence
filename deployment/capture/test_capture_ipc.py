"""Native host-to-container UNIX bind qualification, no audio devices."""
import asyncio
import os
from pathlib import Path
import tempfile
import sys
from capture_broker import Broker, listen

PROBE="""import socket,sys
s=socket.socket(socket.AF_UNIX)
s.settimeout(3)
try:
 s.connect('/capture/dj.sock')
except (PermissionError,FileNotFoundError):
 if sys.argv[1]=='deny':raise SystemExit(0)
 raise
assert sys.argv[1]!='deny'
s.sendall(b'LC1 STATUS\\n');assert s.recv(64)==b'IDLE\\n'
s.close()
"""
async def main():
    image=sys.argv[1]
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp);os.chmod(path,0o750)
        broker=Broker(lambda:(_ for _ in ()).throw(AssertionError("idle status spawned process")))
        server=await listen(path/"dj.sock",broker)
        try:
            async def container(uid,gid,mode):
                process=await asyncio.create_subprocess_exec("docker","run","--rm","--network","none","--cap-drop","ALL",
                    "--user",f"{uid}:{gid}","--mount",f"type=bind,source={path},target=/capture,readonly",
                    "--entrypoint","python",image,"-c",PROBE,mode)
                assert await asyncio.wait_for(process.wait(),60)==0,mode
            await container(os.getuid(),os.getgid(),"allow")
            denied=65534 if os.getuid()!=65534 and os.getgid()!=65534 else 65533
            await container(denied,denied,"deny")
            assert broker.active is None
            print("CAPTURE_NATIVE_CONTAINER_BIND_PERMISSION_PASS",flush=True)
        finally:
            server.close();await server.wait_closed();await broker.shutdown()
asyncio.run(main())
