"""Verify exact late-window PCM from long original stereo stems and failure safety."""
import base64,hashlib,json,sys,tempfile,unittest,wave
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stem_window as w

def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

class Window(unittest.TestCase):
    def test_long_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/"long & original";folder.mkdir()
            total=61*w.RATE+137;start=61*w.RATE;count=137;meta={};expected={}
            for i,n in enumerate(w.NAMES):
                p=folder/(n+".wav")
                with wave.open(str(p),"wb") as f:
                    f.setnchannels(2);f.setsampwidth(2);f.setframerate(w.RATE)
                    for k in range(0,start,16384):
                        f.writeframesraw(bytes(4*min(16384,start-k)))
                    x=np.arange(count,dtype=np.int16)+100*(i+1)
                    pcm=np.column_stack((x,-x)).astype("<i2").tobytes()
                    f.writeframesraw(pcm);expected[n]=pcm
                meta[n]={"file":p.name,"sha256":digest(p),"frames":total,"sample_rate":w.RATE,"channels":2}
            (folder/"report.json").write_text(json.dumps({"separation":{"stems":meta}}),encoding="utf-8")
            before={p.name:digest(p) for p in folder.iterdir()}
            out=root/"late.html";r=w.build(folder,out,start,count)
            self.assertEqual(r["total_frames"],total);self.assertEqual(r["start_frame"],start)
            doc=out.read_text(encoding="utf-8")
            data=json.loads(doc.split('<script id="payload" type="application/json">',1)[1].split("</script>",1)[0])
            self.assertEqual(data["frames"],count)
            self.assertEqual(data["start_frame"],start)
            self.assertEqual({n:base64.b64decode(s) for n,s in data["stems"].items()},expected)
            self.assertIn("Not continuous full-recording playback",doc)
            self.assertLess(out.stat().st_size,100000)
            saved=out.read_bytes()
            with self.assertRaises(FileExistsError):w.build(folder,out,start,count)
            self.assertEqual(out.read_bytes(),saved)
            bad=root/"bad.html"
            for a,b in [(-1,1),(0,0),(0,60*w.RATE+1),(start,count+1)]:
                with self.assertRaises(ValueError):w.build(folder,bad,a,b)
                self.assertFalse(bad.exists())
            self.assertEqual({p.name:digest(p) for p in folder.iterdir()},before)
            with (folder/"bass.wav").open("ab") as f:f.write(b"tamper")
            with self.assertRaisesRegex(ValueError,"hash mismatch"):w.build(folder,bad,start,count)
            self.assertFalse(bad.exists())
            print(json.dumps({"source_frames":total,"window_start":start,"window_frames":count,"exact_stems":6,"html_bytes":out.stat().st_size}),flush=True)
if __name__=="__main__":unittest.main(verbosity=2)
