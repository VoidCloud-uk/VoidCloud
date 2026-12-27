#!/usr/bin/env python3
"""Starts VoidCloud on the box."""
import os, signal, socket, sys, threading, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from box import Linux
from core import serve
import mdns
os.umask(0o022)
token = Path("/etc/voidcloud/token").read_text().strip()
if len(token) < 32: sys.exit("token is missing or too short")
server = serve(Linux(), "/srv/data/voidcloud", token, ("0.0.0.0", 80)); extras = server.cloud.module("extras")
mdns.Names(os.uname().nodename, extras.announced if extras else list).start()  # http://voidcloud.local
def pulse():
    """Tells the system that VoidCloud still answers. If it hangs for five minutes, the system starts it again."""
    where = os.environ.get("NOTIFY_SOCKET", "")
    while where:
        time.sleep(30)
        try:
            urllib.request.urlopen("http://127.0.0.1/health", timeout=60).close()
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s: s.sendto(b"WATCHDOG=1", "\0" + where[1:] if where[0] == "@" else where)
        except OSError as e: print("the check of VoidCloud itself failed:", e, flush=True)
threading.Thread(target=pulse, daemon=True).start()
plain = threading.excepthook
def caught(a): plain(a); a.exc_type is SystemExit or server.cloud.problems.caught("Background work", a.exc_value)
threading.excepthook = caught
def bye(*_): raise SystemExit
signal.signal(signal.SIGTERM, bye)
try: server.serve_forever()
finally: server.cloud.stop()  # so the next start knows that this one ended on purpose
