import json
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import gui

class GUIContract(unittest.TestCase):
    def test_progress(self):
        self.assertEqual(gui.parse_progress('{"stage":"separate","done":2,"total":4}'),("separate",2,4))
    def test_bad_progress(self):
        for line in ('pip install','null','[]','{"stage":"raw","done":true,"total":2}','{"stage":"raw","done":3,"total":2}','{"stage":"unknown","done":1,"total":2}'):
            self.assertIsNone(gui.parse_progress(line))
    def test_command_spaces(self):
        cmd=gui.build_command(Path("my audio.wav"),Path("my output"),"transkun",True)
        self.assertEqual(cmd[-1],"--separate")
        self.assertIn("my audio.wav",cmd)
        self.assertIn("my output",cmd)
        self.assertIn("transkun",cmd)
    def test_all_stems_command(self):
        cmd=gui.build_command("input.wav","output","transkun",False,True)
        self.assertEqual(cmd[-1],"--all-stems")
        self.assertNotIn("--separate",cmd)
    def test_all_stems_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"raw.mid").touch()
            (p/"separated.mid").touch()
            names=("piano","vocals","drums","bass","guitar","other")
            r={"outputs":{"raw":{"notes":1,"cc64_events":0},"separated":{"notes":1,"cc64_events":0}},
               "separation":{"stems":{n:{} for n in names}}}
            (p/"report.json").write_text(json.dumps(r))
            for n in names: (p/(n+".wav")).touch()
            self.assertIn("6 WAV stems",gui.read_result(p,expect_all=True))
            (p/"other.wav").unlink()
            with self.assertRaises(ValueError): gui.read_result(p,expect_all=True)
    def test_audio_only_command(self):
        cmd=gui.build_command("a.wav","out",None,False,False,True)
        self.assertIn("--audio-only",cmd)
        self.assertNotIn("--engine",cmd)
    def test_audio_only_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            names=("piano","vocals","drums","bass","guitar","other")
            (p/"report.json").write_text(json.dumps({"mode":"separation-only","separation":{"stems":{n:{} for n in names}}}))
            for n in names: (p/(n+".wav")).touch()
            self.assertIn("No MIDI",gui.read_result(p,audio_only=True))
            (p/"raw.mid").touch()
            with self.assertRaises(ValueError): gui.read_result(p,audio_only=True)
    def test_bad_engine(self):
        with self.assertRaises(ValueError): gui.build_command("a","b","unknown",False)
    def test_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"raw.mid").touch()
            (p/"report.json").write_text(json.dumps({"outputs":{"raw":{"notes":83,"cc64_events":30}}}))
            self.assertIn("83 notes",gui.read_result(p))
            (p/"raw.mid").unlink()
            with self.assertRaises(ValueError): gui.read_result(p)
    def test_window(self):
        import tkinter as tk
        root=tk.Tk()
        try:
            app=gui.App(root)
            root.update()
            self.assertEqual(str(app.start.cget("state")),"normal")
            self.assertEqual(str(app.open.cget("state")),"disabled")
            app.check_audio.invoke()
            self.assertEqual(str(app.combo.cget("state")),"disabled")
            app.check_audio.invoke()
            self.assertEqual(str(app.combo.cget("state")),"readonly")
            app.q.put(("line",'{"stage":"raw","done":1,"total":2}'))
            app.poll()
            self.assertIn("Recognizing original",app.status.get())
            self.assertEqual(float(app.bar.cget("value")),1)
            app.busy=True
            app.q.put(("error","fixture failure"))
            app.poll()
            self.assertFalse(app.busy)
            self.assertEqual(str(app.start.cget("state")),"normal")
            self.assertEqual(str(app.combo.cget("state")),"readonly")
            self.assertEqual(str(app.check_all.cget("state")),"normal")
            self.assertEqual(app.status.get(),"fixture failure")
            self.assertEqual(str(app.open.cget("state")),"disabled")
        finally: root.destroy()

if __name__=="__main__": unittest.main(verbosity=2)
