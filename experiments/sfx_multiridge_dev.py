"""Evaluate the candidate on the existing development set only; no frozen test rerun."""
import json
from pathlib import Path
import time
import numpy as np
from synth_sfx_fixture import RATE,event_score,digest
from sfx_dev_benchmark import SEEDS,make
from sfx_multiridge import detect

def aggregate(scores):
    tp=sum(x["tp"] for x in scores);ref=sum(x["ref"] for x in scores);pred=sum(x["pred"] for x in scores)
    return {"tp":tp,"ref":ref,"pred":pred,"f1":2*tp/(ref+pred) if ref+pred else None}

def main():
    assert detect(np.zeros(RATE))==[]
    assert detect(np.zeros(10))==[]
    t=np.arange(RATE*2)/RATE
    assert detect(.2*np.sin(2*np.pi*440*t))==[]
    try:detect(np.array([np.nan]))
    except ValueError:pass
    else:raise AssertionError("Nonfinite input accepted")
    cases=[]
    for i,seed in enumerate(SEEDS):
        a,ref=make(seed,i)
        start=time.monotonic();pred=detect(a);seconds=time.monotonic()-start
        assert all(0<=e["start"]<e["end"]<=len(a)/RATE for e in pred)
        assert pred==detect(a),"Nondeterministic events"
        cases.append({"seed":seed,"sha256":digest(a),"ref":ref,"pred":pred,"seconds":seconds,
                      "score":event_score(ref,pred,.05),"score_200ms":event_score(ref,pred,.2),
                      "by_class":{c:event_score([e for e in ref if e["source"]==c],[e for e in pred if e["source"]==c],.05) for c in ("riser","impact")}})
    report={"scope":"development set only, not held-out or real-world accuracy",
            "count":len(cases),"micro":aggregate([x["score"] for x in cases]),
            "micro_200ms":aggregate([x["score_200ms"] for x in cases]),
            "by_class":{c:aggregate([x["by_class"][c] for x in cases]) for c in ("riser","impact")},
            "negative_control_false_events":sum(len(x["pred"]) for x in cases if not x["ref"]),
            "seconds_total":sum(x["seconds"] for x in cases),"cases":cases}
    out=Path("results/sfx_multiridge_dev/report.json");out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="cases"},indent=2))
if __name__=="__main__":main()
