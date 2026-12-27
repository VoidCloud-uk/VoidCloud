#!/usr/bin/env python3
"""The only part of VoidCloud with full rights. Runs one fixed action, e.g. mount-sdb1, as voidcloud-helper@ACTION."""
import ctypes, fcntl, grp, hashlib, ipaddress, json, os, pwd, re, shutil, socket, stat, subprocess, sys, tarfile, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import drives, usb
RUN, FILES = Path("/run/voidcloud"), Path("/srv/data/voidcloud/files")
TYPES = {"ext4": "", "ext3": "", "btrfs": "", "vfat": ",umask=022", "exfat": ",umask=022", "ntfs": ",umask=022"}

class Fail(Exception): pass
def run(*a, ok=True, timeout=None):
    r = subprocess.run(a, capture_output=True, text=True, timeout=timeout)
    if ok and r.returncode: raise Fail((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else a[0] + " failed")
    return r.stdout
def system_disks():
    """The drives this computer needs itself. They can never be mounted, ejected or changed here."""
    found = {d["name"] for d in json.loads(run("lsblk", "-J", "-o", "NAME,TYPE,MOUNTPOINTS", timeout=30))["blockdevices"] if drives.needed(d, FILES)}
    if not found: raise Fail("could not tell which drive is the system drive")
    return found
def outside(disk):
    if disk in system_disks(): raise Fail("that is the system drive")
    if not Path("/sys/block", disk).exists(): raise Fail("that drive is not connected")
def points(disk):
    out = []
    for l in Path("/proc/mounts").read_text().splitlines():
        dev, at = l.split()[:2]
        if re.fullmatch(f"/dev/{disk}(p?[0-9]+)?", dev): out.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), at).encode("latin-1", "replace").decode(errors="replace"))
    return out

def mount(part):
    disk = drives.whole(part); outside(disk)
    if any(re.fullmatch(f"/dev/{part} .*", l) for l in Path("/proc/mounts").read_text().splitlines()): raise Fail("that drive is already open")
    info = json.loads(run("lsblk", "-J", "-o", "LABEL,FSTYPE", "/dev/" + part))["blockdevices"][0]; kind = info["fstype"] or ""
    if kind not in TYPES: raise Fail(f"can't read this format: {kind or 'unformatted'}")
    name = "USB-" + (re.sub(r"[^A-Za-z0-9_-]+", "-", info["label"] or "").strip("-")[:40] or part); at = FILES / name; n = 2
    while at.is_symlink() or (at.exists() and (os.path.ismount(at) or not at.is_dir() or any(at.iterdir()))): at = FILES / f"{name}-{n}"; n += 1
    at.mkdir(exist_ok=True)
    try: run("mount", "-t", "ntfs3" if kind == "ntfs" else kind, "-o", "nosuid,nodev,noexec" + TYPES[kind], "/dev/" + part, str(at), timeout=60)
    except BaseException: at.rmdir(); raise
    return {"message": f"Opened as {at.name} in Files", "folder": at.name}
def eject(disk):
    outside(disk); off = Path("/sys/block", disk, "device/delete"); os.sync()
    if not off.exists(): raise Fail("this kind of drive can't be unplugged while the computer is on")
    for at in sorted(points(disk), key=len, reverse=True):
        try: run("umount", at, timeout=60)
        except Fail: raise Fail("the drive is still in use. Wait for uploads and downloads to finish, then try again")
        if Path(at).parent == FILES: Path(at).rmdir()
    off.write_text("1"); return {"message": "Safe to unplug"}
def smart(disk, wake=True):
    a = ["smartctl", "-j", "-a", *([] if wake else ["-n", "standby"]), "/dev/" + disk]; d = json.loads(run(*a, ok=False, timeout=60) or "{}")
    if "power_on_time" not in d: raise Fail("this drive doesn't report its health")
    at = {x["id"]: x["raw"]["value"] for x in d.get("ata_smart_attributes", {}).get("table", [])}; tests = d.get("ata_smart_self_test_log", {}).get("standard", {}).get("table", [])
    status = d.get("ata_smart_data", {}).get("self_test", {}).get("status", {})
    return {"healthy": d.get("smart_status", {}).get("passed"), "temperature": d.get("temperature", {}).get("current"), "hours": d["power_on_time"]["hours"], "starts": d.get("power_cycle_count"),
            "reallocated": at.get(5), "pending": at.get(197), "updated": int(time.time()), "testing": status.get("remaining_percent") if "passed" not in status else None,
            "tests": [{"name": t["type"]["string"], "result": t["status"]["string"], "passed": t["status"].get("passed"), "hours": t["lifetime_hours"]} for t in tests[:5]]}
def keep_time():
    """This box has no battery for its clock. systemd starts it at the date of this file, so after a power cut it is hours behind and not months."""
    f = Path("/usr/lib/clock-epoch"); now = time.time()
    if f.exists() and now - f.stat().st_mtime < 6 * 3600: return
    said = run("chronyc", "-c", "tracking", ok=False, timeout=20).strip().split(",")
    if len(said) > 13 and said[-1] == "Normal": f.touch(); os.utime(f, (now, now))
def smart_all():
    try: keep_time()
    except (OSError, Fail, subprocess.TimeoutExpired) as e: print("could not keep the time:", e, file=sys.stderr)
    for p in Path("/sys/block").iterdir():
        if not re.fullmatch(drives.DRIVE, p.name): continue
        try: save("smart-" + p.name, smart(p.name, wake=False))
        except (Fail, ValueError, KeyError, subprocess.TimeoutExpired): pass  # asleep or unsupported: keep the last reading
    return {}
