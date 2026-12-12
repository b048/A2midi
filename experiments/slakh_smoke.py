"""Bounded Slakh redux multitrack feasibility; aggregate measurements only."""
import hashlib,json,pathlib,subprocess,sys,time,urllib.request
import numpy as np
import soundfile as sf
import pretty_midi as pm
import yaml
from midi_eval import evaluate

ROOT=pathlib.Path("work/slakh")
OUT=pathlib.Path("results/slakh/report.json")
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
    with urllib.request.urlopen("https://huggingface.co/api/datasets/"+REPO+"/revision/main",timeout=30) as f:
        rev=json.load(f)["sha"]
    assert len(rev)==40 and all(c in "0123456789abcdef" for c in rev)
    base="https://huggingface.co/datasets/"+REPO+"/resolve/"+rev+"/data/Slakh2100_redux/test/"+TRACK+"/"
    r={"source":REPO,"revision":rev,"upstream":"https://zenodo.org/records/4599666","track":TRACK,"split":"test","target":"rendered GM 0-7 piano family, including electric piano; not acoustic-only","start":START,"duration":DURATION,"sources":{},"cases":{}}
    def get(rel):
        dest=ROOT/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        subprocess.run(["curl","--fail","--location","--retry","1","--max-time","90","--max-filesize","40000000","--output",str(dest),base+rel],check=True)
        r["sources"][rel]={"bytes":dest.stat().st_size,"sha256":hashlib.sha256(dest.read_bytes()).hexdigest()}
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
    for i in ids:
        x,n=clip(get("stems/"+i+".flac"))
        assert n==total,"unaligned file length"
        piano+=x
        m=pm.PrettyMIDI(str(get("MIDI/"+i+".mid")))
        assert m.instruments
        ref.instruments.extend(m.instruments)
    ref_count=sum(START<=n.start<START+DURATION for inst in ref.instruments for n in inst.notes)
    assert ref_count>0 and np.mean(piano*piano)>1e-10,"no piano activity in fixed clip"
    # common scale preserves relative gain, stereo duplication avoids expanded-view Demucs bug
    scale=.9/max(.9,np.max(np.abs(mix)),np.max(np.abs(piano)))
    mix*=scale; piano*=scale
    r["alignment"]={"source_frames":total,"reference_onsets":int(ref_count),"scale":float(scale),"mixture_si_sdr":sisdr(mix,piano),"piano_rms":float(np.sqrt(np.mean(piano*piano)))}
    for name,x in [("clean",piano),("mix",mix)]:
        sf.write(ROOT/(name+".wav"),np.column_stack((x,x)),44100,subtype="PCM_16")
    save(r)
    import basic_pitch
    from basic_pitch.inference import Model,predict
    model=Model(pathlib.Path(basic_pitch.__file__).parent/"saved_models/icassp_2022/nmp.onnx")
    def measure(name,path):
        t=time.monotonic()
        _,m,_=predict(str(path),model)
        r["cases"][name]={"wall_seconds":time.monotonic()-t,"evaluation":evaluate(ref,m,START,DURATION)}
        save(r)
    measure("clean",ROOT/"clean.wav")
    measure("mix",ROOT/"mix.wav")
    t=time.monotonic()
    subprocess.run([sys.executable,"-m","demucs","-n","htdemucs_6s","-d","cpu","--shifts","0","--segment","7","-o",str(ROOT/"separated"),str(ROOT/"mix.wav")],check=True,timeout=180)
    target=ROOT/"separated/htdemucs_6s/mix/piano.wav"
    stem,rate=sf.read(target,always_2d=True)
    assert rate==44100 and len(stem)==len(piano)
    r["separation"]={"wall_seconds":time.monotonic()-t,"si_sdr":sisdr(stem.mean(axis=1),piano)}
    save(r)
    measure("separated",target)

if __name__=="__main__":
    main()
