"""The ad blocker's settings and numbers. blocker.py does the work, extras.py turns it on."""
import ipaddress, json, re, time
from core import Error, Module, route

LEVELS, ALSO, SERVERS = ("off", "normal", "strong"), ("adult", "gambling"), ("cloudflare", "quad9", "router")
NAME = re.compile(r"(?=.{1,253}$)([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z0-9-]{2,63}")
class Adblock(Module):
    title, page = "Ad blocker", False
    @property
    def extras(self): return self.cloud.module("extras")
    def settings(self): p = self.extras.part("adblock"); return {"level": p.get("level", "normal"), "also": p.get("also", []), "server": p.get("server", "cloudflare"), "allow": p.get("allow", []), "deny": p.get("deny", []), "names": p.get("names", {})}
    def store(self, **new):
        with self.extras.lock: self.extras.part("adblock").update(new); self.extras.save()
        if self.extras.is_on("adblock"): self.box.job("extra-apply-adblock")
    @route("GET", "/adblock")
    def show(self, req): return {"settings": self.settings(), "box": self.box.network()[0], "router": self.box.network()[2], "numbers": self.box.adblock_numbers()}
    @route("PUT", "/adblock")
    def change(self, req):
        """Any of the settings. Those left out stay as they are."""
        d = req.json(); new = {}
        if set(d) - set(self.settings()): raise Error(400, "there is no such setting")
        def names(v, most=500):
            if not isinstance(v, list) or len(v) > most: raise Error(400, "expected a list of names")
            out = [re.sub(r"^(https?://)?(\*\.)?|/.*$", "", str(x).strip().lower()) for x in v]
            if bad := next((x for x in out if not NAME.fullmatch(x)), None): raise Error(400, f"{bad!r} is not a website's name")
            return sorted(set(out))
        for k, v in d.items():
            if k == "level" and v in LEVELS or k == "server" and v in SERVERS: new[k] = v
            elif k == "also" and isinstance(v, list) and set(map(str, v)) <= set(ALSO): new[k] = sorted(set(v))
            elif k in ("allow", "deny"): new[k] = names(v)
            elif k == "names" and isinstance(v, dict):
                names(list(v))
                try: new[k] = {n.lower(): str(ipaddress.IPv4Address(ip)) for n, ip in v.items()}
                except ValueError: raise Error(400, "use an address like 192.168.1.20")
            else: raise Error(400, f"that doesn't work for {k}")
        self.store(**new); return self.show(req)
    @route("POST", "/adblock/pause")
    def pause(self, req):
        """{"minutes": 10}. 0 starts blocking again."""
        m = req.json().get("minutes")
        if isinstance(m, bool) or not isinstance(m, int) or not 0 <= m <= 1440: raise Error(400, "minutes must be 0 to 1440")
        self.store(paused=int(time.time()) + m * 60 if m else 0); return {"ok": True}
