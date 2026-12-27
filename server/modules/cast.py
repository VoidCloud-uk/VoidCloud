"""Play on TV: finds TVs and speakers on the home network (DLNA) and tells them what to play. They fetch the file from this box."""
import http.client, ipaddress, re, secrets, socket, threading, time
from urllib.parse import quote, urljoin, urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from upnp import GROUP, PORT, ask, xml
from core import INLINE, Download, Error, Module, route

AV, RENDERER = "urn:schemas-upnp-org:service:AVTransport:1", "urn:schemas-upnp-org:device:MediaRenderer:1"
KINDS = {**INLINE, ".avi": "video/x-msvideo", ".wmv": "video/x-ms-wmv", ".ts": "video/mp2t", ".m2ts": "video/mp2t", ".mpg": "video/mpeg", ".mpeg": "video/mpeg", ".flv": "video/x-flv", ".wma": "audio/x-ms-wma"}
clock = lambda s: f"{int(s) // 3600}:{int(s) // 60 % 60:02}:{int(s) % 60:02}"
def seconds(t):
    m = re.fullmatch(r"(\d+):(\d\d):(\d\d)(?:\.\d+)?", t or ""); return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else 0
def describe(url, ip):
    """What a device says about itself, or None if it can't be told to play something."""
    u = urlsplit(url)
    if u.scheme != "http" or u.hostname != ip or not ipaddress.ip_address(ip).is_private: return None
    status, raw = ask(url); root = xml(raw)
    if status != 200: return None
    tag = lambda e: e.tag.rsplit("}", 1)[-1]; text = lambda name: next((e.text.strip() for e in root.iter() if tag(e) == name and e.text), "")
    for s in root.iter():
        if tag(s) != "service": continue
        d = {tag(e): (e.text or "").strip() for e in s}
        if ":AVTransport:" in d.get("serviceType", ""):
            control = urljoin(text("URLBase") or url, d.get("controlURL", ""))
            if urlsplit(control).hostname == ip and urlsplit(control).scheme == "http": return {"id": re.sub(r"[^\w-]", "", text("UDN"))[:80] or ip.replace(".", "-"), "name": text("friendlyName")[:80] or ip, "about": text("modelName")[:80], "ip": ip, "control": control, "service": d["serviceType"]}
    return None

