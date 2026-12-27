"""A second copy on a USB drive, and the way back. Only what is new or changed is copied, and nothing is ever deleted from the drive.
Putting things back never replaces or deletes anything on the box either."""
import os, re, shutil, threading, time
from pathlib import Path
import store
from core import Error, Module, route, safe_path

# The drive also shows up in Shared, so the copy of everyone's private files sits in a folder that Files, the network
# drive and TVs never show. README explains how to open it on another computer.
FOLDER, README, PARTS = ".voidcloud-backup", "How to open the VoidCloud backup.txt", {"files": "Shared", "homes": "People", "apps": "Apps", "private/settings": "Settings"}
APP = re.compile(r"[a-z][a-z0-9-]{0,31}")
clean = lambda n: re.sub(r'[<>:"\\|?*\x00-\x1f]', "_", n).rstrip(". ") or "_"  # Windows formats refuse these


HOW = """The backup is on this drive in a hidden folder called .voidcloud-backup
Mac: open the drive in Finder and press Cmd + Shift + . (full stop).
Windows: open the drive in File Explorer, then View, Show, Hidden items.

Shared = files everyone can see. People = each person's private files. Apps = your apps and what they saved.
Settings = people and settings, for the Backup page of VoidCloud.
These are normal files. Copy them wherever you like. They are not encrypted, so keep this drive somewhere safe.
"""