def selftest(disk): run("smartctl", "-t", "short", "/dev/" + disk, timeout=60); return {"message": "Test started. It takes a few minutes."}
def progress(line):
    """apt's own status lines as {percent, text}. Downloading is the first 40 percent, installing the rest."""
    m = re.match(r"(dl|pm)status:[^:]*:([0-9.]+):(.*)", line)
    if m: return {"percent": round(float(m[2]) * .4 if m[1] == "dl" else 40 + float(m[2]) * .6), "text": m[3].strip()[:120]}
def apt(*a):
    env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "LC_ALL": "C.UTF-8", "NEEDRESTART_MODE": "a"}
    r, w = os.pipe(); last = 0; save("updates-progress", {"percent": None, "text": "Starting"})
    if a[0] == "update": subprocess.run(["dpkg", "--force-confold", "--configure", "-a"], env=env, stdin=subprocess.DEVNULL)  # finishes what a power cut interrupted
    p = subprocess.Popen(["apt-get", "-q", "-o", "DPkg::Lock::Timeout=60", "-o", f"APT::Status-Fd={w}", *a], env=env, pass_fds=(w,)); os.close(w)
    with open(r, errors="replace") as f:
        for l in f:
            if (now := progress(l)) and time.time() - last > 1: last = time.time(); save("updates-progress", now)
    if p.wait(): raise Fail("the update did not finish. The log below shows why")
def updates_check():
    apt("update"); out = run("apt-get", "-s", "-q", "upgrade"); return {"checked": int(time.time()), "packages": re.findall(r"^Inst (\S+)", out, re.M)}
def updates_install(): apt("-y", "-o", "Dpkg::Options::=--force-confold", "upgrade"); save("updates-check", updates_check()); return {"message": "Updates installed"}

# --- extras: Debian programs run by VoidCloud's own units and settings ---
DATA, ETC = Path("/srv/data/voidcloud"), Path("/etc/voidcloud-extras")
EXTRAS = {  # the Debian packages, the Debian services that must stay off, and what the firewall lets in from the home network
    "netdrive": (["samba"], ["smbd", "nmbd", "samba-ad-dc"], ["tcp dport 445"]),
    "torrents": (["transmission-daemon"], ["transmission-daemon"], []),
    "tv": (["minidlna"], ["minidlna"], ["tcp dport 8200", "udp dport 1900", "ip protocol igmp"]),
    "adblock": ([], [], ["udp dport 53", "tcp dport 53"]),  # our own blocker.py
    "tailscale": ([], [], []), "netbird": ([], [], []),  # not from Debian, see OTHERS
    "vpn": (["wireguard-tools"], [], [])}  # its openings are in firewall_text
LIVE = ("netdrive", "vpn", "adblock")  # these take new settings without stopping

# Programs whose makers have a package archive of their own. Debian's own tool fetches them and checks the signature with
# the keys that came with VoidCloud. Only the program itself is taken out: no setup scripts, and nothing added to Debian.
OTHERS = {"tailscale": ("https://pkgs.tailscale.com/stable/debian", "trixie", "tailscale.gpg", {"usr/sbin/tailscaled": "tailscaled", "usr/bin/tailscale": "tailscale"}),
          "netbird": ("https://pkgs.netbird.io/debian", "stable", "netbird.asc", {"usr/bin/netbird": "netbird"})}
PROGRAMS = Path("/opt/voidcloud-extras")
def machine(): return run("dpkg", "--print-architecture").strip()
def fetch(extra):
    url, suite, key, wanted = OTHERS[extra]; at = Path("/var/cache/voidcloud-extras") / extra; shutil.rmtree(at, True); (at / "lists/partial").mkdir(parents=True); (at / "cache/archives/partial").mkdir(parents=True)
    try:
        if shutil.disk_usage("/").free < 250 << 20: raise Fail("there is too little room on the system disk")
        (at / "from.list").write_text(f"deb [signed-by=/opt/voidcloud/keys/{key} arch={machine()}] {url} {suite} main\n"); os.chdir(at)
        own = ["-o", f"Dir::Etc::sourcelist={at}/from.list", "-o", "Dir::Etc::sourceparts=-", "-o", f"Dir::State::Lists={at}/lists", "-o", f"Dir::Cache={at}/cache", "-o", "APT::Update::Error-Mode=any", "-o", "Acquire::Languages=none"]
        apt(*own, "update"); apt(*own, "download", extra); debs = list(at.glob("*.deb"))
        if len(debs) != 1: raise Fail("the program was not found")
        save("updates-progress", {"percent": 80, "text": "Unpacking"}); run("dpkg-deb", "-x", str(debs[0]), str(at / "out"), timeout=300); new = PROGRAMS / (extra + ".new"); shutil.rmtree(new, True); new.mkdir(parents=True, mode=0o755)
        for inside, name in wanted.items():
            f = at / "out" / inside
            if f.is_symlink() or not f.is_file(): raise Fail("the package looks different than expected")
            shutil.copyfile(f, new / name); (new / name).chmod(0o755)
        shutil.rmtree(PROGRAMS / extra, True); new.rename(PROGRAMS / extra); (PROGRAMS / extra / "version").write_text(debs[0].name.split("_")[1])
    finally: os.chdir("/"); shutil.rmtree(at, True)
