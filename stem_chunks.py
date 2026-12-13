"""Bounded, frame-aligned PCM source for experimental continuous local playback.
Read-only; not a player or HTTP server. One reader per consumer, not thread-safe.
"""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import wave

NAMES=("piano","other","vocals","drums","bass","guitar")
RATE=44100
MAX_FRAMES=RATE*2

def identity(f):
    s=os.fstat(f.fileno())
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

class ChunkReader:
    def __init__(self,folder):
        self.folder=Path(folder)
        self.stack=None
        self.total_frames=0
        self.inputs={}
    def __enter__(self):
        if self.stack is not None:raise RuntimeError("Reader already open")
        stack=ExitStack()
        try:
            report=json.loads((self.folder/"report.json").read_text(encoding="utf-8"))
            meta=report.get("separation",{}).get("stems",{})
            if set(meta)!=set(NAMES):raise ValueError("Expected complete six-stem report")
            total=None;inputs={}
            for name in NAMES:
                p=self.folder/(name+".wav");m=meta[name]
                if m.get("file")!=p.name:raise ValueError("Unexpected stem filename")
                raw=stack.enter_context(p.open("rb"));before=identity(raw)
                h=hashlib.sha256()
                for b in iter(lambda:raw.read(1024*1024),b""):h.update(b)
                if h.hexdigest()!=m["sha256"] or before!=identity(raw):
                    raise ValueError("Stem hash mismatch or changed: "+name)
                raw.seek(0);reader=stack.enter_context(wave.open(raw,"rb"))
                n=reader.getnframes()
                if (n,reader.getframerate(),reader.getnchannels(),reader.getsampwidth())!=(m["frames"],RATE,2,2) or m["sample_rate"]!=RATE or m["channels"]!=2 or n<=0:
                    raise ValueError("Stem format mismatch: "+name)
                if total is not None and total!=n:raise ValueError("Stems not aligned")
                total=n;inputs[name]=(raw,reader,before)
            self.total_frames=total;self.inputs=inputs;self.stack=stack
            return self
        except BaseException:
            stack.close();raise
    def __exit__(self,*args):
        stack=self.stack;self.stack=None;self.inputs={};self.total_frames=0
        if stack is not None:stack.close()
    def read(self,start,count=MAX_FRAMES):
        """Return (start frame, actual frame count, six raw stereo PCM16 byte blocks).
        Final chunk may be shorter. No full-track decoding or inference.
        """
        if self.stack is None:raise RuntimeError("Reader not open")
        if type(start) is not int or type(count) is not int or not 0<=start<=self.total_frames or not 0<count<=MAX_FRAMES:
            raise ValueError("Invalid chunk range")
        n=min(count,self.total_frames-start);result={}
        for name,(raw,reader,stamp) in self.inputs.items():
            if stamp!=identity(raw):raise ValueError("Stem changed after verification: "+name)
            reader.setpos(start);pcm=reader.readframes(n) if n else b""
            if len(pcm)!=4*n or stamp!=identity(raw):raise ValueError("Truncated or changed stem: "+name)
            result[name]=pcm
        return start,n,result
