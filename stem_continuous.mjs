import {ChunkSchedule,RATE,CHUNK,MAX_QUEUED} from "./stem_schedule.mjs";
const $=id=>document.getElementById(id);
const names=["piano","other","vocals","drums","bass","guitar"];
let token="",schedule=null,ctx=null,master=null,running=false,connecting=false,starting=false,controller=null,active=[],timer=null,history=[],underruns=0;
const controls={},gains={};
for(const n of names){
  const section=document.createElement("section");
  const label=document.createElement("label");label.textContent=n==="other"?"Other (may include synth/effects)":n;
  const volume=document.createElement("input");volume.type="range";volume.min=0;volume.max=1;volume.step=.01;volume.value=1;volume.setAttribute("aria-label",n+" volume");label.append(volume);section.append(label);
  const toggle=k=>{const l=document.createElement("label"),c=document.createElement("input");c.type="checkbox";c.setAttribute("aria-label",n+" "+k);l.append(c," "+k);section.append(l);return c};
  const mute=toggle("Mute"),solo=toggle("Solo");controls[n]={volume,mute,solo};$("tracks").append(section);
  for(const c of [volume,mute,solo])c.addEventListener("input",updateGains);
}
function effective(n){const c=controls[n];return c.mute.checked||(names.some(k=>controls[k].solo.checked)&&!c.solo.checked)?0:Number(c.volume.value)}
function updateGains(){for(const n of names)if(gains[n])gains[n].gain.value=effective(n)}
function render(){
  const ready=!!schedule,frame=ready?schedule.position(ctx?.currentTime??0):0;
  $("play").disabled=!ready||running||starting;$("pause").disabled=!running;$("stop").disabled=!ready;$("seek").disabled=!ready||starting;
  $("seek").value=frame;$("clock").textContent=(frame/RATE).toFixed(3)+" s / "+((schedule?.total??0)/RATE).toFixed(3)+" s";
}
async function request(path,signal){const r=await fetch(path,{headers:{"X-A2midi-Token":token},cache:"no-store",signal});if(!r.ok)throw Error("Local request failed: "+r.status);return r}
$("connect").addEventListener("click",async()=>{
  if(connecting||schedule)return;connecting=true;$("connect").disabled=true;
  try{
    token=$("token").value;$("token").value="";
    const m=await (await request("/meta")).json();
    if(m.rate!==RATE||m.max_frames!==CHUNK||JSON.stringify(m.stems)!==JSON.stringify(names)||m.format!=="pcm_s16le_stereo_planar_by_stem")throw Error("Incompatible PCM source");
    schedule=new ChunkSchedule(m.total_frames);$("seek").max=m.total_frames;$("token").disabled=true;$("status").textContent="Ready";
  }catch(e){token="";$("status").textContent=e.message;$("connect").disabled=false}
  finally{connecting=false;render()}
});
function clearAudio(){
  running=false;starting=false;if(timer!==null){clearInterval(timer);timer=null}
  if(controller){controller.abort();controller=null}
  for(const group of active)for(const node of group.nodes){try{node.stop()}catch{}node.disconnect()}
  active=[];
}
function stopAt(frame,status){clearAudio();schedule.reset(frame);$("status").textContent=status;render()}
async function start(){
  if(!schedule||running||starting)return;starting=true;render();
  try{
    if(!ctx){ctx=new AudioContext();master=ctx.createGain();master.gain.value=1/6;master.connect(ctx.destination);for(const n of names){const g=ctx.createGain();g.connect(master);gains[n]=g}updateGains()}
    const epoch=schedule.epoch;await ctx.resume();if(epoch!==schedule.epoch)return;
    if(schedule.next===schedule.total)schedule.reset(0);
    running=true;history=[];underruns=0;$("status").textContent="Buffering";timer=setInterval(pump,40);void pump();
  }catch(e){clearAudio();$("status").textContent=e.message}
  finally{starting=false;render()}
}
async function pump(){
  if(!running)return;
  const now=ctx.currentTime;
  active=active.filter(group=>{if(group.end<=now){for(const node of group.nodes)node.disconnect();return false}return true});
  if(schedule.ended(now)){stopAt(schedule.total,"Ended");return}
  render();if(controller)return;
  const req=schedule.request(now);if(!req)return;
  const ac=new AbortController();controller=ac;
  try{
    const response=await request("/chunk?start="+req.start+"&count="+req.frames,ac.signal);
    const raw=await response.arrayBuffer();
    if(!running||req.epoch!==schedule.epoch)return;
    if(Number(response.headers.get("X-Start-Frame"))!==req.start||Number(response.headers.get("X-Frame-Count"))!==req.frames||raw.byteLength!==req.frames*4*names.length)throw Error("Invalid chunk");
    const view=new DataView(raw),buffers=[];
    for(let k=0;k<names.length;k++){
      const b=ctx.createBuffer(2,req.frames,RATE);
      for(let ch=0;ch<2;ch++){const dst=b.getChannelData(ch);for(let i=0;i<req.frames;i++)dst[i]=view.getInt16(k*req.frames*4+i*4+ch*2,true)/32768}
      buffers.push(b);
    }
    const planned=schedule.accept(req,req.frames,ctx.currentTime);if(!planned)return;
    const nodes=[];active.push({end:planned.end,nodes});
    for(let k=0;k<names.length;k++){const node=ctx.createBufferSource();node.buffer=buffers[k];node.connect(gains[names[k]]);nodes.push(node)}
    for(const node of nodes)node.start(planned.when);
    if(planned.underrun)underruns++;
    history.push({start:planned.start,frames:planned.frames,when:planned.when,end:planned.end});if(history.length>64)history.shift();
    $("status").textContent="Playing"+(underruns?" (buffer gaps: "+underruns+")":"");
  }catch(e){if(running&&req.epoch===schedule.epoch){const frame=schedule.position(ctx.currentTime);stopAt(frame,"Playback error: "+e.message)}}
  finally{if(controller===ac)controller=null;render()}
}
$("play").addEventListener("click",start);
$("pause").addEventListener("click",()=>stopAt(schedule.position(ctx.currentTime),"Paused"));
$("stop").addEventListener("click",()=>stopAt(0,"Stopped"));
$("seek").addEventListener("input",()=>{const resume=running;stopAt(Number($("seek").value),"Position set");if(resume)void start()});
window.addEventListener("pagehide",()=>{clearAudio();token=""});
window.continuousDiagnostic=()=>({position:schedule?.position(ctx?.currentTime??0),running,queued:schedule?.queue.length,active:active.length,underruns,history:history.map(c=>({...c})),gains:names.map(effective)});
render();
