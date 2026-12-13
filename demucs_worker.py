"""Demucs 4.0.1 CPU worker: export unscaled float32 estimates for shared gain.
Inference normalization follows the pinned v4.0.1 demucs/separate.py.
No monkeypatches, no changes to installed packages.
"""
import importlib.metadata as md
from pathlib import Path
import sys

def separate(input_path,folder):
    import numpy as np
    import soundfile as sf
    import torch
    from demucs.pretrained import get_model
    from demucs.apply import apply_model
    if md.version("demucs")!="4.0.1":
        raise RuntimeError("This worker requires demucs==4.0.1")
    a,sr=sf.read(input_path,dtype="float32",always_2d=True)
    if sr!=44100 or a.shape[1]!=2 or not len(a) or not np.isfinite(a).all():
        raise ValueError("Expected finite nonempty 44.1 kHz stereo input")
    names={"piano","vocals","drums","bass","guitar","other"}
    wav=torch.from_numpy(a.T.copy())
    ref=wav.mean(0)
    mean,std=ref.mean(),ref.std()
    if not torch.isfinite(std) or std.item()<=1e-8:
        raise ValueError("Demucs normalization undefined for near-constant mono reference")
    model=get_model("htdemucs_6s").cpu().eval()
    if set(model.sources)!=names or model.samplerate!=sr or model.audio_channels!=2:
        raise ValueError("Unexpected model contract")
    with torch.inference_mode():
        estimates=apply_model(model,((wav-mean)/std)[None],device="cpu",
            shifts=0,split=True,overlap=.25,progress=True,num_workers=0,segment=7)[0]
        estimates=estimates*std+mean
    if tuple(estimates.shape)!=(6,2,len(a)) or not torch.isfinite(estimates).all():
        raise ValueError("Unexpected Demucs output")
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=False)
    for name,stem in zip(model.sources,estimates):
        sf.write(folder/(name+".wav"),stem.detach().cpu().numpy().T,sr,subtype="FLOAT")

if __name__=="__main__":
    if len(sys.argv)!=3: raise SystemExit("Usage: demucs_worker.py INPUT OUTPUT_FOLDER")
    separate(Path(sys.argv[1]),Path(sys.argv[2]))
