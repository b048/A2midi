"""Actual GUI mixer subprocess, consent and recovery; original generated fixtures."""
import json,sys,tempfile,tkinter as tk
from pathlib import Path
from unittest.mock import patch
from gui_viewer_recovery import gui,fixture,snapshot,await_idle,publish

def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)/"audio & results";fixture(folder);before=snapshot(folder)
        root=tk.Tk();app=gui.App(root)
        try:
            app.check_audio.invoke();root.update()
            assert str(app.mixer.cget("state"))=="disabled"
            publish(root,app,folder,Path(sys.executable))
            assert str(app.mixer.cget("state"))=="normal"
            with patch("gui.messagebox.askyesno",return_value=False) as ask,patch("gui.subprocess.run") as run:
                app.mixer.invoke()
                ask.assert_called_once();run.assert_not_called()
                assert not app.busy and not list(folder.glob("*.html"))
            with patch("gui.messagebox.askyesno",return_value=True),patch("gui.os.startfile") as opener:
                app.mixer.invoke();assert app.busy
                assert str(app.mixer.cget("state"))=="disabled"
                ticks=await_idle(root,app)
                opener.assert_called_once()
                p=Path(opener.call_args.args[0])
                assert p.name.startswith("stem-mixer-") and p.parent==folder
                content=p.read_text(encoding="utf-8")
                assert "Six-stem mixer" in content and 'id="payload"' in content
                assert app.status.get().startswith("Local synchronized mixer opened.")
            assert snapshot(folder)==before and str(app.mixer.cget("state"))=="normal"
            with patch("gui.os.startfile") as opener:
                app.audition.invoke();await_idle(root,app)
                opener.assert_called_once()
                q=Path(opener.call_args.args[0])
                assert q!=p and q.read_text(encoding="utf-8").count("<audio controls")==6
            assert snapshot(folder)==before
            app.viewer_env=folder/"missing-python.exe"
            with patch("gui.messagebox.askyesno",return_value=True),patch("gui.os.startfile") as opener:
                app.mixer.invoke();await_idle(root,app)
                opener.assert_not_called()
                assert "Viewer failed; conversion retained" in app.status.get()
            assert app.output==folder and str(app.mixer.cget("state"))=="normal"
            assert len(list(folder.glob("*.html")))==2 and snapshot(folder)==before
            print(json.dumps({"gui_mixer":"PASS","consent_decline":True,"actual_subprocess":True,"individual_viewer_preserved":True,"missing_env_recovery":True,"source_hashes_unchanged":True,"ticks":ticks,"physical_browser_or_audio":False}))
        finally:root.destroy()
if __name__=="__main__":main()
