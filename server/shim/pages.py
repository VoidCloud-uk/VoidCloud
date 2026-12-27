"""Shows a folder of web pages. Pages of a web app that only exist in the browser (/settings) get its index.html."""
import http.server, os, sys
class Pages(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm", ".webmanifest": "application/manifest+json"}
    def log_request(self, *a): pass
    def send_head(self):
        at = self.translate_path(self.path); name = os.path.basename(self.path.split("?")[0])
        if not os.path.exists(at) and "." not in name and "text/html" in self.headers.get("Accept", ""):
            if os.path.isfile(at.rstrip("/") + ".html"): self.path = self.path.split("?")[0].rstrip("/") + ".html"
            elif os.path.isfile(os.path.join(self.directory, "index.html")): self.path = "/index.html"
        return super().send_head()
    def end_headers(self): self.send_header("Cache-Control", "no-cache"); super().end_headers()
http.server.ThreadingHTTPServer.daemon_threads = True
folder = sys.argv[1] if len(sys.argv) > 1 else "."
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), lambda *a: Pages(*a, directory=folder)).serve_forever()