def tailscale(*a, ok=True, timeout=40): return run(str(PROGRAMS / "tailscale/tailscale"), "--socket=/run/voidcloud-tailscale/sock", *a, ok=ok, timeout=timeout)
def tailscale_status():
    d = json.loads(tailscale("status", "--json", ok=False) or "{}"); me = d.get("Self") or {}; link = d.get("AuthURL") or ""
    return {"state": {"NeedsLogin": "login", "Running": "running", "Stopped": "stopped", "NeedsMachineAuth": "approve"}.get(d.get("BackendState"), "starting"), "login": link if re.fullmatch(r"https://[A-Za-z0-9./_-]+", link) else "", "addresses": [a for a in me.get("TailscaleIPs") or [] if re.fullmatch(r"[0-9a-f.:]+", a)], "name": (me.get("DNSName") or "").strip("."), "allowed": bool(me.get("PrimaryRoutes")),
            "devices": [{"name": str(p.get("HostName", ""))[:60], "system": str(p.get("OS", ""))[:20], "online": p.get("Online") is True, "address": (p.get("TailscaleIPs") or [""])[0]} for p in (d.get("Peer") or {}).values()][:100]}
def tailscale_login():
    s = settings().get("tailscale", {}); net = s.get("net", "") if s.get("home") is True else ""
    if net: net = str(ipaddress.ip_network(net))
    if net and not ipaddress.ip_network(net).is_private: raise Fail("that is not a home network")
    try: tailscale("up", "--hostname=voidcloud", "--accept-dns=false", "--accept-routes=false", "--advertise-routes=" + net, "--timeout=15s")  # waits for you to log in, so it ends early the first time
    except (Fail, subprocess.TimeoutExpired):
        if tailscale_status()["state"] == "running": raise
    return tailscale_status()
def mesh_forget(extra):
    """Off, and it no longer knows which network it was in."""
    run("systemctl", "disable", "--no-reload", "--now", f"voidcloud-{extra}", timeout=60); [shutil.rmtree(p, True) if p.is_dir() and not p.is_symlink() else p.unlink(missing_ok=True) for p in (Path("/var/lib/private/voidcloud-" + extra), Path("/var/lib/voidcloud-" + extra))]; return {"message": "Left"}

# --- the memory saver ---
def squeeze():
    """Programs that did nothing since the last look have their memory squeezed (see memory.sh). It comes back by itself, page by
    page, when they need it. So a big program that mostly waits costs a fraction of its size."""
    state = RUN / "squeeze-state.json"; HZ, now, out = os.sysconf("SC_CLK_TCK"), time.time(), {}
    try: before = json.loads(state.read_text())
    except (OSError, ValueError): before = {}
    free = lambda: int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1]) >> 10
    libc = ctypes.CDLL(None, use_errno=True); start, names, saved = free(), [], 0
    class Vec(ctypes.Structure): _fields_ = [("at", ctypes.c_void_p), ("size", ctypes.c_size_t)]
    zram = lambda: [int(x) >> 20 for x in Path("/sys/block/zram0/mm_stat").read_text().split()[:3]]
    limit = int(Path("/sys/block/zram0/disksize").read_text()) >> 20 if Path("/sys/block/zram0/mm_stat").exists() else 0
    if not limit: raise Fail("this kernel can't squeeze memory")
    for p in Path("/proc").iterdir():
        if not p.name.isdigit() or int(p.name) in (1, os.getpid()): continue
        try:
            if "/voidcloud.service" in (p / "cgroup").read_text(): continue  # VoidCloud itself has to answer at once
            stat = (p / "stat").read_text(); name = stat[stat.index("(") + 1:stat.rindex(")")]; f = stat[stat.rindex(")") + 2:].split(); used, born = int(f[11]) + int(f[12]), f[19]; m = re.search(r"RssAnon:\s+(\d+)", (p / "status").read_text())
            if not m: continue
            key = f"{p.name}:{born}"; out[key] = [used, now]; old = before.get(key); size = int(m[1])
            if not old or size < 2500 or (used - old[0]) / HZ > .001 * max(1, now - old[1]) or zram()[0] > limit * .85: continue
            parts = []
            for l in (p / "maps").read_text().splitlines():
                x = l.split(None, 5)
                if x[1] == "rw-p" and (len(x) < 6 or x[5] == "[heap]"): a, b = (int(v, 16) for v in x[0].split("-")); parts.append((a, b - a))
            fd = libc.syscall(434, int(p.name), 0)  # pidfd_open
            if fd < 0: continue
            try:
                for i in range(0, len(parts), 512): some = parts[i:i + 512]; libc.syscall(440, fd, (Vec * len(some))(*some), ctypes.c_size_t(len(some)), 21, 0)  # process_madvise, MADV_PAGEOUT
            finally: os.close(fd)
            left = re.search(r"RssAnon:\s+(\d+)", (p / "status").read_text()); gain = size - int(left[1])
            if gain > 500: saved += gain; names.append(name)
        except (OSError, ValueError, IndexError): pass
    save("squeeze-state", out); full, small, _ = zram(); return {"at": int(now), "squeezed_mb": saved >> 10, "programs": len(names), "free_before": start, "free_after": free(), "kept_mb": full, "into_mb": small}

def settings(): return json.loads((DATA / "private/extras.json").read_text())
def unix_name(name): return "vc" + hashlib.sha256(name.encode()).hexdigest()[:12]  # never the name of a system user, whatever the person is called
def write(p, text, mode=0o600, owner=None):
    tmp = p.with_name(p.name + ".new")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: f.write(text)
    if owner: os.chown(tmp, *owner)
    tmp.chmod(mode); os.replace(tmp, p)
def drive_people(people, accounts):
    """Those with a drive password whose account still exists. Checked here again because the names end up in smb.conf."""
    return {n: p["nt"] for n, p in sorted(people.items()) if re.fullmatch(r"[a-z][a-z0-9-]{1,31}", n) and re.fullmatch(r"[0-9A-F]{32}", str(p.get("nt"))) and accounts.get(n, {}).get("created") == p.get("created") is not None}
