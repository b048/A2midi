"""Independent synthetic noise holdout, detectors frozen before evaluation.
No tuning on these labels. No real-recording accuracy claim.
"""
import hashlib,json,time
from pathlib import Path
import numpy as np
from synth_sfx_fixture import RATE,event_score,digest
from sfx_multiridge import detect as previous
from sfx_noise_adaptive import detect as candidate

FROZEN={"sfx_noise_adaptive.py":"98dd82024e4bf34e6d68ce5793ef3f6773425d61",
        "sfx_multiridge.py":"147e8bcfcc5f5fd6e4c950e5bd9ce75d5c7a3c8a",
        "sfx_dsp_baseline.py":"5b264770fc751751642e3e6e1b0d3d37bb6072fe",
        "synth_sfx_fixture.py":"741ac2a465db93a04d8bf932ad350b72028b33ae"}
DURATION=8
CONDITIONS=("white","pinkish","bandlimited","amplitude_drift","step_noise","noisy_chord",
            "overlap","quiet_impact","two_impacts","noise_only_white","noise_only_drift",
            "noise_only_colored","noise_only_tones","silence")

def blob(p):
    b=p.read_bytes();return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()

def make(i):
    rng=np.random.default_rng(42980+i);t=np.arange(RATE*DURATION)/RATE
    white=rng.standard_normal(len(t))
    freq=np.fft.rfftfreq(len(t),1/RATE)
    if i in (1,11):
        noise=np.fft.irfft(np.fft.rfft(white)/np.sqrt(np.maximum(freq,30)),n=len(t))
    elif i==2:
        noise=np.fft.irfft(np.fft.rfft(white)*((freq>3800)&(freq<7200)),n=len(t))
    else:noise=white
    noise=noise/max(1e-12,float(np.std(noise)))
    a=noise*(.004 if i in (0,1,2,6,8) else .011)
    if i in (3,10):a*=.35+.65*(.5+.5*np.sin(2*np.pi*.19*t))**2
    if i==4:a*=np.where(t<3.5,.25,1.)
    if i in (5,6,12):
        for f in (174.61,261.63,349.23):a+=.045*np.sin(2*np.pi*f*t)*(.75+.25*np.cos(2*np.pi*.23*t))
    if i==13:a[:]=0
    ref=[]
    def impact(start,amp,length):
        mask=(t>=start)&(t<start+length);u=t[mask]-start
        a[mask]+=amp*rng.standard_normal(len(u))*np.minimum(1,u/.012)*np.exp(-9*u)
        ref.append({"source":"impact","start":start,"end":start+length})
    def sweep(start,length,amp):
        mask=(t>=start)&(t<start+length);u=t[mask]-start
        a[mask]+=amp*np.sin(2*np.pi*(280*u+760*u*u/length))*np.sin(np.pi*u/length)**2
        ref.append({"source":"riser","start":start,"end":start+length})
    if i<9:
        impact(1.25+.23*(i%5),.028 if i==7 else .11,.48)
        if i in (0,2,5,6):sweep(1.1 if i==6 else 3.1,2.7,.085)
        if i==8:impact(4.9,.075,.38)
        if i==4:impact(5.2,.085,.5)
    a*=min(1.,.95/max(.95,float(np.max(np.abs(a)))))
    return a.astype("<f4"),sorted(ref,key=lambda e:e["start"])

def aggregate(scores):
    tp=sum(s["tp"] for s in scores);ref=sum(s["ref"] for s in scores);pred=sum(s["pred"] for s in scores)
    return {"tp":tp,"ref":ref,"pred":pred,"f1":2*tp/(ref+pred) if ref+pred else None}

def main():
    for name,sha in FROZEN.items():assert blob(Path(__file__).parent/name)==sha,"Frozen code changed"
    rows=[]
    for i,condition in enumerate(CONDITIONS):
        a,ref=make(i);b,ref2=make(i)
        assert digest(a)==digest(b) and ref==ref2
        assert np.isfinite(a).all() and a.shape==(RATE*DURATION,)
        row={"condition":condition,"sha256":digest(a),"ref":ref}
        for name,fn in (("previous",previous),("candidate",candidate)):
            start=time.monotonic();pred=fn(a);seconds=time.monotonic()-start
            assert all(0<=e["start"]<e["end"]<=DURATION for e in pred)
            row[name]={"pred":pred,"seconds":seconds,"50ms":event_score(ref,pred,.05),"200ms":event_score(ref,pred,.2),
                "classes":{c:event_score([e for e in ref if e["source"]==c],[e for e in pred if e["source"]==c],.05) for c in ("riser","impact")}}
        assert [e for e in row["previous"]["pred"] if e["source"]=="riser"]==[e for e in row["candidate"]["pred"] if e["source"]=="riser"]
        rows.append(row)
    assert len({r["sha256"] for r in rows})==len(CONDITIONS)
    assert sum(not r["ref"] for r in rows)==5
    summary={}
    for name in ("previous","candidate"):
        summary[name]={"50ms":aggregate([r[name]["50ms"] for r in rows]),"200ms":aggregate([r[name]["200ms"] for r in rows]),
            "classes":{c:aggregate([r[name]["classes"][c] for r in rows]) for c in ("riser","impact")},
            "negative_false_events":sum(len(r[name]["pred"]) for r in rows if not r["ref"]),
            "seconds":sum(r[name]["seconds"] for r in rows)}
    report={"scope":"new independent synthetic noise holdout, frozen detectors, no real-world accuracy claim","count":len(rows),"frozen_blobs":FROZEN,"summary":summary,"cases":rows}
    out=Path("results/sfx_noise_holdout/report.json");out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="cases"},indent=2))
    for r in rows:print(json.dumps({"condition":r["condition"],"ref":r["ref"],"previous":r["previous"]["pred"],"candidate":r["candidate"]["pred"]}))
if __name__=="__main__":main()
