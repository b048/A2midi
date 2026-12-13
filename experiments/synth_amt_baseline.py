"""Frozen original synth fixture: Basic Pitch ONNX baseline, no instrument-ID claim."""
import hashlib
import importlib.metadata as md
import json
from pathlib import Path
import subprocess
import sys
import time
import numpy as np
import soundfile as sf
import pretty_midi as pm
from mir_eval.transcription import precision_recall_f1_overlap
from synth_sfx_fixture import fixture,RATE,digest

ROOT=Path("work/synth_amt")
OUT=Path("results/synth_amt/report.json")
EXPECTED="f5fb0200711864f80b5225c4b6ddad1e1f4e1222cbb245a307d90721028f14f7"
MODEL="2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec"

def score(ref,pred,offset_ratio):
    if not ref or not pred:
        return {"ref":len(ref),"pred":len(pred),"precision":0. if pred or ref else None,
                "recall":0. if pred or ref else None,"f1":0. if pred or ref else None}
    def arrays(ns):
        return (np.array([[n["start"],n["end"]] for n in ns]),
                np.array([440*2**((n["pitch"]-69)/12) for n in ns]))
    ri,rp=arrays(ref);pi,pp=arrays(pred)
    p,r,f,_=precision_recall_f1_overlap(ri,rp,pi,pp,onset_tolerance=.05,
        pitch_tolerance=50.,offset_ratio=offset_ratio)
    return {"ref":len(ref),"pred":len(pred),"precision":float(p),"recall":float(r),"f1":float(f)}

def main():
    import basic_pitch
    weights=Path(basic_pitch.__file__).parent/"saved_models/icassp_2022/nmp.onnx"
    h=hashlib.sha256(weights.read_bytes()).hexdigest()
    assert h==MODEL,"Unexpected model"
    stems,mix,notes,events=fixture()
    assert digest(mix)==EXPECTED,"Frozen fixture changed"
    assert score(notes,notes,None)["f1"]==1.
    assert score(notes,[],None)["f1"]==0.
    assert score(notes,[dict(n,pitch=n["pitch"]+12) for n in notes],None)["f1"]<1.
    ROOT.mkdir(parents=True,exist_ok=True);OUT.parent.mkdir(parents=True,exist_ok=True)
    report={"scope":"single deterministic synthetic clip; no instrument identity evaluation, no SFX event recognition, no generalization claim",
            "fixture_sha256":EXPECTED,"model_sha256":h,"engine_version":md.version("basic-pitch"),
            "onnxruntime":md.version("onnxruntime"),"cases":{}}
    cases=[("lead",stems["synth_lead"],["synth_lead"]),
           ("pad",stems["synth_pad"],["synth_pad"]),
           ("synth_combined",stems["synth_lead"]+stems["synth_pad"],["synth_lead","synth_pad"]),
           ("mixture",mix,["synth_lead","synth_pad","interference"])]
    for name,a,labels in cases:
        wav=ROOT/(name+".wav");mid=ROOT/(name+".mid")
        sf.write(wav,a,RATE,subtype="PCM_16")
        t=time.monotonic()
        subprocess.run([sys.executable,"a2midi.py","_basic_worker",str(wav),str(mid)],check=True,timeout=120)
        elapsed=time.monotonic()-t
        m=pm.PrettyMIDI(str(mid))
        pred=[{"start":n.start,"end":n.end,"pitch":n.pitch} for i in m.instruments if not i.is_drum for n in i.notes]
        ref=[n for n in notes if n["source"] in labels]
        item={"input_sha256":hashlib.sha256(wav.read_bytes()).hexdigest(),"cold_wall_seconds":elapsed,
              "onset":score(ref,pred,None),"onset_offset":score(ref,pred,.2)}
        if name=="mixture":
            item["synth_target_only_no_identity"]=score([n for n in ref if n["source"]!="interference"],pred,None)
        report["cases"][name]=item
        OUT.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,indent=2,allow_nan=False),flush=True)

if __name__=="__main__":main()
