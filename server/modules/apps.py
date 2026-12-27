"""Upload code and run it. Each app runs in the sandbox described in voidapp@.service."""
import base64, http.client, json, os, re, secrets, shutil, stat, tarfile, tempfile, threading, time, urllib.error, urllib.parse, urllib.request, zipfile
from pathlib import Path
from types import SimpleNamespace
import launch, store, usb
from shelf import Shelf
from core import HERE, Error, Module, route, safe_path
from accounts import User
from gate import ENTER, INNER, Door, Gate, Passes

MAX_UPLOAD, MAX_UNPACKED, MAX_FILES = 256 << 20, 1 << 30, 40000
PORTS, NAME = [p for p in range(9001, 9100) if p != 9091], re.compile(r"[a-z][a-z0-9-]{0,31}")
KEY, RESERVED = re.compile(r"[A-Z][A-Z0-9_]{0,31}"), {"PORT", "DATA_DIR", "PATH", "HOME", "VOIDCLOUD_KEY", "VOIDCLOUD_START", "VOIDCLOUD_SHIM", "VOIDCLOUD_PACKAGES", "SHARED_DIR", "USB_DEVICE", "USB_DEVICES"}
TOOLS = {"node": ("Node.js", "For apps written in JavaScript that run on the box."), "pip": ("Python packages", "Gets the packages an app lists in its requirements.txt."), "kiwix": ("Kiwix", "Shows the books of the offline library."), "radicale": ("Radicale", "Keeps calendars and contacts in step with phones."), "php": ("PHP", "Runs FreshRSS, Kanboard and DokuWiki."), "git": ("Git", "Keeps the history of code."), "mqtt": ("Mosquitto", "Passes messages between smart home devices."), "media": ("Fonts and languages", "What Jellyfin needs from Debian."), "steam": ("Steam's libraries", "Game servers that come from Steam need these."), "qemu": ("Virtual machines", "QEMU, which runs whole systems inside this one.")}
PACKAGE = re.compile(r"[A-Za-z0-9][\w.-]{0,80}(\[[\w,-]{1,40}\])?((==|>=|<=|~=|<|>|!=)[\w.*]{1,20}(,(==|>=|<=|~=|<|>|!=)[\w.*]{1,20})*)?")
CALLED = {"PIL": "pillow", "cv2": "opencv-python-headless", "yaml": "PyYAML", "bs4": "beautifulsoup4", "dotenv": "python-dotenv", "serial": "pyserial", "telegram": "python-telegram-bot", "discord": "discord.py", "dateutil": "python-dateutil", "Crypto": "pycryptodome", "websocket": "websocket-client", "nacl": "pynacl", "jwt": "PyJWT", "zmq": "pyzmq", "usb": "pyusb", "git": "GitPython", "sklearn": "scikit-learn", "magic": "python-magic", "socketio": "python-socketio", "paho": "paho-mqtt"}  # packages with another name than the one in the code
NEVER = {"node_modules/.cache", ".git", "__pycache__", ".venv", "venv", ".DS_Store", "__MACOSX"}  # not needed to run anything


def unpack(src, dest, filename, start="", code=True):
    """Extract an upload. Links and special files are refused, so nothing can land outside dest."""
    total = count = 0
    def add(name, stream, executable):
        nonlocal total, count
        if NEVER & set(Path(name).parts): return
        count += 1
        if count > MAX_FILES: raise Error(413, "too many files")
        out = dest / safe_path(name); out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "wb") as f:
            while chunk := stream.read(1 << 16):
                total += len(chunk)
                if total > MAX_UNPACKED: raise Error(413, "unpacked upload is too large")
                f.write(chunk)
        out.chmod(0o755 if executable else 0o644)
    if filename:
        if "/" in filename or "\\" in filename: raise Error(400, "file must be a plain file name")
        with open(src, "rb") as f: add(filename, f, True)
    elif zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            for i in z.infolist():
                mode = i.external_attr >> 16
                if i.is_dir(): continue
                if stat.S_IFMT(mode) not in (0, stat.S_IFREG): raise Error(400, f"it contains a link, which is not allowed here: {i.filename!r}")
                with z.open(i) as f: add(i.filename, f, bool(mode & 0o111))
    else:
        try: t = tarfile.open(src, "r:*")
        except tarfile.TarError: raise Error(400, "that is not a .zip or .tar.gz file. RAR and 7z can't be opened here, so pack it as a zip")
        with t:
            for i in t:
                if i.isdir(): continue
                if NEVER & set(Path(i.name).parts): continue
                if not i.isreg():
                    if "node_modules/.bin/" in i.name: continue  # shortcuts npm makes; the programs behind them are there
                    raise Error(400, f"it contains a link, which is not allowed here: {i.name!r}")
                add(i.name, t.extractfile(i), bool(i.mode & 0o111))
    if not code: return dest
    items = [p for p in dest.iterdir() if p.name != "__MACOSX"]  # a zipped folder usually has one top-level directory
    root = items[0] if len(items) == 1 and items[0].is_dir() else dest
    try: launch.plan(str(root), start)
    except launch.NoPlan as e: raise Error(400, str(e))
    return root


def explain(log, code):
    """Why an app stopped, in plain words, from its last messages. Returns (text, "settings", "code" or "")."""
    lines = [l.strip() for l in log.splitlines() if l.strip()][-60:]; t = "\n".join(lines)
    def last(rx): f = list(re.finditer(rx, t, re.M)); return f[-1] if f else None
    if m := last(r"^(?:SyntaxError|IndentationError|TabError)"):
        w = list(re.finditer(r'File "(?:[^"]*/)?([^"/]+)", line (\d+)', t[:m.start()])); return (f"There is a typing mistake in the code{f', near line {w[-1][2]} of {w[-1][1]}' if w else ''}.", "code")
    for rx, say, fix in (
        (r"^pip is not installed on this box", "It needs packages for Python. This box can get them for you, once the tool for that is installed.{}", "pip"),
        (r"^node is not installed on this box.*", "It is written for Node.js, which is not on this box yet.{}", "node"),
        (r"(?:No matching distribution found for|Could not find a version that satisfies the requirement) ([\w.\[\]<>=!~-]+)", 'The package "{}" has no ready-made version for this box. Check its name, try another version of it, or do without it.', "packages"),
        (r"^The packages could not be installed", "The packages it needs could not be installed. The messages below say why. Is the internet working?{}", ""),
        (r"^Radicale is not installed on this box", "It needs Radicale, and that is not complete. Start it again, and the box gets it.{}", ""),
        (r"No module named '([^'.]+)", 'It needs the package "{}", which this box can get for you.', "package"),
        (r"Cannot find (?:module|package) '([^'./][^']*)'", 'It needs the package "{}". Run npm install on your computer, then upload the project again together with its node_modules folder.', "code"),
        (r"Cannot find module '([^']+)'", "It looks for a file that is not there: {}", "code"),
        (r"cannot start \S+: Exec format error|wrong ELF class|Exec format error", "This program was built for another kind of computer. It has to be built for Linux ARMv7.{}", "code"),
        (r"(GLIBC_\S+)' not found", "This program was built for a newer or different Linux ({}). Build it for the Debian of this box, or as a static program.", "code"),
        (r"KeyError: '([A-Z][A-Z0-9_]*)'", 'It needs a setting named {}. Add it under Settings, in "Your own variables".', "settings"),
        (r"Address already in use|EADDRINUSE", "It tried to use a port that is taken. Your code should use the number in the PORT variable.", "code"),
        (r"^MemoryError|Cannot allocate memory|heap out of memory", "It ran out of memory. Apps here can use about 160 MB.", ""),
        (r"No space left on device", "The disk is full. Delete something in Files and empty the trash, then start it again.", ""),
        (r"Read-only file system|Permission denied: '([^']+)'", "It tried to save something outside its own folder. Your code should save in the folder named in the DATA_DIR variable.", "code"),
        (r"(?:No such file or directory: '|can't open file ')([^']+)'", "It looks for a file that is not there: {}", "code"),
        (r"name resolution|Name or service not known|Network is unreachable", "It could not reach the internet. Check the network, then start it again.", ""),
        (r"^kiwix-serve is not installed on this box", "It needs Kiwix, the program that shows the books. This box can get it for you.{}", "kiwix"),
        (r"^(\S+) is not installed on this box.*", 'It needs the program "{}", which is not on this box.', "code")):
        if m := last(rx): return say.format(m[1] if m.re.groups and m[1] else ""), fix
    if code == 9: return "The box stopped it, most likely because memory ran out. Turn off an app you don't need, then start it again.", ""
    return (f"Its last message was: {lines[-1][:200]}" if lines else "It stopped without saying why."), ""


