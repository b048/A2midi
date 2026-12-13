"""Chromium playback of a late, bounded window from six long original stems."""
import json,sys,tempfile,wave
from pathlib import Path
import numpy as np
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stem_window as w
from stem_viewer import digest

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);folder=root/"long & original";folder.mkdir()
        start=61*w.RATE;count=3*w.RATE;meta={};expected={}
        t=np.arange(count,dtype=np.float64)/w.RATE
        for i,n in enumerate(w.NAMES):
            p=folder/(n+".wav")
            a=(4096*np.sin(2*np.pi*(220+110*i)*t)).astype("<i2")
            expected[n]=float(np.sqrt(np.mean((a[:4410].astype(np.float64)/32768/6)**2)))
            stereo=np.column_stack((a,-a)).astype("<i2").tobytes()
            with wave.open(str(p),"wb") as f:
                f.setnchannels(2);f.setsampwidth(2);f.setframerate(w.RATE)
                for k in range(0,start,16384):
                    f.writeframesraw(bytes(4*min(16384,start-k)))
                f.writeframesraw(stereo)
            meta[n]={"file":p.name,"sha256":digest(p),"frames":start+count,"sample_rate":w.RATE,"channels":2}
        (folder/"report.json").write_text(json.dumps({"separation":{"stems":meta}}),encoding="utf-8")
        before={p.name:digest(p) for p in folder.iterdir()}
        out=root/"late window.html";r=w.build(folder,out,start,count)
        assert r["start_frame"]==start and r["total_frames"]==64*w.RATE
        assert out.stat().st_size<5_000_000
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=["--autoplay-policy=no-user-gesture-required"])
            try:
                page=browser.new_page(viewport={"width":390,"height":844})
                errors=[];external=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.on("request",lambda r:external.append(r.url) if r.url.startswith(("http://","https://")) else None)
                page.goto(out.as_uri())
                assert "Recording window: 61.000–64.000 s of 64.000 s" in page.locator("body").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert float(page.locator("#seek").get_attribute("max"))==3
                page.locator("#play").click()
                page.wait_for_function("document.querySelector('#status').textContent==='Playing in sync'")
                page.wait_for_function("Number(document.querySelector('#seek').value)>.1")
                mix=page.evaluate("mixerDiagnostic()")
                assert mix["sourceCount"]==6 and mix["playing"] and mix["rms"]>0
                # Stop the transport but retain the decoded buffers for deterministic checks.
                page.locator("#pause").click()
                for name in w.NAMES:
                    control=page.get_by_label(name+" Solo",exact=True)
                    control.check()
                    result=page.evaluate("mixerDiagnostic()")
                    assert result["gains"]==[int(n==name) for n in w.NAMES]
                    assert abs(result["rms"]-expected[name])<1e-5,(name,result,expected[name])
                    control.uncheck()
                page.locator("#seek").fill("1.5")
                page.locator("#play").click()
                page.wait_for_function("document.querySelector('#status').textContent==='Playing in sync'")
                resumed=page.evaluate("mixerDiagnostic()")
                assert resumed["sourceCount"]==6 and resumed["playing"] and resumed["position"]>=1.49
                page.wait_for_function("document.querySelector('#status').textContent==='Ended'",timeout=6000)
                ended=page.evaluate("mixerDiagnostic()")
                assert ended["position"]==3 and not ended["playing"] and ended["sourceCount"]==0
                assert not errors,errors
                assert not external,external
                print(json.dumps({"late_window_browser":"PASS","browser":browser.version,"recording_seconds":64,"window_start_seconds":61,"window_seconds":3,"six_sources":True,"six_solo_rms_checks":True,"mix_rms":mix["rms"],"relative_seek":True,"natural_end":True,"mobile_width":390,"html_bytes":out.stat().st_size,"external_requests":external,"hardware_audibility":False}),flush=True)
            finally:browser.close()
        assert before=={p.name:digest(p) for p in folder.iterdir()}
if __name__=="__main__":main()
