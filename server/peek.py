"""A look inside documents, tables and archives, without other programs.

look(path) gives {"kind": "words", "blocks": [["h"|"p"|"li", text], ...]}, {"kind": "table", "rows": [[...], ...]} or
{"kind": "archive", "files": [[name, size], ...], "count": n}, each with "whole": is this all of it?
These files come from anywhere and the box is small, so everything has a limit, also what a tiny file unpacks to.
"""
import csv, datetime, io, os, re, zipfile
from pathlib import Path
from xml.etree import ElementTree

XML, BLOCKS, ROWS, COLUMNS, FILES, LIST = 4 << 20, 1500, 300, 40, 2000, 4 << 20
WORDS = {".docx", ".odt", ".pptx", ".odp", ".epub"}; TABLES = {".xlsx", ".ods", ".csv", ".tsv"}; PACKED = {".zip"}
KINDS = WORDS | TABLES | PACKED
class Unreadable(Exception): pass

def look(p):
    p, end = Path(p), Path(p).suffix.lower()
    try:
        if end in (".csv", ".tsv"): return plain_table(p, "\t" if end == ".tsv" else None)
        with opened(p) as z: return {".docx": docx, ".odt": odf, ".odp": odf, ".pptx": pptx, ".epub": epub, ".xlsx": xlsx, ".ods": ods, ".zip": packed}[end](z)
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError, EOFError, NotImplementedError, RuntimeError, IndexError, csv.Error) as e: raise Unreadable("this file can't be read") from e

def opened(p):
    """The list at the end of a zip is read whole by Python, so first see how long it is."""
    with open(p, "rb") as f:
        size = f.seek(0, os.SEEK_END); f.seek(max(0, size - 65_557)); tail = f.read(); at = tail.rfind(b"PK\5\6")
    if at < 0 or len(tail) < at + 22: raise zipfile.BadZipFile("no end")
    if int.from_bytes(tail[at + 12:at + 16], "little") > LIST: raise Unreadable("there is too much in it to show")
    return zipfile.ZipFile(p)

def part(z, name):
    """One XML file from inside, as (tag, element) when each element ends. Too long: it stops there, and z.short is set."""
    with z.open(name) as f: raw = f.read(XML + 1)
    if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw: raw = re.sub(rb"<!DOCTYPE[^>\[]*>", b"", raw[:2000]) + raw[2000:]
    if b"<!ENTITY" in raw: raise ValueError("entities")
    short = len(raw) > XML; reader = ElementTree.XMLPullParser(("end",)); z.short = getattr(z, "short", False) or short
    for i in range(0, min(len(raw), XML), 1 << 16):
        reader.feed(raw[i:min(i + (1 << 16), XML)])
        for _, e in reader.read_events(): yield e.tag.rpartition("}")[2], e
    if not short: reader.close()  # says so when the file is broken off
def attr(e, name): return next((v for k, v in e.attrib.items() if k.rpartition("}")[2] == name), "")
def tidy(s): return re.sub(r"[ \t\r\n]+", " ", s).strip()

class Page:
    """Collects paragraphs until there are enough."""
    def __init__(self): self.blocks, self.whole, self.size = [], True, 0
    def add(self, how, text):
        if not (text := text.strip()): return True
        if len(self.blocks) >= BLOCKS or self.size > 200_000: self.whole = False; return False
        self.blocks.append([how, text[:5000]]); self.size += len(text); return True
    def out(self, z): return {"kind": "words", "blocks": self.blocks, "whole": self.whole and not getattr(z, "short", False)}

def docx(z):
    page = Page()
    for tag, e in part(z, "word/document.xml"):
        if tag != "p": continue
        text, how = [], "p"
        for x in e.iter():
            t = x.tag.rpartition("}")[2]
            if t == "t": text.append(x.text or "")
            elif t in ("tab", "br", "cr"): text.append(" " if t == "tab" else "\n")
            elif t == "pStyle" and re.match(r"(?i)heading|title|kop|titel|berschrift", attr(x, "val")): how = "h"
            elif t == "numPr" and how == "p": how = "li"
        text = "".join(text)
        if how == "p" and 0 < len(text.strip()) < 100 and all(any(x.tag.endswith("}b") and attr(x, "val") not in ("0", "false") for x in r.iter()) for r in e.iter() if r.tag.endswith("}r") and any(x.text and x.text.strip() for x in r.iter())): how = "h"  # a short line in bold is a heading too
        if not page.add(how, text): break
        e.clear()
    return page.out(z)
def odf(z):
    page = Page()
    for tag, e in part(z, "content.xml"):
        if tag in ("p", "h"):
            if not page.add("h" if tag == "h" else "p", "".join(e.itertext())): break
            e.clear()
    return page.out(z)
def pptx(z):
    page = Page(); slides = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[0]))
    for i, name in enumerate(slides, 1):
        if not page.add("h", f"Slide {i}"): break
        for tag, e in part(z, name):
            if tag == "p" and not page.add("p", "".join(x.text or "" for x in e.iter() if x.tag.endswith("}t"))): break
    return page.out(z)
def epub(z):
    """The chapters in the order the book gives."""
    page, root = Page(), next(e.get("full-path") for tag, e in part(z, "META-INF/container.xml") if tag == "rootfile"); names, order = {}, []
    for tag, e in part(z, root):
        if tag == "item": names[e.get("id")] = e.get("href", "")
        elif tag == "itemref": order.append(e.get("idref"))
    base, there = root.rpartition("/")[0], set(z.namelist())
    for i in order:
        name = f"{base}/{names.get(i, '')}".lstrip("/")
        if name not in there: continue
        with z.open(name) as f: html = f.read(1 << 20).decode("utf-8", "replace")
        html = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", "", html)
        for how, text in re.findall(r"(?is)<(h[1-6]|p|li)\b[^>]*>(.*?)</\1>", html):
            if not page.add("h" if how[0] in "hH" else how.lower(), tidy(unescape(re.sub(r"<[^>]*>", "", text)))): return page.out(z)
    return page.out(z)
