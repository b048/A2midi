"""Experimental CPU SFX detector: broadband discrimination and parallel spectral ridges.
Research candidate only; do not tune on the frozen test fixture.
"""
import numpy as np
from synth_sfx_fixture import RATE
from sfx_dsp_baseline import regions

N=1024
H=220

def detect(a):
    a=np.asarray(a,dtype=np.float64)
    if a.ndim!=1 or not np.isfinite(a).all(): raise ValueError("Expected finite mono audio")
    if len(a)<N:return []
    duration=len(a)/RATE
    frames=np.lib.stride_tricks.sliding_window_view(a,N)[::H]
    times=(np.arange(len(frames))*H+N/2)/RATE
    spec=np.abs(np.fft.rfft(frames*np.hanning(N),axis=1))
    freq=np.fft.rfftfreq(N,1/RATE)
    power=spec**2
    high=power[:,freq>=3000]
    energy=high.sum(axis=1)
    total=power.sum(axis=1)
    # A tonal sweep may leak into high bins but does not occupy many bins.
    # Require distributed broadband energy and a non-negligible absolute
    # contribution relative to the clip, not just the high-band maximum.
    participation=energy**2/np.maximum((high**2).sum(axis=1),1e-24)
    broadband=(participation>=30)&(energy>np.maximum(1e-10,.02*total))&(energy>max(1e-10,.0001*float(total.max())))
    events=[]
    for i,j in regions(broadband):
        if j-i<2:continue
        events.append({"source":"impact","start":max(0.,float(times[i]-N/(2*RATE))),
                       "end":min(duration,float(times[j-1]+N/(2*RATE)))})
    # Suppress long-lived stationary components without selecting only the
    # dominant spectral peak. Track up to eight local maxima in parallel.
    novelty=np.maximum(spec-2*np.median(spec,axis=0),0.)
    band=np.flatnonzero((freq>=100)&(freq<=3500))
    floor=max(1e-7,.002*float(spec.max()))
    tracks=[];active=[]
    for i,row in enumerate(novelty):
        peaks=band[(row[band]>row[band-1])&(row[band]>=row[band+1])&(row[band]>floor)]
        peaks=sorted(peaks,key=lambda k:row[k],reverse=True)[:8]
        points=[]
        for k in peaks:
            y=np.log(np.maximum(spec[i,k-1:k+2],1e-12))
            den=y[0]-2*y[1]+y[2]
            delta=.5*(y[0]-y[2])/den if abs(den)>1e-12 else 0.
            points.append((float((k+np.clip(delta,-.5,.5))*RATE/N),float(spec[i,k])))
        pairs=[]
        for ti,track in enumerate(active):
            last=track[-1]
            gap=i-last[0]
            if gap>3:continue
            for pi,(hz,amp) in enumerate(points):
                drift=hz-last[1]
                if -12*gap<=drift<=45*gap:
                    pairs.append((abs(drift),ti,pi))
        used_t=set();used_p=set()
        for _,ti,pi in sorted(pairs):
            if ti in used_t or pi in used_p:continue
            hz,amp=points[pi];active[ti].append((i,hz,amp))
            used_t.add(ti);used_p.add(pi)
        kept=[]
        for tr in active:
            if i-tr[-1][0]>=3:tracks.append(tr)
            else:kept.append(tr)
        active=kept
        for pi,(hz,amp) in enumerate(points):
            if pi not in used_p:active.append([(i,hz,amp)])
    tracks.extend(active)
    candidates=[]
    for tr in tracks:
        if len(tr)<30:continue
        z=np.asarray(tr); x=(z[:,0]-z[0,0])*H/RATE
        if x[-1]<.3:continue
        xc=x-x.mean(); hz=z[:,1]
        slope=float(np.dot(xc,hz-hz.mean())/np.dot(xc,xc))
        err=float(np.sqrt(np.mean((hz-hz.mean()-slope*xc)**2)))
        if not (100<=slope<=4000 and err<=25 and hz[-1]-hz[0]>=100):continue
        # Frame boundary correction only, not label-dependent timing.
        start=max(0.,float(times[int(z[0,0])]-N/(2*RATE)))
        end=min(duration,float(times[int(z[-1,0])]+N/(2*RATE)))
        candidates.append((len(tr),{"source":"riser","start":start,"end":end,
                                  "ridge_start_hz":float(hz[0]),"ridge_end_hz":float(hz[-1])}))
    # Suppress duplicate overlapping, frequency-near tracks; retain distinct
    # simultaneous sweeps with different frequency trajectories.
    selected=[]
    for _,ev in sorted(candidates,key=lambda p:p[0],reverse=True):
        def duplicate(other):
            overlap=max(0.,min(ev["end"],other["end"])-max(ev["start"],other["start"]))
            shorter=min(ev["end"]-ev["start"],other["end"]-other["start"])
            if overlap<.6*shorter:return False
            mid=(max(ev["start"],other["start"])+min(ev["end"],other["end"]))/2
            def hz(e):return e["ridge_start_hz"]+(e["ridge_end_hz"]-e["ridge_start_hz"])*(mid-e["start"])/(e["end"]-e["start"])
            return abs(hz(ev)-hz(other))<80
        if not any(duplicate(o) for o in selected):selected.append(ev)
    return sorted(events+selected,key=lambda e:e["start"])
