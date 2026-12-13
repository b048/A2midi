"""Windows entry point; installs only the chosen local engine after confirmation."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import venv
from datetime import datetime

ROOT=Path(__file__).resolve().parent
COMMON=["numpy==1.26.4","scipy==1.12.0","pretty_midi==0.2.10","soundfile==0.13.1"]
PACKAGES={"basic-pitch":["basic-pitch[onnx]==0.4.0","onnxruntime==1.20.1"],"transkun":["transkun==2.0.1"]}
def execute(args):
    subprocess.run([str(x) for x in args],check=True)
def setup(engine,separate=False):
    if sys.version_info[:2]!=(3,11):
        raise RuntimeError("Install Python 3.11 (64-bit) from python.org, then restart START.cmd.")
    folder=ROOT/".venvs"/("demucs-only" if engine is None else engine+("-demucs" if separate else ""))
    python=folder/"Scripts"/"python.exe"
    marker=folder/"ready.json"
    pkgs=([x for x in COMMON if not x.startswith("pretty_midi==")]+["demucs==4.0.1"] if engine is None else COMMON+PACKAGES[engine]+(["demucs==4.0.1"] if separate else []))
    torch=engine is None or engine=="transkun" or separate
    spec={"packages":pkgs,"torch_cpu":torch,"python":"3.11"}
    if python.is_file() and marker.is_file():
        try:
            if json.loads(marker.read_text())==spec:
                execute([python,"-m","pip","check"])
                print("Reusing verified environment:",folder,flush=True)
                return python
        except (ValueError,OSError,subprocess.CalledProcessError):
            pass
    print("Preparing environment:",folder,flush=True)
    marker.unlink(missing_ok=True)
    if not python.is_file(): venv.EnvBuilder(with_pip=True).create(folder)
    if torch:
        execute([python,"-m","pip","install","torch==2.5.1","torchaudio==2.5.1","--index-url","https://download.pytorch.org/whl/cpu"])
    execute([python,"-m","pip","install",*pkgs])
    execute([python,"-m","pip","check"])
    marker.write_text(json.dumps(spec),encoding="utf-8")
    return python

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--engine",choices=PACKAGES)
    p.add_argument("--input",type=Path)
    p.add_argument("--out",type=Path)
    p.add_argument("--separate",action="store_true")
    p.add_argument("--all-stems",action="store_true")
    p.add_argument("--audio-only",action="store_true")
    p.add_argument("--setup-only",action="store_true")
    a=p.parse_args()
    if a.audio_only and (a.engine or a.separate or a.all_stems): p.error("--audio-only cannot be combined with MIDI options")
    if a.engine is None and not a.audio_only:
        choice=input("Choose engine: 1=Basic Pitch (fast), 2=Transkun (piano) [1/2]: ").strip()
        if choice not in ("1","2"): raise ValueError("Choose 1 or 2")
        a.engine={"1":"basic-pitch","2":"transkun"}[choice]
        a.separate=input("Also separate piano with Demucs? [y/N]: ").strip().lower()=="y"
        if input("Install/reuse local model dependencies (internet may be needed)? [y/N]: ").strip().lower()!="y":
            return 0
    if not a.setup_only and a.input is None:
        import tkinter as tk
        from tkinter.filedialog import askopenfilename
        root=tk.Tk(); root.withdraw()
        try: chosen=askopenfilename(filetypes=[("Audio","*.wav *.flac")])
        finally: root.destroy()
        if not chosen: return 0
        a.input=Path(chosen)
    if not a.setup_only and not a.input.is_file(): raise ValueError("Input not found")
    python=setup(a.engine,a.separate or a.all_stems)
    if a.setup_only: return 0
    out=a.out or ROOT/"outputs"/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    out.parent.mkdir(parents=True,exist_ok=True)
    if a.audio_only:
        cmd=[python,ROOT/"separate_audio.py",a.input,"--out",out]
    else:
        cmd=[python,ROOT/"a2midi.py",a.input,"--engine",a.engine,"--out",out]
        if a.all_stems: cmd.append("--all-stems")
        elif a.separate: cmd.append("--separate")
    execute(cmd)
    print("Output:",out)
    return 0

if __name__=="__main__":
    try: raise SystemExit(main())
    except (OSError,ValueError,RuntimeError,subprocess.CalledProcessError) as exc:
        print("A2midi:",exc,file=sys.stderr)
        raise SystemExit(1)
