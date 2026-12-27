"""Finds covers for music that has none, at MusicBrainz and the Cover Art Archive. Both are free and open. Only names of artists,
albums and songs are sent. A cover is used only if artist and title are really the same, so no album gets a wrong picture."""
import hashlib, json, re, threading, time, unicodedata, urllib.error, urllib.parse, urllib.request
import store

SEARCH, PICTURES = "https://musicbrainz.org/ws/2/", "https://coverartarchive.org/release-group/"
PAUSE, AGAIN, MOST = 1.1, 30 * 86400, 2 << 20  # MusicBrainz allows one question a second
class Away(Exception): """The internet or the service does not answer now."""

EXTRA = re.compile(r"\s*[(\[][^()\[\]]*[)\]]|\s+-\s+(single|ep)$|[\s,-]+(cd|disc|disk)\s*\d+$", re.I); GUEST = re.compile(r"\s+(feat\.?|ft\.?|featuring)\s.*$", re.I)
def bare(t): return EXTRA.sub("", t).strip() or t.strip()
def plain(t):
    """Only letters and digits, without accents: "The Beatles" and "beatles" are the same."""
    t = unicodedata.normalize("NFKD", t.casefold().replace("&", " and ")); return "".join(c for c in re.sub(r"^the\s+", "", t.strip()) if c.isalnum())
def about(x, name):
    """(artist, album, title) of a song, from what is inside the file or from a name like "Artist - Title". None if the artist is not known."""
    artist, album, title = x.get("artist", ""), x.get("album", ""), x.get("title", "")
    if not artist and not album and (m := re.fullmatch(r"(?:\d{1,3}[\s._-]+)?(.+?)\s+-\s+(.+)", name)): artist, title = m[1], title or m[2]
    return (artist, album, "" if album else title or re.sub(r"^\d{1,3}[\s._-]+", "", name)) if artist and artist.lower() != "unknown artist" else None
def key(x, name): a = about(x, name); return "|".join(a).lower() if a else ""


