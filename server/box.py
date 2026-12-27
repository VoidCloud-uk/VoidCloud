"""Everything that touches the operating system. Linux is the real box; Demo is a stand-in for any computer."""
import importlib.util
import grp, json, os, pwd, re, shlex, shutil, signal, socket, struct, subprocess, sys, threading, time, urllib.request
from collections import deque
from pathlib import Path
from core import Error
import bus, drives, usb

HERE, RUN = Path(__file__).resolve().parent, Path("/run/voidcloud")
SERVICES = {"voidcloud": "VoidCloud", "ssh": "Remote login (SSH)", "nftables": "Firewall", "voidcloud-firewall": "Firewall", "smartmontools": "Drive monitoring", "chrony": "Clock", "rsync": "Rsync backups"}
STATES = {"active": "running", "activating": "starting", "deactivating": "stopping", "inactive": "stopped"}


def machine():
    """armv7, arm64 or x86_64: what programs have to be built for. A 32-bit system on a 64-bit processor counts as what the system is."""
    m = os.uname().machine; small = struct.calcsize("P") == 4
    return {"aarch64": "armv7" if small else "arm64", "arm64": "arm64", "armv7l": "armv7", "armv8l": "armv7", "x86_64": "i386" if small else "x86_64", "amd64": "x86_64"}.get(m, m)


