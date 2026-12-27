#!/usr/bin/env python3
"""Tries what people really get, on a computer you can throw away: fromgithub.py new | update
new: get.sh has just installed the published version. update: an older one is installed, and its button Update everything has to bring it here."""
import json, pathlib, subprocess, sys, time, urllib.error, urllib.request
TOKEN = pathlib.Path("/etc/voidcloud/token").read_text().strip()
def ask(method, path, body=None, base="http://127.0.0.1"):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Authorization": "Bearer " + TOKEN} if base[7:10] == "127" else {}, method=method)
    with urllib.request.urlopen(r, timeout=120) as x: return json.loads(x.read())
def until(f, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if r := f(): return r
        except (OSError, ValueError): pass  # it starts anew
        time.sleep(2)
out = until(lambda: ask("GET", "/VoidCloud-uk/VoidCloud/refs/tags/release/release.json", base="https://raw.githubusercontent.com")["version"], 90) or sys.exit("GitHub does not say which version is out"); print("published:", out, flush=True)
here = lambda: ask("GET", "/system/release"); until(here, 60)
if sys.argv[1] == "update":
    print("before:", here()["version"], flush=True); print(ask("POST", "/system/all", {})); seen = []
    def there():
        try: s = ask("GET", "/system/all"); s not in seen and (seen.append(s), print(s, flush=True))
        finally: return here()["version"] == out
    until(there, 500)
r = until(lambda: here()["version"] == out and here(), 30) or here(); print("now:", r["version"], r.get("error"))
sick = subprocess.run("systemctl --failed --plain --no-legend 'void*'", shell=True, capture_output=True, text=True).stdout.strip(); print("failed services:", sick or "none")
store = until(lambda: len(ask("GET", "/library")["apps"]) > 10 and ask("GET", "/library"), 90); print("apps in the store:", len(store["apps"]) if store else 0)
good = r["version"] == out and not sick and store; good or print(subprocess.run("journalctl -n 80 --no-pager -o cat", shell=True, capture_output=True, text=True).stdout); sys.exit(not good)
