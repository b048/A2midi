"""Small CPU feasibility experiment; no corpus-wide accuracy claims."""
import hashlib, importlib.metadata as md, json, pathlib, subprocess, sys, time
import numpy as np
import pretty_midi as pm
import soundfile as sf
from basic_pitch.inference import Model, predict
import basic_pitch
import mir_eval

out=pathlib.Path("results"); out.mkdir(exist_ok=True)
work=pathlib.Path("work"); work.mkdir(exist_ok=True)
report_path=out/"report.json"
report=json.loads(report_path.read_text()) if report_path.exists() else {"scope":"CPU smoke only; MAESTRO mirror train sample, not held-out benchmark", "cases":{}}
def save():
    report_path.write_text(json.dumps(report, indent=2, allow_nan=False))
    print(json.dumps(report, indent=2, allow_nan=False), flush=True)
def sha(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()
def download(url,path):
    subprocess.run(["curl","--fail","--location","--max-time","90","--max-filesize","150000000","--retry","1","--output",str(path),url],check=True)
    return {"url":url,"bytes":path.stat().st_size,"sha256":sha(path)}
model_path=pathlib.Path(basic_pitch.__file__).parent/"saved_models/icassp_2022/nmp.onnx"
report["model"]={"name":"Basic Pitch ONNX", "sha256":sha(model_path),"version":md.version("basic-pitch"),"onnxruntime":md.version("onnxruntime")}
model=Model(model_path)
def notes(midi, a=0, b=1e9):
    return [(n.start-a,n.end-a,n.pitch) for inst in midi.instruments if not inst.is_drum for n in inst.notes if a<=n.start<b and n.end<=b]
def score(ref,est,offset):
    if not ref or not est: return {"precision":0.0,"recall":0.0,"f1":0.0}
    def arrays(ns):
        a=np.asarray(ns,dtype=float)
        return a[:,:2], 440*2**((a[:,2]-69)/12)
    r,rp=arrays(ref); e,ep=arrays(est)
    p,rc,f,_=mir_eval.transcription.precision_recall_f1_overlap(r,rp,e,ep,onset_tolerance=.05,offset_ratio=offset)
    return {"precision":float(p),"recall":float(rc),"f1":float(f)}
def infer(label,path,ref,export=False):
    t=time.monotonic()
    _,m,_=predict(str(path),model)
    elapsed=time.monotonic()-t
    est=notes(m)
    duration=sf.info(path).duration
    report["cases"][label]={"seconds":elapsed,"audio_seconds":duration,"rtf":elapsed/duration,"ref_notes":len(ref),"pred_notes":len(est),"onset":score(ref,est,None),"onset_offset":score(ref,est,.2)}
    if export: m.write(str(out/(label+".mid")))
    save()
    return len(est)
def synth():
    sr=44100
    n=sr*6; clean=np.zeros(n); ref=[]
    for i,chord in enumerate([(60,64,67),(62,65,69),(59,62,67),(60,64,72)]):
        start=.3+1.3*i; length=.8
        t=np.arange(int(sr*length))/sr
        for pitch in chord:
            f=440*2**((pitch-69)/12)
            tone=sum(np.sin(2*np.pi*f*k*t)/k**1.4 for k in range(1,5))
            env=np.minimum(t/.012,1)*np.exp(-2.5*t)*np.minimum((length-t)/.08,1)
            p=int(start*sr); clean[p:p+len(t)]+=.09*tone*env
            ref.append((start,start+length,pitch))
    t=np.arange(n)/sr
    rng=np.random.default_rng(73)
    other=.09*np.sin(2*np.pi*110*t)+.045*rng.normal(size=n)*np.exp(-18*(t%.5))
    sf.write(work/"clean.wav",clean,sr)
    # Use explicit stereo to avoid Demucs expanding mono into overlapping views.
    mix=clean+other
    sf.write(work/"mixture.wav",np.column_stack((mix,mix)),sr)
    (work/"reference.json").write_text(json.dumps(ref))
    return ref
if sys.argv[1]=="amt":
    ref=synth()
    assert infer("synthetic_clean",work/"clean.wav",ref,True)>0,"No predictions on synthetic chords"
    infer("synthetic_mixture",work/"mixture.wav",ref,True)
    base="https://huggingface.co/datasets/ddPn08/maestro-v3.0.0/resolve/67e586b/"
    stem="2018/MIDI-Unprocessed_Recital1-3_MID--AUDIO_01_R1_2018_wav--1"
    report["dataset"]={}
    for ext in ("midi","wav"):
        report["dataset"][ext]=download(base+stem+"."+ext,work/("maestro."+ext))
        save()
    with sf.SoundFile(work/"maestro.wav") as f:
        sr=f.samplerate; f.seek(10*sr); clip=f.read(15*sr)
    sf.write(work/"maestro_clip.wav",clip,sr)
    ref=notes(pm.PrettyMIDI(str(work/"maestro.midi")),10,25)
    assert ref,"Empty real reference clip"
    assert infer("maestro_train_smoke",work/"maestro_clip.wav",ref)>0,"No predictions on real clip"
    # Real recorded piano + deterministic synthetic interference, not a real multitrack.
    from math import gcd
    from scipy.signal import resample_poly
    if clip.ndim==1: clip=np.column_stack((clip,clip))
    g=gcd(sr,44100)
    clean=resample_poly(clip,44100//g,sr//g,axis=0)
    clean=clean[:15*44100]
    t=np.arange(len(clean))/44100
    rng=np.random.default_rng(74)
    other=.08*np.sin(2*np.pi*110*t)+.05*rng.normal(size=len(t))*np.exp(-18*(t%.5))
    other=np.column_stack((other,other))
    other*=np.sqrt(np.mean(clean**2)/np.mean(other**2))
    scale=.9/max(.9,np.max(np.abs(clean)),np.max(np.abs(clean+other)))
    clean*=scale; other*=scale
    sf.write(work/"real_clean.wav",clean,44100,subtype="FLOAT")
    sf.write(work/"real_mix.wav",clean+other,44100,subtype="FLOAT")
    (work/"real_reference.json").write_text(json.dumps(ref))
    report["real_mix_design"]={"source":"same MAESTRO train smoke clip, 10-25 s","interference":"synthetic bass and decaying noise; not real multitrack","target_snr_db":0,"seed":74}
    infer("real_clean_control",work/"real_clean.wav",ref)
    infer("real_mixture_control",work/"real_mix.wav",ref)
elif sys.argv[1]=="separation":
    ref=json.loads((work/"reference.json").read_text())
    target=work/"separated/htdemucs_6s/mixture/piano.wav"
    t=time.monotonic()
    subprocess.run([sys.executable,"-m","demucs","-n","htdemucs_6s","-d","cpu","--shifts","0","--segment","7","-o",str(work/"separated"),str(work/"mixture.wav")],check=True,timeout=180)
    elapsed=time.monotonic()-t
    clean,sr=sf.read(work/"clean.wav")
    mix,_=sf.read(work/"mixture.wav")
    if mix.ndim==2: mix=mix.mean(axis=1)
    stem,rate=sf.read(target)
    assert sr==rate and len(stem)==len(clean)
    if stem.ndim==2: stem=stem.mean(axis=1)
    def sisdr(x,s):
        x=x-x.mean(); s=s-s.mean()
        proj=np.dot(x,s)/np.dot(s,s)*s
        return float(10*np.log10((np.dot(proj,proj)+1e-12)/(np.dot(x-proj,x-proj)+1e-12)))
    report["separation"]={"model":"htdemucs_6s","version":md.version("demucs"),"seconds":elapsed,"input_si_sdr":sisdr(mix,clean),"output_si_sdr":sisdr(stem,clean)}
    save()
    infer("synthetic_separated",target,ref,True)
    real_ref=json.loads((work/"real_reference.json").read_text())
    real_target=work/"separated/htdemucs_6s/real_mix/piano.wav"
    t=time.monotonic()
    subprocess.run([sys.executable,"-m","demucs","-n","htdemucs_6s","-d","cpu","--shifts","0","--segment","7","-o",str(work/"separated"),str(work/"real_mix.wav")],check=True,timeout=180)
    elapsed=time.monotonic()-t
    clean,sr=sf.read(work/"real_clean.wav",always_2d=True)
    mix,mix_sr=sf.read(work/"real_mix.wav",always_2d=True)
    stem,rate=sf.read(real_target,always_2d=True)
    assert sr==rate==mix_sr and clean.shape==mix.shape==stem.shape
    # Per-channel score prevents stereo cancellation from distorting the metric.
    report["real_separation"]={"model":"htdemucs_6s","seconds":elapsed,
        "input_si_sdr_channels":[sisdr(mix[:,i],clean[:,i]) for i in range(2)],
        "output_si_sdr_channels":[sisdr(stem[:,i],clean[:,i]) for i in range(2)]}
    save()
    infer("real_separated_control",real_target,real_ref)
else: raise ValueError(sys.argv[1])
