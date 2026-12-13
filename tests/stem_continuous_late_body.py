"""Real Chromium: a fully received PCM body completes after seek cancellation.
Test-only fetch wrapper delays delivery of a valid body, not the product code.
"""
import hashlib
import json
import sys
import tempfile
import threading
import wave
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stem_chunks import NAMES, RATE
from stem_continuous import browser_transport
from stem_continuous_browser import wait_state

# Install before the page module runs. All actual network reads use the original
# fetch and original AbortSignal. Delay the already completed body promise only.
HOLD_BODY = r"""
(() => {
  const originalFetch = window.fetch.bind(window);
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const state = {intercepted:0, ready:false, released:false, delivered:false,
                 aborted:false, bytes:0, startHeader:null, frameHeader:null};
  window.testLateBody = () => ({...state});
  window.testReleaseBody = () => { state.released = true; release(); };
  window.fetch = async (input, options) => {
    const response = await originalFetch(input, options);
    const url = new URL(input, location.href);
    if (url.pathname !== '/chunk' || url.searchParams.get('start') !== '0' ||
        state.intercepted !== 0) return response;
    state.intercepted++;
    const nativeBody = response.arrayBuffer.bind(response);
    response.arrayBuffer = async () => {
      const raw = await nativeBody();
      state.bytes = raw.byteLength;
      state.startHeader = response.headers.get('X-Start-Frame');
      state.frameHeader = response.headers.get('X-Frame-Count');
      state.ready = true;
      await gate;
      state.aborted = options.signal.aborted;
      state.delivered = true;
      return raw;
    };
    return response;
  };
})();
"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        total = 20 * RATE
        stems = {}
        for i, name in enumerate(NAMES):
            path = folder / (name + ".wav")
            value = 150 * (i + 1)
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
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required"])
                    try:
                        page = browser.new_page(viewport={"width": 390, "height": 844})
                        url = "http://127.0.0.1:" + str(server.server_port)
                        errors, external, starts = [], [], []
                        def on_request(request):
                            if not request.url.startswith(url + "/"):
                                external.append(request.url)
                            if urlsplit(request.url).path == "/chunk":
                                starts.append(int(parse_qs(urlsplit(request.url).query)["start"][0]))
                        page.on("request", on_request)
                        page.on("pageerror", lambda e: errors.append(str(e)))
                        page.add_init_script(HOLD_BODY)
                        response = page.goto(url + "/")
                        csp = response.headers["content-security-policy"]
                        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
                        page.locator("#token").fill(server.token)
                        page.locator("#connect").click()
                        wait_state(page, "document.querySelector('#status').textContent==='Ready'")
                        page.locator("#play").click()
                        wait_state(page, "testLateBody().ready")
                        body = page.evaluate("testLateBody()")
                        assert body["bytes"] == 2 * RATE * 4 * len(NAMES), body
                        assert body["startHeader"] == "0" and body["frameHeader"] == str(2 * RATE), body
                        assert not body["released"] and not body["delivered"]
                        d = page.evaluate("continuousDiagnostic()")
                        assert d["running"] and not d["history"] and d["active"] == 0, d
                        target = 8 * RATE
                        page.locator("#seek").fill(str(target))
                        wait_state(page, "continuousDiagnostic().history.length>=2")
                        d = page.evaluate("continuousDiagnostic()")
                        assert d["history"][0]["start"] == target, d
                        assert not page.evaluate("testLateBody().delivered")
                        # Release the old successful body while new playback is active.
                        page.evaluate("testReleaseBody()")
                        wait_state(page, "testLateBody().delivered")
                        body = page.evaluate("testLateBody()")
                        assert body["aborted"] and body["intercepted"] == 1, body
                        page.wait_for_timeout(350)
                        d = page.evaluate("continuousDiagnostic()")
                        assert d["running"] and d["history"][0]["start"] == target, d
                        assert all(c["start"] >= target for c in d["history"]), d
                        assert d["active"] <= 3 and d["queued"] <= 3, d
                        assert d["underruns"] == 0, d
                        wait_state(page, "continuousDiagnostic().position>441000")
                        page.locator("#stop").click()
                        d = page.evaluate("continuousDiagnostic()")
                        assert not d["running"] and d["active"] == 0 and d["position"] == 0, d
                        assert starts[0] == 0 and starts[1] == target and starts.count(0) == 1, starts
                        assert not errors, errors
                        assert not external, external
                        print(json.dumps({"late_success_body": "PASS", "browser": browser.version,
                                          "old_valid_body_bytes": body["bytes"],
                                          "old_request_aborted": body["aborted"],
                                          "old_body_delivered": body["delivered"],
                                          "new_start_frame": target, "obsolete_chunk_not_scheduled": True,
                                          "playback_continued": True, "strict_csp": True,
                                          "test_only_body_gate": True,
                                          "hardware_audibility": False}), flush=True)
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                thread.join(5)
        assert hashes() == before


if __name__ == "__main__":
    main()
