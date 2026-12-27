"""The media center: finds videos, music and photos in your own and the shared files. Nothing is converted, the CPU is too slow."""
import bisect, hashlib, io, json, os, re, secrets, struct, threading, time
import covers, tags
import store
from core import INLINE, Cached, Error, Module, route

KINDS = {"video": "mp4 m4v webm mkv mov avi wmv ts m2ts mpg mpeg flv", "music": "mp3 m4a ogg opus flac wav aac wma", "photos": "jpg jpeg png gif webp heic heif avif"}
KIND = {"." + x: k for k, v in KINDS.items() for x in v.split()}

BESIDE = ("cover.jpg", "folder.jpg", "front.jpg", "cover.png", "Cover.jpg", "Folder.jpg")


def exif_thumb(raw):
    """The small picture cameras put inside a photo, turned the right way up. None if there is none."""
    at = 2
    while raw[:2] == b"\xff\xd8" and at + 4 <= len(raw) and raw[at] == 0xFF and raw[at + 1] not in (0xD9, 0xDA):
        size = struct.unpack(">H", raw[at + 2:at + 4])[0]; part = raw[at + 4:at + 2 + size]
        if raw[at + 1] == 0xE1 and part[:6] == b"Exif\0\0":
            start = part.find(b"\xff\xd8\xff", 6); end = part.rfind(b"\xff\xd9")
            if start < 0 or end < start: return None
            t = part[6:]; turn = 1
            try:
                e = "<" if t[:2] == b"II" else ">"; first = struct.unpack(e + "I", t[4:8])[0]
                for i in range(struct.unpack(e + "H", t[first:first + 2])[0]):
                    tag, _, _, v = struct.unpack(e + "HHIH", t[first + 2 + 12 * i:first + 12 + 12 * i])
                    if tag == 0x112 and 1 <= v <= 8: turn = v
            except struct.error: pass
            note = b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01" + struct.pack(">HH", turn, 0) + b"\0\0\0\0"
            return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(note) + 2) + note + part[start + 2:end + 2]
        at += 2 + size
    return None
def to_vtt(raw):
    try: t = raw.decode("utf-8-sig")
    except UnicodeDecodeError: t = raw.decode("latin-1")
    t = t.replace("\r\n", "\n")
    return (t if t.startswith("WEBVTT") else "WEBVTT\n\n" + re.sub(r"(\d\d:\d\d:\d\d),(\d{3})", r"\1.\2", t)).encode()


def exif_when(raw):
    """When a photo was taken, as the camera's clock said."""
    at = raw.find(b"Exif\0\0"); t = raw[at + 6:]
    if at < 0: return 0
    e = "<" if t[:2] == b"II" else ">"
    def tags(o): return {struct.unpack(e + "H", t[i:i + 2])[0]: struct.unpack(e + "I", t[i + 8:i + 12])[0] for i in range(o + 2, o + 2 + 12 * min(200, struct.unpack(e + "H", t[o:o + 2])[0]), 12)}
    try:
        first = tags(struct.unpack(e + "I", t[4:8])[0]); more = tags(first[0x8769]) if 0x8769 in first else {}; o = more.get(0x9003) or more.get(0x9004) or first.get(0x132)
        return time.mktime(time.strptime(t[o:o + 19].decode("ascii"), "%Y:%m:%d %H:%M:%S")) if o else 0
    except (struct.error, ValueError, OverflowError): return 0
def film_when(f):
    """When an MP4 or MOV was recorded."""
    f.seek(0, 2); end, at, inside = f.tell(), 0, False
    for _ in range(300):
        f.seek(at); h = f.read(16)
        if len(h) < 16 or at >= end: return 0
        size, kind = struct.unpack(">I4s", h[:8]); size = struct.unpack(">Q", h[8:])[0] if size == 1 else size
        if kind == b"moov": at += 8; inside = True; continue
        if kind == b"mvhd" and inside: d = f.read(16); raw = h[8:] + d; return struct.unpack(">Q", raw[4:12])[0] - 2082844800 if raw[0] == 1 else struct.unpack(">I", raw[4:8])[0] - 2082844800
        if size < 8: return 0
        at += size
    return 0
def name_when(name):
    m = re.search(r"(?<!\d)(20\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)", name); return time.mktime((int(m[1]), int(m[2]), int(m[3]), 12, 0, 0, 0, 0, -1)) if m else 0
