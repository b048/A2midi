"""Transkun V2 feasibility on the identical MAESTRO train excerpt (not held-out)."""
import hashlib
import importlib.metadata as md
import json
import pathlib
import subprocess
import sys
import time
import numpy as np
import pretty_midi as pm
import soundfile as sf
import mir_eval
from scipy.signal import resample_poly
from math import gcd

work=pathlib.Path("work/transkun")
out=pathlib.Path("results/transkun")
work.mkdir(parents=True,exist_ok=True)
out.mkdir(parents=True,exist_ok=True)
base="https://huggingface.co/datasets/ddPn08/maestro-v3.0.0/resolve/67e586b/2018/MIDI-Unprocessed_Recital1-3_MID--AUDIO_01_R1_2018_wav--1"
expected={"midi":"c8f4f9d8a4cb65c58c3460e8ef4e80c61c0f49594d66e20f0eb5956c39ebe4b3","wav":"537536ac1c014ce7459f317445cd0557a722206fc925a24d05d5dc2f38dfdafb"}
def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()
def notes(m, start=0, end=float("inf")):
    return [(n.start-start,n.end-start,n.pitch) for i in m.instruments if not i.is_drum for n in i.notes if start<=n.start<end and n.end<=end]
def score(ref,est,offset):
    if not ref or not est:
        return {"precision":0.0,"recall":0.0,"f1":0.0}
    def arrays(x):
        a=np.array(x,dtype=float)
        return a[:,:2],440*2**((a[:,2]-69)/12)
    r,rp=arrays(ref); e,ep=arrays(est)
    p,rc,f,_=mir_eval.transcription.precision_recall_f1_overlap(r,rp,e,ep,onset_tolerance=.05,offset_ratio=offset)
    return dict(precision=float(p),recall=float(rc),f1=float(f))
def main():
    from midi_eval import evaluate
    subprocess.run([sys.executable,str(pathlib.Path(__file__).with_name("midi_eval.py"))],check=True)
    import transkun
    report={"scope":"MAESTRO train excerpt 10–25s; feasibility not held-out",
            "model":"Transkun V2 packaged no-pedal-extension checkpoint",
            "version":md.version("transkun"),"torch":md.version("torch"),
            "weights":{},"dataset":{},"cases":{}}
    def save():
        s=json.dumps(report,indent=2,allow_nan=False)
        (out/"report.json").write_text(s)
        print(s,flush=True)
    for p in sorted((pathlib.Path(transkun.__file__).parent/"pretrained").glob("*")):
        if p.is_file() and p.suffix in (".pt",".conf"):
            report["weights"][p.name]={"bytes":p.stat().st_size,"sha256":digest(p)}
    assert report["weights"],"Packaged checkpoints missing"
    save()
    for ext in expected:
        p=work/("maestro."+ext)
        subprocess.run(["curl","--fail","--location","--max-time","90","--max-filesize","150000000","--output",str(p),base+"."+ext],check=True)
        assert digest(p)==expected[ext],f"Dataset hash mismatch: {ext}"
        report["dataset"][ext]={"bytes":p.stat().st_size,"sha256":digest(p)}
    reference_midi=pm.PrettyMIDI(str(work/"maestro.midi"))
    ref=notes(reference_midi,10,25)
    assert len(ref)==80
    with sf.SoundFile(work/"maestro.wav") as f:
        sr=f.samplerate; f.seek(10*sr); clip=f.read(15*sr)
    if clip.ndim==1: clip=np.column_stack((clip,clip))
    g=gcd(sr,44100)
    clean=resample_poly(clip,44100//g,sr//g,axis=0)[:15*44100]
    t=np.arange(len(clean))/44100
    rng=np.random.default_rng(74)
    other=.08*np.sin(2*np.pi*110*t)+.05*rng.normal(size=len(t))*np.exp(-18*(t%.5))
    other=np.column_stack((other,other))
    other*=np.sqrt(np.mean(clean**2)/np.mean(other**2))
    scale=.9/max(.9,np.max(np.abs(clean)),np.max(np.abs(clean+other)))
    clean*=scale; other*=scale
    for name,audio in [("real_clean_control",clean),("real_mixture_control",clean+other)]:
        wav=work/(name+".wav"); midi=work/(name+".mid")
        # PCM16 WAV avoids pydub needing ffprobe for IEEE float WAV.
        sf.write(wav,audio,44100,subtype="PCM_16")
        t=time.monotonic()
        subprocess.run([sys.executable,"-m","transkun.transcribe",str(wav),str(midi),"--device","cpu"],check=True,timeout=240)
        elapsed=time.monotonic()-t
        m=pm.PrettyMIDI(str(midi)); est=notes(m)
        assert est,"No recognized notes"
        report["cases"][name]={"seconds_including_model_load":elapsed,"audio_seconds":15,"rtf":elapsed/15,"ref_notes":len(ref),"pred_notes":len(est),"onset":score(ref,est,None),"onset_offset":score(ref,est,.2),"pedal_cc64_events":sum(bool(c.number==64) for i in m.instruments for c in i.control_changes)}
        report["input_encoding"]="PCM_16; same source and mix as FLOAT Basic Pitch control; quantization differs"
        save()  # Persist basic inference metrics before optional extended evaluation.
        report["cases"][name]["extended_evaluation"]=evaluate(reference_midi,m,10,15)
        save()
if __name__=="__main__":
    main()
