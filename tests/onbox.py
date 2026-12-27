#!/usr/bin/env python3
"""Tries a VoidCloud that is really installed, on the computer it runs on: sudo python3 tests/onbox.py SERVER_FOLDER
Only for a computer you can throw away: it makes accounts, installs apps, breaks an update on purpose and removes VoidCloud at the end."""
import concurrent.futures, json, os, pathlib, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
SRC = pathlib.Path(sys.argv[1]).resolve(); TOKEN = pathlib.Path("/etc/voidcloud/token").read_text().strip(); began = time.time(); bad = []

def ask(method, path, body=None, token=TOKEN, base="http://127.0.0.1", timeout=120):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Authorization": "Bearer " + token} if token else {}, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x: raw = x.read(); return x.status, json.loads(raw) if x.headers.get_content_type() == "application/json" else raw
    except urllib.error.HTTPError as e: return e.code, e.read()
def sh(cmd, **k): return subprocess.run(cmd, shell=True, capture_output=True, text=True, **k)
def ok(name, good, *more):
    more = "\n".join(map(str, more))
    print(f"{int(time.time() - began):4}s  {'ok   ' if good else 'FAIL '} {name}", flush=True)
    if not good:
        bad.append(name); log = sh("journalctl -n 60 --no-pager -o cat | grep -viE 'reload|getty|runlevel|binfmt'").stdout; print(more, "\n", log); print(f"::error::{name}: {str(more)[-900:]} | {log[-900:]}".replace("\n", "%0A"), flush=True)
    return good
def until(f, seconds=180):
    end = time.time() + seconds; last = None
    while time.time() < end:
        try: last = f()
        except OSError as e: last = None
        if last: return last
        time.sleep(1.5)

c, m = ask("GET", "/modules"); ok("every part of VoidCloud loads", c == 200 and m["modules"] and not m["broken"], m)
c, d = ask("GET", "/system"); ok("it knows this computer", c == 200 and d["version"] == (SRC / "VERSION").read_text().strip() and d["memory_mb"]["total"] > 0, d)
c, d = ask("GET", "/system/services"); ok("the services", c == 200 and {"voidcloud", "voidcloud-firewall"} <= {s["id"] for s in d["services"]} and not [s for s in d["services"] if s["state"] == "failed"], d)
c, d = ask("GET", "/disks"); ok("the drives, and none of them can be ejected", c == 200 and all(x["system"] for x in d["disks"] if any(p["mounted"] for p in x["parts"])), d); print("      ", [(x["name"], x["system"], [(p["name"], p["mounted"]) for p in x["parts"]]) for x in d["disks"]])
for p in ("/overview/today", "/overview/alerts", "/launcher", "/library", "/extras", "/safety", "/care", "/system/release", "/system/updates", "/people", "/panel", "/storage"): c, d = ask("GET", p); ok("GET " + p, c in ((200, 404) if p in ("/storage",) else (200,)), d)
c, d = ask("POST", "/setup", {"name": "ann", "password": "not-a-real-one"}); ok("the first account", c == 200, d); me = d["token"]
ok("a stranger gets nothing", ask("GET", "/system", token="")[0] == 401)
rules = sh("nft list ruleset").stdout; ok("the firewall", "table inet voidcloud" in rules and "voidcloud gate" in rules, rules)
c, d = ask("PUT", "/files?path=mine/hello.txt", {"hello": "there"}, me); ok("a file goes in", c == 200, d); c, d = ask("GET", "/files?path=mine", token=me); ok("and is there", c == 200 and "hello.txt" in json.dumps(d), d)

BIG = {"jellyfin": ("jellyfin", ("jellyfin_credentials",), 400), "gitea": ("gitea", ("gitea",), 400), "code": ("code", ("vscode", "code-server"), 400), "stirling": ("stirling", ("stirling",), 500), "nodered": ("nodered", ("node-red",), 500), "octoprint": ("octoprint", ("octoprint",), 500), "zigbee": ("zigbee", ("zigbee",), 300),
       **{g: (g, ("<title>",), 60) for g in ("paper", "terraria", "factorio", "valheim", "palworld")}, "terminal": ("terminal", ("ttyd", "<title>terminal"), 60), "linux": ("linux", ("<title>linux",), 60)}
GAMES = {"paper": 420, "terraria": 420, "factorio": 300, "valheim": 700, "palworld": 900}
def inside(name, method, path, body=None):
    """What a person does on the page of an app."""
    e = ask("POST", f"/apps/{name}/enter", {}, me)[1]
    with tempfile.TemporaryDirectory() as t:
        sh(f"curl -sL -o /dev/null -c {t}/jar -b {t}/jar 'http://127.0.0.1:{e['port']}{e['path']}'"); r = sh(f"curl -s --max-time 60 -X {method} -H 'X-App: 1' -b {t}/jar " + (f"-d '{json.dumps(body)}' " if body is not None else "") + f"'http://127.0.0.1:{e['port']}{path}'").stdout
    try: return json.loads(r)
    except ValueError: return {"answer": r[:600]}
