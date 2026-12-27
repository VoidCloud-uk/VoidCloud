"""The front door of every app.

An app itself only listens inside the box. This is what answers on its address: it looks who is there, by their VoidCloud
login, wakes the app if it sleeps, and passes the visitor on. The app is told who it is, and never sees the login itself.

The browser proves who it is with a cookie. Browsers send a cookie to every port of a host, so it is taken out of each
request here, and no app ever gets it. It opens apps only: the page and the API of VoidCloud don't accept it.
"""
import errno, hashlib, hmac, html, json, re, secrets, select, socket, threading, time
from urllib.parse import parse_qs, quote, urlsplit
from accounts import KEEP, User

COOKIE, ENTER, INNER = "voidcloud_app", "/.voidcloud/enter", 10000  # an app that people open on 9001 listens on 19001
LINE, FIELD = re.compile(rb"([A-Z]{3,12}) (/[!-~]*) HTTP/1\.[01]"), re.compile(rb"([!#$%&'*+.^_`|~0-9A-Za-z-]+):[ \t]*([^\0\r\n]*?)[ \t]*")
HOST = re.compile(r"([a-z0-9._-]+|\[[0-9a-f:.]+\])(:\d{1,5})?", re.I)
MOST, HEAD, PIECE = 120, 32 << 10, 1 << 17
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>%s</title>
<style>:root{color-scheme:light dark}body{font:15px/1.5 system-ui,sans-serif;margin:18vh auto 0;max-width:420px;padding:0 20px;background:light-dark(#fafafa,#0d0e11);color:light-dark(#1c1d21,#dde0e6)}h1{font-size:22px}a{color:light-dark(#8a5a00,#e9b65c)}</style>
<h1>%s</h1><p>%s</p>%s"""


class Passes:
    """Proof of a login, for apps only. It ends with the login it was made from. The key of the box has no login that ends, so that pass lasts a day."""
    def __init__(self, accounts): self.accounts, self.tickets, self.lock = accounts, {}, threading.Lock()
    def sign(self, what): return hmac.new(self.accounts.key, b"app pass|" + what.encode(), hashlib.sha256).hexdigest()
    def make(self, user): what = f"{user.session}.{int(time.time()) + (86400 if user.session == 'key' else KEEP)}"; return f"{what}.{self.sign(what)}"
    def user(self, text):
        m = re.fullmatch(r"((key|[0-9a-f]{64})\.(\d{1,12}))\.([0-9a-f]{64})", text)
        if not m or not hmac.compare_digest(m[4], self.sign(m[1])) or int(m[3]) < time.time(): return None
        if m[2] == "key": return User(self.accounts.first(), True, "key")
        with self.accounts.lock:
            s = self.accounts.sessions.get(m[2])
            if not s or time.time() - s["seen"] > KEEP or s["user"] not in self.accounts.users: return None
            return User(s["user"], self.accounts.users[s["user"]]["admin"], m[2])
    def ticket(self, user):
        """Good once, for a minute: the browser swaps it for the cookie."""
        now, t = time.time(), secrets.token_urlsafe(24)
        with self.lock: self.tickets = {k: v for k, v in self.tickets.items() if v[1] > now}; self.tickets[t] = (user, now + 60)
        return t
    def redeem(self, t):
        with self.lock: user, end = self.tickets.pop(t, (None, 0))
        return user if user and end > time.time() and self.accounts.alive(user) else None


class Door:
    """What the gate has to know about one app."""
    link = ""                                       # its page in VoidCloud, such as "apps/notes/open"
    clients = False                                 # may programs log in, with an app password?
    def __init__(self, port): self.port = port
    slow = 45                                       # seconds to wait until it answers
    def may(self, user, path): return bool(user)    # user is None for a stranger
    def tell(self, user): return []                 # more headers for the app: [("X-Name", "value")]
    def wake(self): return True                     # False: it is turned off
    def going(self): return True                    # is it worth waiting until it answers?


class Refuse(Exception):
    ask = False                                     # tell a program that it needs a name and an app password
    def __init__(self, code, title, text, link=False): self.code, self.title, self.text, self.link = code, title, text, link


class Gate:
    def __init__(self, passes, home):
        """home: gives the port of VoidCloud's own page."""
        self.passes, self.home, self.doors, self.lock, (self.bell, self.ring), self.running = passes, home, {}, threading.RLock(), socket.socketpair(), None
        self.inside, self.recent, self.room = {}, set(), threading.BoundedSemaphore(MOST)
    def hold(self, name, door):
        """Answer for this app from now on, also while it is off or being updated."""
        with self.lock:
            if (d := self.doors.get(name)) and d[1].port == door.port: self.doors[name] = (d[0], door); return
        for left in range(30, -1, -1):
            s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try: s.bind(("0.0.0.0", door.port)); s.listen(64); break
            except OSError as e:
                s.close()
                if e.errno != errno.EADDRINUSE or not left: raise
                time.sleep(.1)
        s.setblocking(False)
        with self.lock:
            self.release(name); self.doors[name] = (s, door)
            if not self.running: self.running = threading.Thread(target=self.watch, daemon=True); self.running.start()
        self.ring.send(b"x")
    def release(self, name):
        with self.lock:
            if d := self.doors.pop(name, None):
                try: d[0].shutdown(socket.SHUT_RDWR)  # Linux keeps the address taken after close() for as long as watch() waits on it
                except OSError: pass  # a Mac says so, and needs no help
                d[0].close(); self.ring.send(b"x")
    def close(self): [self.release(n) for n in list(self.doors)]
    def watch(self):
        while True:
            with self.lock: doors = {d[0]: n for n, d in self.doors.items()}
            try: ready = select.select([self.bell, *doors], [], [])[0]
            except (OSError, ValueError): continue  # one was closed meanwhile
            for s in ready:
                if s is self.bell: s.recv(100); continue
                try: c, at = s.accept()
                except OSError: continue
                if not self.room.acquire(blocking=False): c.close(); continue  # more visitors than this box can take
                try: threading.Thread(target=self.guest, args=(doors[s], c), daemon=True).start()
                except RuntimeError: self.room.release(); c.close()
    def visitors(self, look=False):
        """Apps with someone inside, now or since the last time this was asked. look: only peek, the next to ask still hears of them."""
        with self.lock:
            out = self.recent | set(self.inside)
            if not look: self.recent = set()
            return out

    # --- one visitor -------------------------------------------------------
    def guest(self, name, c):
        there = None; counted = False
        try:
            c.settimeout(20); c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); raw = self.until_empty_line(c)
            if raw is None: return  # only someone looking which addresses are open: let the app sleep
            host = "", ""; html_ok = False
            try:
                method, target, fields, rest = self.parse(raw); one = lambda k: next((v for n, v in fields if n.lower() == k), ""); host = self.host(fields); html_ok = method == "GET" and "text/html" in one("accept")
                with self.lock: door = self.doors[name][1] if name in self.doors else None
                if not door: return
                if urlsplit(target).path == ENTER: return self.enter(c, method, target, host)
                user, fields = self.known(fields); agent = one("user-agent")
                if door.clients and not user and one("authorization"):
                    if user := self.passes.accounts.program(one("authorization")): fields = [f for f in fields if f[0].lower() != "authorization"]
                size = self.size(fields); tunnel = "upgrade" in one("connection").lower() and bool(one("upgrade"))
                if not door.may(user, target):
                    if user: raise Refuse(403, "This app is not for you", "Someone who manages this box can let you in.", True)
                    e = Refuse(401, "Log in first", "This app uses your VoidCloud login.", True); e.ask = door.clients and not html_ok and not one("x-app") and ("Mozilla" not in agent or "Thunderbird" in agent); raise e  # a browser would show its own login window
                if user and (method not in ("GET", "HEAD") or tunnel) and (o := one("origin")) and o.lower() != "http://" + "".join(host).lower(): raise Refuse(403, "Not from here", "Another page tried to use this app in your name.")
                with self.lock: self.inside[name] = self.inside.get(name, 0) + 1; self.recent.add(name); counted = True
                there = door.wake() and self.reach(door)
                if not there: raise Refuse(503, "This app is not on", "It is turned off, or it could not start. Its page in VoidCloud says more.", True)
                more = {"X-VoidCloud-Home": self.address(host), **({"X-VoidCloud-User": user.name or "admin", "X-VoidCloud-Admin": "1" if user.admin else "0"} if user else {}), **dict(door.tell(user))}
                if one("expect").lower() == "100-continue": c.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
                fields = [(k, v) for k, v in fields if k.lower() not in {"connection", "keep-alive", "proxy-connection", "expect", *map(str.lower, more)} and not k.lower().replace("_", "-").startswith("x-voidcloud")] + [x for x in more.items() if x[1]] + [("Connection", "Upgrade" if tunnel else "close")]
                there.sendall(f"{method} {target} HTTP/1.1\r\n".encode() + b"".join(f"{k}: {v}\r\n".encode("latin-1") for k, v in fields) + b"\r\n")
                self.carry(c, there, size, rest, host, tunnel)
            except Refuse as e: self.say(c, e, html_ok, host, name)
        except (OSError, ValueError): pass  # one of the two sides has gone
        finally:
            self.room.release(); c.close(); there and there.close()
            if counted:
                with self.lock:
                    self.inside[name] -= 1
                    if not self.inside[name]: del self.inside[name]
    @staticmethod
    def until_empty_line(s):
        raw = b""
        while b"\r\n\r\n" not in raw:
            try: more = s.recv(1 << 14)
            except TimeoutError: return None
            if not more: return None
            raw += more
            if len(raw) > HEAD and b"\r\n\r\n" not in raw[:HEAD]: return None
        return raw
    @staticmethod
    def parse(raw):
        """Strict, so this and the app can never read one request in two ways."""
        head, rest = raw.split(b"\r\n\r\n", 1); first, *lines = head.split(b"\r\n"); m = LINE.fullmatch(first); found = [FIELD.fullmatch(l) for l in lines]
        if not m or not all(found): raise Refuse(400, "That can't be read", "The browser sent something unusual.")
        fields = [(f[1].decode(), f[2].decode("latin-1")) for f in found]; names = [k.lower() for k, _ in fields]
        if "transfer-encoding" in names: raise Refuse(411, "Size missing", "Content-Length is required")
        if names.count("content-length") > 1 or names.count("host") != 1: raise Refuse(400, "That can't be read", "The browser sent something unusual.")
        return m[1].decode(), m[2].decode(), fields, rest
    @staticmethod
    def host(fields):
        m = HOST.fullmatch(next(v for k, v in fields if k.lower() == "host"))
        if not m: raise Refuse(400, "Unknown address", "Open this app from VoidCloud.")
        return m[1], m[2] or ""
    @staticmethod
    def size(fields):
        n = next((v for k, v in fields if k.lower() == "content-length"), "0")
        if not re.fullmatch(r"[0-9]{1,13}", n): raise Refuse(400, "That can't be read", "The browser sent something unusual.")
        return int(n)
    def address(self, host): p = self.home(); return f"http://{host[0]}" + ("" if p == 80 else f":{p}")
    def known(self, fields):
        """Who is it? Our own cookie is taken out on the way."""
        user, out = None, []
        for k, v in fields:
            if k.lower() == "cookie":
                keep = []
                for part in v.split(";"):
                    n, _, x = part.strip().partition("=")
                    if n.strip() == COOKIE: user = user or self.passes.user(x.strip())
                    elif part.strip(): keep.append(part.strip())
                if keep: out.append((k, "; ".join(keep)))
            else: out.append((k, v))
        return user, out
    def enter(self, c, method, target, host):
        q = parse_qs(urlsplit(target).query); to = q.get("to", ["/"])[0]; user = self.passes.redeem(q.get("ticket", [""])[0]) if method == "GET" else None
        if not re.fullmatch(r"/(?![/\\])[!-~]*|/", to): to = "/"
        if not user: raise Refuse(401, "That link was already used", "Open the app again from VoidCloud.", True)
        c.sendall(f"HTTP/1.1 303 See Other\r\nLocation: {to}\r\nSet-Cookie: {COOKIE}={self.passes.make(user)}; Path=/; HttpOnly; SameSite=Lax; Max-Age={KEEP}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
    def reach(self, door):
        end = time.monotonic() + door.slow; n = 0
        while time.monotonic() < end:
            try: s = socket.create_connection(("127.0.0.1", door.port + INNER), 5); s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); return s
            except OSError: n += 1
            if n % 15 == 9 and not door.going(): return None
            time.sleep(.05)
    def say(self, c, e, page, host, name):
        link = ""
        if page and e.link and host[0]:
            with self.lock: to = self.doors[name][1].link if name in self.doors else ""
            url = html.escape(f"{self.address(host)}/#/{to}", True)
            # Opened by itself, this goes straight to VoidCloud and comes back logged in. Inside VoidCloud it waits for a press.
            link = f'<p><a href="{url}" target="_top">Open VoidCloud</a></p>' + (f'<script>if (top === self) location.replace(document.querySelector("a").href)</script>' if e.code == 401 else "")
        body = (PAGE % (html.escape(e.title), html.escape(e.title), html.escape(e.text), link) if page else json.dumps({"error": e.text})).encode()
        ask = 'WWW-Authenticate: Basic realm="VoidCloud", charset="UTF-8"\r\n' if e.ask else ""
        c.sendall(f"HTTP/1.1 {e.code} {e.title}\r\nContent-Type: {'text/html; charset=utf-8' if page else 'application/json'}\r\nContent-Length: {len(body)}\r\nCache-Control: no-store\r\n{ask}X-Content-Type-Options: nosniff\r\nContent-Security-Policy: frame-ancestors {self.address(host) if host[0] else chr(39) + 'none' + chr(39)}\r\nConnection: close\r\n\r\n".encode() + body)
        try:  # let the browser finish an upload that was refused, or it never shows the answer
            c.shutdown(socket.SHUT_WR); c.settimeout(2); left = 64
            while left and c.recv(PIECE): left -= 1
        except OSError: pass

    # --- passing on --------------------------------------------------------
    def carry(self, c, there, up, first, host, tunnel):
        """The rest of the request to the app, and its answer back. One request for each connection: anything the browser sends after it is not passed on."""
        for s in (c, there): s.settimeout(120)
        if not tunnel: first = first[:up]; up -= len(first)
        if first: there.sendall(first)
        buf, seen, head, watch_c = memoryview(bytearray(PIECE)), b"", False, True
        while True:
            for s in select.select([there, c] if watch_c else [there], [], [], 300 if tunnel else 120)[0] or [None]:
                if s is None: return
                if s is c:
                    if not up and not tunnel:
                        if not c.recv(PIECE): return  # the browser has gone: the app can stop, too
                        watch_c = False; continue
                    n = c.recv_into(buf if tunnel else buf[:min(PIECE, up)])
                    if not n: return
                    if not tunnel: up -= n
                    there.sendall(buf[:n]); continue
                n = there.recv_into(buf)
                if not n:
                    if not head: raise Refuse(502, "The app did not answer", "It closed the connection. Its page in VoidCloud says more.", True)
                    return
                if head: c.sendall(buf[:n]); continue
                seen += buf[:n]
                while b"\r\n\r\n" in seen and not head:
                    raw, seen = seen.split(b"\r\n\r\n", 1); code = raw[9:12]
                    if not raw.startswith(b"HTTP/1.") or not code.isdigit(): raise Refuse(502, "The app did not answer", "What it sent is not a web page.", True)
                    head = code[:1] != b"1" or code == b"101"; tunnel = tunnel and code == b"101"
                    c.sendall(self.answer(raw, host, tunnel) + (seen if head else b""))
                if not head and len(seen) > HEAD: raise Refuse(502, "The app did not answer", "What it sent is not a web page.", True)
    def answer(self, raw, host, tunnel):
        """The first lines of the app's answer. Only VoidCloud may show an app inside its own page."""
        first, *lines = raw.split(b"\r\n"); out = [first]
        for l in lines:
            k, _, v = l.partition(b":"); k = k.strip().lower()
            if k in (b"x-frame-options", b"keep-alive") or (k == b"connection" and not tunnel) or (k == b"set-cookie" and v.strip().startswith(COOKIE.encode())): continue
            out.append(re.sub(rb"(?i)frame-ancestors[^;,]*;?", b"", l) if k == b"content-security-policy" else l)
        if not tunnel: out += [b"Connection: close", f"Content-Security-Policy: frame-ancestors 'self' {self.address(host)}".encode()]
        return b"\r\n".join(out) + b"\r\n\r\n"
