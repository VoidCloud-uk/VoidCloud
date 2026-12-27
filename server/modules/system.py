"""The box itself: status, services, logs, Debian updates and power."""
import base64, hashlib, json, os, re, threading, time
from box import SERVICES
from core import HERE, Error, Module, route
from releases import Releases

def table(p):
    try: return json.loads(p.read_text())
    except (OSError, ValueError): return {}
def version(at):
    try: return (at / "VERSION").read_text().strip()
    except OSError: return ""


class System(Module):
    title, order, group = "System", 90, "box"
    def start(self):
        (self.data / "private").mkdir(exist_ok=True, mode=0o700); self.new = Releases(self.data / "private", self.box, HERE); self.all, self.going = {"busy": False, "text": "", "part": None, "at": 0, "bad": [], "done": []}, threading.Lock(); self.note_all = self.data / "private/everything.json"
        if self.note_all.exists(): self.all["busy"] = True; threading.Thread(target=self.everything, args=(True,), daemon=True).start()  # VoidCloud itself is done, now the apps

    def alerts(self, user):
        out = []; n = len(self.box.job_result("updates-check").get("packages", [])); m = self.box.system(self.data)["memory_mb"]
        if n: out.append({"level": "info", "text": f"{n} Debian {'update is' if n == 1 else 'updates are'} ready.", "page": "system"})
        care = self.cloud.module("care")
        if (new := self.new.next()) and not (care and care.set["self"]): out.append({"level": "info", "text": f"VoidCloud {new['version']} is ready.", "page": "system"})
        if m["available"] < 25: out.append({"level": "bad", "text": f"Only {m['available']} MB of memory is free. Stop an app you don't need.", "page": "apps"})
        new = [p for p in self.cloud.problems.show() if time.time() - p["at"] < 86400 and not p["where"].startswith(("App ", "Page "))]  # an app says so itself, and what went wrong in a page is only for the list
        if new: out.append({"level": "info", "text": f"{new[0]['where']}: {new[0]['text'][:140]}" if len(new) == 1 else f"{len(new)} problems were written down today.", "page": "system"})
        for s in self.box.services():
            if s["state"] == "failed": out.append({"level": "bad", "text": f"{s['title']} has stopped working.", "page": "system"})
        return out
    @route("GET", "/system", access="user")
    def status(self, req): return self.box.system(self.data)
    @route("GET", "/system/services")
    def services(self, req): return {"services": self.box.services()}
    @route("GET", "/system/logs")
    def logs(self, req):
        unit = req.get("service")
        if unit and unit not in SERVICES: raise Error(404, "no such service")
        return self.box.logs(unit, req.get("problems") == "1", 200)
    @route("GET", "/system/problems")
    def problems(self, req): return {"problems": self.cloud.problems.show()}
    @route("DELETE", "/system/problems")
    def forget(self, req):
        """?id=...: only this one"""
        self.cloud.problems.clear(req.get("id")); return self.problems(req)
    @route("POST", "/problems", access="user")
    def tell(self, req):
        """The page reports its own mistakes here."""
        d = req.json(); get = lambda k, n: d[k][:n] if isinstance(d.get(k), str) else ""
        if not get("text", 1): raise Error(400, "expected text")
        self.cloud.problems.add("Page " + re.sub(r"files/.*|token=.*", "files", get("where", 60)), get("text", 300), get("detail", 2000)); return {"ok": True}
    @route("GET", "/system/updates")
    def updates(self, req):
        busy = next((a for a in ("check", "install") if self.box.job_running("updates-" + a)), None); last = self.box.job_result("updates-check"); done = self.box.job_result("updates-install")
        show = busy or ("install" if "error" in done else "check" if "error" in last else None)
        return {"busy": busy, "checked": last.get("checked"), "packages": last.get("packages", []), "error": done.get("error") or last.get("error"), "log": self.box.job_log("updates-" + show) if show else "", "progress": self.box.job_result("updates-progress") if busy else {}}
    @route("POST", "/system/updates/{what}")
    def update(self, req, what):
        if what not in ("check", "install"): raise Error(404, "not found")
        if self.updates(req)["busy"]: raise Error(409, "an update is already running")
        self.box.job("updates-" + what, wait=False); care = self.cloud.module("care")
        if care and what == "install": care.busy = True
        return {"started": what}
    @route("GET", "/system/release")
    def release(self, req):
        """VoidCloud itself: its version, the one before, what is new, and how an update is going."""
        going = next((a for a in ("release", "release-back") if self.box.job_running(a)), None); last = self.box.job_result("release"); back = self.box.job_result("release-back")
        return {"version": version(HERE), "sum": table(HERE / "release.json").get("sum", ""), "previous": version(HERE.with_name(HERE.name + ".old")), "quick": self.box.quick(), "news": table(HERE / "NEWS.json").get("versions", []), **self.new.state(),
                "busy": going, "progress": self.box.job_result("release-progress") if going else {}, "upload": last.get("upload", ""), "error": last.get("error", ""), "back_error": back.get("error", "")}
    def idle(self):
        if any(map(self.box.job_running, ("release", "release-back", "updates-install"))): raise Error(409, "an update is already running")
    @route("POST", "/system/release/check")
    def look(self, req): self.new.look(); return self.release(req)
    @route("POST", "/system/release/install")
    def get_release(self, req): self.idle(); self.new.hand_over(); self.leaving(); self.box.job("release", wait=False); return {"started": True}
    def keep_up(self, wanted, now=None):
        """Every few minutes: looks for a new version four times a day. If you want that, it installs it at night, or after two days
        when nobody is there. A box that is off every night gets it, too."""
        now = now or time.time(); hour = time.localtime(now).tm_hour
        if any(map(self.box.job_running, ("release", "release-back", "updates-install", "updates-check"))): return ""
        if time.monotonic() - self.new.since > 6 * 3600: self.new.look()
        new = self.new.next()
        if not new or not wanted: return ""
        apps = self.cloud.module("apps"); quiet = time.monotonic() - self.cloud.used > 1200 and not (apps and apps.gate.visitors(look=True))
        if not (3 <= hour < 5 or quiet and now - new["since"] > 2 * 86400): return ""
        self.cloud.note(f"VoidCloud {new['version']} is being installed"); self.new.hand_over(); self.leaving(); self.box.job("release", wait=False); return new["version"]
    # --- everything from GitHub, with one button ---
    @route("GET", "/system/all")
    def all_now(self, req): return self.all
    @route("POST", "/system/all")
    def all_go(self, req):
        """VoidCloud itself first, then every ready-made app. It goes on without the page, and after VoidCloud has started again."""
        self.idle()
        with self.going:
            if self.all["busy"]: raise Error(409, "an update is already running")
            self.all = {"busy": True, "text": "Asking GitHub", "part": None, "at": 0, "bad": [], "done": []}
        self.note_all.write_text("{}"); threading.Thread(target=self.everything, daemon=True).start(); return self.all
    def everything(self, again=False):
        say = lambda text, part=None: self.all.update(text=text, part=part); bad, done = self.all["bad"], self.all["done"]
        try:
            if again:
                say("Starting"); end = time.monotonic() + 90
                while not hasattr(getattr(self, "cloud", None), "web_state") and time.monotonic() < end: time.sleep(.2)
                if self.cloud.broken: return  # this version is about to be taken back, and the one before goes on
                error = self.box.job_result("release").get("error"); error and bad.append("VoidCloud: " + error)
            else:
                self.new.look(); self.new.error and bad.append("VoidCloud: " + self.new.error)
                if new := self.new.next():
                    say(f"Installing VoidCloud {new['version']}"); self.cloud.note(f"VoidCloud {new['version']} is being installed"); self.new.hand_over(); self.leaving(); self.box.job("release", wait=False); time.sleep(1)
                    while self.box.job_running("release"): say(self.box.job_result("release-progress").get("text") or "Unpacking", self.box.job_result("release-progress").get("percent")); time.sleep(.5)
                    error = self.box.job_result("release").get("error"); error and bad.append("VoidCloud: " + error)  # when it works, this program has been replaced by now
            if apps := self.cloud.module("apps"):
                say("Getting the newest apps"); apps.shelf.tried = -1e9; apps.shelf.own or apps.shelf.get(); apps.shelf.error and bad.append(apps.shelf.error)
                todo = [a for a in (apps.describe(n) for n in apps.names()) if a["update"]]
                for i, a in enumerate(todo):
                    name = a["title"] or a["name"]; say(f"{name}, {i + 1} of {len(todo)}", round(100 * i / len(todo)))
                    try:
                        apps.renew(a["name"]); end = time.monotonic() + 90
                        while apps.box.app_states([a["name"]])[a["name"]]["state"] == "starting" and time.monotonic() < end: time.sleep(1)
                        done.append(name)
                    except Exception as e: bad.append(f"{name}: {e}")
                if done: self.cloud.note(f"Updated: {', '.join(done)}")
        except Exception as e: bad.append(str(e)); print("updating everything:", repr(e), flush=True)
        finally: self.note_all.unlink(missing_ok=True); self.all.update(busy=False, text="", part=None, at=int(time.time()))
    def leaving(self): care = self.cloud.module("care"); care and care.leave()  # the light says: don't pull the plug now
    @route("PUT", "/system/release")
    def take_release(self, req):
        """A new version that someone sends, not GitHub. It has to be signed: helper.py checks that, not this part."""
        try: sig = base64.b64decode(req.handler.headers.get("X-Signature", ""), validate=True)
        except ValueError: sig = b""
        if not self.box.quick(): raise Error(409, "this box only takes updates with its root password")
        if not sig or len(sig) > 4096: raise Error(400, "the update has no signature")
        if not 0 < req.size <= 64 << 20: raise Error(413, "that is not a VoidCloud update")
        self.idle(); at = self.data / "private/release"; new = at.with_suffix(".part"); at.parent.mkdir(exist_ok=True, mode=0o700)
        try:
            with open(new, "wb") as f: req.save_to(f); os.fsync(f.fileno())
            at.with_suffix(".sig").write_bytes(sig); os.replace(new, at)
        finally: new.unlink(missing_ok=True)
        name = hashlib.sha256(at.read_bytes()).hexdigest()[:16]; self.leaving(); self.box.job("release", wait=False); return {"upload": name}
    @route("POST", "/system/release/back")
    def go_back(self, req):
        if not version(HERE.with_name(HERE.name + ".old")): raise Error(409, "there is no version before this one")
        self.idle(); self.leaving(); self.box.job("release-back", wait=False); return {"started": True}
    @route("POST", "/system/restart")
    def restart(self, req): self.leaving(); self.box.power("restart"); return {"ok": True, "action": "restart"}
    @route("POST", "/system/shutdown")
    def shutdown(self, req): self.leaving(); self.box.power("shutdown"); return {"ok": True, "action": "shutdown"}