def mac_ready(): return any(Path("/usr/lib").glob("*/samba/vfs/fruit.so"))
def smb_conf(names, tm=(), mac=True):
    """tm: whose Macs may back up here. mac: this Samba has the parts for Macs and for the trash."""
    bin_ = "  vfs objects = catia fruit streams_xattr recycle\n  recycle:repository = .voidcloud-bin\n  recycle:keeptree = yes\n  recycle:versions = yes\n  recycle:directory_mode = 0700\n  recycle:exclude = *.tmp, ~$*, ._*, .DS_Store, Thumbs.db\n" if mac else ""
    backup = lambda n: f"\n[TimeMachine-{n}]\n  path = {DATA}/timemachine/{n}\n  valid users = {unix_name(n)}\n  force user = root\n  read only = no\n  create mask = 0600\n  directory mask = 0700\n  nt acl support = no\n  fruit:time machine = yes\n  fruit:time machine max size = 1T\n"
    share = lambda title, path, who: f"\n[{title}]\n  path = {path}\n  valid users = {' '.join(map(unix_name, who)) or 'nobody'}\n  force user = root\n  read only = no\n  create mask = 0644\n  directory mask = 0755\n  force create mode = 0644\n  force directory mode = 0755\n  nt acl support = no\n  veto files = /.voidcloud-*/VOIDCL~?/VO????~?/\n" + bin_
    return f"""# Written by VoidCloud. Changes here are lost.
[global]
  server role = standalone server
  server string = VoidCloud
  smb ports = 445
  disable netbios = yes
  server min protocol = SMB2_10
  passdb backend = smbpasswd:{ETC}/smbpasswd
  username map = {ETC}/smbusers
  map to guest = Never
  restrict anonymous = 2
  hosts allow = 127. 10. 192.168. 172.16.0.0/255.240.0.0
  access based share enum = yes
  max smbd processes = 20
  deadtime = 30
  load printers = no
  printing = bsd
  printcap name = /dev/null
  disable spoolss = yes
  logging = systemd
  use sendfile = yes
  wide links = no
""" + ("""  vfs objects = catia fruit streams_xattr
  fruit:metadata = stream
  fruit:model = MacSamba
  fruit:posix_rename = yes
  fruit:nfs_aces = no
  fruit:delete_empty_adfiles = yes
""" if mac else "") + share("Shared", DATA / "files", names) + "".join(share("private-" + n, DATA / "homes" / n, [n]) for n in names) + ("".join(backup(n) for n in names if n in tm) if mac else "")
def torrent_conf(old, user, hashed):
    return {**old, "rpc-enabled": True, "rpc-bind-address": "127.0.0.1", "rpc-port": 19091, "rpc-authentication-required": True, "rpc-username": user, "rpc-password": hashed, "rpc-whitelist-enabled": False, "rpc-host-whitelist-enabled": False,
            "download-dir": "/srv/data/downloads", "incomplete-dir-enabled": False, "watch-dir-enabled": False, "script-torrent-done-enabled": False, "script-torrent-added-enabled": False, "script-torrent-done-seeding-enabled": False, "port-forwarding-enabled": False,
            **{k: v for k, v in {"cache-size-mb": 4, "peer-limit-global": 80, "peer-limit-per-torrent": 30, "download-queue-size": 2, "ratio-limit-enabled": True, "ratio-limit": 1, "encryption": 1, "lpd-enabled": False}.items() if k not in old}}
TV_ALL = Path("/etc/systemd/system/voidcloud-tv.service.d/all.conf")
def tv_conf(everything):
    return TV_CONF.replace("media_dir=/srv/data/tv/Media\nmedia_dir=/srv/data/tv/Downloads\n", "media_dir=/srv/data/tv/Shared\n") if everything else TV_CONF
TV_CONF = """# Written by VoidCloud. Changes here are lost.
port=8200
friendly_name=VoidCloud
media_dir=/srv/data/tv/Media
media_dir=/srv/data/tv/Downloads
db_dir=/var/lib/voidcloud-tv
log_dir=/var/lib/voidcloud-tv
log_level=error
album_art_names=Cover.jpg/cover.jpg/Folder.jpg/folder.jpg/AlbumArt.jpg/albumart.jpg/Thumb.jpg/thumb.jpg
inotify=yes
enable_tivo=no
strict_dlna=no
notify_interval=300
max_connections=8
wide_links=no
"""
# WireGuard answers nobody without a known key. Its devices may reach the home network, and nothing else may pass through the box.
VPN_WALL = ['table inet filter { chain forward { iifname "voidvpn" oifname != "voidvpn" accept comment "voidcloud extra"; }; }', 'table inet filter { chain forward { oifname "voidvpn" ct state established,related accept comment "voidcloud extra"; }; }',
            'table ip voidvpn { chain out { type nat hook postrouting priority srcnat; policy accept; ip saddr 10.77.0.0/24 oifname != "voidvpn" masquerade comment "voidcloud extra"; }; }']
def vpn_conf(s):
    """The settings for wg. Every value is checked again here, because they end up in a file that root reads."""
    good = lambda k: isinstance(k, str) and re.fullmatch(r"[A-Za-z0-9+/]{43}=", k)
    if not good(s.get("private")): raise Fail("the VPN has no key yet")
    return f"[Interface]\nPrivateKey = {s['private']}\nListenPort = 51820\n" + "".join(f"\n[Peer]\nPublicKey = {d['public']}\nPresharedKey = {d['shared']}\nAllowedIPs = {d['ip']}/32\n" for d in s.get("devices", []) if good(d.get("public")) and good(d.get("shared")) and re.fullmatch(r"10\.77\.0\.\d{1,3}", str(d.get("ip"))))
