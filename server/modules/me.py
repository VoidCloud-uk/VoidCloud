"""Logging in, and your own account."""
import base64, ipaddress, secrets, time
from core import Error, Module, route


class Me(Module):
    title, order, access, group = "My account", 95, "user", "you"

    def start(self): self.trying = {}
    def alerts(self, user):
        p = self.cloud.module("ports")
        return [{"level": "info", "text": "Your login page is on the internet. Turn on two-step login", "page": "me"}] if user.admin and user.name and p and p.panel and not self.accounts.users[user.name].get("two") else []
    @route("POST", "/login", access="public")
    def login(self, req):
        """{"name", "password", "code"}: a token, or {"code": true} if this person uses two steps and the code is missing."""
        d = req.json(); name = str(d.get("name", "")).strip().lower(); token = self.accounts.login(name, str(d.get("password", "")), req.ip, str(d.get("code", ""))[:40], req.handler.headers.get("User-Agent", "")[:300], req.outside)
        if not token: return {"code": True}
        if req.outside: self.cloud.note(f"{name} logged in from outside, from {req.ip}")
        return {"token": token}
    def person(self, req):
        if not req.user.name: raise Error(409, "create an account first")
        return req.user.name
    def sure(self, req, d):
        """Asks for the password again before anything that decides who gets in."""
        name = self.person(req)
        if req.user.session != "key": self.accounts.verify(name, str(d.get("password", "")), req.ip)
        return name
    @route("GET", "/me/security", access="user")
    def security(self, req):
        n = self.person(req); u = self.accounts.users[n]; two = u.get("two")
        return {"two": bool(two), "spare": len(two["spare"]) if two else 0, "devices": self.accounts.devices(n, req.user.session), "keys": [{k: x[k] for k in ("id", "label", "made", "used")} for x in u.get("keys", [])], "sessionkey": req.user.session == "key"}
    @route("POST", "/me/two/start", access="user")
    def two_start(self, req):
        """The secret for the authenticator app. Nothing changes until a code from it comes back."""
        n = self.person(req)
        if self.accounts.users[n].get("two"): raise Error(409, "two-step login is on already")
        s = base64.b32encode(secrets.token_bytes(20)).decode(); self.trying = {k: v for k, v in self.trying.items() if v[1] > time.time()}; self.trying[n] = (s, time.time() + 1800)
        return {"secret": s, "link": f"otpauth://totp/VoidCloud:{n}?secret={s}&issuer=VoidCloud"}
    @route("POST", "/me/two", access="user")
    def two(self, req):
        """{"on", "password", "code"}. Turning it on gives the spare codes, once."""
        d = req.json(); n = self.sure(req, d)
        if d.get("on") is True:
            s, end = self.trying.get(n, ("", 0))
            if end < time.time(): raise Error(409, "that took too long. Start again")
            spare = self.accounts.two_on(n, s, d.get("code", "")); self.trying.pop(n, None); self.accounts.close(n, keep=req.user.session); self.cloud.note(f"{n} turned on two-step login"); return {"spare": spare}
        self.accounts.two_off(n); self.cloud.note(f"{n} turned off two-step login"); return {"ok": True}
    @route("DELETE", "/me/devices/{id}", access="user")
    def out(self, req, k):
        if k == "others": self.accounts.close(self.person(req), keep=req.user.session)
        else: self.accounts.close_device(self.person(req), k)
        return {"ok": True}
    @route("POST", "/me/keys", access="user")
    def add_key(self, req):
        """{"label", "password"}: a password for one program. It is shown once."""
        d = req.json(); label = str(d.get("label", "")).strip()[:40]
        if not label: raise Error(400, "give it a name, such as My phone")
        n = self.sure(req, d); return {"name": n, "password": self.accounts.add_key(n, label)}
    @route("DELETE", "/me/keys/{id}", access="user")
    def drop_key(self, req, k): self.accounts.drop_key(self.person(req), k); return {"ok": True}
    @route("POST", "/setup", access="public")
    def setup(self, req):
        """Create the first account, once. It takes the box's own key, or on a freshly written drive someone at home."""
        if not req.user and not self.box.fresh(): raise Error(401, "log in first")
        if self.accounts.users or not (req.user and req.user.session == "key") and not (self.box.fresh() and not req.outside and ipaddress.ip_address(req.ip).is_private): raise Error(403, "VoidCloud is already set up")
        d = req.json(); name = d.get("name"); self.accounts.add(name, d.get("password"), True); return {"token": self.accounts.open(name, req.ip, req.handler.headers.get("User-Agent", "")[:300], req.outside)}
    @route("POST", "/logout", access="user")
    def logout(self, req):
        if req.user.session != "key": self.accounts.close(session=req.user.session)
        return {"ok": True}
    @route("POST", "/me/password", access="user")
    def password(self, req):
        d = req.json()
        if not req.user.name: raise Error(409, "create an account first")
        if req.user.session != "key": self.accounts.verify(req.user.name, str(d.get("old", "")), req.ip)  # also slows down guessing
        self.accounts.set_password(req.user.name, d.get("new"), keep=req.user.session); return {"ok": True}
