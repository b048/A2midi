// Pure transport planner; no audio, network, timers or full-track buffers.
// Consumers must cancel scheduled sources on reset/pause and honor returned epoch.
export const RATE=44100, CHUNK=2*RATE, MAX_QUEUED=3, LEAD=0.08;
function clock(now){if(!Number.isFinite(now)||now<0)throw new RangeError("Invalid clock");}
export class ChunkSchedule {
  constructor(total){
    if(!Number.isSafeInteger(total)||total<=0)throw new RangeError("Invalid total frames");
    this.total=total;this.epoch=0;this.reset(0);
  }
  reset(frame){
    if(!Number.isSafeInteger(frame)||frame<0||frame>this.total)throw new RangeError("Invalid position");
    this.epoch++;this.next=frame;this.settled=frame;this.queue=[];this.pending=null;
    this.anchor=null;this.origin=frame;this.underruns=0;return this.epoch;
  }
  prune(now){
    clock(now);
    while(this.queue.length&&now>=this.queue[0].end){
      const c=this.queue.shift();this.settled=c.start+c.frames;
    }
  }
  request(now){
    this.prune(now);
    if(this.pending||this.queue.length>=MAX_QUEUED||this.next===this.total)return null;
    const req=Object.freeze({epoch:this.epoch,start:this.next,frames:Math.min(CHUNK,this.total-this.next)});
    this.pending=req;return req;
  }
  accept(req,frames,now){
    clock(now);
    if(req!==this.pending||!req||req.epoch!==this.epoch)return null;
    if(frames!==req.frames)throw new RangeError("Wrong chunk length");
    this.prune(now);
    if(this.anchor===null){this.anchor=now+LEAD;this.origin=req.start;}
    let when=this.anchor+(req.start-this.origin)/RATE;
    const underrun=now>when;
    if(underrun){
      this.underruns++;this.anchor=now+LEAD;this.origin=req.start;when=this.anchor;
    }
    const end=this.anchor+(req.start+frames-this.origin)/RATE;
    const scheduled=Object.freeze({...req,when,end,underrun});
    this.queue.push(scheduled);this.next+=frames;this.pending=null;
    return scheduled;
  }
  reject(req){
    if(req!==this.pending||!req)return false;
    this.pending=null;return true;
  }
  position(now){
    this.prune(now);
    if(!this.queue.length)return this.settled;
    const c=this.queue[0];
    return c.start+Math.min(c.frames,Math.max(0,Math.floor((now-c.when)*RATE)));
  }
  pause(now){const frame=this.position(now);return {frame,epoch:this.reset(frame)};}
  ended(now){this.prune(now);return this.settled===this.total&&!this.pending&&!this.queue.length;}
}
