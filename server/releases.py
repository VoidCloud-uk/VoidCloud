"""New versions of VoidCloud itself. They are in the branch "release" of its project on GitHub: the packed version, the signature
of its makers, and what is new. This only fetches them. helper.py checks the signature and installs them."""
import json, os, re, shutil, tarfile, tempfile, threading, time, urllib.error, urllib.request, zlib
from pathlib import Path
from core import Error

SOURCE = "https://codeload.github.com/VoidCloud-uk/VoidCloud/tar.gz/refs/heads/release"
MOST = 40 << 20
PARTS = {"voidcloud.tar.gz": MOST, "voidcloud.sig": 4096, "release.json": 1 << 16}


class Releases:
    def __init__(self, folder, box, here):
        self.at, self.box, self.here, self.busy = folder / "next", box, here, threading.Lock(); self.error, self.looked, self.since = "", 0, -1e9
    def read(self, p):
        try: d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError): return {}
        return d if isinstance(d, dict) else {}
    def next(self):
        """The newer version that waits here, or None. One that was tried before does not count: it did not work, or you went back from it."""
        d, mine = self.read(self.at / "release.json"), self.read(self.here / "release.json"); stamp = d.get("stamp")
        if type(stamp) is not int or not isinstance(d.get("version"), str) or not all((self.at / p).is_file() for p in PARTS): return None
        if stamp <= max(mine["stamp"] if type(mine.get("stamp")) is int else 0, self.box.last_stamp()) or d.get("sum") == mine.get("sum"): return None
        points = d.get("points"); return {"version": d["version"][:20], "title": str(d.get("title", ""))[:80], "points": [p[:300] for p in points if isinstance(p, str)][:20] if isinstance(points, list) else [], "since": int((self.at / "release.json").stat().st_mtime)}
    def state(self): return {"next": self.next(), "looked": self.looked, "look_error": self.error}
    def look(self):
        """Asks GitHub once. What it says is kept, also when that did not work."""
        with self.busy:
            if time.monotonic() - self.since < 5: return
            try: self.fetch(); self.error, self.looked = "", int(time.time())
            except urllib.error.HTTPError as e: self.error = "" if e.code == 404 else f"GitHub answered with error {e.code}. Try again later"
            except ValueError as e: self.error = str(e)
            except (OSError, EOFError, zlib.error, tarfile.TarError) as e: self.error = f"GitHub could not be asked: {getattr(e, 'reason', e)}. Is the internet working?"
            self.since = time.monotonic()
            if self.error: print("new versions:", self.error, flush=True)
    def fetch(self):
        self.at.mkdir(mode=0o700, exist_ok=True); mark = self.at / "etag"; h = {"User-Agent": "VoidCloud"}
        if mark.exists() and all((self.at / p).is_file() for p in PARTS): h["If-None-Match"] = mark.read_text()
        with tempfile.TemporaryDirectory(prefix="new-", dir=self.at) as t:
            f, size = Path(t) / "all", 0
            try:
                with urllib.request.urlopen(urllib.request.Request(SOURCE, headers=h), timeout=30) as r, f.open("wb") as o:
                    tag = r.headers.get("ETag", "")
                    while c := r.read(1 << 16):
                        size += len(c); o.write(c)
                        if size > MOST: raise ValueError("What GitHub sent is far too big for VoidCloud, so it was not used")
            except urllib.error.HTTPError as e:
                if e.code == 304: return
                raise
            new = Path(t) / "new"; new.mkdir()
            with tarfile.open(f, "r:gz") as z:
                for i in z:
                    name = i.name.split("/", 1)[-1]
                    if not i.isreg() or name not in PARTS: continue
                    if i.size > PARTS[name]: raise ValueError("What GitHub sent is not a version of VoidCloud, so it was not used")
                    with (new / name).open("wb") as o: shutil.copyfileobj(z.extractfile(i), o); o.flush(); os.fsync(o.fileno())
            if not all((new / p).is_file() for p in PARTS) or not self.read(new / "release.json"): raise ValueError("What GitHub sent is not a version of VoidCloud, so it was not used")
            mark.unlink(missing_ok=True); [os.replace(new / p, self.at / p) for p in PARTS]
        mark.write_text(tag)
    def hand_over(self):
        """Puts it where helper.py takes it from."""
        with self.busy:
            if not self.next(): raise Error(409, "there is no newer version")
            to = self.at.parent / "release"; part = to.with_suffix(".part")
            try: shutil.copyfile(self.at / "voidcloud.sig", to.with_suffix(".sig")); shutil.copyfile(self.at / "voidcloud.tar.gz", part); os.replace(part, to)
            finally: part.unlink(missing_ok=True)
