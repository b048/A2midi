"""Spleeter 5stems CPU comparison on the fixed Slakh clip. Research only.
Official implementation: https://github.com/deezer/spleeter
Paper: https://joss.theoj.org/papers/10.21105/joss.02154
Separate environment avoids TensorFlow and Transkun dependency conflicts.
"""
import hashlib,json,pathlib,subprocess,sys,time,urllib.request
import numpy as np
import soundfile as sf
import pretty_midi as pm
import yaml
from midi_eval import evaluate

ROOT=pathlib.Path("work/slakh_spleeter")
OUT=pathlib.Path("results/slakh_spleeter/report.json")
REPO="J1mmymm/MIMuT_Data_v2"
TRACK="Track01876"
DURATION=15
START=10

def save(r):
    OUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(r,indent=2,allow_nan=False))
    tmp.replace(OUT)
    print(json.dumps(r,indent=2,allow_nan=False),flush=True)

def piano_stems(meta):
    return sorted(k for k,v in meta["stems"].items() if v.get("audio_rendered") and v.get("midi_saved") and not v.get("is_drum") and 0<=int(v["program_num"])<=7)

def sisdr(x,y):
    x=np.asarray(x)-np.mean(x); y=np.asarray(y)-np.mean(y)
    e=float(np.dot(y,y))
    if e<=1e-12: return None
    p=np.dot(x,y)/e*y
    return float(10*np.log10((np.dot(p,p)+1e-12)/(np.dot(x-p,x-p)+1e-12)))

def self_test():
    meta={"stems":{"S01":{"audio_rendered":True,"midi_saved":True,"is_drum":False,"program_num":5},"S02":{"audio_rendered":True,"midi_saved":True,"is_drum":False,"program_num":33},"S03":{"audio_rendered":False,"midi_saved":True,"is_drum":False,"program_num":0}}}
    assert piano_stems(meta)==["S01"]
    a=np.array([1.,0.,-1.,0.]); b=np.array([0.,1.,0.,-1.])
    assert abs(sisdr(a+b,a))<1e-9
    assert sisdr(a,a)>100
    assert sisdr(a,np.zeros(4)) is None
    print("4 fixture assertions PASS",flush=True)

