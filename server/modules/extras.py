"""Bigger programs from Debian: the network drive, torrents and TV streaming. helper.py installs and starts them."""
import base64, hashlib, json, os, re, secrets, shutil, struct, threading, time
import curve
import store
from core import Error, Module, route
from gate import ENTER, Door

EXTRAS = {"netdrive": ("Network drive", "Your files as a normal drive on any computer."), "torrents": ("Torrents", "Download torrents to your own drive."), "tv": ("TV streaming", "Your films, music and photos on the TV."), "vpn": ("VPN", "Reach your home from anywhere."), "tailscale": ("Tailscale", "Reach the box without touching your router."), "netbird": ("NetBird", "Like Tailscale, but open source."), "adblock": ("Ad blocker", "Fewer ads on every device at home.")}


def md4(data):
    """Windows still identifies passwords with MD4, which newer Python builds leave out."""
    rot = lambda x, n: ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF; h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476]; msg = data + b"\x80" + bytes((55 - len(data)) % 64) + struct.pack("<Q", 8 * len(data))
    rounds = ((lambda x, y, z: (x & y) | (~x & z), 0, range(16), (3, 7, 11, 19)), (lambda x, y, z: (x & y) | (x & z) | (y & z), 0x5A827999, (0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15), (3, 5, 9, 13)), (lambda x, y, z: x ^ y ^ z, 0x6ED9EBA1, (0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15), (3, 9, 11, 15)))
    for i in range(0, len(msg), 64):
        X = struct.unpack("<16I", msg[i:i + 64]); a, b, c, d = h
        for f, k, order, turn in rounds:
            for n, j in enumerate(order): a, b, c, d = d, rot((a + (f(b, c, d) & 0xFFFFFFFF) + X[j] + k) & 0xFFFFFFFF, turn[n % 4]), b, c
        h = [(x + y) & 0xFFFFFFFF for x, y in zip(h, (a, b, c, d))]
    return struct.pack("<4I", *h)
def nt_hash(password): return md4(password.encode("utf-16-le")).hex().upper()
def torrent_hash(password): salt = secrets.token_hex(4); return "{" + hashlib.sha1((password + salt).encode()).hexdigest() + salt


SETTINGS = 2  # raise this when helper.smb_conf changes, so boxes that already have the drive get it

class TorrentDoor(Door):
    """Transmission has a password of its own that nobody needs to know: VoidCloud fills it in for people who are logged in."""
    link = "apps/+torrents/open"
    def __init__(self, extras): super().__init__(9091); self.extras = extras
    def may(self, user, path): return self.extras.torrents_for(user)
    def tell(self, user): return [("Authorization", "Basic " + base64.b64encode(f"voidcloud:{self.extras.part('torrents').get('secret', '')}".encode()).decode()), ("X-VoidCloud-User", ""), ("X-VoidCloud-Admin", "")]
    def going(self): return self.extras.is_on("torrents")

