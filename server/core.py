"""VoidCloud core: web server, login, and the module system. Standard library only."""
import gzip, hashlib, importlib.util, json, os, re, secrets, socket, sys, time, traceback, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit
from accounts import Accounts, Refused
from problems import Problems, words
import store, transfer

HERE = Path(__file__).resolve().parent
ID = re.compile(r"[a-z][a-z0-9_]{0,31}")
KINDS = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".webmanifest": "application/manifest+json"}


# Only these may open inside the page. Anything else could contain scripts, so it is always a download.
INLINE = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp", ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".ogg": "audio/ogg", ".flac": "audio/flac", ".mkv": "video/x-matroska", ".mov": "video/quicktime", ".opus": "audio/ogg", ".aac": "audio/aac", ".heic": "image/heic", ".heif": "image/heif", ".avif": "image/avif", ".pdf": "application/pdf"}


class Error(Refused):
    """Raise Error(404, "no such note") in a module to send a clear message to the user."""


class Download:
    """Return this from a route to send a file. A folder, or a list of files and folders, is sent as a .zip. inline: let the page show it. kind: for programs that need to know, such as TVs."""
    def __init__(self, path, inline=False, name="", kind=""): self.kind = kind; many = isinstance(path, list); self.path, self.inline, self.name = path if many else Path(path), inline, name or ("Files" if many else Path(path).name)


class Cached(bytes):
    """Return this from a route for bytes that never change at their address, such as small pictures. The browser keeps them."""


def route(method, pattern, access="admin"):
    """Mark a Module method as an address. {name} parts are passed as arguments. access: "admin", "user" (anyone logged in) or "public"."""
    if access not in ("admin", "user", "public"): raise ValueError(access)
    def mark(fn): fn.__dict__.setdefault("routes", []).append((method, pattern, access)); return fn
    return mark


class Module:
    """One feature. Put it in modules/ID.py, and its page in web/pages/ID.js."""
    title, order, page = "Untitled", 100, True
    group = ""                # where it stands in the menu: "" (main part), "box" (running the box) or "you"
    access = "admin"          # who sees the page: "admin" or "user"
    def __init__(self, box, data, accounts):
        self.box = box        # talks to the operating system, see box.py
        self.data = data      # Path of /srv/data/voidcloud
        self.accounts = accounts
        self.start()
    def start(self): pass
    def alerts(self, user):
        """Things that need attention, shown on the overview: [{"level": "bad" or "info", "text": "...", "page": "disks"}]"""
        return []
    def files_changed(self): """Called after files were added, moved or deleted in VoidCloud. Not for changes over the network drive."""
    def people_changed(self): """Called after someone's account was removed."""
    def kept(self):
        """Folders this module needs, as {path: why}. Files won't delete, move or rename them."""
        return {}


class Request:
    def __init__(self, handler, query, user): self.handler, self.query, self.user = handler, query, user
    def get(self, key, default=""): return self.query.get(key, default)
    @property
    def size(self): return self.handler.unread
    @property
    def ip(self): return self.handler.client_address[0]
    @property
    def outside(self): return getattr(self.handler.server, "outside", False)
    def json(self):
        h = self.handler
        if h.unread > 65536: raise Error(413, "too much data")
        raw = h.rfile.read(h.unread); h.unread = 0
        try: d = json.loads(raw)
        except ValueError: d = None
        if not isinstance(d, dict): raise Error(400, "expected JSON")
        return d
    def save_file(self, path, reserve=False, at=0):
        """Store an upload the fast way. at: carry on at this place of a file that has the part before it. After a cut line the file holds what arrived."""
        h = self.handler
        def readinto(b): n = h.rfile.readinto(b); h.unread -= n or 0; return n
        try: transfer.receive(readinto, path, h.unread, reserve, at)
        except EOFError: h.unread = 0; raise Error(400, "upload was cut short")
    def has_size(self): return "Content-Length" in self.handler.headers
    def save_to(self, f):
        h = self.handler
        while h.unread:
            chunk = h.rfile.read(min(h.unread, 1 << 18))
            if not chunk: h.unread = 0; raise Error(400, "upload was cut short")
            f.write(chunk); h.unread -= len(chunk)
        f.flush()