def unescape(s): import html; return html.unescape(s)

def table(rows, whole):
    """Rows of the same length, without the empty edge."""
    while rows and not any(rows[-1]): rows.pop()
    wide = max((i + 1 for r in rows for i, c in enumerate(r) if c), default=0); return {"kind": "table", "rows": [(r + [""] * wide)[:wide] for r in rows], "whole": whole}
def plain_table(p, by):
    with open(p, "rb") as f: raw = f.read(400_000); whole = not f.read(1)
    if b"\0" in raw[:4000]: raise Unreadable("this file can't be read")
    try: text = raw.decode("utf-8-sig") if whole else raw.decode("utf-8-sig", "ignore")
    except UnicodeDecodeError: text = raw.decode("cp1252", "replace")
    if not by: head = text[:4000]; by = max(",;\t|", key=lambda c: head.count(c)); by = by if by in head else ","
    rows = []
    for r in csv.reader(io.StringIO(text), delimiter=by):
        if len(rows) >= ROWS: whole = False; break
        whole = whole and len(r) <= COLUMNS; rows.append([c[:500] for c in r[:COLUMNS]])
    return table(rows, whole)

def column(ref):
    n = 0
    for c in re.match(r"[A-Z]*", ref)[0]: n = n * 26 + ord(c) - 64
    return n - 1
def date(n, clock):
    d = datetime.datetime(1899, 12, 30) + datetime.timedelta(days=n); return d.strftime("%H:%M" if n < 1 else "%Y-%m-%d %H:%M" if clock and n % 1 else "%Y-%m-%d")
def xlsx(z):
    """The first sheet, with the values Excel worked out last."""
    there, dates, words, rows, whole = set(z.namelist()), set(), [], [], True
    if "xl/styles.xml" in there:  # which styles are dates: Excel keeps a date as a number
        own, inside = {}, False
        for tag, e in part(z, "xl/styles.xml"):
            if tag == "numFmt": own[e.get("numFmtId")] = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", e.get("formatCode", "")).lower()
            elif tag == "cellXfs":
                for i, x in enumerate(e): f = x.get("numFmtId", "0"); (14 <= int(f) <= 22 or re.search(r"[ydh]", own.get(f, ""))) and dates.add(i)
    sheets = sorted((n for n in there if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[0])); need = set()
    for tag, e in part(z, sheets[0]):
        if tag != "row": continue
        if len(rows) >= ROWS: whole = False; break
        at = int(e.get("r") or len(rows) + 1) - 1
        while len(rows) < min(at, ROWS): rows.append([])
        row = []
        for n, c in enumerate(x for x in e if x.tag.endswith("}c")):
            k = column(c.get("r", "")); k = n if k < 0 else k
            if k >= COLUMNS: whole = False; break
            row += [""] * (k + 1 - len(row)); v = next((x.text or "" for x in c if x.tag.endswith("}v")), ""); t = c.get("t", "n")
            if t == "s" and v: need.add(int(v)); row[k] = int(v)
            elif t == "inlineStr": row[k] = "".join(x.text or "" for x in c.iter() if x.tag.endswith("}t"))[:500]
            elif t == "b": row[k] = "TRUE" if v == "1" else "FALSE"
            elif t == "n" and v:
                f = float(v); row[k] = date(f, True) if int(c.get("s") or 0) in dates and 0 <= f < 2_900_000 else str(int(f)) if f == int(f) and abs(f) < 1e15 else f"{f:.10g}"
            else: row[k] = v[:500]
        rows.append(row); e.clear()
    if need and "xl/sharedStrings.xml" in there:
        words, i = {}, 0
        for tag, e in part(z, "xl/sharedStrings.xml"):
            if tag != "si": continue
            if i in need: words[i] = "".join(x.text or "" for x in e.iter() if x.tag.endswith("}t"))[:500]
            i += 1; e.clear()
            if len(words) == len(need): break
        rows = [[words.get(c, "") if isinstance(c, int) else c for c in r] for r in rows]
    out = table(rows, whole and not getattr(z, "short", False)); out["sheets"] = len(sheets); return out
def ods(z):
    rows, whole = [], True
    for tag, e in part(z, "content.xml"):
        if tag == "table": break  # only the first one
        if tag != "table-row": continue
        row = []
        for c in e:
            if not c.tag.endswith("-cell"): continue
            text = "\n".join("".join(p.itertext()) for p in c if p.tag.endswith("}p"))[:500]; row += [text] * min(int(attr(c, "number-columns-repeated") or 1), COLUMNS + 1 - len(row))
            if len(row) > COLUMNS: whole = whole and not text; break
        if any(row) or rows: rows += [row[:COLUMNS]] * min(int(attr(e, "number-rows-repeated") or 1), ROWS + 1 - len(rows) if any(row) else 1)
        e.clear()
        if len(rows) > ROWS: whole = False; rows = rows[:ROWS]; break
    return table(rows, whole and not getattr(z, "short", False))
def packed(z):
    files = [i for i in z.infolist() if not i.is_dir()]; files.sort(key=lambda i: i.filename.lower()); return {"kind": "archive", "files": [[i.filename[:400], i.file_size] for i in files[:FILES]], "count": len(files), "size": sum(i.file_size for i in files), "whole": len(files) <= FILES}