class Cast(Module):
    title, page = "Play on TV", False
    def start(self): self.found, self.looked, self.lock, self.given = {}, -1e9, threading.Lock(), {}
    def look(self):
        with self.lock:
            if time.monotonic() - self.looked < 4: return
            seen = set(); q = f'M-SEARCH * HTTP/1.1\r\nHOST: {GROUP[0]}:{GROUP[1]}\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: {RENDERER}\r\n\r\n'.encode()
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("", PORT)); s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2); s.sendto(q, GROUP); s.sendto(q, GROUP); end = time.monotonic() + 3
                while (left := end - time.monotonic()) > 0 and len(seen) < 40:
                    s.settimeout(left)
                    try: b, who = s.recvfrom(4096)
                    except OSError: break
                    if m := re.search(rb"(?im)^location:\s*(\S+)", b): seen.add((m[1].decode("latin-1"), who[0]))
            def one(url, ip):
                try: d = describe(url, ip)
                except (OSError, ValueError, http.client.HTTPException, ElementTree.ParseError): return
                if d: self.found[d["id"]] = {**d, "seen": time.time()}
            jobs = [threading.Thread(target=one, args=x, daemon=True) for x in seen]; [j.start() for j in jobs]; [j.join(8) for j in jobs]
            self.found = {k: d for k, d in list(self.found.items()) if time.time() - d["seen"] < 3600}; self.looked = time.monotonic()
    def need(self, i):
        if i not in self.found: raise Error(404, "that TV is gone. Search again")
        return self.found[i]
    def tell(self, d, action, **args):
        body = f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:{action} xmlns:u="{d["service"]}"><InstanceID>0</InstanceID>{"".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in args.items())}</u:{action}></s:Body></s:Envelope>'
        try: status, raw = ask(d["control"], "POST", body.encode(), {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{d["service"]}#{action}"'})
        except (OSError, http.client.HTTPException): raise Error(502, f"{d['name']} did not answer. Is it on?")
        try: out = {e.tag.rsplit("}", 1)[-1]: (e.text or "").strip() for e in xml(raw).iter()}
        except (ValueError, ElementTree.ParseError): out = {}
        if status != 200: raise Error(502, f"{d['name']} refused: {out.get('errorDescription') or 'it may not know this kind of file'}")
        return out
    @route("GET", "/cast", access="user")
    def devices(self, req):
        """TVs and speakers that can play something. ?look=1 searches, which takes about 3 seconds."""
        if req.get("look") == "1":
            try: self.look()
            except OSError as e: raise Error(500, f"could not search the network: {e.strerror}")
        return {"devices": [{k: d[k] for k in ("id", "name", "about")} for d in sorted(self.found.values(), key=lambda d: d["name"].lower())]}
    def play(self, req, i):
        """{"path": "shared/film.mp4", "at": seconds}"""
        d, q = self.need(i), req.json(); path, at = str(q.get("path", "")), q.get("at", 0); p = self.cloud.module("files").at(req.user, path); kind = KINDS.get(p.suffix.lower(), ""); now = time.time()
        if not p.is_file() or kind.split("/")[0] not in ("video", "audio", "image"): raise Error(400, "a TV can't play that")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s: s.connect((d["ip"], 9)); me = s.getsockname()[0]
        self.given = {k: v for k, v in self.given.items() if v[2] > now}; key = secrets.token_urlsafe(18); self.given[key] = (p, kind, now + 12 * 3600, req.user, d["ip"])
        url = f"http://{me}:{req.handler.server.server_address[1]}/tv/{key}/{quote('film' + p.suffix.lower())}"; group = {"video": "videoItem", "audio": "audioItem.musicTrack", "image": "imageItem.photo"}[kind.split("/")[0]]
        meta = f'<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/"><item id="0" parentID="-1" restricted="1"><dc:title>{escape(p.stem)}</dc:title><upnp:class>object.item.{group}</upnp:class><res protocolInfo="http-get:*:{kind}:DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000" size="{p.stat().st_size}">{url}</res></item></DIDL-Lite>'
        try: self.tell(d, "Stop")
        except Error: pass  # nothing was playing
        self.tell(d, "SetAVTransportURI", CurrentURI=url, CurrentURIMetaData=meta); self.tell(d, "Play", Speed=1)
        if isinstance(at, (int, float)) and at > 10 and kind[:5] != "image": threading.Thread(target=self.jump, args=(d, at), daemon=True).start()
        return {"ok": True}
    def jump(self, d, at):
        """TVs only accept this once they are really playing."""
        for _ in range(12):
            time.sleep(1.5)
            try:
                if self.tell(d, "GetTransportInfo").get("CurrentTransportState") == "PLAYING": return self.tell(d, "Seek", Unit="REL_TIME", Target=clock(at))
            except Error: return
    @route("GET", "/cast/{id}", access="user")
    def state(self, req, i):
        d = self.need(i); s = self.tell(d, "GetTransportInfo").get("CurrentTransportState", ""); p = self.tell(d, "GetPositionInfo") if s in ("PLAYING", "PAUSED_PLAYBACK") else {}
        return {"state": {"PLAYING": "playing", "PAUSED_PLAYBACK": "paused", "TRANSITIONING": "loading"}.get(s, "stopped"), "at": seconds(p.get("RelTime")), "length": seconds(p.get("TrackDuration"))}
    @route("POST", "/cast/{id}/{what}", access="user")
    def control(self, req, i, what):
        d = self.need(i)
        if what == "play": return self.play(req, i)
        if what == "resume": self.tell(d, "Play", Speed=1)
        elif what == "pause": self.tell(d, "Pause")
        elif what == "stop": self.tell(d, "Stop")
        elif what == "seek":
            at = req.json().get("at")
            if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= at < 1e6: raise Error(400, "at must be a number of seconds")
            self.tell(d, "Seek", Unit="REL_TIME", Target=clock(at))
        else: raise Error(404, "not found")
        return {"ok": True}
    @route("GET", "/tv/{key}/{name}", access="public")
    def give(self, req, key, name):
        p, kind, end, user, ip = self.given.get(key, (None, "", 0, None, ""))
        if not p or ip != req.ip or end < time.time() or user.name and user.name not in self.accounts.users or not p.exists(): raise Error(404, "this link has expired")
        return Download(p, True, p.name, kind)