class Extras(Module):
    title, page = "Extras", False
    def start(self):
        self.file, self.lock = self.data / "private" / "extras.json", threading.RLock(); self.applying = threading.Lock(); self.accounts.listeners.append(self.heard); self.saved = store.load(self.file, {})
        if self.part("torrents").get("on"): threading.Thread(target=self.torrent_door, daemon=True).start()
        if self.part("netdrive").get("on") and self.saved.get("settings") != SETTINGS: threading.Thread(target=self.renew, daemon=True).start()
    def renew(self):
        """An update brought new settings for the network drive."""
        try: self.apply()
        except Exception as e: return print("the network drive keeps its old settings:", e, flush=True)
        with self.lock: self.saved["settings"] = SETTINGS; self.save()
    def save(self): store.save(self.file, self.saved)
    def part(self, e): return self.saved.setdefault(e, {})
    def known(self, e):
        if e not in EXTRAS: raise Error(404, "not found")
        return e
    def states(self):
        """What each one is doing, from one question to systemd."""
        u = self.box.units([x for e in EXTRAS for x in (f"voidcloud-{e}", f"voidcloud-helper@extra-on-{e}")]); out = {}
        for e in EXTRAS:
            s = u[f"voidcloud-{e}"]; busy = u[f"voidcloud-helper@extra-on-{e}"]["state"] == "starting"; error = "" if busy or s["enabled"] else self.box.job_result("extra-on-" + e).get("error", "")
            out[e] = {"state": "installing" if busy else s["state"] if s["enabled"] else "off", "error": error if self.part(e).get("on") else ""}
        return out
    def is_on(self, e): return self.states()[e]["state"] not in ("off", "installing")
    def alerts(self, user): return [{"level": "bad", "text": f"{EXTRAS[e][0]} has stopped working.", "page": "apps/+extra/" + e} for e, s in self.states().items() if user.admin and self.part(e).get("on") and (s["state"] == "failed" or s["error"])]
    def kept(self):
        f = self.data.resolve() / "files"; out = {}
        if self.part("torrents").get("on"): out[f / "Downloads"] = "Torrents uses the Downloads folder. Turn Torrents off first"
        if self.part("tv").get("on"): out[f / "Media"] = "TV streaming uses the Media folder. Turn it off first"
        return out

    @route("GET", "/extras")
    def list(self, req):
        st = self.states(); busy = any(s["state"] == "installing" for s in st.values())
        return {"extras": [{"id": e, "title": t, "about": a, **st[e]} for e, (t, a) in EXTRAS.items()], "progress": self.box.job_result("updates-progress") if busy else {}, "tv_all": self.part("tv").get("all") is True, "torrents_all": self.part("torrents").get("all") is True, "drive_people": sorted(n for n, p in self.part("netdrive").get("people", {}).items() if "nt" in p)}
    @route("POST", "/extras/{id}/on")
    def on(self, req, e):
        self.known(e); d = req.json()
        if any(s["state"] == "installing" for s in self.states().values()) or any(self.box.job_running("updates-" + x) for x in ("check", "install")): raise Error(409, "something else is being installed. Wait until it is done")
        if e == "netdrive" and d.get("password") and req.user.name: self.accounts.verify(req.user.name, str(d["password"]), req.ip); self.take(req.user.name, d["password"])
        with self.lock:
            if e == "torrents": self.torrent_secret()
            if e == "vpn" and not self.part(e).get("private"): self.part(e).update(private=curve.private(), devices=[])
            self.part(e)["on"] = True; self.save()
        if e == "torrents": self.open_door()
        self.box.job("extra-on-" + e, wait=False); self.cloud.note(f"{EXTRAS[e][0]} was turned on"); return {"started": True}
    @route("POST", "/extras/{id}/off")
    def off(self, req, e):
        self.known(e)
        if self.states()[e]["state"] == "installing": raise Error(409, "wait until it is installed")
        if e == "torrents": self.cloud.module("apps").gate.release("+torrents")
        self.box.job("extra-off-" + e); self.cloud.note(f"{EXTRAS[e][0]} was turned off")
        if e == "vpn" and self.part(e).get("open") and (v := self.cloud.module("vpn")): threading.Thread(target=v.ask_router, args=(False,), daemon=True).start()  # turning it on again opens it again
        with self.lock:
            self.part(e)["on"] = False
            if e == "netdrive": self.part(e)["people"] = {n: p for n, p in self.part(e).get("people", {}).items() if p.get("off")}  # no copies while it is off
            self.save()
        return {"ok": True}
    @route("GET", "/extras/{id}/logs")
    def logs(self, req, e): self.known(e); return (self.box.job_log("extra-on-" + e) + "\n").encode() + self.box.unit_log("voidcloud-" + e)

    @route("POST", "/extras/tv/all")
    def tv_all(self, req):
        """{"all": true}: TVs may see everything playable in Shared, not only the Media and Downloads folders."""
        want = req.json().get("all")
        if not isinstance(want, bool): raise Error(400, "all must be true or false")
        with self.lock: self.part("tv")["all"] = want; self.save()
        if self.is_on("tv"): self.box.job("extra-apply-tv")
        return {"ok": True}

    def torrent_secret(self):
        """Its password. Made here, and typed in by nobody. True if it is new."""
        t = self.part("torrents")
        if t.get("secret"): return False
        t["secret"] = secrets.token_urlsafe(24); t.update(user="voidcloud", hash=torrent_hash(t["secret"])); return True
    def open_door(self):
        try: self.cloud.module("apps").gate.hold("+torrents", TorrentDoor(self))
        except OSError as e: print("could not open the door of Torrents:", e, flush=True)
    def torrent_door(self):
        """Before 2.10 Transmission listened on this address itself, with a password someone chose."""
        end = time.monotonic() + 60
        while not hasattr(getattr(self, "cloud", None), "web_state") and time.monotonic() < end: time.sleep(.2)
        if self.cloud.broken: return  # this version is about to be taken back
        with self.lock:
            new = self.torrent_secret()
            if new: self.save()
        try:
            if new: self.box.job("extra-apply-torrents")
        except Exception as e: print("Torrents keeps its old settings:", e, flush=True)
        self.open_door()
    def torrents_for(self, user): return bool(user) and (user.admin or self.part("torrents").get("all") is True)
    def launcher(self, user):
        """Torrents stands between the other apps."""
        return [{"name": "+torrents", "title": "Torrents", "library": "torrents", "port": 9091, "web": True}] if self.part("torrents").get("on") and self.torrents_for(user) and self.states()["torrents"]["state"] == "running" else []
    def enter(self, req):
        if not self.torrents_for(req.user): raise Error(403, "this app is not for you. An admin can let you in")
        apps = self.cloud.module("apps"); return {"name": "+torrents", "title": "Torrents", "library": "torrents", "port": 9091, "state": self.states()["torrents"]["state"], "home": "/transmission/web/", "path": f"{ENTER}?ticket={apps.passes.ticket(req.user)}&to=/transmission/web/"}
    @route("POST", "/extras/torrents/all")
    def torrents_all(self, req):
        """{"all": true}: everyone with an account may use Torrents, not only admins."""
        want = req.json().get("all")
        if not isinstance(want, bool): raise Error(400, "all must be true or false")
        with self.lock: self.part("torrents")["all"] = want; self.save()
        return {"ok": True}

    # --- the network drive uses everyone's VoidCloud name and password -------
    # Windows needs its own scrambled copy, and it can only be made when the password is typed. So it is made at
    # login, when an account is added and when a password changes, and only while the drive is on.
    def heard(self, name, password):
        d = self.part("netdrive"); old = d.get("people", {}).get(name, {})
        if d.get("on") and not old.get("off") and self.take(name, password): threading.Thread(target=self.apply, daemon=True).start()
    def take(self, name, password):
        """Keep the copy. True if it is a new one."""
        with self.lock:
            new = {"nt": nt_hash(password), "same": True, "created": self.accounts.users[name]["created"]}; people = self.part("netdrive").setdefault("people", {})
            if people.get(name) == new: return False
            people[name] = new; self.save(); return True
    @route("GET", "/netdrive", access="user")
    def drive(self, req): p = self.part("netdrive").get("people", {}).get(req.user.name, {}); return {"on": bool(self.part("netdrive").get("on")), "ready": p.get("same") is True, "off": p.get("off") is True, "timemachine": req.user.name in self.part("netdrive").get("tm", []), "backup": bool(req.user.name) and (self.data / "timemachine" / req.user.name).is_dir()}
    @route("POST", "/netdrive/timemachine", access="user")
    def timemachine(self, req):
        """{"on": true}: a place for this person's Mac to back up to."""
        want, n, d = req.json().get("on"), req.user.name, self.part("netdrive")
        if not isinstance(want, bool): raise Error(400, "on must be true or false")
        if want and not (d.get("on") and "nt" in d.get("people", {}).get(n, {})): raise Error(409, "turn the network drive on for yourself first")
        with self.lock: d["tm"] = sorted({*d.get("tm", []), n} if want else {*d.get("tm", [])} - {n}); self.save()
        self.apply(); return {"ok": True}
    @route("DELETE", "/netdrive/timemachine", access="user")
    def timemachine_erase(self, req):
        n = req.user.name
        if not n or n in self.part("netdrive").get("tm", []): raise Error(409, "turn it off first")
        self.erase(self.data / "timemachine" / n); return {"ok": True}
    def erase(self, d):
        """These hold thousands of files, so only the renaming happens at once."""
        if not d.is_dir() or d.is_symlink(): return
        gone = d.with_name(".gone-" + secrets.token_hex(6)); d.rename(gone); threading.Thread(target=shutil.rmtree, args=(gone, True), daemon=True).start()
    def announced(self):
        """For mdns.py: what the box offers right now."""
        out = [("_http._tcp", "VoidCloud", 80, ["path=/"])]; d = self.part("netdrive")
        if d.get("on"):
            tm = [n for n in d.get("tm", []) if "nt" in d.get("people", {}).get(n, {})]; out += [("_smb._tcp", "VoidCloud", 445, []), ("_device-info._tcp", "VoidCloud", 0, ["model=MacSamba"])]
            if tm: out.append(("_adisk._tcp", "VoidCloud", 9, ["sys=waMa=0,adVF=0x100", *(f"dk{i}=adVN=TimeMachine-{n},adVF=0x82" for i, n in enumerate(tm))]))
        return out
    @route("POST", "/netdrive/access", access="user")
    def drive_start(self, req):
        """Give yourself access, with the password you log in with."""
        n, p = req.user.name, str(req.json().get("password", ""))
        if not n: raise Error(409, "create an account first")
        if not self.part("netdrive").get("on"): raise Error(409, "the network drive is off")
        self.accounts.verify(n, p, req.ip); self.take(n, p); self.apply(); return {"ok": True}
    @route("DELETE", "/netdrive/access", access="user")
    def drive_stop(self, req):
        if not req.user.name: raise Error(409, "create an account first")
        with self.lock: self.part("netdrive").setdefault("people", {})[req.user.name] = {"off": True, "created": self.accounts.users[req.user.name]["created"]}; self.save()
        self.apply(); return {"ok": True}
    def apply(self):
        with self.applying:  # one after another, so the last change always gets there
            if self.part("netdrive").get("on") and self.is_on("netdrive"): self.box.job("extra-apply-netdrive")
    def people_changed(self):
        old = self.data / "timemachine"
        for d in old.iterdir() if old.is_dir() else ():  # nobody else may ever get these
            if d.name not in self.accounts.users: self.erase(d)
        with self.lock:
            if self.part("netdrive").get("tm"): self.part("netdrive")["tm"] = [n for n in self.part("netdrive")["tm"] if n in self.accounts.users]; self.save()
        with self.lock:
            people = self.part("netdrive").get("people", {}); gone = [n for n, p in people.items() if self.accounts.users.get(n, {}).get("created") != p.get("created")]
            for n in gone: del people[n]
            if gone: self.save()
        if gone: self.apply()
