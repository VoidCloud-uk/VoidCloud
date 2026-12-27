"""Opens the ports that apps ask for. An app lists them in its voidcloud.json, and VoidCloud does the rest: the firewall while the app runs,
and for players or friends outside also the router, which it asks again now and then. When the app stops or is deleted, all of it closes."""
import http.client, ipaddress, json, os, re, shutil, stat, threading, time
from xml.etree import ElementTree
from core import Error, Module, route
from door import Door, certificate
from helper import PANEL, port_ok

BAD = (Error, OSError, ValueError, http.client.HTTPException, ElementTree.ParseError); MOST = 8; OWN = f"{PANEL}/tcp"
# Some routers say yes and then pass nothing on. These are other ways to ask for the same: (port outside, seconds until it has to be asked again)
WAYS = [(PANEL, 0), (PANEL, 3600), (28443, 3600), (48443, 3600), (48443, 0)]
def declared(raw):
    """[{"port": 25565, "protocol": "tcp", "name": "The game", "outside": false, true or "ask"}] as (good ones, what is wrong with the others)."""
    good, wrong = {}, []
    for p in raw[:MOST] if isinstance(raw, list) else ():
        if not isinstance(p, dict): continue
        port, kind, out = p.get("port"), p.get("protocol", "tcp"), p.get("outside", False)
        if not isinstance(kind, str) or not port_ok(port, kind): wrong.append(f"port {str(port)[:20]} can't be used by an app. Choose one from 1024 to 65535 that VoidCloud doesn't use itself"); continue
        good[f"{port}/{kind}"] = {"port": port, "kind": kind, "name": p["name"][:60] if isinstance(p.get("name"), str) else "", "outside": out if out in (True, "ask") else False}
    return good, wrong