def vpn_status():
    out = {}
    for what in ("latest-handshakes", "transfer"):
        for l in run("wg", "show", "voidvpn", what).splitlines(): k, *v = l.split(); out.setdefault(k, [0, 0, 0])[0 if len(v) == 1 else slice(1, 3)] = int(v[0]) if len(v) == 1 else [int(x) for x in v]
    return {"peers": out}
LISTS = {"normal": ["https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts"], "strong": ["https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts", "https://big.oisd.nl/domainswild2"], "adult": ["https://raw.githubusercontent.com/StevenBlack/hosts/master/alternates/porn-only/hosts"], "gambling": ["https://raw.githubusercontent.com/StevenBlack/hosts/master/alternates/gambling-only/hosts"]}
def adblock_conf(s, resolv):
    up = {"quad9": ["9.9.9.9", "149.112.112.112"], "router": [ip for ip in re.findall(r"^nameserver\s+(\d+\.\d+\.\d+\.\d+)", resolv, re.M) if not ip.startswith("127.")]}.get(s.get("server")) or ["1.1.1.1", "1.0.0.1"]
    return {"lists": LISTS.get(s.get("level", "normal"), []) + [u for a in s.get("also", []) for u in LISTS.get(a, [])], "allow": s.get("allow", []), "deny": s.get("deny", []), "names": s.get("names", {}), "paused": s.get("paused", 0), "upstream": up}
OURS = Path("/etc/voidcloud/firewall.nft")  # on any other computer than a My Cloud. There /etc/nftables.conf is ours as a whole
def rules(): return OURS if OURS.exists() else Path("/etc/nftables.conf")
def shut(text, rule, tag):
    """A My Cloud refuses everything that is not opened. Elsewhere what we turn on has to be closed for strangers one by one."""
    return [f'\t\t{rule} drop comment "{tag}"'] if "table inet voidcloud {" in text and " dport " in rule else []
def firewall_text(text, on):
    """The firewall rules with exactly the openings the running extras need."""
    lines = [l for l in text.splitlines() if "voidcloud extra" not in l]; at = [i for i, l in enumerate(lines) if "tcp dport" in l and "9001-9099" in l and "accept" in l]
    if len(at) != 1: raise Fail("could not update the firewall rules")
    wall = [l.replace("table inet filter", "table inet voidcloud") for l in VPN_WALL] if "table inet voidcloud {" in text else VPN_WALL
    return "\n".join(lines[:at[0] + 1] + [l for e in sorted(on) for rule in EXTRAS[e][2] for l in (f'\t\tip saddr @private {rule} accept comment "voidcloud extra"', *shut(text, rule, "voidcloud extra"))] + (['\t\tudp dport 51820 accept comment "voidcloud extra"'] if "vpn" in on else []) + lines[at[0] + 1:] + (wall if "vpn" in on else [])) + "\n"
# Ports that apps may ask for in their voidcloud.json. Never one that VoidCloud, or something it can turn on, uses itself.
PANEL = 8443  # VoidCloud's own page for the internet, see door.py
RESERVED = {1900, 1901, 5353, 8200, PANEL, 9091, 41641, 51413, 51820, *range(9000, 9100), *range(19000, 19100)}
def port_ok(port, kind): return type(port) is int and 1024 <= port <= 65535 and port not in RESERVED and kind in ("tcp", "udp")
def app_ports(text, ports):
    """The same rules, with the openings for apps. For the home network, or also for the internet: then slow enough that a flood of strangers can't fill the memory."""
    lines = [l for l in text.splitlines() if "voidcloud app" not in l and "voidcloud game" not in l]; at = next((i for i, l in enumerate(lines) if "tcp dport" in l and "9001-9099" in l and "accept" in l), None)
    if at is None: raise Fail("could not update the firewall rules")
    new = [f'\t\tip saddr @private {p["kind"]} dport {p["port"]} accept comment "voidcloud app"' for p in ports] + [f'\t\t{p["kind"]} dport {p["port"]} ct state new limit rate 60/minute burst 30 packets counter accept comment "voidcloud app"' for p in ports if p.get("out") is True] + [l for p in ports for l in shut(text, f'{p["kind"]} dport {p["port"]}', "voidcloud app")]
    return "\n".join(lines[:at + 1] + new + lines[at + 1:]) + "\n"
def ports():
    """private/ports.json says which ones, see modules/ports.py. Everything in it is checked again here."""
    d = json.loads((DATA / "private/ports.json").read_text()); good = [p for p in d["open"] if port_ok(p["port"], p["kind"])]
    if d.get("panel") is True: good.append({"port": PANEL, "kind": "tcp", "out": True})
    ETC.mkdir(mode=0o755, exist_ok=True); write(ETC / "ports.json", json.dumps(good)); firewall("", False); return {"message": "Ready"}
def heard(b, port, seen):
    """Counts what one packet on the cable says about new connections to this port."""
    if len(b) < 54 or b[12:14] != b"\x08\x00" or b[23] != 6: return
    ip = b[14:]; tcp = ip[(ip[0] & 15) * 4:]
    if len(tcp) < 14 or ip[6] & 31 or ip[7]: return
    src, dst, flags = int.from_bytes(tcp[:2], "big"), int.from_bytes(tcp[2:4], "big"), tcp[13] & 0x17
    if dst == port and flags == 2: seen["came"] += 1; seen["far"] += ipaddress.ip_address(bytes(ip[12:16])).is_global
    elif dst == port and flags == 16: seen["joined"] += 1
    elif src == port and flags == 18: seen["answered"] += 1
    elif src == port and flags & 4: seen["refused"] += 1
