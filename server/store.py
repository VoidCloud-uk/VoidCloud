"""Small JSON files that survive a power cut: written next to the old one, then swapped, with the one before kept as a spare."""
import json, os, shutil, threading

LOCK = threading.Lock()

def save(path, data, spare=True):
    """data: anything JSON can hold, or the finished text. The file is either the old or the new one, never half of it."""
    path = str(path); folder, name = os.path.split(path); tmp = os.path.join(folder, f".{name}.new")
    with LOCK:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: f.write(data if isinstance(data, str) else json.dumps(data, separators=(",", ":"))); f.flush(); os.fsync(f.fileno())
        if spare and os.path.exists(path):
            old = os.path.join(folder, f".{name}.spare")
            try:
                if os.path.exists(old): os.unlink(old)
                os.link(path, old)
            except OSError: pass  # a disk format without links: then without a spare
        os.replace(tmp, path)

def plan_back(folder, files):
    """Older settings, {"name.json": data}, that the next start puts in place. Not now: what runs would write over them."""
    new = os.path.join(str(folder), ".back.new"); shutil.rmtree(new, True); os.mkdir(new, 0o700)
    for n, d in files.items(): save(os.path.join(new, n), d, False)
    to = os.path.join(str(folder), ".back"); shutil.rmtree(to, True); os.replace(new, to)
def put_back(folder):
    """Called before anything is read. If the power goes in the middle, the next start does it again."""
    at = os.path.join(str(folder), ".back")
    if not os.path.isdir(at): return []
    names = sorted(n for n in os.listdir(at) if n.endswith(".json") and n[0] != ".")
    for n in names:
        try:
            with open(os.path.join(at, n), encoding="utf-8") as f: d = json.load(f)
        except (OSError, ValueError) as e: print(f"problem: {n} could not be put back:", e, flush=True); continue
        save(os.path.join(str(folder), n), d)
    if "accounts.json" in names:  # logins from then or now would be a surprise, so everyone logs in once more
        for n in ("sessions.json", ".sessions.json.spare"):
            if os.path.exists(p := os.path.join(str(folder), n)): os.unlink(p)
    shutil.rmtree(at); print("settings put back:", ", ".join(names), flush=True); return names

def load(path, empty):
    """What was saved. If the file is damaged it is set aside, and the spare one is used."""
    path = str(path); folder, name = os.path.split(path); spare = os.path.join(folder, f".{name}.spare"); damaged = False
    for p in (path, spare):
        try:
            with open(p, encoding="utf-8") as f: d = json.load(f)
            if isinstance(d, type(empty)):
                if damaged:
                    save(path, d, False); print(f"problem: {name} was damaged, so the copy from before was used", flush=True)
                return d
        except FileNotFoundError:
            if p == path: return empty  # never saved, or removed on purpose
            continue
        except (OSError, ValueError): pass
        if p == path:
            damaged = True
            try: os.replace(path, os.path.join(folder, f".{name}.damaged"))
            except OSError: pass
    if damaged: print(f"problem: {name} was damaged and there is no copy, so it starts empty", flush=True)
    return empty
