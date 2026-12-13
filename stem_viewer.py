"""Build a local six-stem audition/analysis page without modifying audio or rerunning inference."""
import argparse
import hashlib
import html
import json
import math
import os
from pathlib import Path
import wave
from urllib.parse import quote

import numpy as np

NAMES=("piano","other","vocals","drums","bass","guitar")
BINS=240

def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def analyze(p,meta):
    if not p.is_file() or digest(p)!=meta["sha256"]:
        raise ValueError("Stem hash mismatch: "+p.name)
    envelope=[];energy=0.;peak=0.
    with wave.open(str(p),"rb") as f:
        frames,rate,ch=f.getnframes(),f.getframerate(),f.getnchannels()
        if (frames,rate,ch,f.getsampwidth())!=(meta["frames"],meta["sample_rate"],meta["channels"],2):
            raise ValueError("Stem format mismatch: "+p.name)
        if frames<=0 or rate!=44100 or ch!=2:raise ValueError("Expected nonempty 44.1 kHz stereo")
        bins=min(BINS,frames)
        for i in range(bins):
            count=(i+1)*frames//bins-i*frames//bins
            a=np.frombuffer(f.readframes(count),dtype="<i2").astype(np.float64)/32768
            if a.size!=count*ch:raise ValueError("Truncated stem: "+p.name)
            lo,hi=float(a.min()),float(a.max())
            envelope.append([round(lo,5),round(hi,5)])
            peak=max(peak,abs(lo),abs(hi))
            energy+=float(np.dot(a,a))
    rms=math.sqrt(energy/(frames*ch))
    return {"frames":frames,"rate":rate,"seconds":frames/rate,"peak":peak,"rms":rms,"envelope":envelope}

def db(x):
    return f"{20*math.log10(x):.1f} dBFS" if x>0 else "−∞ dBFS"

def waveform(values):
    n=len(values)
    lines=[]
    for i,(lo,hi) in enumerate(values):
        x=(i+.5)*720/n
        lines.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="{40-38*hi:.2f}" y2="{40-38*lo:.2f}"/>')
    return '<svg viewBox="0 0 720 80" role="img" aria-label="Waveform, common full-scale amplitude"><path d="M0 40H720" stroke="#45536a"/><g stroke="#46c4ba" stroke-width="2">'+''.join(lines)+'</g></svg>'

def build(folder,out):
    folder=Path(folder).resolve(strict=True)
    out=Path(out).absolute()
    if out.suffix.lower()!=".html" or not out.parent.is_dir():raise ValueError("Choose an HTML file in an existing directory")
    if out.exists() or out.is_symlink():raise FileExistsError(str(out))
    report=json.loads((folder/"report.json").read_text(encoding="utf-8"))
    stems=report.get("separation",{}).get("stems",{})
    if set(stems)!=set(NAMES):raise ValueError("Expected a complete six-stem report")
    results={}
    for n in NAMES:
        p=folder/(n+".wav")
        if stems[n].get("file")!=p.name:raise ValueError("Unexpected stem filename")
        results[n]=analyze(p,stems[n])
    if len({(v["frames"],v["rate"]) for v in results.values()})!=1:
        raise ValueError("Stems are not time aligned")
    cards=[]
    for n,v in results.items():
        p=folder/(n+".wav")
        url=html.escape(quote(os.path.relpath(p,out.parent).replace(os.sep,"/"),safe="/"),quote=True)
        label="Other (may include synth/effects)" if n=="other" else n.title()
        cards.append(f'<section><h2>{label}</h2><p>Peak {db(v["peak"])} · RMS {db(v["rms"])} · {v["seconds"]:.2f} s</p>{waveform(v["envelope"])}<audio controls preload="none" src="{url}"></audio><label>Volume <input type="range" min="0" max="1" step="0.05" value="1"></label></section>')
    doc="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>A2midi stem audition</title><style>
body{font:15px system-ui;background:#131720;color:#e5e7eb;max-width:900px;margin:20px auto;padding:0 16px}h1{font-size:25px}h2{font-size:17px;margin:0}p{color:#aab7cc}section{background:#202735;border:1px solid #344155;border-radius:10px;padding:14px;margin:12px 0}svg{width:100%;height:80px;background:#10151e;border-radius:5px}audio{width:100%;margin:8px 0}input{accent-color:#46c4ba;vertical-align:middle}</style><h1>A2midi · Stem audition</h1><p>One track at a time. Waveforms share the same amplitude scale. Peak/RMS are not separation-quality scores. Audio stays on this computer; keep WAV files in their original location.</p>"""+''.join(cards)+"""<script>
const tracks=[...document.querySelectorAll('audio')];
for(const a of tracks){a.addEventListener('play',()=>{for(const b of tracks)if(b!==a)b.pause()});const slider=a.parentElement.querySelector('input');slider.addEventListener('input',()=>{a.volume=Number(slider.value)})}
</script></html>"""
    with out.open("x",encoding="utf-8") as f:f.write(doc)
    return results

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();build(a.folder,a.out);print(a.out.absolute())

if __name__=="__main__":main()
