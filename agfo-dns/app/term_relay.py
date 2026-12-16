"""AGFO Domain Center: SSH Terminal inside Domain Center (no frame, no second sign-in).

Netcup and Hetzner go through their AGFO SSH Terminal (WebSocket). Other machines listed in
/etc/agfo/dc-ssh-hosts.json (e.g. agspain over Tailscale) are reached with the system ssh client
and Domain Center's own key /etc/agfo/dc-ssh/id_ed25519; hosts are added with agfo-dc-ssh.

The browser talks plain HTTP to Domain Center (long-poll read, POST write); this module keeps
the WebSocket to the AGFO SSH Terminal of the chosen server open on the server side. The
terminal's menu sign-in address (with token) is read from /etc/agfo/dc-links.json and never
reaches the browser. Python standard library only (3.8+).
"""
import base64
import hashlib
import json
import os
import re
import secrets
import signal
import socket
import ssl
import struct
import subprocess
import threading
import time
from urllib.parse import urlsplit

try:
    import fcntl
    import pty
    import termios
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = pty = termios = None

TOOLS_FILE = "/etc/agfo/dc-tools.json"
LINKS_FILE = "/etc/agfo/dc-links.json"
SERVERS = {"netcup": "Netcup", "hetzner": "Hetzner"}
HOSTS_FILE = "/etc/agfo/dc-ssh-hosts.json"
SSH_DIR = "/etc/agfo/dc-ssh"
KEY_FILE = SSH_DIR + "/id_ed25519"
KNOWN_FILE = SSH_DIR + "/known_hosts"
SSH_BIN = "/usr/bin/ssh"
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.:-]{0,252}$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
LABEL = "SSH Terminal"
MAX_BUF = 512 * 1024
IDLE = 15 * 60
MAX_PER_OWNER = 6
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

_LOCK = threading.Lock()
_SESS = {}


class RelayError(RuntimeError):
    pass


def ssh_hosts():
    """Extra SSH hosts: {key: {label, host, user, port}} (only valid entries)."""
    try:
        with open(HOSTS_FILE, encoding="utf-8") as fh:
            raw = json.load(fh).get("hosts") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    out = {}
    for k, h in raw.items():
        if not isinstance(h, dict) or not KEY_RE.match(str(k)) or k in SERVERS:
            continue
        host, user = str(h.get("host") or ""), str(h.get("user") or "root")
        try:
            port = int(h.get("port") or 22)
        except (TypeError, ValueError):
            continue
        if HOST_RE.match(host) and USER_RE.match(user) and 0 < port < 65536:
            out[k] = {"label": str(h.get("label") or k)[:40], "host": host, "user": user, "port": port}
    return out


def all_servers():
    out = [{"key": k, "label": v} for k, v in SERVERS.items()]
    out += [{"key": k, "label": h["label"]} for k, h in ssh_hosts().items()]
    return out


def _link(server):
    label = SERVERS.get(server)
    if not label:
        raise RelayError("Geçersiz sunucu")
    with open(TOOLS_FILE, encoding="utf-8") as fh:
        tools = json.load(fh).get("tools") or []
    tid = next((t.get("id") for t in tools if t.get("label") == LABEL and t.get("server") == label), None)
    if not tid:
        raise RelayError("SSH Terminal bu sunucuda bulunamadı")
    with open(LINKS_FILE, encoding="utf-8") as fh:
        url = json.load(fh).get(tid) or ""
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname:
        raise RelayError("SSH Terminal adresi geçersiz")
    return p


def _connect(host, port, timeout=15):
    raw = socket.create_connection((host, port), timeout=timeout)
    ctx = ssl.create_default_context()
    return ctx.wrap_socket(raw, server_hostname=host)


