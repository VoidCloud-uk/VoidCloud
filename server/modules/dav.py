"""Your files for other programs, over WebDAV: phones that back up their photos, the Finder, and most file apps.

People log in with an app password from My account. It is closed from the internet, see core.py; a private network such as NetBird reaches it.
"""
import mimetypes, os, re, secrets, shutil, tempfile, time, unicodedata
from email.utils import formatdate
from html import escape
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from core import Error, Module, Request, route
from problems import words

ALLOW, MOST = "OPTIONS, GET, HEAD, PUT, DELETE, PROPFIND, PROPPATCH, MKCOL, MOVE, COPY, LOCK, UNLOCK", 1 << 40
LOCKS = "<D:supportedlock><D:lockentry><D:lockscope><D:exclusive/></D:lockscope><D:locktype><D:write/></D:locktype></D:lockentry></D:supportedlock>"
class Chunks:
    """An upload whose size nobody said before, as the Finder sends it."""
    def __init__(self, f): self.f, self.left, self.over = f, 0, False
    def read(self, n):
        if self.over: return b""
        if not self.left:
            line = self.f.readline(200).split(b";")[0].strip()
            if not re.fullmatch(rb"[0-9A-Fa-f]{1,12}", line): raise Error(400, "upload was cut short")
            self.left = int(line, 16)
            if not self.left:
                self.over = True
                while self.f.readline(2000).strip(): pass
                return b""
        c = self.f.read(min(n, self.left))
        if not c: raise Error(400, "upload was cut short")
        self.left -= len(c)
        if not self.left: self.f.readline(10)
        return c

