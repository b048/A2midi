"""Experimental offline six-stem synchronized mixer (bounded embedded PCM).
No model inference, no source mutation, no external web assets.
"""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import wave
from stem_viewer import NAMES

MAX_SECONDS=60
RATE=44100
MAX_BYTES=MAX_SECONDS*RATE*4

def build(folder,out):
    folder=Path(folder).resolve(strict=True)
    out=Path(out).absolute()
    if out.suffix.lower()!=".html" or not out.parent.is_dir():raise ValueError("Choose an HTML output in an existing directory")
    if out.exists() or out.is_symlink():raise FileExistsError(str(out))
    report=json.loads((folder/"report.json").read_text(encoding="utf-8"))
    stems=report.get("separation",{}).get("stems",{})
    if set(stems)!=set(NAMES):raise ValueError("Expected complete six-stem report")
    encoded={};frames=None
    for name in NAMES:
        p=folder/(name+".wav");meta=stems[name]
        if meta.get("file")!=p.name or not p.is_file():raise ValueError("Unexpected stem file")
        if p.stat().st_size>MAX_BYTES+65536:raise ValueError("Mixer prototype limited to 60 seconds per stem")
        raw=p.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=meta["sha256"]:raise ValueError("Stem hash mismatch: "+name)
        with wave.open(io.BytesIO(raw),"rb") as f:
            n=f.getnframes()
            if not 0<n<=MAX_SECONDS*RATE:raise ValueError("Mixer prototype limited to 60 seconds per stem")
            if (n,f.getframerate(),f.getnchannels(),f.getsampwidth())!=(meta["frames"],RATE,2,2) or meta["sample_rate"]!=RATE or meta["channels"]!=2:
                raise ValueError("Stem format mismatch: "+name)
            if frames is not None and frames!=n:raise ValueError("Stems not aligned")
            frames=n
            pcm=f.readframes(n)
            if len(pcm)!=4*n:raise ValueError("Truncated PCM")
            encoded[name]=base64.b64encode(pcm).decode("ascii")
    data=json.dumps({"rate":RATE,"frames":frames,"stems":encoded},separators=(",",":"))
    doc=HEAD+data+TAIL
    with out.open("x",encoding="utf-8") as f:f.write(doc)
    return {"frames":frames,"sample_rate":RATE,"stems":len(encoded),"max_seconds":MAX_SECONDS}

