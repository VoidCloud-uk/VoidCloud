"""A module: copy this to server/modules/ and notes.js to server/web/pages/, and it is in the menu. See docs/MODULES.md."""
from core import Error, Module, route


class Notes(Module):
    title, order = "Notes", 50

    def start(self): self.file = self.data / "notes.txt"

    @route("GET", "/notes")
    def read(self, req): return {"text": self.file.read_text(encoding="utf-8") if self.file.exists() else ""}

    @route("PUT", "/notes")
    def write(self, req):
        text = req.json().get("text")
        if not isinstance(text, str) or len(text) > 100_000: raise Error(400, "expected a text")
        self.file.write_text(text, encoding="utf-8"); return {"ok": True}
