import json,tempfile,unittest,wave,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import stem_viewer as sv

class Viewer(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.folder=self.root/"audio & results";self.folder.mkdir()
        self.out=self.root/"viewer.html";self.meta={}
        for i,n in enumerate(sv.NAMES):
            p=self.folder/(n+".wav")
            a=np.full((4410,2),i*2048,dtype="<i2")
            with wave.open(str(p),"wb") as f:
                f.setnchannels(2);f.setsampwidth(2);f.setframerate(44100);f.writeframes(a.tobytes())
            self.meta[n]={"file":p.name,"sha256":sv.digest(p),"frames":4410,"sample_rate":44100,"channels":2}
        self.save()
    def save(self):
        (self.folder/"report.json").write_text(json.dumps({"separation":{"stems":self.meta}}))
    def test_viewer(self):
        before={p.name:sv.digest(p) for p in self.folder.iterdir()}
        r=sv.build(self.folder,self.out)
        self.assertEqual(set(r),set(sv.NAMES))
        self.assertEqual(r["piano"]["peak"],0)
        self.assertAlmostEqual(r["guitar"]["rms"],5/16)
        s=self.out.read_text(encoding="utf-8")
        self.assertEqual(s.count("<audio controls"),6)
        self.assertEqual(s.count("<svg "),6)
        self.assertIn("audio%20%26%20results/piano.wav",s)
        self.assertIn("b.pause()",s)
        self.assertEqual(before,{p.name:sv.digest(p) for p in self.folder.iterdir()})
    def test_tampering(self):
        (self.folder/"bass.wav").write_bytes(b"bad")
        with self.assertRaises(ValueError):sv.build(self.folder,self.out)
        self.assertFalse(self.out.exists())
    def test_metadata(self):
        self.meta["piano"]["frames"]=10;self.save()
        with self.assertRaises(ValueError):sv.build(self.folder,self.out)
    def test_no_overwrite(self):
        self.out.write_text("keep")
        with self.assertRaises(FileExistsError):sv.build(self.folder,self.out)
        self.assertEqual(self.out.read_text(),"keep")

if __name__=="__main__":unittest.main(verbosity=2)
