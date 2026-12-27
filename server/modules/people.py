"""Accounts, for admins."""
import shutil
from core import Error, Module, route


class People(Module):
    title, order, group = "People", 50, "box"
    def need(self, name):
        if name not in self.accounts.users: raise Error(404, "no such person")
        return name

    @route("GET", "/people")
    def list(self, req): return {"people": [{"name": n, "admin": u["admin"], "created": u["created"], "two": bool(u.get("two")), "you": n == req.user.name} for n, u in sorted(self.accounts.users.items())]}
    @route("POST", "/people")
    def add(self, req):
        if not self.accounts.users: raise Error(409, "create your own account first")
        d = req.json(); self.accounts.add(d.get("name"), d.get("password"), d.get("admin") is True); self.cloud.note(f"An account was made for {d['name']}"); return {"added": d["name"]}
    @route("POST", "/people/{name}/password")
    def password(self, req, n): self.accounts.set_password(self.need(n), req.json().get("password"), keep=req.user.session); return {"ok": True}
    @route("DELETE", "/people/{name}/two")
    def lost(self, req, n):
        """For someone who lost both the phone and the spare codes."""
        self.accounts.two_off(self.need(n)); self.cloud.note(f"Two-step login of {n} was turned off by {req.user.name or 'the box key'}"); return {"ok": True}
    @route("POST", "/people/{name}/admin")
    def admin(self, req, n): self.accounts.set_admin(self.need(n), req.json().get("admin") is True); return {"ok": True}
    @route("DELETE", "/people/{name}")
    def remove(self, req, n):
        """Removes the account and everything in its private space."""
        self.accounts.remove(self.need(n)); self.cloud.note(f"The account of {n} was deleted")
        for p in (self.data / "homes" / n, self.data / "trash" / ("home-" + n)):
            if p.exists(): shutil.rmtree(p)
        for m in self.cloud.modules: m.people_changed()
        return {"removed": n}