class Linux:
    def __init__(self):
        self.cpu_last, self.samples = (0, 0), deque(maxlen=360); self.remember()
        threading.Thread(target=self._sample, daemon=True).start()

    # --- services and apps -------------------------------------------------
    def ctl(self, *a, check=True, timeout=90):
        r = subprocess.run(["systemctl", *a], capture_output=True, text=True, timeout=timeout)
        if check and r.returncode: raise Error(500, r.stderr.strip() or "systemctl failed")
        return r.stdout
    def show(self, units, props):
        """One call for all units: starting processes is slow on this CPU."""
        if not units: return []
        out = self.ctl("show", *units, "-p", "Id," + props)
        return [dict(l.split("=", 1) for l in b.splitlines() if "=" in l) for b in out.strip().split("\n\n")]
    def remember(self): self.asking, self.known, self.known_at, self.watched, self.hurry, self.changes, self.drives = threading.Lock(), {}, -1e9, {}, 0, 0, (-1e9, [])
    def forget(self, action=""):
        """Something was changed: ask again, and more often for a while."""
        self.changes += 1; self.known_at, self.hurry = -1e9, time.monotonic() + 15
        if not action or action.startswith(("mount", "eject", "smart-", "selftest")): self.drives = (-1e9, [])
    def look(self, units):
        """What systemd says about these units. Asking takes up to a second on this CPU, however many there are, so
        everything anyone looked at lately is asked for at once. Nobody waits for an answer that is a little old:
        they get the last one, and a new one is fetched meanwhile. Right after a change everyone waits for the truth."""
        now = time.monotonic(); self.watched.update(dict.fromkeys(units, now)); age = now - self.known_at
        if units and (any(u not in self.known for u in units) or age > (.3 if now < self.hurry else 900)): self.fetch(units, now)
        elif age > 3: self.warm()
        known = self.known; return [known.get(u, {}) for u in units]
    def fetch(self, units, since):
        with self.asking:
            if self.known_at >= since and all(u in self.known for u in units): return  # someone else just asked
            now, change = time.monotonic(), self.changes; ask = [u for u, t in list(self.watched.items()) if now - t < 1000]; self.watched = {u: t for u, t in list(self.watched.items()) if now - t < 1000}
            self.known = self.query(ask)
            if change == self.changes: self.known_at = now  # otherwise something changed while asking
    def query(self, units):
        slow = lambda some: dict(zip(some, self.show(some, "ActiveState,UnitFileState,ExecMainStatus,NRestarts"))) if some else {}
        if time.monotonic() < self.rest: return slow(units)
        try: now = bus.states(units); self.missed = 0
        except (OSError, ValueError, IndexError, struct.error) as e:  # it is busy for some seconds after an update, for example
            self.missed += 1; self.rest = time.monotonic() + min(120, 15 * 2 ** self.missed); print("asking systemd the slow way for a while:", repr(e), flush=True); return slow(units)
        other = [u for u in units if u not in now]; units = [u for u in units if u in now]
        out = {u: {"ActiveState": now[u], "UnitFileState": "enabled" if os.path.islink("/etc/systemd/system/multi-user.target.wants/" + u) else "disabled"} for u in units}
        if odd := [u for u in units if now[u] in ("failed", "activating") and u.startswith("voidapp@")]:  # only these need the exit code
            for u, d in zip(odd, self.show(odd, "ActiveState,ExecMainStatus,NRestarts")): out[u].update(d)
        return {**out, **slow(other)}
    rest = missed = 0
    def warm(self):
        """Fetch new answers in the background, if nobody is doing that already."""
        if self.asking.locked() or not self.watched: return
        def go():
            try: self.fetch([], time.monotonic())
            except Exception as e: print("could not ask systemd:", e, flush=True)
        threading.Thread(target=go, daemon=True).start()
    def listening(self):
        """{port: True, or False when only this box itself can reach it}"""
        out = {}
        for f in ("tcp", "tcp6"):
            try: lines = Path("/proc/net", f).read_text().splitlines()[1:]
            except OSError: continue
            for l in lines:
                c = l.split()
                if c[3] == "0A": at, port = c[1].split(":"); out[int(port, 16)] = out.get(int(port, 16), False) or not at.endswith("7F" if f == "tcp" else "0000000001000000")
        return out
    def app_prepare(self, app): shutil.chown(app / "data", "voidapp", "voidapp")
    def app_sees(self, folder): return "/srv/data/files"  # where voidapp@.service puts it
    def app_own(self, app):
        """Everything it saved belongs to the app again."""
        for d, _, files in os.walk(app / "data"):
            os.chown(d, *(o := (pwd.getpwnam("voidapp").pw_uid, grp.getgrnam("voidapp").gr_gid)), follow_symlinks=False)
            for f in files: os.chown(os.path.join(d, f), *o, follow_symlinks=False)
    def has_tool(self, t):
        if t == "radicale": return all(Path("/usr/lib/python3/dist-packages", p).is_dir() for p in ("radicale", "vobject"))
        if t == "php": return bool(shutil.which("php")) and any(Path("/usr/lib/php").glob("*/gmp.so")) and any(Path("/usr/lib/php").glob("*/pdo_sqlite.so"))
        if t == "mqtt": return os.path.exists("/usr/sbin/mosquitto")
        if t == "media": return any(Path("/usr/lib").glob("*/libicuuc.so.*")) and any(Path("/usr/lib").glob("*/libfontconfig.so.1"))
        if t == "git": return bool(shutil.which("git"))
        if t == "steam": return os.path.exists("/usr/lib32/libgcc_s.so.1") and any(Path("/usr/lib").glob("*/libpulse.so.0"))
        if t == "qemu": return bool(shutil.which("qemu-img")) and bool(shutil.which("qemu-system-x86_64" if os.uname().machine == "x86_64" else "qemu-system-aarch64"))
        return bool(shutil.which({"node": "node", "kiwix": "kiwix-serve"}[t])) if t in ("node", "kiwix") else any(Path(p).is_dir() for p in ("/usr/lib/python3/dist-packages/pip", "/usr/local/lib/python3/dist-packages/pip"))
    def app_start(self, n):
        self.ctl("reset-failed", f"voidapp@{n}", check=False)
        if not os.path.islink(f"/etc/systemd/system/multi-user.target.wants/voidapp@{n}.service"): self.ctl("enable", "--no-reload", f"voidapp@{n}")  # only counts at the next start of the box. A reload would hold up everything for 10 to 20 seconds on this CPU
        self.ctl("restart", f"voidapp@{n}"); self.forget("app")
    def app_stop(self, n): self.ctl("disable", "--no-reload", f"voidapp@{n}"); self.ctl("stop", f"voidapp@{n}"); self.forget("app")
    def app_states(self, names):
        return {n: {"state": STATES.get(d["ActiveState"], d["ActiveState"]), "exit_code": int(d.get("ExecMainStatus") or 0), "restarts": int(d.get("NRestarts") or 0)}
                for n, d in zip(names, self.look([f"voidapp@{n}.service" for n in names])) if d}
    def app_rest(self, n):
        """Stop it for now. It stays an app that is on."""
        self.ctl("stop", f"voidapp@{n}"); self.forget("app")
    def app_wake(self, n): self.ctl("--no-block", "start", f"voidapp@{n}"); self.forget("app")
    def app_work(self):
        """{app: processor time it has used}, to see which ones do nothing"""
        out = {}
        for d in os.scandir("/proc"):
            if not d.name.isdigit(): continue
            try:
                if m := re.search(r"voidapp@([a-z0-9-]+)\.service", Path(d.path, "cgroup").read_text()): t = Path(d.path, "stat").read_text().rsplit(")", 1)[1].split(); out[m[1]] = out.get(m[1], 0) + int(t[11]) + int(t[12])
            except OSError: pass
        return out
    def app_memory(self):
        """{app: bytes of memory it uses now}"""
        if time.monotonic() - self.memory[0] < 8: return self.memory[1]
        out = {}
        for d in os.scandir("/proc"):
            if not d.name.isdigit(): continue
            try:
                if m := re.search(r"voidapp@([a-z0-9-]+)\.service", Path(d.path, "cgroup").read_text()): t = Path(d.path, "statm").read_text().split(); out[m[1]] = out.get(m[1], 0) + (int(t[1]) - int(t[2])) * os.sysconf("SC_PAGE_SIZE")
            except OSError: pass
        self.memory = (time.monotonic(), out); return out
    memory = (-1e9, {})
    def app_logs(self, n, lines): return self.journal(f"_SYSTEMD_UNIT=voidapp@{n}.service", "-n", str(lines), "-o", "cat")
    def journal(self, *a): return subprocess.run(["journalctl", "--no-pager", "-q", *a], capture_output=True, timeout=60).stdout
    def last_words(self, box):
        """The last messages before the box, or only VoidCloud, stopped."""
        return self.journal("-b", "-1", "-n", "60", "-o", "short") if box else self.journal("-u", "voidcloud", "-n", "80", "-o", "cat")
    def here(self, service):
        """Not every Debian has all of them, and only one of the two firewalls is ours. See firewall.nft."""
        own = Path("/etc/voidcloud/firewall.nft").exists()
        return service != ("nftables" if own else "voidcloud-firewall") and any(Path(d, service + ".service").exists() for d in ("/etc/systemd/system", "/usr/lib/systemd/system", "/lib/systemd/system"))
    def services(self):
        some = [k for k in SERVICES if self.here(k)]
        return [{"id": k, "title": SERVICES[k], "state": STATES.get(d.get("ActiveState"), d.get("ActiveState", "stopped"))} for k, d in zip(some, self.look([k + ".service" for k in some]))]
    def logs(self, unit, problems, lines): return self.journal("-n", str(lines), "-o", "short", *(["-u", unit] if unit else []), *(["-p", "warning"] if problems else []))

    # --- jobs that need full rights run in helper.py, one fixed action at a time ---
    def job(self, action, wait=True):
        unit = f"voidcloud-helper@{action}"; self.ctl("reset-failed", unit, check=False)
        if not wait: self.ctl("--no-block", "start", unit); self.forget(action); return {}
        self.ctl("start", unit, check=False, timeout=120); self.forget(action)
        try: out = json.loads((RUN / f"{action}.json").read_text())
        except (OSError, ValueError): raise Error(500, "the box could not finish that, see System > Logs")
        if "error" in out: raise Error(409, out["error"])
        return out
    def units(self, names):
        """{unit: {state, enabled}} for many units at once."""
        return {n: {"state": STATES.get(d.get("ActiveState"), d.get("ActiveState", "stopped")), "enabled": d.get("UnitFileState") == "enabled"} for n, d in zip(names, self.look([n + ".service" for n in names]))}
    def unit_log(self, unit, lines=100): return self.journal("-u", unit, "-n", str(lines), "-o", "cat")
    def job_running(self, action): return self.look([f"voidcloud-helper@{action}.service"])[0].get("ActiveState") == "activating"
    def any_job(self, *actions): return any(d.get("ActiveState") == "activating" for d in self.look([f"voidcloud-helper@{a}.service" for a in actions]))
    def online(self):
        """Is there a cable, and a router at the other end?"""
        try: return any(r[1] == "00000000" and Path(f"/sys/class/net/{r[0]}/carrier").read_text().strip() == "1" for r in (l.split() for l in Path("/proc/net/route").read_text().splitlines()[1:]))
        except OSError: return False  # an interface that is off has no carrier to read
    def job_result(self, action):
        try: return json.loads((RUN / f"{action}.json").read_text())
        except (OSError, ValueError): return {}
    def job_log(self, action): return self.journal("-u", f"voidcloud-helper@{action}", "-n", "60", "-o", "cat").decode(errors="replace")
    def quick(self): return Path("/etc/voidcloud/update.pub").is_file()
    def last_stamp(self):
        """The newest version that was ever tried here, also when it did not work out."""
        try: return int(Path("/etc/voidcloud/update-stamp").read_text())
        except (OSError, ValueError): return 0
    def has_light(self): return Path("/sys/class/leds/rgb:status").is_dir()
    def machine(self): return machine()
    def strength(self): return {"memory": self._mem()["total"], "cores": os.cpu_count() or 1}
    def plugged(self): return usb.devices()
    def fresh(self): return os.path.exists("/etc/voidcloud/fresh")  # started from one of our ready-made drives: the first person at home makes the first account
    def power(self, what): self.ctl("--no-block", "reboot" if what == "restart" else "poweroff")
    def again(self): os.kill(os.getpid(), signal.SIGTERM)  # main.py says goodbye, and systemd starts it again

    # --- numbers -----------------------------------------------------------
    def _cpu(self, last):
        t = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
        now = (sum(t), t[3] + t[4]); total = now[0] - last[0]
        return (round(100 * (1 - (now[1] - last[1]) / total)) if total > 0 else 0), now
    def _mem(self):
        m = {k: int(v.split()[0]) >> 10 for k, v in (l.split(":") for l in Path("/proc/meminfo").read_text().splitlines())}
        out = {"total": m["MemTotal"], "available": m["MemAvailable"]}
        try: full, small = (int(x) >> 20 for x in Path("/sys/block/zram0/mm_stat").read_text().split()[:2]); out |= {"squeezed": full, "into": small} if full else {}
        except (OSError, ValueError): pass
        return out
    def memory_now(self): return self._mem()
    def boot(self):
        """Which start of the box this is, and when it was"""
        return {"id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(), "at": int(time.time() - float(Path("/proc/uptime").read_text().split()[0]))}
    def router(self): import upnp; return upnp.Router(self.network()[2])
    def outside(self, port):
        """Asks ifconfig.co to try this port from the internet: True, False or None. That service learns the home's address and the port, nothing else."""
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://ifconfig.co/port/{port}", headers={"User-Agent": "curl/8", "Accept": "application/json"}), timeout=20) as r: got = json.loads(r.read(5000)).get("reachable")
            return got if isinstance(got, bool) else None
        except (OSError, ValueError, AttributeError) as e: print("nobody could try from outside:", repr(e), flush=True)
    def knock(self, port, far):
        """Tries it from the internet, and listens at the cable meanwhile. far: the port outside."""
        def fresh(f):
            try: return (RUN / f).stat().st_mtime >= began
            except OSError: return False
        act = f"knock-{port}"; began = time.time() - .1; self.job(act, wait=False); end = time.monotonic() + 20
        while not fresh("knock-ready.json") and not fresh(act + ".json") and time.monotonic() < end: time.sleep(.2)
        got = self.outside(far)
        while not fresh(act + ".json") and time.monotonic() < end + 40: time.sleep(.5)
        try: seen = json.loads((RUN / f"{act}.json").read_text())
        except (OSError, ValueError): seen = {}
        return {"reachable": got, **seen}
    def network(self):
        """This box's address, the home network and the router: ("192.168.1.213", "192.168.1.0/24", "192.168.1.254")"""
        rows = [l.split() for l in Path("/proc/net/route").read_text().splitlines()[1:]]; ip = lambda h: socket.inet_ntoa(struct.pack("<L", int(h, 16))); way = next((x for x in rows if x[1] == "00000000"), None)
        if not way: raise Error(503, "the box has no network connection")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s: s.connect((ip(way[2]), 9)); me = s.getsockname()[0]
        near = next((x for x in rows if x[0] == way[0] and x[1] != "00000000" and int(way[2], 16) & int(x[7], 16) == int(x[1], 16)), None)
        return me, f"{ip(near[1])}/{bin(int(near[7], 16)).count('1')}" if near else me + "/32", ip(way[2])
    def adblock_numbers(self):
        try: return json.loads(Path("/run/voidcloud-adblock/stats.json").read_text())
        except (OSError, ValueError): return {}
    def _net(self):
        """Through the card that leads to the router, whatever it is called."""
        way = next((l.split()[0] for l in Path("/proc/net/route").read_text().splitlines()[1:] if l.split()[1] == "00000000"), "lo")
        return tuple(int(Path(f"/sys/class/net/{way}/statistics/{k}_bytes").read_text()) for k in ("rx", "tx"))
    def _sample(self, every=10):
        _, cpu = self._cpu((0, 0)); net, t = self._net(), time.time()
        while True:
            time.sleep(every)
            try:
                used, cpu = self._cpu(cpu); m = self._mem(); n, now = self._net(), time.time(); gap = max(now - t, 1)
                self.samples.append([int(now), used, round(100 * (1 - m["available"] / m["total"])), max(0, int((n[0] - net[0]) / gap)), max(0, int((n[1] - net[1]) / gap))]); net, t = n, now
            except (OSError, ValueError): pass
    def history(self): return list(self.samples)
    def system(self, data):
        cpu, self.cpu_last = self._cpu(self.cpu_last); d = shutil.disk_usage(data); release = HERE / "VERSION"
        return {"host": os.uname().nodename, "kernel": os.uname().release, "version": release.read_text().strip() if release.exists() else "", "cpu_percent": cpu, "memory_mb": self._mem(), "load": os.getloadavg()[0],
                "uptime_seconds": int(float(Path("/proc/uptime").read_text().split()[0])), "disk_gb": {"total": d.total // 10**9, "free": d.free // 10**9}}

    # --- disks -------------------------------------------------------------
    def mounts(self):
        """Device number -> shortest place it is mounted, and every mount point."""
        by, points = {}, set()
        for l in Path("/proc/self/mountinfo").read_text().splitlines():
            f = l.split(); p = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), f[4]).encode("latin-1", "replace").decode(errors="replace") if "\\" in f[4] else f[4]; points.add(p)
            if f[2] not in by or len(p) < len(by[f[2]]): by[f[2]] = p
        return by, points
    def is_open(self, folder): return str(folder) in self.mounts()[1]
    def disks(self):
        if time.monotonic() - self.drives[0] > 5: self.drives = (time.monotonic(), self.read_disks())
        return self.drives[1]
    def read_disks(self):
        out = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,TYPE,SIZE,MODEL,TRAN,LABEL,FSTYPE,MAJ:MIN,MOUNTPOINTS"], capture_output=True, text=True, timeout=30).stdout
        by, _ = self.mounts(); result = []
        def where(p):
            """The part itself, or what is built on it: a mirror, an encrypted or a flexible volume."""
            return next((at for x in drives.tree(p) if (at := by.get(x["maj:min"].strip()) or next((m for m in drives.places(x) if m.startswith("/")), None))), None)
        for d in json.loads(out)["blockdevices"]:
            if d["type"] != "disk" or not re.fullmatch(drives.DRIVE, d["name"]) or not d["size"]: continue
            parts = []
            for p in d.get("children") or [d]:
                at = where(p); x = {"name": p["name"], "size": p["size"], "label": p["label"] or "", "type": p["fstype"] or "", "mounted": at, "used": None}
                if at:
                    try: u = shutil.disk_usage(at); x["used"], x["space"] = u.used, u.total
                    except OSError: pass  # not for us to look at
                parts.append(x)
            smart = self.job_result("smart-" + d["name"])
            result.append({"name": d["name"], "model": (d["model"] or "Unknown drive").strip(), "size": d["size"], "bus": (d["tran"] or "").upper(), "system": drives.needed(d, "/srv/data/voidcloud/files"), "parts": parts, "smart": smart if "error" not in smart else {}})
        return result


class Demo:
    offline = True  # covers are not looked for
    asked = False
    files = None  # the demo's Shared folder
    def app_memory(self): return {n: 9_000_000 + sum(map(ord, n)) % 7 * 1_000_000 for n, p in self.procs.items() if p.poll() is None}
    """Invented numbers, and apps as plain processes WITHOUT a sandbox. Never changes the computer it runs on."""
    def __init__(self): self.procs, self.done, self.usb, self.on = {}, [], False, set()
    def warm(self): pass
    def app_prepare(self, app): self.root = app.parent
    def app_own(self, app): pass
    def app_sees(self, folder): return str(folder)
    def has_tool(self, t): return t in self.on or t == "radicale" and bool(importlib.util.find_spec("radicale")) or bool(shutil.which("kiwix-serve" if t == "kiwix" else t) or t == "pip")
    def app_start(self, n):
        self.app_stop(n); app = self.root / n; env = {**{k: os.environ[k] for k in ("PATH", "PYTHONPATH") if k in os.environ}, **dict(l.split("=", 1) for l in shlex.split((app / "env").read_text()))}
        with open(app / "log", "ab") as log: self.procs[n] = subprocess.Popen([sys.executable, str(HERE / "launch.py")], cwd=app / "code", env=env, stdout=log, stderr=log, start_new_session=True)
    def app_stop(self, n):
        p = self.procs.get(n)
        if p and p.poll() is None:
            try: os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError): p.kill()  # a Mac says so when it is just ending by itself
            p.wait(10)
    def app_rest(self, n): self.app_stop(n)
    def app_wake(self, n): self.app_start(n)
    def memory_now(self): return {"total": 228, "available": 165}
    def boot(self): return {"id": "demo", "at": int(time.time()) - 93784}
    def network(self): return "192.168.1.213", "192.168.1.0/24", "192.168.1.254"
    class Pretend:
        """A router that says yes. The demo must never touch the real one."""
        def address(self): return "81.2.69.142"
        def leads_to(self, port, kind): return ""
        def open(self, *a): pass
        def close(self, *a): pass
    door = "127.0.0.1"  # nobody but this computer
    def router(self): return self.Pretend()
    def outside(self, port): return True
    def knock(self, port, far): return {"reachable": True, "came": 2, "far": 2, "answered": 2, "joined": 2, "refused": 0, "rules": []}
    def adblock_numbers(self):
        if "adblock" not in self.on: return {}
        import math
        now = int(time.time()); h = now // 3600 * 3600; hours = [[h - i * 3600, n := int(600 + 500 * math.sin(i / 3.5)), int(n * .19)] for i in range(23, -1, -1)]
        return {"total": sum(x[1] for x in hours), "blocked": sum(x[2] for x in hours), "hours": hours, "top": [["ads.example.com", 812], ["track.example.net", 433], ["metrics.example.org", 120]], "devices": [["192.168.1.228", 5210, 990], ["192.168.1.64", 3300, 700]], "recent": [[now - 9 * i, "192.168.1.228", f"ads{i}.example.com"] for i in range(20)], "names": 84211, "updated": now - 40000, "error": "", "busy": False, "paused": 0}
    def app_work(self): return {}
    def app_states(self, names):
        out = {}
        for n in names:
            p = self.procs.get(n); rc = p.poll() if p else 0
            out[n] = {"state": "running" if p and rc is None else "failed" if rc and rc > 0 else "stopped", "exit_code": rc or 0, "restarts": 0}
        return out
    def app_logs(self, n, lines): f = self.root / n / "log"; return b"".join(f.read_bytes().splitlines(True)[-lines:]) if f.exists() else b""
    def listening(self):
        import socket
        out = {}
        for n in list(self.procs):
            if m := re.search(r'^PORT="?(\d+)', (self.root / n / "env").read_text() if (self.root / n / "env").exists() else "", re.M):
                with socket.socket() as s:
                    s.settimeout(.5)
                    if s.connect_ex(("127.0.0.1", int(m[1]))) == 0: out[int(m[1])] = True
        return out
    def last_words(self, box): return b"Demo log\n"
    def services(self): return [{"id": k, "title": t, "state": "running"} for k, t in SERVICES.items() if k != "voidcloud-firewall"]
    def logs(self, unit, problems, lines): return f"Demo log: {unit or 'everything'}{', problems only' if problems else ''}\n".encode()
    def job(self, action, wait=True):
        if action == "light": self.lit = True; return {}
        if action == "squeeze": return {"at": int(time.time()), "squeezed_mb": 31, "programs": 4, "free_before": 98, "free_after": 124, "kept_mb": 52, "into_mb": 19}
        if action.startswith("tailscale-"): self.asked = self.asked or action == "tailscale-login"; return {"state": "running", "login": "", "addresses": ["100.101.102.103"], "name": "voidcloud.example.ts.net", "allowed": False, "devices": [{"name": "phone", "system": "iOS", "online": True, "address": "100.101.102.104"}]} if self.asked else {"state": "login", "login": "", "addresses": [], "name": "", "allowed": False, "devices": []}
        if action.startswith("usb-"): self.done.append(action); return {"changed": False, "nodes": []}
        self.done.append(action)
        if action.startswith("extra-on-"): self.on.add(action[9:])
        if action.startswith("tool-"): self.on.add(action[5:])
        if action.startswith("extra-off-"): self.on.discard(action[10:])
        if action.startswith("mount-"): 
            self.usb = True
            if self.files: (self.files / "USB-HOLIDAY").mkdir(exist_ok=True)
        if action.startswith("eject-"): self.usb = False
        return {"message": "Done (demo)"}
    def units(self, names): return {n: {"state": "running" if n[10:] in self.on else "stopped", "enabled": n[10:] in self.on} for n in names}
    def unit_log(self, unit, lines=100): return b"Demo log\n"
    def job_running(self, action): return False
    def any_job(self, *actions): return False
    def online(self): return True
    def job_result(self, action): return {"checked": int(time.time()), "packages": ["openssl", "tzdata"]} if action == "updates-check" else {}
    def job_log(self, action): return ""
    def quick(self): return True
    def last_stamp(self): return 0
    def has_light(self): return True
    def machine(self): return "armv7"
    def strength(self): return {"memory": 228, "cores": 2}
    def fresh(self): return False
    def plugged(self): return [{"id": "10c4:ea60:demo", "name": "Sonoff Zigbee 3.0 USB Dongle Plus", "kind": "serial", "nodes": ["/dev/ttyUSB0"], "raw": "/dev/bus/usb/001/004"}]
    def power(self, what): self.done.append(what)
    def again(self): self.done.append("again")
    def history(self):
        import math
        now = int(time.time()) // 10 * 10
        return [[t, int(14 + 9 * math.sin(t / 170) + 20 * (t % 900 < 60)), int(29 + 4 * math.sin(t / 700)), 40000, 9000] for t in range(now - 3590, now + 1, 10)]
    def system(self, data): return {"demo": True, "host": "voidcloud", "kernel": "6.18.59", "version": "demo", "cpu_percent": 12, "memory_mb": {"total": 228, "available": 165}, "load": 0.24, "uptime_seconds": 93784, "disk_gb": {"total": 2947, "free": 2911}}
    def mounts(self): return {}, set()
    def is_open(self, folder): return self.usb and folder.is_dir()
    def disks(self):
        smart = {"healthy": True, "temperature": 31, "hours": 39601, "starts": 73, "reallocated": 0, "pending": 0, "updated": int(time.time()) - 200, "tests": [{"name": "Short offline", "result": "Completed without error", "passed": True, "hours": 39598}]}
        p = lambda name, size, label, typ, at=None, used=None: {"name": name, "size": size, "label": label, "type": typ, "mounted": at, "used": used, "space": size}
        return [{"name": "sda", "model": "WDC WD30EFRX", "size": 3000592982016, "bus": "SATA", "system": True, "smart": smart, "parts": [p("sda1", 2047868928, "", "linux_raid_member", "/", 380280832), p("sda3", 536870912, "", "swap"), p("sda4", 2995732348928, "data", "ext4", "/srv/data", 36 * 10**9)]},
                {"name": "sdb", "model": "Demo USB stick", "size": 64023257088, "bus": "USB", "system": False, "smart": {}, "parts": [p("sdb1", 64022208512, "HOLIDAY", "exfat", "/srv/data/voidcloud/files/USB-HOLIDAY" if self.usb else None, 21 * 10**9 if self.usb else None)]}]
