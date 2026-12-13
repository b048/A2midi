"""Actual Chromium synchronized mixer and offline audio rendering checks."""
import json,sys,tempfile,wave
from pathlib import Path
import numpy as np
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stem_mixer as m
from stem_viewer import digest

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);folder=root/"audio & results";folder.mkdir();meta={}
        t=np.arange(3*m.RATE)/m.RATE
        for i,n in enumerate(m.NAMES):
            p=folder/(n+".wav");a=(4096*np.sin(2*np.pi*(220+110*i)*t)).astype("<i2")
            with wave.open(str(p),"wb") as f:
                f.setnchannels(2);f.setsampwidth(2);f.setframerate(m.RATE);f.writeframes(np.repeat(a[:,None],2,axis=1).tobytes())
            meta[n]={"file":p.name,"sha256":digest(p),"frames":len(t),"sample_rate":m.RATE,"channels":2}
        (folder/"report.json").write_text(json.dumps({"separation":{"stems":meta}}))
        before={p.name:digest(p) for p in folder.iterdir()}
        out=root/"mixer.html";assert m.build(folder,out)["stems"]==6
        try:m.build(folder,out)
        except FileExistsError:pass
        else:raise AssertionError("overwrite allowed")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=["--autoplay-policy=no-user-gesture-required"])
            try:
                page=browser.new_page(viewport={"width":390,"height":844})
                errors=[];external=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda r:external.append(r.url) if r.url.startswith(("http://","https://")) else None)
                page.goto(out.as_uri())
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator("#play").click()
                page.wait_for_function("document.querySelector('#status').textContent==='Playing in sync'")
                page.wait_for_function("Number(document.querySelector('#seek').value)>.1")
                all_mix=page.evaluate("mixerDiagnostic()")
                assert all_mix["sourceCount"]==6 and all_mix["playing"] and all_mix["rms"]>0
                page.get_by_label("piano Solo").check()
                solo=page.evaluate("mixerDiagnostic()")
                assert solo["gains"]==[1,0,0,0,0,0] and 0<solo["rms"]<all_mix["rms"]
                expected=np.sqrt(np.mean(((4096*np.sin(2*np.pi*220*t[:4410])).astype("<i2")/32768/6)**2))
                assert abs(solo["rms"]-expected)<1e-5,(solo,expected)
                page.get_by_label("piano volume").fill("0.5")
                half=page.evaluate("mixerDiagnostic()");assert abs(half["rms"]-solo["rms"]*.5)<1e-5
                page.get_by_label("piano Mute").check();silent=page.evaluate("mixerDiagnostic()");assert silent["rms"]==0
                page.locator("#pause").click();paused=page.evaluate("mixerDiagnostic()")
                assert not paused["playing"] and paused["sourceCount"]==0
                page.locator("#seek").fill("1.5")
                page.locator("#play").click()
                page.wait_for_function("document.querySelector('#status').textContent==='Playing in sync'")
                resumed=page.evaluate("mixerDiagnostic()");assert resumed["sourceCount"]==6 and resumed["position"]>=1.49
                page.locator("#stop").click();stopped=page.evaluate("mixerDiagnostic()");assert stopped["position"]==0 and stopped["sourceCount"]==0
                # Natural completion and seeking during active playback.
                page.locator("#seek").fill("2.7")
                page.locator("#play").click()
                page.wait_for_function("document.querySelector('#status').textContent==='Ended'",timeout=5000)
                ended=page.evaluate("mixerDiagnostic()")
                assert ended["position"]==3 and ended["sourceCount"]==0 and not ended["playing"]
                page.locator("#play").click()
                page.wait_for_function("document.querySelector('#status').textContent==='Playing in sync'")
                page.locator("#seek").fill("1.2")
                page.wait_for_function("document.querySelector('#status').textContent==='Playing in sync' && Number(document.querySelector('#seek').value)>=1.2")
                moved=page.evaluate("mixerDiagnostic()")
                assert moved["sourceCount"]==6 and moved["position"]>=1.19 and moved["playing"]
                page.locator("#stop").click()
                assert not errors,errors
                assert not external,external
                print(json.dumps({"mixer":"PASS","browser":browser.version,"all_rms":all_mix["rms"],"solo_rms":solo["rms"],"half_rms":half["rms"],"muted_rms":silent["rms"],"six_sources":True,"seek_pause_stop":True,"natural_end":True,"active_seek":True,"mobile_width":390,"external_requests":external,"hardware_audibility":False}))
            finally:browser.close()
        assert before=={p.name:digest(p) for p in folder.iterdir()}
        with (folder/"bass.wav").open("ab") as f:f.write(b"bad")
        try:m.build(folder,root/"bad.html")
        except ValueError:pass
        else:raise AssertionError("tampered audio accepted")
        assert not (root/"bad.html").exists()
if __name__=="__main__":main()
