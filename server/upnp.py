"""Talks to devices on the home network that describe themselves with UPnP: TVs (cast.py) and the router (here)."""
import http.client, re, socket, threading, time
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import escape

GROUP, PORT = ("239.255.255.250", 1900), 1901  # answers come back to PORT, which install.sh opens in the firewall
def ask(url, method="GET", body=None, headers={}):
    """No redirects are followed, so a device can only ever answer for itself."""
    u = urlsplit(url); c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=6)
    try: c.request(method, u.path + ("?" + u.query if u.query else ""), body, headers); r = c.getresponse(); return r.status, r.read(300_000)
    finally: c.close()
def xml(raw):
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw: raise ValueError("not a plain answer")
    return ElementTree.fromstring(raw)
tag = lambda e: e.tag.rsplit("}", 1)[-1]

one_search = threading.Lock()  # answers come to one port, so two searches would take each other's
class Router:
    """The box at the edge of the home network. All of this only works when UPnP is on in its settings."""
    def __init__(self, ip): self.ip, self.control, self.service = ip, None, None
    def find(self):
        if self.control: return
        q = lambda n: f'M-SEARCH * HTTP/1.1\r\nHOST: {GROUP[0]}:{GROUP[1]}\r\nMAN: "ssdp:discover"\r\nMX: 1\r\nST: urn:schemas-upnp-org:device:InternetGatewayDevice:{n}\r\n\r\n'.encode()
        places = set()
        with one_search, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("", PORT)); s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            for n in (1, 2, 1): s.sendto(q(n), GROUP)
            end = time.monotonic() + 3
            while (left := end - time.monotonic()) > 0 and not places:
                s.settimeout(left)
                try: b, who = s.recvfrom(4096)
                except OSError: break
                if who[0] == self.ip and (m := re.search(rb"(?im)^location:\s*(\S+)", b)): places.add(m[1].decode("latin-1"))
        for url in places:
            if urlsplit(url).hostname == self.ip and urlsplit(url).scheme == "http": self.read(url, ask(url)[1])
        if not self.control: raise OSError("the router did not answer. UPnP may be off in its settings")
    def read(self, url, raw):
        root = xml(raw); base = next((e.text.strip() for e in root.iter() if tag(e) == "URLBase" and e.text), "") or url
        for s in (e for e in root.iter() if tag(e) == "service"):
            d = {tag(e): (e.text or "").strip() for e in s}; control = urljoin(base, d.get("controlURL", ""))
            if re.search(r":WAN(IP|PPP)Connection:", d.get("serviceType", "")) and urlsplit(control).hostname == self.ip: self.control, self.service = control, d["serviceType"]; return
    def tell(self, action, **args):
        self.find()
        body = f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:{action} xmlns:u="{self.service}">{"".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in args.items())}</u:{action}></s:Body></s:Envelope>'
        try: status, raw = ask(self.control, "POST", body.encode(), {"Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{self.service}#{action}"'}); out = {tag(e): (e.text or "").strip() for e in xml(raw).iter()}
        except (OSError, http.client.HTTPException, ValueError, ElementTree.ParseError): self.control = None; raise OSError("the router stopped answering")
        if status != 200: raise OSError("the router said no: " + (out.get("errorDescription") or f"error {out.get('errorCode', status)}"))
        return out
    def address(self): return self.tell("GetExternalIPAddress").get("NewExternalIPAddress", "")
    def open(self, port, me, what, kind="UDP", inside=0, lease=0): self.tell("AddPortMapping", NewRemoteHost="", NewExternalPort=port, NewProtocol=kind, NewInternalPort=inside or port, NewInternalClient=me, NewEnabled=1, NewPortMappingDescription=what, NewLeaseDuration=lease)
    def close(self, port, kind="UDP"): self.tell("DeletePortMapping", NewRemoteHost="", NewExternalPort=port, NewProtocol=kind)
    def leads_to(self, port, kind="UDP"):
        """Which device gets this port now, or "" if none does. Routers answer with an error for a free one."""
        self.find()
        try: return self.tell("GetSpecificPortMappingEntry", NewRemoteHost="", NewExternalPort=port, NewProtocol=kind).get("NewInternalClient", "")
        except OSError:
            if not self.control: raise
            return ""
