#!/usr/bin/env python3
"""Answers the question "where is this website?" for the home network, and says "nowhere" for ads and trackers.
Runs as its own service without any rights. Names are kept as sorted 8-byte numbers, so 200,000 of them need under 2 MB."""
import array, bisect, collections, hashlib, json, os, re, secrets, selectors, signal, socket, struct, sys, threading, time, urllib.request
from pathlib import Path

NAME = re.compile(rb"(?:[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?\.)+[a-z0-9-]*[a-z][a-z0-9-]*")
key = lambda b: int.from_bytes(hashlib.blake2b(b, digest_size=8).digest(), "little")
def line_key(l):
    """One line of a list, in any of the usual forms. A name from a hosts file means only itself, others also everything below them."""
    l = l.split(b"#")[0].strip().lower()
    if not l or l[:1] in b"!@[": return None
    p = l.split()
    if len(p) == 2 and p[0] in (b"0.0.0.0", b"127.0.0.1"): return key(b"=" + p[1]) if NAME.fullmatch(p[1]) and p[1] != b"0.0.0.0" else None
    if len(p) != 1: return None
    n = p[0].removeprefix(b"||").removesuffix(b"^").removeprefix(b"*."); return key(n) if NAME.fullmatch(n) else None

class Names:
    def __init__(self, keys=()): self.a = array.array("Q", sorted(set(keys)))
    def has(self, k): i = bisect.bisect_left(self.a, k); return i < len(self.a) and self.a[i] == k
    def covers(self, name):
        if self.has(key(b"=" + name)): return True
        p = name.split(b"."); return any(self.has(key(b".".join(p[i:]))) for i in range(len(p)))

def question(b):
    """(name, type, the question's bytes) of a DNS message, or None."""
    if len(b) < 17 or b[4:6] != b"\0\1": return None
    at, parts = 12, []
    while at < len(b) and (n := b[at]):
        if n > 63 or at + 1 + n > len(b): return None
        parts.append(b[at + 1:at + 1 + n]); at += 1 + n
    if at + 5 > len(b) or at > 270: return None
    return b".".join(parts).lower(), struct.unpack(">H", b[at + 1:at + 3])[0], b[12:at + 5]
def answer(ask, q, code=0, ip=None):
    """A reply made here. ip: IPv4 bytes, IPv6 bytes or None for "there is nothing of that kind"."""
    rr = b"\xc0\x0c" + struct.pack(">HHIH", 1 if len(ip) == 4 else 28, 1, 60, len(ip)) + ip if ip else b""
    return ask[:2] + bytes((0x80 | ask[2] & 0x79, 0x80 | code)) + struct.pack(">HHHH", 1, 1 if ip else 0, 0, 0) + q + rr
def fit(ask, b, q):
    """Devices that don't say they can take more get at most 512 bytes. They then ask again over TCP."""
    return ask[:2] + bytes((0x82 | ask[2] & 0x79, 0x80)) + b"\0\1\0\0\0\0\0\0" + q if len(b) > 512 and ask[10:12] == b"\0\0" else b
def lifetime(b, q, most=300):
    """How long this answer may be kept."""
    try:
        n, at, low = sum(struct.unpack(">HH", b[6:10])), 12 + len(q), most
        for _ in range(n):
            while b[at] and b[at] < 192: at += 1 + b[at]
            at += 2 if b[at] else 1; ttl, size = struct.unpack(">IH", b[at + 4:at + 10]); at += 10 + size; low = min(low, ttl)
        return low if n else 30
    except (IndexError, struct.error): return 0

