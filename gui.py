"""Local Windows desktop prototype; model setup and inference run outside Tk thread."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import uuid
import time
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

ROOT=Path(__file__).resolve().parent
STAGES={"normalize":"Preparing audio","raw":"Recognizing original audio","separate":"Separating audio stems","separated":"Recognizing separated piano","complete":"Conversion complete"}
ENGINES={"High accuracy — Transkun":"transkun","Lightweight — Basic Pitch":"basic-pitch"}

def parse_progress(line):
    try:
        x=json.loads(line)
        if not isinstance(x,dict): return None
        stage=x.get("stage")
        done,total=x.get("done"),x.get("total")
        if stage not in STAGES or type(done)!=int or type(total)!=int or not 0<=done<=total or total not in (2,4): return None
        return stage,done,total
    except (ValueError,TypeError): return None

def build_command(source,output,engine,separate,all_stems=False,audio_only=False):
    if audio_only:
        return [sys.executable,str(ROOT/"start_windows.py"),"--audio-only","--input",str(source),"--out",str(output)]
    if engine not in ENGINES.values(): raise ValueError("Select an engine")
    args=[sys.executable,str(ROOT/"start_windows.py"),"--engine",engine,"--input",str(source),"--out",str(output)]
    if all_stems: args.append("--all-stems")
    elif separate: args.append("--separate")
    return args

def viewer_python(cmd):
    if "--audio-only" in cmd:
        folder="demucs-only"
    elif "--all-stems" in cmd:
        engine=cmd[cmd.index("--engine")+1]
        if engine not in ENGINES.values(): raise ValueError("Unknown viewer environment")
        folder=engine+"-demucs"
    else:
        return None
    return ROOT/".venvs"/folder/"Scripts"/"python.exe"

def generate_viewer(output,python,mixer=False):
    if not python.is_file():
        raise FileNotFoundError("Existing separation environment not found; no dependencies installed.")
    prefix,script=("stem-mixer-","stem_mixer.py") if mixer else ("stem-audition-","stem_viewer.py")
    out=output/(prefix+uuid.uuid4().hex+".html")
    subprocess.run([str(python),str(ROOT/script),str(output),"--out",str(out)],
                   check=True,capture_output=True,text=True,encoding="utf-8",errors="replace")
    if not out.is_file(): raise RuntimeError("Viewer output missing")
    return out

def read_result(output,expect_all=False,audio_only=False):
    p=Path(output)
    r=json.loads((p/"report.json").read_text(encoding="utf-8"))
    if audio_only:
        names=("piano","vocals","drums","bass","guitar","other")
        stems=r.get("separation",{}).get("stems",{})
        if r.get("mode")!="separation-only" or set(stems)!=set(names): raise ValueError("Audio-only report incomplete")
        if any(not (p/(n+".wav")).is_file() for n in names) or any(p.glob("*.mid")): raise ValueError("Unexpected audio-only files")
        return "6 WAV stems: piano, vocals, drums, bass, guitar, other\nNo MIDI conversion. Other may include synth/effects."
    items=[]
    for name in ("raw","separated"):
        if name in r["outputs"]:
            info=r["outputs"][name]
            if not (p/(name+".mid")).is_file(): raise ValueError("MIDI output missing")
            items.append(f"{name}: {info['notes']} notes | {info['cc64_events']} pedal events")
    if not items or "raw" not in r["outputs"]: raise ValueError("Raw result missing")
    stems=r.get("separation",{}).get("stems")
    if expect_all or stems is not None:
        names=("piano","vocals","drums","bass","guitar","other")
        if not isinstance(stems,dict) or set(stems)!=set(names): raise ValueError("Six-stem report incomplete")
        if "separated" not in r["outputs"]: raise ValueError("Separated MIDI missing")
        if any(not (p/(n+".wav")).is_file() for n in names): raise ValueError("Stem audio missing")
        items.append("6 WAV stems: piano, vocals, drums, bass, guitar, other")
        items.append("Other may include synth/effects; not isolated synth.")
    return "\n".join(items)

class App:
    def __init__(self,root):
        self.root=root
        root.title("A2midi — local piano transcription")
        root.geometry("780x720"); root.minsize(640,660)
        root.configure(bg="#131720")
        self.q=queue.Queue(); self.busy=False; self.started=0; self.output=None; self.viewer_env=None
        self.src=tk.StringVar(); self.engine=tk.StringVar(value="")
        self.sep=tk.BooleanVar(value=False); self.all_stems=tk.BooleanVar(value=False); self.audio_only=tk.BooleanVar(value=False)
        self.status=tk.StringVar(value="Select audio and an engine to start.")
        self.result=tk.StringVar(value="No conversion yet.")
        self.elapsed=tk.StringVar(value="Elapsed: —")
        style=ttk.Style(root); style.theme_use("clam")
        style.configure(".",background="#131720",foreground="#e5e7eb",fieldbackground="#222938",font=("Segoe UI",10))
        style.configure("TButton",padding=8,background="#293548")
        style.map("TButton",background=[("active","#344966"),("disabled","#202633")])
        style.configure("TCombobox",fieldbackground="#222938",selectbackground="#222938",selectforeground="#e5e7eb")
        style.configure("Horizontal.TProgressbar",background="#20b8a6",troughcolor="#293548")
        panel=ttk.Frame(root,padding=20); panel.pack(fill="both",expand=True); panel.columnconfigure(0,weight=1)
        ttk.Label(panel,text="A2midi",font=("Segoe UI",24,"bold")).grid(row=0,column=0,sticky="w")
        ttk.Label(panel,text="Piano audio → expressive MIDI  •  Local processing").grid(row=1,column=0,sticky="w",pady=(0,16))
        f=ttk.Frame(panel); f.grid(row=2,column=0,sticky="ew"); f.columnconfigure(0,weight=1)
        self.entry=ttk.Entry(f,textvariable=self.src); self.entry.grid(row=0,column=0,sticky="ew")
        self.browse=ttk.Button(f,text="Choose audio",command=self.choose); self.browse.grid(row=0,column=1,padx=(8,0))
        self.combo=ttk.Combobox(panel,textvariable=self.engine,values=list(ENGINES),state="readonly"); self.combo.grid(row=3,column=0,sticky="ew",pady=(10,4))
        options=ttk.Frame(panel); options.grid(row=4,column=0,sticky="ew")
        self.check=ttk.Checkbutton(options,text="Extract piano (Demucs) — keep original MIDI too",variable=self.sep); self.check.pack(anchor="w")
        self.check_all=ttk.Checkbutton(options,text="Export all six audio stems (includes piano MIDI conversion)",variable=self.all_stems); self.check_all.pack(anchor="w")
        self.check_audio=ttk.Checkbutton(options,text="Audio separation only (no MIDI engine required)",variable=self.audio_only,command=self.sync_mode); self.check_audio.pack(anchor="w")
        self.start=ttk.Button(panel,text="Install / reuse engine and convert",command=self.launch); self.start.grid(row=5,column=0,sticky="ew",pady=12)
        ttk.Label(panel,textvariable=self.status,wraplength=650).grid(row=6,column=0,sticky="w")
        self.bar=ttk.Progressbar(panel,mode="indeterminate"); self.bar.grid(row=7,column=0,sticky="ew",pady=6)
        ttk.Label(panel,textvariable=self.elapsed).grid(row=8,column=0,sticky="w")
        ttk.Label(panel,textvariable=self.result,wraplength=650).grid(row=9,column=0,sticky="w",pady=8)
        self.open=ttk.Button(panel,text="Open results folder",command=self.open_result,state="disabled"); self.open.grid(row=10,column=0,sticky="ew")
        players=ttk.Frame(panel); players.grid(row=11,column=0,sticky="ew",pady=(4,0)); players.columnconfigure(0,weight=1); players.columnconfigure(1,weight=1)
        self.audition=ttk.Button(players,text="Individual stems / waveforms",command=self.launch_viewer,state="disabled"); self.audition.grid(row=0,column=0,sticky="ew",padx=(0,4))
        self.mixer=ttk.Button(players,text="Sync mixer (≤60s)",command=self.launch_mixer,state="disabled"); self.mixer.grid(row=0,column=1,sticky="ew")
        self.export_mix=ttk.Button(players,text="Export equal-level mix WAV (all lengths)",command=self.launch_export,state="disabled"); self.export_mix.grid(row=1,column=0,columnspan=2,sticky="ew",pady=(4,0))
        self.log=tk.Text(panel,height=5,bg="#0d1119",fg="#aab7cc",insertbackground="white",wrap="word",state="disabled",font=("Consolas",9))
        self.log.grid(row=12,column=0,sticky="nsew",pady=(8,0)); panel.rowconfigure(12,weight=1)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(100,self.poll)
    def sync_mode(self):
        if self.busy: return
        audio=self.audio_only.get()
        self.combo.configure(state="disabled" if audio else "readonly")
        for w in (self.check,self.check_all): w.configure(state="disabled" if audio else "normal")
        self.start.configure(text="Separate audio" if audio else "Install / reuse engine and convert")
    def choose(self):
        x=filedialog.askopenfilename(filetypes=[("Audio","*.wav *.flac")])
        if x: self.src.set(x)
    def launch(self):
        if self.busy: return
        src=Path(self.src.get())
        if not src.is_file() or src.suffix.lower() not in (".wav",".flac"):
            messagebox.showerror("Input","Choose an existing WAV or FLAC file."); return
        engine=ENGINES.get(self.engine.get())
        if not engine and not self.audio_only.get(): messagebox.showerror("Engine","Select an engine."); return
        output=ROOT/"outputs"/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        try: cmd=build_command(src.resolve(),output,engine,self.sep.get(),self.all_stems.get(),self.audio_only.get())
        except ValueError as e: messagebox.showerror("Error",str(e)); return
        self.busy=True; self.started=time.monotonic(); self.output=None; self.viewer_env=None
        self.result.set("No result for this run yet.")
        self.status.set("Preparing or reusing local dependencies (first run may download models).")
        self.bar.configure(mode="indeterminate"); self.bar.start(12)
        for w in (self.entry,self.browse,self.combo,self.check,self.check_all,self.check_audio,self.start,self.open,self.audition,self.mixer,self.export_mix): w.configure(state="disabled")
        threading.Thread(target=self.worker,args=(cmd,output),daemon=True).start()
    def worker(self,cmd,output):
        try:
            env=dict(os.environ,PYTHONUNBUFFERED="1",PYTHONIOENCODING="utf-8")
            with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",env=env) as proc:
                for line in proc.stdout: self.q.put(("line",line.rstrip()))
                rc=proc.wait()
            if rc: raise RuntimeError(f"Conversion exited with code {rc}; see log.")
            self.q.put(("done",(output,read_result(output,expect_all="--all-stems" in cmd,audio_only="--audio-only" in cmd),viewer_python(cmd))))
        except Exception as e: self.q.put(("error",str(e)))
    def poll(self):
        # Bound UI work per tick even when pip emits large logs.
        for _ in range(150):
            try: kind,value=self.q.get_nowait()
            except queue.Empty: break
            if kind=="line":
                p=parse_progress(value)
                if p:
                    stage,done,total=p
                    self.status.set(STAGES[stage]+f" ({done}/{total} stages)")
                    self.bar.stop(); self.bar.configure(mode="determinate",maximum=total,value=done)
                else:
                    self.log.configure(state="normal"); self.log.insert("end",value+"\n")
                    if int(self.log.index("end-1c").split(".")[0])>500: self.log.delete("1.0","100.0")
                    self.log.see("end"); self.log.configure(state="disabled")
            elif kind=="done":
                self.output,summary,self.viewer_env=value
                self.result.set(summary); self.status.set("Completed. Original and separated results remain distinct.")
                self.finish()
                # ttk.stop() resets the progress value on some Tk builds.
                self.bar.configure(mode="determinate",value=float(self.bar.cget("maximum")))
                self.open.configure(state="normal")
                self.audition.configure(state="normal" if self.viewer_env else "disabled")
                self.mixer.configure(state="normal" if self.viewer_env else "disabled")
                self.export_mix.configure(state="normal" if self.viewer_env else "disabled")
            elif kind in ("viewer_done","viewer_error","mixer_done","mixer_error"):
                self.finish(); self.open.configure(state="normal"); self.audition.configure(state="normal"); self.mixer.configure(state="normal"); self.export_mix.configure(state="normal")
                if kind in ("viewer_done","mixer_done"):
                    self.bar.configure(mode="determinate",value=float(self.bar.cget("maximum")))
                    try:
                        os.startfile(str(value))
                        self.status.set("Local synchronized mixer opened. HTML contains audio." if kind=="mixer_done" else "Local stem audition opened. Audio unchanged.")
                    except OSError as e: self.status.set(f"Viewer saved but could not open: {e}")
                else: self.status.set(f"Viewer failed; conversion retained: {value}")
            elif kind in ("export_done","export_error"):
                self.finish(); self.open.configure(state="normal"); self.audition.configure(state="normal"); self.mixer.configure(state="normal"); self.export_mix.configure(state="normal")
                if kind=="export_done":
                    self.bar.configure(mode="determinate",value=float(self.bar.cget("maximum")))
                    self.status.set(f"Equal-level WAV saved: {value}")
                else: self.status.set(f"WAV export failed; conversion retained: {value}")
            elif kind=="error":
                self.status.set(value); self.finish()
        if self.busy: self.elapsed.set(f"Elapsed: {time.monotonic()-self.started:.1f}s | ETA unavailable")
        self.root.after(100,self.poll)
    def finish(self):
        self.busy=False; self.bar.stop()
        for w in (self.entry,self.browse,self.check,self.check_all,self.check_audio,self.start): w.configure(state="normal")
        self.sync_mode()
    def launch_mixer(self):
        if self.busy or not self.output or not self.viewer_env: return
        if not messagebox.askyesno("Local synchronized mixer","This creates a local HTML containing all six audio stems (up to 60 seconds). Do not share it unless authorized to share the audio. Continue?"):
            return
        self.launch_viewer(mixer=True)
    def launch_viewer(self,mixer=False):
        if self.busy or not self.output or not self.viewer_env: return
        self.busy=True; self.started=time.monotonic()
        self.status.set("Checking stems and preparing local synchronized mixer…" if mixer else "Checking stem hashes and preparing local waveforms…")
        self.bar.configure(mode="indeterminate"); self.bar.start(12)
        for w in (self.entry,self.browse,self.combo,self.check,self.check_all,self.check_audio,self.start,self.open,self.audition,self.mixer,self.export_mix):
            w.configure(state="disabled")
        threading.Thread(target=self.viewer_worker,args=(self.output,self.viewer_env,mixer),daemon=True).start()
    def viewer_worker(self,output,python,mixer=False):
        prefix="mixer" if mixer else "viewer"
        try: self.q.put((prefix+"_done",generate_viewer(output,python,mixer)))
        except subprocess.CalledProcessError as e:
            self.q.put((prefix+"_error",(e.stderr or str(e))[-500:]))
        except Exception as e: self.q.put((prefix+"_error",str(e)))
    def launch_export(self):
        if self.busy or not self.output or not self.viewer_env: return
        name=filedialog.asksaveasfilename(title="Export equal-level WAV (1/6 master gain)",initialdir=str(self.output),initialfile="mix.wav",defaultextension=".wav",filetypes=[("WAV audio","*.wav")])
        if not name: return
        out=Path(name).absolute()
        if out.exists() or out.is_symlink():
            self.status.set("WAV export refused: choose a new file; existing files are never overwritten."); return
        self.busy=True; self.started=time.monotonic()
        self.status.set("Checking stem hashes and exporting equal-level WAV (not the browser mixer settings)…")
        self.bar.configure(mode="indeterminate"); self.bar.start(12)
        for w in (self.entry,self.browse,self.combo,self.check,self.check_all,self.check_audio,self.start,self.open,self.audition,self.mixer,self.export_mix): w.configure(state="disabled")
        threading.Thread(target=self.export_worker,args=(self.output,self.viewer_env,out),daemon=True).start()
    def export_worker(self,output,python,out):
        try:
            if not python.is_file(): raise FileNotFoundError("Existing separation environment not found; no dependencies installed.")
            subprocess.run([str(python),str(ROOT/"stem_mix_export.py"),str(output),"--out",str(out)],check=True,capture_output=True,text=True,encoding="utf-8",errors="replace")
            if not out.is_file(): raise RuntimeError("WAV output missing")
            self.q.put(("export_done",out))
        except subprocess.CalledProcessError as e:
            self.q.put(("export_error",(e.stderr or str(e))[-500:]))
        except Exception as e: self.q.put(("export_error",str(e)))
    def open_result(self):
        if self.output and self.output.is_dir(): os.startfile(str(self.output))
    def close(self):
        if self.busy:
            messagebox.showinfo("Running","Wait for the current local conversion to finish before closing.")
            return
        self.root.destroy()

def main():
    root=tk.Tk(); App(root); root.mainloop()
if __name__=="__main__": main()
