"""Real Chromium and real loopback server, long-source boundary playback."""
import hashlib,json,sys,tempfile,threading,time,wave
from pathlib import Path
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stem_continuous import browser_transport
from stem_chunks import NAMES,RATE
def wait_state(page,expression,timeout=10000):
    # Playwright wait_for_function uses in-page eval, blocked by strict CSP.
    # Poll through the already working DevTools evaluation path instead.
    deadline=time.monotonic()+timeout/1000
    while time.monotonic()<deadline:
        if page.evaluate(expression):return
        page.wait_for_timeout(50)
    raise AssertionError("Timed out waiting for "+expression)

def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp);meta={};total=64*RATE
        for i,n in enumerate(NAMES):
            p=folder/(n+".wav");frame=(100*(i+1)).to_bytes(2,"little",signed=True)+(-100*(i+1)).to_bytes(2,"little",signed=True)
            with wave.open(str(p),"wb") as f:
                f.setnchannels(2);f.setsampwidth(2);f.setframerate(RATE)
                for start in range(0,total,16384):f.writeframesraw(frame*min(16384,total-start))
            meta[n]={"file":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"frames":total,"sample_rate":RATE,"channels":2}
        (folder/"report.json").write_text(json.dumps({"separation":{"stems":meta}}))
        before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
        with browser_transport(folder) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(headless=True,args=["--autoplay-policy=no-user-gesture-required"])
                    try:
                        page=browser.new_page(viewport={"width":390,"height":844});errors=[];external=[]
                        url="http://127.0.0.1:"+str(server.server_port)
                        page.on("pageerror",lambda e:errors.append(str(e)))
                        page.on("request",lambda r:external.append(r.url) if not r.url.startswith(url+"/") else None)
                        response=page.goto(url+"/")
                        csp=response.headers["content-security-policy"]
                        assert "script-src 'self'" in csp and "unsafe-eval" not in csp
                        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                        assert server.token not in page.content()
                        page.locator("#token").fill(server.token);page.locator("#connect").click()
                        wait_state(page,"document.querySelector('#status').textContent==='Ready'")
                        page.locator("#seek").fill(str(59*RATE));page.locator("#play").click()
                        wait_state(page,"continuousDiagnostic().history.length===3",timeout=10000)
                        d=page.evaluate("continuousDiagnostic()")
                        assert [c["start"] for c in d["history"]]==[59*RATE,61*RATE,63*RATE]
                        assert [c["frames"] for c in d["history"]]==[2*RATE,2*RATE,RATE]
                        assert all(a["end"]==b["when"] for a,b in zip(d["history"],d["history"][1:]))
                        assert d["queued"]<=3 and d["active"]<=3 and d["underruns"]==0
                        wait_state(page,"continuousDiagnostic().position>61*44100",timeout=10000)
                        page.get_by_label("piano Solo",exact=True).check()
                        assert page.evaluate("continuousDiagnostic().gains")==[1,0,0,0,0,0]
                        wait_state(page,"document.querySelector('#status').textContent==='Ended'",timeout=10000)
                        assert page.evaluate("continuousDiagnostic().position")==total
                        page.locator("#seek").fill(str(62*RATE));page.locator("#play").click()
                        wait_state(page,"continuousDiagnostic().position>62*44100")
                        page.locator("#pause").click();p=page.evaluate("continuousDiagnostic()");assert not p["running"] and p["active"]==0
                        page.locator("#play").click();wait_state(page,"continuousDiagnostic().history.length>0")
                        assert page.evaluate("continuousDiagnostic().history[0].start")==p["position"]
                        page.locator("#stop").click();assert page.evaluate("continuousDiagnostic().position")==0
                        assert not errors,errors
                        assert not external,external
                        print(json.dumps({"continuous_browser":"PASS","browser":browser.version,"source_seconds":64,"crossed_60_seconds":True,"adjacent_boundaries":True,"underruns":d["underruns"],"pause_resume":True,"mobile_width":390,"hardware_audibility":False}),flush=True)
                    finally:browser.close()
            finally:server.shutdown();thread.join(5)
        assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
if __name__=="__main__":main()
