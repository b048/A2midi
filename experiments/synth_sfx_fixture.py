"""Deterministic original synth/SFX benchmark; no external recordings or weights."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

RATE=22050
DURATION=8
SEED=1729

def fixture():
    rng=np.random.default_rng(SEED)
    t=np.arange(RATE*DURATION,dtype=np.float64)/RATE
    stems={k:np.zeros(t.size) for k in ("synth_lead","synth_pad","riser","impact","interference")}
    notes=[]
    events=[]
    def note(stem,start,end,midi,amp,harmonics):
        mask=(t>=start)&(t<end)
        u=t[mask]-start
        env=np.minimum(1,u/.025)*np.minimum(1,(end-start-u)/.05)
        f=440*2**((midi-69)/12)
        wave=sum(a*np.sin(2*np.pi*f*(j+1)*u) for j,a in enumerate(harmonics))
        stems[stem][mask]+=amp*env*wave
        notes.append({"source":stem,"start":start,"end":end,"pitch":midi})
    for i,p in enumerate([60,64,67,72,69,67,64,62]):
        note("synth_lead",.25+i*.85,.85+i*.85,p,.15,[1,.3,.1])
    for p in [48,55,60]:
        note("synth_pad",1.,6.75,p,.06,[1,.2,.1])
    start,end=2.,5.
    mask=(t>=start)&(t<end)
    u=t[mask]-start
    f0,f1=150.,1800.
    phase=2*np.pi*(f0*u+.5*(f1-f0)/(end-start)*u*u)
    stems["riser"][mask]=.12*np.sin(phase)*np.sin(np.pi*u/(end-start))**2
    events.append({"source":"riser","start":start,"end":end,"kind":"sweep","start_hz":f0,"end_hz":f1})
    for start in [1.5,5.5]:
        end=start+.5
        mask=(t>=start)&(t<end)
        u=t[mask]-start
        stems["impact"][mask]=.1*rng.uniform(-1,1,u.size)*np.exp(-12*u)*np.minimum(1,u/.005)
        events.append({"source":"impact","start":start,"end":end,"kind":"nonpitched"})
    for i,p in enumerate([43,45,41,43]):
        note("interference",i*2+.1,i*2+1.7,p,.12,[1,.4,.15])
    peak=max(1.,float(np.max(np.abs(sum(stems.values()))))/.95)
    stems={k:(v/peak).astype("<f4") for k,v in stems.items()}
    mix=sum(stems.values()).astype("<f4")
    return stems,mix,notes,events

def si_sdr(pred,ref):
    pred=np.asarray(pred,dtype=float);ref=np.asarray(ref,dtype=float)
    if pred.shape!=ref.shape or not np.isfinite(pred).all() or not np.isfinite(ref).all():
        raise ValueError("invalid aligned input")
    pred=pred-pred.mean();ref=ref-ref.mean()
    e=np.dot(ref,ref)
    if e<1e-12 or np.dot(pred,pred)<1e-12:return None
    target=np.dot(pred,ref)/e*ref
    residual=pred-target
    return float(10*np.log10((np.dot(target,target)+1e-12)/(np.dot(residual,residual)+1e-12)))

def event_score(ref,pred,tolerance=.05):
    """Maximum-cardinality onset matching within class, no duplicate credit."""
    matches=0
    for cls in sorted({x["source"] for x in ref+pred}):
        a=sorted(x["start"] for x in ref if x["source"]==cls)
        b=sorted(x["start"] for x in pred if x["source"]==cls)
        i=j=0
        while i<len(a) and j<len(b):
            if abs(a[i]-b[j])<=tolerance:
                matches+=1;i+=1;j+=1
            elif a[i]<b[j]:i+=1
            else:j+=1
    return {"tp":matches,"ref":len(ref),"pred":len(pred),"f1":2*matches/(len(ref)+len(pred)) if ref or pred else None}

def digest(x):return hashlib.sha256(x.tobytes()).hexdigest()

def run(out):
    stems,mix,notes,events=fixture()
    a,b,c,d=fixture()
    assert digest(mix)==digest(b) and all(digest(stems[k])==digest(a[k]) for k in stems)
    assert notes==c and events==d
    assert all(x.shape==(RATE*DURATION,) and np.isfinite(x).all() for x in stems.values())
    assert np.array_equal(sum(stems.values()).astype("<f4"),mix)
    assert max(abs(mix))<=.951
    assert len(notes)==15 and len(events)==3
    assert all(0<=n["start"]<n["end"]<=DURATION for n in notes+events)
    assert si_sdr(np.zeros_like(mix),stems["impact"]) is None
    assert si_sdr(stems["riser"],stems["riser"])>100
    assert event_score(events,events)["f1"]==1
    assert event_score(events,events+[events[0]])["tp"]==3
    assert event_score(events,[dict(x,start=x["start"]+.1) for x in events])["f1"]==0
    assert event_score([],[])["f1"] is None
    report={"schema":1,"seed":SEED,"sample_rate":RATE,"seconds":DURATION,
        "scope":"original deterministic synthetic fixture; not a real recording or model accuracy result",
        "mix_sha256":digest(mix),"notes":notes,"events":events,
        "sources":{k:{"sha256":digest(v),"mix_si_sdr_db":si_sdr(mix,v),"oracle_si_sdr_db":si_sdr(v,v)} for k,v in stems.items()},
        "assertions":"PASS","event_oracle":event_score(events,events)}
    out.mkdir(parents=True,exist_ok=True)
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,indent=2,allow_nan=False))
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,default=Path("results/synth_sfx"))
    run(p.parse_args().out)
