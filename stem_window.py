"""Offline synchronized audition of a bounded window in a long six-stem recording."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import wave
from stem_mixer import HEAD, TAIL, RATE, MAX_SECONDS
from stem_viewer import NAMES

def build(folder, out, start_frame, frame_count):
    folder=Path(folder).resolve(strict=True);out=Path(out).absolute()
    if type(start_frame) is not int or type(frame_count) is not int or start_frame<0 or not 0<frame_count<=MAX_SECONDS*RATE:
        raise ValueError("Choose a nonnegative start frame and a window of at most 60 seconds")
    if out.suffix.lower()!=".html" or not out.parent.is_dir():raise ValueError("Choose a new HTML file")
    if out.exists() or out.is_symlink():raise FileExistsError(str(out))
    report=json.loads((folder/"report.json").read_text(encoding="utf-8"))
    stems=report.get("separation",{}).get("stems",{})
    if set(stems)!=set(NAMES):raise ValueError("Expected complete six-stem report")
    total=None;encoded={}
    for name in NAMES:
        p=folder/(name+".wav");m=stems[name]
        if m.get("file")!=p.name:raise ValueError("Unexpected stem filename")
        with p.open("rb") as raw:
            digest=hashlib.sha256()
            for block in iter(lambda:raw.read(1024*1024),b""):digest.update(block)
            if digest.hexdigest()!=m["sha256"]:raise ValueError("Stem hash mismatch: "+name)
            raw.seek(0)
            with wave.open(raw,"rb") as f:
                n=f.getnframes()
                if (n,f.getframerate(),f.getnchannels(),f.getsampwidth())!=(m["frames"],RATE,2,2) or m["sample_rate"]!=RATE or m["channels"]!=2:
                    raise ValueError("Stem format mismatch: "+name)
                if total is not None and total!=n:raise ValueError("Stems not aligned")
                total=n
                if start_frame+frame_count>n:raise ValueError("Window outside recording")
                f.setpos(start_frame);pcm=f.readframes(frame_count)
                if len(pcm)!=4*frame_count:raise ValueError("Truncated PCM: "+name)
                encoded[name]=base64.b64encode(pcm).decode("ascii")
    data={"rate":RATE,"frames":frame_count,"stems":encoded,"start_frame":start_frame,"total_frames":total}
    note=f'<p>Recording window: {start_frame/RATE:.3f}–{(start_frame+frame_count)/RATE:.3f} s of {total/RATE:.3f} s. Transport is relative to this window; choose another window with the CLI. Not continuous full-recording playback.</p>'
    head=HEAD.replace('<div class="transport">',note+'<div class="transport">',1)
    created=False
    try:
        with out.open("x",encoding="utf-8") as f:
            created=True
            f.write(head);json.dump(data,f,separators=(",",":"));f.write(TAIL)
    except BaseException:
        if created:out.unlink(missing_ok=True)
        raise
    return {"start_frame":start_frame,"frames":frame_count,"total_frames":total,"sample_rate":RATE,"stems":len(encoded)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--start-frame",type=int,required=True);p.add_argument("--frames",type=int,required=True)
    a=p.parse_args();print(json.dumps(build(a.folder,a.out,a.start_frame,a.frames)))
if __name__=="__main__":main()
