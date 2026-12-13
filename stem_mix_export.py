"""Export a six-stem PCM mix in bounded blocks; no inference or browser required."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import math
from pathlib import Path
import wave
import numpy as np

NAMES=("piano","other","vocals","drums","bass","guitar")
RATE=44100
BLOCK=16384

def sha256_handle(f):
    f.seek(0);h=hashlib.sha256()
    for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    f.seek(0)
    return h.hexdigest()

def export(folder,out,gains=None):
    folder=Path(folder).resolve(strict=True);out=Path(out).absolute()
    if out.suffix.lower()!=".wav" or not out.parent.is_dir():raise ValueError("Choose a WAV output in an existing directory")
    if out.exists() or out.is_symlink():raise FileExistsError(str(out))
    gains={} if gains is None else dict(gains)
    if set(gains)-set(NAMES):raise ValueError("Unknown stem")
    levels={n:float(gains.get(n,1)) for n in NAMES}
    if any(not math.isfinite(v) or not 0<=v<=1 for v in levels.values()):raise ValueError("Gains must be finite and between 0 and 1")
    report=json.loads((folder/"report.json").read_text(encoding="utf-8"))
    meta=report.get("separation",{}).get("stems",{})
    if set(meta)!=set(NAMES):raise ValueError("Expected complete six-stem report")
    created=False
    frames=None;peak=0;energy=0.
    try:
        with ExitStack() as stack:
            inputs={}
            for n in NAMES:
                p=folder/(n+".wav");m=meta[n]
                if m.get("file")!=p.name:raise ValueError("Unexpected stem file")
                f=stack.enter_context(p.open("rb"))
                if sha256_handle(f)!=m["sha256"]:raise ValueError("Stem hash mismatch: "+n)
                reader=stack.enter_context(wave.open(f,"rb"))
                count=reader.getnframes()
                if (count,reader.getframerate(),reader.getnchannels(),reader.getsampwidth())!=(m["frames"],RATE,2,2) or m["sample_rate"]!=RATE or m["channels"]!=2 or not 0<count:
                    raise ValueError("Stem format mismatch: "+n)
                if frames is not None and frames!=count:raise ValueError("Stems not aligned")
                frames=count;inputs[n]=reader
            # Python wave writes classic RIFF, which cannot exceed 4 GiB.
            if frames*4>0xffffffff-36:raise ValueError("Mix exceeds classic WAV size limit")
            f=stack.enter_context(out.open("xb"));created=True
            writer=stack.enter_context(wave.open(f,"wb"))
            writer.setnchannels(2);writer.setsampwidth(2);writer.setframerate(RATE);writer.setnframes(frames)
            for start in range(0,frames,BLOCK):
                count=min(BLOCK,frames-start);mixed=np.zeros(count*2,dtype=np.float64)
                for n,reader in inputs.items():
                    raw=reader.readframes(count)
                    if len(raw)!=4*count:raise ValueError("Truncated PCM: "+n)
                    mixed+=np.frombuffer(raw,dtype="<i2").astype(np.float64)*(levels[n]/len(NAMES))
                pcm=np.clip(np.rint(mixed),-32768,32767).astype("<i2")
                values=pcm.astype(np.float64)/32768
                peak=max(peak,float(np.max(np.abs(values))));energy+=float(np.dot(values,values))
                writer.writeframesraw(pcm.tobytes())
    except BaseException:
        if created:out.unlink(missing_ok=True)
        raise
    return {"frames":frames,"sample_rate":RATE,"channels":2,"seconds":frames/RATE,"gains":levels,
            "master_gain":1/len(NAMES),"peak":peak,"rms":math.sqrt(energy/(frames*2)),"output":str(out)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--gain",action="append",default=[],metavar="STEM=0..1")
    a=p.parse_args();levels={}
    for item in a.gain:
        n,sep,v=item.partition("=")
        if not sep or n in levels:p.error("Each --gain requires a unique STEM=VALUE")
        try:levels[n]=float(v)
        except ValueError:p.error("Invalid gain")
    print(json.dumps(export(a.folder,a.out,levels),allow_nan=False))
if __name__=="__main__":main()