class Dav(Module):
    title, page, access = "Files for other programs", False, "user"
    def files(self): return self.cloud.module("files")
    @route("GET", "/me/dav", access="user")
    def about(self, req): return {"path": "/dav/"}

    # --- answers ---
    def say(self, h, code, body=b"", kind="application/xml", **more):
        raw = body.encode() if isinstance(body, str) else body
        if h.unread > 1 << 20: h.close_connection = True
        else:
            while h.unread and (c := h.rfile.read(min(h.unread, 1 << 16))): h.unread -= len(c)
        h.send_response(code)
        if raw: h.send_header("Content-Type", kind + "; charset=utf-8")
        for k, v in more.items(): h.send_header(k.replace("_", "-"), v)
        h.send_header("Content-Length", str(len(raw))); h.end_headers()
        if h.command != "HEAD": h.wfile.write(raw)
    def answer(self, h, path):
        user = self.accounts.program(h.headers.get("Authorization", "")); chunked = "Transfer-Encoding" in h.headers
        if chunked and (h.command != "PUT" or not user): h.close_connection = True
        if not user: return self.say(h, 401, "Use your name and an app password. You make one in VoidCloud under My account.", "text/plain", WWW_Authenticate='Basic realm="VoidCloud", charset="UTF-8"')
        try: getattr(self, "on_" + h.command.lower())(h, user, self.clean(user, path))
        except Exception as e:
            if isinstance(e, (ConnectionError, TimeoutError)): raise
            if not isinstance(e, Error): self.cloud.problems.caught(f"{h.command} over WebDAV", e)
            if h.begun: h.close_connection = True; return
            if chunked: h.close_connection = True
            code, text = (e.code, str(e)) if isinstance(e, Error) else words(e); self.say(h, code, text, "text/plain")
    def clean(self, user, path):
        """dav/mine/a%20b becomes mine/a b. A Mac spells é with two signs, so the name that is really there wins."""
        rel = unquote(path[4:], errors="surrogateescape").strip("/"); short = unicodedata.normalize("NFC", rel)
        if rel and rel.split("/")[0] not in ("mine", "shared"): raise Error(404, "there is only mine and shared here")
        if short == rel: return rel
        try: self.files().at(user, rel); return rel
        except Error: return short
    @staticmethod
    def href(rel, folder): return quote("/dav/" + rel + ("/" if folder and rel else ""), safe="/", errors="surrogateescape")
    def line(self, rel, p, extra=""):
        folder = p is None or p.is_dir(); s = p.stat() if p else None; name = rel.rsplit("/", 1)[-1] or "VoidCloud"; show = escape(name.encode(errors="surrogateescape").decode(errors="replace"))
        props = f"<D:displayname>{show}</D:displayname><D:resourcetype>{'<D:collection/>' if folder else ''}</D:resourcetype>{LOCKS}{extra}"
        if s: props += f"<D:getlastmodified>{formatdate(s.st_mtime, usegmt=True)}</D:getlastmodified><D:creationdate>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(s.st_mtime))}</D:creationdate><D:getetag>{escape(self.tag(s))}</D:getetag>"
        if not folder: props += f"<D:getcontentlength>{s.st_size}</D:getcontentlength><D:getcontenttype>{escape(mimetypes.guess_type(name)[0] or 'application/octet-stream')}</D:getcontenttype>"
        return f"<D:response><D:href>{escape(self.href(rel, folder))}</D:href><D:propstat><D:prop>{props}</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>"
    @staticmethod
    def tag(s): return f'"{s.st_mtime_ns:x}-{s.st_size:x}"'
    def req(self, h, user, rel, **query): return Request(h, {"path": rel, **query}, user)

    # --- looking ---
    def on_options(self, h, user, rel): self.say(h, 200, DAV="1, 2", Allow=ALLOW, MS_Author_Via="DAV")
    def on_propfind(self, h, user, rel):
        deep = h.headers.get("Depth", "infinity").strip()
        if deep not in ("0", "1"): return self.say(h, 403, '<?xml version="1.0" encoding="utf-8"?><D:error xmlns:D="DAV:"><D:propfind-finite-depth/></D:error>')
        f, out = self.files(), []; p = f.at(user, rel) if rel else None
        if p is None or p.is_dir(): d = shutil.disk_usage(p or f.shared); out.append(self.line(rel, p, f"<D:quota-available-bytes>{d.free}</D:quota-available-bytes><D:quota-used-bytes>{d.used}</D:quota-used-bytes>"))
        else: out.append(self.line(rel, p))
        if deep == "1" and (p is None or p.is_dir()):
            for name in ("mine", "shared") if p is None else sorted(e["name"] for e in f.list(self.req(h, user, rel))["entries"]):
                try: r = f"{rel}/{name}".strip("/"); q = f.at(user, r); out.append(self.line(r, q))
                except (Error, OSError): pass  # a broken link, or gone since
        self.say(h, 207, '<?xml version="1.0" encoding="utf-8"?><D:multistatus xmlns:D="DAV:">' + "".join(out) + "</D:multistatus>")
    def on_get(self, h, user, rel):
        p = self.files().at(user, rel) if rel else None
        if p is None or p.is_dir(): return self.say(h, 200, "This address is for programs, such as the Finder or a phone app that backs up photos.", "text/plain")
        h.send_download(p, False, p.name)
    on_head = on_get

    # --- changing ---
    def place(self, user, rel):
        """Where something new goes. The folder it goes into has to be there."""
        if "/" not in rel: raise Error(403, "that can't be changed")
        try: return self.files().new(user, rel)
        except Error as e: raise Error(409 if e.code == 404 else e.code, str(e))
    def on_put(self, h, user, rel):
        f, p = self.files(), self.place(user, rel); had = p.exists(); date = h.headers.get("X-OC-Mtime", "").split(".")[0]
        if p.is_dir(): raise Error(409, "there is a folder with that name")
        if had and h.headers.get("If-None-Match", "").strip() == "*": raise Error(412, "that name is already used")
        if had and (m := h.headers.get("If-Match", "").strip()) not in ("", "*") and self.tag(p.stat()) not in m: raise Error(412, "it was changed meanwhile")
        q = self.req(h, user, rel); same = f.main_disk(p.parent); chunked = "Transfer-Encoding" in h.headers
        if not chunked and "Content-Length" not in h.headers: raise Error(411, "Content-Length is required")
        f.room(p.parent, int(x) if chunked and re.fullmatch(r"[0-9]{1,13}", x := h.headers.get("X-Expected-Entity-Length", "")) else h.unread)
        fd, name = tempfile.mkstemp(dir=f.tmp if same else p.parent, prefix=".voidcloud-tmp-"); os.close(fd)
        try:
            if chunked:
                src, n = Chunks(h.rfile), 0
                with open(name, "wb") as out:
                    while c := src.read(1 << 18):
                        out.write(c); n += len(c)
                        if n % (64 << 20) < len(c): f.room(p.parent, 1 << 20)
            else: q.save_file(name, reserve=same)
            f.put(q, Path(name), p, True, False, date, same)
        finally: Path(name).unlink(missing_ok=True)
        self.say(h, 204 if had else 201, ETag=self.tag(p.stat()), **({"X_OC_Mtime": "accepted"} if date else {}))
    def on_mkcol(self, h, user, rel):
        if h.unread: raise Error(415, "a folder has no content")
        p = self.place(user, rel)
        if p.exists(): raise Error(405, "that name is already used")
        self.files().folder(self.req(h, user, rel)); self.say(h, 201)
    def on_delete(self, h, user, rel):
        if "/" not in rel: raise Error(403, "that can't be deleted")
        f = self.files(); p = f.at(user, rel)
        if p.name.startswith("._") and p.is_file(): p.unlink()  # a Mac's notes about another file: nothing for the trash
        else: f.delete(self.req(h, user, rel))
        self.say(h, 204)
    def goal(self, h, user):
        u = urlsplit(h.headers.get("Destination", ""))
        if u.netloc and u.netloc.lower() != h.headers.get("Host", "").lower(): raise Error(502, "that is another server")
        if not u.path.startswith("/dav/"): raise Error(400, "Destination is needed")
        return self.clean(user, u.path)
    def on_move(self, h, user, rel, copy=False):
        if "/" not in rel: raise Error(403, "that can't be moved")
        f = self.files(); p = f.at(user, rel); to = self.goal(h, user); q = self.place(user, to); had = q.exists()
        if not copy: f.keep_drives(p)
        if p == q or p in q.parents or q in p.parents: raise Error(403, "it can't go there")
        if had and h.headers.get("Overwrite", "T").strip().upper() == "F": raise Error(412, "that name is already used")
        if p.stat().st_dev == q.parent.stat().st_dev and not copy: made, tmp = p, None
        else:
            f.room(q.parent, sum(x.stat().st_size for x in ([p] if p.is_file() else p.rglob("*")) if x.is_file() and not x.is_symlink())); tmp = Path(tempfile.mkdtemp(dir=f.tmp if f.main_disk(q.parent) else q.parent, prefix=".voidcloud-tmp-")); made = tmp / "it"
        try:
            if tmp:
                if p.is_dir(): shutil.copytree(p, made, ignore=lambda d, names: [n for n in names if n.startswith(".voidcloud-") or os.path.islink(os.path.join(d, n))])
                else: shutil.copy2(p, made)
            with f.naming:
                if q.exists():
                    f.keep_drives(q)
                    if f.main_disk(q.parent): f.bury(q, f.space(user, to)[1], to.rpartition("/")[0])
                    else: shutil.rmtree(q) if q.is_dir() else q.unlink()
                os.rename(made, q)
            if tmp and not copy: f.delete(self.req(h, user, rel))
        finally:
            if tmp: shutil.rmtree(tmp, ignore_errors=True)
        if not copy: f.places.moved(user.name, rel, to)
        f.told(); self.say(h, 204 if had else 201)
    def on_copy(self, h, user, rel): self.on_move(h, user, rel, True)

    # --- locks: programs that need them get one, but it stops nobody. The last one to save wins, and the version before is in the trash ---
    def on_lock(self, h, user, rel):
        new = False
        if rel and not self.place(user, rel).exists(): self.place(user, rel).touch(0o644); new = True
        k = "urn:uuid:" + "-".join(secrets.token_hex(n) for n in (4, 2, 2, 2, 6)); old = re.search(r"<(urn:uuid:[0-9a-f-]{36})>", h.headers.get("If", "")); k = old[1] if old else k
        self.say(h, 201 if new else 200, f'<?xml version="1.0" encoding="utf-8"?><D:prop xmlns:D="DAV:"><D:lockdiscovery><D:activelock><D:locktype><D:write/></D:locktype><D:lockscope><D:exclusive/></D:lockscope><D:depth>0</D:depth><D:timeout>Second-600</D:timeout><D:locktoken><D:href>{k}</D:href></D:locktoken><D:lockroot><D:href>{escape(self.href(rel, False))}</D:href></D:lockroot></D:activelock></D:lockdiscovery></D:prop>', Lock_Token=f"<{k}>")
    def on_unlock(self, h, user, rel): self.say(h, 204)
    def on_proppatch(self, h, user, rel): self.files().at(user, rel); raise Error(403, "only the content of files can be changed")
