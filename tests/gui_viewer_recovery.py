"""Windows GUI audition tests with original PCM fixtures, no model inference or installation."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
import wave

import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import gui

NAMES=("piano","vocals","drums","bass","guitar","other")

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def fixture(folder):
    folder.mkdir()
    t=np.arange(4410)/44100
    meta={}
    for i,n in enumerate(NAMES):
        p=folder/(n+".wav")
        a=(np.sin(2*np.pi*(220+i*110)*t)*2000).astype("<i2")
        stereo=np.column_stack((a,a)).astype("<i2")
        with wave.open(str(p),"wb") as f:
            f.setnchannels(2);f.setsampwidth(2);f.setframerate(44100)
            f.writeframes(stereo.tobytes())
        meta[n]={"file":p.name,"sha256":digest(p),"frames":4410,"sample_rate":44100,"channels":2}
    (folder/"report.json").write_text(json.dumps({"mode":"separation-only","separation":{"stems":meta}}),encoding="utf-8")

def snapshot(folder):
    return {p.name:digest(p) for p in folder.iterdir() if p.suffix!=".html"}

def await_idle(root,app):
    t=time.monotonic();ticks=0
    while app.busy and time.monotonic()-t<30:
        root.update();ticks+=1;time.sleep(.025)
    assert not app.busy, "Viewer timeout"
    assert str(app.audition.cget("state"))=="normal"
    assert str(app.open.cget("state"))=="normal"
    assert str(app.combo.cget("state"))=="disabled"
    assert str(app.start.cget("state"))=="normal"
    return ticks

def publish(root,app,folder,python):
    app.busy=True
    app.q.put(("done",(folder,gui.read_result(folder,audio_only=True),python)))
    app.poll()
    assert app.output==folder and "No MIDI" in app.result.get()
    assert str(app.audition.cget("state"))=="normal"

def main():
    cmd=gui.build_command("input.wav","result",None,False,False,True)
    assert gui.viewer_python(cmd)==gui.ROOT/".venvs"/"demucs-only"/"Scripts"/"python.exe"
    assert gui.viewer_python(gui.build_command("a","b","transkun",False)) is None
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)/"audio & results"
        fixture(folder)
        before=snapshot(folder)
        root=tk.Tk();app=gui.App(root)
        try:
            app.check_audio.invoke();root.update()
            assert str(app.audition.cget("state"))=="disabled"
            # The actual viewer subprocess runs with the CI interpreter,
            # which has only the viewer's NumPy dependency installed.
            python=Path(sys.executable)
            publish(root,app,folder,python)
            with patch("gui.os.startfile") as opener:
                app.audition.invoke();assert app.busy
                assert str(app.audition.cget("state"))=="disabled"
                ticks=await_idle(root,app)
                opener.assert_called_once()
                page=Path(opener.call_args.args[0])
                assert page.parent==folder and page.is_file()
                assert page.read_text(encoding="utf-8").count("<audio controls")==6
                assert app.status.get().startswith("Local stem audition opened.")
            assert before==snapshot(folder)
            # OS failure must preserve the generated page and original output.
            with patch("gui.os.startfile",side_effect=OSError("test shell unavailable")) as opener:
                app.audition.invoke();await_idle(root,app)
                opener.assert_called_once()
                second=Path(opener.call_args.args[0])
                assert second!=page and second.is_file()
                assert "Viewer saved but could not open" in app.status.get()
            assert page.is_file() and before==snapshot(folder)
            # Missing environment: fail without starting another subprocess.
            app.viewer_env=folder/"missing-python.exe"
            with patch("gui.os.startfile") as opener,patch("gui.subprocess.run") as launch:
                app.audition.invoke();await_idle(root,app)
                opener.assert_not_called();launch.assert_not_called()
                assert "Viewer failed; conversion retained" in app.status.get()
            assert app.output==folder and before==snapshot(folder)
            # Tamper only with a separate generated test fixture, not the good one.
            bad=Path(tmp)/"tampered fixture";fixture(bad)
            with (bad/"bass.wav").open("ab") as f:f.write(b"test corruption")
            bad_before=snapshot(bad)
            publish(root,app,bad,python)
            with patch("gui.os.startfile") as opener:
                app.audition.invoke();await_idle(root,app)
                opener.assert_not_called()
                assert "Viewer failed; conversion retained" in app.status.get()
                assert "hash mismatch" in app.status.get()
            assert not list(bad.glob("*.html")) and bad_before==snapshot(bad)
            assert before==snapshot(folder)
            print(json.dumps({"gui_audio_only_viewer":"PASS","actual_subprocess":True,
                "event_loop_ticks":ticks,"six_controls":True,"unique_pages":True,
                "missing_env_recovery":True,"shell_error_recovery":True,
                "tamper_rejected":True,"source_hashes_unchanged":True,
                "physical_browser_or_audio":False}),flush=True)
        finally:root.destroy()
if __name__=="__main__":main()
