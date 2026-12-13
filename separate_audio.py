"""Standalone six-stem audio export. No AMT engine or MIDI dependency required."""
import argparse
import importlib.metadata as md
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from a2midi import normalize, separate_all, sha, progress

def export(src,out):
    src=Path(src).resolve(strict=True)
    out=Path(out).absolute()
    if not src.is_file() or src.suffix.lower() not in (".wav",".flac"):
        raise ValueError("Choose an existing WAV or FLAC file")
    if out.exists() or out.is_symlink(): raise FileExistsError("Output already exists: "+str(out))
    if not out.parent.is_dir(): raise ValueError("Output parent must exist")
    with tempfile.TemporaryDirectory(prefix=".a2midi-",dir=out.parent) as tmp:
        stage=Path(tmp); publish=stage/"publish"; publish.mkdir()
        wav=stage/"input.wav"
        progress("normalize",0,2)
        report={"schema":1,"mode":"separation-only","input_sha256":sha(src),
                "separator_version":md.version("demucs"),"audio":normalize(src,wav)}
        report["normalized_sha256"]=sha(wav)
        progress("separate",1,2)
        t=time.monotonic()
        report["separation"]=separate_all(wav,stage/"demucs",publish)
        report["separation"]["seconds"]=time.monotonic()-t
        (publish/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        out.mkdir(exist_ok=False)
        try:
            for p in publish.iterdir(): os.replace(p,out/p.name)
        except BaseException:
            shutil.rmtree(out)
            raise
    progress("complete",2,2)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    try: export(a.input,a.out)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,AssertionError) as exc:
        print("Separation failed:",exc,file=sys.stderr)
        return 1
    print(str(a.out.absolute()))
    return 0

if __name__=="__main__":raise SystemExit(main())
