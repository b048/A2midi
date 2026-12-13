"""Experimental local-only PCM transport. No inference, file serving, or remote access."""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import hmac
import json
import re
import secrets
from stem_chunks import ChunkReader, NAMES, RATE, MAX_FRAMES

class LocalServer(HTTPServer):
    def get_request(self):
        sock,addr=super().get_request()
        sock.settimeout(5)
        return sock,addr

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,status,body=b"",kind="text/plain",headers=None):
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Connection","close")
        for k,v in (headers or {}).items():self.send_header(k,str(v))
        self.end_headers()
        self.close_connection=True
        if body:self.wfile.write(body)
    def authorized(self):
        host="127.0.0.1:"+str(self.server.server_port)
        origin=self.headers.get_all("Origin") or []
        tokens=self.headers.get_all("X-A2midi-Token") or []
        if self.headers.get_all("Host")!=[host] or (origin and origin!=["http://"+host]):
            return False
        if self.headers.get("Sec-Fetch-Site") in ("cross-site","same-site"):
            return False
        if len(tokens)!=1 or not tokens[0].isascii():return False
        return hmac.compare_digest(tokens[0],self.server.token)
    def do_GET(self):
        if not self.authorized():
            self.reply(403);return
        if self.headers.get("Content-Length") not in (None,"0") or self.headers.get("Transfer-Encoding"):
            self.reply(400);return
        reader=self.server.reader
        if self.path=="/meta":
            self.reply(200,json.dumps({"rate":RATE,"total_frames":reader.total_frames,"max_frames":MAX_FRAMES,"stems":NAMES,"format":"pcm_s16le_stereo_planar_by_stem"}).encode(),"application/json");return
        match=re.fullmatch(r"/chunk\?start=([0-9]{1,12})&count=([0-9]{1,6})",self.path)
        if not match:
            self.reply(404);return
        start,count=map(int,match.groups())
        if start>reader.total_frames or not 1<=count<=MAX_FRAMES:
            self.reply(400);return
        try:pos,n,data=reader.read(start,count)
        except (ValueError,OSError,EOFError):
            self.reply(409);return
        self.reply(200,b"".join(data[k] for k in NAMES),"application/octet-stream",
                   {"X-Start-Frame":pos,"X-Frame-Count":n})
    def do_POST(self):self.reply(405)
    def do_OPTIONS(self):self.reply(405)
    def do_HEAD(self):self.reply(405)

@contextmanager
def local_transport(folder):
    """One consumer and one request at a time; ephemeral IPv4 loopback port."""
    with ChunkReader(folder) as reader:
        with LocalServer(("127.0.0.1",0),Handler) as server:
            server.reader=reader
            server.token=secrets.token_urlsafe(32)
            yield server

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("folder")
    a=p.parse_args()
    with local_transport(a.folder) as server:
        # Local process stdout only. Never put the runtime token in a URL or commit.
        print(json.dumps({"url":"http://127.0.0.1:"+str(server.server_port),"token":server.token}),flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
if __name__=="__main__":main()
