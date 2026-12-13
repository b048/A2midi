"""Actual Windows GUI audio-only path on original generated mixture."""
import hashlib,json,sys,time,tkinter as tk
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import gui

def main():
    source=Path(sys.argv[1]).resolve(strict=True)
    root=tk.Tk();app=gui.App(root);seen=[]
    app.status.trace_add("write",lambda *_:seen.append(app.status.get()))
    try:
        app.src.set(str(source));app.check_audio.invoke();root.update()
        assert not app.engine.get() and str(app.combo.cget("state"))=="disabled"
        t=time.monotonic();app.start.invoke()
        assert app.busy and str(app.check_audio.cget("state"))=="disabled"
        ticks=0
        while app.busy and time.monotonic()-t<600:
            root.update();ticks+=1;time.sleep(.05)
        assert not app.busy and app.output is not None,app.status.get()
        assert "No MIDI" in app.result.get() and ticks>1
        assert str(app.combo.cget("state"))=="disabled"
        assert str(app.check_audio.cget("state"))=="normal"
        assert float(app.bar.cget("value"))==2
        assert not any("Recognizing" in x for x in seen)
        p=app.output;r=json.loads((p/"report.json").read_text())
        names={"piano","vocals","drums","bass","guitar","other"}
        assert r["mode"]=="separation-only"
        assert set(x.name for x in p.iterdir())=={"report.json"}|{n+".wav" for n in names}
        for n in names:
            meta=r["separation"]["stems"][n]
            assert meta["frames"]==8*44100 and meta["sha256"]==hashlib.sha256((p/(n+".wav")).read_bytes()).hexdigest()
        assert r["input_sha256"]==hashlib.sha256(source.read_bytes()).hexdigest()
        print(json.dumps({"gui_audio_only":"PASS","ticks":ticks,"wall_seconds":time.monotonic()-t,"separation_seconds":r["separation"]["seconds"],"stages":seen},indent=2))
    finally:root.destroy()
if __name__=="__main__":main()
