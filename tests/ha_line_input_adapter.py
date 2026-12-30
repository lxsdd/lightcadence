import asyncio,base64,json,unittest,sys
from unittest.mock import AsyncMock,Mock,patch
from contextlib import asynccontextmanager
from uuid import uuid4
from math import sin,pi
from struct import pack
from pathlib import Path
from custom_components.lightcadence.client import EngineClient,EngineError
from engine.lightcadence_engine.audio import AudioHub,FRAME_BYTES
from ha_line_input import Bridge,local_url,capture_args,forward_latest,run

class Backend(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now=[10.];self.hub=AudioHub(lambda:self.now[0]);self.c=EngineClient(None,17842,'x'*32,True);self.c.workspace_ready=True;self.owner=object();self.instance='instance';self.calls=[]
        async def req(path,payload=None,data=None,params=None):
            self.calls.append((path,payload))
            if path=='/audio/source':
                if payload['op']=='open':return dict(source_id=self.hub.open(payload['name'],payload['kind'],payload['clock_mapping']),sample_rate=48000,frame_samples=2048,format='s16le_mono')
                self.hub.close(payload['source_id']);return {'closed':True}
            sid=path.rsplit('/',1)[1];self.hub.push(sid,int(params['sequence']),data);return {'accepted':True}
        self.c._audio_request=req
    async def open(self,kind=True):
        payload={'op':'open','instance_id':self.instance};
        if kind:payload['kind']='line_input'
        return (await self.c.browser_audio_command(self.owner,payload))['source_id']
    async def frame(self,sid,seq=0,owner=None):
        pcm=b''.join(pack('<h',round(10000*sin(2*pi*100*i/48000))) for i in range(2048));return await self.c.browser_audio_command(owner if owner is not None else self.owner,dict(op='frame',instance_id=self.instance,source_id=sid,sequence=seq,pcm=base64.b64encode(pcm).decode()))
    async def test_source_and_synthetic_pcm(self):
        sid=await self.open();self.assertEqual(self.hub.snapshot()[0]['kind'],'ha_line_input');self.assertEqual(self.hub.snapshot()[0]['name'],'Line-In (DJ-Audio)');self.assertTrue((await self.frame(sid))['accepted']);a=self.hub.snapshot()[0];self.assertEqual(a['status'],'live');self.assertGreater(a['bands'][0],a['bands'][1]);self.assertFalse(a['playback_clock_verified']);self.assertIsNone(a['read_to_engine_seconds'])
        self.assertTrue((await self.c.browser_audio_command(self.owner,dict(op='close',instance_id=self.instance,source_id=sid)))['closed']);self.assertEqual(self.hub.snapshot(),[])
    async def test_single_slot_excludes_file_both_orders(self):
        sid=await self.open();calls=len(self.calls)
        with self.assertRaises(ValueError):await self.open(False)
        self.assertEqual(len(self.calls),calls)
        with self.assertRaises(ValueError):self.hub.open('file','browser_file','arrival_only')
        self.hub.close(sid);self.c.browser_audio=None;await self.open(False)
        with self.assertRaises(ValueError):await self.open()
        with self.assertRaises(ValueError):self.hub.open('line','ha_line_input','arrival_only')
    async def test_foreign_owner_invalid_seq_and_kind(self):
        for kind in ('microphone','browser_file','other',True):
            with self.assertRaises(ValueError):await self.c.browser_audio_command(self.owner,{'op':'open','instance_id':self.instance,'kind':kind})
        sid=await self.open();calls=len(self.calls)
        with self.assertRaises(ValueError):await self.frame(sid,owner=object())
        with self.assertRaises(ValueError):await self.frame(sid,True)
        self.assertEqual(len(self.calls),calls)
        await self.frame(sid);self.now[0]+=.001
        with self.assertRaises(ValueError):await self.frame(sid,1)
    async def test_expiry_and_untouched_file_route(self):
        sid=await self.open();await self.frame(sid);self.now[0]+=5.001;self.assertEqual(self.hub.snapshot(),[])
        # Original client and hub use same nominal inactivity bound.
        self.c.browser_audio=(self.owner,self.instance,sid,-100.);sid2=await self.open(False);self.assertEqual(self.hub.snapshot()[0]['kind'],'browser_file');self.assertNotEqual(sid,sid2)
    async def test_clock_fence(self):
        with self.assertRaises(ValueError):self.hub.open('line','ha_line_input','local_read_monotonic')
        sid=await self.open()
        with self.assertRaises(ValueError):self.hub.push(sid,0,bytes(FRAME_BYTES),self.now[0])
    async def test_simulation_and_busy_refused(self):
        self.c.simulation=True
        with self.assertRaises(EngineError):await self.open()
        self.c.simulation=False;self.c.browser_audio_busy=True
        with self.assertRaises(EngineError):await self.open()
class Adapter(unittest.IsolatedAsyncioTestCase):
    def test_local_routes(self):
        self.assertEqual(local_url('http://192.168.0.10:8123',True),('ws://192.168.0.10:8123/api/websocket','192.168.0.10',8123))
        self.assertEqual(local_url('https://192.168.0.10:8123')[0],'wss://192.168.0.10:8123/api/websocket')
        for x in ('https://example.com','https://8.8.8.8','http://192.168.0.10','https://192.168.0.10/a','https://admin:secret@192.168.0.1','https://192.168.0.1/?x=1','https://169.254.169.254','https://192.168.0.1:0'):
            with self.subTest(x=x),self.assertRaises(ValueError):local_url(x)
    def test_capture_explicit_not_shell(self):
        argv=capture_args(r'C:\ffmpeg\ffmpeg.exe','Line In (USB)');self.assertIn('audio=Line In (USB)',argv);self.assertEqual(argv[-1],'pipe:1');self.assertIn('-nostdin',argv)
        for name in ('','@DEFAULT','bad\0source'):
            with self.assertRaises(ValueError):capture_args('ffmpeg',name)
    async def test_exact_primary_auto_discovery(self):
        sid=str(uuid4());ws=Mock();ws.send=AsyncMock();ws.recv=AsyncMock(side_effect=[json.dumps(dict(id=1,type='result',success=True,result={'schema_version':1,'entries':['entry'],'physical_output_enabled':True})),json.dumps(dict(id=2,type='result',success=True,result={'instance_id':'instance'})),json.dumps(dict(id=3,type='result',success=True,result={'source_id':sid}))]);b=Bridge(ws,None)
        self.assertEqual(await b.open(),('instance',sid));self.assertEqual(json.loads(ws.send.call_args_list[0].args[0]),{'id':1,'type':'lightcadence/catalog','workspace':'primary'});self.assertEqual(json.loads(ws.send.call_args_list[1].args[0])['entry_id'],'entry')
    async def test_catalog_ambiguity_fails_before_source_open(self):
        for cat in ({'schema_version':1,'entries':['a','b'],'physical_output_enabled':True},{'schema_version':1,'entries':['a'],'physical_output_enabled':False,'simulation_only':True}):
            ws=Mock();ws.send=AsyncMock();ws.recv=AsyncMock(return_value=json.dumps(dict(id=1,type='result',success=True,result=cat)));b=Bridge(ws,None)
            with self.assertRaises(RuntimeError):await b.open()
            ws.send.assert_called_once()
    async def test_complete_protocol_and_no_write(self):
        sid=str(uuid4());messages=[dict(type='auth_required'),dict(type='auth_ok'),dict(id=1,type='result',success=True,result={'instance_id':'instance'}),dict(id=2,type='result',success=True,result={'source_id':sid}),dict(id=3,type='result',success=True,result={'accepted':True}),dict(id=4,type='result',success=True,result={'closed':True})]
        ws=Mock();ws.recv=AsyncMock(side_effect=[json.dumps(x) for x in messages]);ws.send=AsyncMock();b=Bridge(ws,'entry');await b.authenticate('synthetic');a,s=await b.open();await b.frame(a,s,0,bytes(4096));await b.close(a,s);sent=[json.loads(c.args[0]) for c in ws.send.call_args_list];self.assertEqual([x['type'] for x in sent],['auth','lightcadence/state']+['lightcadence/browser_audio']*3);self.assertEqual(sent[2]['payload']['kind'],'line_input');self.assertEqual(len(sent[3]['payload']['pcm']),5464)
    async def test_wrong_rpc_id_and_error_not_retried(self):
        for rid in (True,1.0,2):
            ws=Mock();ws.recv=AsyncMock(return_value=json.dumps({'id':rid,'type':'result','success':True,'result':{}}));ws.send=AsyncMock();b=Bridge(ws,'entry')
            with self.assertRaises(RuntimeError):await b.command('lightcadence/state')
            ws.send.assert_called_once()
    async def test_explicit_capture_lifecycle_fake_only(self):
        sid=str(uuid4());messages=[dict(type='auth_required'),dict(type='auth_ok'),dict(id=1,type='result',success=True,result={'instance_id':'instance'}),dict(id=2,type='result',success=True,result={'source_id':sid}),dict(id=3,type='result',success=True,result={'accepted':True}),dict(id=4,type='result',success=True,result={'closed':True})]
        ws=Mock();ws.recv=AsyncMock(side_effect=[json.dumps(x) for x in messages]);ws.send=AsyncMock();seen=[]
        @asynccontextmanager
        async def connect(url,**kwargs):
            seen.append((url,kwargs));yield ws
        proc=Mock(returncode=0);proc.wait=AsyncMock(return_value=0);proc.stdout=asyncio.StreamReader();proc.stdout.feed_data(bytes(4096));proc.stdout.feed_eof()
        with patch('ha_line_input.asyncio.create_subprocess_exec',new=AsyncMock(return_value=proc)) as create:
            await run('ws://192.168.0.10:8123/api/websocket','192.168.0.10',8123,'fake','entry',['ffmpeg','explicit'],connect)
            create.assert_awaited_once();self.assertEqual(create.call_args.args,('ffmpeg','explicit'))
        self.assertIsNone(seen[0][1]['proxy']);self.assertEqual(seen[0][1]['host'],'192.168.0.10')
        self.assertEqual(json.loads(ws.send.call_args_list[-1].args[0])['payload']['op'],'close')
    async def test_failed_frame_does_not_repeat_or_reconnect(self):
        sid=str(uuid4());messages=[dict(type='auth_required'),dict(type='auth_ok'),dict(id=1,type='result',success=True,result={'instance_id':'instance'}),dict(id=2,type='result',success=True,result={'source_id':sid}),dict(id=3,type='result',success=False,result={}),dict(id=4,type='result',success=True,result={'closed':True})]
        ws=Mock();ws.recv=AsyncMock(side_effect=[json.dumps(x) for x in messages]);ws.send=AsyncMock();opened=[]
        @asynccontextmanager
        async def connect(url,**kwargs):opened.append(url);yield ws
        proc=Mock(returncode=0);proc.wait=AsyncMock(return_value=0);proc.stdout=asyncio.StreamReader();proc.stdout.feed_data(bytes(4096));proc.stdout.feed_eof()
        with patch('ha_line_input.asyncio.create_subprocess_exec',new=AsyncMock(return_value=proc)) as create:
            with self.assertRaises(RuntimeError):await run('ws://192.168.0.10:8123/api/websocket','192.168.0.10',8123,'fake','entry',['ffmpeg','explicit'],connect)
            create.assert_awaited_once()
        self.assertEqual(len(opened),1);self.assertEqual([json.loads(x.args[0]).get('payload',{}).get('op') for x in ws.send.call_args_list],[None,None,'open','frame','close'])
    async def test_rate_limit_and_latest_only(self):
        reader=asyncio.StreamReader();got=[];first=asyncio.Event();resume=asyncio.Event();
        async def send(n,data):
            got.append(n)
            if n==0:first.set();await resume.wait()
        t=asyncio.create_task(forward_latest(reader,send));reader.feed_data(bytes(4096));await asyncio.wait_for(first.wait(),1)
        reader.feed_data(bytes(4096*8));reader.feed_eof();await asyncio.sleep(.02);resume.set();await asyncio.wait_for(t,1);self.assertEqual(got,[0,8])
    async def test_partial_tail_not_sent(self):
        reader=asyncio.StreamReader();reader.feed_data(bytes(11));reader.feed_eof();send=AsyncMock();await forward_latest(reader,send);send.assert_not_called()
if __name__=='__main__':unittest.main(verbosity=2)