def main():
    self_test()
    ROOT.mkdir(parents=True,exist_ok=True)
    rev="3a62b3a1c8bb263a6a6ac37559070339ddb81080"
    assert len(rev)==40 and all(c in "0123456789abcdef" for c in rev)
    base="https://huggingface.co/datasets/"+REPO+"/resolve/"+rev+"/data/Slakh2100_redux/test/"+TRACK+"/"
    r={"source":REPO,"revision":rev,"upstream":"https://zenodo.org/records/4599666","track":TRACK,"split":"test","target":"rendered GM 0-7 piano family, including electric piano; not acoustic-only","start":START,"duration":DURATION,"sources":{},"cases":{}}
    expected={"metadata.yaml":"5a6d94f190e8d29f769b6381e51e2869d276053eec2767e98c73b8e8a522d865","mix.flac":"74044d64f7e155b3faa63565e9b9c3d8fc328b506dc5b5cdd7fee927a5a7f23c","stems/S01.flac":"ec697b5ee3753224713c3235e1221411d23ee0527e50f311f7028410520ee4c0","MIDI/S01.mid":"de1c7a1a07cbf387ea6bb4707d13a4f32ebeb3e3130eb57c88356675372509dd","stems/S09.flac":"ef3e082ad46ca6de907b3e974f359c269499335956ac8c05d1bc05fe4e7bc925","MIDI/S09.mid":"97264a7a992a9c2a643af3efe239f5f0bfeb5a76947df49117c1b7b6e82c4d56"}
    def get(rel):
        dest=ROOT/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        subprocess.run(["curl","--fail","--location","--retry","1","--max-time","90","--max-filesize","40000000","--output",str(dest),base+rel],check=True)
        r["sources"][rel]={"bytes":dest.stat().st_size,"sha256":hashlib.sha256(dest.read_bytes()).hexdigest()}
        assert r["sources"][rel]["sha256"]==expected[rel],f"Source hash mismatch: {rel}"
        save(r)
        return dest
    meta=yaml.safe_load(get("metadata.yaml").read_text())
    ids=piano_stems(meta)
    assert ids==["S01","S09"],ids
    r["target_stems"]=[{"id":i,"program":meta["stems"][i]["program_num"],"plugin":meta["stems"][i]["plugin_name"]} for i in ids]
    def clip(path):
        with sf.SoundFile(path) as f:
            assert f.channels==1 and f.samplerate==44100
            total=f.frames
            f.seek(START*44100)
            x=f.read(DURATION*44100,dtype="float64")
        assert len(x)==DURATION*44100 and np.isfinite(x).all()
        return x,total
    mix,total=clip(get("mix.flac"))
    piano=np.zeros_like(mix)
    ref=pm.PrettyMIDI()
    acoustic_ref=pm.PrettyMIDI()
    acoustic=np.zeros_like(mix)
    for i in ids:
        x,n=clip(get("stems/"+i+".flac"))
        assert n==total,"unaligned file length"
        piano+=x
        m=pm.PrettyMIDI(str(get("MIDI/"+i+".mid")))
        assert m.instruments
        ref.instruments.extend(m.instruments)
        if int(meta["stems"][i]["program_num"])==0:
            acoustic_ref.instruments.extend(m.instruments)
            acoustic+=x
    ref_count=sum(START<=n.start<START+DURATION for inst in ref.instruments for n in inst.notes)
    assert ref_count>0 and np.mean(piano*piano)>1e-10,"no piano activity in fixed clip"
    # common scale preserves relative gain, stereo duplication avoids expanded-view Demucs bug
    scale=.9/max(.9,np.max(np.abs(mix)),np.max(np.abs(piano)))
    mix*=scale; piano*=scale; acoustic*=scale
    acoustic_onsets=sum(START<=n.start<START+DURATION for i in acoustic_ref.instruments for n in i.notes)
    r["acoustic_reference_onsets"]=int(acoustic_onsets)
    r["acoustic_target_active"]=bool(acoustic_onsets and np.mean(acoustic*acoustic)>1e-10)
    r["alignment"]={"source_frames":total,"reference_onsets":int(ref_count),"scale":float(scale),"mixture_si_sdr":sisdr(mix,piano),"piano_rms":float(np.sqrt(np.mean(piano*piano)))}
    for name,x in [("clean",piano),("mix",mix)]:
        sf.write(ROOT/(name+".wav"),np.column_stack((x,x)),44100,subtype="PCM_16")
    save(r)
    import transkun
    import importlib.metadata as md
    weights=pathlib.Path(transkun.__file__).parent/"pretrained/2.0.pt"
    digest=hashlib.sha256(weights.read_bytes()).hexdigest()
    assert digest=="50a80010effc2a59ffcd068a95cd2b29bd7f23a27a3515bc3ccd209c89a3d44c","Transkun checkpoint differs"
    r["engine"]={"name":"Transkun V2","version":md.version("transkun"),"torch":md.version("torch"),"weight_sha256":digest}
    r["timing_scope"]="cold subprocess includes import/model load/MIDI output"
    def measure(name,path):
        midi=ROOT/(name+".mid")
        t=time.monotonic()
        subprocess.run([sys.executable,"-m","transkun.transcribe",str(path),str(midi),"--device","cpu"],check=True,timeout=240)
        elapsed=time.monotonic()-t
        m=pm.PrettyMIDI(str(midi))
        r["cases"][name]={"cold_wall_seconds":elapsed,"input_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"family_evaluation":evaluate(ref,m,START,DURATION),"acoustic_only_evaluation":evaluate(acoustic_ref,m,START,DURATION) if r["acoustic_target_active"] else None}
        save(r)
    r["baseline_run"]=49045999180
    r["mix_sha256"]=hashlib.sha256((ROOT/"mix.wav").read_bytes()).hexdigest()
    r["separator"]={"name":"Spleeter 5stems","version":"2.4.2","device":"CPU"}
    save(r)
    t=time.monotonic()
    # Preserve the venv launcher path: resolving its symlink bypasses pyvenv.cfg.
    sep_python=pathlib.Path("work/spleeter-venv/bin/python").absolute()
    assert sep_python.is_file()
    probe=subprocess.check_output([str(sep_python),"-c","import sys,importlib.metadata as m,json; print(json.dumps({'prefix':sys.prefix,'base_prefix':sys.base_prefix,'spleeter':m.version('spleeter')}))"],text=True,timeout=30)
    env_info=json.loads(probe)
    assert env_info["prefix"]!=env_info["base_prefix"] and env_info["spleeter"]=="2.4.2",env_info
    r["separator"]["environment"]=env_info
    save(r)
    # GitHub Actions sets GITHUB_REPOSITORY to the calling project; override
    # only for this subprocess so Spleeter uses the official model release.
    import os
    env=dict(os.environ,GITHUB_HOST="https://github.com",GITHUB_REPOSITORY="deezer/spleeter",GITHUB_RELEASE="v1.4.0")
    r["separator"]["official_model_url"]="https://github.com/deezer/spleeter/releases/download/v1.4.0/5stems.tar.gz"
    save(r)
    subprocess.run([str(sep_python),"-m","spleeter","separate","-p","spleeter:5stems","-o",str(ROOT/"separated"),str(ROOT/"mix.wav")],env=env,check=True,timeout=300)
    elapsed=time.monotonic()-t
    target=ROOT/"separated/mix/piano.wav"
    stem,rate=sf.read(target,always_2d=True)
    assert rate==44100 and stem.shape==(len(piano),2)
    assert np.isfinite(stem).all() and np.any(stem)
    model_dir=pathlib.Path("work/spleeter_weights")
    r["separator"]["model_files"]={str(p.relative_to(model_dir)):{"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(model_dir.rglob("*")) if p.is_file()}
    r["separation"]={"wall_seconds":elapsed,"si_sdr":sisdr(stem.mean(axis=1),piano),"acoustic_input_si_sdr":sisdr(mix,acoustic),"acoustic_output_si_sdr":sisdr(stem.mean(axis=1),acoustic)}
    save(r)
    sf.write(ROOT/"separated_pcm.wav",stem,44100,subtype="PCM_16")
    measure("separated",ROOT/"separated_pcm.wav")

if __name__=="__main__":
    main()
