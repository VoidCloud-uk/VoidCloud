"""Video Station: your films, series and home videos, sorted by their names. Posters and .nfo files next to them are used."""
import hashlib, os, re, time
from core import Cached, Error, Module, route

NOISE = re.compile(r"[\[(. _-]+(2160p|1080[pi]|720p|480p|576p|4k|uhd|hdr10?|dv|blu-?ray|bdrip|brrip|web-?dl|web-?rip|webrip|web|hdtv|dvdrip|dvd|remux|x26[45]|h\.?26[45]|hevc|avc|xvid|divx|aac|ac3|dts|ddp?5?|10bit|proper|repack|extended|unrated|multi|internal)\b.*", re.I)
EPISODE = re.compile(r"^(?P<show>.*?)[ ._\-\[(]*(?:s(?P<s>\d{1,2})[ ._-]*e(?P<e>\d{1,3})|(?<!\d)(?P<s2>\d{1,2})x(?P<e2>\d{2,3})(?!\d))(?P<rest>.*)$", re.I)
CAMERA = re.compile(r"^(IMG|VID|MVI|MOV|DSC\w?|PXL|GOPR|GX\d\d|GH\d\d|DJI|P\d{7}|WhatsApp|Screen ?Rec|signal|video|clip)[ _\-\d]|^\d{8}[_-]\d{4,}|^\d{4}-\d\d-\d\d", re.I)
SEASON = re.compile(r"^(?:season|series|staffel|seizoen|saison|s)[ ._-]*(\d{1,2})$", re.I)

def tidy(name):
    """("The Big Film", 2019) from The.Big.Film.2019.1080p.BluRay.x264"""
    n = NOISE.sub("", name); y = (list(re.finditer(r"[\[(. _-]((?:19|20)\d\d)(?=$|[\]). _-])", n)) or [None])[-1]
    if y and y.start() > 0: n = n[:y.start()]
    n = re.sub(r"[._]+", " ", n) if " " not in n.strip() else n.replace("_", " "); return re.sub(r"\s{2,}", " ", n).strip(" -[(.") or name, int(y[1]) if y else 0
def sort(x):
    """What is this video? {"what": "episode", "show", "season", "episode", "label"}, {"what": "film", "label", "year"} or {"what": "home"}"""
    folders = [f for f in x["folder"].split("/") if f]; m = EPISODE.match(x["name"]); inside = SEASON.match(folders[-1]) if folders else None
    if m:
        show = tidy(m["show"])[0] if m["show"].strip(" ._-[(") else ""
        if not show: up = folders[:-1] if inside else folders; show = tidy(up[-1])[0] if up else "Other episodes"
        rest = tidy(m["rest"])[0].strip(" -._]") if m["rest"].strip(" -._])") else ""; return {"what": "episode", "show": show, "season": int(m["s"] or m["s2"]), "episode": int(m["e"] or m["e2"]), "label": rest}
    if inside and len(folders) > 1: n = re.search(r"\d+", x["name"]); return {"what": "episode", "show": tidy(folders[-2])[0], "season": int(inside[1]), "episode": int(n[0][-3:]) if n else 0, "label": tidy(x["name"])[0]}
    label, year = tidy(x["name"])
    if CAMERA.match(x["name"]) or (x["size"] < 150 << 20 and not year and not NOISE.search(x["name"])): return {"what": "home"}
    return {"what": "film", "label": label, "year": year}
def nfo(path):
    """The few things we show from a Kodi .nfo file."""
    try:
        with open(path, "rb") as f: t = f.read(200_000).decode("utf-8", "replace")
    except OSError: return {}
    one = lambda tag, most: (m := re.search(rf"<{tag}>(.*?)</{tag}>", t, re.S)) and re.sub(r"<[^>]*>", "", m[1]).replace("&amp;", "&").replace("&quot;", '"').replace("&apos;", "'").replace("&lt;", "<").replace("&gt;", ">").strip()[:most] or ""
    out = {"title": one("title", 200), "plot": one("plot", 2000), "year": one("year", 4), "rating": one("value", 4) or one("rating", 4), "minutes": one("runtime", 4), "genres": [g.strip()[:40] for g in re.findall(r"<genre>([^<]+)</genre>", t)[:5]], "cast": [a.strip()[:60] for a in re.findall(r"<actor>.*?<name>([^<]+)</name>", t, re.S)[:8]]}; return {k: v for k, v in out.items() if v}

