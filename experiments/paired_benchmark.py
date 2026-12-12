"""Frozen MAESTRO v2 paired CPU benchmark. No audio/MIDI leaves work/."""
import argparse
import hashlib
import importlib.metadata as md
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import quote

MANIFEST=Path("research/maestro-test-v2.json")
BASE="https://huggingface.co/datasets/ddPn08/maestro-v3.0.0/resolve/67e586b/"
ENGINES=("basic-pitch","transkun")
CONDITIONS=("clean","mix")
METRICS=(("key_release","onset"),("key_release","fully_observed_offset"),
         ("binary_pedal_sounding","fully_observed_offset"))

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()

def save(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False))
    tmp.replace(p)

def download(name,dest):
    url=BASE+quote(name,safe="/")
    subprocess.run(["curl","--fail","--location","--retry","1","--max-time","90",
                    "--max-filesize","150000000","--output",str(dest),url],check=True)
    return {"sha256":sha(dest),"bytes":dest.stat().st_size,"source":name}

def make_inputs(wav,folder,start,duration,seed):
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    with sf.SoundFile(wav) as f:
        sr=f.samplerate
        f.seek(round(start*sr))
        x=f.read(round(duration*sr),always_2d=True,dtype="float64")
    assert len(x)==round(duration*sr)
    if x.shape[1]==1: x=np.repeat(x,2,axis=1)
    assert x.shape[1]==2
    g=math.gcd(sr,44100)
    x=resample_poly(x,44100//g,sr//g,axis=0)[:round(duration*44100)]
    t=np.arange(len(x))/44100
    rng=np.random.default_rng(seed)
    noise=.08*np.sin(2*np.pi*110*t)+.05*rng.normal(size=len(t))*np.exp(-18*(t%.5))
    noise=np.repeat(noise[:,None],2,axis=1)
    assert np.mean(x*x)>0
    noise*=np.sqrt(np.mean(x*x)/np.mean(noise*noise))
    scale=.9/max(.9,np.max(np.abs(x)),np.max(np.abs(x+noise)))
    for k,a in (("clean",x*scale),("mix",(x+noise)*scale)):
        sf.write(folder/(k+".wav"),a,44100,subtype="PCM_16")
    return {"snr_db":float(10*np.log10(np.mean(x*x)/np.mean(noise*noise))),
            "seed":seed,"rate":44100,"encoding":"PCM_16","scale":float(scale)}

def basic_worker(wav,midi):
    import basic_pitch
    from basic_pitch.inference import Model,predict
    p=Path(basic_pitch.__file__).parent/"saved_models/icassp_2022/nmp.onnx"
    _,m,_=predict(str(wav),Model(p))
    m.write(str(midi))

def aggregate(rows):
    # Exact match counts reconstructed from the metric's precision and count.
    valid=[x for x in rows if x["f1"] is not None]
    refs=sum(x["ref_notes"] for x in valid)
    preds=sum(x["pred_notes"] for x in valid)
    tp=sum(round(x["precision"]*x["pred_notes"]) for x in valid)
    return {"cases":len(valid),"macro_f1":sum(x["f1"] for x in valid)/len(valid) if valid else None,
            "micro_f1":2*tp/(refs+preds) if refs+preds else None,
            "tp":tp,"ref_notes":refs,"pred_notes":preds}

def summarize(reports):
    assert len(reports)==2
    assert {r["engine"] for r in reports}==set(ENGINES)
    a,b=sorted(reports,key=lambda r:r["engine"])
    assert a["manifest_sha256"]==b["manifest_sha256"]
    paired=[]
    rejected=[]
    for ident in sorted(set(a["cases"])|set(b["cases"])):
        x=a["cases"].get(ident,{})
        y=b["cases"].get(ident,{})
        for cond in CONDITIONS:
            p=x.get("conditions",{}).get(cond,{})
            q=y.get("conditions",{}).get(cond,{})
            if (not p.get("evaluation") or not q.get("evaluation") or
                p.get("input_sha256")!=q.get("input_sha256") or
                not p.get("input_sha256") or x.get("sources")!=y.get("sources")):
                rejected.append({"case":ident,"condition":cond,"reason":"missing result or input/source mismatch"})
            else:
                paired.append((ident,cond,p,q))
    out={"manifest_sha256":a["manifest_sha256"],"engines":[a["engine"],b["engine"]],
         "expected_pairs":12,"paired_cases":len(paired),"rejected":rejected,"conditions":{},
         "timing_scope":"cold subprocess wall time including import, model load, decode, inference and MIDI serialization; not warm throughput"}
    for cond in CONDITIONS:
        group=[r for r in paired if r[1]==cond]
        dest=out["conditions"][cond]={}
        for i,e in enumerate(out["engines"],2):
            dest[e]={f"{k}.{m}":aggregate([r[i]["evaluation"][k][m] for r in group]) for k,m in METRICS}
            ts=[r[i]["cold_wall_seconds"] for r in group]
            dest[e]["cold_mean_seconds"]=sum(ts)/len(ts) if ts else None
        dest["per_case"]=[{"id":r[0],**{e:{"onset_f1":r[i]["evaluation"]["key_release"]["onset"]["f1"],
               "key_offset_f1":r[i]["evaluation"]["key_release"]["fully_observed_offset"]["f1"],
               "sounding_offset_f1":r[i]["evaluation"]["binary_pedal_sounding"]["fully_observed_offset"]["f1"],
               "cold_wall_seconds":r[i]["cold_wall_seconds"]} for i,e in enumerate(out["engines"],2)}} for r in group]
    return out

def run(engine):
    import pretty_midi as pm
    from midi_eval import evaluate
    manifest=json.loads(MANIFEST.read_text())
    assert manifest["selection_version"]=="v2" and len(manifest["cases"])==6
    assert all(c["split"]=="test" for c in manifest["cases"])
    root=Path("work/paired")/engine
    output=Path("results/paired")/(engine+".json")
    report={"engine":engine,"version":md.version(engine),"manifest_sha256":sha(MANIFEST),
            "source_commit":os.environ.get("GITHUB_SHA"),"run_id":os.environ.get("GITHUB_RUN_ID"),
            "scope":"official test subset, training overlap for third-party models not verified; artificial interference, not real stems",
            "packages":{k:md.version(k) for k in ("numpy","scipy","pretty_midi","mir_eval","soundfile")},
            "cases":{},"errors":[]}
    if engine=="basic-pitch":
        import basic_pitch
        weights=Path(basic_pitch.__file__).parent/"saved_models/icassp_2022/nmp.onnx"
        report["runtime"]=md.version("onnxruntime")
    else:
        import transkun
        weights=Path(transkun.__file__).parent/"pretrained/2.0.pt"
        report["runtime"]=md.version("torch")
    report["weight_sha256"]=sha(weights)
    save(output,report)
    for i,c in enumerate(manifest["cases"]):
        ident=f"{i+1:02d}"
        folder=root/ident
        folder.mkdir(parents=True,exist_ok=True)
        case=report["cases"][ident]={"composer":c["canonical_composer"],"title":c["canonical_title"],"conditions":{}}
        try:
            wav=folder/"source.wav"; midi=folder/"source.mid"
            case["sources"]={"audio":download(c["audio_filename"],wav),"midi":download(c["midi_filename"],midi)}
            start=c["clip_start_seconds"]; duration=c["clip_duration_seconds"]
            ref=pm.PrettyMIDI(str(midi))
            case["mix_design"]=make_inputs(wav,folder,start,duration,7400+i)
            wav.unlink()
        except Exception as exc:
            report["errors"].append({"case":ident,"stage":"input","error":str(exc)})
            save(output,report)
            continue
        for cond in CONDITIONS:
            audio=folder/(cond+".wav"); pred=folder/(cond+".mid")
            result=case["conditions"][cond]={"input_sha256":sha(audio)}
            try:
                cmd=([sys.executable,str(Path(__file__).resolve()),"worker",str(audio),str(pred)]
                     if engine=="basic-pitch" else
                     [sys.executable,"-m","transkun.transcribe",str(audio),str(pred),"--device","cpu"])
                t=time.monotonic()
                subprocess.run(cmd,check=True,timeout=180)
                result["cold_wall_seconds"]=time.monotonic()-t
                p=pm.PrettyMIDI(str(pred))
                result["evaluation"]=evaluate(ref,p,start,duration)
                result["predicted_notes"]=sum(len(x.notes) for x in p.instruments if not x.is_drum)
            except Exception as exc:
                report["errors"].append({"case":ident,"stage":cond,"error":str(exc)})
            save(output,report)
    print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),flush=True)
    if report["errors"]: raise SystemExit(1)