class Backup(Module):
    title, order, group = "Backup", 58, "box"
    def start(self):
        self.file = self.data / "private" / "backup.json"; self.lock = threading.Lock(); self.job = {"state": "idle"}
        self.saved = store.load(self.file, {})
        threading.Thread(target=self.night, daemon=True).start()
    def save(self): store.save(self.file, self.saved)
    def drives(self):
        """Opened USB drives, by their folder in Shared."""
        out = []
        for d in self.box.disks():
            for p in d["parts"]:
                name = os.path.basename(p["mounted"] or "")
                if not d["system"] and name.startswith("USB-") and self.box.is_open(self.data.resolve() / "files" / name): out.append({"folder": name, "name": p["label"] or d["model"], "type": p["type"], "space": p["space"], "used": p["used"], "last": self.saved.get("last", {}).get(name)})
        return out
    def alerts(self, user):
        last = max((x["time"] for x in self.saved.get("last", {}).values()), default=0); days = int((time.time() - last) / 86400)
        return [{"level": "info", "text": f"The last backup was {days} days ago. Plug in your backup drive.", "page": "backup"}] if last and days >= 14 else []

    def top(self, folder): return self.data.resolve() / "files" / folder / FOLDER
    def usable(self, folder):
        d = next((d for d in self.drives() if d["folder"] == folder), None)
        if not d: raise Error(404, "that drive is not open. Open it on the Disks page first")
        return d
    def claim(self, what, folder, **more):
        with self.lock:
            if self.job["state"] == "running": raise Error(409, "a backup is already running" if self.job["what"] == "backup" else "files are being put back. Wait until that is done")
            self.job = {"state": "running", "what": what, "folder": folder, "text": "Looking for changes", "done": 0, "size": 0, "copied": 0, "files": 0, "problems": [], "started": int(time.time()), **more}; return self.job
    @staticmethod
    def problem(job, name, why):
        if len(job["problems"]) < 50: job["problems"].append({"name": name, "why": why})
        job["missed"] = job.get("missed", 0) + 1

    # --- the way back ---
    @staticmethod
    def names(folder):
        """What is in a folder of the backup or the box, without links: {name: os.DirEntry}"""
        try:
            with os.scandir(folder) as it: return {e.name: e for e in it if not e.is_symlink() and not e.name.startswith(".voidcloud-") and (e.is_dir() or e.is_file())}
        except (FileNotFoundError, NotADirectoryError): return {}
    def pair(self, req, drive, path):
        """(folder on the drive, folder on the box) of shared/... or mine/... Other people's files are never shown here."""
        parts = safe_path(path).parts; top = self.top(drive["folder"])
        if any(p.startswith(".voidcloud-") for p in parts) or parts[0] == "shared" and len(parts) > 1 and parts[1].startswith("USB-"): raise Error(404, "that is not in the backup")
        if parts[0] == "shared": a, b = top / "Shared", self.data.resolve() / "files"
        elif parts[0] == "mine" and req.user.name: a, b = top / "People" / req.user.name, self.data.resolve() / "homes" / req.user.name
        else: raise Error(404, "that is not in the backup")
        a = a.joinpath(*parts[1:])
        if a.resolve() != a or not a.exists(): raise Error(404, "that is not in the backup")
        for p in parts[1:]:  # the drive may have needed another name for it
            b = b / next((n for n in (self.names(b) if not (b / p).exists() else ()) if clean(n) == p), p)
        if b.resolve() != b: raise Error(409, "there is a link in the way")
        return a, b
    @route("GET", "/backup/look")
    def look(self, req):
        """?folder=USB-X&path=shared/Photos: what the backup has there, and whether the box still has it."""
        d = self.usable(req.get("folder")); path = req.get("path").strip("/")
        if not path:
            top = self.top(d["folder"]); return {"path": "", "entries": [{"name": n, "title": t, "dir": True, "here": True} for n, t, p in (("shared", "Shared", top / "Shared"), ("mine", "My files", top / "People" / (req.user.name or "-"))) if p.is_dir() and not p.is_symlink()]}
        a, b = self.pair(req, d, path)
        if not a.is_dir(): raise Error(400, "that is a file")
        here = {clean(n).lower(): e for n, e in self.names(b).items()}; out = []
        for n, e in self.names(a).items():
            s, own = e.stat(), here.get(n.lower()); o = own.stat() if own else None
            out.append({"name": n, "dir": e.is_dir(), "size": 0 if e.is_dir() else s.st_size, "time": int(s.st_mtime), "here": bool(own), "same": bool(o) and (e.is_dir() or o.st_size == s.st_size and abs(o.st_mtime - s.st_mtime) <= 2)})
        out.sort(key=lambda x: (not x["dir"], x["name"].lower())); return {"path": path, "entries": out[:3000], "more": max(0, len(out) - 3000)}
    @route("POST", "/backup/restore")
    def bring_back(self, req):
        """{"folder": "USB-X", "paths": ["shared/Photos"]} puts back what is missing there. "all": true does that for everyone's files, and for apps that are gone.
        A file you name yourself that is different on the box comes back next to it, under another name."""
        body = req.json(); d = self.usable(str(body.get("folder"))); todo, apps = [], []; top = self.top(d["folder"])
        if body.get("all") is True:
            homes = self.names(top / "People"); todo = [(top / "Shared", self.data.resolve() / "files", False)] + [(top / "People" / n, self.data.resolve() / "homes" / n, False) for n in sorted(homes) if n in self.accounts.users]
            a = self.cloud.module("apps"); have = {p.name for p in a.root.iterdir()} if a else set(); apps = [n for n, e in sorted(self.names(top / "Apps").items()) if a and APP.fullmatch(n) and e.is_dir() and n not in have and (top / "Apps" / n / "code").is_dir()]
        else:
            paths = body.get("paths")
            if not isinstance(paths, list) or not 0 < len(paths) <= 1000 or not all(isinstance(p, str) for p in paths): raise Error(400, "choose what to put back")
            for p in paths: a, b = self.pair(req, d, p); todo.append((a, b, a.is_file()))
        job = self.claim("restore", d["folder"], text="Looking for what is missing", differs=0, apps=[])
        threading.Thread(target=self.put_back, args=(job, d, todo, apps), daemon=True).start(); return {"started": True}
    def put_back(self, job, drive, todo, apps):
        usb = self.data.resolve() / "files" / drive["folder"]
        def check():
            if job.get("stop"): raise InterruptedError
            if not self.box.is_open(usb): raise Error(409, "the drive was disconnected")
        try:
            check(); plan, n = [], 0
            for src, dst, named in todo:
                if named:
                    s = src.stat()
                    if dst.exists():
                        o = dst.stat()
                        if o.st_size == s.st_size and abs(o.st_mtime - s.st_mtime) <= 2: continue
                        k = 1
                        while (to := dst.with_name(f"{dst.stem} (from backup{f' {k}' if k > 1 else ''}){dst.suffix}")).exists(): k += 1
                        dst = to
                    plan.append((str(src), dst, s)); job["size"] += s.st_size; continue
                more = [(src, dst)]
                while more:
                    a, b = more.pop(); here = {clean(x).lower(): e for x, e in self.names(b).items()}
                    for name, e in sorted(self.names(a).items()):
                        own = here.get(name.lower()); n += 1
                        if n % 200 == 0: check(); job["text"] = f"Looking for what is missing, {n:,} so far"
                        if e.is_dir():
                            if own and own.is_file(): job["differs"] += 1
                            elif not name.startswith("USB-") or b != self.data.resolve() / "files": more.append((Path(e.path), Path(own.path) if own else b / name))
                            continue
                        s = e.stat()
                        if own: job["differs"] += not own.is_file() or own.stat().st_size != s.st_size
                        elif not os.path.lexists(b / name): plan.append((e.path, b / name, s)); job["size"] += s.st_size
            app_plan = []
            for a in apps:
                new = self.cloud.module("apps").root / f".new-back-{a}"; shutil.rmtree(new, True); found = []
                for folder, dirs, files in os.walk(self.top(drive["folder"]) / "Apps" / a):
                    dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(folder, x)) and x not in ("previous", "data-before")]
                    for f in files:
                        p = Path(folder, f)
                        if not p.is_symlink() and p.is_file(): s = p.stat(); found.append((str(p), new / p.relative_to(self.top(drive["folder"]) / "Apps" / a), s)); job["size"] += s.st_size
                app_plan.append((a, new, found))
            job["files"] = len(plan) + sum(len(f) for _, _, f in app_plan); free = shutil.disk_usage(self.data).free - (1 << 30)
            if job["size"] > free: raise Error(507, f"the box is too full. {job['size'] / 1e9:.1f} GB is needed and {max(0, free) / 1e9:.1f} GB is free")
            job["text"] = "Copying"; self.copy_all(job, plan, check, new_only=True)
            for a, new, found in app_plan:
                missed = job.get("missed", 0); new.mkdir(); self.copy_all(job, found, check)
                if job.get("missed", 0) > missed: shutil.rmtree(new, True); self.problem(job, a, "the app is not complete on the drive, so it was left out"); continue
                try: self.cloud.module("apps").adopt(a, new); job["apps"].append(a)
                except (Error, OSError) as e: shutil.rmtree(new, True); self.problem(job, a, str(e))
            job["text"] = "Making sure everything is written"; os.sync(); self.cloud.module("files").told()
            if job["copied"]: self.cloud.note(f"{job['copied']:,} files were put back from {drive['name']}", "good")
            job["state"] = "done"; self.wink()
        except Exception as e: self.ended_badly(job, e)
        finally: job["ended"] = int(time.time())
    def wink(self): care = self.cloud.module("care"); care and care.done()
    @staticmethod
    def ended_badly(job, e):
        if isinstance(e, InterruptedError): job["state"] = "stopped"; return
        job["state"], job["error"] = "failed", str(e) if isinstance(e, Error) else getattr(e, "strerror", None) or "something went wrong"; print(f"{job.get('what', 'backup')}:", repr(e), flush=True)
    def copy_all(self, job, plan, check, new_only=False):
        """plan: [(from, to, its os.stat)]. Every file is written next to its place first, so there is never half a file."""
        buf = memoryview(bytearray(1 << 20)); made = set()
        for path, dst, s in plan:
            check(); tmp = dst.with_name(".voidcloud-new"); before = job["done"]
            try:
                if dst.parent not in made: dst.parent.mkdir(parents=True, exist_ok=True); made.add(dst.parent)
                with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb", buffering=0) as i, open(tmp, "wb", buffering=0) as o:
                    n = 1
                    while n:
                        for _ in range(16):
                            n = i.readinto(buf); v = buf[:n]
                            while v: v = v[o.write(v):]
                            job["done"] += n
                            if not n: break
                        check()
                os.utime(tmp, (s.st_mtime, s.st_mtime))
                if new_only and os.path.lexists(dst): os.unlink(tmp); self.problem(job, dst.name, "there is a new file with this name on the box now"); continue
                os.replace(tmp, dst); job["copied"] += 1
            except OSError as e:
                if isinstance(e, InterruptedError) or e.errno in (28, 5, 19, 30): raise  # stopped, full, broken, gone, read-only
                self.problem(job, os.path.basename(path), e.strerror or "could not be copied"); job["done"] = before + s.st_size

    @route("GET", "/backup")
    def show(self, req):
        closed = [{"disk": d["name"], "part": p["name"], "name": p["label"] or d["model"], "size": p["size"]} for d in self.box.disks() if not d["system"] for p in d["parts"] if p["type"] and not p["mounted"]]
        return {"drives": self.drives(), "closed": closed, "job": self.job, "nightly": self.saved.get("nightly") is True, "last": self.saved.get("last", {})}
    @route("POST", "/backup/nightly")
    def nightly(self, req):
        on = req.json().get("on")
        if not isinstance(on, bool): raise Error(400, "on must be true or false")
        self.saved["nightly"] = on; self.save(); return {"ok": True}
    @route("POST", "/backup/start")
    def begin(self, req): self.go(str(req.json().get("folder"))); return {"started": True}
    @route("POST", "/backup/stop")
    def stop(self, req):
        if self.job["state"] == "running": self.job["stop"] = True
        return {"ok": True}
    def go(self, folder):
        d = self.usable(folder); threading.Thread(target=self.work, args=(self.claim("backup", folder), d), daemon=True).start()
    def night(self):
        """Between 2 and 6 in the morning, to every open drive that has been used for a backup before."""
        while True:
            time.sleep(600)
            try:
                if self.saved.get("nightly") and 2 <= time.localtime().tm_hour < 6 and self.job["state"] != "running":
                    for d in self.drives():
                        if d["last"] and time.time() - d["last"]["time"] > 20 * 3600: self.go(d["folder"]); break
            except Exception as e: print("nightly backup:", repr(e), flush=True)

    def work(self, job, drive):
        usb = self.data.resolve() / "files" / drive["folder"]; top = usb / FOLDER
        def check():
            if job.get("stop"): raise InterruptedError
            # Without this, a drive that was pulled out would leave us filling the main disk.
            if not self.box.is_open(usb): raise Error(409, "the drive was disconnected")
        problem = lambda name, why: self.problem(job, name, why)
        try:
            check(); plan, looked = [], 0; keep = self.cloud.module("safety"); keep and keep.copy()
            for part, title in PARTS.items():
                root = self.data.resolve() / part; todo = [(root, top / title)]
                while todo:
                    src, dst = todo.pop()
                    try:
                        there = {e.name: e.stat() for e in os.scandir(dst)} if dst.is_dir() else {}
                        with os.scandir(src) as it: entries = list(it)
                    except OSError as e: problem(src.name, e.strerror or "could not be read"); continue
                    used = set()
                    for e in sorted(entries, key=lambda e: e.name):
                        if e.is_symlink() or e.name.startswith(".voidcloud-") or (src == root and part == "files" and e.name.startswith("USB-")): continue
                        name = clean(e.name); low = name.lower() if drive["type"] in ("vfat", "exfat", "ntfs") else name
                        if low in used: problem(e.name, "this drive can't tell its name apart from another file's"); continue
                        used.add(low)
                        try:
                            if e.is_dir(): todo.append((Path(e.path), dst / name)); continue
                            if not e.is_file(): continue
                            s = e.stat()
                        except OSError: continue
                        looked += 1; old = there.get(name)
                        if old and old.st_size == s.st_size and abs(old.st_mtime - s.st_mtime) <= 2: continue  # USB formats round the time
                        if drive["type"] == "vfat" and s.st_size >= 1 << 32: problem(e.name, "too big for this drive's format (FAT32 stops at 4 GB)"); continue
                        plan.append((e.path, dst / name, s)); job["size"] += s.st_size
                    if looked % 50 == 0: check()
                    job["text"] = f"Looking for changes, {looked:,} files so far"
            job["files"] = len(plan); free = shutil.disk_usage(usb).free
            if job["size"] > free: raise Error(507, f"the drive is too full. {job['size'] / 1e9:.1f} GB is needed and {free / 1e9:.1f} GB is free")
            if not (usb / README).exists() or (usb / README).read_text() != HOW: (usb / README).write_text(HOW)
            job["text"] = "Copying"; self.copy_all(job, plan, check)
            job["text"] = "Making sure everything is written"; check(); os.sync()
            self.saved.setdefault("last", {})[drive["folder"]] = {"time": int(time.time()), "files": looked, "copied": job["copied"], "name": drive["name"], "missed": job.get("missed", 0)}; self.save(); job["state"] = "done"; self.wink()
        except Exception as e: self.ended_badly(job, e)
        finally: job["ended"] = int(time.time())