def knock(port):
    """Listens at the network cable for a moment, before the firewall, to see whether knocks from outside arrive and get an answer."""
    port = int(port); mine = json.loads((ETC / "ports.json").read_text()) if (ETC / "ports.json").exists() else []
    if not any(p["port"] == port and p.get("out") is True for p in mine): raise Fail("that port is not open to the internet")
    seen = dict.fromkeys(("came", "far", "answered", "joined", "refused"), 0)
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)) as s:
        save("knock-ready", {"port": port}); end = time.monotonic() + 16
        while (left := end - time.monotonic()) > 0:
            s.settimeout(left)
            try: heard(s.recv(200), port, seen)
            except socket.timeout: break
    now = run("nft", "list", "chain", "inet", "voidcloud" if OURS.exists() else "filter", "input", ok=False); return {**seen, "rules": [l.strip() for l in now.splitlines() if str(port) in l]}
def firewall(extra, on):
    lock = open(ETC / "firewall.lock", "w"); fcntl.flock(lock, fcntl.LOCK_EX)  # two changes at once would lose one
    state = ETC / "open.json"; now = set(json.loads(state.read_text())) if state.exists() else set(); now = now | {extra} if on else now - {extra}
    apps = json.loads((ETC / "ports.json").read_text()) if (ETC / "ports.json").exists() else []
    conf = rules(); old = conf.read_text(); text = app_ports(firewall_text(old, now), apps)
    if text != old:
        new = conf.with_name(conf.name + ".new"); new.write_text(text); run("nft", "-c", "-f", str(new)); mode = conf.stat().st_mode & 0o777; new.chmod(mode); new.rename(conf); run("nft", "-f", str(conf))
    write(state, json.dumps(sorted(now)))
def media_user():
    try: pwd.getpwnam("voidmedia")
    except KeyError: run("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent", "--shell", "/usr/sbin/nologin", "voidmedia")
    return pwd.getpwnam("voidmedia").pw_uid, grp.getgrnam("voidmedia").gr_gid
def folder(p, owner=(0, 0)):
    if p.is_symlink() or (p.exists() and not p.is_dir()): raise Fail(f"{p.name} in Shared is not a folder. Rename it first")
    if not p.exists(): p.mkdir(mode=0o755); os.chown(p, *owner)

def configure(extra):
    ETC.mkdir(mode=0o755, exist_ok=True); s = settings().get(extra, {})
    if extra == "netdrive":
        people = drive_people(s.get("people", {}), json.loads((DATA / "private/accounts.json").read_text())); wanted = {unix_name(n): n for n in people}
        for u in pwd.getpwall():
            if re.fullmatch(r"vc[0-9a-f]{12}", u.pw_name) and u.pw_name not in wanted: run("userdel", u.pw_name)
        have = {u.pw_name for u in pwd.getpwall()}
        for u in wanted:
            if u not in have: run("useradd", "--system", "--no-create-home", "--home-dir", "/nonexistent", "--shell", "/usr/sbin/nologin", u)
        for n in people: (DATA / "homes" / n).mkdir(mode=0o700, exist_ok=True)
        write(ETC / "smbpasswd", "".join(f"{u}:{pwd.getpwnam(u).pw_uid}:{'X' * 32}:{people[n]}:[U          ]:LCT-{int(time.time()):08X}:\n" for u, n in wanted.items()))
        write(ETC / "smbusers", "".join(f"!{u} = {n}\n" for u, n in wanted.items())); tm = {n for n in s.get("tm", []) if n in people}; [(DATA / "timemachine" / n).mkdir(mode=0o700, parents=True, exist_ok=True) for n in tm]
        write(ETC / "smb.conf", smb_conf(list(people), tm, mac_ready())); run("testparm", "-s", str(ETC / "smb.conf"), timeout=60)
    elif extra == "torrents":
        me = media_user(); folder(DATA / "files/Downloads", me); d = Path("/var/lib/voidcloud-torrents"); d.mkdir(mode=0o700, exist_ok=True); os.chown(d, *me); f = d / "settings.json"
        if not (re.fullmatch(r"[a-z][a-z0-9-]{1,31}", s.get("user", "")) and re.fullmatch(r"\{[0-9a-f]{40}[A-Za-z0-9]{8}", s.get("hash", ""))): raise Fail("Torrents has no login yet")
        write(f, json.dumps(torrent_conf(json.loads(f.read_text()) if f.exists() else {}, s["user"], s["hash"]), indent=2), owner=me)
    elif extra == "vpn": write(ETC / "vpn.conf", vpn_conf(s))
    elif extra == "tailscale": pass  # everything is set when logging in
    elif extra == "netbird":
        server, key = s.get("server", ""), s.get("key", "")
        if (server and not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d{1,5})?", server)) or (key and not re.fullmatch(r"[A-Za-z0-9-]{20,80}", key)): raise Fail("the server or the key looks wrong")
        write(ETC / "netbird.env", "NB_HOSTNAME=voidcloud\n" + (f"NB_MANAGEMENT_URL={server}\n" if server else "") + (f"NB_SETUP_KEY={key}\n" if key else ""))
    elif extra == "adblock": write(ETC / "adblock.json", json.dumps(adblock_conf(s, Path("/etc/resolv.conf").read_text())), 0o644)
    else:
        _, group = media_user(); folder(DATA / "files/Media"); everything = s.get("all") is True; tv_access(everything, group)
        if everything: TV_ALL.parent.mkdir(mode=0o755, exist_ok=True); write(TV_ALL, f"[Service]\nBindReadOnlyPaths={DATA}/files:/srv/data/tv/Shared\n", 0o644)
        else: TV_ALL.unlink(missing_ok=True)
        run("systemctl", "daemon-reload"); write(ETC / "minidlna.conf", tv_conf(everything), 0o644)
