#!/usr/bin/env python3
"""Gives this version of VoidCloud to every computer that runs it:   python3 tools/release.py
For the makers. It packs server/, signs it with the key in .voidcloud-key and puts it under the tag "release" on GitHub, where
VoidCloud looks for new versions by itself. First raise server/VERSION, write in server/NEWS.json what is new, commit and push."""
import ast, hashlib, io, json, os, re, subprocess, sys, tarfile, tempfile, time
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent; KEY = Path(os.environ.get("VOIDCLOUD_SIGNING_KEY", HERE / ".voidcloud-key"))
SKIP = {".git", "node_modules", "__pycache__", ".DS_Store", ".venv", "venv"}

def number(v): return tuple(int(x) for x in re.findall(r"\d+", v))

def check():
    """Looks for mistakes before anything is sent. Returns the version and a fingerprint of all its files."""
    h = hashlib.sha256(); at = HERE / "server"
    for p in sorted(at.rglob("*")):
        r = p.relative_to(at)
        if SKIP & set(r.parts) or not p.is_file(): continue
        b = p.read_bytes(); h.update(f"{r.as_posix()}\0{len(b)}\0".encode() + b)
        try: ast.parse(b) if p.suffix == ".py" else json.loads(b) if p.suffix == ".json" else None
        except (SyntaxError, ValueError) as e: sys.exit(f"Nothing was sent, because server/{r} has a mistake: {e}")
    return (at / "VERSION").read_text().strip(), h.hexdigest()

def pack(folder, skip=SKIP, more={}):
    def keep(i):
        if skip & set(i.name.split("/")): return None
        if "node_modules/.bin/" in i.name: return None
        if not (i.isdir() or i.isreg()): sys.exit(f"links can't be uploaded: {i.name}")
        i.uid = i.gid = 0; i.uname = i.gname = ""; return i
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as t:
        t.add(folder, ".", filter=keep)
        for n, d in more.items(): i = tarfile.TarInfo(n); i.size, i.mode, i.mtime = len(d), 0o644, int(time.time()); t.addfile(i, io.BytesIO(d))
    return b.getvalue()

def git(*a, data=None, ok=True):
    p = subprocess.run(["git", "-C", str(HERE), *a], input=data, capture_output=True)
    if ok and p.returncode: sys.exit(f"git {a[0]} did not work: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout.decode(errors="replace").strip()

def sign(data):
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "release"; f.write_bytes(data); p = subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(KEY), "-n", "voidcloud-update", str(f)], stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if p.returncode: sys.exit("The version could not be signed: " + p.stderr.strip())
        s = Path(str(f) + ".sig"); known = HERE / "server/keys/release.pub"
        with open(f, "rb") as i: p = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(known), "-I", "voidcloud", "-n", "voidcloud-update", "-s", str(s)], stdin=i, capture_output=True)
        if p.returncode: sys.exit("Boxes would refuse this: the key on this Mac does not belong to server/keys/release.pub.")
        return s.read_bytes()

def publish():
    """The tag "release", which moves with every version, holds the packed version, its signature and what is new. See server/releases.py."""
    version, sum_ = check(); new = json.loads((HERE / "server/NEWS.json").read_text())["versions"][0]
    if new["version"] != version: sys.exit(f"server/NEWS.json does not say yet what is new in {version}.")
    if git("status", "--porcelain", "server"): sys.exit("There are changes in server/ that are not committed yet. Commit and push them first.")
    git("fetch", "-q", "origin"); before = git("ls-remote", "origin", "refs/tags/release").split("\t")[0]
    if before: git("fetch", "-q", "--force", "origin", "refs/tags/release:refs/tags/release")
    if git("rev-parse", "HEAD") != git("rev-parse", "-q", "--verify", "refs/remotes/origin/main", ok=False): sys.exit("GitHub does not have this version yet. Push it first.")
    old = json.loads(git("show", before + ":release.json")) if before else {}
    if old.get("sum") == sum_: print(f"{version} is already out."); return
    if number(version) <= number(old.get("version", "0")): sys.exit(f"{old['version']} is already out, and this is {version}. Raise server/VERSION first.")
    about = {"version": version, "sum": sum_, "stamp": time.time_ns() // 1_000_000}; data = pack(HERE / "server", more={"release.json": json.dumps(about).encode()})
    files = {"voidcloud.tar.gz": data, "voidcloud.sig": sign(data), "release.json": json.dumps({**about, "title": new["title"], "points": new["points"]}, indent=1).encode() + b"\n",
             "README.md": b"# VoidCloud, ready for boxes\n\nMade by `tools/release.py`. Boxes look here for a new version. They only install what the makers of VoidCloud signed.\n"}
    tree = git("mktree", data="".join(f"100644 blob {git('hash-object', '-w', '--stdin', data=d)}\t{n}\n" for n, d in sorted(files.items())).encode())
    made = git("commit-tree", tree, *(["-p", before] if before else []), "-m", f"VoidCloud {version}"); git("push", "-q", f"--force-with-lease=refs/tags/release:{before}", "origin", f"{made}:refs/tags/release")
    print(f"VoidCloud {version} is out. Boxes look for it four times a day and install it at night.")

if __name__ == "__main__": publish()
