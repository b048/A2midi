import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import soundfile as sf
import a2midi
import separate_audio

class ExportContract(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.src=self.root/"source.wav"
        sf.write(self.src,np.zeros(8000),8000)
        self.out=self.root/"out"
    def fake(self,wav,work,preserve_gain=False):
        self.assertTrue(preserve_gain)
        p=work/"model";p.mkdir(parents=True)
        for i,n in enumerate(a2midi.STEMS):
            sf.write(p/(n+".wav"),np.full((44100,2),.25*(i+1)),44100,subtype="FLOAT")
        return p
    def test_export_without_amt(self):
        with patch.object(a2midi,"run_demucs",side_effect=self.fake) as sep, patch.object(a2midi,"run_engine",side_effect=AssertionError("AMT invoked")) as amt, patch.object(separate_audio.md,"version",return_value="4.0.1") as version:
            r=separate_audio.export(self.src,self.out)
        sep.assert_called_once()
        amt.assert_not_called()
        version.assert_called_once_with("demucs")
        self.assertEqual(r["mode"],"separation-only")
        self.assertEqual(set(p.name for p in self.out.iterdir()),{"report.json"}|{n+".wav" for n in a2midi.STEMS})
        self.assertEqual(r,json.loads((self.out/"report.json").read_text()))
        self.assertAlmostEqual(r["separation"]["gain"],.999/1.5)
        for n,m in r["separation"]["stems"].items():
            self.assertEqual(m["sha256"],a2midi.sha(self.out/(n+".wav")))
    def test_failure_cleanup(self):
        with patch.object(a2midi,"run_demucs",side_effect=RuntimeError("failure")),patch.object(separate_audio.md,"version",return_value="4.0.1"):
            with self.assertRaises(RuntimeError):separate_audio.export(self.src,self.out)
        self.assertFalse(self.out.exists())
        self.assertFalse(list(self.root.glob(".a2midi-*")))
    def test_no_overwrite(self):
        self.out.mkdir();p=self.out/"keep";p.write_text("original")
        with self.assertRaises(FileExistsError):separate_audio.export(self.src,self.out)
        self.assertEqual(p.read_text(),"original")

if __name__=="__main__":unittest.main(verbosity=2)
