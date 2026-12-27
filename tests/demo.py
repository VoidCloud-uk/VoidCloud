"""Try VoidCloud on this computer with invented numbers. Apps run WITHOUT a sandbox here. Ctrl+C stops it."""
import secrets, shutil, signal, sys, tempfile
from pathlib import Path
P = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(P / "server")); sys.dont_write_bytecode = True; import os; os.environ.setdefault("VOIDCLOUD_APPS", str(P / "apps"))
from box import Demo
from core import serve
data, token, box = Path(tempfile.mkdtemp(prefix="voidcloud-demo-")), secrets.token_urlsafe(24), Demo(); box.files = data / "files"
(data / "files/Photos/Summer 2026").mkdir(parents=True); (data / "files/notes.txt").write_text("hi\n" * 900); (data / "files/data.json").write_text('{"a": [1, 2]}')
def wav(path, seconds=2):
    import math, struct, wave
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i / 3))) for i in range(8000 * seconds)))
for i in range(1, 13): wav(data / f"files/Music/Demo Band/First Album/{i} Song {i}.wav", 2 if i < 3 else 1)
for n in ("Holiday 2026.mp4", "Series/Season 1/Episode 1.mkv", "Series/Season 1/Episode 2.mkv", "Series/Season 1/Episode 10.mkv", "Old recording.avi"): f = data / "files/Media" / n; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b"not a real video" * 9000)
def picture(path, hue, size=(480, 360)):
    import colorsys, struct, zlib
    w, h = size; chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d)); rows = b""
    for y in range(h): a = bytes(int(255 * c) for c in colorsys.hsv_to_rgb((hue + y / h / 6) % 1, .55, .35 + .5 * y / h)); b = bytes(int(c * .55) for c in a); hill = int(w * (.25 + .5 * y / h)); rows += b"\0" + a * (w - hill) + b * hill
    path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))
for i in range(36): picture(data / f"files/IMG_2026{12 - i // 8:02}{28 - i % 8 * 3:02}_1200{i:02}.png", i / 36, (360, 480) if i % 5 == 2 else (480, 360))
import datetime
def song(path, title, artist, album, n, year, hue, seconds):
    """A silent MP3 with everything written inside."""
    art = path.parent / "cover.png"
    if hue is not None and not art.exists(): picture(art, hue, (300, 300))
    frame = lambda k, d: k + len(d).to_bytes(4, "big") + b"\0\0" + d; text = lambda k, s: frame(k, b"\1" + s.encode("utf-16"))
    t = text(b"TIT2", title) + text(b"TPE1", artist) + text(b"TALB", album) + text(b"TRCK", str(n)) + text(b"TYER", str(year)); z = len(t); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"ID3\3\0\0" + bytes(z >> s & 127 for s in (21, 14, 7, 0)) + t + (b"\xff\xfb\x90\0" + b"\0" * 413) * int(seconds * 38.28))
WORDS = "Slow Morning,Paper Boats,Northern Line,Salt and Smoke,Glass Rivers,The Long Way Round,Afterglow,Streetlight,Tin Roof Rain,Ninety Miles,Quiet Company,Home by Dark".split(",")
for i, (who, album, year, hue) in enumerate((("Mara Vale", "Harbour Songs", 2021, .58), ("Mara Vale", "Winter Tapes", 2024, .72), ("The Copper Kites", "Fields of Static", 2018, .04), ("The Copper Kites", "Second Wind", 2022, .12), ("Juno Hart", "Neon Garden", 2025, .86), ("Oskar Lind", "Piano for Small Rooms", 2016, None), ("Delta Arcade", "High Score", 2023, .33))):
    for n in range(1, 9): w = WORDS[(i * 5 + n) % 12]; song(data / f"files/Music/{who}/{album}/{n:02} {w}.mp3", w, who, album, n, year, hue, 20 + (i * 37 + n * 23) % 90)
for i, y in enumerate((2023, 2024, 2025)): picture(data / f"files/Photos/IMG_{y}{datetime.date.today():%m%d}_1500{i:02}.png", .1 + i / 5)
clip = (P / "tests/camera.mp4").read_bytes(); films = data / "files/Films"; films.mkdir()
def film(path, mb): path.parent.mkdir(parents=True, exist_ok=True); f = path.open("wb"); f.write(clip); f.write((mb << 20).to_bytes(4, "big") + b"free"); f.seek(mb << 20, 1); f.write(b"\0"); f.close()
for i, n in enumerate(("The Long Way Home (2019)", "Paper Moonlight (2021)", "Harbour Lights (2015)", "Nine Quiet Days (2023)", "Under the Glass Sky (2024)")): film(films / (n + ".mp4"), 3); picture(films / (n + ".png"), .07 + i * .19, (300, 450))
(films / "The Long Way Home (2019).nfo").write_text("<movie><plot>Two sisters drive an old van across the country to bring it back to the man who built it.</plot><year>2019</year><runtime>104</runtime><rating>7.8</rating><genre>Drama</genre><genre>Road trip</genre><actor><name>Invented Person</name></actor></movie>")
for show, hue, seasons in (("Lighthouse Keepers", .55, 2), ("Kitchen Chaos", .02, 1)):
    for s_ in range(1, seasons + 1):
        for e in range(1, 5): film(data / f"files/Series/{show}/Season {s_}/{show} S{s_:02}E{e:02} {('First light', 'The storm', 'A letter', 'Going home')[e - 1]}.mp4", 1)
    picture(data / f"files/Series/{show}/poster.png", hue, (300, 450))
(data / "files/Music/Demo Band/First Album/1 Song 1.lrc").write_text("[00:00.00]This is the first line\n[00:00.60]and here comes the second\n[00:01.20]then it is over\n")
(data / "files/Manual.pdf").write_bytes(b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Contents 4 0 R/Resources<</Font<</F<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>>>endobj\n4 0 obj<</Length 44>>stream\nBT /F 24 Tf 40 100 Td (Hello from PDF) Tj ET\nendstream endobj\ntrailer<</Root 1 0 R>>\n")
s = serve(box, data, token, ("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8099))
print(f"open http://127.0.0.1:{s.server_port}/#token={token}", flush=True)
signal.signal(signal.SIGTERM, signal.default_int_handler)
try: s.serve_forever()
except KeyboardInterrupt: pass
finally:
    for n in list(box.procs): box.app_stop(n)
    shutil.rmtree(data)
