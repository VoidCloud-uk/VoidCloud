"""The way in from the internet: the same pages as at home, but encrypted, on a port of its own. Off until an admin turns it on, see modules/ports.py.
The box's own access key does not work here, and only so many visitors get in at once, so strangers can't fill the memory."""
import collections, hashlib, os, ssl, subprocess, threading
from http.server import ThreadingHTTPServer
from core import Error, Handler
CONF = "[req]\ndistinguished_name = who\nx509_extensions = more\nprompt = no\n[who]\nCN = VoidCloud\n[more]\nsubjectAltName = DNS:voidcloud.local\nbasicConstraints = critical, CA:FALSE\nextendedKeyUsage = serverAuth\n"

def certificate(folder):
    """The box makes its own, once, so a browser that was told to trust it keeps doing so. Gives (file, fingerprint)."""
    f = folder / "door.pem"
    if not f.exists():
        conf, key, crt = (folder / f"door.{x}" for x in ("conf", "key", "crt")); conf.write_text(CONF); os.close(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
        try:
            for c in (["ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(key)], ["req", "-x509", "-new", "-sha256", "-days", "3650", "-key", str(key), "-config", str(conf), "-out", str(crt)]):
                r = subprocess.run(["openssl", *c], capture_output=True, text=True, timeout=60)
                if r.returncode: raise Error(500, "the certificate could not be made: " + (r.stderr.strip().splitlines() or ["openssl failed"])[-1][:200])
            tmp = folder / "door.new"
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as o: o.write(key.read_text() + crt.read_text())
            os.replace(tmp, f)
        finally: [x.unlink() for x in (conf, key, crt) if x.exists()]
    text = f.read_text(); h = hashlib.sha256(ssl.PEM_cert_to_DER_cert(text[text.index("-----BEGIN CERT"):])).hexdigest().upper(); return f, ":".join(h[i:i + 2] for i in range(0, 64, 2))

class Door(ThreadingHTTPServer):
    outside, daemon_threads, MOST, EACH = True, True, 24, 12  # visitors at once: all together, and from one address
    def __init__(self, addr, cloud, pem):
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); self.tls.minimum_version = ssl.TLSVersion.TLSv1_2; self.tls.load_cert_chain(pem)
        self.cloud, self.here, self.lock = cloud, collections.Counter(), threading.Lock(); super().__init__(addr, Handler); threading.Thread(target=self.serve_forever, daemon=True).start()
    def process_request(self, c, at):
        with self.lock:
            full = sum(self.here.values()) >= self.MOST or self.here[at[0]] >= self.EACH
            if not full: self.here[at[0]] += 1
        if full: return self.shutdown_request(c)
        try: super().process_request(c, at)
        except RuntimeError: self.left(at); self.shutdown_request(c)  # no room for another thread
    def left(self, at):
        with self.lock:
            self.here[at[0]] -= 1
            if self.here[at[0]] <= 0: del self.here[at[0]]
    def process_request_thread(self, c, at):
        try: super().process_request_thread(c, at)
        finally: self.left(at)
    def finish_request(self, c, at):
        """Runs in the visitor's own thread, so someone slow holds up nobody else."""
        c.settimeout(10)
        with self.tls.wrap_socket(c, server_side=True) as s: Handler(s, at, self)
    def handle_error(self, c, at): pass  # someone looking around, or a line that was cut. Real mistakes are caught in Handler
    def stop(self): self.shutdown(); self.server_close()