class Cloud:
    """Loads the modules and finds the right one for each request."""
    def __init__(self, box, data, token, folder=HERE / "modules"):
        self.data, self.modules, self.broken, self.routes, self.links = Path(data), [], [], [], {}
        self.data.mkdir(parents=True, exist_ok=True); self.back = store.put_back(self.data / "private"); self.box = box; self.accounts = Accounts(self.data / "private", token); self.problems = Problems(self.data / "private/problems.json")
        for p in sorted(Path(folder).glob("*.py")):
            if not ID.fullmatch(p.stem): continue
            try:  # one broken module must not take the others down
                spec = importlib.util.spec_from_file_location("voidmod_" + p.stem, p); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
                cls = next(c for c in vars(m).values() if isinstance(c, type) and issubclass(c, Module) and c is not Module)
                mod = cls(box, self.data, self.accounts); mod.id, mod.cloud = p.stem, self; found = []
                for name in dir(cls):
                    for method, pattern, access in getattr(getattr(cls, name), "routes", ()):
                        rx = re.compile("".join("([^/]+)" if x.startswith("{") else re.escape(x) for x in re.split(r"(\{\w+\})", pattern)))
                        if any(r[0] == method and r[4] == pattern for r in self.routes): raise ValueError(f"{method} {pattern} is already used by another module")
                        found.append((method, rx, getattr(mod, name), access, pattern))
                self.routes += found; self.modules.append(mod)
            except Exception as e: self.broken.append(p.stem); print(f"module {p.stem} did not load:\n{traceback.format_exc()}", file=sys.stderr, flush=True); self.problems.add("VoidCloud", f"The part {p.stem} did not start: {type(e).__name__}: {e}", traceback.format_exc())
        self.modules.sort(key=lambda m: (m.order, m.id))
        self.static, self.web_state, self.used = {}, None, time.monotonic(); self.load_web()
    def load_web(self):
        """Keeps the page in memory. Every address in it gets ?v=VERSION, so browsers never have to ask for an unchanged file again."""
        found = sorted(p for p in (HERE / "web").rglob("*") if p.suffix in KINDS); state = [(str(p), p.stat().st_mtime_ns) for p in found]
        if state == self.web_state: return
        raw = {"/" + p.relative_to(HERE / "web").as_posix(): p.read_bytes() for p in found}; v = hashlib.sha256(b"\0".join(k.encode() + b"\0" + b for k, b in raw.items())).hexdigest()[:12]
        for k, b in raw.items():
            if k.endswith((".js", ".html")): raw[k] = re.sub(rb'(["`]/(?:pages/\$\{[\w.]+\}|[\w/-]+)\.(?:js|css|png|webmanifest))(["`])', rb"\1?v=" + v.encode() + rb"\2", b)
        out = {k: {"kind": KINDS[k[k.rindex("."):]], "raw": b, "gz": None, "v": v} for k, b in raw.items()}; out["/"] = out["/index.html"]; self.static, self.web_state = out, state
    def link(self, path, user, view=False, name=""):
        """An address the browser can open without the login token. Works for an hour, or 12 while watching something, or until the person logs out."""
        now = time.time(); self.links = {k: v for k, v in self.links.items() if v[1] > now}
        k = secrets.token_urlsafe(24); self.links[k] = (path if isinstance(path, list) else Path(path), now + (12 if view else 1) * 3600, user, view, name); return {"url": f"/download/{k}"}
    def note(self, text, kind="info"):
        """A line for the diary on the System page."""
        if m := self.module("care"): m.note(text, kind)
    def stop(self):
        for m in self.modules:
            if hasattr(m, "closing"):
                try: m.closing()
                except Exception: traceback.print_exc()
        self.problems.flush()
    def module(self, name): return next((m for m in self.modules if m.id == name), None)
    def menu(self, user):
        return {"modules": [{"id": m.id, "title": m.title, "group": m.group} for m in self.modules if m.page and (user.admin or m.access == "user")], "broken": self.broken if user.admin else [], "user": user.name, "admin": user.admin, "key": user.session == "key", "setup": not self.accounts.users}
    def dispatch(self, method, path, query, handler, user):
        if (method, path) == ("GET", "/health"): return {"ok": True, "setup": not self.accounts.users, "open": not self.accounts.users and self.box.fresh(), "page": self.static["/"]["v"]}
        match = None
        for m, rx, fn, access, _ in self.routes:
            if m == method and (hit := rx.fullmatch(path)): match = (fn, [unquote(g) for g in hit.groups()], access); break
        if not (match and match[2] == "public"):
            if not user: raise Error(401, "please log in")
            if (method, path) == ("GET", "/modules"): self.box.warm(); return self.menu(user)
            if not match: raise Error(404, "not found")
            if user.session != "key": self.used = time.monotonic()  # someone is at the page
            if match[2] == "admin" and not user.admin: raise Error(403, "only an admin can do that")
        return match[0](Request(handler, query, user), *match[1])


