"""What each person starred, and what they opened or added lately. Only paths are kept, never what is in the files."""
import threading, time
import store

RECENT, STARS = 60, 200


class Places:
    def __init__(self, file, accounts):
        self.file, self.accounts, self.lock, self.timer = file, accounts, threading.RLock(), None; self.all = store.load(file, {})
    def of(self, name):
        """Someone new with the name of a person who was removed starts empty."""
        made = self.accounts.users[name]["created"]; mine = self.all.get(name)
        if not isinstance(mine, dict) or mine.get("created") != made: mine = self.all[name] = {"created": made, "stars": [], "recent": []}
        return mine
    def later(self):
        """Saved a little later, so a big upload doesn't write this file a thousand times."""
        if self.timer: return
        self.timer = threading.Timer(15, self.save); self.timer.daemon = True; self.timer.start()
    def save(self):
        with self.lock:
            self.timer = None; self.all = {n: d for n, d in self.all.items() if n in self.accounts.users}
            try: store.save(self.file, self.all)
            except OSError as e: print("could not save the starred files:", e, flush=True)
    def star(self, name, path, on):
        with self.lock:
            d = self.of(name); d["stars"] = [p for p in d["stars"] if p != path] + ([path] if on else [])
            if len(d["stars"]) > STARS: d["stars"].pop(); return False
            self.save(); return True
    def seen(self, name, path):
        if not name: return
        with self.lock: d = self.of(name); d["recent"] = [[path, int(time.time())], *(r for r in d["recent"] if r[0] != path)][:RECENT]; self.later()
    def moved(self, name, old, new):
        """A file or folder has a new place, so stars and the recent list go along. Shared ones move for everybody."""
        fit = lambda p: new + p[len(old):] if p == old or p.startswith(old + "/") else p
        with self.lock:
            for n in ([*self.all] if old.startswith("shared/") else [name]):
                if n and n in self.all: d = self.all[n]; d["stars"] = [*dict.fromkeys(fit(p) for p in d["stars"])]; d["recent"] = [[fit(p), t] for p, t in d["recent"]]
            self.later()
