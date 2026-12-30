"""Loopback-only Chromium review fixture. Actual EngineClient/server/HA handler
function body, HA framework decorators replaced by this synthetic adapter.
No real HA, lamps, media retrieval or PCM persistence. All file PCM generated
by the browser test. No production authorization or credentials involved.
"""
import asyncio, ast, json, os, sys, types
from pathlib import Path
from aiohttp import web, ClientSession
ROOT=Path(os.environ.get("LIGHTCADENCE_REVIEW_SOURCE",Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(ROOT))
pkg=types.ModuleType("review_lc");pkg.__path__=[str(ROOT/"custom_components/lightcadence")];sys.modules[pkg.__name__]=pkg
from review_lc.client import EngineClient, EngineError
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app
src=ROOT/"custom_components/lightcadence/__init__.py"
tree=ast.parse(src.read_text())
handler=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=="ws_browser_audio")
handler.decorator_list=[]
class Connection:
    def __init__(self):self.reply=None
    def send_error(self,id,code,message):self.reply={"error":{"code":code,"message":message}}
    def send_result(self,id,result):self.reply={"result":result}
async def main():
    runtime=PreviewRuntime()
    records=[]; mode="none"; seen=0
    @web.middleware
    async def fault(request,handler):
        nonlocal mode,seen
        if request.path.startswith("/v1/audio/frame/"):
            row={"op":"frame","id":request.match_info["source"],"seq":int(request.query["sequence"])}
            records.append(row)
            current=mode
            if current=="lost":
                mode="none";runtime.audio.close(row["id"])
            if current=="rate" or current=="repeat":
                if current=="rate":mode="none"
                return web.json_response({"reason":"rate_limited"},status=400)
            if current=="stale":
                mode="none";return web.json_response({},status=409)
            reply=await handler(request)
            row["http_status"]=reply.status
            if current in ("timeout","stop") and reply.status==200:
                mode="none";seen+=1
                await asyncio.sleep(2.2)
            return reply
        if request.path=="/v1/audio/source":records.append({"op":(await request.json())["op"]})
        return await handler(request)
    token="synthetic_only_token_"+"x"*32
    engine=create_app(token,runtime);engine.middlewares.append(fault)
    eng=web.AppRunner(engine);await eng.setup();site=web.TCPSite(eng,"127.0.0.1",0);await site.start()
    port=site._server.sockets[0].getsockname()[1]
    async with ClientSession() as session:
        client=EngineClient(session,port,token);client.workspace_ready=True
        conn=Connection()
        scope={"active_clients":lambda _:{"review":client},"EngineError":EngineError}
        exec(compile(ast.Module(body=[handler],type_ignores=[]),str(src),"exec"),scope)
        async def page(req):
            return web.Response(text="<html><script type=module src='/panel.js'></script></html>",content_type="text/html")
        async def bundle(req):return web.FileResponse(ROOT/"custom_components/lightcadence/frontend/panel.js")
        async def frame(req):
            p=await req.json()
            # Each request uses this fixed synthetic connection, except an
            # explicit negative-test foreign connection. Store no PCM.
            c=Connection() if req.query.get("foreign")=="1" else conn
            await scope["ws_browser_audio"](None,c,{"id":1,"entry_id":"review","payload":p})
            if c.reply.get("error"):records.append({"op":"error","code":c.reply["error"]["code"],"request":p.get("op")})
            return web.json_response(c.reply)
        async def state(req):
            return web.json_response({"instance":runtime.instance_id,"records":records,"sources":runtime.audio.snapshot(),"seen":seen})
        async def control(req):
            nonlocal mode
            mode=(await req.json())["fault"]
            if mode=="expired":client.browser_audio=(*client.browser_audio[:3],0)
            return web.json_response({"ok":True})
        app=web.Application();app.add_routes([web.get("/",page),web.get("/panel.js",bundle),web.post("/frame",frame),web.get("/state",state),web.post("/fault",control)])
        runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,"127.0.0.1",0);await site.start()
        print(site._server.sockets[0].getsockname()[1],flush=True)
        try:await asyncio.Event().wait()
        finally:await runner.cleanup();await eng.cleanup()
if __name__=="__main__":asyncio.run(main())
