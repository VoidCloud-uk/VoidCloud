"""Stands in for a security camera: plays the H.264 video from an MP4 file over RTSP, again and again. python3 fakecam.py FILE PORT [NAME PASSWORD]"""
import base64, hashlib, re, socket, struct, sys, threading, time
from pathlib import Path
def boxes(b, at=0, end=None):
    end = len(b) if end is None else end
    while at + 8 <= end: n, k = struct.unpack(">I4s", b[at:at + 8]); yield k, at + 8, at + n; at += n
def dig(b, *path):
    at, end = 0, len(b)
    for k in path: at, end = next((s, e) for kind, s, e in boxes(b, at, end) if kind == k)
    return at, end
def read(path):
    """(sps, pps, [one picture after another, each a list of parts])"""
    b = Path(path).read_bytes(); at = ("moov", "trak", "mdia", "minf", "stbl"); p = [x.encode() for x in at]; g = lambda k: b[slice(*dig(b, *p, k))]; sd = g(b"stsd"); a = sd.index(b"avcC") + 4; n = struct.unpack(">H", sd[a + 6:a + 8])[0]; sps = sd[a + 8:a + 8 + n]; m = struct.unpack(">H", sd[a + 9 + n:a + 11 + n])[0]; pps = sd[a + 11 + n:a + 11 + n + m]
    z = g(b"stsz"); one, count = struct.unpack(">II", z[4:12]); sizes = [one] * count if one else struct.unpack(f">{count}I", z[12:12 + 4 * count]); co = g(b"stco"); places = struct.unpack(f">{(len(co) - 8) // 4}I", co[8:]); sc = g(b"stsc"); runs = [struct.unpack(">III", sc[8 + 12 * i:20 + 12 * i]) for i in range((len(sc) - 8) // 12)]; out, i = [], 0
    for c, at in enumerate(places, 1):
        for _ in range([r[1] for r in runs if r[0] <= c][-1]):
            parts, end = [], at + sizes[i]
            while at < end: k = struct.unpack(">I", b[at:at + 4])[0]; parts.append(b[at + 4:at + 4 + k]); at += 4 + k
            out.append(parts); i += 1
    return sps, pps, out
def serve(path, port=0, name="", word="", fps=30, lose=0):
    sps, pps, pictures = read(path); s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("0.0.0.0" if port else "127.0.0.1", port)); s.listen(8); h = lambda t: hashlib.md5(t.encode()).hexdigest()
    def guest(c):
        f, lock = c.makefile("rb"), threading.Lock(); on = True
        def play():
            seq, t, n = 65500, 4294900000, 0
            try:
                while on:
                    for parts in pictures:
                        packs = []
                        for p in ([sps, pps] if parts[-1][0] & 31 == 5 else []) + parts:
                            if len(p) < 1400: packs.append(p); continue
                            body = p[1:]; bits = [body[i:i + 1400] for i in range(0, len(body), 1400)]
                            for i, x in enumerate(bits): packs.append(bytes((p[0] & 0xE0 | 28, p[0] & 31 | (128 if i == 0 else 0) | (64 if i == len(bits) - 1 else 0))) + x)
                        for i, x in enumerate(packs):
                            seq = (seq + 1) & 0xFFFF; n += 1
                            if lose and n % lose == 0: continue
                            x = struct.pack(">BBHII", 128, 96 | (128 if i == len(packs) - 1 else 0), seq, t, 7) + x
                            with lock: c.sendall(b"$\0" + struct.pack(">H", len(x)) + x)
                        t = (t + 90000 // fps) & 0xFFFFFFFF; time.sleep(1 / fps)
                        if not on: return
            except OSError: pass
        try:
            while l := f.readline():
                method, url = l.decode().split()[:2]; d = {}
                while (x := f.readline().strip()): k, _, v = x.decode().partition(":"); d[k.lower()] = v.strip()
                def say(code, more="", body=""):
                    with lock: c.sendall(f"RTSP/1.0 {code} X\r\nCSeq: {d['cseq']}\r\n{more}{f'Content-Length: {len(body)}' + chr(13) + chr(10) if body else ''}\r\n{body}".encode())
                if name:
                    a = dict(re.findall(r'(\w+)="([^"]*)"', d.get("authorization", "")))
                    if a.get("response") != h(f"{h(f'{name}:cam:{word}')}:n0nce:{h(f'{method}:{url}')}"): say(401, 'WWW-Authenticate: Digest realm="cam", nonce="n0nce"\r\n'); continue
                if method == "DESCRIBE" and url.endswith("/nothing"): say(404)
                elif method == "DESCRIBE": say(200, "Content-Type: application/sdp\r\n", f"v=0\r\nm=audio 0 RTP/AVP 0\r\na=control:track0\r\nm=video 0 RTP/AVP 96\r\na=rtpmap:96 {'H265' if url.endswith('/h265') else 'H264'}/90000\r\na=fmtp:96 sprop-parameter-sets={base64.b64encode(sps).decode()},{base64.b64encode(pps).decode()}\r\na=control:track1\r\n")
                elif method == "SETUP": say(200, "Session: 42;timeout=10\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n")
                elif method == "PLAY": say(200, "Session: 42\r\n"); threading.Thread(target=play, daemon=True).start()
                else: say(200)
        except (OSError, ValueError, KeyError): pass
        on = False; c.close()
    def door():
        while True:
            try: c, _ = s.accept()
            except OSError: return
            threading.Thread(target=guest, args=(c,), daemon=True).start()
    threading.Thread(target=door, daemon=True).start(); return s
if __name__ == "__main__": serve(sys.argv[1], int(sys.argv[2]), *sys.argv[3:5]); print("camera on port", sys.argv[2], flush=True); threading.Event().wait()
