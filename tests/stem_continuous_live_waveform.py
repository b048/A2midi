"""Nonconstant stereo live-master oracle with nonzero seek and static gain/mute.
Reuses the verified test-only worklet tap; no production graph changes.
"""
import hashlib
import json
import struct
import sys
import tempfile
import threading
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stem_chunks import NAMES, RATE
from stem_continuous import browser_transport
from stem_continuous_browser import wait_state
from stem_continuous_live_capture import CaptureHandler, INIT

# Independent integer-valued source formula in Python and browser JavaScript.
def sample(frame, stem, channel):
    block = frame // 257
    if channel == 0:
        return 400 + stem * 150 + (block * (17 + stem * 7) + frame % 257) % 211
    return -(600 + stem * 110 + (block * (23 + stem * 5) + 2 * (frame % 257)) % 197)


ORACLE = r"""
  window.testWaveform = (begin, end, sourceStart, boundaries) => {
    const anchor = Math.round(begin * rate);
    const first = anchor + 512, last = Math.round(end * rate) - 512;
    const weights = [1, 0.5, 0, 1, 1, 1];
    function source(frame, stem, channel) {
      const block = Math.floor(frame / 257), phase = frame % 257;
      if (channel === 0) return 400 + stem*150 + (block*(17+stem*7)+phase)%211;
      return -(600 + stem*110 + (block*(23+stem*5)+2*phase)%197);
    }
    const boundaryCounts = boundaries.map(() => 0);
    let count=0, bad=0, missing=0, zero=0, maxError=0, next=first;
    for (const b of blocks) {
      const lo=Math.max(first,b.first), hi=Math.min(last,b.first+b.left.length);
      if (hi<=lo) continue;
      if (lo!==next) missing+=Math.abs(lo-next);
      next=hi;
      for (let f=lo; f<hi; f++) {
        const frame=sourceStart+f-anchor, i=f-b.first;
        let l=0,r=0;
        for(let k=0;k<6;k++){
          l+=weights[k]*source(frame,k,0);
          r+=weights[k]*source(frame,k,1);
        }
        l/=6*32768; r/=6*32768;
        const err=Math.max(Math.abs(b.left[i]-l),Math.abs(b.right[i]-r));
        if (!Number.isFinite(err) || err>2e-6) bad++;
        if(b.left[i]===0||b.right[i]===0) zero++;
        maxError=Math.max(maxError,err);
        for(let k=0;k<boundaries.length;k++)
          if(Math.abs(f-Math.round(boundaries[k]*rate))<128) boundaryCounts[k]++;
        count++;
      }
    }
    missing+=Math.abs(last-next);
    return {rate,count,expectedFrames:last-first,missing,bad,zero,maxError,boundaryCounts};
  };
"""


def main():
    assert list(NAMES) == ["piano", "other", "vocals", "drums", "bass", "guitar"]
    assert "  window.testMeasure =" in INIT
    init = INIT.replace("  window.testMeasure =", ORACLE + "\n  window.testMeasure =", 1)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        total = 9 * RATE + 997
        source_start = RATE + 137
        stems = {}
        for k, name in enumerate(NAMES):
            path = folder / (name + ".wav")
            with wave.open(str(path), "wb") as writer:
                writer.setnchannels(2)
                writer.setsampwidth(2)
                writer.setframerate(RATE)
                for start in range(0, total, 8192):
                    frames = range(start, min(total, start + 8192))
                    data = bytearray()
                    for frame in frames:
                        data.extend(struct.pack("<hh", sample(frame,k,0), sample(frame,k,1)))
                    writer.writeframesraw(data)
            stems[name] = {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                           "frames": total, "sample_rate": RATE, "channels": 2}
        (folder / "report.json").write_text(json.dumps({"separation": {"stems": stems}}))
        def hashes():
            return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
        before = hashes()
        with browser_transport(folder) as server:
            server.RequestHandlerClass = CaptureHandler
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
                    try:
                        page = browser.new_page()
                        url = "http://127.0.0.1:" + str(server.server_port)
                        errors, external = [], []
                        page.on("pageerror", lambda e: errors.append(str(e)))
                        page.on("request", lambda r: external.append(r.url) if not r.url.startswith(url + "/") else None)
                        page.add_init_script(init)
                        response = page.goto(url + "/")
                        csp = response.headers["content-security-policy"]
                        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
                        page.locator("#token").fill(server.token)
                        page.locator("#connect").click()
                        wait_state(page, "document.querySelector('#status').textContent==='Ready'")
                        page.get_by_label("other volume", exact=True).fill("0.5")
                        page.get_by_label("vocals Mute", exact=True).check()
                        page.locator("#seek").fill(str(source_start))
                        page.locator("#play").click()
                        wait_state(page, "continuousDiagnostic().history.length>0", timeout=15000)
                        wait_state(page, "document.querySelector('#status').textContent==='Ended'", timeout=25000)
                        page.wait_for_timeout(350)
                        d = page.evaluate("continuousDiagnostic()")
                        assert d["gains"] == [1,0.5,0,1,1,1], d
                        assert d["position"] == total and not d["running"] and d["underruns"] == 0, d
                        history = d["history"]
                        expected = list(range(source_start,total,2*RATE))
                        assert [c["start"] for c in history] == expected, history
                        assert sum(c["frames"] for c in history) == total-source_start
                        assert all(a["end"] == b["when"] for a,b in zip(history,history[1:]))
                        stats = page.evaluate(
                            "([begin,end,source,boundaries]) => testWaveform(begin,end,source,boundaries)",
                            [history[0]["when"], history[-1]["end"], source_start,
                             [c["when"] for c in history[1:]]])
                        print(json.dumps({"live_waveform":"MEASURED", **stats}), flush=True)
                        assert stats["rate"] == RATE, "This oracle requires matching source/context rates"
                        assert stats["count"] > 340000 and stats["count"] == stats["expectedFrames"], stats
                        assert stats["missing"] == stats["bad"] == stats["zero"] == 0, stats
                        assert stats["boundaryCounts"] == [255]*(len(history)-1), stats
                        assert not errors, errors
                        assert not external, external
                        print(json.dumps({"live_waveform":"PASS","browser":browser.version,
                                          "source_start":source_start,"source_frames":total,
                                          "chunks":len(history),"edge_exclusion_frames":512,
                                          "static_gains":d["gains"],"hardware_audibility":False,
                                          "test_only_tap":True,**stats}),flush=True)
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                thread.join(5)
        assert hashes() == before


if __name__ == "__main__":
    main()
