#!/usr/bin/env python3
"""Local-only, unprivileged development UI for bulk domain plans and Site Pull exports."""
import argparse
import json
import os
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from domain_manager import Handler as PlanHandler, batch
from transfer import Batch, parse_csv, TransferError, private_dir
from bulk import parse as bulk_parse

class Handler(PlanHandler):
    def host_ok(self):
        return self.headers.get('Host')=='127.0.0.1:'+str(self.server.server_port)
    def origin_ok(self):
        return self.headers.get('Origin')=='http://127.0.0.1:'+str(self.server.server_port)
    def do_GET(self):
        if not self.host_ok(): self.send(403,b'{"error":"Host rejected"}'); return
        if self.path=='/transfer/status':
            try:
                b=Batch(self.server.work); rows=b.status(); b.db.close()
                self.send(200,json.dumps({'busy':self.server.busy.locked(),'rows':rows}).encode())
            except Exception:
                self.send(500,b'{"error":"Unable to read queue"}')
        else: super().do_GET()
    def do_POST(self):
        if not self.host_ok(): self.send(403,b'{"error":"Host rejected"}'); return
        if self.path not in ('/transfer/plan','/transfer/export','/bulk/plan'):
            return super().do_POST()
        if not self.origin_ok() or self.headers.get('Content-Type')!='application/json':
            self.send(403,b'{"error":"Origin or content type rejected"}'); return
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<200000: raise TransferError('Invalid request size')
            data=json.loads(self.rfile.read(length))
            if self.path=='/bulk/plan':
                self.send(200,json.dumps(bulk_parse(data['csv']),ensure_ascii=False).encode()); return
            rows=parse_csv(data['csv'])
            if self.path=='/transfer/plan':
                self.send(200,json.dumps([{k:v for k,v in r.items() if k!='token'} for r in rows]).encode()); return
            if data.get('confirm')!='EXPORT': raise TransferError('Explicit approval required')
            if not self.server.busy.acquire(blocking=False):
                self.send(409,b'{"error":"Batch already running"}'); return
            def work():
                b=None
                try:
                    b=Batch(self.server.work); b.run(rows)
                finally:
                    if b: b.db.close()
                    self.server.busy.release()
            threading.Thread(target=work,daemon=True).start()
            self.send(202,b'{"accepted":true}')
        except (TransferError,KeyError,ValueError,TypeError,UnicodeError) as exc:
            self.send(400,json.dumps({'error':type(exc).__name__}).encode())

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--port',type=int,default=18825); p.add_argument('--work',default=str(Path.home()/'.agfo-domain-manager'/'transfers')); args=p.parse_args()
    if os.geteuid()==0: raise SystemExit('Run development UI as a regular local user, not root')
    os.umask(0o077)
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler); server.work=private_dir(args.work); server.busy=threading.Lock()
    print('Local interface: http://127.0.0.1:%d/'%server.server_port,flush=True); server.serve_forever()
if __name__=='__main__':main()
