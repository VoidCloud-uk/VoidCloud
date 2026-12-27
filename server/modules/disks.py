"""Drive health, space, and USB drives. Work that needs full rights is done by helper.py."""
from core import Error, Module, route


class Disks(Module):
    title, order, group = "Storage", 60, "box"
    def disk(self, name, usb=False):
        d = next((d for d in self.box.disks() if d["name"] == name), None)
        if not d: raise Error(404, "that drive is not connected")
        if usb and d["system"]: raise Error(409, "that is the system drive")
        return d

    def alerts(self, user):
        out = []; say = lambda level, text: out.append({"level": level, "text": text, "page": "disks"})
        for d in self.box.disks():
            s = d["smart"]; bad = (s.get("reallocated") or 0) + (s.get("pending") or 0)
            if s.get("healthy") is False: say("bad", f"{d['model']} is failing. Copy your files somewhere else now.")
            elif bad: say("bad", f"{d['model']} has {bad} damaged sectors. Make sure you have a second copy of your files.")
            if s.get("healthy") is not False and (s.get("tests") or [{}])[0].get("passed") is False: say("bad", f"{d['model']} did not pass its last test. Copy your files somewhere else now.")
            if (s.get("temperature") or 0) >= 50: say("bad", f"{d['model']} is too warm ({s['temperature']} °C). Give the box more air.")
            seen = set()
            for p in d["parts"]:
                if p["used"] is None or p["mounted"] in seen: continue
                seen.add(p["mounted"]); full = 100 * p["used"] // max(1, p["space"])
                if full >= 90: say("bad" if full >= 97 else "info", f"{'The system' if p['mounted'] == '/' else p['label'] or 'The data'} disk is {full}% full.")
        return out
    @route("GET", "/disks")
    def list(self, req): return {"disks": self.box.disks()}
    @route("POST", "/disks/{disk}/health")
    def health(self, req, d): self.disk(d); return self.box.job("smart-" + d)
    @route("POST", "/disks/{disk}/test")
    def test(self, req, d): self.disk(d); return self.box.job("selftest-" + d)
    @route("POST", "/disks/{disk}/eject")
    def eject(self, req, d): self.disk(d, usb=True); r = self.box.job("eject-" + d); care = self.cloud.module("care"); care and care.say("done"); return r
    @route("POST", "/disks/{disk}/open/{part}")
    def open(self, req, d, part):
        if part not in [p["name"] for p in self.disk(d, usb=True)["parts"]]: raise Error(404, "no such partition")
        return self.box.job("mount-" + part)
