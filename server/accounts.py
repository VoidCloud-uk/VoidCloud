"""People, passwords and logins.

Logins use a token the page keeps itself, not a cookie: browsers share cookies between all ports of a host, so
every app running on this box would be sent the login cookie of whoever opens it.
"""
import base64, hashlib, hmac, ipaddress, re, secrets, struct, threading, time
from pathlib import Path
import store

MOST_FAR = 40  # wrong passwords an hour from the internet, over all addresses together
NAME, KEEP = re.compile(r"[a-z][a-z0-9-]{1,31}"), 30 * 86400
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()
LETTERS = "abcdefghijkmnpqrstuvwxyz23456789"  # nothing that looks like something else
make = lambda n: "".join(secrets.choice(LETTERS) for _ in range(n))
plain = lambda s: re.sub(r"[\s-]", "", str(s)).lower()
def six(secret, step):
    """The number an authenticator app shows in this half minute (RFC 6238)."""
    d = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest(); at = d[-1] & 15; return f"{(struct.unpack('>I', d[at:at + 4])[0] & 0x7FFFFFFF) % 1000000:06}"
def device(agent):
    """A browser's own description of itself, in words."""
    has = lambda *n: next((name for sign, name in n if sign in agent), ""); where = has(("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Macintosh", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux")); what = has(("Edg", "Edge"), ("OPR", "Opera"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("Chrome", "Chrome"), ("CriOS", "Chrome"), ("Safari", "Safari"))
    return f"{what} on {where}" if what and where else what or where or "Unknown device"


class Refused(Exception):
    def __init__(self, code, msg): super().__init__(msg); self.code = code


class User:
    def __init__(self, name, admin, session): self.name, self.admin, self.session = name, admin, session


def scramble(password, how=None):
    how = how or ("scrypt" if hasattr(hashlib, "scrypt") else "pbkdf2") + "$" + secrets.token_hex(16); kind, salt = how.split("$")[:2]
    raw = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1) if kind == "scrypt" else hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 300_000)
    return f"{kind}${salt}${raw.hex()}"