class AppDoor(Door):
    """Who may open an app, and what the app is told about them."""
    def __init__(self, apps, n): super().__init__(apps.port(n)); self.apps, self.n, self.link = apps, n, f"apps/{n}/open"
    def may(self, user, path): return self.apps.may(self.n, user) and (bool(user) or not (p := self.apps.rule(self.n)["private"]) or not f"{path.split('?')[0]}/".startswith(p + "/"))
    def tell(self, user): return self.apps.introduce(self.n, user)
    def wake(self): return self.apps.wake(self.n)
    @property
    def clients(self): return self.apps.rule(self.n)["clients"]
    def going(self): return self.apps.box.app_states([self.n]).get(self.n, {}).get("state") in ("running", "starting")


class Apps(Module):
    title, order, access = "Apps", 22, "user"
    QUIET, SHORT = 900, 180  # seconds without a visitor until an app may go to sleep, and when memory is short
    ROOMY, TIGHT = 90, 45  # MB free. Above the first nothing has to sleep, so apps open at once. Below the second they sleep sooner
    def start(self):
        self.power, self.plugs = self.box.strength(), {}; self.reasons, self.mute, self.past = {}, {}, {}; self.root = self.data / "apps"; self.shelf = Shelf(self.data / "shelf"); self.root.mkdir(exist_ok=True); self.mend(); self.lock = threading.RLock(); self.getting, self.short, self.fetching = {}, {}, threading.Lock(); self.quiet, self.rules = {}, {}; self.passes = Passes(self.accounts); self.gate = Gate(self.passes, lambda: getattr(self.cloud, "port", 80))
        for n in self.names():
            if self.key(n): self.hold(n)
        threading.Thread(target=self.watch, daemon=True).start()

    def closing(self): self.gate.close()
    def mend(self):
        """The box may lose power in the middle of an update. An app then still has its code from before."""
        for p in list(self.root.iterdir()):
            try:
                if p.name.startswith(".new-"): shutil.rmtree(p, True)
                elif NAME.fullmatch(p.name) and not (p / "code").exists() and (p / "previous/code").is_dir(): self.swap_back(p); print(f"the update of {p.name} was cut off, so it is back at the version before", flush=True)
                if NAME.fullmatch(p.name) and not (p / "data").exists() and (p / "data-before").is_dir(): (p / "data-before").rename(p / "data")
            except OSError as e: print("could not mend", p.name, repr(e), flush=True)
    @staticmethod
    def swap_back(app):
        """Put the version before in place. The one it replaces takes its place, so this can be undone too."""
        old, now = app / "previous", app / ".swap"; shutil.rmtree(now, True); now.mkdir()
        for n in ("code", "source.json", "start.json"):
            if (app / n).exists(): (app / n).rename(now / n)
        for n in ("source.json", "start.json", "code"):  # the code last: without it, the next start does this again
            if (old / n).exists(): (old / n).rename(app / n)
        shutil.rmtree(old, True)
        if (now / "code").exists(): now.rename(old)
        else: shutil.rmtree(now, True)

    # --- sleeping: an app nobody uses is stopped, and starts again when someone opens it ---
    def asleep(self, n): return (self.root / n / "asleep").exists()
    def sleeps(self, n):
        """May it sleep? Its settings page decides, then the app itself. Only apps that do nothing on their own can."""
        own = self.read(self.root / n / "sleep.json").get("on"); return own if isinstance(own, bool) else self.about(self.root / n / "code")["sleep"]
    def hold(self, n):
        """Answer at the app's address."""
        try: self.gate.hold(n, AppDoor(self, n))
        except (OSError, TypeError) as e: print(f"could not open the door of {n}:", e, flush=True)
    def move_in(self):
        """Apps from before 2.10 listened on their address themselves."""
        end = time.monotonic() + 60
        while not hasattr(getattr(self, "cloud", None), "web_state") and time.monotonic() < end: time.sleep(.2)
        if self.cloud.broken: return  # this version is about to be taken back
        for n in self.names():
            if self.key(n) or not self.port(n): continue
            try:
                with self.lock:
                    on = self.asleep(n) or self.box.app_states([n]).get(n, {}).get("state") in ("running", "starting"); port = self.port(n); on and self.box.app_rest(n); self.write_env(n, port); self.hold(n)
                    if on and not self.asleep(n): self.box.app_start(n)
            except Exception as e: print(f"could not move {n}:", repr(e), flush=True)

    # --- who may open an app -----------------------------------------------
    def key(self, n):
        """How an app knows that a request came through the gate, and that what it says about the visitor is true."""
        try: m = re.search(r'^VOIDCLOUD_KEY="([\w-]+)"$', (self.root / n / "env").read_text(), re.M)
        except OSError: return ""
        return m[1] if m else ""
    def rule(self, n):
        """{"who": "public", "people", "admins" or a list of names, "tell": may the app know who is there?}"""
        if n not in self.rules:
            own, about = self.read(self.root / n / "access.json"), self.read(self.root / n / "code/voidcloud.json"); ready = bool(self.read(self.root / n / "source.json").get("library")); who = own.get("who", about.get("access")); tell = own.get("tell", about.get("user"))
            self.rules[n] = {"who": who if who in ("public", "people", "admins") or isinstance(who, list) else "people", "ready": ready, "tell": ready or tell is True, "private": about["private"] if isinstance(about.get("private"), str) else "", "clients": about.get("clients") is True}  # private: the part of an open app that still needs a login
        return self.rules[n]
    def may(self, n, user):
        who = self.rule(n)["who"]; return who == "public" or bool(user) and (user.admin or who == "people" or isinstance(who, list) and user.name in who)
    def introduce(self, n, user):
        out = [("X-VoidCloud-Key", self.key(n))]
        if not self.rule(n)["tell"]: return out + [("X-VoidCloud-User", ""), ("X-VoidCloud-Admin", "")]
        if user and self.rule(n)["ready"]: out.append(("X-VoidCloud-People", ",".join(x for x, u in list(self.accounts.users.items()) if self.may(n, User(x, u["admin"], "")))))  # so a ready-made app can offer who to write to
        if (p := self.cloud.module("ports")) and self.rule(n).setdefault("ports", bool(p.of(n)[0])): out.append(("X-VoidCloud-Ports", json.dumps(p.tell(n))))
        if user and self.old_kit(n) and (p := self.read(self.root / n / "settings.json").get("PASSWORD")): out.append(("Authorization", "Basic " + base64.b64encode(f"x:{p}".encode()).decode()))  # until it is updated, a ready-made app still asks for its own password
        return out
    def old_kit(self, n):
        if "old" not in self.rule(n):
            try: self.rule(n)["old"] = bool(self.read(self.root / n / "source.json").get("library")) and "VOIDCLOUD_KEY" not in (self.root / n / "code/kit.py").read_text()
            except OSError: self.rule(n)["old"] = False
        return self.rule(n)["old"]
    @route("POST", "/apps/{name}/enter", access="user")
    def enter(self, req, n):
        """How the page opens an app: an address that is good once."""
        if n == "+torrents": return self.cloud.module("extras").enter(req)
        self.need(n)
        if not self.may(n, req.user): raise Error(403, "this app is not for you. An admin can let you in")
        st = self.box.app_states([n]).get(n, {"state": "stopped"}); d = self.describe(n); home = self.read(self.root / n / "code/voidcloud.json").get("home", "/"); home = home if isinstance(home, str) and home.startswith("/") and (req.user.admin or home != self.rule(n)["private"]) else "/"
        return {"name": n, "title": d["title"] or n, "library": d["library"], "look": d["look"], "port": d["port"], "doing": self.doing(n) if st["state"] in ("running", "starting") else "", "state": "asleep" if self.asleep(n) else st["state"], "home": home, "path": f"{ENTER}?ticket={self.passes.ticket(req.user)}&to={urllib.parse.quote(home, safe='/')}"}
    @route("POST", "/apps/{name}/wake", access="user")
    def nudge(self, req, n):
        """Someone is about to open it, so it can begin to wake up."""
        self.need(n)
        if not self.may(n, req.user): raise Error(403, "this app is not for you. An admin can let you in")
        if self.asleep(n): self.wake(n)
        return {}
    @route("POST", "/apps/{name}/access")
    def set_access(self, req, n):
        """{"who": "public", "people", "admins" or ["ann"], "tell": true}"""
        app = self.need(n); d = req.json(); who, tell = d.get("who", self.rule(n)["who"]), d.get("tell", self.rule(n)["tell"])
        if who not in ("public", "people", "admins") and not (isinstance(who, list) and len(who) <= 100 and all(isinstance(x, str) and x in self.accounts.users for x in who)): raise Error(400, "choose who may open it")
        if not isinstance(tell, bool): raise Error(400, "tell must be true or false")
        self.private(app / "access.json", json.dumps({"who": who, "tell": tell})); self.rules.pop(n, None); return self.info(req, n)
    def people_changed(self):
        """Someone new with an old name must not get into the old one's apps."""
        for n in self.names():
            who = self.rule(n)["who"]
            if isinstance(who, list) and set(who) - set(self.accounts.users): self.private(self.root / n / "access.json", json.dumps({"tell": self.rule(n)["tell"], "who": [x for x in who if x in self.accounts.users]})); self.rules.pop(n, None)

    # --- on, off and asleep ------------------------------------------------
    def turn_on(self, n):
        with self.lock:
            (self.root / n / "asleep").unlink(missing_ok=True); self.quiet.pop(n, None); self.short.pop(n, None); t = self.lacks(n)
            if not t: (self.root / n / "waiting").unlink(missing_ok=True); return self.box.app_start(n)
            (self.root / n / "waiting").touch()  # so that a power cut doesn't make it forget
            if n in self.getting: return
            self.getting[n] = t; self.box.app_rest(n)
        threading.Thread(target=self.get_first, args=(n, t), daemon=True).start()
    def turn_off(self, n):
        with self.lock: (self.root / n / "waiting").unlink(missing_ok=True); self.getting.pop(n, None); self.short.pop(n, None); self.box.app_stop(n); (self.root / n / "asleep").unlink(missing_ok=True)

    # --- programs from Debian that some apps need ---
    def lacks(self, n):
        """The program this app needs that isn't there, or not completely yet."""
        t = self.about(self.root / n / "code")["tool"]; return t if t and (not self.box.has_tool(t) or self.box.job_running("tool-" + t)) else ""
    def get_first(self, n, t):
        """Gets it, then starts the app. If that fails, the app says why."""
        try: error = self.fetch_tool(t)
        except Exception as e: error = "it could not be installed"; print(f"getting {t} for {n}:", repr(e), flush=True)
        with self.lock:
            if self.getting.pop(n, None) != t or not (self.root / n / "waiting").exists(): return  # turned off or deleted meanwhile
            (self.root / n / "waiting").unlink(missing_ok=True)
            if error: self.short[n] = f"It needs {TOOLS[t][0]}, and getting it did not work: {error}. Is the internet working? Start it again to try once more."; return
            try: self.box.app_start(n)
            except Exception as e: print(f"could not start {n}:", repr(e), flush=True)
    def fetch_tool(self, t):
        """Installs it, or waits for whoever is doing that. What went wrong, or nothing."""
        with self.fetching:
            end = time.monotonic() + 3600; others = ["updates-check", "updates-install", *("tool-" + x for x in TOOLS if x != t)]
            while any(map(self.box.job_running, others)) and time.monotonic() < end: time.sleep(3)
            if self.box.has_tool(t) and not self.box.job_running("tool-" + t): return ""
            if not self.box.job_running("tool-" + t): self.box.job("tool-" + t, wait=False)
            while self.box.job_running("tool-" + t) and time.monotonic() < end: time.sleep(2)
            if self.box.has_tool(t): self.cloud.note(f"{TOOLS[t][0]} was installed"); return ""
            return self.box.job_result("tool-" + t).get("error") or "it did not install"
    def adopt(self, n, folder):
        """An app that comes back from a backup drive: everything it had, under its own name."""
        if not NAME.fullmatch(n) or not (folder / "code").is_dir(): raise Error(400, "that is not an app")
        for d, dirs, files in os.walk(folder):  # USB formats forget who may read and run what
            os.chmod(d, 0o755)
            for f in files:
                p = Path(d, f)
                with open(p, "rb") as h: head = h.read(4)
                p.chmod(0o600 if d == str(folder) else 0o755 if head[:2] == b"#!" or head == b"\x7fELF" else 0o644)
        (folder / "data").mkdir(exist_ok=True); [(folder / x).unlink(missing_ok=True) for x in ("asleep", "waiting", "env")]
        with self.lock:
            if (self.root / n).exists(): raise Error(409, "there is an app with this name already")
            port = next((p for p in PORTS if p not in {self.port(x) for x in self.names()}), None)
            if not port: raise Error(507, "no free ports")
            os.replace(folder, self.root / n); self.box.app_prepare(self.root / n); self.box.app_own(self.root / n); self.rules.pop(n, None); self.reasons.pop(n, None); self.write_env(n, port); self.hold(n); self.turn_on(n)
        self.cloud.note(f"{self.called(n)} was put back")
    def rest(self, n):
        with self.lock:
            if self.asleep(n): return True
            (self.root / n / "asleep").touch(); self.box.app_rest(n); self.quiet.pop(n, None); return True
    def wake(self, n):
        """Called by the gate. False if it is gone."""
        if not (self.root / n / "code").is_dir(): return False
        if not self.asleep(n): return True
        with self.lock:
            if self.asleep(n): (self.root / n / "asleep").unlink(missing_ok=True); self.box.app_wake(n)
            return True
    def room(self):
        """MB that are really free. What the system calls available includes programs it has to read again at once, so a lot of squeezed memory means that it is short."""
        m = self.box.memory_now(); return m["available"] - max(0, m.get("squeezed", 0) - 80)
    def look_around(self, now):
        names = [n for n in self.names() if self.sleeps(n) and not self.asleep(n)]
        if not names: return
        st, work, visited = self.box.app_states(names), self.box.app_work(), self.gate.visitors(); free = self.room(); limit, idle = self.SHORT if free < self.TIGHT else self.QUIET, []
        for n in names:
            if st.get(n, {}).get("state") != "running": self.quiet.pop(n, None); continue
            since, did = self.quiet.get(n, (now, 0)); did_now = work.get(n, 0)
            if n in visited or did_now - did > 5: since = now
            self.quiet[n] = (since, did_now)
            if now - since >= limit: idle.append((since, n))
        if free < self.ROOMY:
            for _, n in sorted(idle)[:None if free < self.TIGHT else 1]: self.rest(n)  # the one nobody used for longest. The next look sees whether that was enough
    def measure(self):
        """Memory of every app once a minute, for the last three hours. Only kept in memory."""
        now, used, names = int(time.time()), self.box.app_memory(), set(self.names()); self.past = {n: p for n, p in self.past.items() if n in names}
        for n in names: self.past[n] = [*self.past.get(n, [])[-179:], [now, used.get(n, 0)]]
    def watch(self):
        self.move_in(); turn = 0
        for n in self.names():
            if (self.root / n / "waiting").exists():
                try: self.turn_on(n)
                except Exception as e: print(f"could not go on with {n}:", repr(e), flush=True)
        while True:
            time.sleep(20); turn += 1
            try:
                self.look_around(time.monotonic()); self.usb_watch()
                if turn % 3 == 1: self.measure()
                self.shelf.fresh(age=6 * 3600 if self.shelf.ready else 600)
            except Exception as e: print("could not look which apps are idle:", repr(e), flush=True)
    def folder(self, n):
        if not NAME.fullmatch(n): raise Error(400, "app names use a-z, 0-9 and -, start with a letter, and have at most 32 characters")
        return self.root / n
    def need(self, n):
        a = self.folder(n)
        if not (a / "code").is_dir(): raise Error(404, "no such app")
        return a
    def names(self): return sorted(p.name for p in self.root.iterdir() if NAME.fullmatch(p.name) and (p / "code").is_dir())
    def port(self, n):
        """Where people open it."""
        try: return int(re.search(r"^PORT=\"?(\d+)\"?$", (self.root / n / "env").read_text(), re.M)[1]) - (INNER if self.key(n) else 0)
        except (OSError, TypeError): return None
    # --- what an app says about itself, in its voidcloud.json ---
    @staticmethod
    def read(p, kept={}):
        """What a JSON file says. Its text stays in memory until the file changes, because a list of apps needs dozens of them."""
        try:
            s = os.stat(p); mark = (s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_ino); have = kept.get(p := str(p))
            if not have or have[0] != mark:
                with open(p, encoding="utf-8") as f: have = (mark, f.read())
                if len(kept) > 500: kept.clear()
                if len(have[1]) < 20000: kept[p] = have
            d = json.loads(have[1])
        except (OSError, ValueError): return {}
        return d if isinstance(d, dict) else {}
    def about(self, folder):
        d = self.read(folder / "voidcloud.json"); text = lambda v, n: v[:n] if isinstance(v, str) else ""; fields = []
        for f in d.get("settings") if isinstance(d.get("settings"), list) else ():
            if isinstance(f, dict) and isinstance(f.get("key"), str) and KEY.fullmatch(f["key"]) and f["key"] not in RESERVED:
                fields.append({"key": f["key"], "label": text(f.get("label"), 80) or f["key"], "help": text(f.get("help"), 300), "type": f["type"] if f.get("type") in ("password", "number") else "text", "default": str(f.get("default", ""))[:500], "required": f.get("required") is True})
        pc = d["computer"] if isinstance(d.get("computer"), dict) else {}; want = {k: pc[k] for k in ("memory", "cores") if type(pc.get(k)) is int}
        return {"computer": want, "weak": self.weak(want), "usb": d["usb"] if d.get("usb") in usb.WORDS else "", "title": text(d.get("title"), 60), "about": text(d.get("about"), 300), "version": d["version"] if isinstance(d.get("version"), int) else 0, "settings": fields, "sleep": d.get("sleep") is True, "one": d.get("one") is True, "kvm": d.get("kvm") is True, "tool": d["tool"] if d.get("tool") in TOOLS else "", "reads": text(d.get("reads"), 60), "fits": not isinstance(d.get("machines"), list) or self.box.machine() in d["machines"]}
    def weak(self, want):
        """What this computer is missing for an app, or nothing. A few percent of the memory always belong to the system."""
        have = self.power
        if have["memory"] < want.get("memory", 0) * .92: return f"Needs {self.size(want['memory'])} of memory, this computer has {self.size(have['memory'])}"
        if have["cores"] < want.get("cores", 0): return f"Needs a processor with {want['cores']} cores, this computer has {have['cores']}"
        return ""
    @staticmethod
    def size(mb): return f"{round(mb / 1000, 1):g} GB" if mb >= 950 else f"{mb} MB"
    # --- things plugged in over USB ---
    def usb_ids(self, n): d = self.read(self.root / n / "usb.json").get("devices"); return [x for x in d if isinstance(x, str) and usb.KEY.fullmatch(x)] if isinstance(d, list) else []
    def usb_here(self, n): ids = self.usb_ids(n); return [d for d in self.box.plugged() if d["id"] in ids] if ids else []
    @route("GET", "/usb")
    def usb_list(self, req):
        owner = {i: n for n in self.names() for i in self.usb_ids(n)}
        return {"devices": [{**d, "word": usb.WORDS[d["kind"]], "app": owner.get(d["id"], ""), "title": owner.get(d["id"], "") and self.called(owner[d["id"]])} for d in self.box.plugged()]}
    @route("POST", "/apps/{name}/usb")
    def set_usb(self, req, n):
        """{"device": id, "on": true}: this app may use it, and no other app can until you take it away."""
        self.need(n); d = req.json(); i, ids = d.get("device"), self.usb_ids(n)
        if not isinstance(i, str) or not usb.KEY.fullmatch(i): raise Error(400, "choose a USB device")
        if d.get("on") is True:
            if not any(x["id"] == i for x in self.box.plugged()): raise Error(404, "it is not plugged in")
            if other := next((x for x in self.names() if x != n and i in self.usb_ids(x)), None): raise Error(409, f"{self.called(other)} uses it. Take it away there first")
            ids = [x for x in ids if x != i] + [i]
        else: ids = [x for x in ids if x != i]
        self.give_usb(n, ids); return self.info(req, n)
    def give_usb(self, n, ids=None):
        """Tells systemd and the app. An app that is on starts again, because it can only see new devices then."""
        with self.lock:
            if ids is not None: self.private(self.root / n / "usb.json", json.dumps({"devices": ids}))
            on = self.asleep(n) or self.box.app_states([n]).get(n, {}).get("state") in ("running", "starting", "failed"); r = self.box.job("usb-" + n); self.plugs[n] = [x["nodes"] + [x["raw"]] for x in self.usb_here(n)]; self.write_env(n, self.port(n)); (ids is not None or r.get("changed")) and on and self.turn_on(n)
    def usb_watch(self):
        """Something was unplugged and is back, maybe under another name."""
        for n in self.names():
            if self.usb_ids(n) and (now := [x["nodes"] + [x["raw"]] for x in self.usb_here(n)]) != self.plugs.get(n) and now: self.give_usb(n)
            elif self.usb_ids(n): self.plugs[n] = now
    def write_env(self, n, port):
        """Settings reach the app as environment variables. Only root can read the file."""
        app = self.root / n; values = {**{f["key"]: f["default"] for f in self.about(app / "code")["settings"]}, **self.read(app / "settings.json"), "PORT": str(port + INNER), "DATA_DIR": str(app / "data"), "VOIDCLOUD_KEY": self.key(n) or secrets.token_urlsafe(24)}
        if f := self.sees(n): values["SHARED_DIR"] = self.box.app_sees(Path(os.readlink(self.root / n / "see")))
        if u := self.usb_here(n): values["USB_DEVICES"] = " ".join(p for d in u for p in d["nodes"] or [d["raw"]]); values["USB_DEVICE"] = values["USB_DEVICES"].split(" ")[0]
        if s := self.start_line(n): values["VOIDCLOUD_START"] = s
        if p := self.packages(n): values["VOIDCLOUD_PACKAGES"] = " ".join(p)
        self.private(app / "env", "".join('{}="{}"\n'.format(k, v.replace("\\", "\\\\").replace('"', '\\"')) for k, v in values.items()))
    @staticmethod
    def private(p, text):
        tmp = p.with_name(p.name + ".new")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f: f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, p)
    # --- a folder of Shared it may read ---
    def sees(self, n):
        """Such as shared/Photos, or nothing. Kept as a link that the app's sandbox puts in place, see voidapp@.service."""
        try: return "shared/" + str(Path(os.readlink(self.root / n / "see")).relative_to(self.data / "files"))
        except (OSError, ValueError): return ""
    @route("POST", "/apps/{name}/folder")
    def set_folder(self, req, n):
        """{"folder": "shared/Photos"}: the app can read what is in there, and never change it. Empty: nothing."""
        app = self.need(n); want = req.json().get("folder", ""); files = self.data / "files"
        if not isinstance(want, str): raise Error(400, "choose a folder")
        if want:
            parts = safe_path(want).parts; p = files.joinpath(*parts[1:])  # Shared is the files folder itself
            if len(parts) < 2 or parts[0] != "shared": raise Error(400, "choose a folder inside Shared")
            if parts[1].startswith("USB-"): raise Error(400, "a USB drive can be pulled out at any time. Choose a folder on the box itself")
            if any(x.startswith(".voidcloud-") for x in parts) or not p.is_dir() or p.resolve() != files.resolve() / p.relative_to(files): raise Error(404, "that folder is not there")
        with self.lock:
            on = self.asleep(n) or self.box.app_states([n]).get(n, {}).get("state") in ("running", "starting"); (app / "see").unlink(missing_ok=True)
            if want: (app / "see").symlink_to(p)
            self.write_env(n, self.port(n)); on and self.turn_on(n)
        return self.info(req, n)
    def renew(self, n):
        """The newest version of a ready-made app. Data and settings stay. One that was off is off again afterwards."""
        rest = self.asleep(n); off = not rest and self.box.app_states([n])[n]["state"] == "stopped"; self.install(SimpleNamespace(json=lambda: {"name": n}), self.read(self.root / n / "source.json")["library"]); off and self.turn_off(n)
    # --- how it starts ---
    def start_line(self, n): s = self.read(self.root / n / "start.json").get("start"); return s if isinstance(s, str) else ""
    def packages(self, n): p = self.read(self.root / n / "packages.json").get("packages"); return [x for x in p if isinstance(x, str) and PACKAGE.fullmatch(x)] if isinstance(p, list) else []
    @staticmethod
    def good_start(s):
        if not isinstance(s, str) or len(s) > 500 or any(ord(c) < 32 for c in s): raise Error(400, "the start command is one line, such as python3 server.py")
        return s.strip()
    def runs(self, n):
        """What it is, in a few words, and what it needs."""
        code = self.root / n / "code"
        try: return {"kind": launch.plan(str(code), self.start_line(n))[1], "needs": launch.needs(str(code))}
        except (launch.NoPlan, OSError) as e: return {"kind": "", "needs": "", "cant": str(e)}
    def doing(self, n):
        """What it does before it can start, such as getting packages. The app writes this, so it is read with care."""
        try:
            fd = os.open(self.root / n / "data/.voidcloud-doing", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f: return "Getting the packages it needs" if f.read(8) == b"Getting " and time.time() - os.fstat(f.fileno()).st_mtime < 3600 else ""
        except OSError: return ""
    @staticmethod
    def check(values):
        for k, v in values.items():
            if not KEY.fullmatch(k) or k in RESERVED: raise Error(400, f"{k!r} can't be used as a name. Use A-Z, 0-9 and _")
            if not isinstance(v, str) or len(v) > 2000 or any(ord(c) < 32 for c in v): raise Error(400, f"{k} must be one line of text")
        if len(values) > 50: raise Error(400, "too many settings")
        return values
    def fill(self, fields, old, new):
        """New values over the old ones. A password left empty stays as it was."""
        out = self.check({**old, **{k: v for k, v in new.items() if v != "" or not any(f["key"] == k and f["type"] == "password" for f in fields)}})
        for f in fields:
            if f["required"] and not (out.get(f["key"]) or f["default"]): raise Error(400, f"{f['label']} is needed")
        return out
    @staticmethod
    def label(v):
        """The name people see. Anything goes, unlike the short name in addresses."""
        if not isinstance(v, str) or len(v) > 60 or any(ord(c) < 32 for c in v): raise Error(400, "a name is one line, with at most 60 characters")
        return v.strip()
    def free(self, n):
        """n, or n-2 and so on if it is taken."""
        self.folder(n); k, i = n, 2
        while (self.root / k).exists(): end = f"-{i}"; k = n[:32 - len(end)].rstrip("-") + end; i += 1
        return k
    def place(self, n, root, tmp, settings=None, source=None, label="", start=None, see=None):
        """Put new code in an app's folder, keep its data and port, and start it."""
        app = self.folder(n)
        with self.lock:
            port = self.port(n) or next((p for p in PORTS if p not in {self.port(x) for x in self.names()}), None)
            if not port: raise Error(507, "no free ports")
            app.mkdir(exist_ok=True); app.chmod(0o755); (app / "data").mkdir(exist_ok=True); self.box.app_prepare(app)
            if settings is not None: self.private(app / "settings.json", json.dumps(settings))
            if label: self.private(app / "label.txt", label)
            if see and not (app / "see").is_symlink(): (app / "see").symlink_to(see)
            new = not (app / "code").exists(); old = app / "previous"; before = self.start_line(n)
            if not new:  # kept, so a bad update can be taken back
                shutil.rmtree(old, True); old.mkdir(); (app / "code").rename(old / "code")
                for f in ("source.json", "start.json"):
                    if (app / f).exists(): (app / f).rename(old / f)
            root.rename(app / "code")
            if source: self.private(app / "source.json", json.dumps(source))
            else: (app / "source.json").unlink(missing_ok=True)
            if start or (start is None and before): self.private(app / "start.json", json.dumps({"start": start or before}))
            self.rules.pop(n, None); self.reasons.pop(n, None); self.write_env(n, port); self.hold(n); self.turn_on(n)
        if new: self.cloud.note(f"{self.called(n)} was added")

    def single(self, n):
        """The file name if the app is one text file that can be edited in the browser."""
        files = list((self.root / n / "code").iterdir())
        return files[0].name if len(files) == 1 and files[0].is_file() and files[0].suffix in (".py", ".sh", ".js", ".pl", ".html") and files[0].stat().st_size < 200_000 else None

    @route("GET", "/apps")
    def list(self, req, memory=True): names = self.names(); st = self.box.app_states(names); ports = self.box.listening() if names else {}; used = self.box.app_memory() if names and memory else {}; return {"apps": [{**self.describe(n), **self.live(n, st[n], ports), "memory": round(used.get(n, 0), -6)} for n in names if n in st], **({"box": self.box.memory_now()} if memory else {})}
    @route("GET", "/launcher", access="user")
    def launcher(self, req):
        out = [{k: a[k] for k in ("name", "title", "library", "port", "web", "look")} for a in self.list(req, False)["apps"] if a["state"] in ("running", "asleep") and a["web"] and self.may(a["name"], req.user)]; extras = getattr(self.cloud, "module", lambda n: None)("extras")
        return {"apps": out + (extras.launcher(req.user) if extras else [])}
    def live(self, n, st, ports):
        if n in self.getting: return {**st, "state": "starting", "web": False, "doing": f"Getting {TOOLS[self.getting[n]][0]}"}
        if n in self.short and st["state"] != "running": return {**st, "state": "failed", "web": False}
        if self.asleep(n) and st["state"] in ("stopped", "stopping"): return {**st, "state": "asleep", "web": True}
        if st["state"] in ("running", "starting") and (d := self.doing(n)): return {**st, "state": "starting", "web": False, "doing": d}
        return {**st, "web": st["state"] == "running" and (self.port(n) or 0) + INNER in ports}
    def describe(self, n):
        a, src = self.about(self.root / n / "code"), self.read(self.root / n / "source.json"); new = src.get("library") and self.about(self.shelf.at / src["library"])["version"] > src.get("version", 0)
        return {"name": n, "port": self.port(n), "editable": self.single(n), "title": self.shown(n) or a["title"], "about": a["about"], "library": src.get("library", ""), "retired": bool(src.get("library")) and self.shelf.ready and not (self.shelf.at / src["library"]).is_dir(), "reads": a["reads"], "update": bool(new), "look": self.look(n), "sleeps": self.sleeps(n), "who": self.rule(n)["who"], "tell": self.rule(n)["tell"]}
    def look(self, n):
        """Its picture and colour: what someone chose, or what its own voidcloud.json says."""
        return self.pick(self.read(self.root / n / "look.json")) or self.pick(self.read(self.root / n / "code/voidcloud.json"))
    @staticmethod
    def pick(d):
        icon, color = d.get("icon"), d.get("color"); return {**({"icon": icon} if isinstance(icon, str) and re.fullmatch(r"[a-z]{1,20}", icon) else {}), **({"color": color} if type(color) is int and 1 <= color <= 8 else {})}
    def called(self, n):
        """What people know it as."""
        return self.shown(n) or self.about(self.root / n / "code")["title"] or n
    def shown(self, n):
        try: return (self.root / n / "label.txt").read_text()
        except OSError: return ""
    def why(self, n, st):
        """Only when it isn't working. Remembered, because reading messages is slow."""
        if n in self.short: return {"why": self.short[n], "fix": ""}
        if not (st["state"] == "failed" or (st["restarts"] and st["state"] == "starting")): return {}
        key = (st["restarts"], st["exit_code"], st["state"])
        if self.reasons.get(n, (None,))[0] != key: self.reasons[n] = (key, self.reason(self.box.app_logs(n, 60).decode(errors="replace"), st["exit_code"]))
        return self.reasons[n][1]
    @staticmethod
    def reason(log, code):
        why, fix = explain(log, code); out = {"why": why, "fix": fix}
        if fix == "package" and (m := re.search(r'package "([^"]+)"', why)): out["package"] = CALLED.get(m[1], m[1]) if PACKAGE.fullmatch(m[1]) else ""
        return out
    def alerts(self, user):
        if not user.admin: return []  # only admins can do something about it
        out, new = [], []; names = self.names(); st = self.box.app_states(names)
        for n in names:
            if st.get(n, {}).get("state") == "failed" or n in self.short: out.append({"level": "bad", "text": f"{self.called(n)} stopped because of a problem.", "page": "apps/" + n})
            elif self.describe(n)["update"]: new.append(n)
        if new: out.append({"level": "info", "text": f"There is a new version of {self.called(new[0])}." if len(new) == 1 else f"{len(new)} apps have a new version.", "page": "apps/" + new[0] if len(new) == 1 else "apps"})
        return out
    @route("GET", "/apps/{name}")
    def info(self, req, n): self.need(n); st = self.box.app_states([n])[n]; return {**self.describe(n), **self.live(n, st, self.box.listening()), **self.why(n, st), **self.runs(n), "start": self.start_line(n), "packages": self.packages(n), "folder": self.sees(n), "usb": self.usb_ids(n), "wants_usb": self.about(self.root / n / "code")["usb"], "previous": (self.root / n / "previous/code").is_dir()}
    @route("POST", "/apps/{name}/title")
    def retitle(self, req, n): self.private(self.need(n) / "label.txt", self.label(req.json().get("title"))); return self.info(req, n)
    @route("POST", "/apps/{name}/look")
    def set_look(self, req, n):
        """{"icon": "heart", "color": 3}: its picture and one of 8 colours. Leave them out for the normal ones."""
        app, d = self.need(n), req.json(); icon, color = d.get("icon", ""), d.get("color", 0)
        if not isinstance(icon, str) or not re.fullmatch(r"[a-z]{0,20}", icon) or type(color) is not int or not 0 <= color <= 8: raise Error(400, "choose an icon and a color from 1 to 8")
        self.private(app / "look.json", json.dumps({**({"icon": icon} if icon else {}), **({"color": color} if color else {})})); return self.info(req, n)
    @route("GET", "/apps/{name}/usage")
    def usage(self, req, n):
        """Memory now and over the last hours, and the space its code and data take. Counts for at most 4 seconds."""
        app, end, size, whole = self.need(n), time.monotonic() + 4, {}, True
        for part in ("code", "data"):
            size[part], todo = 0, [app / part]
            while todo and whole:
                if time.monotonic() > end: whole = False
                try:
                    with os.scandir(todo.pop()) as it:
                        for e in it:
                            if e.is_dir(follow_symlinks=False): todo.append(e.path)
                            else: size[part] += e.stat(follow_symlinks=False).st_size
                except OSError: pass
        return {"memory": self.box.app_memory().get(n, 0), "past": self.past.get(n, []), **size, "whole": whole}

    # --- the code of your own apps, file by file ---
    TEXT = 400_000
    def mine(self, n):
        app = self.need(n)
        if self.read(app / "source.json").get("library"): raise Error(400, "this is a ready-made app. Its code comes from the store")
        return app / "code"
    def inside(self, n, rel):
        code = self.mine(n).resolve(); p = code / safe_path(rel) if rel.strip("/") else code
        if p == code or not p.resolve().is_relative_to(code) or p.is_symlink(): raise Error(400, "that name can't be used")
        return p
    @route("GET", "/apps/{name}/tree")
    def tree(self, req, n):
        code, out, todo = self.mine(n), [], [""]
        while todo and len(out) < 500:
            rel = todo.pop()
            for p in sorted((code / rel).iterdir()):
                if p.is_symlink() or p.name in ("node_modules", "__pycache__", ".git"): continue
                if p.is_dir(): todo.append(f"{rel}{p.name}/")
                else: out.append({"path": rel + p.name, "size": p.stat().st_size})
        return {"files": sorted(out[:500], key=lambda f: (f["path"].count("/"), f["path"].lower())), "whole": not todo and len(out) <= 500}
    @route("GET", "/apps/{name}/file")
    def one_file(self, req, n):
        p = self.inside(n, req.get("path"))
        if not p.is_file(): raise Error(404, "no such file")
        if p.stat().st_size > self.TEXT: raise Error(415, "this file is too big to edit here")
        try: return {"text": p.read_bytes().decode()}
        except UnicodeDecodeError: raise Error(415, "this is not a text file")
    @route("PUT", "/apps/{name}/file")
    def save_code(self, req, n):
        """Saves one file. restart=1 starts the app again with it."""
        p = self.inside(n, req.get("path"))
        if not req.has_size() or req.size > self.TEXT: raise Error(413, "this file is too big to edit here")
        if p.is_dir(): raise Error(409, "that name is already used")
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".new-") as tmp:
            f = Path(tmp) / "file"
            with open(f, "wb") as o: req.save_to(o); o.flush(); os.fsync(o.fileno())
            code = (self.root / n / "code").resolve(); made = [d for d in p.parents if d != code and d.is_relative_to(code) and not d.exists()]
            p.parent.mkdir(parents=True, exist_ok=True); [d.chmod(0o755) for d in made]; f.chmod(p.stat().st_mode & 0o777 if p.exists() else 0o644); os.replace(f, p)
        self.rules.pop(n, None); self.reasons.pop(n, None)
        if req.get("restart") == "1": self.write_env(n, self.port(n)); self.turn_on(n)
        return self.info(req, n)
    @route("DELETE", "/apps/{name}/file")
    def drop_code(self, req, n):
        p = self.inside(n, req.get("path"))
        if not p.is_file(): raise Error(404, "no such file")
        if len(self.tree(req, n)["files"]) < 2: raise Error(409, "an app needs at least one file")
        p.unlink(); return self.tree(req, n)
    @route("GET", "/apps/{name}/code")
    def code(self, req, n):
        f = self.need(n) and self.single(n)
        if not f: raise Error(400, "only single-file apps can be edited here")
        return (self.root / n / "code" / f).read_bytes()
    @route("PUT", "/apps/{name}")
    def upload(self, req, n):
        self.folder(n); label = self.label(req.get("title"))
        if req.get("new") == "1": n = self.free(n)
        if not req.size: raise Error(400, "empty upload")
        if req.size > MAX_UPLOAD: raise Error(413, f"app uploads are limited to {MAX_UPLOAD >> 20} MB")
        return self.take(req, n, label, req.save_to, req.get("file"), self.good_start(req.get("start")) if "start" in req.query else None)
    def take(self, req, n, label, save, filename="", start=None):
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".new-") as tmp:
            up, staged = Path(tmp) / "upload", Path(tmp) / "code"; staged.mkdir()
            with open(up, "wb") as f: save(f)
            root = unpack(up, staged, filename, self.start_line(n) if start is None and (self.root / n / "code").is_dir() else start or ""); up.unlink()
            for d, _, _ in os.walk(root): os.chmod(d, 0o755)
            self.place(n, root, tmp, label=label, start=start)
        return self.info(req, n)
    @route("POST", "/apps/{name}/fetch")
    def fetch(self, req, n):
        """{"url": "https://github.com/someone/project", "title": "..."}: a new app from the internet."""
        self.folder(n); d = req.json(); start = self.good_start(d.get("start", "")); url, label = str(d.get("url", "")).strip(), self.label(d.get("title", ""))
        if not re.fullmatch(r"https?://[^\s/]+(/\S*)?", url): raise Error(400, "that is not a web address")
        if m := re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?(?:tree/([\w./-]+))?", url): url = f"https://codeload.github.com/{m[1]}/{m[2]}/zip/{m[3] or 'HEAD'}"
        name = url.split("?")[0].rsplit("/", 1)[-1]; one = name if name.endswith((".py", ".sh", ".js", ".pl", ".html")) else ""
        def save(f):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "VoidCloud"}), timeout=30) as r:
                    size = 0
                    while c := r.read(1 << 16):
                        size += len(c); f.write(c)
                        if size > MAX_UPLOAD: raise Error(413, f"apps are limited to {MAX_UPLOAD >> 20} MB")
            except urllib.error.HTTPError as e: raise Error(502, "there is nothing at that address. Is the project public, and is the address right?" if e.code in (401, 403, 404) else f"that website answered with error {e.code}. Try again later")
            except (urllib.error.URLError, http.client.HTTPException, ValueError, OSError) as e: raise Error(502, f"could not download it: {getattr(e, 'reason', e)}. Is the internet working?")
        return self.take(req, self.free(n), label, save, one and ("index.html" if one.endswith(".html") else "main" + one[one.rindex("."):]), start)
    @route("GET", "/apps/{name}/logs")
    def logs(self, req, n):
        self.need(n); lines = req.get("lines", "100")
        if not re.fullmatch(r"[0-9]{1,4}", lines): raise Error(400, "lines must be 0-9999")
        return self.box.app_logs(n, int(lines))
    @route("POST", "/apps/{name}/start")
    @route("POST", "/apps/{name}/restart")
    def run(self, req, n):
        self.need(n)
        self.turn_on(n)
        return self.info(req, n)
    @route("POST", "/apps/{name}/stop")
    def stop(self, req, n):
        self.need(n)
        self.turn_off(n)
        return self.info(req, n)
    @route("POST", "/apps/{name}/sleep")
    def sleep(self, req, n):
        """{"on": true}: may it sleep when nobody uses it? {"now": true}: go to sleep at once."""
        app = self.need(n); d = req.json()
        if d.get("now") is True:
            if not self.port(n) or self.box.app_states([n])[n]["state"] != "running": raise Error(409, "it is not on")
            self.rest(n)
        elif isinstance(d.get("on"), bool):
            self.private(app / "sleep.json", json.dumps({"on": d["on"]}))
            if not d["on"] and self.asleep(n): self.turn_on(n)
        else: raise Error(400, "expected on or now")
        return self.info(req, n)
    @route("POST", "/apps/{name}/startline")
    def set_start(self, req, n):
        """{"start": "python3 server.py"}: how it starts. Empty: VoidCloud finds out by itself."""
        app = self.need(n); s = self.good_start(req.json().get("start", ""))
        try: launch.plan(str(app / "code"), s)
        except launch.NoPlan as e: raise Error(400, str(e))
        with self.lock: self.private(app / "start.json", json.dumps({"start": s})); self.write_env(n, self.port(n)); self.turn_on(n)
        return self.info(req, n)
    @route("POST", "/apps/{name}/packages")
    def set_packages(self, req, n):
        """{"packages": ["flask", "requests==2.32.3"]}: Python packages it gets besides those in its requirements.txt"""
        app = self.need(n); p = req.json().get("packages")
        if not isinstance(p, list) or len(p) > 50 or not all(isinstance(x, str) and PACKAGE.fullmatch(x) for x in p): raise Error(400, "write only names of packages, such as flask or requests==2.32.3")
        with self.lock: self.private(app / "packages.json", json.dumps({"packages": [*dict.fromkeys(p)]})); self.write_env(n, self.port(n)); self.turn_on(n)
        return self.info(req, n)
    @route("POST", "/apps/{name}/undo")
    def undo(self, req, n):
        """Back to the code before the last update. Doing it twice undoes it. Data and settings stay as they are."""
        app = self.need(n)
        with self.lock:
            if not (app / "previous/code").is_dir(): raise Error(409, "there is no version before this one")
            self.swap_back(app); self.rules.pop(n, None); self.reasons.pop(n, None); self.write_env(n, self.port(n)); self.turn_on(n)
        self.cloud.note(f"{self.shown(n) or n} went back to the version before"); return self.info(req, n)

    # --- languages: tools some apps need, from Debian. Installed only when someone presses the button ---
    @route("GET", "/tools")
    def tools(self, req):
        busy = next((t for t in TOOLS if self.box.job_running("tool-" + t)), "")
        return {"busy": busy, "progress": self.box.job_result("updates-progress") if busy else {}, "tools": [{"id": t, "title": a, "about": b, "ready": self.box.has_tool(t), "error": "" if busy == t else self.box.job_result("tool-" + t).get("error", "")} for t, (a, b) in TOOLS.items()]}
    @route("POST", "/tools/{id}")
    def get_tool(self, req, t):
        if t not in TOOLS: raise Error(404, "no such tool")
        if self.tools(req)["busy"] or any(self.box.job_running("updates-" + x) for x in ("check", "install")): raise Error(409, "something else is being installed. Wait until it is done")
        self.box.job("tool-" + t, wait=False); threading.Thread(target=self.fetch_tool, args=(t,), daemon=True).start(); return {"started": t}
    @route("DELETE", "/apps/{name}")
    def delete(self, req, n):
        app = self.need(n)
        with self.lock: title = self.shown(n) or n; self.turn_off(n); self.gate.release(n); self.rules.pop(n, None); had = self.usb_ids(n) or self.about(app / "code")["kvm"]; shutil.rmtree(app); had and self.box.job("usb-" + n); self.plugs.pop(n, None)
        self.cloud.note(f"{title} was deleted")
        return {"deleted": n}

    # --- settings ----------------------------------------------------------
    @route("GET", "/apps/{name}/settings")
    def settings(self, req, n):
        """Passwords are never sent back, only whether one is set."""
        app = self.need(n); have = self.read(app / "settings.json"); fields = self.about(app / "code")["settings"]; keys = {f["key"] for f in fields}
        return {"fields": [{**f, "value": "" if f["type"] == "password" else have.get(f["key"], f["default"]), "set": bool(have.get(f["key"]))} for f in fields], "extra": {k: v for k, v in have.items() if k not in keys}}
    @route("PUT", "/apps/{name}/settings")
    def change_settings(self, req, n):
        """{"values": {declared settings}, "extra": {your own variables}, "clear": [passwords to remove]}. Restarts the app if it was running."""
        app = self.need(n); d = req.json(); fields = self.about(app / "code")["settings"]; keys = {f["key"] for f in fields}; values, extra, clear = d.get("values", {}), d.get("extra", {}), d.get("clear", [])
        if not isinstance(values, dict) or not isinstance(extra, dict) or not isinstance(clear, list) or set(values) - keys or set(extra) & keys: raise Error(400, "those settings don't fit this app")
        with self.lock:
            old = {k: v for k, v in self.read(app / "settings.json").items() if k in keys and k not in clear}
            self.private(app / "settings.json", json.dumps({**self.fill(fields, old, values), **self.check(extra)})); self.write_env(n, self.port(n))
            if self.asleep(n) or self.box.app_states([n])[n]["state"] in ("running", "starting", "failed"): self.turn_on(n)
        return self.info(req, n)
    @route("POST", "/apps/{name}/backup")
    def backup(self, req, n): return self.cloud.link(self.need(n) / "data", req.user, name=n + "-data")

    @route("PUT", "/apps/{name}/restore")
    @route("POST", "/apps/{name}/restore")
    def restore(self, req, n):
        """Puts the data from "Download a copy" back. What it replaces is kept once; ?undo=1 swaps the two again."""
        app = self.need(n); data, old = app / "data", app / "data-before"; undo = req.get("undo") == "1"
        if undo and not old.is_dir(): raise Error(409, "there is nothing to put back")
        if not undo and not 0 < req.size <= MAX_UNPACKED: raise Error(413, "that is too big")
        if not undo and req.size * 2 > shutil.disk_usage(self.root).free - (1 << 30): raise Error(507, "not enough space on the disk")
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".new-") as tmp:
            new = Path(tmp) / "new"; new.mkdir()
            if not undo:
                up = Path(tmp) / "upload"
                with open(up, "wb") as f: req.save_to(f)
                if not zipfile.is_zipfile(up): raise Error(400, "that is not a zip made with Download a copy")
                with zipfile.ZipFile(up) as z: top = {i.filename.split("/")[0] for i in z.infolist()}
                if "NOT COMPLETE.txt" in top: raise Error(400, "that copy is not complete, so it was not used")
                if top != {"data"}: raise Error(400, "that is not a zip made with Download a copy")
                unpack(up, new, "", code=False); up.unlink(); new = new / "data"; new.mkdir(exist_ok=True)
            with self.lock:
                was = self.asleep(n) or self.box.app_states([n])[n]["state"] in ("running", "starting", "failed")
                self.box.app_rest(n)
                try:
                    if undo: new.rmdir(); old.rename(new)
                    else: shutil.rmtree(old, True)
                    keep = data / launch.PACKAGES
                    if keep.is_dir() and not (new / launch.PACKAGES).exists(): keep.rename(new / launch.PACKAGES)
                    data.rename(old); new.rename(data); self.box.app_own(app)
                finally:
                    if was: self.turn_on(n)
        self.cloud.note(f"The data of {self.shown(n) or n} was put back from a copy"); return self.info(req, n)

    # --- ready-made apps ----------------------------------------------------
    @route("GET", "/library")
    def library(self, req):
        """Everything in the store. The first look waits until the apps are there, later ones get what is there and a new copy is fetched meanwhile."""
        self.shelf.fresh(wait=not self.shelf.ready, age=3600 if self.shelf.ready else 20); used = {}
        for n in self.names(): used.setdefault(self.read(self.root / n / "source.json").get("library"), []).append(n)
        return {"apps": [{"id": p.parent.name, **self.about(p.parent), "access": self.read(p).get("access", "people"), "look": self.pick(self.read(p)), "store": self.tell(self.read(p).get("store")), "installed": used.get(p.parent.name, [])} for p in sorted(self.shelf.at.glob("*/voidcloud.json"))], **self.shelf.plan(), "error": "" if self.shelf.ready else self.shelf.error}
    @staticmethod
    def tell(d):
        """What the store says about an app."""
        d = d if isinstance(d, dict) else {}; points = d.get("points")
        return {"web": d.get("web") is True, **{k: d[k][:200] for k in ("by", "needs", "memory") if isinstance(d.get(k), str)}, "points": [p[:200] for p in points if isinstance(p, str)][:12] if isinstance(points, list) else []}
    def usual(self, name):
        """The folder of Shared an app is made for, such as Music. It is made if it isn't there."""
        p = self.data / "files" / name
        if name and "/" not in name and not p.exists() and not p.is_symlink():
            p.mkdir(mode=0o755); self.cloud.module("files").told()
        return p if name and "/" not in name and p.is_dir() and not p.is_symlink() else None
    @route("POST", "/library/{id}/install")
    def install(self, req, i):
        """Install, or update when an app of this kind already has the name. Data and settings are kept. With "new": true it is always a new app."""
        src = self.shelf.at / i
        if not NAME.fullmatch(i) or not (src / "voidcloud.json").is_file(): raise Error(404, "no such app in the library")
        if not self.about(src)["fits"]: raise Error(409, "this app is not made for this kind of computer yet")
        if weak := self.about(src)["weak"]: raise Error(409, weak)
        d = req.json(); n = d.get("name", i); values = d.get("settings", {})
        if not isinstance(n, str) or not isinstance(values, dict): raise Error(400, "expected a name and settings")
        if self.about(src)["one"] and (have := [x for x in self.names() if (x != n or d.get("new") is True) and self.read(self.root / x / "source.json").get("library") == i]): raise Error(409, f"you have this one already: {self.shown(have[0]) or have[0]}")
        if d.get("new") is True: n = self.free(n)
        label = self.label(d.get("title", ""))
        a, app = self.about(src), self.folder(n); there = (app / "code").is_dir()
        if there and self.read(app / "source.json").get("library") != i: raise Error(409, "that name is already used by another app")
        if set(values) - {f["key"] for f in a["settings"]}: raise Error(400, "those settings don't fit this app")
        new = self.fill(a["settings"], self.read(app / "settings.json") if there else {}, values)
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".new-") as tmp:
            code = Path(tmp) / "code"; code.mkdir()
            with self.shelf.lock:  # so that no new copy of the store comes in between
                for f in [*src.iterdir(), *(self.shelf.at / "kit").iterdir(), HERE / "web/ui.js", HERE / "web/icons.js", HERE / "web/style.css", HERE / "web/theme.js"]:  # apps look like the rest of VoidCloud
                    if f.is_file() and not f.name.startswith("."): shutil.copyfile(f, code / f.name); (code / f.name).chmod(0o644)
            code.chmod(0o755); self.place(n, code, tmp, new, {"library": i, "version": a["version"]}, label, see=self.usual(a["reads"]) if not there else None)
        if a["usb"] and not there:  # with just one that fits, there is nothing to ask
            fit = [x["id"] for x in self.usb_list(req)["devices"] if x["kind"] == a["usb"] and not x["app"]]
            if len(fit) == 1: self.give_usb(n, fit)
        if a["kvm"]: self.give_usb(n)
        return self.info(req, n)
