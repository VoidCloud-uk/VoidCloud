"""Audio Station: what you played last and most, artists, mixes and lyrics. The songs come from the media module."""
import json, os, random, re, time
import store
from core import Error, Module, route

class Audio(Module):
    title, order, access = "Music", 27, "user"
    def start(self):
        self.file = self.data / "private" / "plays.json"
        self.plays = store.load(self.file, {})
    def songs(self, req): media = self.cloud.module("media"); every, _ = media.everything(req); return [media.at(req.user, x) for _, x in every if x["kind"] == "music"]
    @staticmethod
    def artist(x): return x.get("artist") or "Unknown artist"
    @route("GET", "/audio", access="user")
    def home(self, req):
        songs = self.songs(req); by = {x["path"]: x for x in songs}; mine = {p: v for p, v in self.plays.get(req.user.name or "", {}).items() if p in by}; albums = self.cloud.module("media").albums(req)["albums"]
        return {"count": len(songs), "favourites": sum(bool(x.get("fav")) for x in songs), "last": [by[p] for p in sorted(mine, key=lambda p: -mine[p][1])[:12]], "most": [{**by[p], "times": mine[p][0]} for p in sorted(mine, key=lambda p: (-mine[p][0], -mine[p][1]))[:12] if mine[p][0] > 1], "albums": sorted(albums, key=lambda a: -a["modified"])[:14]}
    @route("GET", "/audio/artists", access="user")
    def artists(self, req):
        out = {}
        for x in self.songs(req): a = out.setdefault(self.artist(x).lower(), {"name": self.artist(x), "songs": 0, "albums": set(), "path": x["path"], "modified": x["modified"], "art": False, "pic": ""}); a["songs"] += 1; a["albums"].add(x.get("album", "")); (x.get("art") and not a["art"] or x.get("pic") and not a["art"] and not a["pic"]) and a.update(path=x["path"], modified=x["modified"], art=bool(x.get("art")), pic=x.get("pic", ""))
        return {"artists": [{**a, "albums": len(a["albums"] - {""})} for _, a in sorted(out.items())]}
    @route("GET", "/audio/artist", access="user")
    def one(self, req): n = req.get("name").lower(); return {"items": sorted((x for x in self.songs(req) if self.artist(x).lower() == n), key=lambda x: (x.get("album", ""), x.get("track") or 999, x["name"]))}
    @route("GET", "/audio/mix", access="user")
    def mix(self, req):
        """80 songs in a random order. kind: all, favourites, most (what you play a lot) or forgotten."""
        songs, kind, mine = self.songs(req), req.get("kind", "all"), self.plays.get(req.user.name or "", {}); now = time.time()
        if kind == "favourites": songs = [x for x in songs if x.get("fav")]
        elif kind == "most": songs = [x for x in songs if mine.get(x["path"], [0])[0] > 1]
        elif kind == "forgotten": songs = [x for x in songs if now - mine.get(x["path"], [0, 0])[1] > 60 * 86400]
        elif kind != "all": raise Error(404, "no such mix")
        return {"items": random.sample(songs, min(80, len(songs)))}
    @route("POST", "/audio/played", access="user")
    def played(self, req):
        p = req.json().get("path"); f = self.cloud.module("files").at(req.user, p if isinstance(p, str) else "")
        if not f.is_file(): raise Error(404, "no such song")
        with self.cloud.module("media").lock:
            mine = self.plays.setdefault(req.user.name or "", {}); n = mine.get(p, [0, 0])[0]; mine[p] = [n + 1, int(time.time())]
            for old in sorted(mine, key=lambda k: mine[k][1])[:-5000]: del mine[old]
            self.cloud.module("media").keep(self.file, json.dumps(self.plays))
        return {"ok": True}
    @route("GET", "/audio/lyrics", access="user")
    def lyrics(self, req):
        """song.lrc or song.txt next to the song: {"lines": [[seconds or null, text], ...]}"""
        p = self.cloud.module("files").at(req.user, req.get("path"))
        for ext in (".lrc", ".txt"):
            f = p.with_suffix(ext)
            if not f.is_file() or f.is_symlink() or f.stat().st_size > 200_000: continue
            out = []
            for l in f.read_bytes().decode("utf-8-sig", "replace").splitlines():
                times = re.findall(r"\[(\d{1,3}):(\d\d(?:\.\d{1,3})?)\]", l); text = re.sub(r"\[[^\]]*\]", "", l).strip() if ext == ".lrc" else l.strip()
                out += [[int(m) * 60 + float(s), text] for m, s in times] if times else [[None, text]] if ext == ".txt" else []
            return {"lines": sorted(out, key=lambda r: r[0]) if ext == ".lrc" else out}
        return {"lines": []}
    def people_changed(self): self.plays = {n: v for n, v in self.plays.items() if n in self.accounts.users}
