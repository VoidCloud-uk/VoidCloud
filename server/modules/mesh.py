"""Tailscale and NetBird: private networks that work without opening anything on the router. helper.py installs and runs them."""
import re
from core import Error, Module, route

class Mesh(Module):
    title, page = "Private networks", False
    def ex(self, e):
        x = self.cloud.module("extras")
        if e not in ("tailscale", "netbird"): raise Error(404, "not found")
        if not x.is_on(e): raise Error(409, "turn it on first")
        return x
    @route("GET", "/mesh/{id}")
    def show(self, req, e):
        x = self.ex(e); part = x.part(e)
        if e == "tailscale": return {**self.box.job("tailscale-status"), "home": part.get("home") is True}
        log = self.box.unit_log("voidcloud-netbird", 400).decode(errors="replace"); links = list(re.finditer(r"https://[^\s\"'<>]+", log)); login = next((m for m in reversed(links) if re.search(r"device|login|activate|user_code|oauth", m[0], re.I)), None)
        done = max((m.start() for m in re.finditer(r"\bConnected\b|connection succeeded|start to communicate with peer|received offer", log)), default=-1); on = x.states()[e]["state"] == "running"  # talking to other devices is only possible once it is in the network
        state = "login" if login and login.start() > done else "running" if done >= 0 or (on and part.get("address")) else "starting"
        return {"state": state, "login": login[0] if state == "login" else "", "server": part.get("server", ""), "address": part.get("address", ""), "refused": self.refused(log)}
    @staticmethod
    def refused(log):
        """Devices that found this box, but whose encryption never starts. Most often their NetBird is too old for the network's rules: {their version}"""
        said = {m[1]: m[2] for m in re.finditer(r"\[peer: ([^\]]+)\].*received offer, running version ([0-9.]+)", log)}
        failed = [k for k in said if len(re.findall(re.escape(k) + r"\].*handshake timeout", log)) >= 2 and not re.search(re.escape(k) + r"\].*(first wg handshake detected|connection succeeded)", log)]; return sorted({said[k] for k in failed})
    def seen(self, host):
        """Someone who is logged in came through NetBird by this address, so that is the address of this box there. The program itself doesn't say it."""
        x = self.cloud.module("extras")
        if not re.fullmatch(r"100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}", host) or not x.is_on("netbird"): return
        with x.lock:
            if x.part("netbird").get("address") != host: x.part("netbird")["address"] = host; x.save()
    @route("POST", "/mesh/tailscale/login")
    def login(self, req): self.ex("tailscale"); return self.box.job("tailscale-login")
    @route("POST", "/mesh/tailscale/home")
    def home(self, req):
        """{"on": true}: your other devices may reach everything at home through this box, once you allow it at Tailscale."""
        on, x = req.json().get("on"), self.ex("tailscale")
        if not isinstance(on, bool): raise Error(400, "on must be true or false")
        with x.lock: x.part("tailscale").update(home=on, net=self.box.network()[1]); x.save()
        return self.box.job("tailscale-login")
    @route("POST", "/mesh/{id}/leave")
    def leave(self, req, e):
        x = self.ex(e); x.off(req, e)
        with x.lock: x.part(e).pop("address", None); x.save()
        return self.box.job("mesh-forget-" + e)
    @route("PUT", "/mesh/netbird")
    def netbird(self, req):
        """{"server": "https://...", "key": "setup key"}: both optional. The key goes to a file only the system can read, until the next start."""
        d, x = req.json(), self.cloud.module("extras"); server, key = str(d.get("server", "")).strip().rstrip("/"), str(d.get("key", "")).strip()
        if server and not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d{1,5})?", server): raise Error(400, "the server must look like https://netbird.example.com")
        if key and not re.fullmatch(r"[A-Za-z0-9-]{20,80}", key): raise Error(400, "that is not a setup key")
        with x.lock: x.part("netbird").update(server=server, key=key); x.save()
        if x.is_on("netbird"): self.box.job("extra-apply-netbird"); self.used(x)
        return {"ok": True}
    def used(self, x):
        with x.lock: x.part("netbird").pop("key", None); x.save()