def tv_access(on, group=0):
    """Shared itself is closed to every program. Its group may look inside only while TVs may see all of it."""
    os.chown(DATA / "files", 0, group if on else 0); (DATA / "files").chmod(0o750 if on else 0o700)
def installed(packages): return all("ok installed" in run("dpkg-query", "-W", "-f", "${Status}", p, ok=False) for p in packages)
def extra_on(extra):
    packages, theirs, _ = EXTRAS[extra]; unit = f"voidcloud-{extra}"
    if not installed(packages):
        if theirs: run("systemctl", "mask", *theirs)  # so Debian's own setup of these programs never starts
        apt("update"); apt("-y", "--no-install-recommends", "-o", "Dpkg::Options::=--force-confold", "install", *packages); run("apt-get", "clean", ok=False)
    if extra in OTHERS: fetch(extra)
    save("updates-progress", {"percent": 100, "text": "Starting"}); run("systemctl", "stop", unit, ok=False); configure(extra)
    run("systemctl", "reset-failed", unit, ok=False); run("systemctl", "enable", "--no-reload", unit); run("systemctl", "restart", unit); time.sleep(4)
    if run("systemctl", "is-active", unit, ok=False).strip() != "active": run("systemctl", "disable", "--no-reload", "--now", unit, ok=False); raise Fail("it was installed but did not start. The log below shows why")
    firewall(extra, True); return {"message": "Ready"}
TOOLS = {"node": ["nodejs"], "pip": ["python3-pip"], "kiwix": ["kiwix-tools"], "openssl": ["openssl"], "git": ["git"], "mqtt": ["mosquitto"], "media": ["libfontconfig1", "fonts-dejavu-core"], "steam": ["lib32gcc-s1", "libatomic1", "libpulse0"], "qemu": ["qemu-utils"] + (["qemu-system-x86"] if os.uname().machine == "x86_64" else ["qemu-system-arm", "qemu-efi-aarch64"]), "radicale": ["python3-radicale"], "php": ["php-cli", "php-sqlite3", "php-xml", "php-mbstring", "php-curl", "php-gd", "php-intl", "php-zip", "php-gmp"]}  # what some apps need, see modules/apps.py
def tool(name):
    if shutil.disk_usage("/").free < (1200 if name == "qemu" else 400) << 20: raise Fail("there is too little room on the system disk")
    need = list(TOOLS[name])
    apt("update")
    if name == "mqtt": run("systemctl", "mask", "mosquitto", ok=False)  # Debian would start one that is open to everyone. The app runs its own
    if name == "media": need += sorted((p for p in run("apt-cache", "pkgnames", "libicu").split() if re.fullmatch(r"libicu\d+", p)), key=lambda p: int(p[6:]))[-1:]
    apt("-y", "--no-install-recommends", "-o", "Dpkg::Options::=--force-confold", "install", *need); run("apt-get", "clean", ok=False)
    if not installed(need): raise Fail("it did not install. System, Technical messages says why")
    return {"message": "Ready"}
def usb_for(name):
    """Lets one app use the USB devices an admin chose for it, wherever they are plugged in right now."""
    try: want = json.loads((DATA / f"apps/{name}/usb.json").read_text())["devices"]
    except (OSError, ValueError, KeyError): want = []
    have = [d for d in usb.devices() if d["id"] in want]; paths = [p for d in have for p in usb.nodes(d) if stat.S_ISCHR(os.stat(p).st_mode)]; at = Path(f"/etc/systemd/system/voidapp@{name}.service.d/usb.conf"); groups = []
    for g in ("dialout", "video", "lp", "audio", "plugdev"):
        try: groups.append(grp.getgrnam(g).gr_name)
        except KeyError: pass
    for d in have:
        if d["raw"]: os.chown(d["raw"], -1, grp.getgrnam("voidapp").gr_gid); os.chmod(d["raw"], 0o664)
    try: machines = bool(json.loads((DATA / f"apps/{name}/source.json").read_text()).get("library")) and json.loads((DATA / f"apps/{name}/code/voidcloud.json").read_text()).get("kvm") is True
    except (OSError, ValueError, AttributeError): machines = False
    if machines and os.path.exists("/dev/kvm"):  # the processor's help for virtual machines, only for a ready-made app that asks for it
        paths.append("/dev/kvm")
        try: groups.append(grp.getgrgid(os.stat("/dev/kvm").st_gid).gr_name)
        except KeyError: pass
    new = usb.unit(paths, groups) if paths else ""; old = at.read_text() if at.exists() else ""
    if new != old:
        if new: at.parent.mkdir(exist_ok=True); at.write_text(new)
        else: at.unlink()
        run("systemctl", "daemon-reload")
    return {"changed": new != old, "nodes": paths}
def extra_off(extra):
    run("systemctl", "disable", "--no-reload", "--now", f"voidcloud-{extra}", timeout=120); firewall(extra, False)
    if extra == "netdrive": (ETC / "smbpasswd").unlink(missing_ok=True)
    if extra == "tv": tv_access(False)
    if extra == "vpn": (ETC / "vpn.conf").unlink(missing_ok=True)
    return {"message": "Turned off"}
def extra_apply(extra):
    """New settings for something that is already on."""
    unit = f"voidcloud-{extra}"; live = extra in LIVE
    if not live: run("systemctl", "stop", unit, timeout=120)  # Transmission writes its settings when it stops
    configure(extra); run("systemctl", "reload-or-restart" if live else "restart", unit, timeout=120); return {"message": "Saved"}

