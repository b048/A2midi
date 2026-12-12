"""Select an initial bounded test subset from official MAESTRO v3 metadata.
Selection is frozen before inference; do not retune against this subset.
Official test split is not proof of independence from all third-party models.
"""
import csv, hashlib, json, pathlib, subprocess, sys
from collections import Counter

OFFICIAL="https://storage.googleapis.com/magentadata/datasets/maestro/v3.0.0/maestro-v3.0.0.csv"
MIRROR="https://huggingface.co/datasets/ddPn08/maestro-v3.0.0/resolve/67e586b/"
COUNTS={"train":962,"validation":137,"test":177}

def select(rows, n=6):
    if n<1: raise ValueError("n must be positive")
    seen=set()
    chosen=[]
    candidates=[r for r in rows if r["split"]=="test" and 35<=float(r["duration"])<=180]
    for r in sorted(candidates,key=lambda r:hashlib.sha256(("a2midi-v1:"+r["audio_filename"]).encode()).hexdigest()):
        key=(r["canonical_composer"],r["canonical_title"])
        if key in seen: continue
        seen.add(key)
        chosen.append({**r,"clip_start_seconds":10,"clip_duration_seconds":15})
        if len(chosen)==n: break
    if len(chosen)!=n: raise ValueError("insufficient eligible compositions")
    return chosen

def main():
    work=pathlib.Path("work/manifest"); work.mkdir(parents=True,exist_ok=True)
    out=pathlib.Path("results/manifest"); out.mkdir(parents=True,exist_ok=True)
    def download(url,path):
        subprocess.run(["curl","--fail","--location","--max-time","45","--max-filesize","2000000","--output",str(path),url],check=True)
        return path.read_bytes()
    official=download(OFFICIAL,work/"official.csv")
    mirror=download(MIRROR+"maestro-v3.0.0.csv",work/"mirror.csv")
    def parse(data):
        return list(csv.DictReader(data.decode("utf-8-sig").splitlines()))
    rows=parse(official); mirrored=parse(mirror)
    assert Counter(r["split"] for r in rows)==COUNTS
    def index(rs):
        return {r["audio_filename"]:(r["split"],r["midi_filename"],r["canonical_composer"],r["canonical_title"]) for r in rs}
    assert len(index(rows))==len(rows)
    assert index(rows)==index(mirrored), "Mirror metadata differs from official metadata"
    subset=select(rows)
    result={"source":OFFICIAL,"mirror_revision":"67e586b","official_sha256":hashlib.sha256(official).hexdigest(),"mirror_sha256":hashlib.sha256(mirror).hexdigest(),"split_counts":COUNTS,"selection":"deterministic hash rank, distinct composer/title, duration 35-180s, first 6, no inference-based selection","cases":subset,"scope":"small official-test subset; model-specific training overlap not independently verified; audio not yet checked"}
    (out/"selection.json").write_text(json.dumps(result,indent=2,ensure_ascii=False))
    print(json.dumps(result,indent=2,ensure_ascii=False))

if __name__=="__main__":
    main()
