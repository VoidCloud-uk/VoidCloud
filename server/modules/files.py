"""Files. Everyone has a private space ("mine") and all share one ("shared"). Opened USB drives appear in "shared".

Paths look like mine/Photos/a.jpg. Apps can't see any of this. Deleted things wait in the trash for 30 days.
"""
import collections, errno, hashlib, json, os, re, secrets, shutil, stat, tarfile, tempfile, threading, time, zipfile
from pathlib import Path
from accounts import User
import peek, store
from places import Places
from core import INLINE, Download, Error, Module, route, safe_path
from problems import words

JUNK = {".ds_store", "thumbs.db", "desktop.ini"}  # left behind by Macs and Windows
KEEP_FREE, TRASH_DAYS, HIDDEN, HALF, ARCHIVES = 1 << 30, 30, ".voidcloud-", ".voidcloud-half-", (".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2")  # uploads never fill the main disk completely


SORTS = {k: set(v.split()) for k, v in {"pictures": "jpg jpeg png gif webp avif heic bmp svg tif tiff ico", "videos": "mp4 mkv mov avi webm m4v wmv ts mpg mpeg", "music": "mp3 flac m4a ogg opus wav aac wma", "documents": "pdf doc docx odt rtf txt md pages ppt pptx key odp epub log xls xlsx csv ods numbers"}.items()}
class Files(Module):
    title, order, access = "Files", 20, "user"
    def start(self):
        self.shared, self.homes, self.bin, self.tmp = (self.data.resolve() / n for n in ("files", "homes", "trash", "tmp")); self.hunts, self.jobs, self.copying, self.sharing, self.naming = {}, {}, threading.Lock(), threading.Lock(), threading.Lock()
        self.share_file = self.data / "private" / "shares.json"; self.shares = store.load(self.share_file, {}); self.lines, self.arrived, self.kept_old = {}, {}, {}; self.places = Places(self.data / "private" / "places.json", self.accounts)
        for d in (self.shared, self.homes, self.bin, self.tmp):
            d.mkdir(exist_ok=True)
            if d != self.shared or d.stat().st_mode & 0o777 != 0o750: d.chmod(0o700)  # 750: TV streaming may look inside, see helper.py
        self.peeking = threading.Lock()  # one at a time, they take some memory
        self.sweep(self.tmp, True)
        for d in self.shared.glob("USB-*"):  # empty leftovers of drives that were open when the box restarted
            if d.is_dir() and not d.is_symlink() and not os.path.ismount(d) and not any(d.iterdir()): d.rmdir()
        self.tidy()

    @staticmethod
    def sweep(folder, all_of_it=False):
        """Take away what copies and uploads left behind when they were cut off. Half an upload is kept for a day, so it can go on."""
        try:
            for x in list(folder.iterdir()):
                try:
                    if x.name.startswith(HALF): time.time() - x.stat().st_mtime > 86400 and x.unlink()
                    elif all_of_it or x.name.startswith(HIDDEN + "tmp-"): shutil.rmtree(x) if x.is_dir() and not x.is_symlink() else x.unlink()
                except OSError as e: print("could not clean up", x.name, e, flush=True)
        except OSError: pass
    # --- finding things ----------------------------------------------------
    def space(self, user, rel):
        """The folder a path starts in, and the name of its trash."""
        first = rel.strip("/").split("/")[0]
        if first == "shared": return self.shared, "shared"
        if first != "mine": raise Error(404, "paths start with mine or shared")
        if not user.name: raise Error(409, "create an account first")
        home = self.homes / user.name; home.mkdir(mode=0o700, exist_ok=True); return home, "home-" + user.name
    def at(self, user, rel, need=True):
        root = self.space(user, rel)[0]; inner = rel.strip("/").partition("/")[2]; p = root / safe_path(inner) if inner else root
        if not p.resolve().is_relative_to(root): raise Error(400, "unsafe path")
        if HIDDEN in rel.lower() or self.is_backup(root, p): raise Error(404, "no such file or folder")
        if need and not p.exists(): raise Error(404, "no such file or folder")
        return p
    def is_backup(self, root, p):
        """USB drives often have several spellings for one name (VOIDCL~1), so this looks at which folder it really is."""
        if root != self.shared or not p.is_relative_to(root) or p == root or not (top := root / p.relative_to(root).parts[0]).name.startswith("USB-"): return False
        try: secret = os.stat(top / ".voidcloud-backup")
        except OSError: return False
        while p != top and p != root:
            try:
                if os.path.samestat(os.stat(p), secret): return True
            except OSError: pass
            p = p.parent
        return False
    def new(self, user, rel, parents=False):
        if HIDDEN in rel: raise Error(400, "that name can't be used")
        p = self.at(user, rel, False)
        if p == self.space(user, rel)[0]: raise Error(400, "a name is required")
        if any(len(os.fsencode(x)) > 255 for x in p.parts) or any(ord(c) < 32 for c in rel): raise Error(400, "that name can't be used")
        if parents: p.parent.mkdir(parents=True, exist_ok=True)
        if not p.parent.is_dir(): raise Error(404, "no such folder")
        return p
    def take_in(self):
        """Things deleted over the network drive wait in .voidcloud-bin (see helper.py). Put them into the real trash."""
        for root, space, bin_ in [(self.shared, "shared", "shared"), *((h, "mine", "home-" + h.name) for h in self.homes.iterdir() if h.is_dir())]:
            top = root / ".voidcloud-bin"
            if not top.is_dir() or top.is_symlink(): continue
            todo, seen = [top], []
            while todo:
                d = todo.pop(); seen.append(d); rel = d.relative_to(top)
                for x in list(d.iterdir()):
                    if x.is_dir() and not x.is_symlink() and (root / rel / x.name).is_dir(): todo.append(x); continue  # only some of this folder was deleted
                    self.bury(x, bin_, "/".join((space, *rel.parts)))
            for d in reversed(seen):
                try: d.rmdir()
                except OSError: pass
    def bury(self, p, bin_, came):
        d = self.bin / bin_ / secrets.token_hex(8); d.mkdir(parents=True)
        try: store.save(d / "info.json", {"name": p.name, "from": came, "folder": p.is_dir(), "deleted": int(time.time())}, False); p.rename(d / "item")
        except OSError: shutil.rmtree(d, True); raise
        return d.name
    def told(self):
        for m in self.cloud.modules: m.files_changed()
    def main_disk(self, p): return p.stat().st_dev == self.tmp.stat().st_dev
    def keep_drives(self, p):
        if any(Path(m) == p or p in Path(m).parents for m in self.box.mounts()[1]): raise Error(409, "that is an open USB drive. Eject it on the Disks page first")
        for m in self.cloud.modules:
            for k, why in m.kept().items():
                if k == p or p in k.parents: raise Error(409, why)
    @staticmethod
    def spare(folder, name):
        """name, or name (2) and so on if it is taken."""
        stem, dot, end = name.rpartition(".") if "." in name.lstrip(".") else (name, "", ""); p, n = folder / name, 2
        while p.exists() or p.is_symlink(): p = folder / f"{stem} ({n}){dot}{end}"; n += 1
        return p
    def room(self, folder, size):
        if size > shutil.disk_usage(folder).free - (KEEP_FREE if self.main_disk(folder) else 0): raise Error(507, "not enough space on the disk")
    @staticmethod
    def entry(e, **more):
        s = e.stat(follow_symlinks=False); folder = e.is_dir(follow_symlinks=False)
        return {"name": e.name, "folder": folder, "size": s.st_size, "modified": int(s.st_mtime), "view": not folder and os.path.splitext(e.name)[1].lower() in INLINE, **more}

    @route("GET", "/files", access="user")
    def list(self, req):
        p = self.at(req.user, req.get("path"))
        if not p.is_dir(): raise Error(400, "not a folder")
        with os.scandir(p) as it: out = [self.entry(e) for e in it if not (e.name.startswith((HIDDEN, "._")) or e.name.lower() in JUNK)]
        return {"entries": out, "usb": not self.main_disk(p)}
    # --- places: starred, recent, and what there is to know about one thing ---
    def cards(self, req, paths):
        """Things from different folders, as a list. What is gone, or hidden from this person, is left out."""
        out = []
        for rel in paths:
            try: p = self.at(req.user, rel); s = p.stat(); folder = p.is_dir(); out.append({"path": rel, "name": p.name, "folder": folder, "size": s.st_size, "modified": int(s.st_mtime), "view": not folder and p.suffix.lower() in INLINE})
            except (Error, OSError): pass
        return out
    @route("GET", "/files/places", access="user")
    def list_places(self, req):
        d = shutil.disk_usage(self.shared)
        try: usb = sorted(x.name for x in self.shared.glob("USB-*") if not self.main_disk(x))
        except OSError: usb = []
        return {"stars": self.cards(req, self.places.of(req.user.name)["stars"]) if req.user.name else [], "usb": usb, "free": max(0, d.free - KEEP_FREE), "total": d.total}
    @route("GET", "/files/recent", access="user")
    def recent(self, req):
        seen = dict(self.places.of(req.user.name)["recent"]) if req.user.name else {}; return {"entries": [{**c, "seen": seen[c["path"]]} for c in self.cards(req, seen) if not c["folder"]]}
    @route("POST", "/files/star", access="user")
    def star(self, req):
        if not req.user.name: raise Error(409, "create an account first")
        rel, on = req.get("path").strip("/"), req.get("on") == "1"
        if on and self.at(req.user, rel) == self.space(req.user, rel)[0]: raise Error(400, "choose a file or folder")
        if not self.places.star(req.user.name, rel, on): raise Error(409, "that is too many stars. Remove one first")
        return {"star": on}
    @route("GET", "/files/info", access="user")
    def about(self, req):
        """Everything about one file or folder. A folder is counted for at most 6 seconds."""
        rel = req.get("path").strip("/"); p = self.at(req.user, rel); s = p.stat(); out = {"name": p.name, "folder": p.is_dir(), "size": s.st_size, "modified": int(s.st_mtime), "files": 0, "folders": 0, "whole": True, "star": bool(req.user.name) and rel in self.places.of(req.user.name)["stars"], "links": len([1 for x in self.shares.values() if x["path"] == rel and x["user"] == req.user.name and self.share_ok(x)])}
        if out["folder"]:
            out["size"], todo, end = 0, [p], time.monotonic() + 6
            while todo:
                if time.monotonic() > end: out["whole"] = False; break
                try:
                    with os.scandir(todo.pop()) as it:
                        for e in it:
                            if e.name.startswith(HIDDEN): continue
                            if e.is_dir(follow_symlinks=False): out["folders"] += 1; todo.append(e.path)
                            else: out["files"] += 1; out["size"] += e.stat(follow_symlinks=False).st_size
                except OSError: pass
        return out
    @route("GET", "/files/search", access="user")
    def search(self, req):
        """Names containing the words, in this folder and below, nearest first. No path: everywhere. kind: only pictures, videos, music or documents.
        Stops after 10 seconds or 200 results. turn=page.3: also stops when turn page.4 arrives, so typing doesn't keep the drive busy."""
        roots = [req.get("path").strip("/")] if req.get("path") else [*(["mine"] if req.user.name else []), "shared"]; words, end, out, complete = req.get("q").lower().split(), time.time() + 10, [], True
        only = req.get("kind"); fits = SORTS.get(only)
        if only and not fits: raise Error(400, "there is no such kind")
        if not words and not only: raise Error(400, "type something to search for")
        turn = re.fullmatch(r"([a-z0-9]{1,20})\.(\d{1,9})", req.get("turn")); who = turn and (req.user.name, turn[1]); mine = turn and int(turn[2])
        if turn:
            if len(self.hunts) > 200: self.hunts.clear()
            self.hunts[who] = max(mine, self.hunts.get(who, 0))
        todo = collections.deque((r, self.at(req.user, r), self.at(req.user, r)) for r in roots)
        while todo:
            if time.time() > end or len(out) >= 200 or (turn and self.hunts.get(who, mine) != mine): complete = False; break
            top, root, d = todo.popleft()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        if e.name.startswith((HIDDEN, "._")) or e.name.lower() in JUNK: continue
                        if e.is_dir(follow_symlinks=False): todo.append((top, root, e.path))
                        if all(w in e.name.lower() for w in words) and (not only or (e.name.lower().rpartition(".")[2] in fits and not e.is_dir(follow_symlinks=False))): rel = os.path.relpath(d, root); rel = "" if rel == "." else rel; out.append(self.entry(e, inside=rel, path="/".join(x for x in (top, rel, e.name) if x)))
            except OSError: pass
        return {"entries": out[:200], "complete": complete}
    @route("GET", "/files/text", access="user")
    def text(self, req):
        p = self.at(req.user, req.get("path"))
        if not p.is_file(): raise Error(400, "not a file")
        with open(p, "rb") as f: raw = f.read(200_000)
        if b"\0" in raw[:4000]: raise Error(415, "this is not a text file")
        whole = p.stat().st_size <= len(raw); self.places.seen(req.user.name, req.get("path").strip("/"))
        try: return {"text": raw.decode(), "whole": whole, "editable": whole}
        except UnicodeDecodeError: return {"text": raw.decode("latin-1"), "whole": whole, "editable": False}  # saving would change its characters

    @route("GET", "/files/peek", access="user")
    def peek(self, req):
        """What is inside a document, a table or a zip, see peek.py."""
        p = self.at(req.user, req.get("path"))
        if not p.is_file(): raise Error(400, "not a file")
        if p.suffix.lower() not in peek.KINDS: raise Error(415, "this kind of file can't be shown")
        if not self.peeking.acquire(timeout=20): raise Error(503, "the box is busy. Try again in a moment")
        try: out = peek.look(p)
        except peek.Unreadable as e: raise Error(415, str(e))
        finally: self.peeking.release()
        self.places.seen(req.user.name, req.get("path").strip("/")); return out

    # --- changing things ---------------------------------------------------
    @route("PUT", "/files", access="user")
    def save(self, req):
        """overwrite=1 replaces a file, spare=1 picks a free name instead. modified: the file's own date, in seconds."""
        if not req.has_size(): raise Error(411, "Content-Length is required")
        p = self.new(req.user, req.get("path"), req.get("parents") == "1"); replace, spare, date = req.get("overwrite") == "1", req.get("spare") == "1", req.get("modified")
        if not spare and (p.is_dir() or (p.exists() and not replace)): raise Error(409, "that name is already used")
        if req.get("part"): return self.save_part(req, p, replace, spare, date)
        self.room(p.parent, req.size); same = self.main_disk(p.parent); fd, name = tempfile.mkstemp(dir=self.tmp if same else p.parent, prefix=HIDDEN + "tmp-"); os.close(fd)
        try: req.save_file(name, reserve=same); return self.put(req, Path(name), p, replace, spare, date, same)
        finally: Path(name).unlink(missing_ok=True)
    def put(self, req, made, p, replace, spare, date, same):
        """A finished upload takes its place. What was there before goes to the trash."""
        if same: os.chmod(made, 0o644)
        if re.fullmatch(r"[0-9]{1,11}", date) and 0 < int(date) < time.time() + 86400: os.utime(made, (int(date), int(date)))
        with self.naming:
            if spare: p = self.spare(p.parent, p.name)
            elif p.exists():
                if p.is_dir() or not replace: raise Error(409, "that name is already used")
                if same and p.stat().st_size and (p.stat().st_size > 1 << 20 or time.time() - self.kept_old.get(str(p), 0) > 600):  # someone who saves a text every minute doesn't need every version
                    self.kept_old = {k: t for k, t in self.kept_old.items() if time.time() - t < 600}; self.kept_old[str(p)] = time.time()
                    try: self.bury(p, self.space(req.user, req.get("path"))[1], req.get("path").strip("/").rpartition("/")[0])
                    except OSError as e: print("the old version could not go to the trash:", e, flush=True)
            os.replace(made, p)
        self.places.seen(req.user.name, "/".join(x for x in (req.get("path").strip("/").rpartition("/")[0], p.name) if x)); self.told(); return {"saved": p.name}
    # --- uploads that go on after the line was cut ---
    def half(self, req, folder):
        k = req.get("part")
        if not re.fullmatch(r"[0-9a-f]{16,64}", k): raise Error(400, "part must be a hex number")
        k = hashlib.sha256(f"{req.user.name}|{k}".encode()).hexdigest()[:32]; return k, (self.tmp if self.main_disk(folder) else folder) / (HALF + k)
    def save_part(self, req, p, replace, spare, date):
        """part: a number the page made up for this upload. at: how much is here already. total: the size of the whole file."""
        k, f = self.half(req, p.parent); at, total = req.get("at", "0"), req.get("total")
        if not re.fullmatch(r"[0-9]{1,14}", at) or not re.fullmatch(r"[0-9]{1,14}", total) or int(at) + req.size != int(total): raise Error(400, "at and total must fit the upload")
        at, old, mine = int(at), self.lines.get(k), (req.handler.connection, threading.Event())
        if old:  # the line before this one hangs: the browser gave it up long ago
            try: old[0].shutdown(2)
            except OSError: pass
            if not old[1].wait(20): raise Error(409, "the part before this one is still being saved. Try again in a moment")
        self.lines[k] = mine
        try:
            if k in self.arrived: req.handler.close_connection = True; return {"saved": self.arrived[k]}  # it was all here, only our answer got lost
            have = f.stat().st_size if f.exists() else 0
            if at > have: raise Error(409, "the upload has to start again")
            same = self.main_disk(p.parent); self.room(p.parent, req.size); req.save_file(f, reserve=same, at=at)
            out = self.put(req, f, p, replace, spare, date, same); self.arrived = dict([*self.arrived.items()][-200:]); self.arrived[k] = out["saved"]; return out
        finally:
            if self.lines.get(k) is mine: del self.lines[k]
            mine[1].set()
    @route("GET", "/files/half", access="user")
    def how_far(self, req):
        """How much of an upload is here: {"at": bytes, "saved": its name once it is whole}"""
        p = self.new(req.user, req.get("path"), req.get("parents") == "1"); k, f = self.half(req, p.parent)
        if line := self.lines.get(k):
            try: line[0].shutdown(2)
            except OSError: pass
            line[1].wait(20)
        if k in self.arrived: return {"at": 0, "saved": self.arrived[k]}
        n = f.stat().st_size if f.exists() else 0; return {"at": n // 4096 * 4096, "saved": ""}
    @route("POST", "/files/folder", access="user")
    def folder(self, req):
        p = self.new(req.user, req.get("path"))
        if p.exists(): raise Error(409, "that name is already used")
        p.mkdir(); return {"created": p.name}
    @route("POST", "/files/rename", access="user")
    def rename(self, req):
        rel, name = req.get("path").strip("/"), req.get("name"); p = self.new(req.user, rel); self.at(req.user, rel); self.keep_drives(p)
        if "/" in name or "\\" in name or name in ("", ".", ".."): raise Error(400, "that name can't be used")
        to = self.new(req.user, rel.rpartition("/")[0] + "/" + name)
        if to.exists() and not to.samefile(p): raise Error(409, "that name is already used")
        p.rename(to); self.places.moved(req.user.name, rel, rel.rpartition("/")[0] + "/" + name); self.told(); return {"renamed": name}
    @route("POST", "/files/rename-many", access="user")
    def rename_many(self, req):
        """{"folder": "mine/a", "names": {"old": "new", ...}}: all of them or none. Names may swap places."""
        d = req.json(); at, names = d.get("folder"), d.get("names")
        if not isinstance(at, str) or not isinstance(names, dict) or not 1 <= len(names) <= 500 or not all(isinstance(v, str) for v in names.values()): raise Error(400, "expected a folder and names")
        at = at.strip("/"); folder = self.at(req.user, at); todo = []
        for a, b in names.items():
            for n in (a, b):
                if "/" in n or "\\" in n or n in ("", ".", ".."): raise Error(400, f"the name {n!r} can't be used")
            p, to = self.new(req.user, f"{at}/{a}"), self.new(req.user, f"{at}/{b}"); self.at(req.user, f"{at}/{a}"); self.keep_drives(p)
            if a != b: todo.append((p, to))
        if len(set(names.values())) < len(names): raise Error(409, "two of them would get the same name")
        free = lambda p, to: not (to.exists() or to.is_symlink()) or to.samefile(p)
        with self.naming:
            for p, to in todo:
                if to.name not in names and not free(p, to): raise Error(409, f"there is already something named {to.name}")
            done = len(todo)
            while todo:
                k = next((k for k, x in enumerate(todo) if free(*x)), None)
                if k is None: p, to = todo[0]; new = folder / f".voidcloud-{secrets.token_hex(6)}"; todo[0] = (new, to)  # they swap names: one steps aside
                else: p, new = todo.pop(k)
                p.rename(new); self.places.moved(req.user.name, f"{at}/{p.name}", f"{at}/{new.name}")
        self.told(); return {"renamed": done}
    @route("POST", "/files/move", access="user")
    def move(self, req): return self.transfer(req, True)
    @route("POST", "/files/copy", access="user")
    def copy(self, req): return self.transfer(req, False)
    def transfer(self, req, move):
        """Into the folder "to". Moving within one disk is instant; everything else becomes a job."""
        p, to = self.new(req.user, req.get("path")), self.at(req.user, req.get("to")); self.at(req.user, req.get("path"))
        if not to.is_dir(): raise Error(400, "not a folder")
        if p == to or p in to.parents: raise Error(409, "a folder can't go inside itself")
        if move:
            self.keep_drives(p)
            if p.parent == to: return {"done": True, "name": p.name}
            if p.stat().st_dev == to.stat().st_dev:
                with self.naming: new = self.spare(to, p.name); p.rename(new)
                self.places.moved(req.user.name, req.get("path").strip("/"), req.get("to").strip("/") + "/" + new.name); self.told(); return {"done": True, "name": new.name}
        self.tidy_jobs()
        return self.begin(req, "Moving" if move else "Copying", p.name, self.work, p, to, move)
    def tidy_jobs(self):
        if len([j for j in self.jobs.values() if j["state"] in ("waiting", "running")]) >= 50: raise Error(429, "too many copies are waiting")
        self.jobs = {k: j for k, j in self.jobs.items() if j["state"] in ("waiting", "running") or time.time() - j["ended"] < 60}
    def begin(self, req, what, name, fn, *args):
        k = secrets.token_hex(8); job = self.jobs[k] = {"id": k, "user": req.user.name, "what": what, "name": name, "size": 0, "done": 0, "state": "waiting", "error": "", "note": "", "ended": 0}
        threading.Thread(target=fn, args=(job, *args), daemon=True).start(); return {"job": k}
    def went_wrong(self, job, e):
        job["state"], job["error"] = "failed", str(e) if isinstance(e, Error) else words(e)[1]
        if not isinstance(e, Error): self.cloud.problems.caught(f"{job['what']} {job['name']}", e)
    def work(self, job, p, to, move):
        tmp = None
        try:
            with self.copying:  # one at a time: a hard drive is much slower doing two things at once
                if job["state"] != "waiting": return
                job["state"] = "running"; todo = [(p, Path(p.name))]; plan, odd = [], 0
                while todo:
                    src, rel = todo.pop()
                    if src.is_symlink() or src.name.startswith(HIDDEN): odd += 1; continue
                    if src.is_dir(): plan.append((src, rel, True)); todo += [(c, rel / c.name) for c in src.iterdir()]
                    elif src.is_file(): plan.append((src, rel, False)); job["size"] += src.stat().st_size
                    else: odd += 1
                self.room(to, job["size"]); tmp = Path(tempfile.mkdtemp(dir=self.tmp if self.main_disk(to) else to, prefix=HIDDEN + "tmp-")); buf = memoryview(bytearray(1 << 20))
                copied = []
                for src, rel, folder in plan:
                    if folder: (tmp / rel).mkdir(); continue
                    before = src.stat()
                    with open(src, "rb", buffering=0) as i, open(tmp / rel, "wb", buffering=0) as o:
                        while n := i.readinto(buf):
                            if job["state"] == "stopped": return
                            v = buf[:n]
                            while v: v = v[o.write(v):]
                            job["done"] += n
                        os.fsync(o.fileno()) if move else None
                    os.utime(tmp / rel, (before.st_mtime, before.st_mtime)); copied.append((src, before))
                if job["state"] == "stopped": return
                with self.naming: os.rename(tmp / p.name, self.spare(to, p.name))
                if move: self.clear(job, plan, copied, odd)
                elif odd: job["note"] = f"{odd} links or special files were left out"
                job["state"] = "done"; self.told()
        except Exception as e: self.went_wrong(job, e)
        finally:
            job["ended"] = time.time()
            if tmp: shutil.rmtree(tmp, ignore_errors=True)
    @staticmethod
    def clear(job, plan, copied, odd):
        """The last step of a move: take away the originals, but only what was really copied."""
        left = odd
        for src, before in copied:
            try:
                now = src.stat()
                if (now.st_size, now.st_mtime_ns) == (before.st_size, before.st_mtime_ns): src.unlink()
                else: left += 1  # someone changed it meanwhile
            except FileNotFoundError: pass
            except OSError: left += 1
        for src, _, folder in reversed(plan):
            if folder:
                try: src.rmdir()
                except OSError: left = left or 1  # something new was put into it
        if left: job["note"] = "Some things stayed in the old place, because they changed while they were moved"
    @route("POST", "/files/pack", access="user")
    def pack(self, req):
        """{"paths": [...], "to": a folder}: put them into a new .zip there"""
        d = req.json(); paths, to = d.get("paths"), d.get("to")
        if not isinstance(paths, list) or not 0 < len(paths) <= 1000 or not all(isinstance(p, str) for p in [*paths, to]): raise Error(400, "choose 1 to 1000 files")
        things, folder = [self.at(req.user, p) for p in paths], self.at(req.user, to)
        if not folder.is_dir(): raise Error(400, "not a folder")
        name = (things[0].name if things[0].is_dir() else things[0].stem) if len(things) == 1 else "Files"; self.tidy_jobs(); return self.begin(req, "Making", name + ".zip", self.zip_up, things, folder)
    def zip_up(self, job, things, to):
        tmp = None
        try:
            with self.copying:
                if job["state"] != "waiting": return
                job["state"] = "running"; plan, used, odd = [], set(), 0
                for t in things:
                    top, n = t.name, 2
                    while top.lower() in used: top = f"{t.stem} ({n}){t.suffix}"; n += 1
                    used.add(top.lower()); todo = [(t, top)]
                    while todo:
                        src, rel = todo.pop()
                        if src.is_symlink() or src.name.startswith(HIDDEN): odd += 1
                        elif src.is_dir(): plan.append((src, rel + "/")); todo += [(c, f"{rel}/{c.name}") for c in src.iterdir()]
                        elif src.is_file(): plan.append((src, rel)); job["size"] += src.stat().st_size
                        else: odd += 1
                self.room(to, job["size"]); fd, tmp = tempfile.mkstemp(dir=self.tmp if self.main_disk(to) else to, prefix=HIDDEN + "tmp-")
                with os.fdopen(fd, "wb") as out, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                    for src, rel in plan:
                        i = zipfile.ZipInfo.from_file(src, os.fsencode(rel).decode(errors="replace"), strict_timestamps=False)
                        if rel.endswith("/"): z.writestr(i, b""); continue
                        ready = src.suffix.lower() in INLINE or src.name.lower().endswith((*ARCHIVES, ".gz", ".7z", ".rar")); i.compress_type = zipfile.ZIP_STORED if ready else zipfile.ZIP_DEFLATED; i._compresslevel = 1  # pictures and films don't get smaller, and this box is slow
                        with open(src, "rb") as f, z.open(i, "w", force_zip64=i.file_size > 1 << 30) as o:
                            while c := f.read(1 << 20):
                                if job["state"] == "stopped": return
                                o.write(c); job["done"] += len(c)
                if self.main_disk(to): os.chmod(tmp, 0o644)
                with self.naming: os.rename(tmp, self.spare(to, job["name"]))
                if odd: job["note"] = f"{odd} links or special files were left out"
                job["done"] = job["size"]; job["state"] = "done"; self.told()
        except Exception as e: self.went_wrong(job, e)
        finally:
            job["ended"] = time.time()
            if tmp: Path(tmp).unlink(missing_ok=True)
    @route("POST", "/files/unpack", access="user")
    def unpack(self, req):
        """Open a .zip or .tar file into a new folder next to it."""
        p = self.at(req.user, req.get("path")); end = next((e for e in sorted(ARCHIVES, key=len, reverse=True) if p.name.lower().endswith(e)), "")
        if not end or not p.is_file(): raise Error(400, "only .zip and .tar files can be unpacked")
        self.tidy_jobs(); return self.begin(req, "Unpacking", p.name, self.open_up, p, p.name[:-len(end)] or "Unpacked")
    def open_up(self, job, p, name):
        tmp = None
        try:
            with self.copying:
                if job["state"] != "waiting": return
                job["state"] = "running"; to = p.parent; tmp = Path(tempfile.mkdtemp(dir=self.tmp if self.main_disk(to) else to, prefix=HIDDEN + "tmp-")); out = tmp / "out"; out.mkdir(); left = [0]
                def put(inside, source, size, when=0):
                    where = safe_path(inside.encode(errors="surrogateescape").decode(errors="replace"))
                    if any(x.lower().startswith(HIDDEN) for x in where.parts): return
                    dst = out / where; dst.parent.mkdir(parents=True, exist_ok=True); n = 0
                    with source as i, open(dst, "wb") as o:
                        while c := i.read(1 << 20):
                            if job["state"] == "stopped": raise InterruptedError
                            n += len(c); left[0] -= len(c)
                            if left[0] <= 0: self.room(to, len(c)); left[0] = 256 << 20  # what the file says about its size may be a lie
                            o.write(c)
                    job["done"] += size or n
                    if when: os.utime(dst, (when, when))
                if zipfile.is_zipfile(p):
                    with zipfile.ZipFile(p) as z:
                        items = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/") and stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG)]
                        if any(i.flag_bits & 1 for i in items): raise Error(415, "it is locked with a password. Unpack it on a computer")
                        job["size"] = sum(i.file_size for i in items); self.room(to, job["size"])
                        for i in items:
                            try: when = time.mktime((*i.date_time, 0, 0, -1))
                            except (ValueError, OverflowError): when = 0
                            put(i.filename, z.open(i), i.file_size, when)
                else:
                    job["size"] = p.stat().st_size
                    with open(p, "rb") as raw, tarfile.open(fileobj=raw, mode="r:*") as t:
                        for i in t:
                            if i.isreg(): put(i.name, t.extractfile(i), 0, max(0, i.mtime)); job["done"] = raw.tell()
                inside = list(out.iterdir())
                if not inside: raise Error(400, "there is nothing in it")
                made = inside[0] if len(inside) == 1 and inside[0].is_dir() else out  # often everything is in one folder already
                with self.naming: os.rename(made, self.spare(to, inside[0].name if made != out else name))
                job["done"] = job["size"]; job["state"] = "done"; self.told()
        except InterruptedError: pass
        except (zipfile.BadZipFile, tarfile.TarError, EOFError, NotImplementedError, RuntimeError) as e: print("unpack:", repr(e), flush=True); job["state"], job["error"] = "failed", "the file is damaged, or packed in a way this box doesn't know"
        except Exception as e: self.went_wrong(job, e)
        finally:
            job["ended"] = time.time()
            if tmp: shutil.rmtree(tmp, ignore_errors=True)
    @route("GET", "/files/jobs", access="user")
    def list_jobs(self, req): return {"jobs": [{k: j[k] for k in ("id", "what", "name", "size", "done", "state", "error", "note")} for j in self.jobs.values() if j["user"] == req.user.name]}
    @route("DELETE", "/files/jobs/{id}", access="user")
    def stop_job(self, req, k):
        j = self.jobs.get(k)
        if not j or j["user"] != req.user.name: raise Error(404, "no such copy")
        if j["state"] in ("waiting", "running"): j["state"] = "stopped"
        return {"ok": True}

    # --- trash -------------------------------------------------------------
    @route("DELETE", "/files", access="user")
    def delete(self, req):
        """Moves to the trash. On USB drives there is no trash, so it is deleted at once."""
        p = self.new(req.user, req.get("path")); self.at(req.user, req.get("path")); self.keep_drives(p)
        if not self.main_disk(p.parent): shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink(); self.told(); return {"deleted": p.name, "trash": False}
        k = self.bury(p, self.space(req.user, req.get("path"))[1], req.get("path").strip("/").rpartition("/")[0]); self.told()
        return {"deleted": p.name, "trash": True, "id": k}  # the id is what Undo needs
    def trashed(self, user, space):
        _, name = self.space(user, space); d = self.bin / name; out = []
        for x in d.iterdir() if d.is_dir() else ():
            try: i = json.loads((x / "info.json").read_text())
            except (OSError, ValueError): i = {"name": "Something without a name", "from": space, "folder": (x / "item").is_dir(), "deleted": int(x.stat().st_mtime)}  # its label was damaged, the thing itself is there
            if (x / "item").exists() or (x / "item").is_symlink(): out.append((x, i))
        return out
    @route("GET", "/files/trash", access="user")
    def trash(self, req): self.take_in(); return {"entries": sorted(({"id": x.name, "space": s, **i} for s in ("mine", "shared") if s == "shared" or req.user.name for x, i in self.trashed(req.user, s)), key=lambda i: -i["deleted"]), "days": TRASH_DAYS}
    def one(self, req, k):
        for x, i in self.trashed(req.user, req.get("space")):
            if x.name == k: return x, i
        raise Error(404, "that is no longer in the trash")
    @route("POST", "/files/trash/{id}/restore", access="user")
    def restore(self, req, k):
        x, i = self.one(req, k)
        try: to = self.at(req.user, i["from"])
        except Error: to = self.space(req.user, req.get("space"))[0]  # its old folder is gone
        if not to.is_dir() or not self.main_disk(to): to = self.space(req.user, req.get("space"))[0]
        p = self.spare(to, i["name"]); (x / "item").rename(p); shutil.rmtree(x); self.told(); return {"restored": p.name}
    @route("DELETE", "/files/trash/{id}", access="user")
    def erase(self, req, k): shutil.rmtree(self.one(req, k)[0]); return {"ok": True}
    @route("DELETE", "/files/trash", access="user")
    def empty(self, req):
        for x, _ in self.trashed(req.user, req.get("space")): shutil.rmtree(x)
        return {"ok": True}
    def tidy(self):
        """Erase what has been in the trash too long. Runs at start and then once a day."""
        try: self.take_in()
        except OSError as e: print("the trash of the network drive:", e, flush=True)
        self.sweep(self.tmp)
        for d in self.shared.glob("USB-*"): self.sweep(d)
        for info in self.bin.glob("*/*/info.json"):
            try:
                if time.time() - json.loads(info.read_text())["deleted"] > TRASH_DAYS * 86400: shutil.rmtree(info.parent)
            except (OSError, ValueError, KeyError): pass
        t = threading.Timer(86400, self.tidy); t.daemon = True; t.start()

    # --- downloads ---------------------------------------------------------
    @route("POST", "/files/seen", access="user")
    def opened(self, req):
        """Someone looked at a photo or film. Making its small picture doesn't count."""
        if self.at(req.user, req.get("path")).is_file(): self.places.seen(req.user.name, req.get("path").strip("/"))
        return {"ok": True}
    @route("POST", "/files/link", access="user")
    def link(self, req):
        """quiet=1: not opened by the person, so it stays out of Recent."""
        p = self.at(req.user, req.get("path")); p.is_file() and req.get("quiet") != "1" and self.places.seen(req.user.name, req.get("path").strip("/")); return self.cloud.link(p, req.user, req.get("view") == "1")
    @route("POST", "/files/zip", access="user")
    def zip(self, req):
        """{"paths": [...]}: one address that gives them all as a .zip"""
        paths = req.json().get("paths")
        if not isinstance(paths, list) or not 0 < len(paths) <= 1000 or not all(isinstance(p, str) for p in paths): raise Error(400, "choose 1 to 1000 files")
        return self.cloud.link([self.at(req.user, p) for p in paths], req.user, False, f"{len(paths)} files")
    @route("GET", "/download/{key}", access="public")
    def download(self, req, key):
        p, end, user, view, name = self.cloud.links.get(key, (None, 0, None, False, ""))
        if not p or end < time.time() or not self.accounts.alive(user) or not (isinstance(p, list) or p.exists()): raise Error(404, "this link has expired")
        return Download(p, view, name)

    # --- share links, for people without an account --------------------------
    def save_shares(self):
        store.save(self.share_file, self.shares)
    def share_ok(self, s):
        """Ended, or made by someone who has since been removed?"""
        u = self.accounts.users.get(s["user"]); return bool(u) and u["created"] == s["created"] and s["ends"] > time.time()
    @route("POST", "/files/share", access="user")
    def share(self, req):
        p, days = self.at(req.user, req.get("path")), req.get("days", "7")
        if days not in ("1", "7", "30"): raise Error(400, "days must be 1, 7 or 30")
        if "/" not in req.get("path").strip("/"): raise Error(400, "choose a file or folder to share")
        if not req.user.name: raise Error(409, "create an account first")
        k = secrets.token_urlsafe(18)
        with self.sharing:
            self.shares = {i: s for i, s in self.shares.items() if self.share_ok(s)}
            self.shares[k] = {"path": req.get("path").strip("/"), "name": p.name, "user": req.user.name, "created": self.accounts.users[req.user.name]["created"], "ends": int(time.time()) + int(days) * 86400}; self.save_shares()
        return {"url": "/s/" + k}
    @route("GET", "/files/shares", access="user")
    def list_shares(self, req): return {"shares": [{"id": k, "url": "/s/" + k, "path": s["path"], "name": s["name"], "ends": s["ends"]} for k, s in self.shares.items() if s["user"] == req.user.name and self.share_ok(s)]}
    @route("DELETE", "/files/shares/{id}", access="user")
    def unshare(self, req, k):
        with self.sharing:
            if self.shares.get(k, {}).get("user") != req.user.name: raise Error(404, "no such link")
            del self.shares[k]; self.save_shares()
        return {"ok": True}
    @route("GET", "/s/{key}", access="public")
    def shared_download(self, req, k):
        s = self.shares.get(k)
        if not s or not self.share_ok(s): raise Error(404, "this link has ended")
        try: p = self.at(User(s["user"], False, "share"), s["path"])
        except Error: raise Error(404, "this file was moved or deleted")
        return Download(p)