LEDS = Path("/sys/class/leds")
def light():
    """The light on the front. The three colours are one light to the system; the kernel does the blinking by itself."""
    s = json.loads((DATA / "private/light.json").read_text()); rgb = [1 if v == 1 else 0 for v in s["rgb"][:3]]; how, at = s["how"], LEDS / "rgb:status"
    if how not in ("off", "steady", "blink", "fast", "drive"): raise Fail("the light can't do that")
    if not at.is_dir(): raise Fail("this box has no light that can be controlled")
    put = lambda name, v: (at / name).write_text(str(v)); put("trigger", "none"); put("brightness", 0)
    if how == "off": return {}
    by = dict(zip(("red", "green", "blue"), rgb)); put("multi_intensity", " ".join(str(by.get(n, 0)) for n in (at / "multi_index").read_text().split())); put("brightness", 1)
    if how == "drive": put("trigger", "disk-activity")
    if how in ("blink", "fast"): ms = 700 if how == "blink" else 150; put("trigger", "timer"); put("delay_on", ms); put("delay_off", ms)
    return {}
# --- a new version of VoidCloud itself ---
KEYS, OWN, SENT = Path("/etc/voidcloud"), Path("/opt/voidcloud"), DATA / "private/release"
def steps(cmd, at, stamp):
    """Runs the installer and passes its steps on to the page. What else it says goes to the journal."""
    p = subprocess.Popen(cmd, cwd=at, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"); said = []
    for l in p.stdout:
        if m := re.fullmatch(r"STEP (\d+) (.+)\n", l): save("release-progress", {"percent": int(m[1]), "text": m[2], **stamp})
        elif not l.startswith("VOIDCLOUD_TOKEN=") and l.strip(): said.append(l.strip()); print(l, end="", flush=True)
    if p.wait(): raise Fail(" ".join(said[-6:])[-600:] or "the installer stopped")
def signed(tar, sig, key):
    if not key.is_file(): return False
    with open(tar, "rb") as f: return subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(key), "-I", "voidcloud", "-n", "voidcloud-update", "-s", str(sig)], stdin=f, capture_output=True).returncode == 0
def release():
    """Installs what the main program received or got from GitHub, but only if it was signed by the makers of VoidCloud (keys/release.pub), or by the computer that this box was set up from."""
    with tempfile.TemporaryDirectory(prefix="voidcloud-", dir="/var/tmp") as t:
        t = Path(t); tar, sig, new = t / "release", t / "signature", t / "new"; new.mkdir()
        shutil.copyfile(SENT, tar); shutil.copyfile(SENT.with_suffix(".sig"), sig); stamp = {"upload": hashlib.sha256(tar.read_bytes()).hexdigest()[:16]}  # from here on nobody else can change it
        try:
            if not any(signed(tar, sig, k) for k in (KEYS / "update.pub", OWN / "keys/release.pub")): raise Fail("this update was not signed by someone who may make updates for this box")
            with tarfile.open(tar) as z: z.extractall(new, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
            about = json.loads((new / "release.json").read_text()); last = KEYS / "update-stamp"
            if about["stamp"] <= (int(last.read_text()) if last.exists() else 0): raise Fail("this update is older than the last one")
            last.write_text(str(about["stamp"])); steps(["sh", "install.sh"], new, stamp); return {"version": about["version"], **stamp}
        except Exception as e: print(repr(e), file=sys.stderr); return {"error": str(e) if isinstance(e, Fail) else f"unexpected problem: {type(e).__name__}", **stamp}
        finally: SENT.unlink(missing_ok=True); SENT.with_suffix(".sig").unlink(missing_ok=True)
def release_back(): steps(["sh", str(OWN / "install.sh"), "back"], "/", {}); return {"version": (OWN / "VERSION").read_text().strip()}
def save(name, data):
    RUN.mkdir(mode=0o755, exist_ok=True); tmp = RUN / f".{name}.new"; tmp.write_text(json.dumps(data)); tmp.chmod(0o644); tmp.rename(RUN / f"{name}.json")
ACTIONS = ((rf"mount-({drives.PART})", mount), (rf"eject-({drives.DRIVE})", eject), (rf"smart-({drives.DRIVE})", smart), (rf"selftest-({drives.DRIVE})", selftest), (r"smart-all", smart_all), (r"updates-check", updates_check), (r"updates-install", updates_install),
           *((rf"extra-{w}-({'|'.join(EXTRAS)})", fn) for w, fn in (("on", extra_on), ("off", extra_off), ("apply", extra_apply))), (rf"tool-({'|'.join(TOOLS)})", tool), (r"usb-([a-z][a-z0-9-]{0,31})", usb_for), (r"ports", ports), (r"knock-([0-9]{4,5})", knock), (r"vpn-status", vpn_status), (r"release", release), (r"release-back", release_back), (r"light", light), (r"squeeze", squeeze), (r"tailscale-status", tailscale_status), (r"tailscale-login", tailscale_login), (r"mesh-forget-(tailscale|netbird)", mesh_forget))
def main(action):
    for rx, fn in ACTIONS:
        if m := re.fullmatch(rx, action):
            (RUN / f"{action}.json").unlink(missing_ok=True) if not action.startswith("smart-") else None
            try: save(action, fn(*m.groups()))
            except Exception as e: save(action, {"error": str(e) if isinstance(e, Fail) else f"unexpected problem: {type(e).__name__}"}); print(repr(e), file=sys.stderr); return 1
            return 0
    print("unknown action", file=sys.stderr); return 2
if __name__ == "__main__": sys.exit(main(sys.argv[1]))
