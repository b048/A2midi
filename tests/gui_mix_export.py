"""GUI equal-level WAV export: actual subprocess, nearest-integer PCM and recovery."""
import json,sys,tempfile,tkinter as tk,wave
from pathlib import Path
from unittest.mock import patch
import numpy as np
from gui_viewer_recovery import gui,fixture,snapshot,await_idle,publish,NAMES

def main():
    with tempfile.TemporaryDirectory() as tmp:
        rootdir=Path(tmp);folder=rootdir/"audio & results";fixture(folder);before=snapshot(folder)
        root=tk.Tk();app=gui.App(root)
        try:
            app.check_audio.invoke();root.update()
            assert str(app.export_mix.cget("state"))=="disabled"
            publish(root,app,folder,Path(sys.executable))
            assert str(app.export_mix.cget("state"))=="normal"
            with patch("gui.filedialog.asksaveasfilename",return_value=""),patch("gui.subprocess.run") as run:
                app.export_mix.invoke();run.assert_not_called();assert not app.busy
            out=rootdir/"equal mix.wav"
            with patch("gui.filedialog.asksaveasfilename",return_value=str(out)):
                app.export_mix.invoke();assert app.busy
                assert str(app.export_mix.cget("state"))=="disabled"
                ticks=await_idle(root,app)
            assert str(app.export_mix.cget("state"))=="normal"
            assert app.status.get().startswith("Equal-level WAV saved:")
            arrays=[]
            for n in NAMES:
                with wave.open(str(folder/(n+".wav")),"rb") as f:
                    arrays.append(np.frombuffer(f.readframes(f.getnframes()),dtype="<i2").astype(np.int64))
            with wave.open(str(out),"rb") as f:
                assert (f.getnframes(),f.getframerate(),f.getnchannels(),f.getsampwidth())==(4410,44100,2,2)
                actual=np.frombuffer(f.readframes(4410),dtype="<i2")
            # Integer-domain oracle: six times the output must lie within
            # three units of the exact sum. At exact half ties either nearest
            # integer is valid; everywhere else the nearest integer is unique.
            total=np.sum(arrays,axis=0,dtype=np.int64)
            assert actual.shape==total.shape
            residual=np.abs(6*actual.astype(np.int64)-total)
            assert np.all(residual<=3), f"Non-nearest PCM samples: {np.count_nonzero(residual>3)}"
            half_ties=int(np.count_nonzero(total%6==3))
            saved=out.read_bytes()
            with patch("gui.filedialog.asksaveasfilename",return_value=str(out)),patch("gui.subprocess.run") as run:
                app.export_mix.invoke();run.assert_not_called();assert not app.busy
            assert out.read_bytes()==saved and "never overwritten" in app.status.get()
            app.viewer_env=folder/"missing-python.exe";bad=rootdir/"failed.wav"
            with patch("gui.filedialog.asksaveasfilename",return_value=str(bad)),patch("gui.subprocess.run") as run:
                app.export_mix.invoke();await_idle(root,app);run.assert_not_called()
            assert not bad.exists() and "conversion retained" in app.status.get()
            assert app.output==folder and str(app.export_mix.cget("state"))=="normal"
            assert snapshot(folder)==before
            print(json.dumps({"gui_wav_export":"PASS","actual_subprocess":True,"nearest_pcm":True,"half_tie_samples":half_ties,"max_scaled_residual":int(residual.max()),"cancel":True,"no_overwrite":True,"missing_env_recovery":True,"source_hashes_unchanged":True,"event_loop_ticks":ticks,"physical_dialog":False}))
        finally:root.destroy()
if __name__=="__main__":main()
