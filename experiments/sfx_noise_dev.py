"""New noisy development conditions only; not a held-out evaluation."""
import json,time
from pathlib import Path
import numpy as np
from synth_sfx_fixture import RATE,event_score,digest
from sfx_dev_benchmark import make,SEEDS
from sfx_multiridge import detect as previous
from sfx_noise_adaptive import detect as candidate

def make_noisy(i):
    rng=np.random.default_rng(38710+i)
    if i<8:
        a,ref=make(SEEDS[i],i)
        a=a.astype(np.float64)
        # Alternating stationary and amplitude-modulated backgrounds.
        t=np.arange(len(a))/RATE
        noise=rng.standard_normal(len(a))
        if i%2:noise*=.6+.4*np.sin(2*np.pi*.35*t)**2
        a+=noise*(.003 if i%3 else .009)
    else:
        t=np.arange(6*RATE)/RATE
        ref=[]
        a=rng.standard_normal(len(t))*.008
        if i==9:a*=.4+.6*np.sin(2*np.pi*.4*t)**2
        if i==10:a=.02*np.sin(2*np.pi*440*t)+a*.5
        if i==11:a=np.cumsum(a);a*=.025/max(1e-12,np.max(np.abs(a)))
    a*=min(1.,.95/max(.95,float(np.max(np.abs(a)))))
    return a.astype("<f4"),ref

def aggregate(scores):
    tp=sum(s["tp"] for s in scores);ref=sum(s["ref"] for s in scores);pred=sum(s["pred"] for s in scores)
    return {"tp":tp,"ref":ref,"pred":pred,"f1":2*tp/(ref+pred) if ref+pred else None}

def main():
    assert candidate(np.zeros(RATE))==[]
    assert candidate(np.zeros(10))==[]
    try:candidate(np.array([np.nan]))
    except ValueError:pass
    else:raise AssertionError("Nonfinite input accepted")
    rows=[]
    for i in range(12):
        a,ref=make_noisy(i);b,ref2=make_noisy(i)
        assert digest(a)==digest(b) and ref==ref2
        row={"id":i,"sha256":digest(a),"ref":ref}
        for name,fn in (("previous",previous),("candidate",candidate)):
            start=time.monotonic();pred=fn(a);seconds=time.monotonic()-start
            assert all(0<=e["start"]<e["end"]<=len(a)/RATE for e in pred)
            row[name]={"pred":pred,"seconds":seconds,"50ms":event_score(ref,pred,.05),"200ms":event_score(ref,pred,.2),
                       "by_class":{c:event_score([x for x in ref if x["source"]==c],[x for x in pred if x["source"]==c],.05) for c in ("riser","impact")}}
        # Impact-only change must not regress riser predictions.
        assert [e for e in row["previous"]["pred"] if e["source"]=="riser"]==[e for e in row["candidate"]["pred"] if e["source"]=="riser"]
        rows.append(row)
    assert len({r["sha256"] for r in rows})==12
    summary={}
    for name in ("previous","candidate"):
        summary[name]={"50ms":aggregate([r[name]["50ms"] for r in rows]),"200ms":aggregate([r[name]["200ms"] for r in rows]),
            "classes":{c:aggregate([r[name]["by_class"][c] for r in rows]) for c in ("riser","impact")},
            "negative_false_events":sum(len(r[name]["pred"]) for r in rows if not r["ref"]),
            "seconds":sum(r[name]["seconds"] for r in rows)}
    report={"scope":"noisy development data derived from prior development fixtures plus four noise-only controls; not independent holdout","count":len(rows),"summary":summary,"cases":rows}
    out=Path("results/sfx_noise_dev/report.json");out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="cases"},indent=2))
if __name__=="__main__":main()