def find_when(path):
    """The real date of a photo or video: from inside the file, else from its name. 0 if neither says."""
    ext, when = os.path.splitext(path)[1].lower(), 0
    try:
        with open(path, "rb") as f: when = exif_when(f.read(72_000)) if ext in (".jpg", ".jpeg") else film_when(f) if ext in (".mp4", ".m4v", ".mov") else 0
    except (OSError, struct.error): pass
    good = lambda w: 315532800 < w < time.time() + 86400
    return int(when) if good(when) else int(w) if good(w := name_when(os.path.basename(path))) else 0
def guess_dates(dated, undated):
    """Cameras number their files. One without a date gets it from the nearest number in the same folder."""
    split = lambda x: (m := re.fullmatch(r"(.*?)([0-9]{3,6})", x["name"])) and ((x["folder"], m[1]), int(m[2])); rows = {}
    for x in dated:
        if k := split(x): rows.setdefault(k[0], []).append((k[1], x["when"]))
    for row in rows.values(): row.sort()
    for x in undated:
        k = split(x); row = rows.get(k[0]) if k else None
        if not row: continue
        i = bisect.bisect(row, (k[1], 0)); n, when = min(row[max(0, i - 1):i + 1], key=lambda p: abs(p[0] - k[1]))
        if abs(n - k[1]) <= 50: x["when"], x["guess"] = when + k[1] - n, True; x["month"] = month(x["when"])
def month(when): return time.strftime("%Y-%m", time.localtime(when))
def natural(x): return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"([0-9]+)", (x["folder"] + "/" + x["name"]).lower())]


