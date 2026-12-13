"""Research-only SFX candidate with adaptive transient noise floor.
Keep frozen multiridge detector unchanged; replace only impact decisions.
"""
import numpy as np
from synth_sfx_fixture import RATE
from sfx_dsp_baseline import regions
from sfx_multiridge import detect as previous,N,H

def detect(a):
    a=np.asarray(a,dtype=np.float64)
    old=previous(a)
    if len(a)<N:return old
    frames=np.lib.stride_tricks.sliding_window_view(a,N)[::H]
    power=np.abs(np.fft.rfft(frames*np.hanning(N),axis=1))**2
    high=power[:,np.fft.rfftfreq(N,1/RATE)>=3000]
    energy=high.sum(axis=1)
    total=power.sum(axis=1)
    participation=energy**2/np.maximum((high**2).sum(axis=1),1e-24)
    # Robust floor estimated from the local preceding 0.5 s (excluding
    # the immediately preceding 30 ms). No reference labels or clip IDs.
    width=max(1,round(.5*RATE/H))
    guard=max(1,round(.03*RATE/H))
    global_floor=float(np.quantile(energy,.2))
    floor=np.empty_like(energy)
    for i in range(len(energy)):
        end=max(0,i-guard)
        history=energy[max(0,end-width):end]
        floor[i]=max(global_floor,float(np.median(history)) if len(history)>=10 else global_floor)
    strong=(participation>=30)&(energy>np.maximum(1e-10,.02*total))&(energy>np.maximum(8*floor,1e-6*float(total.max())))
    weak=(participation>=20)&(energy>np.maximum(1e-10,2.5*floor))&(energy>1e-6*float(total.max()))
    # Require a sustained onset above the local floor; merge brief holes
    # in decay instead of interpreting each broadband frame as an event.
    joined=weak.copy()
    for i,j in regions(~weak):
        if i>0 and j<len(weak) and j-i<=3:joined[i:j]=True
    result=[e for e in old if e["source"]=="riser"]
    for i,j in regions(joined):
        runs=regions(strong[i:j])
        if not any(b-a>=2 for a,b in runs):continue
        result.append({"source":"impact","start":float(i*H/RATE),
                       "end":min(len(a)/RATE,float(((j-1)*H+N)/RATE))})
    return sorted(result,key=lambda e:e["start"])
