"""Tells the home network who we are, so http://voidcloud.local works and Macs list the box in Finder (mDNS, "Bonjour")."""
import select, socket, struct, threading, time

GROUP, PORT, HOST_TTL, TTL = "224.0.0.251", 5353, 120, 4500
A, PTR, TXT, AAAA, SRV, NSEC, ANY = 1, 12, 16, 28, 33, 47, 255

def name(labels): return b"".join(bytes((len(x),)) + x for x in (l.encode()[:63] for l in labels)) + b"\0"
def read_name(b, at):
    """(labels, position after the name). Names can point back to earlier ones."""
    out, after, hops = [], None, 0
    while True:
        n = b[at]
        if n == 0: return tuple(out), at + 1 if after is None else after
        if n & 0xC0 == 0xC0:
            hops += 1
            if hops > 20: raise ValueError("endless name")
            after = at + 2 if after is None else after; at = struct.unpack(">H", b[at:at + 2])[0] & 0x3FFF; continue
        if n & 0xC0 or at + 1 + n > len(b) or len(out) > 40: raise ValueError("bad name")
        out.append(b[at + 1:at + 1 + n].decode("utf-8", "replace").lower()); at += 1 + n
def record(labels, kind, ttl, data, own): return name(labels) + struct.pack(">HHIH", kind, 0x8001 if own else 1, ttl, len(data)) + data

class Names:
    """services() gives [(type such as "_http._tcp", title, port, [texts])]"""
    def __init__(self, host, services): self.host, self.services, self.ip, self.told = (host, "local"), services, "", None
    def records(self, bye=False):
        """[(labels, type, record, records that help with it)]"""
        host_ttl, ttl = (0, 0) if bye else (HOST_TTL, TTL)
        a = (self.host, A, record(self.host, A, host_ttl, socket.inet_aton(self.ip), True)); out = [a]
        out.append((self.host, AAAA, record(self.host, NSEC, host_ttl, name(self.host) + b"\0\1\x40", True)))  # "there is no IPv6 address", or Macs wait for one
        for kind, title, port, texts in self.services():
            t = (*kind.split("."), "local"); full = (title, *t)
            out += [(t, PTR, record(t, PTR, ttl, name(full), False)), (full, SRV, record(full, SRV, host_ttl, struct.pack(">HHH", 0, 0, port) + name(self.host), True)), (full, TXT, record(full, TXT, ttl, b"".join(bytes((len(x),)) + x for x in (s.encode()[:255] for s in texts)) or b"\0", True)), (("_services", "_dns-sd", "_udp", "local"), PTR, record(("_services", "_dns-sd", "_udp", "local"), PTR, ttl, name(t), False))]
        return out
    @staticmethod
    def message(answers, more=(), qid=0, question=b""): return struct.pack(">HHHHHH", qid, 0x8400, 1 if question else 0, len(answers), 0, len(more)) + question + b"".join(answers) + b"".join(more)
    def answer(self, b, port=PORT):
        """(reply, send it only to the one who asked?) or None"""
        qid, flags, count = struct.unpack(">HHH", b[:6]); at, hits, alone, first = 12, [], port != PORT, b""
        if flags & 0x8000 or count > 40: return None
        every = self.records()
        for _ in range(count):
            start = at; labels, at = read_name(b, at); kind, cls = struct.unpack(">HH", b[at:at + 4]); at += 4; alone = alone or bool(cls & 0x8000); first = first or b[start:at]
            hits += [r for l, k, r in every if tuple(x.lower() for x in l) == labels and (kind in (k, ANY)) and r not in hits]
        if not hits: return None
        # Someone asking for a service wants its address next, so send everything along.
        return self.message(hits, [r for _, _, r in every if r not in hits], qid if port != PORT else 0, first if port != PORT and count == 1 else b""), alone
    def my_ip(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try: s.connect((GROUP, PORT)); return s.getsockname()[0]
            except OSError: return ""
    def run(self):
        s, checked = None, -1e9
        while True:
            try:
                if time.monotonic() - checked > 30:
                    checked = time.monotonic(); ip = self.my_ip()
                    if ip != self.ip or s is None:
                        if s: s.close(); s = None
                        self.ip = ip; self.told = None
                        if ip:
                            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                            if hasattr(socket, "SO_REUSEPORT"): s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                            s.bind(("", PORT)); s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(ip)); s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip)); s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
                    if s and (now := [r for _, _, r in self.records()]) != self.told:  # new, or something was switched on or off
                        for wait in (0, 1): time.sleep(wait); s.sendto(self.message(now), (GROUP, PORT))
                        self.told = now
                if not s: time.sleep(10); continue
                if not select.select([s], [], [], 30)[0]: continue
                b, who = s.recvfrom(9000)
                if (r := self.answer(b, who[1])): s.sendto(r[0], who if r[1] else (GROUP, PORT))
            except (OSError, ValueError, IndexError, struct.error):
                if s and s.fileno() < 0: s = None
                time.sleep(.05)
    def start(self): threading.Thread(target=self.run, daemon=True).start(); return self
