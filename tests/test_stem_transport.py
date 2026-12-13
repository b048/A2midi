"""Real loopback HTTP: exact PCM, capability/host/origin checks and bounded routes."""
import hashlib,http.client,json,sys,tempfile,threading,unittest,wave
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stem_transport as t
from stem_chunks import NAMES,RATE,MAX_FRAMES

class Transport(unittest.TestCase):
    def test_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);meta={};expected={};total=MAX_FRAMES+7
            for i,name in enumerate(NAMES):
                p=folder/(name+".wav")
                frame=(i+1).to_bytes(2,"little",signed=True)+(-i-1).to_bytes(2,"little",signed=True)
                expected[name]=frame
                with wave.open(str(p),"wb") as f:
                    f.setnchannels(2);f.setsampwidth(2);f.setframerate(RATE);f.writeframes(frame*total)
                meta[name]={"file":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"frames":total,"sample_rate":RATE,"channels":2}
            (folder/"report.json").write_text(json.dumps({"separation":{"stems":meta}}))
            before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
            with t.local_transport(folder) as s:
                self.assertEqual(s.server_address[0],"127.0.0.1")
                th=threading.Thread(target=s.serve_forever,daemon=True);th.start()
                try:
                    host="127.0.0.1:"+str(s.server_port)
                    valid={"X-A2midi-Token":s.token}
                    def req(path,headers=None,method="GET"):
                        conn=http.client.HTTPConnection("127.0.0.1",s.server_port,timeout=5)
                        try:
                            conn.request(method,path,headers=valid if headers is None else headers)
                            r=conn.getresponse();return r.status,r.read(),dict(r.getheaders())
                        finally:conn.close()
                    status,body,h=req("/meta")
                    self.assertEqual(status,200)
                    self.assertEqual(json.loads(body)["total_frames"],total)
                    self.assertEqual(json.loads(body)["stems"],list(NAMES))
                    self.assertEqual(h["Cache-Control"],"no-store")
                    self.assertNotIn("Access-Control-Allow-Origin",h)
                    for headers in ({},{"X-A2midi-Token":"wrong"},{**valid,"Host":"evil.example"},
                                    {**valid,"Origin":"https://evil.example"},{**valid,"Origin":"null"},
                                    {**valid,"Sec-Fetch-Site":"cross-site"}):
                        self.assertEqual(req("/meta",headers)[0],403)
                    self.assertEqual(req("/meta",{**valid,"Origin":"http://"+host})[0],200)
                    self.assertEqual(req("/meta",method="POST")[0],405)
                    self.assertEqual(req("/meta",method="OPTIONS")[0],405)
                    for p in ("/report.json","/../report.json","/chunk?start=-1&count=1","/chunk?start=0&count=1&file=piano.wav"):
                        self.assertEqual(req(p)[0],404)
                    for p in (f"/chunk?start=0&count={MAX_FRAMES+1}",f"/chunk?start={total+1}&count=1","/chunk?start=0&count=0"):
                        self.assertEqual(req(p)[0],400)
                    for start,count in ((0,MAX_FRAMES),(MAX_FRAMES-1,8),(total,1)):
                        status,body,h=req(f"/chunk?start={start}&count={count}")
                        n=min(count,total-start)
                        self.assertEqual(status,200)
                        self.assertEqual(body,b"".join(expected[k]*n for k in NAMES))
                        self.assertEqual((int(h["X-Start-Frame"]),int(h["X-Frame-Count"])),(start,n))
                    self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()})
                    with (folder/"bass.wav").open("ab") as f:f.write(b"changed")
                    self.assertEqual(req("/chunk?start=0&count=1")[0],409)
                finally:s.shutdown();th.join(5)
                self.assertFalse(th.is_alive())
            print(json.dumps({"local_transport":"PASS","loopback":True,"token_required":True,"cross_origin_denied":True,"max_payload_bytes":MAX_FRAMES*4*6,"exact_pcm":True,"eof":True,"mutation_rejected":True,"source_unchanged_before_intentional_tamper":True,"actual_audio":False}),flush=True)
if __name__=="__main__":unittest.main(verbosity=2)
