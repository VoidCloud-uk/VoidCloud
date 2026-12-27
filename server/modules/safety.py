"""Things a box should do without being asked: a copy of people and settings every day, looking for updates, testing the drives.
And the check-up: one list that says what is fine and what is not."""
import gzip, json, os, re, threading, time
from pathlib import Path
import store
from core import HERE, Error, Module, route

DAY, KEEP, MOST = 86400, 14, 20 << 20
# Every file here can be made again by the box itself, or belongs to this moment only
SKIP = {"sessions", "alive", "light", "usage", "copies", "space", "problems", "diary", "ports", "updates", "safety"}
NAME, FILE = re.compile(r"\d{4}-\d\d-\d\d(-before)?"), re.compile(r"[a-z]{1,20}\.json")
ago = lambda t: "today" if time.time() - t < DAY else "yesterday" if time.time() - t < 2 * DAY else f"{int((time.time() - t) / DAY)} days ago"

def look_in(p):
    """What is in one copy. It may come from a USB drive, so nothing about it is taken for granted."""
    try:
        with gzip.open(p, "rb") as f: raw = f.read(MOST + 1)
        d = json.loads(raw) if len(raw) <= MOST else None; files = d["files"]; people = files["accounts.json"]
        if d["voidcloud"] != 1 or not all(FILE.fullmatch(n) and n[:-5] not in SKIP and isinstance(v, (dict, list)) for n, v in files.items()): raise ValueError
        if not any(isinstance(u, dict) and u["admin"] is True and isinstance(u["hash"], str) for u in people.values()): raise ValueError
        return {"at": int(d["at"]), "version": str(d["version"])[:20], "people": sorted(people), "files": files}
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError, RecursionError): raise Error(400, "that copy is damaged or not from VoidCloud")

