import assert from "node:assert/strict";
import {ChunkSchedule,RATE,CHUNK,MAX_QUEUED,LEAD} from "../stem_schedule.mjs";
const total=61*RATE+137,s=new ChunkSchedule(total);
let now=0,previous=null,scheduled=0,maxQueued=0,frames=0;
while(!s.ended(now)){
  let req;
  while((req=s.request(now))){
    assert.equal(s.request(now),null);
    const c=s.accept(req,req.frames,now);
    if(previous){
      assert.equal(c.start,previous.start+previous.frames);
      assert.equal(c.when,previous.end);
    }
    assert.equal(c.underrun,false);
    previous=c;scheduled++;frames+=c.frames;
    maxQueued=Math.max(maxQueued,s.queue.length);
  }
  assert.ok(s.queue.length<=MAX_QUEUED);
  if(s.queue.length)now=s.queue[0].end;
  else assert.ok(s.ended(now));
}
assert.equal(frames,total);assert.equal(scheduled,31);assert.equal(maxQueued,3);
assert.equal(s.position(now),total);
const stale=s.request(now);assert.equal(stale,null);
s.reset(123);const old=s.request(10);s.reset(456);const fresh=s.request(10);
assert.equal(s.accept(old,old.frames,10),null);
assert.equal(s.pending,fresh);
assert.throws(()=>s.accept(fresh,fresh.frames-1,10),RangeError);
assert.equal(s.reject(fresh),true);assert.equal(s.reject(fresh),false);
const retry=s.request(10);const first=s.accept(retry,retry.frames,10);
assert.equal(first.start,456);assert.equal(first.when,10+LEAD);
assert.equal(s.position(10),456);
const late=s.request(10),arrived=s.accept(late,late.frames,first.end+0.25);
assert.equal(arrived.underrun,true);assert.equal(s.underruns,1);
assert.equal(arrived.start,first.start+first.frames);
assert.equal(arrived.when,first.end+0.25+LEAD);
assert.equal(s.position(arrived.when-0.01),arrived.start);
const next=s.request(arrived.when),paused=s.pause(arrived.when+0.5);
assert.equal(paused.frame,arrived.start+Math.floor((arrived.when+0.5-arrived.when)*RATE));
assert.equal(s.accept(next,next.frames,arrived.when+0.5),null);
assert.equal(s.request(arrived.when+0.5).start,paused.frame);
assert.throws(()=>s.reset(-1),RangeError);
assert.throws(()=>s.request(NaN),RangeError);
console.log(JSON.stringify({schedule:"PASS",frames,scheduled,maxQueued,exact_adjacent_boundaries:true,stale_response_rejected:true,underrun_reported:true,pause_resume_frame:true,actual_audio:false}));
