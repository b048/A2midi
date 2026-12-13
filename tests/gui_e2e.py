"""Exercise the actual Tk start button, subprocess, model, and result display."""
import hashlib
import json
from pathlib import Path
import sys
import time
import tkinter as tk
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import gui

def main():
    source=Path(sys.argv[1]).resolve(strict=True)
    root=tk.Tk()
    app=gui.App(root)
    seen=[]
    app.status.trace_add("write",lambda *_:seen.append(app.status.get()))
    try:
        app.src.set(str(source))
        app.engine.set(next(k for k,v in gui.ENGINES.items() if v=="transkun"))
        app.sep.set(False)
        app.all_stems.set("--all-stems" in sys.argv[2:])
        root.update()
        t=time.monotonic()
        app.start.invoke()
        assert app.busy,"Start button did not launch"
        assert str(app.start.cget("state"))=="disabled"
        assert str(app.check_all.cget("state"))=="disabled"
        ticks=0
        while app.busy and time.monotonic()-t<600:
            root.update()
            ticks+=1
            time.sleep(.05)
        assert not app.busy,"GUI conversion timed out (runner cleanup required)"
        assert app.output is not None,app.status.get()
        assert app.status.get().startswith("Completed.")
        assert str(app.start.cget("state"))=="normal"
        assert str(app.open.cget("state"))=="normal"
        assert ticks>1,"No responsive event loop observed"
        assert any("Recognizing original" in s for s in seen),seen
        assert float(app.bar.cget("value"))==float(app.bar.cget("maximum"))
        p=app.output
        report=json.loads((p/"report.json").read_text(encoding="utf-8"))
        raw=report["outputs"]["raw"]
        assert raw["notes"]>0 and raw["cc64_events"]>0
        assert raw["sha256"]==hashlib.sha256((p/"raw.mid").read_bytes()).hexdigest()
        assert report["input_sha256"]==hashlib.sha256(source.read_bytes()).hexdigest()
        assert str(raw["notes"])+" notes" in app.result.get()
        if app.all_stems.get():
            names={"piano","vocals","drums","bass","guitar","other"}
            assert "6 WAV stems" in app.result.get()
            assert set(report["separation"]["stems"])==names
            for n in names:
                meta=report["separation"]["stems"][n]
                assert meta["sha256"]==hashlib.sha256((p/(n+".wav")).read_bytes()).hexdigest()
                assert meta["frames"]==15*44100 and meta["channels"]==2 and meta["sample_rate"]==44100
            assert "separated" in report["outputs"]
            assert any("Separating audio stems" in s for s in seen)
            assert str(app.audition.cget("state"))=="normal"
            before={n:hashlib.sha256((p/(n+".wav")).read_bytes()).hexdigest() for n in names}
            with patch("gui.os.startfile") as opener:
                app.audition.invoke()
                assert app.busy
                vt=time.monotonic()
                while app.busy and time.monotonic()-vt<60:
                    root.update()
                    time.sleep(.05)
                assert not app.busy, "Viewer timed out"
                assert app.status.get().startswith("Local stem audition opened."),app.status.get()
                opener.assert_called_once()
                viewer=Path(opener.call_args.args[0])
                assert viewer.is_file() and viewer.parent==p
                assert viewer.read_text(encoding="utf-8").count("<audio controls")==6
            assert before=={n:hashlib.sha256((p/(n+".wav")).read_bytes()).hexdigest() for n in names}
            assert app.output==p and str(app.audition.cget("state"))=="normal"
            print("GUI_STEM_VIEWER_PASS",flush=True)
        else:
            assert str(app.audition.cget("state"))=="disabled"
        print(json.dumps({"all_stems":app.all_stems.get(),"gui_e2e":"PASS","event_loop_ticks":ticks,"wall_seconds":time.monotonic()-t,
                          "observed_stages":seen,"raw_notes":raw["notes"],"cc64":raw["cc64_events"],
                          "model_seconds":raw["seconds"]},indent=2),flush=True)
    finally:
        root.destroy()

if __name__=="__main__":
    main()
