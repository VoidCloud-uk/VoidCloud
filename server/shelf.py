"""The store. The ready-made apps are not part of VoidCloud: they come from their own project on GitHub, as one packed copy
of everything, and are kept here. An app is installed from that copy, so the store also works while the internet is gone."""
import json, os, re, shutil, tarfile, tempfile, threading, time, urllib.error, urllib.request, zlib
from pathlib import Path
from core import HERE

SOURCE = "https://codeload.github.com/VoidCloud-uk/apps/tar.gz/refs/heads/main"
MOST, UNPACKED, FILES = 64 << 20, 128 << 20, 3000
PART = re.compile(r"[A-Za-z0-9_][\w.-]{0,80}")
number = lambda v: tuple(int(x) for x in re.findall(r"\d+", str(v))[:4])


class Shelf:
    def __init__(self, folder):
        """VOIDCLOUD_APPS: a folder with the apps, for working on them. Nothing is fetched then."""
        self.own = os.environ.get("VOIDCLOUD_APPS", ""); self.folder = folder; self.at = Path(self.own) if self.own else folder / "apps"
        self.lock, self.busy, self.error, self.tried = threading.RLock(), threading.Lock(), "", -1e9
        if self.own: return
        folder.mkdir(exist_ok=True); old = folder / "old"
        if old.is_dir() and not self.at.is_dir(): old.rename(self.at)  # the power went between the two steps below
        for p in folder.iterdir():
            if p.name.startswith("new-") or p.name == "old": shutil.rmtree(p, True)
    @property
    def ready(self): return (self.at / "kit/kit.py").is_file()
    def file(self, p):
        try: d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError): return {}
        return d if isinstance(d, dict) else {}
    def plan(self):
        """How the page is laid out: {"shelves": [[id, title, [apps]]], "front": [apps]}. It comes from the internet, so it is read with care."""
        d = self.file(self.at / "apps.json"); words = lambda l: [x for x in l if isinstance(x, str)][:200] if isinstance(l, list) else []
        rows = [s for s in d.get("shelves", []) if isinstance(s, list) and len(s) == 3 and isinstance(s[0], str) and isinstance(s[1], str)] if isinstance(d.get("shelves"), list) else []
        return {"shelves": [[s[0][:20], s[1][:60], words(s[2])] for s in rows[:20]], "front": words(d.get("front"))}
    def fresh(self, wait=False, age=3600):
        """Look for a new copy if the last look is older than that many seconds. wait: come back when it is done."""
        if self.own or time.monotonic() - self.tried < age: return
        t = threading.Thread(target=self.get, daemon=True); t.start()
        if wait: t.join(90)
    def get(self):
        """Fetches the apps if they changed. What is there already stays until the new ones are complete."""
        with self.busy:
            if time.monotonic() - self.tried < 5: return  # someone else just did
            try: self.fetch(); self.error = ""
            except urllib.error.HTTPError as e: self.error = f"GitHub answered with error {e.code}. Try again later"
            except (OSError, EOFError, zlib.error, tarfile.TarError) as e: self.error = f"The apps could not be fetched from GitHub: {getattr(e, 'reason', e)}. Is the internet working?"
            except ValueError as e: self.error = str(e)
            except Exception as e: self.error = "The apps could not be fetched from GitHub. Try again later"; print("could not fetch the apps:", repr(e), flush=True)
            self.tried = time.monotonic()
            if self.error: print("the store:", self.error, flush=True)
    def fetch(self):
        mark = self.folder / "etag"; h = {"User-Agent": "VoidCloud"}
        if self.ready and mark.exists(): h["If-None-Match"] = mark.read_text()
        with tempfile.TemporaryFile(dir=self.folder) as f:
            try:
                with urllib.request.urlopen(urllib.request.Request(SOURCE, headers=h), timeout=30) as r:
                    tag, size = r.headers.get("ETag", ""), 0
                    while c := r.read(1 << 16):
                        size += len(c); f.write(c)
                        if size > MOST: raise ValueError("What GitHub sent is far too big for the apps, so it was not used")
            except urllib.error.HTTPError as e:
                if e.code == 304: return
                raise
            f.seek(0); new = Path(tempfile.mkdtemp(prefix="new-", dir=self.folder))
            try: self.unpack(f, new); self.check(new); self.swap(new)
            finally: shutil.rmtree(new, True)
        mark.write_text(tag)
    def unpack(self, f, new):
        """Only plain files, and only apps.json and <app>/<file>. Everything else in the project is left out."""
        total = 0
        with tarfile.open(fileobj=f, mode="r:gz") as t:
            for n, i in enumerate(t):
                if n > FILES: raise ValueError("What GitHub sent has far too many files, so it was not used")
                parts = i.name.split("/")[1:]
                if not i.isreg() or not all(PART.fullmatch(p) for p in parts) or not (len(parts) == 2 or parts == ["apps.json"]): continue
                total += i.size
                if total > UNPACKED: raise ValueError("What GitHub sent is far too big for the apps, so it was not used")
                p = new.joinpath(*parts); p.parent.mkdir(exist_ok=True)
                with p.open("wb") as o: shutil.copyfileobj(t.extractfile(i), o)
    def check(self, new):
        d = self.file(new / "apps.json"); mine = (HERE / "VERSION").read_text().strip()
        if not d or not (new / "kit/kit.py").is_file(): raise ValueError("What GitHub sent are not the apps, so it was not used")
        if number(d.get("needs", "0")) > number(mine): raise ValueError(f"The newest apps need VoidCloud {'.'.join(map(str, number(d['needs'])))}. Update VoidCloud to get them")
        for p in new.glob("*/voidcloud.json"):
            if not self.file(p) or not (p.parent / "main.py").is_file(): raise ValueError(f"The app {p.parent.name} on GitHub is damaged, so the apps from before stay")
    def swap(self, new):
        old = self.folder / "old"; new.chmod(0o755)
        with self.lock:
            shutil.rmtree(old, True)
            if self.at.is_dir(): self.at.rename(old)
            new.rename(self.at)
        shutil.rmtree(old, True)