class Handler(BaseHTTPRequestHandler):
    timeout, server_version, sys_version, unread = 60, "VoidCloud", "", 0
    protocol_version, disable_nagle_algorithm = "HTTP/1.1", True  # keep connections open, answer at once
    def handle(self):
        try: super().handle()
        except (ConnectionError, TimeoutError, socket.timeout): pass  # the browser went away
    def log_error(self, *a): pass  # a connection that was left open; not worth writing to the disk
    def log_request(self, *a): pass  # the page polls; writing every request would wear on the disk
    def end_headers(self):
        host = re.sub(r":\d+$", "", self.headers.get("Host", "") if getattr(self, "headers", None) else ""); frames = f"http://{host}:*" if re.fullmatch(r"[A-Za-z0-9.-]+", host) else ""  # apps open inside the page
        inside = "'self'" if getattr(self, "path", "").startswith("/download/") else "'none'"  # a PDF is shown inside the page
        for k, v in (("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", "default-src 'none'; frame-src 'self' " + frames + "; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:; manifest-src 'self'; media-src 'self' blob:; form-action 'none'; base-uri 'none'; frame-ancestors " + inside)): self.send_header(k, v)
        super().end_headers(); self.begun = True
    def reply(self, code, body):
        if self.command == "HEAD": self.close_connection = True
        raw = body if isinstance(body, bytes) else (json.dumps(body, separators=(",", ":")) + "\n").encode()
        self.send_response(code); self.send_header("Content-Type", "text/plain; charset=utf-8" if isinstance(body, bytes) else "application/json")
        [self.send_header(k, v) for k, v in ((("Cache-Control", "private, max-age=2592000"), ("Vary", "Authorization")) if isinstance(body, Cached) else (("Cache-Control", "no-store"),))]
        if self.path == "/logout": self.send_header("Set-Cookie", "voidcloud_app=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")  # the pass for the apps, see gate.py
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def send_page(self, p):
        keep = urlsplit(self.path).query == "v=" + p["v"]; tag = f'"{p["v"]}"'; same = self.headers.get("If-None-Match") == tag
        self.send_response(304 if same else 200); self.send_header("ETag", tag); self.send_header("Cache-Control", "max-age=31536000, immutable" if keep else "no-cache"); self.send_header("Vary", "Accept-Encoding")
        if same: return self.end_headers()
        raw, image = p["raw"], p["kind"] == "image/png"; self.send_header("Content-Type", p["kind"] + ("" if image else "; charset=utf-8"))
        if not image and "gzip" in self.headers.get("Accept-Encoding", ""): raw = p["gz"] = p["gz"] or gzip.compress(raw, 6); self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def send_download(self, p, inline, name, kind=""):
        many = isinstance(p, list); kind = kind or INLINE.get(p.suffix.lower()) if inline and not many else None
        def headers(code, name, disposition):
            self.send_response(code); self.send_header("Content-Type", kind or "application/octet-stream"); self.send_header("Cache-Control", "no-store"); self.send_header("Content-Disposition", disposition + "; filename*=UTF-8''" + quote(name.encode(errors="surrogateescape"), safe=""))
            if "transferMode.dlna.org" in self.headers or "getcontentFeatures.dlna.org" in self.headers: self.send_header("transferMode.dlna.org", self.headers.get("transferMode.dlna.org", "Streaming")[:20].strip()); self.send_header("contentFeatures.dlna.org", "DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000")
        if many or p.is_dir(): headers(200, name + ".zip", "attachment"); self.send_header("Connection", "close"); self.end_headers(); return self.command != "HEAD" and self.send_zip(p if many else [p])
        with open(p, "rb") as f:
            size = os.fstat(f.fileno()).st_size; start, end = 0, size; m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and (m[1] or m[2]):  # resume a download, or jump inside a video
                start, end = (int(m[1]), min(size, int(m[2]) + 1) if m[2] else size) if m[1] else (max(0, size - int(m[2])), size)
                if start >= end: self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.send_header("Content-Length", "0"); return self.end_headers()
            part = (start, end) != (0, size); headers(206 if part else 200, name, "inline" if kind else "attachment"); self.send_header("Accept-Ranges", "bytes")
            if part: self.send_header("Content-Range", f"bytes {start}-{end - 1}/{size}")
            self.send_header("Content-Length", str(end - start)); self.end_headers()
            if self.command != "HEAD" and end > start and self.connection.sendfile(f, start, end - start) != end - start: self.close_connection = True  # the kernel sends it without copying
    def send_zip(self, items):
        self.close_connection = True
        with zipfile.ZipFile(self.wfile, "w", zipfile.ZIP_STORED, strict_timestamps=False) as z:
            used, missing = set(), []
            for top in items:
                n, first = 1, top.name
                while first.lower() in used: n += 1; first = f"{top.stem} ({n}){top.suffix}"
                used.add(first.lower())
                for f in [top] if not top.is_dir() else (Path(d) / x for d, dirs, files in os.walk(top) if dirs.__setitem__(slice(None), sorted(n for n in dirs if not n.startswith(".voidcloud-"))) is None for x in sorted(files)):
                    if f.name.startswith(".voidcloud-") or f.is_symlink() or not f.is_file(): continue
                    
                    try: info = zipfile.ZipInfo.from_file(f, str(Path(first, f.relative_to(top)) if f != top else first).encode(errors="surrogateescape").decode(errors="replace"), strict_timestamps=False)
                    except OSError: continue
                    try:
                        with open(f, "rb") as src, z.open(info, "w", force_zip64=True) as out:
                            while True:
                                try: chunk = src.read(1 << 20)
                                except OSError as e: missing.append((info.filename, words(e)[1])); break
                                if not chunk: break
                                out.write(chunk)
                    except (ConnectionError, TimeoutError): raise
                    except OSError as e: missing.append((info.filename, words(e)[1]))
            if missing: z.writestr("NOT COMPLETE.txt", "These files could not be read:\n\n" + "\n".join(f"{n}: {why}" for n, why in missing)); self.server.cloud.problems.add("Download", f"{len(missing)} files could not be put into a zip, such as {missing[0][0]}: {missing[0][1]}")
    def fail(self, code, msg):
        left = min(self.unread, 8 << 20)  # read a small rejected upload to its end, so the browser sees the message
        while left > 0 and (c := self.rfile.read(min(left, 1 << 16))): left -= len(c); self.unread -= len(c)
        self.reply(code, {"error": msg})
    def handle_all(self):
        self.begun = False; cloud, u = self.server.cloud, urlsplit(self.path); n = self.headers.get("Content-Length", ""); self.unread = int(n) if re.fullmatch(r"[0-9]{1,13}", n) else 0
        try:
            if "Transfer-Encoding" in self.headers and not u.path.startswith("/dav/"): self.close_connection = True; return self.reply(411, {"error": "Content-Length is required"})
            try:
                if self.command == "GET" and u.path in cloud.static:
                    if u.path == "/": cloud.load_web()
                    return self.send_page(cloud.static[u.path])
                user = cloud.accounts.identify(self.headers.get("Authorization", ""))
                if getattr(self.server, "outside", False):  # see door.py
                    if user and user.session == "key": user = None
                    if u.path.startswith("/tv/"): raise Error(404, "not found")
                if u.path == "/dav" or u.path.startswith("/dav/"):
                    if getattr(self.server, "outside", False) or not (m := cloud.module("dav")): raise Error(404, "not found")
                    return m.answer(self, u.path)
                if self.command not in ("GET", "HEAD", "PUT", "POST", "DELETE"): raise Error(405, "that can't be done here")
                if user and self.client_address[0] == "127.0.0.1" and self.headers.get("Host", "").startswith("100.") and (m := cloud.module("mesh")): m.seen(re.sub(r":\d+$", "", self.headers["Host"]))
                out = cloud.dispatch("GET" if self.command == "HEAD" else self.command, u.path, {k: v[0] for k, v in parse_qs(u.query, errors="surrogateescape").items()}, self, user)
                self.send_download(out.path, out.inline, out.name, out.kind) if isinstance(out, Download) else self.reply(200, out)
            except Refused as e: self.fail(e.code, str(e))
            except (ConnectionError, TimeoutError, socket.timeout): raise
            except Exception as e:
                cloud.problems.caught(f"{self.command} {'/download' if u.path.startswith(('/download/', '/s/')) else u.path[:120]}", e)
                if self.begun: self.close_connection = True  # half a file was sent already: cutting the line tells the browser that it is not whole
                else: self.fail(*words(e))
        except (ConnectionError, TimeoutError, socket.timeout): self.close_connection = True
        if self.unread: self.close_connection = True  # part of a rejected upload is still on its way
    def do_HEAD(self):
        """Some TVs and download programs ask for the size first."""
        if self.path.startswith(("/download/", "/tv/", "/dav")): self.handle_all()
        else: self.send_response(405); self.send_header("Content-Length", "0"); self.end_headers()
    do_GET = do_PUT = do_POST = do_DELETE = handle_all
    do_OPTIONS = do_PROPFIND = do_PROPPATCH = do_MKCOL = do_MOVE = do_COPY = do_LOCK = do_UNLOCK = handle_all  # see modules/dav.py


def safe_path(name):
    """A relative path that can't climb out of its folder."""
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if name.startswith("/") or ".." in parts or "\0" in name or not parts: raise Error(400, f"unsafe path: {name!r}")
    return Path(*parts)


def serve(box, data, token, addr, **kw):
    s = ThreadingHTTPServer(addr, Handler); s.daemon_threads = True; s.cloud = Cloud(box, data, token, **kw); s.cloud.port = s.server_port; return s
