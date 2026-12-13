"""Live Chromium sustained playback with a deliberate midstream buffer starvation.
Original synthetic PCM; measures player diagnostics and clock, not hardware audio.
"""
import hashlib
import json
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stem_chunks import NAMES, RATE
from stem_continuous import browser_transport
from stem_continuous_browser import wait_state


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        total = 24 * RATE
        stems = {}
        for i, name in enumerate(NAMES):
            path = folder / (name + ".wav")
            # Distinct nonzero stereo values for each source.
            value = 120 * (i + 1)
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
                        held, starts, errors, external = [], [], [], []
                        boundary = 4 * RATE
                        def intercept(route):
                            start = int(parse_qs(urlsplit(route.request.url).query)["start"][0])
                            starts.append(start)
                            if start == boundary:
                                held.append(route)
                            else:
                                route.continue_()
                        page.route("**/chunk?*", intercept)
                        page.on("pageerror", lambda e: errors.append(str(e)))
                        page.on("request", lambda r: external.append(r.url) if not r.url.startswith(url + "/") else None)
                        response = page.goto(url + "/")
                        csp = response.headers["content-security-policy"]
                        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
                        page.locator("#token").fill(server.token)
                        page.locator("#connect").click()
                        wait_state(page, "document.querySelector('#status').textContent==='Ready'")
                        def diagnostic():
                            return page.evaluate("continuousDiagnostic()")
                        t0 = time.monotonic()
                        page.locator("#play").click()
                        deadline = time.monotonic() + 10
                        while not held and time.monotonic() < deadline:
                            page.wait_for_timeout(25)
                        assert len(held) == 1
                        wait_state(page, "continuousDiagnostic().position===176400 && continuousDiagnostic().active===0", timeout=12000)
                        page.wait_for_timeout(350)
                        stalled = diagnostic()
                        assert stalled["running"] and stalled["position"] == boundary, stalled
                        assert stalled["active"] == 0 and stalled["queued"] == 0, stalled
                        assert [c["start"] for c in stalled["history"]] == [0, 2 * RATE], stalled
                        assert stalled["underruns"] == 0
                        held.pop().continue_()
                        wait_state(page, "continuousDiagnostic().history.length>=3")
                        recovered = diagnostic()
                        assert recovered["underruns"] == 1, recovered
                        assert recovered["history"][2]["start"] == boundary
                        gap = recovered["history"][2]["when"] - recovered["history"][1]["end"]
                        assert gap >= 0.25, gap
                        # Continue through natural EOF; monitor bounds and frame monotonicity.
                        max_active = max_queued = 0
                        last = boundary
                        deadline = time.monotonic() + 40
                        while time.monotonic() < deadline:
                            d = diagnostic()
                            assert d["position"] >= last, (last, d)
                            last = d["position"]
                            max_active = max(max_active, d["active"])
                            max_queued = max(max_queued, d["queued"])
                            assert max_active <= 3 and max_queued <= 3, d
                            if not d["running"]:
                                break
                            page.wait_for_timeout(100)
                        else:
                            raise AssertionError("Natural EOF not reached")
                        d = diagnostic()
                        assert d["position"] == total and not d["running"] and d["active"] == 0, d
                        assert page.locator("#status").inner_text() == "Ended"
                        assert d["underruns"] == 1, d
                        expected = list(range(0, total, 2 * RATE))
                        assert starts == expected, starts
                        history = d["history"]
                        assert [c["start"] for c in history] == expected, history
                        assert sum(c["frames"] for c in history) == total
                        for i, (a, b) in enumerate(zip(history, history[1:])):
                            assert a["start"] + a["frames"] == b["start"]
                            if i != 1:
                                assert a["end"] == b["when"], (a, b)
                        assert not errors, errors
                        assert not external, external
                        print(json.dumps({"midstream_starvation": "PASS", "browser": browser.version,
                                          "source_seconds": total / RATE, "chunks": len(history),
                                          "underruns": d["underruns"], "gap_seconds": gap,
                                          "wall_seconds": time.monotonic() - t0,
                                          "max_active": max_active, "max_queued": max_queued,
                                          "all_frames_scheduled": True, "natural_eof": True,
                                          "hardware_audibility": False, "direct_sample_capture": False}), flush=True)
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                thread.join(5)
        assert hashes() == before


if __name__ == "__main__":
    main()
