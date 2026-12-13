"""Measure samples at the real live master gain using a test-only AudioWorklet tap.

The native AudioContext and product audio graph are retained. No hardware capture,
no product or CSP changes; the tap has silent output and never leaves localhost.
"""
import hashlib
import json
import sys
import tempfile
import threading
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stem_chunks import NAMES, RATE
from stem_continuous import browser_transport, BrowserHandler
from stem_continuous_browser import wait_state

WORKLET = """
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.n = 0; this.first = 0;
    this.left = new Float32Array(2048); this.right = new Float32Array(2048);
  }
  process(inputs, outputs) {
    const input = inputs[0], output = outputs[0];
    if (!input || input.length !== 2) return true;
    for (let i = 0; i < input[0].length; i++) {
      if (this.n === 0) this.first = currentFrame + i;
      this.left[this.n] = input[0][i];
      this.right[this.n] = input[1][i];
      this.n++;
      if (this.n === 2048) {
        this.port.postMessage({first:this.first,left:this.left,right:this.right},
                              [this.left.buffer,this.right.buffer]);
        this.left = new Float32Array(2048); this.right = new Float32Array(2048);
        this.n = 0;
      }
    }
    // Explicitly silent output: the normal master-to-destination path remains.
    for (const ch of output) ch.fill(0);
    return true;
  }
}
registerProcessor('test-capture', Capture);
"""

INIT = r"""
(() => {
  const Native = window.AudioContext;
  const blocks = [];
  let rate = 0;
  class CapturedContext extends Native {
    createGain() {
      const node = super.createGain();
      if (!this.testMaster) this.testMaster = node;
      return node;
    }
    async resume() {
      if (!this.testTap) {
        await this.audioWorklet.addModule('/test-capture.mjs');
        const tap = new AudioWorkletNode(this, 'test-capture', {
          numberOfInputs:1, numberOfOutputs:1, outputChannelCount:[2],
          channelCount:2, channelCountMode:'explicit'
        });
        tap.port.onmessage = e => blocks.push(e.data);
        this.testMaster.connect(tap);
        tap.connect(this.destination);
        this.testTap = tap;
        rate = this.sampleRate;
      }
      return super.resume();
    }
  }
  window.AudioContext = CapturedContext;
  window.testCapture = () => ({rate, blocks:blocks.length});
  window.testMeasure = (begin, end, expected) => {
    const first = Math.ceil(begin * rate) + 512;
    const last = Math.floor(end * rate) - 512;
    let count = 0, bad = 0, zero = 0, maxError = 0, missing = 0, next = first;
    for (const b of blocks) {
      const lo = Math.max(first, b.first), hi = Math.min(last, b.first + b.left.length);
      if (hi <= lo) continue;
      if (lo !== next) missing += Math.abs(lo-next);
      next = hi;
      for (let f=lo; f<hi; f++) {
        const i=f-b.first, l=b.left[i], r=b.right[i];
        const err=Math.max(Math.abs(l-expected), Math.abs(r+expected));
        if (!Number.isFinite(err) || err > 2e-6) bad++;
        if (l===0 || r===0) zero++;
        maxError=Math.max(maxError,err);
        count++;
      }
    }
    missing += Math.abs(last-next);
    return {rate,first,last,count,expectedFrames:last-first,bad,zero,maxError,missing,
            blocks:blocks.length};
  };
})();
"""


class CaptureHandler(BrowserHandler):
    def do_GET(self):
        if self.path != "/test-capture.mjs":
            return super().do_GET()
        host = "127.0.0.1:" + str(self.server.server_port)
        if (self.headers.get_all("Host") != [host] or
                (self.headers.get_all("Origin") or []) not in ([], ["http://" + host]) or
                self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")):
            self.reply(403)
            return
        self.reply(200, WORKLET.encode("utf-8"), "text/javascript")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        total = 7 * RATE + 137
        stems = {}
        for i, name in enumerate(NAMES):
            path = folder / (name + ".wav")
            value = 100 * (i + 1)
            frame = value.to_bytes(2, "little", signed=True) + (-value).to_bytes(2, "little", signed=True)
            with wave.open(str(path), "wb") as writer:
                writer.setnchannels(2)
                writer.setsampwidth(2)
                writer.setframerate(RATE)
                for start in range(0, total, 16384):
                    writer.writeframesraw(frame * min(16384, total - start))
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
                        page.add_init_script(INIT)
                        response = page.goto(url + "/")
                        csp = response.headers["content-security-policy"]
                        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
                        page.locator("#token").fill(server.token)
                        page.locator("#connect").click()
                        wait_state(page, "document.querySelector('#status').textContent==='Ready'")
                        page.locator("#play").click()
                        wait_state(page, "continuousDiagnostic().history.length>0", timeout=15000)
                        wait_state(page, "document.querySelector('#status').textContent==='Ended'", timeout=20000)
                        page.wait_for_timeout(350)
                        d = page.evaluate("continuousDiagnostic()")
                        assert d["position"] == total and not d["running"] and d["underruns"] == 0, d
                        history = d["history"]
                        assert [c["start"] for c in history] == [0, 2*RATE, 4*RATE, 6*RATE], history
                        assert sum(c["frames"] for c in history) == total
                        assert all(a["end"] == b["when"] for a,b in zip(history,history[1:]))
                        stats = page.evaluate(
                            "([begin,end,expected]) => testMeasure(begin,end,expected)",
                            [history[0]["when"], history[-1]["end"], 350 / 32768])
                        print(json.dumps({"live_master_capture": "MEASURED", **stats}), flush=True)
                        assert stats["rate"] >= 44100 and stats["count"] > 300000, stats
                        assert stats["count"] == stats["expectedFrames"] and stats["missing"] == 0, stats
                        assert stats["zero"] == 0 and stats["bad"] == 0, stats
                        assert not errors, errors
                        assert not external, external
                        print(json.dumps({"live_master_capture": "PASS", "browser": browser.version,
                                          "source_frames": total, "chunks": len(history),
                                          "edge_exclusion_frames": 512, "hardware_audibility": False,
                                          "test_only_tap": True, **stats}), flush=True)
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                thread.join(5)
        assert hashes() == before


if __name__ == "__main__":
    main()
