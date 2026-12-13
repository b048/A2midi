"""Exact chunk boundaries, random seek, EOF, and read-only safety on original long stems."""
import hashlib,json,sys,tempfile,unittest,wave
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stem_chunks as c

def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def pcm(start,count,i):
    a=((np.arange(start,start+count,dtype=np.int64)*17+i*311)%60001-30000).astype("<i2")
    return np.column_stack((a,-a)).astype("<i2").tobytes()

class Chunks(unittest.TestCase):
    def test_long(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);total=61*c.RATE+137;meta={}
            for i,name in enumerate(c.NAMES):
                p=folder/(name+".wav")
                with wave.open(str(p),"wb") as f:
                    f.setnchannels(2);f.setsampwidth(2);f.setframerate(c.RATE)
                    for start in range(0,total,16384):
                        f.writeframesraw(pcm(start,min(16384,total-start),i))
                meta[name]={"file":p.name,"sha256":digest(p),"frames":total,"sample_rate":c.RATE,"channels":2}
            (folder/"report.json").write_text(json.dumps({"separation":{"stems":meta}}),encoding="utf-8")
            before={p.name:digest(p) for p in folder.iterdir()}
            reader=c.ChunkReader(folder);chunks=0;peak=0
            with reader as r:
                self.assertEqual(r.total_frames,total)
                for start in range(0,total,c.MAX_FRAMES):
                    pos,n,data=r.read(start)
                    self.assertEqual((pos,n),(start,min(c.MAX_FRAMES,total-start)))
                    self.assertEqual(data,{name:pcm(start,n,i) for i,name in enumerate(c.NAMES)})
                    peak=max(peak,sum(map(len,data.values())));chunks+=1
                for start,count in [(1,1),(c.MAX_FRAMES-1,3),(60*c.RATE+123,777),(total-1,17),(total,1)]:
                    pos,n,data=r.read(start,count)
                    self.assertEqual(data,{name:pcm(start,n,i) for i,name in enumerate(c.NAMES)})
                    self.assertEqual((pos,n),(start,min(count,total-start)))
                for start,count in [(-1,1),(total+1,1),(0,0),(0,c.MAX_FRAMES+1),(True,1)]:
                    with self.assertRaises(ValueError):r.read(start,count)
            with self.assertRaises(RuntimeError):reader.read(0)
            self.assertEqual(before,{p.name:digest(p) for p in folder.iterdir()})
            self.assertLessEqual(peak,6*4*c.MAX_FRAMES)
            with reader as r:
                with (folder/"bass.wav").open("ab") as f:f.write(b"test mutation")
                with self.assertRaisesRegex(ValueError,"changed"):r.read(0,1)
            with self.assertRaisesRegex(ValueError,"hash mismatch"):
                with reader:pass
            print(json.dumps({"source_frames":total,"chunks":chunks,"max_payload_bytes":peak,"max_chunk_frames":c.MAX_FRAMES,"exact_six_stems":True,"random_seek":True,"eof":True,"mutation_rejected":True}),flush=True)
if __name__=="__main__":unittest.main(verbosity=2)