class Accounts:
    def __init__(self, folder, key):
        """key: the box's own access key, used by the void command and to create the first account."""
        self.dir, self.key, self.lock, self.hashing, self.fails = Path(folder), key.encode(), threading.RLock(), threading.RLock(), {}; self.far = []
        self.listeners = []  # called with (name, password) when someone logs in or gets a new password, for programs that need their own copy
        self.dir.mkdir(mode=0o700, exist_ok=True); self.dir.chmod(0o700); self.users, self.sessions = self._load("accounts"), self._load("sessions"); self.dummy = scramble("nobody")
    def _load(self, n): return store.load(self.dir / f"{n}.json", {})
    def _save(self, n): store.save(self.dir / f"{n}.json", getattr(self, "users" if n == "accounts" else n))
    def first(self): return next((n for n, u in self.users.items() if u["admin"]), None)

    def identify(self, header):
        token = header[7:] if header.startswith("Bearer ") else ""
        if not token: return None
        if hmac.compare_digest(token.encode(), self.key): return User(self.first(), True, "key")
        with self.lock:
            s = self.sessions.get(sha(token)); now = int(time.time())
            if not s or now - s["seen"] > KEEP or s["user"] not in self.users: return None
            if now - s["seen"] > 86400: s["seen"] = now; self._save("sessions")
            return User(s["user"], self.users[s["user"]]["admin"], sha(token))
    def alive(self, user):
        """Is this login still valid? Checked again when a download link is used."""
        return user.session == "key" or (user.session in self.sessions and user.name in self.users)

    def _check(self, name, password):
        with self.hashing:  # one at a time: each check needs 16 MB
            want = self.users.get(name, {}).get("hash", self.dummy); return hmac.compare_digest(scramble(password, want), want) and name in self.users
    def login(self, name, password, ip, code="", agent="", far=False):
        """The token of a new login, or None if the password is right and a code is still needed."""
        if not self.verify(name, password, ip, code): return None
        print(f"{name} logged in from {ip}", flush=True); return self.open(name, ip, agent, far)
    def verify(self, name, password, ip, code=None):
        """code: None if only the password matters. False means that a code is needed."""
        with self.hashing: return self._verify(name, password, ip, code)  # in turn, so many tries at once can't slip past the limit
    def _verify(self, name, password, ip, code):
        now = time.time(); n, until = self.fails.get(ip, (0, 0))
        if until > now: raise Refused(429, f"too many wrong tries. Wait {int(until - now) + 1} seconds")
        far = ipaddress.ip_address(ip).is_global; self.far = [t for t in self.far if t > now - 3600]
        if far and len(self.far) >= MOST_FAR: raise Refused(429, "too many wrong tries from the internet. Try again in an hour, or log in at home")
        def wrong(what):
            if far: self.far.append(now)
            with self.lock:
                n = self.fails.get(ip, (0, 0))[0] + 1; self.fails = {k: v for k, v in self.fails.items() if v[1] > now - 3600}; self.fails[ip] = (n, now + (min(300, 5 * 2 ** (n - 5)) if n >= 5 else 0))
            print(f"failed login for {name[:32]!r} from {ip}", flush=True); raise Refused(403, what)
        if not self._check(name, password[:1000]): wrong("wrong name or password")
        if code is not None and self.users[name].get("two"):
            if not code: return False  # the wrong tries stay counted, or a known password would give endless tries for the code
            if not self.code_ok(name, code): wrong("that code isn't right, or it was used already")
        self.fails.pop(ip, None); self.tell(name, password); return True

    # --- the second step: a code from an authenticator app ---
    def code_ok(self, name, code):
        """Every code works once. The spare ones are for a lost phone."""
        code = plain(code)
        with self.lock:
            two = self.users[name].get("two")
            if not two: return False
            if s := next((s for s in two["spare"] if hmac.compare_digest(s, sha(code))), None): two["spare"].remove(s); self._save("accounts"); return True
            step = self.step(two["secret"], code, two["last"])
            if step: two["last"] = step; self._save("accounts")
            return bool(step)
    @staticmethod
    def step(secret, code, last=0):
        now = int(time.time()) // 30; return next((n for n in (now, now - 1, now + 1) if n > last and hmac.compare_digest(six(secret, n), code)), 0) if re.fullmatch(r"[0-9]{6}", code) else 0
    def two_on(self, name, secret, code):
        step = self.step(secret, plain(code))
        if not step: raise Refused(403, "that code isn't right. Check that the clock of your phone is right, too")
        spare = [make(10) for _ in range(8)]
        with self.lock: self.users[name]["two"] = {"secret": secret, "last": step, "spare": [sha(s) for s in spare]}; self._save("accounts")
        return [s[:5] + "-" + s[5:] for s in spare]
    def two_off(self, name):
        with self.lock: self.users[name].pop("two", None); self._save("accounts")

    # --- passwords for programs, such as a phone's calendar. They open only what they are for, never VoidCloud itself ---
    def add_key(self, name, label):
        secret = make(20)  # 100 bits: nobody can guess that, so it needs no slow scrambling
        with self.lock:
            keys = self.users[name].setdefault("keys", [])
            if len(keys) >= 30: raise Refused(409, "that is a lot of app passwords. Remove one first")
            keys.append({"id": secrets.token_hex(6), "label": label, "hash": sha(secret), "made": int(time.time()), "used": 0}); self._save("accounts")
        return "-".join(secret[i:i + 5] for i in range(0, 20, 5))
    def drop_key(self, name, k):
        with self.lock:
            keys = self.users[name].get("keys", []); left = [x for x in keys if x["id"] != k]
            if len(left) == len(keys): raise Refused(404, "that one is gone already")
            self.users[name]["keys"] = left; self._save("accounts")
    def program(self, header):
        """Who is it, from "Authorization: Basic ..." with an app password? None if it is not one."""
        try: name, _, secret = base64.b64decode(header[6:].strip(), validate=True).decode().partition(":") if header[:6].lower() == "basic " else ("", "", "")
        except ValueError: return None
        name, want = name.strip().lower(), sha(plain(secret)); now = int(time.time())
        with self.lock:
            u = self.users.get(name); k = next((k for k in (u or {}).get("keys", []) if hmac.compare_digest(k["hash"], want)), None)
            if not k: return None
            if now - k["used"] > 86400: k["used"] = now; self._save("accounts")
            return User(name, u["admin"], "app")
    def tell(self, name, password):
        for f in self.listeners:
            try: f(name, password)
            except Exception as e: print("a program could not take over a password:", type(e).__name__, flush=True)  # logging in must still work
    def open(self, name, ip="", agent="", far=False):
        token = secrets.token_urlsafe(32); now = int(time.time())
        with self.lock:
            self.sessions = {k: s for k, s in self.sessions.items() if now - s["seen"] <= KEEP}; self.sessions[sha(token)] = {"user": name, "seen": now, "since": now, "ip": ip, "device": device(agent), "far": far}; self._save("sessions")
        return token
    def devices(self, name, session):
        """Where this person is logged in. The id is a part of the scrambled token, so it opens nothing."""
        with self.lock: return sorted(({"id": k[:16], "device": s.get("device", "Unknown device"), "ip": s.get("ip", ""), "far": s.get("far", False), "since": s.get("since", s["seen"]), "seen": s["seen"], "this": k == session} for k, s in self.sessions.items() if s["user"] == name and time.time() - s["seen"] <= KEEP), key=lambda d: (not d["this"], -d["since"]))
    def close_device(self, name, k):
        full = next((s for s, d in list(self.sessions.items()) if s[:16] == k and d["user"] == name), None)
        if not full: raise Refused(404, "that device is logged out already")
        self.close(session=full)
    def close(self, name=None, session=None, keep=None):
        with self.lock: self.sessions = {k: s for k, s in self.sessions.items() if k == keep or not (k == session or s["user"] == name)}; self._save("sessions")

    @staticmethod
    def good(password):
        if not isinstance(password, str) or not 8 <= len(password) <= 1000: raise Refused(400, "use a password with at least 8 characters")
    def add(self, name, password, admin):
        if not isinstance(name, str) or not NAME.fullmatch(name): raise Refused(400, "names use a-z, 0-9 and -, start with a letter, and have 2 to 32 characters")
        self.good(password); h = scramble(password)
        with self.lock:
            if name in self.users: raise Refused(409, "that name is already used")
            self.users[name] = {"admin": bool(admin), "hash": h, "created": int(time.time())}; self._save("accounts")
        self.tell(name, password)
    def set_password(self, name, password, keep=None):
        self.good(password); h = scramble(password)
        with self.lock: self.users[name]["hash"] = h; self.users[name].pop("keys", None); self._save("accounts"); self.close(name, keep=keep)  # whoever knew the old password may have made app passwords, too
        self.tell(name, password)
    def _not_last(self, name):
        if self.users[name]["admin"] and sum(u["admin"] for u in self.users.values()) == 1: raise Refused(409, "there must always be one admin")
    def set_admin(self, name, admin):
        with self.lock:
            if not admin: self._not_last(name)
            self.users[name]["admin"] = bool(admin); self._save("accounts")
    def remove(self, name):
        with self.lock: self._not_last(name); del self.users[name]; self._save("accounts"); self.close(name)