def self_test():
    import unittest
    class T(unittest.TestCase):
        def test_macro_micro(self):
            a=aggregate([dict(f1=1.,precision=1.,ref_notes=1,pred_notes=1),dict(f1=0.,precision=0.,ref_notes=9,pred_notes=9)])
            self.assertEqual(a["macro_f1"],.5)
            self.assertEqual(a["micro_f1"],.1)
        def test_empty(self):
            self.assertIsNone(aggregate([dict(f1=None,precision=None,ref_notes=0,pred_notes=0)])["micro_f1"])
        def test_missing_pair(self):
            a=[dict(engine=e,manifest_sha256="a",cases={"01":{"conditions":{}}}) for e in ENGINES]
            r=summarize(a)
            self.assertEqual(r["paired_cases"],0)
            self.assertEqual(len(r["rejected"]),2)
        def test_mismatched_input(self):
            a=[dict(engine=e,manifest_sha256="a",cases={"01":{"sources":{"x":1},"conditions":{"clean":{"input_sha256":e,"evaluation":{"x":1}}}}}) for e in ENGINES]
            self.assertEqual(summarize(a)["paired_cases"],0)
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(T))
    if not result.wasSuccessful(): raise SystemExit(1)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="cmd",required=True)
    w=sub.add_parser("worker"); w.add_argument("wav"); w.add_argument("midi")
    r=sub.add_parser("run"); r.add_argument("engine",choices=ENGINES)
    s=sub.add_parser("summarize"); s.add_argument("directory")
    sub.add_parser("self-test")
    args=p.parse_args()
    if args.cmd=="worker": basic_worker(args.wav,args.midi)
    elif args.cmd=="run": run(args.engine)
    elif args.cmd=="self-test": self_test()
    else:
        reports=[json.loads(p.read_text()) for p in Path(args.directory).rglob("*.json") if p.name in {e+".json" for e in ENGINES}]
        summary=summarize(reports)
        save(Path("results/paired-summary.json"),summary)
        print(json.dumps(summary,indent=2,allow_nan=False))
        if summary["paired_cases"]!=12: raise SystemExit(1)
