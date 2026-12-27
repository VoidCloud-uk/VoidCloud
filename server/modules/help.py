"""Help, and a report to copy when something is wrong."""
import platform, time
from core import Module, route


class Help(Module):
    title, order, access, group = "Help", 99, "user", "you"

    @route("GET", "/help/report")
    def report(self, req):
        """Plain text about the box, without passwords. The problems can name an app or a file."""
        s = self.box.system(self.data); m, d = s["memory_mb"], s["disk_gb"]; out = [f"VoidCloud {s['version']}, Linux {s['kernel']}, Python {platform.python_version()}, {time.strftime('%Y-%m-%d %H:%M')}",
            f"Memory {m['available']} of {m['total']} MB free, disk {d['free']} of {d['total']} GB free, load {s['load']:.2f}, on for {s['uptime_seconds'] // 3600} h", "", "Services: " + ", ".join(f"{x['title']} {x['state']}" for x in self.box.services()), "Modules that did not load: " + (", ".join(self.cloud.broken) or "none")]
        for x in self.box.disks():
            h = x["smart"]; out.append(f"Drive {x['name']}: {x['model']}, {x['size'] // 10**9} GB" + (f", healthy {h['healthy']}, {h['temperature']} °C, {h['hours']} h, {h['reallocated']} reallocated, {h['pending']} pending" if h else ""))
        apps = next((a for a in self.cloud.modules if a.id == "apps"), None)
        if apps:
            names = apps.names(); st = self.box.app_states(names); out.append("Apps: " + (", ".join(f"{n} {st[n]['state']} ({st[n]['exit_code']})" for n in names if n in st) or "none"))
        out += ["", "Problems:"] + ([f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(p['at']))}, {p['times']} times, {p['where']}: {p['text']}\n    " + p["detail"].strip()[-1200:].replace("\n", "\n    ") for p in self.cloud.problems.show()[:12]] or ["none written down"])
        return ("\n".join(out) + "\n\nVoidCloud's last messages:\n").encode() + self.box.logs("voidcloud", True, 40)
