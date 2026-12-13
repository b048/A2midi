"""Streaming mix export: exact samples, long duration and failure safety."""
import hashlib,json,sys,tempfile,time,unittest,wave
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stem_mix_export as m

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def fixture(folder,frames):
    folder.mkdir();meta={}
    for i,n in enumerate(m.NAMES):
        p=folder/(n+".wav")
        # Distinct signed constants, including different stereo channels.
        sample=np.array([600*(i+1),-300*(i+1)],dtype="<i2")
        with wave.open(str(p),"wb") as f:
            f.setnchannels(2);f.setsampwidth(2);f.setframerate(m.RATE)
            for start in range(0,frames,m.BLOCK):
                f.writeframesraw(np.tile(sample,min(m.BLOCK,frames-start)).tobytes())
        meta[n]={"file":p.name,"sha256":digest(p),"frames":frames,"sample_rate":m.RATE,"channels":2}
    (folder/"report.json").write_text(json.dumps({"separation":{"stems":meta}}),encoding="utf-8")
def snapshot(folder):return {p.name:digest(p) for p in folder.iterdir()}
def read(p):
    with wave.open(str(p),"rb") as f:
        return f.getnframes(),np.frombuffer(f.readframes(f.getnframes()),dtype="<i2").reshape(-1,2)

class Export(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.folder=self.root/"audio & results"
        fixture(self.folder,2*m.BLOCK+17)
    def test_exact(self):
        before=snapshot(self.folder);out=self.root/"mix.wav"
        result=m.export(self.folder,out);n,a=read(out)
        self.assertEqual(n,2*m.BLOCK+17)
        self.assertTrue(np.all(a==[2100,-1050]))
        self.assertEqual(result["peak"],2100/32768)
        self.assertEqual(snapshot(self.folder),before)
        solo=self.root/"solo.wav"
        m.export(self.folder,solo,{n:(.5 if n=="piano" else 0) for n in m.NAMES})
        self.assertTrue(np.all(read(solo)[1]==[50,-25]))
        silence=self.root/"silent.wav"
        m.export(self.folder,silence,{n:0 for n in m.NAMES})
        self.assertFalse(np.any(read(silence)[1]))
    def test_failure(self):
        out=self.root/"out.wav";out.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):m.export(self.folder,out)
        self.assertEqual(out.read_bytes(),b"keep")
        out=self.root/"invalid.wav"
        for g in ({"unknown":1},{"piano":float("nan")},{"piano":2}):
            with self.assertRaises(ValueError):m.export(self.folder,out,g)
        with (self.folder/"bass.wav").open("ab") as f:f.write(b"tampered")
        with self.assertRaises(ValueError):m.export(self.folder,out)
        self.assertFalse(out.exists())
    def test_long(self):
        folder=self.root/"long";n=61*m.RATE+1;fixture(folder,n)
        out=self.root/"long.wav";t=time.monotonic();r=m.export(folder,out)
        with wave.open(str(out),"rb") as f:
            self.assertEqual(f.getnframes(),n)
            f.setpos(n-1);self.assertEqual(np.frombuffer(f.readframes(1),dtype="<i2").tolist(),[2100,-1050])
        self.assertGreater(r["seconds"],60)
        print(json.dumps({"long_mix_seconds":r["seconds"],"frames":n,"wall_seconds":time.monotonic()-t,"block_frames":m.BLOCK}),flush=True)
if __name__=="__main__":unittest.main(verbosity=2)