class Safety(Module):
    title, page = "Safety", False
    def start(self):
        self.private, self.dir = self.data / "private", self.data / "private/settings"; self.lock = threading.Lock(); self.dir.mkdir(mode=0o700, exist_ok=True)
        self.set = store.load(self.private / "safety.json", {}); self.began = time.monotonic(); threading.Thread(target=self.watch, daemon=True).start()
    def save(self): store.save(self.private / "safety.json", self.set)

    # --- copies of people and settings ---
    def copies(self): return sorted((p for p in self.dir.glob("*.json.gz") if NAME.fullmatch(p.name[:-8])), key=lambda p: p.stat().st_mtime, reverse=True)
    def copy(self, end=""):
        """One small file with every settings file in it. Nothing is written if nothing changed."""
        with self.lock:
            files = {}
            for p in sorted(self.private.glob("*.json")):
                if FILE.fullmatch(p.name) and p.stem not in SKIP:
                    d = store.load(p, {} if p.read_bytes()[:1] != b"[" else [])
                    if d: files[p.name] = d
            if not files.get("accounts.json"): return None  # nobody lives here yet
            same = lambda f: {k: v for k, v in f.items() if k not in ("backup.json", "watched.json", "plays.json")}; have = self.copies()
            if have and not end:
                try:
                    if same(look_in(have[0])["files"]) == same(files): return have[0]
                except Error: pass
            to = self.dir / f"{time.strftime('%Y-%m-%d')}{end}.json.gz"; tmp = self.dir / ".new"
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f: f.write(gzip.compress(json.dumps({"voidcloud": 1, "version": (HERE / "VERSION").read_text().strip(), "at": int(time.time()), "files": files}).encode())); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, to)
            for p in self.copies()[KEEP:]: p.unlink()
            return to
    def places(self):
        """{"box": folder, "USB-NAME": folder}: where copies are"""
        b = self.cloud.module("backup"); return {"box": self.dir, **({d["folder"]: b.top(d["folder"]) / "Settings" for d in b.drives()} if b else {})}
    @route("GET", "/safety/copies")
    def show(self, req):
        out = []
        for where, folder in self.places().items():
            for p in sorted((p for p in folder.glob("*.json.gz") if NAME.fullmatch(p.name[:-8]) and p.is_file() and not p.is_symlink()), key=lambda p: p.name, reverse=True)[:KEEP] if folder.is_dir() and not folder.is_symlink() else ():
                try: d = look_in(p)
                except Error: continue
                out.append({"where": where, "id": p.name[:-8], **{k: d[k] for k in ("at", "version", "people")}})
        return {"copies": sorted(out, key=lambda c: (c["where"] != "box", -c["at"]))}
    @route("POST", "/safety/copies")
    def make(self, req):
        if not self.copy(): raise Error(409, "make your account first")
        return self.show(req)
    @route("POST", "/safety/restore")
    def restore(self, req):
        """{"where": "box", "id": "2026-12-27"}: people and settings as they were then. VoidCloud starts again to use them. How it is now is kept as a copy too."""
        d = req.json(); folder, name = self.places().get(str(d.get("where"))), str(d.get("id"))
        if not folder or not NAME.fullmatch(name) or not (folder / (name + ".json.gz")).is_file() or (folder / (name + ".json.gz")).is_symlink(): raise Error(404, "that copy is not there")
        got = look_in(folder / (name + ".json.gz")); self.copy("-before"); store.plan_back(self.private, got["files"])
        self.cloud.note(f"People and settings were put back to how they were on {time.strftime('%d %b, %H:%M', time.localtime(got['at']))}"); threading.Timer(.7, self.box.again).start(); return {"restarting": True}

    # --- at night ---
    def settle(self):
        """After people and settings were put back, the big apps get their settings again too."""
        end = time.monotonic() + 60
        while not hasattr(getattr(self, "cloud", None), "web_state") and time.monotonic() < end: time.sleep(.2)
        x = self.cloud.module("extras")
        for e in ("netdrive", "torrents", "tv", "vpn", "adblock", "netbird") if self.cloud.back and x else ():
            try:
                if x.is_on(e): self.box.job("extra-apply-" + e)
            except Exception as err: print(f"{e} keeps its old settings:", repr(err), flush=True)
    def watch(self):
        self.settle()
        try: self.copy()
        except Exception as e: print("safety, copy:", repr(e), flush=True)
        while True:
            time.sleep(300)
            for fn in (self.copy, self.look_for_updates, self.test_drives):
                try: fn()
                except Exception as e: print(f"safety, {fn.__name__}:", repr(e), flush=True)
    def look_for_updates(self, now=None):
        """Once a day, at night if the box is on then. Installing them is up to you, or done here if you want that."""
        now = now or time.time(); hour = time.localtime(now).tm_hour; last = self.box.job_result("updates-check"); age = now - (last.get("checked") or 0)
        if any(self.box.job_running(j) for j in ("updates-check", "updates-install", "release", "release-back")): return ""
        if self.set.get("updates") and 3 <= hour < 5 and last.get("packages") and now - self.set.get("installed", 0) > 20 * 3600:
            self.set["installed"] = now; self.save(); self.cloud.note(f"{len(last['packages'])} Debian updates are being installed"); self.box.job("updates-install", wait=False); return "install"
        if age > (20 * 3600 if hour in (2, 3) else 30 * 3600) and time.monotonic() - self.began > 900 and now - self.set.get("looked", 0) > 6 * 3600: self.set["looked"] = now; self.save(); self.box.job("updates-check", wait=False); return "check"
        return ""
    def test_drives(self, now=None):
        """A short test of every drive each month. Drives that are about to fail often tell this way."""
        now = now or time.time()
        if time.localtime(now).tm_hour not in (4, 5): return []
        done = []
        for d in self.box.disks():
            s = d["smart"]; tests = s.get("tests") or []; tried = self.set.setdefault("tested", {})
            if s.get("hours") is None or s.get("testing") is not None or tests and s["hours"] - tests[0]["hours"] < 30 * 24 or now - tried.get(d["name"], 0) < 3 * DAY: continue
            tried[d["name"]] = now; self.save(); self.box.job("selftest-" + d["name"]); done.append(d["name"])
        return done
    @route("PUT", "/safety")
    def change(self, req):
        """{"updates": true}: install Debian's updates at night"""
        d = req.json()
        if set(d) != {"updates"} or not isinstance(d["updates"], bool): raise Error(400, "that setting doesn't exist")
        self.set["updates"] = d["updates"]; self.save(); return {"updates": d["updates"]}

    # --- the check-up ---
    @route("GET", "/safety")
    def check(self, req):
        """Every line: how it is ("good", "ask" or "bad"), what it is about, what was found, and the page to change it."""
        out = []; mod = self.cloud.module
        def say(how, title, text, page="", do=""): out.append({"how": how, "title": title, "text": text, "page": page, "do": do})
        def part(fn):
            try: fn()
            except Exception as e: print("check-up:", repr(e), flush=True)
        def drives():
            for d in self.box.disks():
                s = d["smart"]; bad = (s.get("reallocated") or 0) + (s.get("pending") or 0); t = (s.get("tests") or [{}])[0]
                if s.get("healthy") is False or t.get("passed") is False: say("bad", d["model"], "This drive is failing. Copy your files somewhere else now", "disks", "Look")
                elif bad: say("bad", d["model"], f"{bad} damaged sectors. Make sure there is a second copy", "disks", "Look")
                elif s.get("healthy"): say("good", d["model"], f"Healthy, {s.get('temperature')} °C" + (f". Tested {n} days ago" if t and (n := (s["hours"] - t["hours"]) // 24) > 1 else ". Tested lately" if t else ""), "disks")
        def space():
            d = self.box.system(self.data)["disk_gb"]; free = 100 * d["free"] / max(1, d["total"]); say("bad" if free < 3 else "ask" if free < 10 else "good", "Space", f"{free:.0f}% free", "disks", "Make room" if free < 10 else "")
        def second():
            last = max((x["time"] for x in mod("backup").saved.get("last", {}).values()), default=0)
            if not last: say("ask", "Second copy", "Your files are only on this one drive", "backup", "Set it up")
            else: say("ask" if time.time() - last > 14 * DAY else "good", "Second copy", f"Last backup {ago(last)}", "backup", "Back up" if time.time() - last > 14 * DAY else "")
        def settings():
            c = self.copies(); say("good" if c else "ask", "People and settings", f"{len(c)} {'copy' if len(c) == 1 else 'copies'} kept" if c else "No copy yet. The first is made within minutes", "backup")
        def updates():
            u = self.box.job_result("updates-check"); n = len(u.get("packages", []))
            if u.get("error"): say("ask", "Debian updates", "The last look did not work", "system", "Look")
            elif n: say("ask", "Debian updates", f"{n} ready to install", "system", "Install")
            else: say("good", "Debian updates", f"Up to date, checked {ago(u['checked'])}" if u.get("checked") else "Checked once a day", "system")
        def ready_apps():
            a = mod("apps"); names = a.names(); st = self.box.app_states(names); down = [a.called(n) for n in names if st.get(n, {}).get("state") == "failed"]; new = [a.called(n) for n in names if a.describe(n)["update"]]
            if down: say("bad", "Apps", f"{', '.join(down)} stopped because of a problem", "apps", "Look")
            elif new: say("ask", "Apps", f"New version of {', '.join(new[:3])}{' and more' if len(new) > 3 else ''}", "apps", "Update")
            elif names: say("good", "Apps", "All fine and up to date", "apps")
        def way_in():
            p = mod("ports"); on = p.panel; doors = sorted({a.called(x["app"]) for x in p.open.values() if x.get("app") and x.get("out")}) if (a := mod("apps")) else []
            two = [n for n, u in self.accounts.users.items() if u["admin"] and not u.get("two")]
            if on and two: say("bad", "Open to the internet", f"{', '.join(two)}: turn on two-step login, or close it", "me" if req.user.name in two else "people", "Two-step login")
            elif on: say("good", "Open to the internet", "Admins use two-step login", "system")
            else: say("good", "Login page", "Only reachable at home", "system")
            if doors: say("good", "Open ports", f"For {', '.join(doors)}", "apps")
        def alerts():
            on = bool(mod("care").set["push"]); say("good" if on else "ask", "Alerts on your phone", "On" if on else "Off. You only see trouble when you look here", "system/light", "" if on else "Turn on")
        def parts():
            if self.cloud.broken: say("bad", "VoidCloud", f"{len(self.cloud.broken)} part did not start: {', '.join(self.cloud.broken)}", "system")
            if stopped := [s["title"] for s in self.box.services() if s["state"] == "failed"]: say("bad", "Services", f"{', '.join(stopped)} stopped", "system/advanced", "Look")
        for fn in (parts, drives, space, second, settings, updates, ready_apps, way_in, alerts): part(fn)
        order = {"bad": 0, "ask": 1, "good": 2}; return {"checks": sorted(out, key=lambda c: order[c["how"]]), "updates": self.set.get("updates") is True}
