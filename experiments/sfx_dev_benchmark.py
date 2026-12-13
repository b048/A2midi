"""Independent SFX development set, not the frozen original test.
Vary sweep slope, amplitude, interference, and absence of effects.
Evaluate the existing detector without changing thresholds.
"""
import json
from pathlib import Path
import time
import numpy as np
from synth_sfx_fixture import RATE,event_score,digest
from sfx_dsp_baseline import detect

SEEDS=(1829,1830,1831,1832,1833,1834,1835,1836)
DURATION=6

def make(seed,index):
    rng=np.random.default_rng(seed)
    t=np.arange(RATE*DURATION)/RATE
    mix=np.zeros_like(t);ref=[]
    # Include negative controls with and without musical interference.
    if index not in (6,7):
        start=float(rng.uniform(.5,1.2));length=float(rng.uniform(1.2,2.6))
        end=start+length;mask=(t>=start)&(t<end);u=t[mask]-start
        f0=float(rng.uniform(180,350));f1=float(rng.uniform(1000,2400))
        amp=float(rng.uniform(.035,.16))
        mix[mask]+=amp*np.sin(2*np.pi*(f0*u+(f1-f0)*u*u/(2*length)))*np.sin(np.pi*u/length)**2
        ref.append({"source":"riser","start":start,"end":end,"start_hz":f0,"end_hz":f1})
    if index not in (2,6,7):
        start=float(rng.uniform(3.8,4.7));end=start+.45
        mask=(t>=start)&(t<end);u=t[mask]-start
        mix[mask]+=float(rng.uniform(.025,.15))*rng.uniform(-1,1,len(u))*np.exp(-12*u)*np.minimum(1,u/.005)
        ref.append({"source":"impact","start":start,"end":end})
    if index in (1,3,4,5,7):
        for i,f in enumerate((220,329.63,440)):
            mix+=.08*np.sin(2*np.pi*f*t)*(.5+.5*np.cos(2*np.pi*(i+1)*.4*t))
    gain=min(1.,.95/max(.95,float(np.max(np.abs(mix)))))
    return (mix*gain).astype("<f4"),ref

def main():
    records=[]
    for i,seed in enumerate(SEEDS):
        audio,ref=make(seed,i);again,labels=make(seed,i)
        assert digest(audio)==digest(again) and ref==labels
        assert audio.shape==(RATE*DURATION,) and np.isfinite(audio).all()
        assert all(0<=x["start"]<x["end"]<=DURATION for x in ref)
        t=time.monotonic();pred=detect(audio);elapsed=time.monotonic()-t
        records.append({"id":i,"seed":seed,"sha256":digest(audio),
            "ref":ref,"pred":pred,"score":event_score(ref,pred,.05),"seconds":elapsed,
            "by_class":{c:event_score([x for x in ref if x["source"]==c],[x for x in pred if x["source"]==c],.05) for c in ("riser","impact")}})
    assert len({r["sha256"] for r in records})==len(SEEDS)
    assert sum(len(r["ref"])==0 for r in records)==2
    def aggregate(scores):
        tp=sum(x["tp"] for x in scores);ref=sum(x["ref"] for x in scores);pred=sum(x["pred"] for x in scores)
        return {"tp":tp,"ref":ref,"pred":pred,"f1":2*tp/(ref+pred) if ref+pred else None}
    report={"scope":"independent synthetic development set, not held-out evaluation; no threshold tuning in this run",
            "count":len(records),"sample_rate":RATE,"seconds_per_clip":DURATION,
            "micro":aggregate([r["score"] for r in records]),
            "by_class":{c:aggregate([r["by_class"][c] for r in records]) for c in ("riser","impact")},
            "negative_control_false_events":sum(len(r["pred"]) for r in records if not r["ref"]),
            "cases":records}
    out=Path("results/sfx_dev/report.json");out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="cases"},indent=2))

if __name__=="__main__":main()
