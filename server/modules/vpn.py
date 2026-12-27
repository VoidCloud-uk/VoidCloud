"""The home VPN: reach the box and everything at home from anywhere, through WireGuard. extras.py turns it on, helper.py writes its settings."""
import http.client, ipaddress, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request
from xml.etree import ElementTree
import curve, upnp
from core import Error, Module, route

PORT, NET = 51820, "10.77.0."
HOST = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
def reachable(ip):
    """Can the internet get to this address? Some providers share one between many homes."""
    try: return ipaddress.ip_address(ip).is_global
    except ValueError: return False

class Vpn(Module):
    title, page = "VPN", False
    def start(self): self.router = {"error": "", "outside": ""}; self.doing = threading.Lock(); self.next = 0; self.duck_said = ""; threading.Thread(target=self.watch, daemon=True).start()
    @property
    def extras(self): return self.cloud.module("extras")
    @property
    def part(self): return self.extras.part("vpn")
    def change(self, **new):
        with self.extras.lock: self.part.update(new); self.extras.save()
    def apply(self):
        if self.extras.is_on("vpn"): self.box.job("extra-apply-vpn")
    def alerts(self, user):
        p = self.part
        if p.get("on") and p.get("devices") and p.get("address") and self.router["outside"] and reachable(self.router["outside"]) and not HOST.fullmatch(p["address"]) and self.router["outside"] != p["address"]: return [{"level": "bad", "text": "Your home's internet address changed, so your VPN devices can't find it.", "page": "apps/+extra/vpn"}]
        return []

    # --- the router: opens the one port the VPN needs, and knows the address the internet sees ---
    def ask_router(self, opening):
        """Only one at a time. What went wrong is shown on the page."""
        with self.doing:
            me, _, gateway = self.box.network(); r = upnp.Router(gateway); new = {"error": "", "outside": self.router["outside"]}
            try:
                new["outside"] = r.address()
                if opening is True: r.open(PORT, me, "VoidCloud VPN")
                if opening is False: r.close(PORT)
            except (OSError, ValueError, http.client.HTTPException, ElementTree.ParseError) as e: new["error"] = str(e) or "the router did not answer"
            self.router = new; return not new["error"]
    def watch(self):
        while True:
            time.sleep(20)
            try:
                if self.part.get("on") and self.part.get("devices") is not None and time.monotonic() > self.next: self.next = time.monotonic() + 900; self.keep_up()
            except Exception as e: print("vpn:", repr(e), flush=True)
    def keep_up(self):
        """Routers forget open ports when they restart, and most homes get a new address now and then."""
        if self.part.get("open"): self.ask_router(True)
        if self.part.get("duck"): self.tell_duck()
    def tell_duck(self):
        d = self.part["duck"]
        try:
            with urllib.request.urlopen(urllib.request.Request("https://www.duckdns.org/update?" + urllib.parse.urlencode({"domains": d["name"], "token": d["token"], "ip": ""}), headers={"User-Agent": "VoidCloud"}), timeout=20) as r: ok = r.read(50).startswith(b"OK")
            self.duck_said = "" if ok else "DuckDNS did not accept the name or token"
        except (OSError, http.client.HTTPException): self.duck_said = "DuckDNS did not answer"
        return not self.duck_said

    @route("GET", "/vpn")
    def show(self, req):
        p = self.part; me, lan, gateway = self.box.network(); out = self.router["outside"]
        return {"address": p.get("address", ""), "port": PORT, "box": NET + "1", "me": me, "router": {"ip": gateway, "open": bool(p.get("open")), "error": self.router["error"], "outside": out, "shared": bool(out) and not reachable(out)}, "duck": p.get("duck", {}).get("name", ""), "duck_error": self.duck_said, "devices": [{k: d[k] for k in ("id", "name", "ip", "created", "all")} for d in p.get("devices", [])]}
    @route("GET", "/vpn/seen")
    def seen(self, req):
        """{device: [last contact, bytes received, bytes sent]}. Asks WireGuard, which takes about a second."""
        if not self.extras.is_on("vpn"): return {"seen": {}}
        r = self.box.job("vpn-status"); by = {d["public"]: d["id"] for d in self.part.get("devices", [])}; return {"seen": {by[k]: v for k, v in r.get("peers", {}).items() if k in by}}
    @route("PUT", "/vpn/address")
    def address(self, req):
        a = str(req.json().get("address", "")).strip().lower()
        if not HOST.fullmatch(a):
            try: ok = ipaddress.IPv4Address(a).is_global
            except ValueError: ok = False
            if not ok: raise Error(400, "use your home's address on the internet, such as 81.2.69.142 or a name like myhome.duckdns.org")
        self.change(address=a); return self.show(req)
    @route("POST", "/vpn/router")
    def port(self, req):
        """{"open": true}: ask the router to let the VPN in. false: close it again. Neither: only look up the address."""
        want = req.json().get("open")
        if want not in (True, False, None): raise Error(400, "open must be true or false")
        ok = self.ask_router(want)
        if want is not None and (ok or want is False): self.change(open=want)
        if ok and not self.part.get("address") and reachable(self.router["outside"]): self.change(address=self.router["outside"])
        return self.show(req)
    @route("POST", "/vpn/duck")
    def duck(self, req):
        """{"name", "token"}: a free name from duckdns.org that always leads home. An empty name forgets it."""
        d = req.json(); name, token = str(d.get("name", "")).strip().lower().removesuffix(".duckdns.org"), str(d.get("token", "")).strip()
        if not name: self.change(duck={}); return self.show(req)
        if not re.fullmatch(r"[a-z0-9-]{1,63}", name) or not re.fullmatch(r"[0-9a-f-]{36}", token): raise Error(400, "copy the name and the token from the top of the duckdns.org page")
        old = self.part.get("duck", {}); self.change(duck={"name": name, "token": token})
        if not self.tell_duck(): self.change(duck=old); raise Error(502, self.duck_said)
        self.change(address=name + ".duckdns.org"); return self.show(req)

    @route("POST", "/vpn/devices")
    def add(self, req):
        """{"name", "all"}: a new device. Its settings are sent once and its private key is not kept."""
        d = req.json(); name = str(d.get("name", "")).strip(); p = self.part
        if not p.get("private"): raise Error(409, "turn the VPN on first")
        if not p.get("address"): raise Error(409, "set your home's address first")
        if not name or len(name) > 40 or any(ord(c) < 32 for c in name): raise Error(400, "give the device a name")
        with self.extras.lock:
            have = p.setdefault("devices", []); n = next((i for i in range(2, 255) if NET + str(i) not in {x["ip"] for x in have}), None)
            if not n: raise Error(409, "that is enough devices")
            private, shared = curve.private(), curve.text(secrets.token_bytes(32)); one = {"id": secrets.token_hex(6), "name": name, "ip": NET + str(n), "public": curve.public(private), "shared": shared, "created": int(time.time()), "all": d.get("all") is True}; have.append(one); self.extras.save()
        self.apply(); dns = f"DNS = {NET}1\n" if self.extras.is_on("adblock") else ""
        allowed = "0.0.0.0/0" if one["all"] else f"{NET}0/24, {self.box.network()[1]}"
        return {"id": one["id"], "name": name, "config": f"[Interface]\nPrivateKey = {private}\nAddress = {one['ip']}/32\n{dns}MTU = 1420\n\n[Peer]\nPublicKey = {curve.public(p['private'])}\nPresharedKey = {shared}\nEndpoint = {p['address']}:{PORT}\nAllowedIPs = {allowed}\nPersistentKeepalive = 25\n"}
    @route("DELETE", "/vpn/devices/{id}")
    def remove(self, req, i):
        with self.extras.lock:
            left = [d for d in self.part.get("devices", []) if d["id"] != i]
            if len(left) == len(self.part.get("devices", [])): raise Error(404, "no such device")
            self.change(devices=left)
        self.apply(); return {"ok": True}