class Ports(Module):
    title, page, BIND = "Ports", False, PANEL
    over = False
    LOOK, RENEW, RETRY = 5, 900, 120  # seconds. Routers forget open ports when they restart
    def start(self):
        self.file, self.lock = self.data / "private/ports.json", threading.Lock(); self.address, self.failed, self.done, self.next, self.asked, self.gone = "", {}, set(), 0, set(), {}
        try: d = json.loads(self.file.read_text()); self.open, self.mapped = {f"{p['port']}/{p['kind']}": p for p in d["open"]}, set(d["router"])
        except (OSError, ValueError, KeyError, TypeError): self.open, self.mapped = {}, set()
        self.testing, self.todo = threading.Lock(), False; self.door, self.trouble, self.mark, self.again = None, "", "", 0
        try: d = json.loads((self.data / "private/panel.json").read_text()); self.panel = d["on"] is True; self.how = next((w for w in WAYS if list(w) == d.get("how")), WAYS[0])
        except (OSError, ValueError, KeyError, TypeError): self.panel, self.how = False, WAYS[0]
        old = self.data / "private/outside.json"
        if old.exists(): self.mapped.add("25565/tcp"); old.unlink()  # 2.15.1 opened this one at the router, so it has to be closed again if nobody wants it
        threading.Thread(target=self.watch, daemon=True).start()
    @property
    def apps(self): return self.cloud.module("apps")
    def of(self, n):
        """What an app asks for. A ready-made one from before there were such lists gets the list of its new version, for the home network only."""
        a = self.apps; d = a.read(a.root / n / "code/voidcloud.json"); lib = a.read(a.root / n / "source.json").get("library")
        if "ports" in d or not lib: return declared(d.get("ports"))
        good, _ = declared(a.read(a.shelf.at / str(lib) / "voidcloud.json").get("ports")); return {k: {**p, "outside": False} for k, p in good.items()}, []
    def allowed(self, n, key):
        """May this one be opened to the internet? For ready-made apps yes, for others once an admin has said so."""
        a = self.apps; said = a.read(a.root / n / "ports.json").get(key); return said if isinstance(said, bool) else bool(a.read(a.root / n / "source.json").get("library"))
    @staticmethod
    def wishes(p):
        """The ports the app itself wants open to the internet right now. It could write anything here, so links and pipes are not followed."""
        try:
            with open(os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f: d = json.loads(f.read(2000)) if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else {}
            return {x for x in d["outside"] if isinstance(x, str)}
        except (OSError, ValueError, RecursionError, KeyError, TypeError): return set()
    def plan(self):
        """{"25565/tcp": what to open}. The first app that has a port keeps it. VoidCloud's own way in has no app name."""
        a = self.apps; out = {OWN: {"port": PANEL, "kind": "tcp", "app": "", "out": True}} if self.door else {}; self.taken = {}; names = a.names(); states = self.box.app_states(names) if names else {}
        for n in sorted(names, key=lambda n: (not any(p.get("app") == n for p in self.open.values()), n)):
            good, _ = self.of(n)
            if not good or states.get(n, {}).get("state") not in ("running", "starting"): continue
            wish = self.wishes(a.root / n / "data/ports.json")
            for k, p in good.items():
                if k in out: self.taken[n, k] = out[k]["app"]; continue
                out[k] = {"port": p["port"], "kind": p["kind"], "app": n, "out": self.allowed(n, k) and (p["outside"] is True or p["outside"] == "ask" and k in wish)}
        return out
    def look(self):
        with self.lock:
            self.tend(); want = self.plan(); now = time.monotonic(); names = set(self.apps.names())
            for k, p in self.open.items():  # an app that is only starting again keeps its ports for a moment
                if k in want or p.get("app") not in names: self.gone.pop(k, None)
                elif now - self.gone.setdefault(k, now) < 2 * self.LOOK: want[k] = p
            if want != self.open:
                for k in want.keys() | self.open.keys():
                    was, will = self.open.get(k, {}).get("out", False), want.get(k, {}).get("out", False)
                    if was != will: self.cloud.note(f"Port {k} is {'open' if will else 'closed'} to the internet{' for ' + (want[k]['app'] or 'VoidCloud itself') if will else ' again'}")
                self.open, self.todo = want, True; self.save()
            if self.todo: self.box.job("ports"); self.todo = False  # if that fails, it is tried again
            out = {k for k, p in want.items() if p["out"]}
            if out != self.asked: self.next = 0
            self.asked = out
            if (out or self.mapped) and now >= self.next: self.ask_router(out); self.next = now + (self.RETRY if self.failed or self.mapped - out else self.RENEW)
            if not out: self.failed, self.done = {}, set()
    def save(self):
        self.file.parent.mkdir(mode=0o700, exist_ok=True); tmp = self.file.with_suffix(".new"); tmp.write_text(json.dumps({"open": list(self.open.values()), "router": sorted(self.mapped), "panel": OWN in self.open})); os.replace(tmp, self.file)
    def ask_router(self, out):
        """Doing it again does no harm. A port that already leads to another device is left alone."""
        failed, done = {}, set(); split = lambda k: (int(k.split("/")[0]), k.split("/")[1].upper()); at = {(f"{self.how[0]}/tcp" if k == OWN else k): k for k in out}  # port outside: what it is for
        try: me = self.box.network()[0]; r = self.box.router(); self.address = r.address()
        except BAD as e: self.failed, self.done = {k: str(e) or "the router did not answer" for k in out}, set(); return
        for x in sorted(at.keys() | self.mapped):
            k = at.get(x)
            try:
                there = r.leads_to(*split(x))
                if not k:
                    if there == me: r.close(*split(x))
                    self.mapped.discard(x)
                elif there and there != me: failed[k] = f"your router already sends this to another device, {there}"
                elif not self.shared():
                    r.open(split(x)[0], me, f"VoidCloud {self.open[k]['app']}".strip(), split(x)[1], **({"inside": PANEL, "lease": self.how[1]} if k == OWN and self.how != WAYS[0] else {})); self.mapped.add(x); done.add(k)
            except BAD as e:
                if k: failed[k] = str(e) or "the router did not answer"
        self.failed, self.done = failed, done; self.save()
    def shared(self):
        """Some providers give many homes one address. Then nobody can get in from outside."""
        try: return not ipaddress.ip_address(self.address).is_global
        except ValueError: return True
    def name(self): n = self.cloud.module("extras").part("vpn").get("address", ""); return n if re.search("[a-z]", n) else self.address
    # --- VoidCloud's own page, see door.py ---
    def tend(self):
        """Opens or shuts the door itself. The firewall and the router follow."""
        if self.door and not self.panel: self.door.stop(); self.door = None
        if self.panel and not self.door and time.monotonic() >= self.again:
            try:
                if not shutil.which("openssl"): self.box.job("tool-openssl")
                pem, self.mark = certificate(self.file.parent); self.door = Door((getattr(self.box, "door", "0.0.0.0"), self.BIND), self.cloud, pem); self.trouble = ""
            except (Error, OSError, ValueError) as e: self.trouble, self.again = str(e), time.monotonic() + self.RETRY
    def closing(self):
        with self.lock:
            self.panel, self.over = False, True
            if self.door: self.door.stop(); self.door = None
    @route("POST", "/ports/test")
    def test(self, req):
        """{"key": "8443/tcp"}: can the internet get in? And if not, where does it stop?"""
        k = req.json().get("key"); p = self.open.get(k) if isinstance(k, str) else None
        if not p or not p["out"] or p["kind"] != "tcp": raise Error(409, "that port is not open to the internet")
        if not self.testing.acquire(blocking=False): raise Error(409, "a test is running already")
        try:
            r = self.box.knock(p["port"], self.how[0] if k == OWN else p["port"])
            if k == OWN and r["reachable"] is False and not r.get("far") and self.other_ways(): r["reachable"] = True
        finally: self.testing.release()
        me = self.box.network()[0]; ok = r["reachable"] is True
        if ok: say = "It works. The internet can get in."
        elif r.get("error"): say = "The box could not listen: " + r["error"]
        elif r["reachable"] is None and not r.get("came"): say = "Nobody could try it from outside just now. Try again in a minute."
        elif not r.get("came"): say = f"Your router says yes but passes nothing on, whichever way it is asked. Add it by hand on your router's page: port {p['port']}, TCP, to {me}."
        elif r.get("refused"): say = "It reaches the box, but nothing answers there."
        elif not r.get("answered"): say = "It reaches the box, but the box's firewall stops it."
        elif not r.get("joined"): say = "It reaches the box, but the answer gets lost on the way back through your router."
        else: say = "It reaches the box and gets an answer."
        print("test from outside:", k, json.dumps(r), flush=True); return {"works": ok, "text": say, "seen": r}
    def keep(self): tmp = self.data / "private/panel.new"; tmp.write_text(json.dumps({"on": self.panel, "how": self.how})); os.replace(tmp, self.data / "private/panel.json")
    def other_ways(self):
        """Goes through the other ways to ask the router, and stays with the first that really lets the internet in."""
        first = self.how
        for w in [w for w in WAYS if w != first] + [first]:
            with self.lock:
                try: r = self.box.router(); r.leads_to(self.how[0], "TCP") == self.box.network()[0] and r.close(self.how[0], "TCP")
                except BAD: pass
                self.how = w; self.keep(); self.ask_router(self.asked); bad = self.failed.get(OWN)
            if w == first: return False
            got = None if bad else self.box.outside(w[0]); print("another way:", w, bad or got, flush=True)
            if got: return True
    @route("GET", "/panel")
    def way(self, req):
        there = OWN in self.done; at = self.name(); return {"on": self.panel, "url": f"https://{at}:{self.how[0]}" if there and at else "", "home": f"https://{self.box.network()[0]}:{PANEL}" if self.door else "", "shared": bool(self.address) and self.shared(), "error": self.trouble or self.failed.get(OWN, ""), "port": PANEL, "mark": self.mark, "outside": req.outside}
    @route("POST", "/panel")
    def turn(self, req):
        """{"on": true}: may VoidCloud itself be opened from the internet?"""
        on = req.json().get("on")
        if not isinstance(on, bool): raise Error(400, "on must be true or false")
        if on and not self.accounts.users: raise Error(409, "make an account first")
        self.panel, self.again = on, 0; self.keep()
        if not on and req.outside: threading.Timer(1, self.look).start()  # it can't wait for its own visitor to leave
        else: self.look()
        return self.way(req)
    def tell(self, n):
        """For the app itself, see introduce() in apps.py. A name kept for the VPN is easier to share than numbers."""
        good, _ = self.of(n)
        if not good: return None
        return {"address": self.name(), "shared": bool(self.address) and self.shared(), "ports": {k: self.one(n, k) for k in good}}
    def one(self, n, k):
        p = self.open.get(k, {}); mine = p.get("app") == n
        return {"home": mine, "outside": mine and k in self.done, "wanted": mine and p.get("out", False), "allowed": self.allowed(n, k), "error": self.failed.get(k, "") if mine else ""}
    def show(self, n):
        """For the page of the app."""
        good, wrong = self.of(n); taken = getattr(self, "taken", {})
        return {"wrong": wrong, "me": self.box.network()[0] if good else "", "address": self.address, "shared": bool(self.address) and self.shared(), "list": [{"key": k, **p, "state": {**self.one(n, k), "taken": taken.get((n, k), "")}} for k, p in good.items()]}
    @route("GET", "/apps/{name}/ports")
    def get(self, req, n): self.apps.need(n); return self.show(n)
    @route("POST", "/apps/{name}/ports")
    def allow(self, req, n):
        """{"key": "25565/tcp", "outside": true}: may the internet use this port of the app?"""
        a = self.apps; app = a.need(n); d = req.json()
        if d.get("key") not in self.of(n)[0] or not isinstance(d.get("outside"), bool): raise Error(400, "the app doesn't ask for that port")
        a.private(app / "ports.json", json.dumps({**a.read(app / "ports.json"), d["key"]: d["outside"]})); self.look(); return self.show(n)
    def watch(self):
        while not self.over:
            time.sleep(self.LOOK)
            try: self.look()
            except Exception as e: print("ports:", repr(e), flush=True)
