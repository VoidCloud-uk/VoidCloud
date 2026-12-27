"""The storage analyser: what fills the drive, the biggest and oldest files, and files you have twice."""
import hashlib, heapq, json, os, shutil, threading, time
from pathlib import Path
from core import Error, Module, route

TYPES = {"photos": "jpg jpeg png gif webp heic heif avif raw cr2 nef arw dng tif tiff bmp svg psd", "videos": "mp4 m4v webm mkv mov avi wmv ts m2ts mpg mpeg flv 3gp", "music": "mp3 m4a ogg opus flac wav aac wma aiff", "documents": "pdf doc docx xls xlsx ppt pptx odt ods odp txt md csv rtf epub mobi pages numbers key", "archives": "zip rar 7z tar gz bz2 xz zst iso dmg img deb pkg exe msi"}
TYPE = {"." + x: k for k, v in TYPES.items() for x in v.split()}
DEPTH, OLD = 5, 365 * 86400  # folders deeper than this count for the one above; a big file is old when nobody touched it for a year

class Storage(Module):
    title, page = "Storage", False
    def start(self):
        p = self.data / "private"; self.file, self.twice, self.past = p / "usage.json", p / "copies.json", p / "space.json"; self.lock, self.busy, self.count, self.part, self.cancel = threading.Lock(), "", 0, None, False
        threading.Thread(target=self.every_day, daemon=True).start()
    def load(self, f):
        try: return json.loads(f.read_text())
        except (OSError, ValueError): return None
    def keep(self, f, d): tmp = f.with_name(f".{f.name}.new"); fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); h = os.fdopen(fd, "w"); json.dump(d, h, separators=(",", ":")); h.close(); os.replace(tmp, f)
    def every_day(self):
        """One number a day, for the line that shows how fast the drive fills up."""
        while True:
            try:
                d = shutil.disk_usage(self.data); rows = self.load(self.past) or []; today = int(time.time()) // 86400 * 86400
                if not rows or rows[-1][0] != today: self.keep(self.past, (rows + [[today, d.used]])[-730:])
            except OSError as e: print("space:", e, flush=True)
            time.sleep(3600)

    # --- looking at everything, in the background. Reading names is all it does, and it takes breaks. ---
    def run(self, what, fn):
        with self.lock:
            if self.busy: raise Error(409, "already looking. Wait until it is done")
            self.busy, self.count, self.part, self.cancel = what, 0, None, False
        def go():
            try: fn()
            except Exception as e: print("storage:", repr(e), flush=True)
            finally: self.busy = ""
        threading.Thread(target=go, daemon=True).start()
    def walk(self, root, top):
        """(path, name, stat) of every file on the main drive below root. top: for folders, add up their place."""
        dev, todo = root.stat().st_dev, [(str(root), top)]
        while todo and not self.cancel:
            d, rel = todo.pop()
            try:
                with os.scandir(d) as it: rows = list(it)
            except OSError: continue
            for e in rows:
                try:
                    s = e.stat(follow_symlinks=False)
                    if s.st_dev != dev: continue  # a USB drive
                    if e.is_dir(follow_symlinks=False): todo.append((e.path, rel + "/" + e.name))
                    elif e.is_file(follow_symlinks=False): self.count += 1; yield rel, e, s
                except OSError: pass
            time.sleep(.002)
    def roots(self):
        out = [(self.data / "files", "shared")] + [(p, "homes/" + p.name) for p in sorted((self.data / "homes").glob("*")) if p.is_dir()] + [(self.data / g, g) for g in ("apps", "trash", "timemachine")]
        return [(p, n) for p, n in out if p.is_dir() and not p.is_symlink()]
    def measure(self):
        folders, kinds, big, old, now = {}, {}, {}, {}, time.time()
        for root, top in self.roots():
            for rel, e, s in self.walk(root, top):
                size = s.st_blocks * 512; parts = rel.split("/")[:DEPTH + top.count("/")]
                for i in range(1 + top.count("/"), len(parts) + 1): f = folders.setdefault("/".join(parts[:i]), [0, 0]); f[0] += size; f[1] += 1
                space = top if top.startswith("homes/") else parts[0]
                if space != "shared" and not top.startswith("homes/"): continue
                k = kinds.setdefault(space, {}).setdefault(TYPE.get(os.path.splitext(e.name)[1].lower(), "other"), [0, 0]); k[0] += size; k[1] += 1
                if size < 5 << 20 or e.name.startswith("."): continue
                row = (size, rel + "/" + e.name, int(s.st_mtime)); heap = big.setdefault(space, []); heapq.heappush(heap, row); len(heap) > 60 and heapq.heappop(heap)
                if now - max(s.st_mtime, s.st_atime) > OLD: heap = old.setdefault(space, []); heapq.heappush(heap, row); len(heap) > 60 and heapq.heappop(heap)
        if self.cancel: return
        small = sorted(folders.items(), key=lambda x: -x[1][0]); self.keep(self.file, {"at": int(now), "files": self.count, "folders": dict(small[:20000]), "kinds": kinds, "big": {k: sorted(v, reverse=True) for k, v in big.items()}, "old": {k: sorted(v, reverse=True) for k, v in old.items()}})
    def copies(self):
        """Files with the same content. Same size first, then the first part, then all of it: only a few are read whole."""
        sizes, groups = {}, {}
        for root, top in self.roots():
            if top == "shared" or top.startswith("homes/"):
                for rel, e, s in self.walk(root, top):
                    if s.st_size >= 1 << 20 and not e.name.startswith("."): sizes.setdefault((top, s.st_size), []).append((e.path, rel + "/" + e.name, s.st_ino))
        some = [(k, v) for k, v in sizes.items() if len({x[2] for x in v}) > 1]; total = sum(k[1] * len(v) for k, v in some) or 1; read = 0
        def look(path, most=None):
            h = hashlib.blake2b(digest_size=20); n = 0
            with open(path, "rb") as f:
                while (most is None or n < most) and not self.cancel and (b := f.read(1 << 18)): h.update(b); n += len(b); most or time.sleep(.004)
            return h.hexdigest()
        for (top, size), files in some:
            if self.cancel: return
            first = {}
            for f in files:
                try: first.setdefault(look(f[0], 1 << 18), []).append(f)
                except OSError: pass
            for same in first.values():
                for f in same if len(same) > 1 else ():
                    try: groups.setdefault((top, size, look(f[0])), []).append(f)
                    except OSError: pass
            read += size * len(files); self.part = min(.99, read / total)
        if self.cancel: return
        out = {}
        for (top, size, _), files in groups.items():
            if len({f[2] for f in files}) > 1: out.setdefault(top, []).append([size, sorted(f[1] for f in files)])
        self.keep(self.twice, {"at": int(time.time()), "groups": {k: sorted(v, key=lambda g: -g[0] * (len(g[1]) - 1))[:300] for k, v in out.items()}})

    # --- only your own and the shared files are shown by name. Of others you see the total. ---
    def mine(self, req): return ["shared"] + (["homes/" + req.user.name] if req.user.name else [])
    def shown(self, req, path): home = f"homes/{req.user.name}/"; return "mine/" + path[len(home):] if req.user.name and path.startswith(home) else path
    def real(self, path): return str(self.data / ("files" + path[6:] if path.startswith("shared") else path))
    @route("GET", "/usage")
    def usage(self, req):
        d = self.load(self.file); du = shutil.disk_usage(self.data); out = {"busy": self.busy, "count": self.count, "part": self.part, "total": du.total, "used": du.used, "free": du.free, "past": self.load(self.past) or [], "at": 0}
        if not d: return out
        kinds = {}
        for space in d["kinds"].values():
            for k, (size, n) in space.items(): t = kinds.setdefault(k, [0, 0]); t[0] += size; t[1] += n
        for extra, name in (("apps", "apps"), ("trash", "trash"), ("timemachine", "backups")):
            if extra in d["folders"]: kinds[name] = d["folders"][extra]
        rows = lambda what: sorted(({"path": self.shown(req, p), "size": s, "when": w} for space in self.mine(req) for s, p, w in d[what].get(space, []) if os.path.exists(self.real(p))), key=lambda x: -x["size"])[:60]
        people = sorted(([k.split("/")[1], *v] for k, v in d["folders"].items() if k.startswith("homes/") and k.count("/") == 1), key=lambda x: -x[1]); return {**out, "at": d["at"], "files": d["files"], "kinds": kinds, "people": people, "big": rows("big"), "old": rows("old")}
    @route("GET", "/usage/folder")
    def folder(self, req):
        """The folders inside one, with their sizes. path: "" (everything), shared/..., mine/..."""
        d, path = self.load(self.file), req.get("path").strip("/")
        if not d: raise Error(404, "nothing was measured yet")
        if not path: return {"path": "", "size": sum(v[0] for k, v in d["folders"].items() if "/" not in k or k.startswith("homes/") and k.count("/") == 1), "items": sorted(({"name": self.shown(req, k + "/").strip("/"), "path": self.shown(req, k + "/").strip("/") if k in self.mine(req) else "", "size": v[0], "files": v[1], "folder": True} for k, v in d["folders"].items() if "/" not in k or k.startswith("homes/") and k.count("/") == 1), key=lambda x: -x["size"])}
        real = f"homes/{req.user.name}" + path[4:] if req.user.name and (path == "mine" or path.startswith("mine/")) else path
        if real not in d["folders"] or not any(real == m or real.startswith(m + "/") for m in self.mine(req)): raise Error(404, "no such folder")
        inside = [(k, v) for k, v in d["folders"].items() if k.startswith(real + "/") and "/" not in k[len(real) + 1:]]; size, n = d["folders"][real]; items = [{"name": k.rsplit("/", 1)[1], "path": path + "/" + k.rsplit("/", 1)[1], "size": v[0], "files": v[1], "folder": True} for k, v in inside]
        rest, files = size - sum(v[0] for _, v in inside), n - sum(v[1] for _, v in inside)
        if rest > 0 and files > 0: items.append({"name": "Files in this folder", "path": path, "size": rest, "files": files, "folder": False})
        return {"path": path, "size": size, "items": sorted(items, key=lambda x: -x["size"])}
    @route("POST", "/usage/measure")
    def start_measure(self, req): self.run("measure", self.measure); return {"started": True}
    @route("GET", "/usage/copies")
    def show_copies(self, req):
        d = self.load(self.twice); groups = []
        for space in self.mine(req) if d else ():
            for size, files in d["groups"].get(space, []):
                there = [self.shown(req, f) for f in files if os.path.exists(self.real(f))]
                if len(there) > 1: groups.append({"size": size, "files": there})
        groups.sort(key=lambda g: -g["size"] * (len(g["files"]) - 1)); return {"busy": self.busy, "count": self.count, "part": self.part, "at": d["at"] if d else 0, "groups": groups[:100], "waste": sum(g["size"] * (len(g["files"]) - 1) for g in groups)}
    @route("POST", "/usage/copies")
    def start_copies(self, req): self.run("copies", self.copies); return {"started": True}
    @route("POST", "/usage/stop")
    def stop_it(self, req): self.cancel = True; return {"ok": True}
