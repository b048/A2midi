"""Select an initial bounded test subset from official MAESTRO v3 metadata.
Selection is frozen before inference; do not retune against this subset.
Official test split is not proof of independence from all third-party models.
"""
import csv, hashlib, json, pathlib, subprocess, sys, re, unicodedata
from collections import Counter

OFFICIAL="https://storage.googleapis.com/magentadata/datasets/maestro/v3.0.0/maestro-v3.0.0.csv"
MIRROR="https://huggingface.co/datasets/ddPn08/maestro-v3.0.0/resolve/67e586b/"
COUNTS={"train":962,"validation":137,"test":177}

def select_v1(rows, n=6):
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

def normalized(text):
    return " ".join(unicodedata.normalize("NFKC",text).casefold().split())

def composition_key(row):
    composer=normalized(row["canonical_composer"])
    title=normalized(row["canonical_title"])
    if "scarlatti" in composer:
        match=re.search(r"\bk\s*\.?\s*(\d+)\b",title)
        if match:
            return (composer,"k"+str(int(match.group(1))))
    return (composer,title)

def select(rows,n=6):
    """One composition per normalized composer, deterministic before inference."""
    if n<1: raise ValueError("n must be positive")
    seen_composers=set()
    seen_works=set()
    chosen=[]
    candidates=[r for r in rows if r["split"]=="test" and 35<=float(r["duration"])<=180]
    for r in sorted(candidates,key=lambda r:(hashlib.sha256(("a2midi-v2:"+r["audio_filename"]).encode()).hexdigest(),r["audio_filename"])):
        key=composition_key(r)
        if key[0] in seen_composers or key in seen_works: continue
        seen_composers.add(key[0]); seen_works.add(key)
        chosen.append({**r,"clip_start_seconds":10,"clip_duration_seconds":15})
        if len(chosen)==n: break
    if len(chosen)!=n: raise ValueError("insufficient eligible distinct composers")
    return chosen

def self_test():
    import unittest
    class SelectionTests(unittest.TestCase):
        def row(self,i,composer,title,split="test",duration="60"):
            return dict(canonical_composer=composer,canonical_title=title,split=split,duration=duration,audio_filename=f"{i}.wav",midi_filename=f"{i}.midi")
        def test_scarlatti_alias(self):
            a=self.row(1,"Domenico Scarlatti","Sonata in D Major, K. 96 L. 465")
            b=self.row(2,"Domenico Scarlatti","Sonata in D Major, K96")
            self.assertEqual(composition_key(a),composition_key(b))
        def test_composer_normalization(self):
            self.assertEqual(composition_key(self.row(1,"  Frédéric  Chopin ","Etude"))[0],composition_key(self.row(2,"FRE\u0301DE\u0301RIC CHOPIN","Etude"))[0])
        def test_determinism_and_diversity(self):
            rows=[self.row(i,f"Composer {i%6}",f"Work {i}") for i in range(18)]
            a=select(rows)
            self.assertEqual(a,select(list(reversed(rows))))
            self.assertEqual(len({composition_key(x)[0] for x in a}),6)
            self.assertTrue(all(x["clip_duration_seconds"]==15 for x in a))
        def test_excludes_training_and_duration(self):
            rows=[self.row(i,f"C{i}","Work") for i in range(6)]
            rows += [self.row(7,"Train","X","train"),self.row(8,"Short","X",duration="10"),self.row(9,"Long","X",duration="181")]
            self.assertEqual({x["audio_filename"] for x in select(rows)},{f"{i}.wav" for i in range(6)})
        def test_insufficient_composers(self):
            with self.assertRaises(ValueError):
                select([self.row(i,"Same","Work "+str(i)) for i in range(6)])
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(SelectionTests))
    if not result.wasSuccessful(): raise SystemExit(1)

def main():
    self_test()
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
    assert hashlib.sha256(official).hexdigest()==hashlib.sha256(mirror).hexdigest(), "CSV content differs"
    assert hashlib.sha256(official).hexdigest()=="cb88a64a12971a995dd41852aa3a33879501cf70d01b9a6feb637f4ad8d8ddff", "Metadata changed; review and version selection"
    subset=select(rows)
    assert len({composition_key(r)[0] for r in subset})==6
    assert len({composition_key(r) for r in subset})==6
    result={"source":OFFICIAL,"mirror_revision":"67e586b","official_sha256":hashlib.sha256(official).hexdigest(),"mirror_sha256":hashlib.sha256(mirror).hexdigest(),"split_counts":COUNTS,"selection_version":"v2","selection":"deterministic hash rank, one work per normalized composer, duration 35-180s, first 6, no inference-based selection","cases":subset,"legacy_v1_cases":select_v1(rows),"scope":"small official-test subset; model-specific training overlap not independently verified; audio not yet checked"}
    (out/"selection.json").write_text(json.dumps(result,indent=2,ensure_ascii=False))
    print(json.dumps(result,indent=2,ensure_ascii=False))

if __name__=="__main__":
    main()
