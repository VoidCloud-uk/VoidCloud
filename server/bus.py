"""Asks systemd about its units directly. Starting the systemctl program for that takes most of a second on this CPU."""
import os, socket, struct

pad = lambda b, n: b + b"\0" * (-len(b) % n)
text = lambda s: struct.pack("<I", len(s.encode())) + s.encode() + b"\0"

def question(names):
    """A D-Bus message: org.freedesktop.systemd1.Manager.ListUnitsByNames(names)"""
    body = b""
    for n in names: body = pad(body, 4) + text(n)
    body = struct.pack("<I", len(body)) + body; fields = b""
    for code, kind, value in ((1, b"o", "/org/freedesktop/systemd1"), (2, b"s", "org.freedesktop.systemd1.Manager"), (3, b"s", "ListUnitsByNames"), (6, b"s", "org.freedesktop.systemd1")): fields = pad(fields, 8) + bytes((code, 1)) + kind + b"\0" + text(value)
    fields = pad(fields, 8) + b"\x08\x01g\0\x02as\0"
    return pad(struct.pack("<cBBBIII", b"l", 1, 0, 1, len(body), 1, len(fields)) + fields, 8) + body

def answers(b):
    """The body of the answer, an array of (name, description, load, active, sub, following, path, job, job type, job path), as {name: active}"""
    out, at, end = {}, 8, 8 + struct.unpack("<I", b[:4])[0]
    def word():
        nonlocal at
        at += -at % 4; n = struct.unpack("<I", b[at:at + 4])[0]; s = b[at + 4:at + 4 + n]; at += 5 + n; return s.decode()
    while at < end:
        at += -at % 8; name, _, _, active, _, _, _ = (word() for _ in range(7)); at += -at % 4 + 4; word(); word(); out[name] = active
    return out

def states(names, where="/run/systemd/private"):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5); s.connect(where); f = s.makefile("rb"); s.sendall(b"\0AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode() + b"\r\n")
        if not f.readline(500).startswith(b"OK "): raise OSError("systemd did not let us in")
        s.sendall(b"BEGIN\r\n" + question(names))
        for _ in range(50):
            h = f.read(16)
            if len(h) < 16 or h[:1] != b"l": raise OSError("unexpected answer")
            size, _, fields = struct.unpack("<III", h[4:]); f.read(fields + -fields % 8); body = f.read(size)
            if h[1] == 3: raise OSError("systemd refused the question")
            if h[1] == 2:
                return answers(body)
    raise OSError("no answer")