def _read_head(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            raise RelayError("Terminal bağlantısı kapandı")
        data += chunk
        if len(data) > 65536:
            raise RelayError("Terminal yanıtı çok büyük")
    head, rest = data.split(b"\r\n\r\n", 1)
    lines = head.decode("latin-1").split("\r\n")
    code = int(lines[0].split()[1]) if len(lines[0].split()) > 1 else 0
    return code, lines[1:], rest


def _login_cookie(p):
    host, port = p.hostname, p.port or 443
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    s = _connect(host, port)
    try:
        s.sendall(("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUser-Agent: AGFO-Domain-Center\r\nConnection: close\r\n\r\n"
                   % (path, host, port)).encode())
        code, headers, _ = _read_head(s)
    finally:
        s.close()
    jar = []
    for h in headers:
        m = re.match(r"(?i)set-cookie:\s*([^=;\s]+)=([^;]*)", h)
        if m and m.group(2):
            jar.append("%s=%s" % (m.group(1), m.group(2)))
    if not jar:
        raise RelayError("SSH Terminal girişi başarısız (HTTP %d)" % code)
    return "; ".join(jar)


class _Stream(object):
    """Output buffer shared by both session kinds (long-poll read with offsets)."""

    def _init_stream(self, owner, server):
        self.id = secrets.token_urlsafe(18)
        self.owner = owner
        self.server = server
        self.buf = bytearray()
        self.base = 0              # offset of buf[0] in the whole stream
        self.closed = False
        self.reason = ""
        self.info = []
        self.cond = threading.Condition()
        self.seen = time.time()
        self.wlock = threading.Lock()

    def _push(self, data):
        with self.cond:
            self.buf += data
            if len(self.buf) > MAX_BUF:
                drop = len(self.buf) - MAX_BUF
                del self.buf[:drop]
                self.base += drop
            self.cond.notify_all()

    def _finish(self, reason):
        with self.cond:
            if not self.closed:
                self.closed = True
                self.reason = reason
            self.cond.notify_all()
        self._teardown()

    def _teardown(self):
        pass

    def read(self, offset, wait=20):
        self.seen = time.time()
        end = time.time() + wait
        with self.cond:
            while not self.closed and self.base + len(self.buf) <= offset and not self.info and time.time() < end:
                self.cond.wait(max(0.1, end - time.time()))
            start = max(offset, self.base) - self.base
            data = bytes(self.buf[start:])
            info, self.info = self.info, []
            return {"ok": True, "data": base64.b64encode(data).decode(), "offset": self.base + len(self.buf),
                    "closed": self.closed, "reason": self.reason, "info": info}


class Session(_Stream):
    def __init__(self, owner, server, cols, rows):
        self._init_stream(owner, server)
        p = _link(server)
        cookie = _login_cookie(p)
        host, port = p.hostname, p.port or 443
        self.sock = _connect(host, port)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET /ws HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nOrigin: https://%s:%d\r\n"
               "Cookie: %s\r\nUser-Agent: AGFO-Domain-Center\r\n\r\n") % (host, port, key, host, port, cookie)
        self.sock.sendall(req.encode())
        code, headers, rest = _read_head(self.sock)
        want = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if code != 101 or not any(h.lower().startswith("sec-websocket-accept:") and h.split(":", 1)[1].strip() == want for h in headers):
            self.sock.close()
            raise RelayError("SSH Terminal bağlantıyı kabul etmedi (HTTP %d)" % code)
        self.sock.settimeout(None)
        self.pending = bytearray(rest)
        self.send_text({"t": "open", "mode": "local", "log": False, "cols": int(cols), "rows": int(rows)})
        threading.Thread(target=self._reader, name="term-relay", daemon=True).start()

    # --- WebSocket client framing (masked) ---
    def _send(self, opcode, payload):
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self.wlock:
            self.sock.sendall(head + mask + body)

    def send_text(self, obj):
        self._send(0x1, json.dumps(obj).encode("utf-8"))

    def send_bin(self, data):
        self._send(0x2, data)

    def _recv_exact(self, n):
        while len(self.pending) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError()
            self.pending += chunk
        out = bytes(self.pending[:n])
        del self.pending[:n]
        return out

    def _reader(self):
        try:
            while not self.closed:
                b1, b2 = self._recv_exact(2)
                opcode = b1 & 0x0F
                n = b2 & 0x7F
                if n == 126:
                    n = struct.unpack("!H", self._recv_exact(2))[0]
                elif n == 127:
                    n = struct.unpack("!Q", self._recv_exact(8))[0]
                mask = self._recv_exact(4) if b2 & 0x80 else None
                payload = self._recv_exact(n) if n else b""
                if mask:
                    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
                if opcode == 0x2 or opcode == 0x0:
                    self._push(payload)
                elif opcode == 0x1:
                    self._control(payload)
                elif opcode == 0x9:
                    self._send(0xA, payload)
                elif opcode == 0x8:
                    break
        except Exception:
            pass
        self._finish("bağlantı kapandı")

    def _control(self, payload):
        try:
            msg = json.loads(payload.decode("utf-8"))
        except Exception:
            return
        kind = msg.get("t")
        if kind in ("error", "info"):
            with self.cond:
                self.info.append({"t": kind, "msg": str(msg.get("msg", ""))[:300]})
                self.cond.notify_all()
        elif kind == "exit":
            self._finish("oturum sona erdi")

    def _teardown(self):
        try:
            self.sock.close()
        except Exception:
            pass

    def close(self):
        try:
            self.send_text({"t": "close"})
        except Exception:
            pass
        self._finish("kapatıldı")