class Video(Module):
    title, order, access = "Videos", 26, "user"
    def start(self): self.known = {}
    def all(self, req):
        media = self.cloud.module("media"); every, _ = media.everything(req); out = []
        for _, x in every:
            if x["kind"] != "video": continue
            k = (x["path"], x["size"]); s = self.known.get(k)
            if s is None:
                if len(self.known) > 20000: self.known = {}
                s = self.known[k] = sort(x)
            out.append({**media.at(req.user, x), **s})
        return out
    @staticmethod
    def key(show): return hashlib.sha256(re.sub(r"[^a-z0-9]", "", show.lower()).encode()).hexdigest()[:12]
    def shows(self, every):
        out = {}
        for x in every:
            if x["what"] == "episode": out.setdefault(self.key(x["show"]), []).append(x)
        for v in out.values(): v.sort(key=lambda x: (x["season"] or 99, x["episode"], x["name"]))
        return out
    def card(self, i, eps):
        after = next((n for n, x in enumerate(eps) if x.get("at")), None); after = next((n for n, x in enumerate(eps) if not x.get("seen")), 0) if after is None else after
        return {"id": i, "label": eps[0]["show"], "path": eps[0]["path"], "modified": eps[0]["modified"], "size": eps[0]["size"], "play": eps[0]["play"], "name": eps[0]["show"], "episodes": len(eps), "seasons": len({x["season"] for x in eps}), "seen": sum(bool(x.get("seen")) for x in eps), "next": eps[after], "added": max(x["modified"] for x in eps)}
    @route("GET", "/video", access="user")
    def list(self, req):
        every = self.all(req); shows = self.shows(every); films = sorted((x for x in every if x["what"] == "film"), key=lambda x: re.sub(r"^(the|a|an) ", "", x["label"].lower())); home = sorted((x for x in every if x["what"] == "home"), key=lambda x: -x["when"]); cards = sorted((self.card(i, e) for i, e in shows.items()), key=lambda c: c["label"].lower())
        new = sorted([{**x, "added": x["modified"]} for x in films] + [c for c in cards], key=lambda x: -x["added"])[:20]; begun = [c["next"] for c in cards if 0 < c["seen"] < c["episodes"] and not c["next"].get("at") and not c["next"].get("seen")]
        going = sorted((x for x in every if x.get("at")), key=lambda x: -self.cloud.module("media").watched.get(req.user.name or "", {}).get(x["path"], [0, 0, 0])[2])[:12]
        return {"going": (going + begun)[:16], "new": new, "films": films[:3000], "shows": cards, "home": home[:20], "homes": len(home), "list": [x for x in every if x.get("fav")][:60]}
    @route("GET", "/video/show/{id}", access="user")
    def show(self, req, i):
        eps = self.shows(self.all(req)).get(i)
        if not eps: raise Error(404, "that series is not here")
        first = self.cloud.module("files").at(req.user, eps[0]["path"]); about = {}
        for d in (first.parent, first.parent.parent):
            if (d / "tvshow.nfo").is_file() and not (d / "tvshow.nfo").is_symlink(): about = nfo(d / "tvshow.nfo"); break
        return {**self.card(i, eps), "about": about, "list": eps}
    @route("GET", "/video/about", access="user")
    def about(self, req):
        p = self.cloud.module("files").at(req.user, req.get("path")); f = p.with_suffix(".nfo"); return {"about": nfo(f) if f.is_file() and not f.is_symlink() else {}}
    @route("GET", "/video/poster", access="user")
    def poster(self, req):
        """film.jpg, film-poster.jpg or poster.jpg next to a film. For a series also in the folder above the season."""
        p = self.cloud.module("files").at(req.user, req.get("path")); show = req.get("show") == "1"
        near = [p.parent / n for n in ("poster.jpg", "folder.jpg", "cover.jpg", "poster.png")]; near += [p.parent.parent / n for n in ("poster.jpg", "folder.jpg", "cover.jpg", "poster.png")] if show and p.parent.name and SEASON.match(p.parent.name) else []
        if not show: near = [p.with_suffix(".jpg"), p.with_name(p.stem + "-poster.jpg"), p.with_suffix(".png")] + near
        for f in near:
            if f.is_file() and not f.is_symlink() and f.stat().st_size < 6 << 20:
                raw = f.read_bytes()
                if raw[:3] == b"\xff\xd8\xff" or raw[:4] == b"\x89PNG": return Cached(raw)
        return Cached(b"")
    @route("POST", "/video/seen", access="user")
    def seen(self, req):
        """{"paths": [...], "on": true}: mark as watched, or not."""
        d, media = req.json(), self.cloud.module("media"); paths = d.get("paths")
        if not isinstance(paths, list) or len(paths) > 1000 or not all(isinstance(p, str) and len(p) < 4000 for p in paths) or not isinstance(d.get("on"), bool): raise Error(400, "expected paths and on")
        with media.lock:
            mine = media.watched.setdefault(req.user.name or "", {})
            for p in paths: mine.pop(p, None) if not d["on"] else mine.update({p: [100, 100, int(time.time())]})
        return {"ok": True}
