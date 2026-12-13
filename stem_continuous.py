"""Experimental loopback browser player. The user enters the runtime token locally."""
import argparse,json,secrets
from pathlib import Path
from contextlib import contextmanager
from stem_chunks import ChunkReader
from stem_transport import LocalServer,Handler
ROOT=Path(__file__).resolve().parent
STATIC={"/":("stem_continuous.html","text/html; charset=utf-8"),
        "/stem_continuous.mjs":("stem_continuous.mjs","text/javascript"),
        "/stem_schedule.mjs":("stem_schedule.mjs","text/javascript")}
class BrowserHandler(Handler):
    def do_GET(self):
        if self.path not in STATIC:
            return super().do_GET()
        host="127.0.0.1:"+str(self.server.server_port)
        if self.headers.get_all("Host")!=[host] or (self.headers.get_all("Origin") or []) not in ([],["http://"+host]) or self.headers.get("Sec-Fetch-Site") in ("cross-site","same-site"):
            self.reply(403);return
        name,kind=STATIC[self.path]
        self.reply(200,(ROOT/name).read_bytes(),kind,{"Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'","Referrer-Policy":"no-referrer"})
@contextmanager
def browser_transport(folder):
    with ChunkReader(folder) as reader:
        with LocalServer(("127.0.0.1",0),BrowserHandler) as s:
            s.reader=reader;s.token=secrets.token_urlsafe(32);yield s
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("folder")
    with browser_transport(p.parse_args().folder) as s:
        print(json.dumps({"url":"http://127.0.0.1:"+str(s.server_port),"token":s.token}),flush=True)
        try:s.serve_forever()
        except KeyboardInterrupt:pass
if __name__=="__main__":main()
