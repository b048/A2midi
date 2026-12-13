"""Real Chromium media playback smoke test for the offline stem viewer.
Synthetic tones only; verifies media state, not audible hardware output.
"""
import json
from pathlib import Path
import sys
import tempfile
import wave

import numpy as np
from playwright.sync_api import sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stem_viewer as sv

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);folder=root/"audio & results";folder.mkdir()
        stems={}
        t=np.arange(3*44100)/44100
        for i,n in enumerate(sv.NAMES):
            p=folder/(n+".wav")
            samples=(np.sin(2*np.pi*(220+55*i)*t)*4096).astype("<i2")
            with wave.open(str(p),"wb") as f:
                f.setnchannels(2);f.setsampwidth(2);f.setframerate(44100)
                f.writeframes(np.repeat(samples[:,None],2,axis=1).tobytes())
            stems[n]={"file":p.name,"sha256":sv.digest(p),"frames":len(t),"sample_rate":44100,"channels":2}
        (folder/"report.json").write_text(json.dumps({"separation":{"stems":stems}}))
        before={p.name:sv.digest(p) for p in folder.iterdir()}
        page_file=root/"viewer.html";sv.build(folder,page_file)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=["--autoplay-policy=no-user-gesture-required"])
            try:
                page=browser.new_page(viewport={"width":390,"height":844})
                errors=[];external=[]
                page.on("pageerror",lambda err:errors.append(str(err)))
                page.on("request",lambda req:external.append(req.url) if req.url.startswith(("http://","https://")) else None)
                page.goto(page_file.as_uri(),wait_until="load")
                assert page.locator("audio").count()==6
                assert page.locator("svg").count()==6
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                media=page.locator("audio")
                # Every track must decode successfully and advance playback.
                for i in range(6):
                    a=media.nth(i)
                    a.evaluate("a => a.play()")
                    page.wait_for_function("(i) => {const a=document.querySelectorAll('audio')[i];return a.currentTime>0.08 && !a.paused && !a.error}",arg=i,timeout=10000)
                    assert abs(a.evaluate("a => a.duration")-3)<.02
                    assert page.evaluate("(i) => [...document.querySelectorAll('audio')].every((a,j)=>j===i || a.paused)",i)
                a=media.nth(5)
                slider=page.locator('input[type="range"]').nth(5)
                slider.fill("0.35")
                assert abs(a.evaluate("a => a.volume")-.35)<1e-6
                a.evaluate("a => {a.currentTime=1.5}")
                page.wait_for_function("() => {const a=document.querySelectorAll('audio')[5];return !a.seeking && a.currentTime>=1.49}",timeout=10000)
                a.evaluate("a => a.pause()")
                assert a.evaluate("a => a.paused")
                assert not errors,errors
                assert not external,external
                print(json.dumps({"browser":"Chromium","version":browser.version,"tracks_decoded_and_played":6,"exclusive_playback":"PASS","volume":"PASS","seek_pause":"PASS","mobile_width_390":"PASS","page_errors":errors,"external_requests":external,"hardware_audibility":"not tested"},indent=2))
            finally:browser.close()
        assert before=={p.name:sv.digest(p) for p in folder.iterdir()}

if __name__=="__main__":main()
