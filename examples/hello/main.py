"""Listens on PORT and counts visits in DATA_DIR, which survives redeploys."""
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
count = Path(os.environ["DATA_DIR"]) / "visits"
class Hello(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/": return self.send_error(404)  # e.g. the browser asking for an icon
        n = int(count.read_text()) + 1 if count.exists() else 1
        count.write_text(str(n)); body = f"Hello from VoidCloud! Visit {n}\n".encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
print("hello app started")
HTTPServer(("0.0.0.0", int(os.environ["PORT"])), Hello).serve_forever()
