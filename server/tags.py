"""Song title, artist, album, year, length and cover from inside MP3, FLAC, M4A, OGG, Opus and WAV files."""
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
    names = {"TT2": "title", "TIT2": "title", "TP1": "artist", "TPE1": "artist", "TAL": "album", "TALB": "album", "TRK": "track", "TRCK": "track", "TYE": "year", "TYER": "year", "TDRC": "year"}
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
    names, out = {"TITLE": "title", "ARTIST": "artist", "ALBUM": "album", "TRACKNUMBER": "track", "DATE": "year", "YEAR": "year"}, {}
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
        if kind == 0 and size >= 18: r = f.read(18); n = int.from_bytes(r[10:18], "big"); rate = n >> 44; out["length"] = (n & (1 << 36) - 1) / rate if rate else 0
        elif kind == 4 and size < 1 << 20: out.update(comments(f.read(size)))
        elif kind == 6:
            out["art"] = True
            if cover and "cover" not in out:
                r = f.read(size); a = 8 + struct.unpack(">I", r[4:8])[0]; a += 4 + struct.unpack(">I", r[a:a + 4])[0] + 16; out["cover"] = r[a + 4:a + 4 + struct.unpack(">I", r[a:a + 4])[0]]
        f.seek(after)
    return out
def mp4(f, cover):
    f.seek(0, 2); out, todo = {}, [(0, f.tell())]; names = {b"\xa9nam": "title", b"\xa9ART": "artist", b"\xa9alb": "album", b"\xa9day": "year"}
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
        elif kind == b"mvhd":
            f.seek(inner[0]); r = f.read(32); rate, n = struct.unpack(">IQ", r[20:32]) if r[0] else struct.unpack(">II", r[12:20]); out["length"] = n / rate if rate else 0
        elif kind == b"trkn": f.seek(at + 26); out["track"] = str(int.from_bytes(f.read(2), "big"))
        elif kind == b"covr":
            out["art"] = True
            if cover and size < 6 << 20: f.seek(at + 24); out["cover"] = f.read(size - 24)
    return out
def ogg(f):
    raw = f.read(65536); f.seek(max(0, os.fstat(f.fileno()).st_size - 65536)); end = f.read(65536); last, more = end.rfind(b"OggS"), {}
    head = raw.find(b"\x01vorbis"); rate = 48000 if b"OpusHead" in raw[:200] else struct.unpack("<I", raw[head + 12:head + 16])[0] if head >= 0 else 0
    if rate and last >= 0 and len(end) >= last + 14: more = {"length": struct.unpack("<Q", end[last + 6:last + 14])[0] / rate}
    for mark in (b"\x03vorbis", b"OpusTags"):
        if (i := raw.find(mark)) >= 0: return {**more, **comments(raw[i + len(mark):])}
    return more
RATES = ((0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320), (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160))
def mp3(f):
    """How long an MP3 plays. Its first frame says how many there are, or else how many bytes a second takes."""
    f.seek(0); h = f.read(10); start = 10 + safe7(h[6:10]) if h[:3] == b"ID3" and len(h) == 10 else 0; f.seek(start); raw = f.read(8192); size = os.fstat(f.fileno()).st_size
    for i in range(len(raw) - 200):
        if raw[i] != 255 or raw[i + 1] & 0xe6 != 0xe2: continue  # layer 3 only
        v, b, r = raw[i + 1] >> 3 & 3, raw[i + 2] >> 4, raw[i + 2] >> 2 & 3
        if v == 1 or r == 3 or not 0 < b < 15: continue
        rate = (44100, 48000, 32000)[r] >> {3: 0, 2: 1, 0: 2}[v]; per = 1152 if v == 3 else 576; kbit = RATES[v != 3][b]
        for mark, at in ((b"Xing", 8), (b"Info", 8), (b"VBRI", 14)):
            if (k := raw.find(mark, i, i + 60)) >= 0 and (mark == b"VBRI" or raw[k + 7] & 1): return struct.unpack(">I", raw[k + at:k + at + 4])[0] * per / rate
        return (size - start - i) / (kbit * 125)
    return 0
def wav(f):
    f.seek(0); raw = f.read(4096); a, d = raw.find(b"fmt "), raw.find(b"data")
    if raw[:4] != b"RIFF" or a < 0 or d < 0: return 0
    each = struct.unpack("<I", raw[a + 16:a + 20])[0]; return min(struct.unpack("<I", raw[d + 4:d + 8])[0], os.fstat(f.fileno()).st_size) / each if each else 0
def read(path, cover=False):
    """{"title", "artist", "album", "track": number, "year": number, "length": seconds, "art": is there a cover, "cover": its bytes if asked for}. Leaves out what is not known."""
    out, ext = {}, os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as f:
            if ext == ".flac": out = flac(f, cover) if f.read(4) == b"fLaC" else {}
            elif ext in (".m4a", ".mp4"): out = mp4(f, cover)
            elif ext in (".ogg", ".opus"): out = ogg(f)
            elif ext == ".wav": out = {"length": wav(f)}
            elif ext in (".mp3", ".aac"):
                out = id3(f, cover)
                if not out.get("title"):
                    f.seek(max(0, os.fstat(f.fileno()).st_size - 128)); t = f.read(128)
                    if t[:3] == b"TAG": old = {"title": t[3:33], "artist": t[33:63], "album": t[63:93]}; out = {**{k: v.split(b"\0")[0].decode("latin-1").strip() for k, v in old.items()}, **{k: v for k, v in out.items() if v}}
                if ext == ".mp3" and not cover: out["length"] = mp3(f)
    except (OSError, struct.error, IndexError, ValueError): pass
    n = "".join(c for c in str(out.get("track", "")).split("/")[0] if c in "0123456789")[:4]
    y = str(out.get("year", ""))
    return {**{k: "".join(c for c in out[k] if c >= " ")[:300] for k in ("title", "artist", "album") if out.get(k)}, "track": int(n or 0), "year": int(y[:4]) if y[:4].isdecimal() and y[:4].isascii() and len(y) >= 4 else 0, "length": round(out["length"]) if 0 < out.get("length", 0) < 1e6 else 0, "art": bool(out.get("art")), **({"cover": out["cover"]} if out.get("cover") else {})}
