"""Independent OfflineAudioContext continuity oracle using real local PCM chunks."""
import hashlib,json,struct,sys,tempfile,threading,wave
from pathlib import Path
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stem_continuous import browser_transport
from stem_chunks import NAMES,RATE

def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp);start=59*RATE;count=5*RATE+137;total=start+count;meta={}
        for k,n in enumerate(NAMES):
            p=folder/(n+".wav")
            with wave.open(str(p),"wb") as f:
                f.setnchannels(2);f.setsampwidth(2);f.setframerate(RATE)
                for i in range(0,start,16384):f.writeframesraw(bytes(4*min(16384,start-i)))
                for i in range(0,count,16384):
                    block=bytearray()
                    for q in range(i,min(i+16384,count)):
                        a=1000+(q*17+k*311)%10000
                        block.extend(struct.pack("<hh",a,-a))
                    f.writeframesraw(block)
            meta[n]={"file":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"frames":total,"sample_rate":RATE,"channels":2}
        (folder/"report.json").write_text(json.dumps({"separation":{"stems":meta}}))
        before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
        with browser_transport(folder) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(headless=True)
                    try:
                        page=browser.new_page();url="http://127.0.0.1:"+str(server.server_port)
                        errors=[];external=[]
                        page.on("pageerror",lambda e:errors.append(str(e)))
                        page.on("request",lambda r:external.append(r.url) if not r.url.startswith(url+"/") else None)
                        response=page.goto(url+"/")
                        assert "unsafe-eval" not in response.headers["content-security-policy"]
                        result=page.evaluate("""async ({token,start,count,total})=>{
                            const {ChunkSchedule,RATE,LEAD}=await import('/stem_schedule.mjs');
                            const plan=new ChunkSchedule(total);plan.reset(start);
                            const lead=Math.round(LEAD*RATE),length=lead+count+64;
                            const ctx=new OfflineAudioContext(2,length,RATE);
                            const master=ctx.createGain();master.gain.value=1/6;master.connect(ctx.destination);
                            let req,boundaries=[],frames=0;
                            while((req=plan.request(0))){
                                const response=await fetch('/chunk?start='+req.start+'&count='+req.frames,{headers:{'X-A2midi-Token':token},cache:'no-store'});
                                if(!response.ok||Number(response.headers.get('X-Start-Frame'))!==req.start||Number(response.headers.get('X-Frame-Count'))!==req.frames)throw Error('Bad PCM response');
                                const raw=await response.arrayBuffer();
                                if(raw.byteLength!==req.frames*24)throw Error('Bad PCM length');
                                const view=new DataView(raw),chunk=plan.accept(req,req.frames,0);
                                if(!chunk||chunk.underrun)throw Error('Unexpected schedule');
                                for(let k=0;k<6;k++){
                                    const b=ctx.createBuffer(2,req.frames,RATE);
                                    for(let ch=0;ch<2;ch++){
                                        const out=b.getChannelData(ch);
                                        for(let i=0;i<req.frames;i++)out[i]=view.getInt16(k*req.frames*4+i*4+ch*2,true)/32768;
                                    }
                                    const src=ctx.createBufferSource();src.buffer=b;src.connect(master);src.start(chunk.when);
                                }
                                boundaries.push({start:chunk.start,frames:chunk.frames,when:chunk.when,end:chunk.end});
                                frames+=req.frames;
                            }
                            if(frames!==count||boundaries.length!==3)throw Error('Wrong chunk coverage');
                            const rendered=await ctx.startRendering();
                            let maxError=0,bad=0,unexpectedSilence=0;
                            for(let ch=0;ch<2;ch++){
                                const samples=rendered.getChannelData(ch);
                                for(let i=0;i<length;i++){
                                    const q=i-lead;let expected=0;
                                    if(q>=0&&q<count){
                                        for(let k=0;k<6;k++)expected+=1000+(q*17+k*311)%10000;
                                        expected*= (ch===0?1:-1)/(6*32768);
                                        if(samples[i]===0)unexpectedSilence++;
                                    }
                                    const err=Math.abs(samples[i]-expected);
                                    maxError=Math.max(maxError,err);if(err>1e-6)bad++;
                                }
                            }
                            return {frames,channels:2,boundaries,lead,maxError,bad,unexpectedSilence,renderedSamples:length*2};
                        }""",{"token":server.token,"start":start,"count":count,"total":total})
                        assert result["frames"]==count and result["bad"]==0 and result["unexpectedSilence"]==0,result
                        assert all(a["end"]==b["when"] for a,b in zip(result["boundaries"],result["boundaries"][1:]))
                        assert not errors,errors
                        assert not external,external
                        print(json.dumps({"offline_continuity":"PASS","browser":browser.version,"source_seconds":total/RATE,"window_start_seconds":59,"frames":count,"max_abs_error":result["maxError"],"bad_samples":result["bad"],"unexpected_silence":result["unexpectedSilence"],"rendered_samples":result["renderedSamples"],"hardware_audibility":False,"independent_offline_graph":True}),flush=True)
                    finally:browser.close()
            finally:server.shutdown();thread.join(5)
        assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
if __name__=="__main__":main()
