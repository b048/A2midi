"""Controlled pending-fetch cancellation and recovery in the live Chromium player.
Uses original PCM fixtures and browser interception only; no hardware audio claim.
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


def until(page, predicate, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        page.wait_for_timeout(25)
    raise AssertionError("Timed out waiting for intercepted request state")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        total = 32 * RATE
        stems = {}
        for index, name in enumerate(NAMES):
            path = folder / (name + ".wav")
            value = 100 * (index + 1)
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
                        errors, external, failed, held = [], [], [], {}
                        targets = {0, 8 * RATE, 24 * RATE}
                        def intercept(route):
                            start = int(parse_qs(urlsplit(route.request.url).query)["start"][0])
                            if start in targets:
                                targets.remove(start)
                                held[start] = route
                            else:
                                route.continue_()
                        def request_failed(request):
                            if urlsplit(request.url).path == "/chunk":
                                failed.append((int(parse_qs(urlsplit(request.url).query)["start"][0]), request.failure))
                        page.on("requestfailed", request_failed)
                        page.on("pageerror", lambda e: errors.append(str(e)))
                        page.on("request", lambda r: external.append(r.url) if not r.url.startswith(url + "/") else None)
                        page.route("**/chunk?*", intercept)
                        response = page.goto(url + "/")
                        csp = response.headers["content-security-policy"]
                        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
                        page.locator("#token").fill(server.token)
                        page.locator("#connect").click()
                        wait_state(page, "document.querySelector('#status').textContent==='Ready'")
                        def diagnostic():
                            return page.evaluate("continuousDiagnostic()")
                        def seek(seconds):
                            page.locator("#seek").fill(str(seconds * RATE))
                        def play():
                            page.locator("#play").click()
                        def stop():
                            page.locator("#stop").click()
                        # Delay an actual first PCM request, then release it to the loopback server.
                        play()
                        until(page, lambda: 0 in held)
                        t0 = time.monotonic()
                        page.wait_for_timeout(400)
                        d = diagnostic()
                        assert d["running"] and d["history"] == [] and d["active"] == 0, d
                        held.pop(0).continue_()
                        delay_ms = (time.monotonic() - t0) * 1000
                        wait_state(page, "continuousDiagnostic().history.length>0")
                        assert diagnostic()["history"][0]["start"] == 0
                        assert diagnostic()["underruns"] == 0
                        stop()
                        # Seek while the first fetch is deliberately still pending.
                        seek(8)
                        play()
                        until(page, lambda: 8 * RATE in held)
                        assert diagnostic()["history"] == []
                        seek(16)
                        # Explicitly release the obsolete route as a failure, even if browser
                        # cancellation has already invalidated its interception handle.
                        obsolete = held.pop(8 * RATE)
                        try:
                            obsolete.abort("aborted")
                        except Exception:
                            pass
                        until(page, lambda: any(start == 8 * RATE for start, _ in failed))
                        wait_state(page, "continuousDiagnostic().history.length>0")
                        page.wait_for_timeout(250)
                        d = diagnostic()
                        assert d["running"] and d["history"][0]["start"] == 16 * RATE, d
                        assert all(c["start"] >= 16 * RATE for c in d["history"]), d
                        assert d["active"] <= 3 and d["queued"] <= 3, d
                        stop()
                        assert not diagnostic()["running"] and diagnostic()["active"] == 0
                        # Inject a real fetch failure at a known frame, then recover on Play.
                        seek(24)
                        play()
                        until(page, lambda: 24 * RATE in held)
                        held.pop(24 * RATE).abort("failed")
                        wait_state(page, "document.querySelector('#status').textContent.startsWith('Playback error:')")
                        d = diagnostic()
                        assert not d["running"] and d["active"] == 0 and d["position"] == 24 * RATE, d
                        play()
                        wait_state(page, "continuousDiagnostic().history.length>0")
                        assert diagnostic()["history"][0]["start"] == 24 * RATE
                        stop()
                        d = diagnostic()
                        assert not d["running"] and d["active"] == 0 and d["position"] == 0
                        assert not errors, errors
                        assert not external, external
                        assert not targets and not held
                        print(json.dumps({"controlled_network": "PASS", "browser": browser.version,
                                          "held_initial_ms": delay_ms, "obsolete_request_failed": True,
                                          "obsolete_chunk_not_scheduled": True, "failure_recovery": True,
                                          "strict_csp": True, "hardware_audibility": False,
                                          "late_success_delivery_tested": False}), flush=True)
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                thread.join(5)
        assert hashes() == before


if __name__ == "__main__":
    main()