class PtySession(_Stream):
    """Terminal on an extra host through the system ssh client (key auth, no password prompt)."""

    def __init__(self, owner, server, cols, rows):
        self._init_stream(owner, server)
        h = ssh_hosts().get(server)
        if not h:
            raise RelayError("Geçersiz sunucu")
        if pty is None or not os.path.exists(SSH_BIN):
            raise RelayError("ssh istemcisi bulunamadı")
        if not os.path.exists(KEY_FILE):
            raise RelayError("SSH anahtarı yok: agfo-dc-ssh add ile ekleyin")
        self.proc = None
        self.fd, slave = pty.openpty()
        self._winsize(cols, rows, fd=slave)
        env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "TERM": "xterm-256color", "LANG": "C.UTF-8", "HOME": "/root"}
        cmd = [SSH_BIN, "-tt", "-i", KEY_FILE, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
               "-o", "StrictHostKeyChecking=accept-new", "-o", "UserKnownHostsFile=" + KNOWN_FILE,
               "-o", "ConnectTimeout=12", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=4",
               "-p", str(h["port"]), "-l", h["user"], "--", h["host"]]
        try:
            self.proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, env=env,
                                         close_fds=True, start_new_session=True)
        finally:
            os.close(slave)
        threading.Thread(target=self._reader, name="term-pty", daemon=True).start()

    def _winsize(self, cols, rows, fd=None):
        try:
            fcntl.ioctl(self.fd if fd is None else fd, termios.TIOCSWINSZ,
                        struct.pack("HHHH", max(5, min(200, int(rows))), max(20, min(400, int(cols))), 0, 0))
        except (OSError, ValueError, TypeError):
            pass

    def _reader(self):
        while True:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                break
            if not data:
                break
            self._push(data)
        code = None
        try:
            code = self.proc.wait(timeout=5)
        except Exception:
            pass
        if code == 255 and not self.closed:
            with self.cond:
                self.info.append({"t": "error", "msg": "SSH bağlanamadı (anahtar yetkili mi? agfo-dc-ssh test %s)" % self.server})
        self._finish("oturum sona erdi")

    def send_bin(self, data):
        with self.wlock:
            view = memoryview(data)
            while len(view):
                n = os.write(self.fd, view)
                view = view[n:]

    def send_text(self, obj):
        if obj.get("t") == "resize":
            self._winsize(obj.get("cols") or 80, obj.get("rows") or 24)
            try:
                os.killpg(self.proc.pid, signal.SIGWINCH)
            except OSError:
                pass

    def _teardown(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGHUP)
            except OSError:
                pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.fd = -1

    def close(self):
        self._finish("kapatıldı")


def _sweep():
    now = time.time()
    with _LOCK:
        for sid, s in list(_SESS.items()):
            if s.closed and now - s.seen > 60 or now - s.seen > IDLE:
                s.close()
                _SESS.pop(sid, None)


def _get(owner, sid):
    with _LOCK:
        s = _SESS.get(sid)
    if not s or not owner or s.owner != owner:
        raise RelayError("Oturum bulunamadı")
    return s


def handle(owner, path, body, query):
    """Dispatch /agfo/term/* ; returns (status, dict)."""
    _sweep()
    op = path.rsplit("/", 1)[-1]
    try:
        if op == "hosts":
            return 200, {"ok": True, "servers": all_servers()}
        if op == "open":
            with _LOCK:
                if sum(1 for s in _SESS.values() if s.owner == owner and not s.closed) >= MAX_PER_OWNER:
                    raise RelayError("Açık terminal sınırına ulaşıldı")
            server = str(body.get("server") or "")
            kind = Session if server in SERVERS else PtySession
            s = kind(owner, server, max(20, min(400, int(body.get("cols") or 120))),
                     max(5, min(200, int(body.get("rows") or 32))))
            with _LOCK:
                _SESS[s.id] = s
            return 200, {"ok": True, "id": s.id}
        if op == "read":
            s = _get(owner, (query.get("id") or [""])[0])
            try:
                offset = int((query.get("offset") or ["0"])[0])
            except ValueError:
                offset = 0
            return 200, s.read(offset)
        s = _get(owner, str(body.get("id") or ""))
        if op == "write":
            data = base64.b64decode(str(body.get("data") or ""))
            if len(data) > 64 * 1024:
                raise RelayError("Girdi çok büyük")
            s.seen = time.time()
            s.send_bin(data)
            return 200, {"ok": True}
        if op == "resize":
            s.send_text({"t": "resize", "cols": int(body.get("cols") or 80), "rows": int(body.get("rows") or 24)})
            return 200, {"ok": True}
        if op == "close":
            s.close()
            with _LOCK:
                _SESS.pop(s.id, None)
            return 200, {"ok": True}
        return 404, {"ok": False, "error": "not_found"}
    except RelayError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except (OSError, ValueError) as exc:
        return 502, {"ok": False, "error": "Terminal bağlantısı kurulamadı: %s" % type(exc).__name__}
