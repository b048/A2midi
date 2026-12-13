"""Local CLI contract and failure cleanup; no real model required for unit tests."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import a2midi
import pretty_midi as pm
import numpy as np
import soundfile as sf

class Contract(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.src=self.root/"source.wav"
        sf.write(self.src,np.zeros(8000),8000)
        self.out=self.root/"out"
    def fake_engine(self,engine,wav,midi):
        m=pm.PrettyMIDI()
        i=pm.Instrument(0)
        i.notes.append(pm.Note(80,60,.1,.5))
        i.control_changes.extend([pm.ControlChange(64,127,.2),pm.ControlChange(64,0,.6)])
        m.instruments.append(i)
        m.write(str(midi))
    def test_normalization(self):
        path=self.root/"normalized.wav"
        a2midi.normalize(self.src,path)
        info=sf.info(path)
        self.assertEqual((info.samplerate,info.channels,info.frames,info.subtype),(44100,2,44100,"PCM_16"))
    def test_raw_preserves_midi(self):
        with patch.object(a2midi,"run_engine",self.fake_engine),patch.object(a2midi.md,"version",return_value="test"):
            a2midi.convert(self.src,self.out,"transkun")
        report=json.loads((self.out/"report.json").read_text())
        self.assertEqual(report["outputs"]["raw"]["cc64_events"],2)
        self.assertEqual(report["outputs"]["raw"]["notes"],1)
        self.assertEqual(set(p.name for p in self.out.iterdir()),{"raw.mid","report.json"})
    def test_dual_branch(self):
        def fake_sep(wav,work,out):
            out.write_bytes(wav.read_bytes())
            return {"model":"fixture"}
        with patch.object(a2midi,"run_engine",self.fake_engine),patch.object(a2midi,"separate",fake_sep),patch.object(a2midi.md,"version",return_value="test"):
            a2midi.convert(self.src,self.out,"basic-pitch",True)
        self.assertEqual(set(p.name for p in self.out.iterdir()),{"raw.mid","separated.mid","piano.wav","report.json"})
    def test_failure_keeps_no_partial_output(self):
        with patch.object(a2midi,"run_engine",side_effect=RuntimeError("fixture failure")),patch.object(a2midi.md,"version",return_value="test"):
            with self.assertRaises(RuntimeError):
                a2midi.convert(self.src,self.out,"transkun")
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".a2midi-*")))
    def test_no_overwrite(self):
        self.out.mkdir()
        marker=self.out/"marker"
        marker.write_text("keep")
        with self.assertRaises(FileExistsError):
            a2midi.convert(self.src,self.out,"transkun")
        self.assertEqual(marker.read_text(),"keep")
    def test_empty_midi_valid(self):
        p=self.root/"empty.mid"
        pm.PrettyMIDI().write(str(p))
        self.assertEqual(a2midi.inspect_midi(p)["notes"],0)

if __name__=="__main__":
    unittest.main(verbosity=2)