class Blocker:
    def __init__(self, conf, state, run, port=53):
        self.conf_file, self.state, self.run_dir, self.port = Path(conf), Path(state), Path(run), port; self.names, self.size, self.updated, self.error, self.busy = Names(), 0, 0, "", False
        self.total = self.blocked = 0; self.hours = collections.OrderedDict(); self.top, self.who, self.recent = collections.Counter(), {}, collections.deque(maxlen=150); self.cache = collections.OrderedDict(); self.waiting, self.asked = {}, {}; self.again = False; self.load()
    def load(self):
        c = json.loads(self.conf_file.read_text()); self.lists, self.paused, self.upstream = c["lists"], c.get("paused", 0), c["upstream"]; self.allow, self.deny = (Names(key(n.encode()) for n in c.get(k, [])) for k in ("allow", "deny")); self.own = {n.encode(): socket.inet_aton(ip) for n, ip in c.get("names", {}).items()}; self.cache.clear(); f = self.state / "names.bin"
        try: about = json.loads((self.state / "about.json").read_text())
        except (OSError, ValueError): about = {}
        if about.get("lists") == self.lists and f.exists() and (not self.names.a or self.updated != about["updated"]): n = Names(); n.a.frombytes(f.read_bytes()); self.names, self.size, self.updated = n, len(n.a), about["updated"]
        elif about.get("lists") != self.lists: self.updated = self.tried = 0
        if not self.lists: self.names, self.size = Names(), 0
    # --- the lists ---
    def fetch(self):
        self.busy = True
        try:
            found = array.array("Q")
            for url in self.lists:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "VoidCloud"}), timeout=60) as r:
                    size = 0
                    for l in r:
                        size += len(l)
                        if size > 60 << 20: raise ValueError("a list is too big")
                        if (k := line_key(l)) is not None: found.append(k)
            if len(found) < 1000: raise ValueError("the lists came back empty")
            last, n = None, Names(); order = sorted(found); del found
            for k in order:
                if k != last: n.a.append(k); last = k
            del order; tmp = self.state / "names.new"; tmp.write_bytes(n.a.tobytes()); os.replace(tmp, self.state / "names.bin"); now = int(time.time()); (self.state / "about.json").write_text(json.dumps({"lists": self.lists, "updated": now})); self.names, self.size, self.updated, self.error = n, len(n.a), now, ""; self.cache.clear()
        except Exception as e: self.error = f"could not get the lists: {getattr(e, 'reason', e)}"; print(self.error, flush=True)
        finally: self.busy, self.tried = False, time.time()
    tried = 0
    def upkeep(self):
        while True:
            now = time.time()
            if self.lists and not self.busy and now - self.updated > 4 * 86400 and now - self.tried > (600 if self.error else 0): self.fetch()
            try: self.report()
            except OSError as e: print("could not save the numbers:", e, flush=True)
            time.sleep(8)
    def report(self):
        d = {"total": self.total, "blocked": self.blocked, "hours": [[h, *v] for h, v in list(self.hours.items())], "top": self.top.most_common(15), "devices": sorted(([ip, *v] for ip, v in list(self.who.items())), key=lambda x: -x[1])[:40], "recent": list(self.recent)[::-1], "names": self.size, "updated": self.updated, "error": self.error, "busy": self.busy, "paused": self.paused if self.paused > time.time() else 0}
        tmp = self.run_dir / ".stats.new"; tmp.write_text(json.dumps(d)); os.replace(tmp, self.run_dir / "stats.json")
    # --- answering ---
    def count(self, ip, name, stopped):
        h = int(time.time()) // 3600 * 3600; self.total += 1; v = self.hours.setdefault(h, [0, 0]); v[0] += 1; w = self.who.setdefault(ip, [0, 0]) if ip in self.who or len(self.who) < 300 else [0, 0]; w[0] += 1
        if len(self.hours) > 24: self.hours.popitem(last=False)
        if stopped:
            self.blocked += 1; v[1] += 1; w[1] += 1; t = name.decode("latin-1"); self.top[t] += 1; self.recent.append([int(time.time()), ip, t])
            if len(self.top) > 3000: self.top = collections.Counter(dict(self.top.most_common(1000)))
    def here(self, b, got, ip):
        """The answer if it can be given at once, or None. Blocked names are 0.0.0.0, which every device understands as "not there"."""
        name, kind, q = got
        if name in self.own: return answer(b, q, 0, self.own[name] if kind == 1 else None)
        if name == b"use-application-dns.net": return answer(b, q, 3)  # asks Firefox to use this box, too
        stop = self.paused < time.time() and (self.deny.covers(name) or (self.names.covers(name) and not self.allow.covers(name))); self.count(ip, name, stop)
        if stop: return answer(b, q, 0, {1: bytes(4), 28: bytes(16)}.get(kind))
        if (c := self.cache.get(q.lower())) and c[0] > time.monotonic(): return fit(b, b[:2] + c[1][2:12] + q + c[1][12 + len(q):], q)
    def ask_on(self, b, got, back):
        q = got[2].lower()
        if q in self.waiting: self.waiting[q]["back"].append((b, got[2], back)); return  # the same question is already on its way. This also ends loops
        if len(self.waiting) > 400: return
        self.waiting[q] = {"back": [(b, got[2], back)], "at": time.monotonic(), "try": 0, "id": None}; self.send_on(q)
    def send_on(self, q):
        w = self.waiting[q]; self.asked.pop(w["id"], None); i = secrets.token_bytes(2)
        while i in self.asked: i = secrets.token_bytes(2)
        w.update(id=i, sent=time.monotonic()); self.asked[i] = q
        try: self.out[w["try"] % len(self.out)].send(i + b"\x01\0\0\1\0\0\0\0\0\1" + q + b"\0\0\x29\x04\xd0\0\0\0\0\0\0")
        except OSError: pass
        w["try"] += 1
    def came_back(self, s):
        try: b = s.recv(4096)
        except OSError: return
        q = self.asked.get(b[:2]); got = question(b)
        if not q or not got or got[2].lower() != q: return
        del self.asked[b[:2]]; w = self.waiting.pop(q); keep = 0 if b[2] & 2 or b[3] & 15 not in (0, 3) else lifetime(b, q)
        if keep:
            self.cache[q] = (time.monotonic() + keep, b)
            if len(self.cache) > 3000: self.cache.popitem(last=False)
        for ask, own, back in w["back"]: self.reply(fit(ask, ask[:2] + b[2:12] + own + b[12 + len(q):], own), back)
    def reply(self, b, back):
        try: self.udp.sendto(b, back)
        except OSError: pass
    def late(self):
        now = time.monotonic()
        for q, w in list(self.waiting.items()):
            if now - w["at"] > 6:
                del self.waiting[q]; self.asked.pop(w["id"], None)
                for ask, own, back in w["back"]: self.reply(answer(ask, own, 2), back)
            elif now - w["sent"] > 1.2: self.send_on(q)
    def connect(self):
        self.out = []
        for ip in self.upstream: s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect((ip, 53) if isinstance(ip, str) else tuple(ip)); s.setblocking(False); self.out.append(s)
    def tcp_guest(self, c, ip):
        """Big answers come over TCP. Rare, so one short thread each."""
        def whole(s, n):
            b = b""
            while len(b) < n:
                if not (x := s.recv(n - len(b))): raise OSError("cut short")
                b += x
            return b
        with c:
            try:
                c.settimeout(8)
                while True:
                    raw = whole(c, struct.unpack(">H", whole(c, 2))[0]); got = question(raw)
                    if not got: return
                    a = self.here(raw, got, ip)
                    if not a or len(a) < 12 or a[2] & 2:
                        up = self.upstream[0]
                        with socket.create_connection((up, 53) if isinstance(up, str) else tuple(up), 6) as s: s.sendall(struct.pack(">H", len(raw)) + raw); a = whole(s, struct.unpack(">H", whole(s, 2))[0])
                    c.sendall(struct.pack(">H", len(a)) + a)
            except (OSError, struct.error): pass
            finally: self.guests.release()
    def serve(self):
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.udp.bind(("0.0.0.0", self.port)); self.port = self.udp.getsockname()[1]; self.udp.setblocking(False); t = socket.socket(); t.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); t.bind(("0.0.0.0", self.port)); t.listen(16); t.setblocking(False); self.guests = threading.BoundedSemaphore(16)
        sel = selectors.DefaultSelector(); sel.register(self.udp, 1); sel.register(t, 1); self.connect(); [sel.register(s, 1) for s in self.out]; threading.Thread(target=self.upkeep, daemon=True).start(); print("ready", flush=True)
        while True:
            for k, _ in sel.select(.4 if self.waiting else 5):
                s = k.fileobj
                if s is t:
                    try: c, who = t.accept()
                    except OSError: continue
                    if self.guests.acquire(blocking=False): c.setblocking(True); threading.Thread(target=self.tcp_guest, args=(c, who[0]), daemon=True).start()
                    else: c.close()
                elif s is self.udp:
                    for _ in range(40):
                        try: b, who = s.recvfrom(4096)
                        except OSError: break
                        if not (got := question(b)) or b[2] & 0x80: continue
                        if a := self.here(b, got, who[0]): self.reply(a, who)
                        else: self.ask_on(b, got, who)
                else: self.came_back(s)
            if self.waiting: self.late()
            if self.again:
                self.again = False
                try:
                    old = self.upstream; self.load()
                    if old != self.upstream: [(sel.unregister(s), s.close()) for s in self.out]; self.connect(); [sel.register(s, 1) for s in self.out]
                except (OSError, ValueError, KeyError) as e: print("kept the old settings:", e, flush=True)

if __name__ == "__main__":
    b = Blocker("/etc/voidcloud-extras/adblock.json", os.environ["STATE_DIRECTORY"], os.environ["RUNTIME_DIRECTORY"]); signal.signal(signal.SIGHUP, lambda *a: setattr(b, "again", True)); b.serve()
