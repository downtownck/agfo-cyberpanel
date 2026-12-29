#!/usr/bin/env python3
"""Hands one certificate bundle to one Tailscale device. Everybody else gets 404."""
import http.server, os
IZIN = os.environ['IZINLI']; DOSYA = os.path.join(os.environ['CREDENTIALS_DIRECTORY'], 'tek.pem')
class H(http.server.BaseHTTPRequestHandler):
    timeout = 10
    def do_GET(self):
        ok = self.client_address[0] == IZIN and self.path == '/tek.pem'
        b = open(DOSYA, 'rb').read() if ok else b''
        self.send_response(200 if ok else 404); self.send_header('Content-Length', str(len(b))); self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
if __name__ == '__main__':
    http.server.ThreadingHTTPServer((os.environ['ADRES'], int(os.environ['PORT'])), H).serve_forever()