def play(name):
    """The game itself: gets its program, makes a world, lets people in, and goes off again without losing anything."""
    s = inside(name, "GET", "/state"); s.get("state") == "agree" and inside(name, "POST", "/agree", {}); now = lambda: inside(name, "GET", "/state")
    s = until(lambda: next((x for x in [now()] if x.get("state") in ("on", "bad")), None), GAMES[name]) or now(); said = lambda: inside(name, "GET", "/messages").get("lines", []); says = lambda: "\n".join([*said()[-40:], "", *[l for l in said() if "xception" in l or "rror" in l][:8]])
    if not ok(f"{name}: people can play", s.get("state") == "on", {**s, "fields": 0} if s else s, says()): return
    ok(f"{name}: its port is open at home", until(lambda: f"dport {s['port']} " in sh("nft list ruleset").stdout, 40), s.get("port"), sh("nft list table inet voidcloud").stdout[-1500:])
    r = inside(name, "POST", "/copies", {}); s = now(); name == "palworld" and print(sh("find /srv/data/voidcloud/apps/palworld/data/server | head -40").stdout); ok(f"{name}: a copy of the world", len(s.get("copies", [])) == 1 and s["copies"][0]["size"] > 1000 or name == "palworld" and "no world yet" in str(r), r, s.get("copies"), says()); ok(f"{name}: it comes back after that", until(lambda: now().get("state") == "on", GAMES[name] // 2), says())
def machine(name):
    r = inside(name, "POST", "/systems", {"name": "test", "system": "debian", "memory": 1024, "cores": 2, "disk": 10, "key": ""}); log = lambda: sh("cat /srv/data/voidcloud/apps/linux/data/systems/test/console.log").stdout
    print("      with the processor's help:", inside(name, "GET", "/state").get("fast")); ok("linux: a system starts and is ready", until(lambda: "this system is ready" in log(), 700), r, inside(name, "GET", "/state"), log()[-1500:]); ok("linux: its terminal is logged in", until(lambda: "root@test" in log(), 60), log()[-600:])
    r = inside(name, "GET", "/screen/?arg=test"); ok("linux: its screen opens", "<html" in str(r).lower() or "<!doctype" in str(r).lower(), r); inside(name, "POST", "/systems/test/power", {"on": False}); ok("linux: it turns off properly", until(lambda: "Power down" in log() or "powered off" in log().lower(), 90), log()[-600:])
def app(name, words, wait=60):
    if name in BIG and not next((a["fits"] for a in shelf["apps"] if a["id"] == name), True): print(f"      {name} is not for this processor"); return
    c, d = ask("POST", f"/library/{name}/install", {"name": name}, me, timeout=400); 
    if not ok(f"{name}: installed", c == 200, d): return
    def there(): a = next(a for a in ask("GET", "/apps")[1]["apps"] if a["name"] == name); return a if a["state"] == "running" else None
    a = until(there, max(wait, 120))
    if not ok(f"{name}: runs", a, sh(f"journalctl -u voidapp@{name} -n 40 --no-pager -o cat").stdout): return
    def page():
        """The way a person gets in: VoidCloud hands out a ticket, and the door gives a cookie for it."""
        e = ask("POST", f"/apps/{name}/enter", {}, me)[1]
        with tempfile.TemporaryDirectory() as t: return sh(f"curl -siL --max-time 20 -A Mozilla/5.0 -H 'Accept: text/html' -c {t}/jar -b {t}/jar 'http://127.0.0.1:{e['port']}{e['path']}'").stdout
    waits = lambda p: "/kit/app.js" in p and name not in (*GAMES, "linux", "zigbee") and name in BIG  # our own page, which is there until the program itself answers
    ok(f"{name}: opens for someone who is logged in", until(lambda: (lambda p: any(w in p for w in words) and not waits(p))(page().lower()), max(wait, BIG.get(name, (0, 0, 0))[2])), page()[-1500:] + sh(f"journalctl -u voidapp@{name} -n 40 --no-pager -o cat").stdout)
    if name == "zigbee": ok("zigbee: it has all its parts and waits for a stick", until(lambda: inside(name, "GET", "/state").get("doing") == "usb", 300), inside(name, "GET", "/state"))
    r = sh(f"curl -sL --max-time 6 http://127.0.0.1:{a['port']}/").stdout.lower()
    if name == "jellyfin": ok("jellyfin: a stranger gets no key", "jellyfin" in r and "accesstoken" not in r, r[:800])  # TVs have to reach it, and log in to Jellyfin itself
    else: ok(f"{name}: a stranger is stopped at the door", "log in" in r or "voidcloud" in r, r[:800])
    if name in GAMES: play(name)
    if name == "linux": machine(name)
    x = sh(f"setpriv --reuid=65534 --regid=65534 --clear-groups curl -s --max-time 4 http://127.0.0.1:{a['port'] + 10000}/"); ok(f"{name}: no way around the door", x.returncode != 0, x.stdout[:300])
shelf = ask("GET", "/library")[1]; ok("the store is filled from GitHub", len(shelf["apps"]) > 10 and not shelf["error"], shelf.get("error")); print("      not for this computer:", [a["id"] for a in shelf["apps"] if not a["fits"]])
together = concurrent.futures.ThreadPoolExecutor(8); jobs = []
def soon(f, *a): jobs.append(together.submit(f, *a))
def joined():
    for j in jobs: j.result()
    jobs.clear()
FEW = [a[7:].split(",") for a in sys.argv if a.startswith("--only=")]  # just these apps, for the tests of the apps project
if FEW:
    for a in FEW[0]: soon(app, *BIG[a])
    joined(); print(f"These did not work: {', '.join(bad)}" if bad else "Everything works."); sys.exit(bool(bad))
for a in (("radio", ("<title>radio",)), ("ntfy", ("ntfy web",)), ("navidrome", ("<title>navidrome",))): soon(app, *a)
if "--quick" not in sys.argv:
    def tool(t):
        ask("POST", "/tools/" + t); x = until(lambda: next((x for x in ask("GET", "/tools")[1]["tools"] if x["id"] == t and (x["ready"] or x.get("error"))), None), 400); ok(f"Debian gives us {t}", x and x["ready"], x)
    tool("php")
    for a in (("dokuwiki", ("dokuwiki",)), ("kanboard", ("kanboard",)), ("freshrss", ("freshrss", "almost there"))): soon(app, *a)
    joined()
    c, d = ask("POST", "/extras/netdrive/on", {}, me); ok("the network drive is being turned on", c == 200, d)
    def drive():
        try: socket.create_connection(("127.0.0.1", 445), 2).close(); return True
        except OSError: return False
    ok("the network drive answers", until(drive, 300), ask("GET", "/extras")[1]); ok("and strangers are kept out of it", until(lambda: "tcp dport 445 drop" in sh("nft list table inet voidcloud").stdout, 60), sh("nft list table inet voidcloud").stdout)

joined(); up = lambda: until(lambda: ask("GET", "/health", token="")[0] == 200, 60)
r = sh("sh install.sh", cwd=SRC, timeout=600); ok("installing it again is an update", r.returncode == 0 and up() and ask("GET", "/system/release")[1]["previous"], r.stdout + r.stderr); ok("the account is still there", ask("GET", "/system", token=me)[0] == 200)
with tempfile.TemporaryDirectory(dir="/var/tmp") as t:
    sick = pathlib.Path(t) / "sick"; shutil.copytree(SRC, sick); (sick / "core.py").write_text("this is not Python\n"); r = sh("sh install.sh", cwd=sick, timeout=600)
    ok("a broken version is refused, and the one before comes back", r.returncode != 0 and up() and "previous version is running again" in r.stderr, r.stdout + r.stderr)
r = sh("sh /opt/voidcloud/install.sh back" if pathlib.Path("/opt/voidcloud.old").is_dir() else "true", timeout=300); ok("going back", r.returncode == 0 and up(), r.stdout + r.stderr)
r = sh("systemctl restart nftables; sleep 2; nft list ruleset"); ok("the firewall survives a restart of Debian's own", "table inet voidcloud" in r.stdout and "voidcloud gate" in r.stdout, r.stdout + r.stderr); sh("systemctl reload nftables; sleep 1"); ok("and its reload", "voidcloud gate" in sh("nft list ruleset").stdout)
r = sh("voidcloud link"); ok("voidcloud link", TOKEN in r.stdout, r.stderr)
r = sh("voidcloud remove --yes"); left = sh("systemctl list-units --all --plain --no-legend 'voidcloud*' 'voidapp@*' | grep -w active; ls -d /opt/voidcloud* /etc/voidcloud* /etc/systemd/system/void* 2>/dev/null").stdout.strip()
ok("taking it off again", r.returncode == 0 and not left and "voidcloud" not in sh("nft list ruleset").stdout, r.stdout + r.stderr + left); ok("the files stay", any(pathlib.Path("/srv/data/voidcloud").rglob("hello.txt")))
print(f"These did not work: {', '.join(bad)}" if bad else "Everything works."); sys.exit(bool(bad))
