"""Local A2midi prototype. Explicit engine choice; no automatic model fusion."""
import argparse
import hashlib
import importlib.metadata as md
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ENGINES=("basic-pitch","transkun")
RATE=44100
MAX_SECONDS=300
STEMS=("piano","vocals","drums","bass","guitar","other")

def progress(stage,done,total):
    print(json.dumps({"stage":stage,"done":done,"total":total},ensure_ascii=False),file=sys.stderr,flush=True)

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def normalize(src,dst):
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    with sf.SoundFile(src) as f:
        if f.channels not in (1,2) or f.samplerate<=0 or f.frames<=0:
            raise ValueError("Expected nonempty mono/stereo audio")
        duration=f.frames/f.samplerate
        if duration>MAX_SECONDS: raise ValueError(f"Audio exceeds {MAX_SECONDS}s prototype limit")
        sr=f.samplerate
        a=f.read(always_2d=True,dtype="float64")
    if not np.isfinite(a).all(): raise ValueError("Nonfinite audio")
    if a.shape[1]==1: a=np.repeat(a,2,axis=1)
    g=math.gcd(sr,RATE)
    if sr!=RATE: a=resample_poly(a,RATE//g,sr//g,axis=0)
    gain=min(1.,.999/max(.999,float(np.max(np.abs(a)))))
    sf.write(dst,a*gain,RATE,subtype="PCM_16")
    return {"source_seconds":duration,"normalized_seconds":len(a)/RATE,"input_rate":sr,"output_rate":RATE,"gain":gain}

def run_engine(engine,wav,midi):
    if engine=="basic-pitch":
        cmd=[sys.executable,str(Path(__file__).resolve()),"_basic_worker",str(wav),str(midi)]
    elif engine=="transkun":
        cmd=[sys.executable,"-m","transkun.transcribe",str(wav),str(midi),"--device","cpu"]
    else: raise ValueError("Unsupported engine")
    subprocess.run(cmd,check=True,timeout=900)

def run_demucs(wav,work,preserve_gain=False):
    cmd=[sys.executable,"-m","demucs","-n","htdemucs_6s","-d","cpu","--shifts","0","--segment","7","-o",str(work)]
    folder=work/"htdemucs_6s"/wav.stem
    if preserve_gain:
        worker=Path(__file__).resolve().with_name("demucs_worker.py")
        subprocess.run([sys.executable,str(worker),str(wav),str(folder)],check=True,timeout=900)
    else:
        subprocess.run(cmd+[str(wav)],check=True,timeout=900)
    return folder

def separate(wav,work,out):
    import soundfile as sf
    import numpy as np
    run_demucs(wav,work)
    a,sr=sf.read(work/"htdemucs_6s"/wav.stem/"piano.wav",always_2d=True)
    assert sr==RATE and len(a)==sf.info(wav).frames and a.shape[1]==2
    if not np.isfinite(a).all(): raise ValueError("Invalid separated audio")
    # PCM16 conversion; record clipping rather than silently normalize timing or gain.
    peak=float(np.max(np.abs(a)))
    gain=min(1.,.999/max(.999,peak))
    sf.write(out,a*gain,RATE,subtype="PCM_16")
    return {"model":"htdemucs_6s","peak_before_pcm":peak,"gain":gain}

def separate_all(wav,work,publish):
    """One model invocation, aligned WAV stems, common gain (no per-track normalization)."""
    import soundfile as sf
    import numpy as np
    folder=run_demucs(wav,work,preserve_gain=True)
    expected=sf.info(wav).frames
    info={}
    for name in STEMS:
        a,sr=sf.read(folder/(name+".wav"),always_2d=True)
        if sr!=RATE or a.shape!=(expected,2) or not np.isfinite(a).all():
            raise ValueError("Invalid separated stem: "+name)
        info[name]={"peak_before_pcm":float(np.max(np.abs(a))),
                    "frames":expected,"sample_rate":RATE,"channels":2}
    gain=min(1.,.999/max(.999,max(x["peak_before_pcm"] for x in info.values())))
    for name in STEMS:
        a,_=sf.read(folder/(name+".wav"),always_2d=True)
        target=publish/(name+".wav")
        sf.write(target,a*gain,RATE,subtype="PCM_16")
        info[name].update({"file":target.name,"sha256":sha(target),"gain":gain})
    return {"model":"htdemucs_6s","gain":gain,"peak_before_pcm":info["piano"]["peak_before_pcm"],
            "stems":info,"scope":"audio estimates only; other may contain synth/effects, not isolated synth"}

def inspect_midi(path):
    import pretty_midi as pm
    m=pm.PrettyMIDI(str(path))
    notes=[n for i in m.instruments if not i.is_drum for n in i.notes]
    if any(not (0<=n.start<n.end and 0<=n.pitch<=127 and 1<=n.velocity<=127) for n in notes):
        raise ValueError("Invalid MIDI note")
    return {"notes":len(notes),"cc64_events":int(sum(bool(c.number==64) for i in m.instruments for c in i.control_changes)),
            "sha256":sha(path),"duration_seconds":float(m.get_end_time())}

def convert(src,out,engine,with_separation=False,all_stems=False):
    if all_stems: with_separation=True
    src=Path(src).resolve(strict=True)
    out=Path(out).absolute()
    if not src.is_file(): raise ValueError("Input must be a file")
    if src.suffix.lower() not in (".wav",".flac"): raise ValueError("Prototype supports WAV and FLAC")
    if engine not in ENGINES: raise ValueError("Unsupported engine")
    if out.exists() or out.is_symlink(): raise FileExistsError(f"Output already exists: {out}")
    if not out.parent.is_dir(): raise ValueError("Output parent must exist")
    # Stage on the same filesystem. Reserve output name with mkdir only at publication.
    total=4 if with_separation else 2
    with tempfile.TemporaryDirectory(prefix=".a2midi-",dir=out.parent) as tmp:
        stage=Path(tmp)
        publish=stage/"publish"; publish.mkdir()
        wav=stage/"input.wav"
        progress("normalize",0,total)
        report={"schema":1,"engine":engine,"engine_version":md.version(engine),"input_sha256":sha(src),
                "separation_requested":with_separation,"audio":normalize(src,wav),
                "notes":"Unquantized MIDI from model; no guessed pedal events; empty MIDI is valid.","outputs":{}}
        def infer(name,audio,done):
            progress(name,done,total)
            t=time.monotonic()
            target=publish/(name+".mid")
            run_engine(engine,audio,target)
            report["outputs"][name]={"seconds":time.monotonic()-t,"input_sha256":sha(audio),**inspect_midi(target)}
        infer("raw",wav,1)
        if with_separation:
            progress("separate",2,total)
            stem=publish/"piano.wav"
            t=time.monotonic()
            details=separate_all(wav,stage/"demucs",publish) if all_stems else separate(wav,stage/"demucs",stem)
            report["separation"]={**details,"seconds":time.monotonic()-t,"sha256":sha(stem)}
            infer("separated",stem,3)
        (publish/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
        # Refuse a competing output; do not overwrite existing directory or files.
        out.mkdir(exist_ok=False)
        try:
            for p in publish.iterdir(): os.replace(p,out/p.name)
        except BaseException:
            shutil.rmtree(out)
            raise
    progress("complete",total,total)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--engine",choices=ENGINES,required=True)
    p.add_argument("--separate",action="store_true",help="Keep raw MIDI plus separated piano WAV and MIDI")
    p.add_argument("--all-stems",action="store_true",help="Export all six Demucs WAV stems, plus original and piano MIDI")
    a=p.parse_args()
    try:
        convert(a.input,a.out,a.engine,a.separate,a.all_stems)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,AssertionError) as exc:
        print(f"A2midi failed: {exc}",file=sys.stderr)
        return 1
    print(str(a.out.absolute()))
    return 0

if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="_basic_worker":
        import basic_pitch
        from basic_pitch.inference import Model,predict
        model=Model(Path(basic_pitch.__file__).parent/"saved_models/icassp_2022/nmp.onnx")
        _,m,_=predict(sys.argv[2],model)
        m.write(sys.argv[3])
    else:
        raise SystemExit(main())
