"""Song title, artist, album and cover from inside MP3, FLAC, M4A, OGG and Opus files."""
import os, struct

def words(raw):
    """ID3 text: the first byte says how it is written."""
    if not raw: return ""
    code = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}.get(raw[0], "latin-1"); return raw[1:].decode(code, "replace").strip("\0 ").split("\0")[0]
safe7 = lambda b: b[0] << 21 | b[1] << 14 | b[2] << 7 | b[3]

def id3(f, cover):
    out, h = {}, f.read(10)
    if h[:3] != b"ID3": return out
    v, end, f2 = h[3], 10 + safe7(h[6:10]), h[5]; at = 10
    if v >= 3 and f2 & 0x40: n = f.read(4); at += safe7(n) if v == 4 else struct.unpack(">I", n)[0] + 4
    names = {"TT2": "title", "TIT2": "title", "TP1": "artist", "TPE1": "artist", "TAL": "album", "TALB": "album", "TRK": "track", "TRCK": "track"}
    for _ in range(300):
        f.seek(at); h = f.read(6 if v == 2 else 10); head = len(h)
        if head < 6 or not h[:3].isalnum() or at >= end: break
        kind = h[:3 if v == 2 else 4].decode("latin-1"); size = int.from_bytes(h[3:6], "big") if v == 2 else safe7(h[4:8]) if v == 4 else struct.unpack(">I", h[4:8])[0]
        if size <= 0 or at + head + size > end + 10: break
        if kind in names and size < 5000: out.setdefault(names[kind], words(f.read(size)))
        elif kind in ("PIC", "APIC"):
            out["art"] = True
            if cover and size < 6 << 20:
                raw = f.read(size); raw = raw.replace(b"\xff\0", b"\xff") if f2 & 0x80 else raw; starts = [i for i in (raw.find(b"\xff\xd8\xff"), raw.find(b"\x89PNG\r\n")) if i >= 0]
                if starts: out["cover"] = raw[min(starts):]
        at += head + size
    return out
def comments(raw):
    names, out = {"TITLE": "title", "ARTIST": "artist", "ALBUM": "album", "TRACKNUMBER": "track"}, {}
    at = 4 + struct.unpack("<I", raw[:4])[0]; n = struct.unpack("<I", raw[at:at + 4])[0]; at += 4
    for _ in range(min(n, 500)):
        size = struct.unpack("<I", raw[at:at + 4])[0]; k, _, v = raw[at + 4:at + 4 + min(size, 2000)].decode("utf-8", "replace").partition("="); at += 4 + size
        if k.upper() in names: out.setdefault(names[k.upper()], v.strip())
    return out
def flac(f, cover):
    out, last = {}, False
    f.seek(4)
    while not last:
        h = f.read(4)
        if len(h) < 4: break
        last, kind, size = h[0] >> 7, h[0] & 127, int.from_bytes(h[1:4], "big"); after = f.tell() + size
        if kind == 4 and size < 1 << 20: out.update(comments(f.read(size)))
        elif kind == 6:
            out["art"] = True
            if cover and "cover" not in out:
                r = f.read(size); a = 8 + struct.unpack(">I", r[4:8])[0]; a += 4 + struct.unpack(">I", r[a:a + 4])[0] + 16; out["cover"] = r[a + 4:a + 4 + struct.unpack(">I", r[a:a + 4])[0]]
        f.seek(after)
    return out
def mp4(f, cover):
    f.seek(0, 2); out, todo = {}, [(0, f.tell())]; names = {b"\xa9nam": "title", b"\xa9ART": "artist", b"\xa9alb": "album"}
    for _ in range(400):
        if not todo: break
        at, end = todo.pop(); f.seek(at); h = f.read(16)
        if at >= end or len(h) < 8: continue
        size, kind = struct.unpack(">I4s", h[:8]); head = 8
        if size == 1 and len(h) == 16: size, head = struct.unpack(">Q", h[8:])[0], 16
        if size < 8: continue
        todo.append((at + size, end)); inner = (at + head, at + size)
        if kind in (b"moov", b"udta", b"ilst"): todo.append(inner)
        elif kind == b"meta": todo.append((inner[0] + 4, inner[1]))
        elif kind in names and size < 5000: f.seek(at + 24); out[names[kind]] = f.read(size - 24).decode("utf-8", "replace").strip("\0 ")
        elif kind == b"trkn": f.seek(at + 26); out["track"] = str(int.from_bytes(f.read(2), "big"))
        elif kind == b"covr":
            out["art"] = True
            if cover and size < 6 << 20: f.seek(at + 24); out["cover"] = f.read(size - 24)
    return out
def ogg(f):
    raw = f.read(65536)
    for mark in (b"\x03vorbis", b"OpusTags"):
        if (i := raw.find(mark)) >= 0: return comments(raw[i + len(mark):])
    return {}
def read(path, cover=False):
    """{"title", "artist", "album", "track": number, "art": is there a cover, "cover": its bytes if asked for}. Leaves out what is not known."""
    out, ext = {}, os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as f:
            if ext == ".flac": out = flac(f, cover) if f.read(4) == b"fLaC" else {}
            elif ext in (".m4a", ".mp4"): out = mp4(f, cover)
            elif ext in (".ogg", ".opus"): out = ogg(f)
            elif ext in (".mp3", ".aac"):
                out = id3(f, cover)
                if not out.get("title"):
                    f.seek(max(0, os.fstat(f.fileno()).st_size - 128)); t = f.read(128)
                    if t[:3] == b"TAG": old = {"title": t[3:33], "artist": t[33:63], "album": t[63:93]}; out = {**{k: v.split(b"\0")[0].decode("latin-1").strip() for k, v in old.items()}, **{k: v for k, v in out.items() if v}}
    except (OSError, struct.error, IndexError, ValueError): pass
    n = "".join(c for c in str(out.get("track", "")).split("/")[0] if c in "0123456789")[:4]
    return {**{k: "".join(c for c in out[k] if c >= " ")[:300] for k in ("title", "artist", "album") if out.get(k)}, "track": int(n or 0), "art": bool(out.get("art")), **({"cover": out["cover"]} if out.get("cover") else {})}
