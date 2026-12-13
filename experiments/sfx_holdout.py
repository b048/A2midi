"""One-time synthetic holdout comparison of frozen SFX detectors.
New independent seeds and conditions; never tune the frozen candidates on these labels.
"""
import hashlib
import json
from pathlib import Path
import time
import numpy as np
from synth_sfx_fixture import RATE,event_score,digest
from sfx_dsp_baseline import detect as baseline
from sfx_multiridge import detect as candidate

FROZEN={"sfx_dsp_baseline.py":"5b264770fc751751642e3e6e1b0d3d37bb6072fe",
        "sfx_multiridge.py":"147e8bcfcc5f5fd6e4c950e5bd9ce75d5c7a3c8a"}
CONDITIONS=("linear","quiet_riser","curved","two_risers","impact_overlap",
            "two_impacts","harmonic_interference","noise_floor","negative_tones",
            "negative_noise","negative_silence","mixed_effects")
DURATION=7

def git_blob(path):
    data=path.read_bytes()
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()

def make(i):
    rng=np.random.default_rng(27100+i)
    t=np.arange(RATE*DURATION)/RATE
    a=np.zeros_like(t);labels=[]
    def sweep(start,length,f0,f1,amp,curve=0.):
        mask=(t>=start)&(t<start+length);u=t[mask]-start
        # Instantaneous frequency f0 + (f1-f0)*((1-curve)*u/L+curve*(u/L)^2).
        phase=f0*u+(f1-f0)*((1-curve)*u*u/(2*length)+curve*u**3/(3*length**2))
        env=np.sin(np.pi*u/length)**2
        a[mask]+=amp*np.sin(2*np.pi*phase)*env
        labels.append({"source":"riser","start":start,"end":start+length})
    def impact(start,length,amp):
        mask=(t>=start)&(t<start+length);u=t[mask]-start
        a[mask]+=amp*rng.standard_normal(len(u))*np.minimum(1.,u/.008)*np.exp(-11*u)
        labels.append({"source":"impact","start":start,"end":start+length})
    def tones():
        for f in (196.,293.665,392.,587.33):
            a[:]+=.035*np.sin(2*np.pi*f*t)*(.7+.3*np.sin(2*np.pi*.31*t+f))
            a[:]+=.012*np.sin(2*np.pi*2*f*t)
    if i==0:sweep(.62,2.15,230,1960,.11)
    elif i==1:
        tones();sweep(.94,2.4,340,2050,.018)
    elif i==2:sweep(.73,2.8,180,2500,.13,.65)
    elif i==3:
        sweep(.56,2.6,210,1470,.095);sweep(1.06,2.2,1050,2880,.075)
    elif i==4:
        sweep(.8,3.1,250,2200,.1);impact(2.04,.5,.075)
    elif i==5:
        impact(1.2,.55,.09);impact(4.3,.35,.042)
    elif i==6:
        tones();sweep(.63,2.7,350,2600,.08);impact(4.66,.4,.06)
    elif i==7:
        a[:]+=.002*rng.standard_normal(len(t));sweep(.9,2.2,200,1850,.06);impact(4.1,.45,.065)
    elif i==8:tones()
    elif i==9:a[:]+=.005*rng.standard_normal(len(t))
    elif i==10:pass
    elif i==11:
        tones();sweep(.51,3.0,180,2850,.09,.25);impact(.9,.4,.04);impact(5.02,.5,.09)
    else:raise ValueError("Unknown condition")
    a*=min(1.,.95/max(.95,float(np.max(np.abs(a)))))
    return a.astype("<f4"),sorted(labels,key=lambda e:e["start"])

def aggregate(scores):
    tp=sum(s["tp"] for s in scores);ref=sum(s["ref"] for s in scores);pred=sum(s["pred"] for s in scores)
    return {"tp":tp,"ref":ref,"pred":pred,"f1":2*tp/(ref+pred) if ref+pred else None}

def main():
    for path,sha in FROZEN.items():assert git_blob(Path(__file__).parent/path)==sha,"Frozen detector changed"
    cases=[]
    for i,condition in enumerate(CONDITIONS):
        a,ref=make(i);b,ref2=make(i)
        assert digest(a)==digest(b) and ref==ref2
        assert a.shape==(RATE*DURATION,) and np.isfinite(a).all()
        row={"condition":condition,"seed":27100+i,"sha256":digest(a),"ref":ref}
        for name,detector in (("baseline",baseline),("candidate",candidate)):
            start=time.monotonic();pred=detector(a);seconds=time.monotonic()-start
            assert all(0<=e["start"]<e["end"]<=DURATION for e in pred)
            row[name]={"events":pred,"seconds":seconds,"50ms":event_score(ref,pred,.05),
                       "200ms":event_score(ref,pred,.2),
                       "classes":{c:event_score([x for x in ref if x["source"]==c],[x for x in pred if x["source"]==c],.05) for c in ("riser","impact")}}
        cases.append(row)
    assert len({r["sha256"] for r in cases})==len(CONDITIONS)
    assert sum(not r["ref"] for r in cases)==3
    summary={}
    for name in ("baseline","candidate"):
        summary[name]={"50ms":aggregate([r[name]["50ms"] for r in cases]),
                       "200ms":aggregate([r[name]["200ms"] for r in cases]),
                       "classes":{c:aggregate([r[name]["classes"][c] for r in cases]) for c in ("riser","impact")},
                       "negative_false_events":sum(len(r[name]["events"]) for r in cases if not r["ref"]),
                       "seconds":sum(r[name]["seconds"] for r in cases)}
    report={"scope":"new synthetic holdout, frozen detectors, no real-world accuracy claim",
            "frozen_git_blobs":FROZEN,"sample_rate":RATE,"count":len(cases),"summary":summary,"cases":cases}
    out=Path("results/sfx_holdout/report.json");out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="cases"},indent=2))
    for r in cases:print(json.dumps({"condition":r["condition"],"ref":r["ref"],"baseline":r["baseline"]["events"],"candidate":r["candidate"]["events"]}))
if __name__=="__main__":main()
