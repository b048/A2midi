"""CPU DSP baseline for sweep and transient events, not a learned separator.
Thresholds are fixed engineering heuristics; the frozen fixture is not a tuning set.
"""
import json
from pathlib import Path
import time
import numpy as np
from synth_sfx_fixture import fixture, RATE, digest, event_score

EXPECTED="f5fb0200711864f80b5225c4b6ddad1e1f4e1222cbb245a307d90721028f14f7"
N=1024
H=220

def regions(mask):
    edges=np.diff(np.r_[False,mask,False].astype(int))
    return list(zip(np.flatnonzero(edges==1),np.flatnonzero(edges==-1)))

def detect(a):
    a=np.asarray(a,dtype=np.float64)
    if a.ndim!=1 or not np.isfinite(a).all(): raise ValueError("Expected finite mono audio")
    if len(a)<N:return []
    frames=np.lib.stride_tricks.sliding_window_view(a,N)[::H]
    times=(np.arange(len(frames))*H+N/2)/RATE
    spec=np.abs(np.fft.rfft(frames*np.hanning(N),axis=1))
    freq=np.fft.rfftfreq(N,1/RATE)
    out=[]
    # Broadband transient detector, high-band energy relative to signal level.
    high=np.sqrt(np.sum(spec[:,freq>=3000]**2,axis=1))
    threshold=max(1e-6, .06*float(high.max()), 8*float(np.median(high)))
    for i,j in regions(high>threshold):
        if j-i<2:continue
        start=max(0.,float(times[i]-N/(2*RATE)))
        end=min(len(a)/RATE,float(times[j-1]+N/(2*RATE)))
        out.append({"source":"impact","start":start,"end":end})
    # Linear rising spectral ridge: estimate sub-bin peak; require locally
    # consistent positive slope. No source labels or reference times are used.
    band=np.flatnonzero((freq>=100)&(freq<=3500))
    k=band[np.argmax(spec[:,band],axis=1)]
    ix=np.arange(len(k))
    y=np.log(np.maximum(spec,1e-12))
    left,mid,right=y[ix,k-1],y[ix,k],y[ix,k+1]
    den=left-2*mid+right
    delta=np.divide(.5*(left-right),den,out=np.zeros_like(den),where=np.abs(den)>1e-12)
    ridge=(k+np.clip(delta,-.5,.5))*RATE/N
    amp=spec[ix,k]
    active=amp>max(1e-6,.005*float(amp.max()))
    good=np.zeros(len(k),dtype=bool)
    w=5
    for i in range(w,len(k)-w):
        sl=slice(i-w,i+w+1)
        if not active[sl].all():continue
        x=times[sl]-times[i]; z=ridge[sl]
        slope=np.dot(x,z-z.mean())/np.dot(x,x)
        err=np.sqrt(np.mean((z-z.mean()-slope*x)**2))
        good[i]=100<=slope<=4000 and err<=25
    for i,j in regions(good):
        if (j-i)*H/RATE<.25:continue
        start=max(0.,float(times[max(0,i-w)]-N/(2*RATE)))
        end=min(len(a)/RATE,float(times[min(len(k)-1,j-1+w)]+N/(2*RATE)))
        out.append({"source":"riser","start":start,"end":end,
                    "ridge_start_hz":float(ridge[i]),"ridge_end_hz":float(ridge[j-1])})
    return sorted(out,key=lambda e:e["start"])

def main():
    stems,mix,notes,events=fixture()
    assert digest(mix)==EXPECTED,"Frozen fixture changed"
    assert detect(np.zeros(RATE))==[]
    assert detect(np.zeros(100))==[]
    t=np.arange(RATE*2)/RATE
    assert detect(.2*np.sin(2*np.pi*440*t))==[]
    try:detect(np.array([np.nan]))
    except ValueError:pass
    else:raise AssertionError("Nonfinite input accepted")
    report={"scope":"heuristic detector on one frozen synthetic clip; no AI separation or real-audio accuracy claim",
            "fixture_sha256":EXPECTED,"sample_rate":RATE,"frame":N,"hop":H,
            "assertions":"PASS","cases":{}}
    for name,a,classes in [
        ("riser_oracle",stems["riser"],["riser"]),
        ("impact_oracle",stems["impact"],["impact"]),
        ("effects_combined",stems["riser"]+stems["impact"],["riser","impact"]),
        ("mixture",mix,["riser","impact"])]:
        start=time.monotonic();pred=detect(a);elapsed=time.monotonic()-start
        ref=[e for e in events if e["source"] in classes]
        report["cases"][name]={"events":pred,"ref":ref,"onset_50ms":event_score(ref,pred,.05),
             "onset_200ms":event_score(ref,pred,.2),"seconds":elapsed}
    out=Path("results/sfx_dsp/report.json");out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,indent=2,allow_nan=False))

if __name__=="__main__":main()
