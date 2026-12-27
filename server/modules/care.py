"""Keeps an eye on the box: the status light, alerts on your phone, a diary of what happened, and apps that need a push."""
import http.client, json, os, re, secrets, threading, time, urllib.request
from pathlib import Path
from types import SimpleNamespace
import store
from core import HERE, Error, Module, route
from gate import INNER

COLORS = {"blue": (0, 0, 1), "green": (0, 1, 0), "red": (1, 0, 0), "white": (1, 1, 1), "purple": (1, 0, 1), "yellow": (1, 1, 0), "cyan": (0, 1, 1)}
FIRST = {"light": {"on": True, "color": "blue", "style": "steady", "night": False, "from": 22, "to": 7}, "push": "", "auto": False, "saver": True, "self": True}
# What the light says besides "fine": why -> (colour, how)
SAYS = {"finding": ("white", "fast"), "done": ("green", "fast"), "busy": ("yellow", "blink"), "backup": ("cyan", "blink"), "offline": ("purple", "blink"), "trouble": ("red", "blink")}
RETRY = (300, 1800, 7200)  # seconds after which an app that keeps stopping is started once more

class Care(Module):
    title, page = "Care", False
    def start(self):
        self.lock, self.dir = threading.RLock(), self.data / "private"; self.set = json.loads(json.dumps(FIRST)); have = self.read("care.json", {})
        for k, v in have.items():
            if k == "light" and isinstance(v, dict): self.set["light"].update(v)
            elif k in self.set: self.set[k] = v
        self.diary = self.read("diary.json", []); self.shown = None; self.says, self.until, self.leaving, self.away, self.beam = "", 0, 0, 0, threading.Lock(); self.light_error, self.light_at, self.seen, self.told, self.tries, self.troubles, self.odd, self.busy = "", -1e9, {}, {}, {}, [], None, False
        self.came_up(); threading.Thread(target=self.watch, daemon=True).start()
    def read(self, name, empty):
        return store.load(self.dir / name, empty)
    def write(self, name, d):
        with self.lock: store.save(self.dir / name, d)

    # --- the diary ---
    def note(self, text, kind="info"):
        """kind: info, good or bad"""
        with self.lock: self.diary = (self.diary + [[int(time.time()), kind, text[:300]]])[-300:]; self.write("diary.json", self.diary)
    def came_up(self):
        """Was the last stop on purpose? A power cut or a crash leaves no goodbye."""
        self.crash = ""; old, boot = self.read("alive.json", {}), self.box.boot(); self.boot = boot; version = (HERE / "VERSION").read_text().strip()
        if old:
            if old.get("boot") != boot["id"]:
                if old.get("bye"): self.note("The box was started")
                else: self.crash = "box"; self.odd = boot["at"]; self.note(f"The box restarted without being asked to. It was last seen at {time.strftime('%H:%M on %d %b', time.localtime(old.get('at', 0)))}", "bad"); self.tell("The box restarted without being asked to. A power cut or a loose plug is the usual reason.")
            elif not old.get("bye"): self.crash = "self"; self.note("VoidCloud itself stopped and was started again", "bad")
            if old.get("version") != version: self.note(f"VoidCloud was updated to {version}", "good")
        self.version = version; self.alive()
    def alive(self, bye=False):
        try: self.write("alive.json", {"boot": self.boot["id"], "at": int(time.time()), "bye": bye, "version": self.version})
        except OSError as e: print("could not write alive.json:", e, flush=True)
    def closing(self): self.alive(True)

    # --- looking after things ---
    def evidence(self):
        """After a stop that nobody asked for, the last messages from before it are kept with the problems."""
        if not self.crash: return
        end = time.monotonic() + 60
        while not hasattr(getattr(self, "cloud", None), "web_state") and time.monotonic() < end: time.sleep(.2)
        try: last = self.box.last_words(self.crash == "box").decode(errors="replace")
        except Exception as e: last = f"No messages: {e!r}"
        self.cloud.problems.add("The box" if self.crash == "box" else "VoidCloud", "The box went off without being asked to. Usually that is a power cut, a loose plug or a weak power supply" if self.crash == "box" else "VoidCloud stopped by itself and was started again", last)
    def watch(self):
        n = 0; self.evidence()
        while True:
            time.sleep(5); n += 1
            for every, fn in ((12, self.look), (1, self.shine), (12, self.push_apps), (60, self.alive), (120, self.update_apps), (120, self.update_self), (120, self.save_memory)):
                if n % every: continue
                try: fn()
                except Exception as e: print(f"care, {fn.__name__}:", repr(e), flush=True)
    def look(self):
        """New trouble goes into the diary and to your phone, but only if it is still there the second time."""
        now, bad = time.time(), {}; self.busy = self.box.any_job("updates-install", "release", "release-back"); self.network()  # asking costs this processor a second, so once a minute
        for m in self.cloud.modules:
            try: bad.update({re.sub(r"\d+", "#", a["text"]): a["text"] for a in m.alerts(SimpleNamespace(admin=True, name="", session="")) if a["level"] == "bad"})
            except Exception as e: print("alerts:", m.id, repr(e), flush=True)
        for k, t in bad.items():
            s = self.seen.setdefault(k, {"n": 0, "text": t}); s["n"] += 1
            if s["n"] == 2:
                self.note(t, "bad")
                if now - self.told.get(k, 0) > 6 * 3600: self.told[k] = now; self.tell(t)
        for k in [k for k in self.seen if k not in bad]:
            s = self.seen.pop(k); t = s["text"]
            if s["n"] >= 2: self.note("Solved: " + t, "good")
        self.troubles = [s["text"] for s in self.seen.values() if s["n"] >= 2]
    def network(self):
        """Without network nobody can open the page, so only the light can tell."""
        now = time.time()
        if not self.box.online(): self.away = self.away or now
        elif self.away:
            m = round((now - self.away) / 60); self.away = 0
            if m >= 1: self.note(f"The network was gone for {m} {'minute' if m == 1 else 'minutes'}. A loose cable or the router is the usual reason", "bad")
    def push_apps(self):
        """An app that gave up gets another chance later. Three times, then a person has to look."""
        apps = self.cloud.module("apps")
        if not apps: return
        names = apps.names(); st = apps.box.app_states(names); now = time.monotonic()
        for n in names:
            s = st.get(n, {}).get("state"); t = self.tries.get(n)
            if s == "failed":
                if not t: self.cloud.problems.add(f"App {apps.called(n)}", apps.why(n, st[n]).get("why") or "It stopped because of a problem", apps.box.app_logs(n, 40).decode(errors="replace"))
                t = self.tries.setdefault(n, {"n": 0, "at": now})
                if t["n"] < len(RETRY) and now - t["at"] >= RETRY[t["n"]]: t.update(n=t["n"] + 1, at=now); self.note(f"{apps.called(n)} had stopped, so it was started again"); apps.turn_on(n)
            elif t and s in ("running", "asleep") and now - t["at"] > 3 * 3600: del self.tries[n]
    def update_apps(self, force=False):
        """If you want that: ready-made apps get their new version while nobody uses them."""
        apps = self.cloud.module("apps")
        if not apps or not (self.set["auto"] or force): return
        used = apps.gate.visitors(look=True)
        for n in apps.names():
            d = apps.describe(n)
            if d["update"] and n not in used and self.box.app_states([n])[n]["state"] != "failed": rest = apps.asleep(n); off = not rest and self.box.app_states([n])[n]["state"] == "stopped"; apps.install(SimpleNamespace(json=lambda n=n: {"name": n}), d["library"]); off and apps.turn_off(n); self.note(f"{d['title'] or n} was updated", "good")

    def update_self(self):
        s = self.cloud.module("system"); s and s.keep_up(self.set["self"])

    def save_memory(self):
        """Idle programs make room for others, but only once it gets tight: squeezing costs a little time too."""
        m = self.box.memory_now()
        if self.set["saver"] and m["available"] < m["total"] * .4: self.box.job("squeeze")

    # --- the light ---
    def quiet(self, hour):
        l = self.set["light"]; a, b = l["from"], l["to"]; return l["night"] and (a <= hour < b if a < b else hour >= a or hour < b)
    def wanted(self, now=None):
        """(colour, "off", "steady", "blink", "fast" or "drive", why). What passes comes before what stays."""
        now = now or time.time(); l = self.set["light"]
        say = lambda why: (*SAYS[why], why)
        if self.until > now and (l["on"] or self.says == "finding"): return say(self.says)
        if not l["on"]: return l["color"], "off", "off"
        dark = self.quiet(time.localtime(now).tm_hour)
        if self.leaving > now or self.busy and not dark: return say("busy")
        if (b := self.cloud.module("backup")) and b.job["state"] == "running" and not dark: return say("backup")
        if self.away and now - self.away > 50: return say("offline")
        if self.troubles: return say("trouble")
        if dark: return l["color"], "off", "night"
        return l["color"], l["style"], "fine"
    def say(self, why, seconds=8):
        """Shows something for a moment. Doesn't make anyone wait for the light."""
        self.says, self.until, self.light_error = why, time.time() + seconds, ""; threading.Thread(target=self.shine, daemon=True).start()
    def done(self):
        if not self.quiet(time.localtime().tm_hour): self.say("done")
    def leave(self):  # a slow light never holds up an update or a restart
        self.leaving = time.time() + 150; t = threading.Thread(target=self.shine, daemon=True); t.start(); t.join(2.5)
    def shine(self, now=None):
        with self.beam: self.shine_(now)
    def shine_(self, now):
        if not self.box.has_light(): return
        c, how, _ = self.wanted(now); t = time.monotonic()
        if (c, how) == self.shown or (self.light_error and t - self.light_at < 600): return
        self.light_at = t; self.write("light.json", {"rgb": COLORS[c], "how": how})
        try: self.box.job("light"); self.shown, self.light_error = (c, how), ""
        except Error as e: self.light_error = str(e)

    # --- your phone ---
    def tell(self, text):
        if self.set["push"]: threading.Thread(target=self.send, args=(text, 4), daemon=True).start()
    def send(self, text, tries=1):
        for i in range(tries):
            try: urllib.request.urlopen(urllib.request.Request(self.push_to(), text.encode(), {"Title": "VoidCloud", "User-Agent": "VoidCloud"}), timeout=15).close(); return True
            except (OSError, ValueError, http.client.HTTPException) as e: print("could not send an alert:", e, flush=True)
            if i + 1 < tries: time.sleep(30)  # just after a power cut the internet is often not back yet
        return False

    def push_to(self):
        """Where alerts go. "app:topic" is the ntfy app on this box, wherever its port is."""
        to = self.set["push"]
        if not to.startswith("app:"): return to
        if not (n := self.ntfy()): raise OSError("the app ntfy is not on this box any more")
        return f"http://127.0.0.1:{self.cloud.module('apps').port(n) + INNER}/{to[4:]}"
    def ntfy(self):
        apps = self.cloud.module("apps"); return next((n for n in apps.names() if apps.read(apps.root / n / "source.json").get("library") == "ntfy" and apps.port(n)), "") if apps else ""
    def alerts(self, user):
        return [{"level": "info", "text": "The box restarted without being asked to. If you didn't pull the plug, check its power cable.", "page": "system"}] if self.odd and time.time() - self.odd < 86400 else []
    @route("GET", "/care")
    def show(self, req):
        c, how, why = self.wanted(); n = self.ntfy()
        try: me = self.box.network()[0] if n else ""
        except (Error, OSError, AttributeError): me = ""
        return {**self.set, "ntfy": {"name": n, "port": self.cloud.module("apps").port(n), "at": me} if n else None, "colors": list(COLORS), "says": {k: v for k, v in SAYS.items() if k != "finding"}, "now": {"color": c, "how": how, "why": why, "error": self.light_error}, "clock": time.strftime("%H:%M"), "troubles": self.troubles, "lamp": self.box.has_light(), "saved": self.box.job_result("squeeze")}
    @route("PUT", "/care")
    def change(self, req):
        """{"light": {...}, "auto": true}: only what changes"""
        d = req.json(); l = d.get("light", {}); hour = lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 24
        ok = {"on": lambda v: isinstance(v, bool), "night": lambda v: isinstance(v, bool), "color": lambda v: isinstance(v, str) and v in COLORS, "style": lambda v: v in ("steady", "drive"), "from": hour, "to": hour}
        if set(d) - {"light", "auto", "saver", "self"} or not isinstance(l, dict) or not all(isinstance(d.get(k, False), bool) for k in ("auto", "saver", "self")) or any(k not in ok or not ok[k](v) for k, v in l.items()): raise Error(400, "that setting doesn't exist")
        with self.lock: self.set["light"].update(l); self.set.update({k: d[k] for k in ("auto", "saver", "self") if k in d}); self.write("care.json", self.set); self.light_error = ""
        return self.show(req)
    @route("POST", "/care/squeeze")
    def squeeze(self, req): return self.box.job("squeeze")
    @route("POST", "/care/find")
    def blink(self, req):
        """Blinks white for 30 seconds, or with {"show": "backup"} shows what that looks like."""
        why = req.json().get("show") or "finding"
        if not isinstance(why, str) or why not in SAYS: raise Error(400, "the light can't show that")
        if why != "finding" and not self.set["light"]["on"]: raise Error(409, "turn the light on first")
        self.says, self.until, self.light_error = why, time.time() + (30 if why == "finding" else 8), ""; self.shine(); return self.show(req)
    @route("POST", "/care/push")
    def push(self, req):
        """{"on": true} makes a secret address at ntfy.sh, {"url"} uses your own, {"app": true} the ntfy app on this box, {"on": false} stops. {"test": true} sends one."""
        d = req.json()
        if d.get("test") is True:
            if not self.set["push"]: raise Error(409, "turn alerts on first")
            if not self.send("This is a test. Alerts from your box work."): raise Error(502, "the alert could not be sent. Is the internet working?" if not self.set["push"].startswith("app:") else "ntfy on this box did not take the alert. Is the app running?")
            return self.show(req)
        url = str(d.get("url", "")).strip()
        if url and not re.fullmatch(r"https?://[^\s/]+/\S{1,200}", url): raise Error(400, "use an address like https://ntfy.sh/a-long-secret-name")
        if d.get("app") is True and not self.ntfy(): raise Error(409, "install ntfy from the store first")
        with self.lock: self.set["push"] = "app:voidcloud-" + secrets.token_hex(6) if d.get("app") is True else url or ("https://ntfy.sh/voidcloud-" + secrets.token_hex(10) if d.get("on") is True else ""); self.write("care.json", self.set)
        return self.show(req)
    @route("GET", "/care/diary")
    def read_diary(self, req): n = req.get("n", "50"); return {"diary": self.diary[::-1][:int(n) if re.fullmatch(r"\d{1,3}", n) else 50]}