class Media(Module):
    title, order, access = "Photos", 25, "user"
    def start(self):
        private = self.data / "private"; self.seen, self.lock, self.scanning, self.file, self.written = {}, threading.Lock(), threading.Lock(), private / "watched.json", 0; self.watched = store.load(self.file, {})
        self.dates_file, self.queue, self.reader = private / "taken.json", {}, None
        try: self.dates = json.loads(self.dates_file.read_text())
        except (OSError, ValueError): self.dates = {}  # it can always be made again
        self.tags_file, self.lists_file = private / "songs.json", private / "playlists.json"; self.lists = store.load(self.lists_file, {})
        try: self.songs = json.loads(self.tags_file.read_text())
        except (OSError, ValueError): self.songs = {}
        self.fav_file = private / "favourites.json"; self.favs = store.load(self.fav_file, {})
        self.covers = covers.Covers(private, not getattr(self.box, "offline", False), self.files_changed)
        self.small = private / "small"; self.small.mkdir(mode=0o700, exist_ok=True)
        for f in sorted(self.small.iterdir(), key=lambda f: -f.stat().st_mtime)[20000:]: f.unlink()
    def files(self): return self.cloud.module("files")
    def files_changed(self): self.seen = {}
    def scan(self, user, place, fresh=False):
        """Everything playable in one place, as (sort key, item). A list older than 15 seconds is still used, while a new one is made."""
        root, key = self.files().space(user, place); old = self.seen.get(key); age = time.time() - old[0] if old else 1e9
        if old and age < (3 if fresh else 15): return old[1]
        if old and not fresh and age < 3600:
            if not self.scanning.locked(): threading.Thread(target=self.look, args=(root, place, key, time.time()), daemon=True).start()
            return old[1]
        return self.look(root, place, key, time.time())
    def look(self, root, place, key, since):
        with self.scanning:
            seen = self.seen; old = seen.get(key)
            if old and old[0] >= since: return old[1]  # someone else just looked
            began, out, todo, end, whole, there, dated, undated = time.time(), [], [(root, "")], time.time() + 20, True, set(), [], []; bare = []; base = root.relative_to(self.data.resolve()).as_posix() + "/"
            while todo:
                if time.time() > end or len(out) >= 20000: whole = False; break
                d, rel = todo.pop(); songs, beside = [], False
                try:
                    with os.scandir(d) as it:
                        for e in it:
                            if e.name.startswith("."): continue
                            if e.name in BESIDE: beside = True
                            if e.is_dir(follow_symlinks=False): todo.append((e.path, rel + e.name + "/")); continue
                            ext = os.path.splitext(e.name)[1].lower(); kind = KIND.get(ext)
                            if not kind or not e.is_file(follow_symlinks=False): continue
                            s = e.stat(follow_symlinks=False); stamp = int(s.st_mtime); x = {"path": f"{place}/{rel}{e.name}", "name": os.path.splitext(e.name)[0], "folder": rel.rstrip("/"), "kind": kind, "size": s.st_size, "modified": stamp, "play": ext in INLINE, "when": stamp}
                            k = base + rel + e.name; there.add(k)
                            if kind == "music":
                                known = self.songs.get(k); songs.append(x)
                                if known and known[:2] == [stamp, s.st_size]: x.update(known[2])
                                if not known or known[:2] != [stamp, s.st_size] or len(known) < 4: self.queue[k] = (e.path, x)  # 4: read since lengths and years are kept too
                            else:
                                known = self.dates.get(k)
                                if known and known[:2] == [stamp, s.st_size]: x["when"] = known[2] or stamp; (dated if known[2] else undated).append(x)
                                else: self.queue[k] = (e.path, x)
                                x["month"] = month(x["when"])
                            out.append((natural(x), x))
                except OSError: pass
                for x in songs:  # pic: there is a picture for it, though not inside the song. It is also part of its address, so a new one shows at once
                    if x.get("art"): continue
                    if beside: x["pic"] = "1"
                    elif p := self.covers.picture(covers.key(x, x["name"])): x["pic"] = p[:8]
                    else: bare.append((d, x))
            guess_dates(dated, undated)
            if whole:
                with self.lock:
                    for d in (self.dates, self.songs):
                        for k in [k for k in d if k.startswith(base) and k not in there]: del d[k]
            seen[key] = (began, (out, whole))  # into the old dictionary if files changed meanwhile, so it is not used
            if self.queue and not (self.reader and self.reader.is_alive()): self.reader = threading.Thread(target=self.read_dates, daemon=True); self.reader.start()
            elif not self.queue and bare: self.covers.want(bare)
            return out, whole
    def read_dates(self):
        """Look inside new photos and videos for their real date. Once per file, slowly, so nobody notices."""
        saved = time.time()
        while self.queue:
            try: k, (path, x) = self.queue.popitem()
            except KeyError: break
            if x["kind"] == "music":
                t = {a: b for a, b in tags.read(path).items() if b}
                with self.lock: self.songs[k] = [x["modified"], x["size"], t, 1]
                x.update(t); continue
            when = find_when(path)
            with self.lock: self.dates[k] = [x["modified"], x["size"], when]
            if when: x["when"], x["month"] = when, month(when)
            if time.time() - saved > 30: self.save_dates(); saved = time.time()
            time.sleep(.004)
        self.save_dates(); self.files_changed()  # so the ones without a date can be placed between the others
    def save_dates(self):
        for file, d in ((self.dates_file, self.dates), (self.tags_file, self.songs)):
            with self.lock: text = json.dumps(d, separators=(",", ":"))
            try: self.keep(file, text)
            except OSError as e: print("could not save what is in the photos and songs:", e, flush=True)
    @staticmethod
    def keep(file, text):
        store.save(file, text, file.name not in ("taken.json", "songs.json"))  # those can be made again

    def everything(self, req): parts = [self.scan(req.user, p, req.get("fresh") == "1") for p in (("mine", "shared") if req.user.name else ("shared",))]; return [x for items, _ in parts for x in items], all(w for _, w in parts)
    def at(self, user, x): m = self.watched.get(user.name or "", {}).get(x["path"]); x = ({**x, "seen": True} if m[0] >= m[1] else {**x, "at": m[0], "length": m[1]}) if m else x; return {**x, "fav": True} if x["path"] in self.favs.get(user.name or "", {}) else x
    def going(self, user, every): mine = self.watched.get(user.name or "", {}); return [self.at(user, x) for x in sorted((x for _, x in every if x["kind"] == "video" and mine.get(x["path"], [1, 1])[0] < mine.get(x["path"], [1, 1])[1]), key=lambda x: -mine[x["path"]][2])[:6]]
    @route("GET", "/media", access="user")
    def list(self, req):
        kind, words, order, only = req.get("kind", "video"), req.get("q").lower().split(), req.get("sort", "name"), req.get("month")
        if kind not in KINDS: raise Error(404, "no such kind")
        try: skip, most = max(0, int(req.get("skip", "0"))), max(1, min(5000, int(req.get("most", "200"))))
        except ValueError: raise Error(400, "skip and most must be numbers")
        every, whole = self.everything(req); hits = [p for p in every if p[1]["kind"] == kind and all(w in " ".join((p[1]["folder"], p[1]["name"], p[1].get("title", ""), p[1].get("artist", ""), p[1].get("album", ""))).lower() for w in words)]; months = {}
        for _, x in hits:
            if "month" in x: months[x["month"]] = months.get(x["month"], 0) + 1
        if req.get("fav") == "1": mine = self.favs.get(req.user.name or "", {}); hits = [p for p in hits if p[1]["path"] in mine]
        if only: hits = [p for p in hits if p[1].get("month") == only]
        if album := req.get("album"): hits = [p for p in hits if self.album(p[1]) == album]
        hits.sort(key=(lambda p: (p[1].get("track") or 9999, p[0])) if album else (lambda p: (-p[1]["when"], p[1]["path"])) if order == "new" else (lambda p: [int(t) if t.isdecimal() else t for t in re.split(r"(\d+)", (p[1].get("title") or p[1]["name"]).lower())]) if order == "title" else lambda p: p[0])
        return {"items": [self.at(req.user, x) for _, x in hits[skip:skip + most]], "total": len(hits), "going": self.going(req.user, every) if kind == "video" and not words and not skip and not only else [], "counts": {k: sum(x["kind"] == k for _, x in every) for k in KINDS}, "months": sorted(months.items(), reverse=True), "dating": len(self.queue), "whole": whole}
    @route("GET", "/media/recent", access="user")
    def recent(self, req):
        """For the home page: what you were watching, and the newest photos and videos."""
        every, _ = self.everything(req); new = sorted((x for _, x in every if x["kind"] != "music"), key=lambda x: (-x["when"], x["path"]))[:12]
        day, year = time.strftime("%m-%d"), time.strftime("%Y"); then = [x for _, x in every if x["kind"] != "music" and not x.get("guess") and x["month"][5:] == day[:2] and x["month"][:4] < year and time.strftime("%m-%d", time.localtime(x["when"])) == day]
        return {"going": self.going(req.user, every), "new": [self.at(req.user, x) for x in new], "today": [self.at(req.user, x) for x in sorted(then, key=lambda x: -x["when"])[:20]]}
    @route("POST", "/media/favourites", access="user")
    def favourite(self, req):
        """{"paths": [...], "on": true}"""
        d = req.json(); paths = d.get("paths")
        if not req.user.name: raise Error(409, "create an account first")
        if not isinstance(paths, list) or len(paths) > 1000 or not all(isinstance(p, str) and len(p) < 4000 for p in paths) or not isinstance(d.get("on"), bool): raise Error(400, "expected paths and on")
        for p in paths if d["on"] else (): self.files().at(req.user, p)
        with self.lock:
            mine = self.favs.setdefault(req.user.name, {})
            for p in paths: mine.pop(p, None) if not d["on"] else mine.update({p: int(time.time())})
            if len(mine) > 20000: raise Error(409, "that is too many favourites")
            self.keep_favs()
        return {"ok": True}
    def keep_favs(self): store.save(self.fav_file, self.favs)

    # --- small pictures: from inside a photo, or made by the first browser that shows it -----
    def small_file(self, p): s = p.stat(); return self.small / (hashlib.sha256(f"{p.relative_to(self.data.resolve())}|{int(s.st_mtime)}|{s.st_size}".encode(errors="surrogateescape")).hexdigest()[:40] + ".jpg")
    @route("GET", "/media/thumb", access="user")
    def thumb(self, req):
        p = self.files().at(req.user, req.get("path")); t = None
        if not p.is_file(): raise Error(404, "no small picture")
        if p.suffix.lower() in (".jpg", ".jpeg"):
            with open(p, "rb") as f: raw = f.read(72_000); t = exif_thumb(raw) or exif_thumb(raw + f.read(130_000))
        if not t:
            try: t = self.small_file(p).read_bytes()
            except OSError: return b""  # none yet: the browser makes one
        return Cached(t)
    @route("PUT", "/media/thumb", access="user")
    def keep_thumb(self, req):
        p = self.files().at(req.user, req.get("path"))
        if not p.is_file() or KIND.get(p.suffix.lower()) not in ("photos", "video"): raise Error(400, "not a photo or video")
        if not 100 < req.size <= 150_000: raise Error(413, "a small picture has at most 150 KB")
        b = io.BytesIO(); req.save_to(b); raw = b.getvalue()
        if raw[:3] != b"\xff\xd8\xff" or raw[-2:] != b"\xff\xd9": raise Error(400, "expected a JPEG")
        f = self.small_file(p); tmp = f.with_name(f".{f.name}.{threading.get_ident()}"); tmp.write_bytes(raw); os.replace(tmp, f); return {"ok": True}
    @route("GET", "/media/position", access="user")
    def where(self, req): m = self.watched.get(req.user.name or "", {}).get(req.get("path")); return {"at": m[0] if m and m[0] < m[1] else 0}
    @route("GET", "/media/subtitles", access="user")
    def subtitles(self, req):
        """film.srt, film.vtt or film.en.srt next to film.mp4. ?list=1 tells which there are, ?n=1 gives the second one."""
        p = self.files().at(req.user, req.get("path")); found = sorted(f for f in p.parent.iterdir() if f.suffix.lower() in (".srt", ".vtt") and (f.stem == p.stem or f.stem.startswith(p.stem + ".")) and f.is_file() and not f.is_symlink())
        if req.get("list") == "1": return {"subtitles": [f.stem[len(p.stem):].strip(". ") or "Subtitles" for f in found]}
        n = int(req.get("n", "0")) if re.fullmatch(r"\d{0,3}", req.get("n", "0")) else 0
        if n >= len(found) or found[n].stat().st_size > 5 << 20: raise Error(404, "no subtitles")
        return to_vtt(found[n].read_bytes())
    @route("GET", "/media/next", access="user")
    def beside(self, req):
        """The videos before and after this one in its folder."""
        every, _ = self.everything(req); path = req.get("path"); me = next((x for _, x in every if x["path"] == path), None)
        if not me: return {"next": None, "previous": None}
        row = [x for _, x in sorted((p for p in every if p[1]["kind"] == me["kind"] and p[1]["folder"] == me["folder"] and p[1]["path"].split("/")[0] == path.split("/")[0] and p[1]["play"]), key=lambda p: p[0])]; i = next((i for i, x in enumerate(row) if x["path"] == path), None)
        return {"next": self.at(req.user, row[i + 1]) if i is not None and i + 1 < len(row) else None, "previous": self.at(req.user, row[i - 1]) if i else None}

    # --- music -----------------------------------------------------------------
    @staticmethod
    def album(x): return x["path"].split("/")[0] + "/" + x["folder"] + "|" + x.get("album", "")
    @route("GET", "/media/albums", access="user")
    def albums(self, req):
        every, _ = self.everything(req); out = {}
        for _, x in every:
            if x["kind"] == "music": out.setdefault(self.album(x), []).append(x)
        def one(key, songs):
            who = {x.get("artist", "") for x in songs}; first = next((x for x in songs if x.get("art")), None) or next((x for x in songs if x.get("pic")), songs[0])
            return {"id": key, "name": songs[0].get("album") or songs[0]["folder"].split("/")[-1] or "Other songs", "artist": who.pop() if len(who) == 1 else "Various artists", "songs": len(songs), "length": sum(x.get("length", 0) for x in songs), "year": max(x.get("year", 0) for x in songs), "path": first["path"], "modified": first["modified"], "art": bool(first.get("art")), "pic": first.get("pic", "")}
        return {"albums": sorted((one(k, v) for k, v in out.items()), key=lambda a: a["name"].lower())}
    @route("GET", "/media/cover", access="user")
    def cover(self, req):
        """The picture inside a song, cover.jpg next to it, or one that was found."""
        p = self.files().at(req.user, req.get("path"))
        if not p.is_file() or KIND.get(p.suffix.lower()) != "music": raise Error(400, "not a song")
        t = tags.read(str(p), True); raw = t.get("cover", b"")
        for n in BESIDE if not raw else ():
            f = p.parent / n
            if f.is_file() and not f.is_symlink() and f.stat().st_size < 6 << 20: raw = f.read_bytes(); break
        raw = raw or self.covers.read(covers.key(t, p.stem)); return Cached(raw) if raw[:3] == b"\xff\xd8\xff" or raw[:4] == b"\x89PNG" else b""  # none yet: ask again next time
    @route("DELETE", "/media/cover", access="user")
    def wrong_cover(self, req):
        """Takes off a cover that was found, and does not use it again."""
        p = self.files().at(req.user, req.get("path"))
        if not p.is_file() or KIND.get(p.suffix.lower()) != "music": raise Error(400, "not a song")
        self.covers.reject(covers.key(tags.read(str(p)), p.stem)); return {"ok": True}
    @route("GET", "/media/covers")
    def cover_state(self, req): c = self.covers; return {"on": c.on, "found": len({v[1] for v in list(c.found.values()) if v[1]}), "looking": len(c.jobs) + bool(c.thread and c.thread.is_alive())}
    @route("PUT", "/media/covers")
    def cover_switch(self, req):
        """{"on": true} looks for covers of music that has none."""
        on = req.json().get("on")
        if not isinstance(on, bool): raise Error(400, "expected on")
        self.covers.switch(on); self.files_changed(); return self.cover_state(req)
    def mine(self, req, i=None):
        if not req.user.name: raise Error(409, "create an account first")
        all_ = self.lists.setdefault(req.user.name, {})
        if i is not None and i not in all_: raise Error(404, "no such playlist")
        return all_ if i is None else all_[i]
    def songs_in(self, d, old):
        name, paths = d.get("name", old.get("name")), d.get("paths", old.get("paths", []))
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 80 or any(ord(c) < 32 for c in name): raise Error(400, "a playlist needs a name with at most 80 characters")
        if not isinstance(paths, list) or len(paths) > 2000 or not all(isinstance(p, str) and len(p) < 4000 for p in paths): raise Error(400, "a playlist has at most 2000 songs")
        return {"name": name.strip(), "paths": paths}
    @route("GET", "/media/playlists", access="user")
    def playlists(self, req):
        if not req.user.name: return {"playlists": []}
        every, _ = self.everything(req); by = {x["path"]: x for _, x in every if x["kind"] == "music"}
        def covers(paths):  # up to four, each from another album
            out = {}
            for p in paths:
                if p in by and len(out) < 4: x = by[p]; out.setdefault(self.album(x), {k: x[k] for k in ("path", "modified", "pic") if k in x})
            return list(out.values())
        return {"playlists": [{"id": i, "name": l["name"], "songs": len(l["paths"]), "covers": covers(l["paths"])} for i, l in sorted(self.mine(req).items(), key=lambda x: x[1]["name"].lower())]}
    @route("POST", "/media/playlists", access="user")
    def new_list(self, req):
        mine, l = self.mine(req), self.songs_in(req.json(), {})
        if len(mine) >= 200: raise Error(409, "that is too many playlists")
        with self.lock: i = secrets.token_hex(6); mine[i] = l; self.keep(self.lists_file, json.dumps(self.lists)); return {"id": i}
    @route("GET", "/media/playlists/{id}", access="user")
    def one_list(self, req, i): l = self.mine(req, i); every, _ = self.everything(req); by = {x["path"]: x for _, x in every if x["kind"] == "music"}; return {"name": l["name"], "items": [self.at(req.user, by[p]) for p in l["paths"] if p in by], "missing": sum(p not in by for p in l["paths"])}
    @route("PUT", "/media/playlists/{id}", access="user")
    def change_list(self, req, i):
        """{"name", "paths"} replaces, {"add": [...]} puts songs at the end."""
        l, d = self.mine(req, i), req.json()
        with self.lock:
            if isinstance(d.get("add"), list): d["paths"] = l["paths"] + d["add"]
            l.update(self.songs_in(d, l)); self.keep(self.lists_file, json.dumps(self.lists)); return {"ok": True}
    @route("DELETE", "/media/playlists/{id}", access="user")
    def drop_list(self, req, i):
        self.mine(req, i)
        with self.lock: del self.lists[req.user.name][i]; self.keep(self.lists_file, json.dumps(self.lists)); return {"ok": True}
    @route("POST", "/media/position", access="user")
    def position(self, req):
        """Remember how far a video was watched. Forgotten when it is almost finished."""
        d = req.json(); path, at, length = d.get("path"), d.get("at"), d.get("length")
        if not (isinstance(path, str) and len(path) < 4000 and all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x < 1e6 for x in (at, length))): raise Error(400, "expected path, at and length")
        with self.lock:
            mine = self.watched.setdefault(req.user.name or "", {}); mine.pop(path, None)
            if 30 < at < length * .95: mine[path] = [int(at), int(length), int(time.time())]
            elif length > 60 and at >= length * .95: mine[path] = [int(length), int(length), int(time.time())]  # seen
            for old in sorted(mine, key=lambda k: mine[k][2])[:-2000]: del mine[old]
            if d.get("done") is True or time.time() - self.written > 120:  # rarely, to spare the disk
                store.save(self.file, self.watched); self.written = time.time()
        return {"ok": True}
    def people_changed(self):
        with self.lock: self.watched, self.favs, self.lists = ({n: v for n, v in x.items() if n in self.accounts.users} for x in (self.watched, self.favs, self.lists)); self.keep_favs(); self.keep(self.lists_file, json.dumps(self.lists))