HEAD="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>A2midi synchronized mixer</title>
<style>body{font:15px system-ui;background:#131720;color:#e5e7eb;max-width:760px;margin:20px auto;padding:0 12px}section{background:#202735;padding:12px;margin:8px 0;border-radius:8px}button,input{accent-color:#46c4ba}button{padding:8px;margin:3px}input[type=range]{width:100%}label{display:block}p{color:#aab7cc}.transport{position:sticky;top:0;background:#131720;padding:8px 0}button:disabled{opacity:.45}</style>
<h1>A2midi · Six-stem mixer</h1><p>Experimental local synchronized playback, 60-second limit. Embedded audio: do not share this HTML unless authorized to share the underlying audio. Fixed 1/6 master gain provides headroom.</p>
<div class="transport"><button id="play">Play</button><button id="pause" disabled>Pause</button><button id="stop" disabled>Stop</button><span id="clock">0.00</span><input id="seek" aria-label="Position" type="range" min="0" value="0" step=".01"><p id="status" role="status">Ready</p></div><div id="tracks"></div>
<script id="payload" type="application/json">"""
TAIL="""</script><script>
"use strict";
const data=JSON.parse(document.querySelector('#payload').textContent);
document.querySelector('#payload').remove();
const names=Object.keys(data.stems),duration=data.frames/data.rate;
const controls={},buffers={},gains={};
const seek=document.querySelector('#seek'),status=document.querySelector('#status'),play=document.querySelector('#play'),pause=document.querySelector('#pause'),stop=document.querySelector('#stop');
seek.max=duration;
let ctx=null,master=null,sources=[],offset=0,started=0,playing=false,busy=false,epoch=0;
for(const name of names){
 const section=document.createElement('section');
 const title=document.createElement('strong');title.textContent=name==='other'?'Other (may include synth/effects)':name;section.append(title);
 const label=document.createElement('label');label.textContent='Volume ';
 const level=document.createElement('input');level.type='range';level.min=0;level.max=1;level.step=.01;level.value=1;level.setAttribute('aria-label',name+' volume');label.append(level);section.append(label);
 function toggle(text){const l=document.createElement('label'),c=document.createElement('input');c.type='checkbox';c.setAttribute('aria-label',name+' '+text);l.append(c,' '+text);section.append(l);return c}
 const mute=toggle('Mute'),solo=toggle('Solo');controls[name]={level,mute,solo};document.querySelector('#tracks').append(section);
 for(const e of [level,mute,solo])e.addEventListener('input',applyGains);
}
function effective(name){const c=controls[name],anySolo=names.some(n=>controls[n].solo.checked);return c.mute.checked||(anySolo&&!c.solo.checked)?0:Number(c.level.value)}
function applyGains(){if(ctx)for(const n of names)if(gains[n])gains[n].gain.value=effective(n)}
function makeGraph(context,destination){
 const m=context.createGain();m.gain.value=1/names.length;m.connect(destination);
 const gs={};for(const n of names){const g=context.createGain();g.gain.value=effective(n);g.connect(m);gs[n]=g}
 return {m,gs};
}
async function init(){
 if(!ctx){
  ctx=new (window.AudioContext||window.webkitAudioContext)();
  for(const n of names){
   const raw=atob(data.stems[n]);const buf=ctx.createBuffer(2,data.frames,data.rate);
   for(let ch=0;ch<2;ch++){const dst=buf.getChannelData(ch);for(let i=0;i<data.frames;i++){const k=i*4+ch*2;let v=raw.charCodeAt(k)|(raw.charCodeAt(k+1)<<8);if(v>=32768)v-=65536;dst[i]=v/32768}}
   buffers[n]=buf;
  }
  const graph=makeGraph(ctx,ctx.destination);master=graph.m;Object.assign(gains,graph.gs);
 }
 await ctx.resume();
}
function position(){return playing?Math.min(duration,offset+Math.max(0,ctx.currentTime-started)):offset}
function clearSources(){epoch++;for(const s of sources){try{s.stop()}catch{}s.disconnect()}sources=[];playing=false}
function render(){play.disabled=busy||playing;pause.disabled=busy||!playing;stop.disabled=busy||(!playing&&offset===0);seek.disabled=busy;seek.value=position();document.querySelector('#clock').textContent=position().toFixed(2)+' / '+duration.toFixed(2)}
async function begin(){
 if(busy||playing)return;
 busy=true;render();
 try{
  await init();if(offset>=duration)offset=0;
  const token=++epoch;started=ctx.currentTime+.05;
  for(const n of names){const s=ctx.createBufferSource();s.buffer=buffers[n];s.connect(gains[n]);sources.push(s)}
  sources[0].onended=()=>{if(token===epoch&&playing){clearSources();offset=duration;status.textContent='Ended';render()}};
  for(const s of sources)s.start(started,offset);
  playing=true;status.textContent='Playing in sync';
 }catch(e){clearSources();status.textContent='Playback error: '+e.message}
 finally{busy=false;render()}
}
function halt(reset){const pos=position();clearSources();offset=reset?0:pos;status.textContent=reset?'Stopped':'Paused';render()}
play.addEventListener('click',begin);pause.addEventListener('click',()=>halt(false));stop.addEventListener('click',()=>halt(true));
seek.addEventListener('input',()=>{const next=Number(seek.value),resume=playing;clearSources();offset=next;render();if(resume&&next<duration)begin();else status.textContent='Position set'});
function tick(){if(playing)render();requestAnimationFrame(tick)}render();requestAnimationFrame(tick);
// Deterministic diagnostic: use the same gain graph and decoded buffers,
// render a short mix without relying on speakers or hardware capture.
window.mixerDiagnostic=async function(){
 if(!ctx||!names.every(n=>buffers[n]))throw Error('Start playback first');
 const offline=new OfflineAudioContext(2,Math.min(data.frames,4410),data.rate),g=makeGraph(offline,offline.destination);
 for(const n of names){const s=offline.createBufferSource();s.buffer=buffers[n];s.connect(g.gs[n]);s.start(0)}
 const result=await offline.startRendering();let energy=0;for(const v of result.getChannelData(0))energy+=v*v;
 return {rms:Math.sqrt(energy/result.length),gains:names.map(effective),master:g.m.gain.value,position:position(),playing,sourceCount:sources.length};
};
</script></html>"""

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("folder",type=Path);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();print(json.dumps(build(a.folder,a.out)))
if __name__=="__main__":main()