class Covers:
    def __init__(self, folder, live, changed):
        """live: False in the demo and the tests, where nothing may be fetched. changed() is called when there are new covers."""
        self.folder, self.file, self.live, self.changed = folder / "covers", folder / "covers.json", live, changed; self.folder.mkdir(mode=0o700, exist_ok=True)
        d = store.load(self.file, {}); self.on, self.found = d.get("on", True) is True, d.get("found", {})  # key: [when, picture or "", 1 if a person took it off]
        self.lock, self.jobs, self.thread, self.rest = threading.Lock(), {}, None, 0
    def save(self):
        with self.lock: text = json.dumps({"on": self.on, "found": self.found}, separators=(",", ":"))
        store.save(self.file, text)
    def switch(self, on):
        self.on = on; self.save()
        if not on: self.jobs = {}
        else: self.rest = 0
    def picture(self, k): return (self.found.get(k) or (0, ""))[1]
    def read(self, k):
        try: return (self.folder / (p + ".jpg")).read_bytes() if (p := self.picture(k)) else b""
        except OSError: self.found.pop(k, None); return b""
    def reject(self, k):
        """This is the wrong cover: never use it again for these songs."""
        p = self.picture(k)
        if not p: return
        with self.lock:
            for a in [a for a, v in self.found.items() if v[1] == p]: self.found[a] = [int(time.time()), "", 1]
        (self.folder / (p + ".jpg")).unlink(missing_ok=True); self.save(); self.changed()
    def want(self, songs):
        """songs: (folder, song) of everything without a cover. Songs of one album are asked for once."""
        if not (self.on and self.live) or time.time() < self.rest: return
        groups, now = {}, time.time()
        for folder, x in songs:
            a = about(x, x["name"]); k = "|".join(a).lower() if a else ""; old = self.found.get(k)
            if not k: continue
            g = groups.setdefault((folder, a[1].lower()) if a[1] else k, {"about": a, "keys": set(), "who": set()}); g["who"].add(plain(GUEST.sub("", a[0])))
            if not old or not old[1] and len(old) < 3 and now - old[0] > AGAIN: g["keys"].add(k)
        with self.lock:
            self.jobs.update({k: g for k, g in groups.items() if g["keys"]})
            if self.jobs and not (self.thread and self.thread.is_alive()): self.thread = threading.Thread(target=self.work, daemon=True); self.thread.start()
    def work(self):
        fresh = away = 0
        while self.on:
            with self.lock:
                if not self.jobs: break
                k, g = self.jobs.popitem()
            artist, album, title = g["about"]
            try: raw = self.find("Various Artists" if len(g["who"]) > 2 else artist, album, title)
            except Away as e:
                away += 1
                if away > 4: self.rest, self.jobs = time.time() + 1800, {}; print("covers: later again,", e, flush=True); break
                with self.lock: self.jobs.setdefault(k, g)
                time.sleep(PAUSE * 20 * away); continue
            except Exception as e: raw = b""; print(f"covers: {type(e).__name__}: {e}", flush=True)
            away = 0; name = hashlib.sha256(raw).hexdigest()[:20] if raw else ""
            if raw:
                try: (self.folder / (name + ".jpg")).write_bytes(raw)
                except OSError as e: self.rest, self.jobs = time.time() + 3600, {}; print("covers: could not keep one,", e, flush=True); break
            with self.lock: self.found.update({k: [int(time.time()), name] for k in g["keys"]})
            fresh += bool(raw)
            if fresh >= 8: self.save(); self.changed(); fresh = 0  # so they show up while the rest is still being looked for
        self.save()
        if fresh: self.changed()
    # --- the two services ---
    def get(self, url, most):
        for turn in (1, 3, 6):
            time.sleep(PAUSE * turn)
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "VoidCloud"}), timeout=25) as r: raw = r.read(most + 1); return raw if len(raw) <= most else b""
            except urllib.error.HTTPError as e:
                if e.code in (400, 404): return b""
                why = f"error {e.code}"  # 503: too busy
            except OSError as e: why = str(getattr(e, "reason", e))
        raise Away(why)
    def ask(self, kind, words):
        raw = self.get(SEARCH + kind + "?" + urllib.parse.urlencode({"fmt": "json", "limit": 15, "query": words}), 4 << 20)
        try: d = json.loads(raw or b"{}")
        except ValueError: raise Away("an answer that makes no sense")
        return d.get(kind + "s", [])
    def find(self, artist, album, title):
        artist = GUEST.sub("", artist); quoted = lambda t: '"' + re.sub(r'["\\]', " ", t) + '"'; who = plain(artist); full, short = plain(album or title), plain(bare(album or title))
        if not who or not short: return b""
        def theirs(x):
            names = [plain(c.get("name", "")) for c in x.get("artist-credit", []) if isinstance(c, dict)] + [plain(c["artist"].get("name", "")) for c in x.get("artist-credit", []) if isinstance(c, dict) and "artist" in c]
            return who in names or who == plain("".join(c.get("name", "") + c.get("joinphrase", "") for c in x.get("artist-credit", []) if isinstance(c, dict)))
        ids = []
        fits = [g for g in self.ask("release-group", f"releasegroup:{quoted(bare(album or title))} AND artist:{quoted(artist)}") if theirs(g) and plain(bare(g.get("title", ""))) == short]
        fits.sort(key=lambda g: (g.get("primary-type") != ("Album" if album else "Single"), plain(g["title"]) != full, plain(g["title"]) != short, len(g.get("secondary-types") or []))); ids += [g["id"] for g in fits[:3]]
        if not ids and title:  # not a single: the first real album it was on
            on = {}
            for r in self.ask("recording", f"recording:{quoted(bare(title))} AND artist:{quoted(artist)} AND primarytype:album AND status:official"):
                if not theirs(r) or plain(bare(r.get("title", ""))) != short: continue
                for x in r.get("releases", []):
                    g = x.get("release-group", {})
                    if g.get("id") and not g.get("secondary-types"): on[g["id"]] = min(on.get(g["id"], "9"), x.get("date") or "9")
            ids = sorted(on, key=on.get)[:3]
        for i in ids:
            if re.fullmatch(r"[0-9a-f-]{36}", i) and (raw := self.get(f"{PICTURES}{i}/front-500", MOST))[:3] == b"\xff\xd8\xff": return raw
        return b""
