import base64, hashlib, http.client, io, json, os, re, shutil, struct, subprocess, sys, tarfile, tempfile, threading, time, unittest, urllib.error, urllib.parse, urllib.request, zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
sys.dont_write_bytecode = True
P = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(P / "server"))
if not (P / "apps/kit/kit.py").is_file(): sys.exit("Get the apps first: git clone https://github.com/VoidCloud-uk/apps")
os.environ["VOIDCLOUD_APPS"] = str(P / "apps")
import box, core, helper
TOKEN, PORT = "t" * 40, 19001 + int(os.environ.get("TEST_SLOT") or os.getpid() % 90 + 1) * 100  # own ports, so test classes can run side by side

class Server(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.data = Path(self.tmp.name).resolve() / "data"; self.box = box.Demo(); self.s = core.serve(self.box, self.data, TOKEN, ("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.s.server_port}"; threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.apps, self.files = self.data / "apps", self.data / "files"; self.mod = {m.id: m for m in self.s.cloud.modules}
        # run test apps on ports the demo doesn't use
        self.mod["apps"].list.__globals__["PORTS"] = range(PORT, PORT + 90)
    def tearDown(self):
        for n in list(self.box.procs): self.box.app_stop(n)
        [self.mod[m].closing() for m in ("apps", "ports") if m in self.mod]
        self.s.shutdown(); self.s.server_close()
        try: self.tmp.cleanup()
        except OSError: time.sleep(.5); self.tmp._rmtree(self.tmp.name)  # something was still being written down
    def req(self, m, path, body=None, token=TOKEN):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, body, {"Authorization": "Bearer " + token}, method=m), timeout=10) as x: raw, c = x.read(), x.status
        except urllib.error.HTTPError as e: raw, c = e.read(), e.code
        try: return c, json.loads(raw)
        except ValueError: return c, raw.decode()
    def visit(self, name, path="/", token=TOKEN, method="GET", body=None, headers={}):
        """Open an app the way the page does: (status, body). self.cookie is then the pass of this person."""
        c, d = self.req("POST", f"/apps/{name}/enter", b"{}", token); self.assertEqual(c, 200, d); base = f"http://127.0.0.1:{d['port']}"
        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a): return None
        with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.build_opener(Stay).open(base + d["path"], timeout=10)
        self.assertEqual(e.exception.code, 303); self.cookie = e.exception.headers["Set-Cookie"].split(";")[0]; return self.fetch(base + path, method, body, {"Cookie": self.cookie, **headers})
    def fetch(self, url, method="GET", body=None, headers={}):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, headers, method=method), timeout=20) as x: self.headers = x.headers; return x.status, x.read()
        except urllib.error.HTTPError as e: self.headers = e.headers; return e.code, e.read()
    def until(self, f):
        end = time.time() + 10
        while time.time() < end:
            if r := f(): return r
            time.sleep(.05)
        self.fail("timed out")
    def tar(self, *items):
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w:gz") as t:
            for n, d, typ in items:
                i = tarfile.TarInfo(n); i.type = typ; i.size = len(d) if typ == tarfile.REGTYPE else 0
                if typ != tarfile.REGTYPE: i.linkname = d.decode()
                t.addfile(i, io.BytesIO(d) if typ == tarfile.REGTYPE else None)
        return b.getvalue()

class Core(Server):
    def test_every_route_needs_the_token(self):
        n = 0
        for method, _, _, access, pattern in self.s.cloud.routes:
            if access == "public": continue
            path = pattern.replace("{", "").replace("}", ""); n += 1
            self.assertEqual(self.req(method, path, b"x" if method == "PUT" else None, token="wrong")[0], 401, (method, path))
        self.assertGreater(n, 25); self.assertEqual(self.box.done, []); self.assertEqual(self.req("GET", "/modules", token="")[0], 401); self.assertEqual(self.req("GET", "/health", token="")[0], 200)
        self.assertEqual([m.id for m in self.s.cloud.modules], ["overview", "files", "apps", "media", "video", "audio", "people", "backup", "disks", "system", "me", "help", "adblock", "care", "cast", "dav", "extras", "mesh", "ports", "safety", "storage", "vpn"]); self.assertEqual(self.s.cloud.broken, [])
    def test_every_module_has_a_page(self):
        for m in [m for m in self.s.cloud.modules if m.page]: self.assertEqual(self.req("GET", f"/pages/{m.id}.js", token="")[0], 200)
    def test_static(self):
        with urllib.request.urlopen(self.url + "/") as r: tag = r.headers["ETag"]; self.assertIn("default-src 'none'", r.headers["Content-Security-Policy"])
        with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(urllib.request.Request(self.url + "/", headers={"If-None-Match": tag}))
        self.assertEqual(e.exception.code, 304)
        for p in ("/../main.py", "/core.py", "/pages/../../core.py", "/%2e%2e/core.py"): self.assertIn(self.req("GET", p, token="")[0], (401, 404), p)
    def test_rejected_upload_gets_an_answer(self): self.assertEqual(self.req("PUT", "/files?path=z", b"0" * (6 << 20), token="no")[0], 401)
    def test_broken_module_is_isolated(self):
        d = Path(self.tmp.name) / "mods"; d.mkdir(); (d / "bad.py").write_text("raise RuntimeError"); (d / "syntax.py").write_text("def ("); (d / "clash.py").write_text("from core import *\nclass C(Module):\n    @route('GET','/a')\n    def a(self, r): pass\n    @route('GET','/z')\n    def z(self, r): pass\n")
        (d / "aaa.py").write_text("from core import *\nclass G(Module):\n    title='G'\n    @route('GET','/a')\n    def a(self, r): return {}\n")
        with mock.patch("sys.stderr"): c = core.Cloud(self.box, self.data, TOKEN, folder=d)
        self.assertEqual([m.id for m in c.modules], ["aaa"]); self.assertEqual(c.broken, ["bad", "clash", "syntax"]); self.assertEqual(len(c.routes), 1)

class Apps(Server):
    def test_languages_logs_and_exit_code(self):
        for f, code in (("main.py", b"print('ran-py')"), ("main.sh", b"echo ran-sh; exit 3"), ("main.pl", b"print 'ran-pl'"), ("main", b"#!/bin/sh\necho ran-bin")):
            n = "a" + f.replace(".", ""); self.assertEqual(self.req("PUT", f"/apps/{n}?file={f}", code)[0], 200); self.until(lambda: "ran-" in self.req("GET", f"/apps/{n}/logs")[1])
        self.until(lambda: self.req("GET", "/apps/amainsh")[1]["exit_code"] == 3); self.assertEqual(len({a["port"] for a in self.req("GET", "/apps")[1]["apps"]}), 4)
    def test_edit_code(self):
        self.req("PUT", "/apps/e?file=main.py", b"print(1)"); self.assertEqual(self.req("GET", "/apps")[1]["apps"][0]["editable"], "main.py")
        with urllib.request.urlopen(urllib.request.Request(self.url + "/apps/e/code", headers={"Authorization": "Bearer " + TOKEN})) as r: self.assertEqual(r.read(), b"print(1)")
        self.req("PUT", "/apps/many", self.tar(("main.py", b"1", tarfile.REGTYPE), ("x.py", b"1", tarfile.REGTYPE))); self.assertEqual(self.req("GET", "/apps/many/code")[0], 400)
    def test_zip_folder_and_custom_command(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z: z.writestr("proj/voidcloud.json", '{"run":["sh","go.sh","custom"]}'); z.writestr("proj/go.sh", "echo got-$1")
        self.assertEqual(self.req("PUT", "/apps/z", b.getvalue())[0], 200); self.until(lambda: "got-custom" in self.req("GET", "/apps/z/logs")[1])
    def test_malicious_uploads(self):
        R, ok = tarfile.REGTYPE, ("main.py", b"1", tarfile.REGTYPE)
        for bad in (("../../evil", b"x", R), ("/tmp/evil", b"x", R), ("a/../../evil", b"x", R), ("link", b"/etc", tarfile.SYMTYPE), ("hard", b"main.py", tarfile.LNKTYPE)): self.assertEqual(self.req("PUT", "/apps/bad", self.tar(ok, bad))[0], 400, bad)
        for name in ("..%2fx", "UP", "a_b", "-a", "a" * 33, "a%0a"): self.assertEqual(self.req("PUT", f"/apps/{name}?file=main.py", b"1")[0], 400, name)
        for body in (b"garbage", self.tar(("readme", b"x", R))): self.assertEqual(self.req("PUT", "/apps/bad", body)[0], 400)
        self.assertEqual(self.req("PUT", "/apps/bad?file=..%2fmain.py", b"1")[0], 400); self.assertEqual(list(self.apps.iterdir()), [])
        with mock.patch.dict(self.mod["apps"].upload.__globals__, MAX_UNPACKED=1000): self.assertEqual(self.req("PUT", "/apps/bomb", self.tar(("main.py", b"0" * 5000, R)))[0], 413)
    def test_failed_update_keeps_old_app(self):
        self.req("PUT", "/apps/k?file=main.py", b"import time; time.sleep(60)"); self.assertEqual(self.req("PUT", "/apps/k", b"garbage")[0], 400); self.assertEqual(self.req("GET", "/apps/k")[1]["state"], "running")
    def test_the_example_app(self):
        def put(): b = io.BytesIO(); z = zipfile.ZipFile(b, "w"); z.write(P / "examples/hello/main.py", "hello/main.py"); z.close(); self.assertEqual(self.req("PUT", "/apps/hello", b.getvalue())[0], 200)
        visit = lambda: self.visit("hello")[1].decode()
        put(); self.assertIn("Visit 1", self.until(visit)); put(); self.assertIn("Visit 2", self.until(visit)); self.assertIn("hello app started", self.req("GET", "/apps/hello/logs")[1]); self.assertEqual(self.req("DELETE", "/apps/hello")[0], 200); self.assertFalse((self.apps / "hello").exists())

class AppHelp(Server):
    """Plain explanations, normal names, and knowing what can be opened."""
    def test_explanations(self):
        ex = self.mod["apps"].start.__globals__["explain"]
        for log, code, part, fix in (("Traceback\n  File \"/x/main.py\", line 7\n    a = (\nSyntaxError: '(' was never closed", 1, "near line 7 of main.py", "code"), ("ModuleNotFoundError: No module named 'flask.x'", 1, '"flask"', "package"), ("KeyError: 'API_KEY'", 1, "API_KEY", "settings"), ("OSError: [Errno 98] Address already in use", 1, "PORT", "code"), ("OSError: [Errno 30] Read-only file system: '/x'", 1, "DATA_DIR", "code"), ("node is not installed on this box (or is not executable)", 1, 'Node.js', "node"), ("pip is not installed on this box", 1, "packages for Python", "pip"), ("ERROR: No matching distribution found for nope==9\nThe packages could not be installed", 1, '"nope==9"', "packages"), ("Error: Cannot find module 'express'", 1, "npm install", "code"), ("", 9, "memory", ""), ("oh no {}", 1, "oh no {}", ""), ("", 1, "without saying", "")):
            text, where = ex(log, code); self.assertIn(part, text, log); self.assertEqual(where, fix, log)
    def test_names_and_opening(self):
        web = b"import os\nfrom http.server import *\nHTTPServer(('0.0.0.0', int(os.environ['PORT'])), SimpleHTTPRequestHandler).serve_forever()"
        r = self.req("PUT", "/apps/my-page?file=main.py&new=1&title=My%20Page%21", web)[1]; self.assertEqual((r["name"], r["title"]), ("my-page", "My Page!")); self.assertEqual(self.req("PUT", "/apps/my-page?file=main.py&new=1", b"import time; time.sleep(60)")[1]["name"], "my-page-2")
        self.until(lambda: self.req("GET", "/apps/my-page")[1]["web"]); self.assertFalse(self.req("GET", "/apps/my-page-2")[1]["web"]); l = self.req("GET", "/launcher")[1]["apps"]; self.assertEqual([a["title"] for a in l], ["My Page!"])
        self.req("PUT", "/apps/my-page?file=main.py", web); self.assertEqual(self.req("GET", "/apps/my-page")[1]["title"], "My Page!"); self.assertEqual(self.req("POST", "/apps/my-page/title", b'{"title": "a\\nb"}')[0], 400); self.assertEqual(self.req("POST", "/apps/my-page/title", b'{"title": "Site"}')[1]["title"], "Site"); self.assertEqual(self.mod["apps"].free("a" * 32), "a" * 32)
        self.req("PUT", "/apps/bad?file=main.py", b"import nothing_here"); self.until(lambda: "nothing_here" in self.req("GET", "/apps/bad")[1].get("why", "")); self.assertEqual(self.req("GET", "/overview/start")[1], {"account": False, "files": False, "drive": False, "app": True, "people": False})
    def test_status_is_asked_once(self):
        b = box.Linux.__new__(box.Linux); b.remember(); asked = []; b.here = lambda s: s != "voidcloud-firewall"; b.show = lambda units, props: asked.append(units) or [{"Id": u, "ActiveState": "active"} for u in units]; b.ctl = lambda *a, **k: ""
        for _ in range(5): b.app_states(["a"]); b.services(); b.units(["voidcloud-tv"])
        self.assertEqual(len(asked), 3); b.known_at = -1e9; b.app_states(["a"]); self.assertEqual(len(asked), 4); self.assertEqual(len(asked[-1]), 1 + len(box.SERVICES)); b.app_stop("a"); b.services(); self.assertEqual(len(asked), 5)
        b.hurry = 0; b.known_at = time.monotonic() - 10; slow = threading.Event(); quick = b.show; b.show = lambda *a: slow.wait(5) and quick(*a); began = time.time(); self.assertEqual(b.services()[0]["state"], "running"); self.assertLess(time.time() - began, .5); slow.set(); self.until(lambda: len(asked) == 6)  # nobody waits for a refresh
        b.known_at = time.monotonic() - 10; b.show = lambda *a: b.forget() or quick(*a); b.fetch([], time.monotonic()); self.assertLess(b.known_at, 0)  # changed while asking: ask again

class Files(Server):
    def setUp(self):
        super().setUp(); self.t = {}
        self.s.cloud.accounts.add("ann", "password-a", True)
        for n in ("ann", "bob", "cat"):
            if n != "ann": self.s.cloud.accounts.add(n, "password-" + n, False)
            self.t[n] = self.s.cloud.accounts.open(n)
    def put(self, p, b, x="", who="bob"): return self.req("PUT", f"/files?path={p}{x}", b, self.t[who])[0]
    def go(self, m, p, who="bob", body=None): return self.req(m, p, body, self.t[who])
    def names(self, path, who="bob"): return sorted(e["name"] for e in self.go("GET", "/files?path=" + path, who)[1]["entries"])
    def test_basics(self):
        self.assertEqual(self.go("POST", "/files/folder?path=mine/a%20b")[0], 200); self.assertEqual(self.go("POST", "/files/folder?path=mine/a%20b")[0], 409); f = "mine/a%20b/%C3%A9%22.txt"
        self.assertEqual([self.put(f, b"one"), self.put(f, b"two"), self.put(f, b"two", "&overwrite=1"), self.put("mine/empty", b""), self.put("mine/a%20b", b"x", "&overwrite=1"), self.put("mine/nope/x", b"x"), self.put("mine/new/deep/x", b"x", "&parents=1")], [200, 409, 200, 200, 409, 404, 200])
        url = self.go("POST", "/files/link?path=" + f)[1]["url"]
        with urllib.request.urlopen(self.url + url) as r: self.assertEqual(r.read(), b"two"); self.assertIn("attachment; filename*=UTF-8''%C3%A9%22.txt", r.headers["Content-Disposition"])
        self.assertEqual(self.go("POST", "/files/rename?path=mine/empty&name=full")[0], 200); self.assertEqual(self.go("POST", "/files/rename?path=mine/full&name=a%20b")[0], 409)
        for bad in ("..%2fx", "", "..", "a%2fb"): self.assertEqual(self.go("POST", f"/files/rename?path=mine/full&name={bad}")[0], 400, bad)
        self.assertEqual(self.names("mine"), ["a b", "full", "new"]); self.assertEqual(list((self.data / "tmp").iterdir()), [])
    def test_paths_cannot_escape(self):
        self.go("GET", "/files?path=mine"); (self.data / "homes/bob/out").symlink_to("/etc"); (self.files / "peek").symlink_to(self.data / "homes")
        for bad in ("mine/../../apps", "mine/../ann/x", "mine/a/../../x", "mine/out/passwd", "mine/out", "shared/peek/ann", "mine/x%00y", "mine/x%0Ay", "mine", "shared", "mine/.voidcloud-x"):
            self.assertEqual(self.put(bad, b"x"), 400, bad); self.assertIn(self.go("DELETE", "/files?path=" + bad)[0], (400, 404), bad)
        for bad in ("", "/etc/passwd", "homes/ann", "../files", "ann"): self.assertEqual(self.put(bad, b"x"), 404, bad); self.assertEqual(self.go("GET", "/files?path=" + bad)[0], 404, bad)
        self.assertEqual(self.go("GET", "/files?path=shared/peek")[0], 400); self.assertTrue(Path("/etc/passwd").exists())
    def test_private_spaces(self):
        self.put("mine/secret.txt", b"s"); self.put("shared/all.txt", b"a"); self.assertEqual(self.names("mine", "cat"), []); self.assertEqual(self.names("mine", "ann"), []); self.assertEqual(self.names("shared", "cat"), ["all.txt"])
        self.go("DELETE", "/files?path=mine/secret.txt"); self.assertEqual(self.go("GET", "/files/trash", "cat")[1]["entries"], []); i = self.go("GET", "/files/trash")[1]["entries"][0]["id"]
        for s in ("mine", "shared"): self.assertEqual(self.go("POST", f"/files/trash/{i}/restore?space={s}", "cat")[0], 404)
        self.assertEqual(self.go("GET", "/files/search?path=mine&q=secret", "cat")[1]["entries"], [])
        for d in ("homes", "private", "files", "trash", "tmp"): self.assertEqual((self.data / d).stat().st_mode & 0o777, 0o700, d)
    def test_trash(self):
        for b in (b"1", b"2"): self.put("mine/d/x.txt", b, "&parents=1"); self.assertTrue(self.go("DELETE", "/files?path=mine/d/x.txt")[1]["trash"])
        T = self.go("GET", "/files/trash")[1]["entries"]; self.assertEqual([(t["name"], t["from"]) for t in T], [("x.txt", "mine/d")] * 2)
        for t in T: self.assertEqual(self.go("POST", f"/files/trash/{t['id']}/restore?space=mine")[0], 200)
        self.assertEqual(self.names("mine/d"), ["x (2).txt", "x.txt"]); self.go("DELETE", "/files?path=mine/d/x.txt"); self.go("DELETE", "/files?path=mine/d"); t = [t for t in self.go("GET", "/files/trash")[1]["entries"] if t["name"] == "x.txt"][0]
        self.go("POST", f"/files/trash/{t['id']}/restore?space=mine"); self.assertEqual(self.names("mine"), ["x.txt"])
        info = next((self.data / "trash/home-bob").glob("*/info.json")); i = json.loads(info.read_text()); info.write_text(json.dumps({**i, "deleted": time.time() - 31 * 86400})); self.mod["files"].tidy(); self.assertEqual(self.go("GET", "/files/trash")[1]["entries"], [])
        self.go("DELETE", "/files?path=mine/x.txt"); self.go("DELETE", "/files/trash?space=mine"); self.assertEqual(list((self.data / "trash/home-bob").iterdir()), [])
    def test_move_copy_search(self):
        self.put("mine/a/b/Holiday%20Photo.jpg", b"p" * 3000, "&parents=1"); self.assertEqual(self.go("POST", "/files/copy?path=mine/a&to=mine/a/b")[0], 409)
        k = self.go("POST", "/files/copy?path=mine/a&to=shared")[1]["job"]; self.until(lambda: [j for j in self.go("GET", "/files/jobs")[1]["jobs"] if j["id"] == k and j["state"] == "done"]); self.assertEqual((self.files / "a/b/Holiday Photo.jpg").read_bytes(), b"p" * 3000)
        self.assertEqual(self.go("GET", "/files/jobs", "cat")[1]["jobs"], []); self.assertEqual(self.go("DELETE", "/files/jobs/" + k, "cat")[0], 404)
        self.assertTrue(self.go("POST", "/files/move?path=mine/a&to=shared")[1]["done"]); self.assertEqual(self.names("shared"), ["a", "a (2)"]); self.assertEqual(self.names("mine"), [])
        r = self.go("GET", "/files/search?path=shared&q=photo%20HOL")[1]; self.assertEqual(sorted(e["inside"] for e in r["entries"]), ["a (2)/b", "a/b"]); self.assertTrue(r["complete"])
    def test_disk_full_and_usb(self):
        with mock.patch.object(self.mod["files"].room.__globals__["shutil"], "disk_usage", return_value=mock.Mock(free=1 << 30)): self.assertEqual(self.put("mine/x", b"12"), 507)
        d = self.files / "x" / "USB-A"; d.mkdir(parents=True); (d / "keep").write_text("1"); self.box.mounts = lambda: ({}, {str(d)})
        for p in ("shared/x/USB-A", "shared/x"): self.assertEqual(self.go("DELETE", "/files?path=" + p)[0], 409); self.assertEqual(self.go("POST", f"/files/rename?path={p}&name=n")[0], 409); self.assertEqual(self.go("POST", f"/files/move?path={p}&to=mine")[0], 409)
        with mock.patch.object(type(self.mod["files"]), "main_disk", return_value=False): self.assertFalse(self.go("DELETE", "/files?path=shared/x/USB-A/keep")[1]["trash"])
        self.assertFalse((d / "keep").exists()); self.assertFalse((self.data / "trash/shared").exists())
    def test_big_uploads_are_exact(self):
        """Around every size where the fast path changes what it does."""
        M = 1 << 20; blob = os.urandom(9 * M)
        for n in (1, M, 4 * M, 4 * M + 1, 6 * M, 8 * M + 4095, 9 * M): self.assertEqual(self.put("mine/big", blob[:n], "&overwrite=1"), 200, n); self.assertEqual((self.data / "homes/bob/big").read_bytes(), blob[:n], n)
        out = [None] * 6
        def one(i): out[i] = self.put(f"mine/p{i}", blob[i:])
        T = [threading.Thread(target=one, args=(i,)) for i in range(6)]; [t.start() for t in T]; [t.join() for t in T]
        for i in range(6): self.assertEqual(out[i], 200); self.assertEqual((self.data / f"homes/bob/p{i}").read_bytes(), blob[i:])
    def test_cut_short_and_failed_writes(self):
        import socket
        for n in (3 << 20, 9 << 20):
            s = socket.create_connection(("127.0.0.1", self.s.server_port)); s.sendall(f"PUT /files?path=mine/cut HTTP/1.1\r\nAuthorization: Bearer {self.t['bob']}\r\nContent-Length: {n}\r\n\r\n".encode() + b"x" * (n // 2)); s.close()
        time.sleep(.5); self.until(lambda: not list((self.data / "tmp").iterdir())); self.assertEqual(self.names("mine"), [])
        import transfer
        with mock.patch.object(transfer, "write_all", side_effect=OSError(28, "No space left on device")), mock.patch("sys.stderr"): self.assertEqual(self.put("mine/full", b"x" * (6 << 20)), 507)
        self.assertEqual(self.names("mine"), []); self.assertEqual(list((self.data / "tmp").iterdir()), [])
    def test_downloads(self):
        self.put("mine/v.mp4", bytes(range(100))); self.put("mine/evil.html", b"<script>"); self.put("mine/d/%C3%A9.txt", b"zip me", "&parents=1")
        def get(path, view=0, **h):
            u = self.go("POST", f"/files/link?view={view}&path={path}")[1]["url"]
            with urllib.request.urlopen(urllib.request.Request(self.url + u, headers=h)) as r: return r.status, r.headers, r.read()
        for rng, want in (("bytes=10-19", bytes(range(10, 20))), ("bytes=90-", bytes(range(90, 100))), ("bytes=-5", bytes(range(95, 100))), ("bytes=0-999", bytes(range(100)))): c, h, b = get("mine/v.mp4", 1, Range=rng); self.assertEqual(b, want, rng)
        c, h, b = get("mine/v.mp4", 1, Range="bytes=10-19"); self.assertEqual((c, h["Content-Range"], h["Content-Type"]), (206, "bytes 10-19/100", "video/mp4"))
        with self.assertRaises(urllib.error.HTTPError) as e: get("mine/v.mp4", 1, Range="bytes=100-")
        self.assertEqual(e.exception.code, 416)
        c, h, b = get("mine/evil.html", 1); self.assertTrue(h["Content-Disposition"].startswith("attachment")); self.assertEqual(h["Content-Type"], "application/octet-stream")
        z = zipfile.ZipFile(io.BytesIO(get("mine/d")[2])); self.assertEqual(z.namelist(), ["d/\u00e9.txt"]); self.assertEqual(z.read("d/\u00e9.txt"), b"zip me"); self.assertIsNone(z.testzip())
        u = self.go("POST", "/files/link?path=mine/v.mp4")[1]["url"]; self.go("POST", "/logout"); self.assertEqual(self.req("GET", u, token="")[0], 404)

class People(Server):
    def js(self, m, p, d, token=TOKEN): return self.req(m, p, json.dumps(d).encode(), token)
    def test_first_account(self):
        self.assertTrue(self.req("GET", "/health", token="")[1]["setup"]); self.assertTrue(self.req("GET", "/modules")[1]["setup"]); new = {"name": "ollie", "password": "long enough"}
        self.assertEqual(self.js("POST", "/setup", new, "")[0], 401); self.assertEqual(self.js("POST", "/people", new)[0], 409); self.assertEqual(self.js("POST", "/setup", {**new, "password": "short"})[0], 400); t = self.js("POST", "/setup", new)[1]["token"]
        m = self.req("GET", "/modules", token=t)[1]; self.assertEqual((m["user"], m["admin"], m["setup"], len(m["modules"])), ("ollie", True, False, 12)); self.assertEqual(self.js("POST", "/setup", {**new, "name": "other"})[0], 403); self.assertEqual(self.js("POST", "/setup", {**new, "name": "other"}, t)[0], 403)
        self.assertEqual(self.req("GET", "/modules")[1]["user"], "ollie"); saved = (self.data / "private/accounts.json").read_text() + (self.data / "private/sessions.json").read_text()
        for secret in (t, "long enough", TOKEN): self.assertNotIn(secret, saved)
        again = core.Cloud(self.box, self.data, TOKEN).accounts; self.assertEqual(again.identify("Bearer " + t).name, "ollie")
    def test_members_cannot_use_admin_routes(self):
        a = self.s.cloud.accounts; a.add("ann", "password", True); a.add("bob", "password", False); t = a.open("bob"); n = 0
        for method, _, _, access, pattern in self.s.cloud.routes:
            if access == "admin": n += 1; self.assertEqual(self.req(method, pattern.replace("{", "").replace("}", ""), b"{}" if method in ("PUT", "POST") else None, t)[0], 403, (method, pattern))
        self.assertGreater(n, 20); self.assertEqual(self.box.done, []); self.assertEqual([m["id"] for m in self.req("GET", "/modules", token=t)[1]["modules"]], ["overview", "files", "apps", "media", "video", "audio", "me", "help"])
        self.assertEqual({r[4] for r in self.s.cloud.routes if r[3] == "public"}, {"/login", "/setup", "/download/{key}", "/s/{key}", "/tv/{key}/{name}"})
    def test_login_and_passwords(self):
        a = self.s.cloud.accounts; a.add("ann", "password-1", True); login = lambda n, p: self.js("POST", "/login", {"name": n, "password": p}, "")
        c, one = login(" Ann ", "password-1"); self.assertEqual(c, 200); two = login("ann", "password-1")[1]["token"]; one = one["token"]; self.assertEqual(login("ann", "nope")[1], login("zed", "nope")[1])
        self.assertEqual(self.js("POST", "/me/password", {"old": "wrong", "new": "password-2"}, one)[0], 403); before = len(a.sessions); self.assertEqual(self.js("POST", "/me/password", {"old": "password-1", "new": "password-2"}, one)[0], 200); self.assertEqual(before - len(a.sessions), 1)
        self.assertEqual(self.req("GET", "/modules", token=one)[0], 200); self.assertEqual(self.req("GET", "/modules", token=two)[0], 401); self.assertEqual(login("ann", "password-1")[0], 403); self.assertEqual(login("ann", "password-2")[0], 200)
        self.req("POST", "/logout", token=one); self.assertEqual(self.req("GET", "/modules", token=one)[0], 401); t = a.open("ann"); a.sessions[__import__("accounts").sha(t)]["seen"] -= 31 * 86400; self.assertIsNone(a.identify("Bearer " + t))
        self.assertEqual(self.js("POST", "/me/password", {"new": "password-3"})[0], 200); self.assertEqual(login("ann", "password-3")[0], 200)
    def test_guessing_is_slowed_down(self):
        a = self.s.cloud.accounts; a.add("ann", "password-1", True); out = []
        T = [threading.Thread(target=lambda: out.append(self.js("POST", "/login", {"name": "ann", "password": "bad"}, "")[0])) for _ in range(12)]; [t.start() for t in T]; [t.join() for t in T]
        self.assertEqual((out.count(403), out.count(429)), (5, 7)); self.assertEqual(self.js("POST", "/login", {"name": "ann", "password": "password-1"}, "")[0], 429); a.fails = {k: (n, 0) for k, (n, _) in a.fails.items()}; self.assertEqual(self.js("POST", "/login", {"name": "ann", "password": "password-1"}, "")[0], 200)
    def test_managing_people(self):
        a = self.s.cloud.accounts; a.add("ann", "password", True)
        for bad in ("A", "a", "../x", "a b", "-a", None, "a" * 33): self.assertEqual(self.js("POST", "/people", {"name": bad, "password": "password"})[0], 400, bad)
        self.assertEqual(self.js("POST", "/people", {"name": "bob", "password": "password"})[0], 200); self.assertEqual(self.js("POST", "/people", {"name": "bob", "password": "password"})[0], 409); t = a.open("bob"); self.req("PUT", "/files?path=mine/x", b"1", t); self.assertFalse(a.identify("Bearer " + t).admin)
        self.assertEqual(self.req("DELETE", "/people/ann")[0], 409); self.assertEqual(self.js("POST", "/people/ann/admin", {"admin": False})[0], 409); self.js("POST", "/people/bob/admin", {"admin": True}); self.assertTrue(a.identify("Bearer " + t).admin)
        self.assertEqual(self.req("DELETE", "/people/bob")[0], 200); self.assertEqual(self.req("GET", "/modules", token=t)[0], 401); self.assertFalse((self.data / "homes/bob").exists()); self.assertEqual(self.req("DELETE", "/people/..%2fann")[0], 404)

class Drives(Server):
    def test_api(self):
        self.assertEqual(self.req("POST", "/disks/sda/eject")[0], 409); self.assertEqual(self.req("POST", "/disks/sda/open/sda4")[0], 409); self.assertEqual(self.req("POST", "/disks/sdz/health")[0], 404); self.assertEqual(self.req("POST", "/disks/sdb/open/sda4")[0], 404); self.assertEqual(self.box.done, [])
        self.assertEqual(self.req("POST", "/disks/sdb/open/sdb1")[0], 200); self.assertEqual(self.req("POST", "/disks/sdb/eject")[0], 200); self.assertEqual(self.box.done, ["mount-sdb1", "eject-sdb"])
        self.put = self.req("PUT", "/files?path=shared/big", b"x" * 50000);
    def test_helper_refuses_the_system_drive_and_odd_input(self):
        with mock.patch.object(helper, "system_disks", return_value={"sda"}), mock.patch.object(helper, "run") as run, mock.patch.object(helper, "save") as save, mock.patch.object(helper, "RUN", Path(self.tmp.name)), mock.patch("sys.stderr"):
            for a in ("mount-sda4", "mount-sda", "eject-sda"): self.assertEqual(helper.main(a), 1); self.assertEqual(save.call_args[0][1], {"error": "that is the system drive"})
            for a in ("mount-../x", "mount-sdb1;id", "mount-sdb123", "eject-sdb1", "eject-md0", "smart-sda x", "format-sdb", ""): self.assertEqual(helper.main(a), 2, a)
            run.assert_not_called()
    def test_other_computers(self):
        import drives; F = "/srv/data/voidcloud/files"; d = lambda name, *kids, type="disk", at=(None,): {"name": name, "type": type, "mountpoints": list(at), "children": list(kids)}; p = lambda n, *a, kids=(): d(n, *kids, type="part", at=a or (None,))
        for used, x in ((True, d("nvme0n1", p("nvme0n1p1", "/boot/efi"), p("nvme0n1p2", "/"))), (True, d("mmcblk0", p("mmcblk0p2", "/"))), (True, d("sda", p("sda1", "[SWAP]"))), (True, d("sdb", p("sdb1", "/mnt/films"))), (True, d("sdc", p("sdc1", kids=[d("vg-root", type="lvm", at=("/",))]))), (True, d("sdd", d("md0", type="raid1"))),
                        (False, d("sde", p("sde1"))), (False, d("sde", p("sde1", F + "/USB-X"))), (True, d("sde", p("sde1", F + "-else"))), (False, d("sdf", at=(F + "/USB-Y",)))): self.assertEqual(drives.needed(x, F), used, x)
        self.assertEqual([drives.whole(x) for x in ("sda1", "sdb", "nvme0n1p12", "nvme1n1", "mmcblk0p2")], ["sda", "sdb", "nvme0n1", "nvme1n1", "mmcblk0"])
        with mock.patch.object(helper, "run", return_value=json.dumps({"blockdevices": [d("sda", p("sda1", "/")), d("sdb", p("sdb1"))]})): self.assertEqual(helper.system_disks(), {"sda"})
        with mock.patch.object(helper, "run", return_value='{"blockdevices": []}'), self.assertRaises(helper.Fail): helper.system_disks()
    def test_smart_reading(self):
        d = {"smart_status": {"passed": True}, "temperature": {"current": 31}, "power_on_time": {"hours": 9}, "power_cycle_count": 3, "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 0}}, {"id": 197, "raw": {"value": 2}}]},
             "ata_smart_data": {"self_test": {"status": {"value": 249, "remaining_percent": 90}}}, "ata_smart_self_test_log": {"standard": {"table": [{"type": {"string": "Short offline"}, "status": {"string": "Completed", "passed": True}, "lifetime_hours": 8}]}}}
        with mock.patch.object(helper, "run", return_value=json.dumps(d)): r = helper.smart("sda")
        self.assertEqual((r["pending"], r["testing"], r["tests"][0]["passed"]), (2, 90, True))
        with mock.patch.object(helper, "run", return_value="{}"), self.assertRaises(helper.Fail): helper.smart("sdb")
    def test_lsblk_reading(self):
        md = {"name": "md0", "type": "raid1", "size": 9, "model": None, "tran": None, "label": "rootfs", "fstype": "ext3", "maj:min": "9:0"}; p = lambda n, mm, **k: {"name": n, "type": "part", "size": 10, "model": None, "tran": None, "label": None, "fstype": None, "maj:min": mm, **k}
        out = {"blockdevices": [{"name": "sda", "type": "disk", "size": 99, "model": "WDC ", "tran": "sata", "label": None, "fstype": None, "maj:min": "8:0", "children": [p("sda1", "8:1", children=[md]), p("sda4", "8:4", fstype="ext4")]}, {"name": "sdb", "type": "disk", "size": 5, "model": None, "tran": "usb", "label": "STICK", "fstype": "vfat", "maj:min": "8:16"}]}
        b = box.Linux.__new__(box.Linux); b.remember(); b.mounts = lambda: ({"9:0": "/"}, set()); b.job_result = lambda a: {"error": "x"}
        with mock.patch.object(box.subprocess, "run", return_value=mock.Mock(stdout=json.dumps(out))): a, u = b.disks()
        self.assertTrue(a["system"]); self.assertEqual(a["parts"][0]["mounted"], "/"); self.assertFalse(u["system"]); self.assertEqual((u["parts"][0]["name"], u["parts"][0]["label"], u["smart"]), ("sdb", "STICK", {}))

class Box(Server):
    def test_power_updates_logs(self):
        self.assertEqual(self.req("POST", "/system/updates/check")[0], 200); self.assertEqual(self.req("POST", "/system/updates/evil")[0], 404); self.assertEqual(self.req("POST", "/system/shutdown")[0], 200); self.assertEqual(self.box.done, ["updates-check", "shutdown"])
        self.box.job_running = lambda a: True; self.assertEqual(self.req("POST", "/system/updates/install")[0], 409); self.assertEqual(self.req("GET", "/system/logs?service=--file")[0], 404); self.assertEqual(self.req("GET", "/system/logs?service=ssh")[0], 200)
    def test_systemd_parsing(self):
        b = box.Linux.__new__(box.Linux); b.remember(); b.ctl = lambda *a, **k: "Id=voidapp@a.service\nActiveState=active\nExecMainStatus=0\nNRestarts=0\n\nNRestarts=5\nExecMainStatus=2\nId=voidapp@b-c.service\nActiveState=failed\n"
        self.assertEqual(b.app_states(["a", "b-c"]), {"a": {"state": "running", "exit_code": 0, "restarts": 0}, "b-c": {"state": "failed", "exit_code": 2, "restarts": 5}}); self.assertEqual(box.Linux.app_states(b, []), {})

class Plans(unittest.TestCase):
    """How projects start that were not made for this box."""
    def plan(self, files, start=""):
        import launch
        with tempfile.TemporaryDirectory() as d:
            for n, t in files.items(): f = Path(d, n); f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(t if isinstance(t, bytes) else t.encode())
            try: return launch.plan(d, start), launch.needs(d)
            except launch.NoPlan as e: return str(e), None
    def test_known_projects(self):
        for files, part, need in (
            ({"app.py": "from flask import Flask\napp = Flask(__name__)\n", "requirements.txt": "flask"}, "--app app:app run", "python"),
            ({"server.py": "import flask\nweb = flask.Flask(__name__)\nweb.run(port=5000)\n", "requirements.txt": "# none\n\n"}, "server.py", ""),
            ({"main.py": "from fastapi import FastAPI\napi: FastAPI = FastAPI(title='x')\n"}, "uvicorn main:api", ""),
            ({"manage.py": "import django"}, "runserver", ""), ({"Procfile": "web: python3 x.py --port $PORT\n"}, "exec python3 x.py", ""),
            ({"package.json": '{"scripts": {"start": "node srv.js"}, "dependencies": {"a": "1"}}'}, "exec node srv.js", "node"),
            ({"package.json": '{"main": "lib.js", "dependencies": {"a": "1"}}', "lib.js": "", "node_modules/a/index.js": ""}, "lib.js", ""),
            ({"index.html": "", "app.js": ""}, "pages.py", ""), ({"readme.md": "", "dist/index.html": ""}, "pages.py dist", ""), ({"tool": b"\x7fELF..", "LICENSE": "x"}, "./tool", ""),
            ({"weather.py": "", "test_weather.py": "", "setup.py": ""}, "weather.py", ""), ({"voidcloud.json": '{"run": "python3 z.py; true"}'}, "python3 z.py; true", "")):
            (cmd, kind), needs = self.plan(files); self.assertIn(part, " ".join(cmd), files); self.assertEqual(needs, need, files); self.assertTrue(kind)
        self.assertEqual(self.plan({"x": ""}, "python3 -m http.server $PORT")[0][0][2], "exec python3 -m http.server $PORT")
    def test_clear_refusals(self):
        for files, part in (({"a.py": "", "b.py": ""}, "a.py, b.py"), ({"Dockerfile": ""}, "Docker"), ({"go.mod": ""}, "Go source"), ({"readme": ""}, "It has readme"), ({"voidcloud.json": "{"}, "typing mistake"), ({"app.py": "import streamlit as st"}, "Streamlit")): self.assertIn(part, self.plan(files)[0], files)

class OtherApps(Server):
    def zip(self, **files):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z: [z.writestr(n.replace("__", "/").replace("_DOT_", "."), t) for n, t in files.items()]
        return b.getvalue()
    def test_a_port_in_the_code(self):
        """Most programs from the internet have their own port in the code."""
        code = "from http.server import *\nclass H(BaseHTTPRequestHandler):\n    def do_GET(s): s.send_response(200); s.send_header('Content-Length', '2'); s.end_headers(); s.wfile.write(b'hi')\n    def log_message(s, *a): pass\nHTTPServer(('0.0.0.0', 5000), H).serve_forever()\n"
        self.assertEqual(self.req("PUT", "/apps/o", self.zip(server_DOT_py=code))[0], 200); self.until(lambda: self.req("GET", "/apps/o")[1]["web"]); self.assertEqual(self.visit("o"), (200, b"hi")); self.assertIn("asked for port 5000", self.req("GET", "/apps/o/logs")[1]); self.assertEqual(self.req("GET", "/apps/o")[1]["kind"], "Python, from server.py")
    def test_pages_of_a_web_app(self):
        self.req("PUT", "/apps/s", self.zip(dist__index_DOT_html="home", dist__about_DOT_html="about")); self.until(lambda: self.req("GET", "/apps/s")[1]["web"]); h = {"Accept": "text/html"}
        self.assertEqual([self.visit("s", p, headers=h)[1] for p in ("/", "/about", "/settings/me")], [b"home", b"about", b"home"]); self.assertEqual(self.visit("s", "/x.js", headers=h)[0], 404)
    def test_start_command_and_version_before(self):
        code = lambda t: self.zip(a_DOT_py=f"import time; print('{t}', flush=True); time.sleep(60)", b_DOT_py="print('b')"); logs = lambda: self.req("GET", "/apps/c/logs")[1]
        c, d = self.req("PUT", "/apps/c", code("one")); self.assertEqual(c, 400); self.assertIn("start command", d["error"]); self.assertEqual(self.req("GET", "/apps")[1]["apps"], [])
        self.assertEqual(self.req("PUT", "/apps/c?start=python3%20a.py", code("one"))[0], 200); self.until(lambda: "one" in logs()); a = self.req("GET", "/apps/c")[1]; self.assertEqual((a["start"], a["previous"]), ("python3 a.py", False))
        self.assertEqual(self.req("PUT", "/apps/c", code("two"))[0], 200); self.until(lambda: "two" in logs()); (self.apps / "c/data/keep").write_text("x")  # the start command stays
        for want in ("one", "two"): n = logs().count(want); self.assertEqual(self.req("POST", "/apps/c/undo")[0], 200); self.until(lambda: logs().count(want) > n); self.assertTrue((self.apps / "c/data/keep").exists())
        self.assertEqual(self.req("POST", "/apps/c/startline", b'{"start": ""}')[0], 400); self.assertEqual(self.req("POST", "/apps/c/startline", b'{"start": "a\\nb"}')[0], 400); self.assertEqual(self.req("POST", "/apps/c/startline", b'{"start": "python3 b.py"}')[1]["start"], "python3 b.py")
    def test_power_cut_during_an_update(self):
        self.req("PUT", "/apps/p?file=main.py", b"print(1)"); a = self.apps / "p"; (a / "previous").mkdir(); (a / "code").rename(a / "previous/code"); (self.apps / ".new-x").mkdir(); self.assertEqual(self.mod["apps"].names(), [])
        with mock.patch("builtins.print"): self.mod["apps"].mend()
        self.assertEqual((self.mod["apps"].names(), (self.apps / ".new-x").exists(), (a / "previous").exists()), (["p"], False, False))
    def test_packages(self):
        """The real download is left out: a stand-in for pip puts a package in place."""
        import launch
        with tempfile.TemporaryDirectory() as d:
            at, data = Path(d, "code"), Path(d, "data"); at.mkdir(); data.mkdir(); (at / "requirements.txt").write_text("thing\n"); old = os.getcwd(); seen = []
            def run(cmd, env): seen.append(cmd); self.assertTrue((data / ".voidcloud-doing").exists()); Path(cmd[cmd.index("--target") + 1], "thing.py").write_text("x = 1"); return mock.Mock(returncode=len(seen) > 2)
            try:
                os.chdir(at)
                with mock.patch("subprocess.run", run), mock.patch("builtins.print"):
                    p = launch.packages(str(data)); launch.packages(str(data)); self.assertEqual(len(seen), 1); self.assertTrue(Path(p, "thing.py").exists()); self.assertIn(":all:", seen[0]); (at / "requirements.txt").write_text("thing==2\n"); launch.packages(str(data)); self.assertEqual(len(seen), 2)
                    (at / "requirements.txt").write_text("thing==3\n"); self.assertRaises(SystemExit, launch.packages, str(data)); self.assertTrue(Path(p, "thing.py").exists()); self.assertEqual([x.name for x in data.iterdir()], [launch.PACKAGES])
            finally: os.chdir(old)
    def test_packages_by_hand(self):
        self.req("PUT", "/apps/i?file=main.py", b"import yaml_x"); reason = self.mod["apps"].reason("ModuleNotFoundError: No module named 'yaml'", 1); self.assertEqual((reason["fix"], reason["package"]), ("package", "PyYAML"))
        with mock.patch.object(self.mod["apps"], "turn_on"):
            for bad in (["-r /etc/passwd"], ["--index-url=x"], ["a b"], ["https://x/y.whl"], "flask", ["x;y"]): self.assertEqual(self.req("POST", "/apps/i/packages", json.dumps({"packages": bad}).encode())[0], 400, bad)
            self.assertEqual(self.req("POST", "/apps/i/packages", b'{"packages": ["PyYAML", "uvicorn[standard]>=0.3,<1"]}')[1]["packages"], ["PyYAML", "uvicorn[standard]>=0.3,<1"])
        self.assertIn('VOIDCLOUD_PACKAGES="PyYAML uvicorn[standard]>=0.3,<1"', (self.apps / "i/env").read_text())
    def test_code_file_by_file(self):
        self.req("PUT", "/apps/m", self.zip(main_DOT_py="import time, lib; print(lib.X, flush=True); time.sleep(60)", lib_DOT_py="X = 'first'", node_modules__x_DOT_js="1", pic_DOT_bin=b"\xff\xfe")); logs = lambda: self.req("GET", "/apps/m/logs")[1]; self.until(lambda: "first" in logs()); f = lambda m, p, b=None, x="": self.req(m, f"/apps/m/file?path={p}{x}", b)
        self.assertEqual([x["path"] for x in self.req("GET", "/apps/m/tree")[1]["files"]], ["lib.py", "main.py", "pic.bin"]); self.assertEqual(f("GET", "lib.py")[1]["text"], "X = 'first'"); self.assertEqual(f("GET", "pic.bin")[0], 415)
        self.assertEqual(f("PUT", "lib.py", b"X = 'second one'", "&restart=1")[0], 200); self.until(lambda: "second one" in logs()); self.assertEqual(f("PUT", "new/deep/x.txt", b"")[0], 200); self.assertEqual((self.apps / "m/code/new/deep").stat().st_mode & 0o777, 0o755); self.assertEqual(len(f("DELETE", "new/deep/x.txt")[1]["files"]), 3)
        (self.apps / "m/code/out").symlink_to("/etc")
        for bad in ("../env", "..%2f..%2fx", "", "/", "out/passwd", "out", "a%00b"): self.assertIn(f("GET", bad)[0], (400, 404), bad); self.assertEqual(f("PUT", bad, b"x")[0], 400, bad)
        self.assertEqual(f("PUT", "new", b"x")[0], 409); self.assertEqual([x.name for x in self.apps.glob(".new-*")], [])
        self.req("POST", "/library/household/install", b"{}"); self.assertEqual(self.req("GET", "/apps/household/tree")[0], 400); self.assertEqual(self.req("PUT", "/apps/household/file?path=main.py", b"x")[0], 400)
        self.req("PUT", "/apps/k?file=main.py", b"print(1)"); self.assertEqual(self.req("DELETE", "/apps/k/file?path=main.py")[0], 409)
    def test_only_admins_hear_of_broken_apps(self):
        from types import SimpleNamespace as N
        self.req("PUT", "/apps/b", self.zip(main_DOT_py="import nothing_like_this")); A = self.mod["apps"]; self.until(lambda: A.alerts(N(admin=True))); self.assertEqual(A.alerts(N(admin=False)), [])
    def test_folder_it_may_read(self):
        self.req("PUT", "/apps/look?file=main.py", b"import os,time\nprint(sorted(os.listdir(os.environ['SHARED_DIR'])) if 'SHARED_DIR' in os.environ else 'nothing', flush=True)\ntime.sleep(60)\n"); files = self.data / "files"; (files / "Pics").mkdir(parents=True, exist_ok=True); (files / "Pics/a.jpg").write_text("x"); (files / "link").symlink_to("/etc")
        go = lambda f: self.req("POST", "/apps/look/folder", json.dumps({"folder": f}).encode()); said = lambda t: self.until(lambda: self.req("GET", "/apps/look/logs")[1].strip().split("\n")[-1].startswith(t)); said("nothing"); self.assertEqual(go("shared/Pics")[1]["folder"], "shared/Pics"); said("['a.jpg']")
        for bad, code in (("shared", 400), ("mine", 400), ("shared/none", 404), ("shared/link", 404), ("shared/../../accounts", 400), ("shared/USB-X", 400), (5, 400)): self.assertEqual(go(bad)[0], code, bad)
        self.assertEqual(self.req("GET", "/apps/look")[1]["folder"], "shared/Pics"); self.assertEqual(go("")[1]["folder"], ""); said("nothing"); go("shared/Pics"); self.assertEqual(self.req("DELETE", "/apps/look")[0], 200); self.assertTrue((files / "Pics/a.jpg").exists()); self.assertIn("BindReadOnlyPaths=-/srv/data/voidcloud/apps/%i/see:/srv/data/files", (P / "server/voidapp@.service").read_text())
    def test_data_put_back(self):
        self.req("PUT", "/apps/d", self.zip(main_DOT_py="import time; time.sleep(60)")); d = self.apps / "d/data"; (d / "sub").mkdir(); (d / "sub/x.txt").write_text("old"); (d / ".voidcloud-packages").mkdir()
        url = self.req("POST", "/apps/d/backup")[1]["url"]
        with urllib.request.urlopen(self.url + url) as r: copy = r.read()
        (d / "sub/x.txt").write_text("new"); (d / "more").write_text("1"); self.assertEqual(self.req("PUT", "/apps/d/restore", copy)[0], 200); self.assertEqual((d / "sub/x.txt").read_text(), "old"); self.assertFalse((d / "more").exists()); self.assertTrue((d / ".voidcloud-packages").is_dir()); self.until(lambda: self.req("GET", "/apps/d")[1]["state"] == "running")
        self.assertEqual(self.req("POST", "/apps/d/restore?undo=1", b"")[0], 200); self.assertEqual((d / "sub/x.txt").read_text(), "new"); self.assertTrue((d / "more").exists())
        for bad in (b"nope", self.zip(main_DOT_py="1"), copy[:-40]): self.assertEqual(self.req("PUT", "/apps/d/restore", bad)[0], 400)
        self.assertEqual((d / "sub/x.txt").read_text(), "new"); self.req("POST", "/apps/d/stop"); self.req("PUT", "/apps/d/restore", copy); self.assertNotEqual(self.req("GET", "/apps/d")[1]["state"], "running")
        d.rename(self.apps / "d/data-before-x"); __import__("shutil").rmtree(self.apps / "d/data-before"); (self.apps / "d/data-before-x").rename(self.apps / "d/data-before"); self.mod["apps"].mend(); self.assertEqual((d / "sub/x.txt").read_text(), "old")  # the power went in between
    def test_look_and_usage(self):
        self.req("PUT", "/apps/l", self.zip(main_DOT_py="import time; time.sleep(60)", voidcloud_DOT_json='{"icon": "heart", "color": 99}')); self.assertEqual(self.req("GET", "/apps/l")[1]["look"], {"icon": "heart"}); L = lambda b: self.req("POST", "/apps/l/look", json.dumps(b).encode())
        self.assertEqual(L({"icon": "star", "color": 3})[1]["look"], {"icon": "star", "color": 3}); self.assertEqual([L(b)[0] for b in ({"icon": "<b>"}, {"color": 9}, {"color": True}, {"icon": 3})], [400] * 4); self.assertEqual(L({})[1]["look"], {"icon": "heart"})
        (self.apps / "l/data/x").write_bytes(b"1" * 500); self.mod["apps"].measure(); u = self.req("GET", "/apps/l/usage")[1]; self.assertEqual((u["data"], u["whole"], len(u["past"])), (500, True, 1)); self.assertEqual(u["past"][0][1], u["memory"]); self.assertTrue(u["memory"]); self.assertIn("available", self.req("GET", "/apps")[1]["box"])
    def test_shop_knows_every_app(self):
        r = self.req("GET", "/library")[1]; placed = [i for s in r["shelves"] for i in s[2]]; self.assertEqual(r["error"], ""); self.assertEqual(len(placed), len(set(placed))); self.assertTrue(set(r["front"]) <= {a["id"] for a in r["apps"]})
        for a in r["apps"]: self.assertIn(a["id"], placed); self.assertGreater(len(a["store"]["points"]), 1, a["id"]); self.assertIn(a["access"], ("people", "admins", "public"))
        for e in self.req("GET", "/extras")[1]["extras"]: e["id"] in ("video", "audio") or self.assertIn(e["id"], placed)
    def test_tools(self):
        r = self.req("GET", "/tools")[1]; self.assertEqual([t["id"] for t in r["tools"]], ["node", "pip", "kiwix", "radicale", "php", "git", "mqtt", "media", "steam", "qemu"]); self.assertEqual(self.req("POST", "/tools/node")[0], 200); self.assertIn("tool-node", self.box.done); self.assertTrue(self.req("GET", "/tools")[1]["tools"][0]["ready"]); self.assertEqual(self.req("POST", "/tools/gcc")[0], 404)
        self.assertTrue(any(__import__("re").fullmatch(rx, "tool-pip") for rx, _ in helper.ACTIONS))

    def test_what_an_app_needs_comes_first(self):
        """An app that needs a program from Debian waits for it, whoever installs it and however. Then it starts by itself."""
        busy, works = threading.Event(), [True]; self.box.has_tool = lambda t: t in self.box.on; self.box.job_running = lambda a: a == "tool-node" and busy.is_set(); self.box.job_result = lambda a: {"error": "no internet"} if a == "tool-node" and not works[0] else {}
        def job(a, wait=True): self.box.done.append(a); busy.set(); threading.Timer(.3, lambda: (works[0] and self.box.on.add("node"), busy.clear())).start()
        with mock.patch.object(self.box, "job", job), mock.patch("time.sleep", lambda s, real=time.sleep: real(min(s, .05))):
            z = self.tar(("voidcloud.json", b'{"title":"Needy","tool":"node"}', tarfile.REGTYPE), ("main.py", b"import time\nprint('up', flush=True)\ntime.sleep(60)", tarfile.REGTYPE)); works[0] = False; a = self.req("PUT", "/apps/n", z)[1]; self.assertEqual((a["state"], a["doing"]), ("starting", "Getting Node.js"))
            a = self.until(lambda: (x := self.req("GET", "/apps/n")[1])["state"] == "failed" and x); self.assertIn("no internet", a["why"]); self.assertNotIn("n", self.box.procs); self.assertTrue(any("Needy stopped" in x["text"] for x in self.mod["apps"].alerts(mock.Mock(admin=True))))
            works[0] = True; self.req("POST", "/apps/n/start"); self.until(lambda: self.req("GET", "/apps/n")[1]["state"] == "running"); self.assertFalse((self.apps / "n/waiting").exists()); self.assertEqual(self.box.done.count("tool-node"), 2)

class Sturdy(Server):
    """Cut lines, power cuts and odd names."""
    def test_settings_survive_damage(self):
        import store
        f = Path(self.tmp.name, "a.json"); store.save(f, {"a": 1}); store.save(f, {"a": 2}); self.assertEqual(store.load(f, {}), {"a": 2}); f.write_text('{"a":')
        with mock.patch("builtins.print") as p: self.assertEqual(store.load(f, {}), {"a": 1}); self.assertIn("damaged", p.call_args[0][0])
        self.assertEqual(json.loads(f.read_text()), {"a": 1}); self.assertEqual(store.load(Path(self.tmp.name, "none.json"), []), []); self.assertEqual(f.stat().st_mode & 0o777, 0o600)
    def test_upload_goes_on_after_a_cut(self):
        import socket
        self.req("POST", "/files/folder?path=shared/d"); body = os.urandom(9 << 20); at = "/files?path=shared/d/big.bin&part=" + "ab" * 16
        with socket.create_connection(("127.0.0.1", self.s.server_port)) as s: s.sendall(f"PUT {at}&at=0&total={len(body)} HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {TOKEN}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body[:5 << 20]); time.sleep(.5)
        how = lambda: self.req("GET", at.replace("/files?", "/files/half?"))[1]; have = self.until(lambda: how()["at"]); self.assertTrue(2 << 20 <= have <= 5 << 20); self.assertEqual(self.req("GET", "/files?path=shared/d")[1]["entries"], [])
        self.assertEqual(self.req("PUT", f"{at}&at={have + 4096}&total={len(body)}", body[have + 4096:])[0], 409); self.assertEqual(self.req("PUT", f"{at}&at={have}&total=5", body[have:])[0], 400)
        self.assertEqual(self.req("PUT", f"{at}&at={have}&total={len(body)}", body[have:]), (200, {"saved": "big.bin"})); self.assertEqual((self.files / "d/big.bin").read_bytes(), body); self.assertEqual(how(), {"at": 0, "saved": "big.bin"}); self.assertEqual(list((self.data / "tmp").iterdir()), [])
    def test_replaced_files_go_to_the_trash(self):
        self.req("PUT", "/files?path=shared/a.txt", b"old"); self.assertEqual(self.req("PUT", "/files?path=shared/a.txt", b"new")[0], 409); self.assertEqual(self.req("PUT", "/files?path=shared/a.txt&overwrite=1", b"new")[0], 200); self.req("PUT", "/files?path=shared/a.txt&overwrite=1", b"newer")
        t = self.req("GET", "/files/trash")[1]["entries"]; self.assertEqual(len(t), 1); self.assertEqual(self.req("POST", f"/files/trash/{t[0]['id']}/restore?space=shared")[1]["restored"], "a (2).txt"); self.assertEqual((self.files / "a (2).txt").read_text(), "old")
    def test_moving_keeps_what_was_not_copied(self):
        f = self.mod["files"]; src = self.files / "from"; to = self.files / "to"; (src / "in").mkdir(parents=True); to.mkdir(); (src / "a").write_text("a"); (src / "in/b").write_text("b"); (src / "link").symlink_to("a")
        job = {"state": "waiting", "what": "Moving", "name": "from", "size": 0, "done": 0, "note": ""}; f.work(job, src, to, True); self.assertEqual(job["state"], "done"); self.assertIn("stayed", job["note"]); self.assertEqual((to / "from/in/b").read_text(), "b"); self.assertEqual([x.name for x in src.iterdir()], ["link"])
    def test_unpack(self):
        d = self.files; b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z: z.writestr("x/one.txt", "1"); z.writestr("two.txt", "2"); z.writestr("__MACOSX/z", "")
        (d / "p.zip").write_bytes(b.getvalue()); (d / "q.tar.gz").write_bytes(self.tar(("only/a.txt", b"hello", tarfile.REGTYPE))); (d / "bad.zip").write_bytes(b"nope"); (d / "evil.tar").write_bytes(self.tar(("../../evil", b"x", tarfile.REGTYPE)))
        def go(n): k = self.req("POST", "/files/unpack?path=shared/" + n)[1]["job"]; return self.until(lambda: next((j for j in self.req("GET", "/files/jobs")[1]["jobs"] if j["id"] == k and j["state"] in ("done", "failed")), None))
        self.assertEqual([go(n)["state"] for n in ("p.zip", "q.tar.gz")], ["done", "done"]); self.assertEqual(((d / "p/x/one.txt").read_text(), (d / "p/two.txt").read_text(), (d / "only/a.txt").read_text()), ("1", "2", "hello"))
        with mock.patch("builtins.print"): self.assertIn("damaged", go("bad.zip")["error"]); self.assertEqual(go("evil.tar")["state"], "failed")
        self.until(lambda: not list((self.data / "tmp").iterdir())); self.assertEqual(self.req("POST", "/files/unpack?path=shared/p")[0], 400)
    def test_odd_names(self):
        """Names on old drives are not always proper text. A Mac refuses to make one, so only the way there is checked."""
        f = self.mod["files"]; name = os.fsdecode(b"caf\xe9.txt"); real = f.at.__func__; got = []
        with mock.patch.object(type(f), "at", lambda s, u, rel, need=True: got.append(rel) or real(s, u, "shared")): self.req("GET", "/files?path=shared/caf%E9.txt")
        self.assertEqual(got, ["shared/" + name])
    def test_problems_are_written_down(self):
        def boom(*a): raise RuntimeError("secret plan 7")
        with mock.patch.object(self.box, "history", boom), mock.patch("builtins.print"): c, d = self.req("GET", "/system/history"); self.req("GET", "/system/history")
        self.assertEqual(c, 500); self.assertIn("Problems", d["error"]); p = self.req("GET", "/system/problems")[1]["problems"]; self.assertEqual((len(p), p[0]["times"]), (1, 2)); self.assertIn("boom", p[0]["detail"]); self.assertIn("secret plan", self.req("GET", "/help/report")[1])
        self.assertEqual(self.req("POST", "/problems", b'{"where": "#/apps", "text": "x is undefined"}')[0], 200); self.assertEqual(self.req("POST", "/problems", b"{}")[0], 400); self.assertEqual(len(self.req("GET", "/system/problems")[1]["problems"]), 2)
        told = " ".join(a["text"] for a in self.req("GET", "/overview/alerts")[1]["alerts"]); self.assertIn(p[0]["where"], told); self.assertNotIn("undefined", told)  # a slip in a page is under System only
        self.assertEqual(len(self.req("DELETE", "/system/problems?id=" + p[0]["id"])[1]["problems"]), 1); self.assertEqual(self.req("DELETE", "/system/problems")[1]["problems"], [])
    def test_plain_words_for_the_system(self):
        for n, code in ((28, 507), (30, 500), (5, 500), (2, 404)):
            with mock.patch.object(self.box, "history", side_effect=OSError(n, "x")), mock.patch("builtins.print"): self.assertEqual(self.req("GET", "/system/history")[0], code)

class RealStart(unittest.TestCase):
    def test_starts_in_a_fresh_python(self):
        """The test runner has already imported extra modules, which can hide a missing import."""
        p = subprocess.Popen([sys.executable, "-u", str(P / "tests/demo.py"), "0"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            line = p.stdout.readline(); self.assertIn("open http", line); url, token = line.split()[1].split("/#token=")
            with urllib.request.urlopen(urllib.request.Request(url + "/modules", headers={"Authorization": "Bearer " + token})) as r: m = json.load(r)
            self.assertEqual((len(m["modules"]), m["broken"]), (12, []))
        finally: p.terminate(); p.wait(10); p.stdout.close()

class Library(Server):
    def js(self, m, p, d): return self.req(m, p, json.dumps(d).encode())
    def install(self, i, **settings):
        c, a = self.js("POST", f"/library/{i}/install", {"settings": settings}); self.assertEqual(c, 200, a); self.base = f"http://127.0.0.1:{a['port']}"; self.visit(i, "/kit/style.css")
        self.until(lambda: "is ready" in self.req("GET", f"/apps/{i}/logs")[1])
        def up():
            try: return self.app("GET", "/kit/style.css")[0] == 200
            except OSError: return False
        self.until(up); return a
    def app(self, m, p, body=None, host=None, page=True, login=True):
        h = {**({"X-App": "1"} if page else {}), **({"Cookie": self.cookie} if login else {})}
        if host: h["Host"] = host
        b = json.dumps(body).encode() if isinstance(body, dict) else body
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + p, b, h, method=m), timeout=15) as r: c, raw = r.status, r.read()
        except urllib.error.HTTPError as e: c, raw = e.code, e.read()
        try: return c, json.loads(raw)
        except ValueError: return c, raw
    def test_catalog(self):
        from pathlib import Path as Q
        apps = self.req("GET", "/library")[1]["apps"]; self.assertLessEqual({"monitor", "website", "radio", "podcasts", "weather", "cameras", "household", "minecraft", "wiki", "navidrome", "calendar", "books", "freshrss", "kanboard", "dokuwiki", "ntfy"}, {a["id"] for a in apps}); icons = (P / "server/web/icons.js").read_text()
        for a in apps: self.assertTrue(a["title"] and a["about"] and a["version"]); self.assertIn(a["id"] + ":", icons); self.assertTrue((P / "apps" / a["id"] / "app.js").is_file())
        for bad in ("nope", "kit", "..", "..%2fmodules"): self.assertEqual(self.js("POST", f"/library/{bad}/install", {})[0], 404, bad)
        self.assertEqual(self.req("GET", "/apps")[1]["apps"], [])
    def test_new_apps(self):
        E = lambda **k: {"text": "Bins", "day": "2026-01-31", "time": "", "repeat": "month", **k}
        self.install("household"); self.assertEqual(self.app("POST", "/events", E())[0], 200); i = self.app("GET", "/events")[1]["events"][0]["id"]; self.assertEqual(self.app("PUT", "/events/" + i, E(text="Bins, out", time="18:30"))[0], 200)
        for bad in (E(day="x"), E(time="25:00"), E(repeat="never"), E(text="")): self.assertEqual(self.app("POST", "/events", bad)[0], 400)
        t = str(self.app("GET", "/calendar.ics")[1]); self.assertIn("RRULE:FREQ=MONTHLY", t); self.assertIn("DTSTART:20260131T183000", t); self.assertEqual(self.app("DELETE", "/events/" + i)[0], 200); self.assertEqual(self.app("DELETE", "/events/" + i)[0], 404)
        i = self.app("POST", "/recipes", {"title": "Soup", "needs": "Leek\nWater", "steps": "Boil"})[1]["id"]; self.assertEqual(len(self.app("GET", "/recipes?q=leek")[1]["recipes"]), 1); self.assertEqual(self.app("GET", "/recipes?q=beef")[1]["recipes"], []); self.assertEqual(self.app("GET", "/recipes/" + i)[1]["steps"], "Boil"); self.assertEqual(self.app("PUT", "/recipes/" + i, {"title": "Soup 2"})[0], 200); self.assertEqual(self.app("DELETE", "/recipes/" + i)[0], 200)
    def test_internet_apps_stay_out_of_the_home_network(self):
        self.install("radio"); self.assertEqual(self.app("POST", "/own", {"name": "Mine", "url": self.url + "/"})[0], 200); s = self.app("GET", "/stations")[1]["stations"][0]; code, r = self.app("GET", "/play/" + s["id"]); self.assertEqual(code, 400); self.assertIn("not on the internet", str(r)); self.assertEqual(self.app("POST", "/own", {"name": "x", "url": "file:///etc/passwd"})[0], 400); self.assertEqual(self.app("GET", "/search?by=url&q=x")[0], 400); self.assertEqual(self.app("DELETE", "/stations/" + s["id"])[0], 200); self.assertEqual(self.app("GET", "/play/nope")[0], 404)
        self.install("podcasts"); self.assertEqual(self.app("POST", "/shows", {"url": "http://192.168.1.1/feed"})[0], 400); self.assertEqual(self.app("GET", "/shows")[1], {"shows": []}); self.assertEqual(self.app("GET", "/shows/nope")[0], 404)
        self.install("weather"); self.assertEqual(self.app("POST", "/places", {"name": "Here", "lat": 51.5, "lon": 0})[0], 200); self.assertEqual(self.app("POST", "/places", {"name": "x", "lat": 91, "lon": 0})[0], 400); self.assertEqual(self.app("DELETE", "/places/0")[0], 200); self.assertEqual(self.app("GET", "/forecast/0")[0], 404)
    def test_page_rules(self):
        self.install("household"); self.assertEqual(self.app("POST", "/lists", {"name": "Shop"})[0], 200); n = lambda: len(self.app("GET", "/lists")[1]["lists"]); had = n()
        self.assertEqual(self.app("GET", "/lists", login=False)[0], 401); self.assertEqual(self.app("POST", "/lists", {"name": "x"}, page=False)[0], 403); self.assertEqual(self.app("GET", "/lists", host="evil.example.com")[0], 403); self.assertIn(b"/kit/app.js", self.app("GET", "/")[1])
        for bad in ("/kit/main.py", "/kit/..%2fmain.py", "/kit/voidcloud.json", "/kit/serve.php", "/main.py"): self.assertEqual(self.app("GET", bad)[0], 404, bad)
        a = self.js("POST", "/library/household/install", {"name": "household"}); self.assertEqual(a[0], 200); self.until(lambda: self.quiet("/lists")); self.assertEqual(n(), had)  # an update keeps the data
    def quiet(self, p):
        try: return self.app("GET", p)[0] == 200
        except OSError: return False
    def test_lists(self):
        self.install("household"); i = self.app("POST", "/lists", {"name": "Shop"})[1]["id"]
        for t in ("milk", "eggs"): self.app("POST", f"/lists/{i}/items", {"text": t})
        k = self.app("GET", "/lists")[1]["lists"][0]["items"][0]["id"]; self.app("PUT", f"/lists/{i}/items/{k}", {"done": True}); self.app("POST", f"/lists/{i}/clear"); self.assertEqual([x["text"] for x in self.app("GET", "/lists")[1]["lists"][0]["items"]], ["eggs"]); self.assertEqual(self.app("POST", "/lists", {"name": " "})[0], 400); self.assertEqual(self.app("DELETE", "/lists/" + i)[0], 200)
    def test_chores(self):
        self.install("household"); A = self.app; a = {"text": "Bins", "every": 7, "due": "2026-01-01", "who": ["Ann", "Ben", " Ann "]}; self.assertEqual(A("POST", "/chores", a)[0], 200); c = lambda: A("GET", "/chores")[1]["chores"][0]; i = c()["id"]; self.assertEqual(c()["who"], ["Ann", "Ben"])
        self.assertEqual(A("POST", f"/chores/{i}/done", {"day": "2026-01-03"})[0], 200); self.assertEqual((c()["due"], c()["turn"], c()["log"][0]["turn"]), ("2026-01-10", 1, "Ann")); A("PUT", "/chores/" + i, {**a, "due": "2026-01-10", "who": ["Cleo", "Ann", "Ben"]}); self.assertEqual(c()["turn"], 2)  # still Ben
        A("POST", f"/chores/{i}/done", {"day": "2026-01-10"}); self.assertEqual(c()["turn"], 0); A("POST", f"/chores/{i}/undo", {}); self.assertEqual((c()["due"], c()["turn"]), ("2026-01-10", 2)); A("PUT", "/chores/" + i, {**a, "every": 0, "who": []}); A("POST", f"/chores/{i}/done", {"day": "2026-01-10"}); self.assertEqual(c()["due"], "")
        for bad in ({"every": True}, {"every": 999}, {"due": "x"}, {"who": "Ann"}, {"text": " "}): self.assertEqual(A("POST", "/chores", {**a, **bad})[0], 400, bad)
        self.assertEqual(A("DELETE", "/chores/" + i)[0], 200)
    def test_money(self):
        self.install("household"); A = self.app; i = A("POST", "/pots", {"name": "Flat", "sign": "£", "people": ["Ann", "Ben", "Cleo"]})[1]["id"]; p = lambda: A("GET", "/pots")[1]["pots"][0]; pay = lambda c, by, for_, **k: A("POST", f"/pots/{i}/entries", {"text": "x", "cents": c, "by": by, "for": for_, "day": "2026-01-01", **k})[0]
        self.assertEqual([pay(1000, "Ann", ["Ann", "Ben", "Cleo"]), pay(301, "Ben", ["Ann", "Cleo"]), pay(1, "Cleo", ["Ann", "Ben", "Cleo"])], [200] * 3); s = p(); self.assertEqual(sum(s["sums"].values()), 0); self.assertLessEqual(len(s["pay"]), 2); left = dict(s["sums"])
        for x in s["pay"]: left[x["from"]] += x["cents"]; left[x["to"]] -= x["cents"]; self.assertEqual(pay(x["cents"], x["from"], [x["to"]], back=True), 200)
        self.assertEqual(set(left.values()), {0}); self.assertEqual((set(p()["sums"].values()), p()["pay"]), ({0}, []))
        for bad in ((0, "Ann", ["Ben"]), (1.5, "Ann", ["Ben"]), (True, "Ann", ["Ben"]), (5, "Zed", ["Ben"]), (5, "Ann", []), (5, "Ann", ["Ben", "Ben"]), (5, "Ann", [["Ben"]])): self.assertEqual(pay(*bad), 400, bad)
        self.assertEqual(A("PUT", "/pots/" + i, {"name": "Flat", "sign": "£", "people": ["Ann", "Ben"]})[0], 409); self.assertEqual(A("PUT", "/pots/" + i, {"name": "F", "sign": "€", "people": ["Ann", "Ben", "Cleo", "Dan"]})[0], 200); self.assertEqual(p()["sums"]["Dan"], 0); self.assertEqual(A("POST", "/pots", {"name": "x", "sign": "£", "people": ["A", "A "]})[0], 400)
    def test_monitor(self):
        self.install("monitor"); self.assertEqual(self.app("POST", "/targets", {"name": "a", "address": "file:///etc/passwd"})[0], 400)
        for n, a in (("up", self.url), ("down", "127.0.0.1:1"), ("missing", self.url + "/nope.js")): self.assertEqual(self.app("POST", "/targets", {"name": n, "address": a})[0], 200)
        t = {x["name"]: x for x in self.app("GET", "/targets")[1]["targets"]}; self.assertIsNone(t["down"]["recent"][0][1]); self.assertEqual(t["down"]["up"], 0); self.assertTrue(t["up"]["recent"][0][1])
    def test_website(self):
        self.install("website"); self.assertIn(b"empty", self.app("GET", "/", login=False)[1]); self.assertEqual(self.app("GET", "/manage", login=False)[0], 401); self.assertEqual(self.app("PUT", "/manage/file?path=index.html", b"x", login=False)[0], 401); self.assertEqual(self.app("GET", "/manage")[0], 200)
        def z(**f):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as a:
                for k, v in f.items(): a.writestr(k.replace("__", "/").replace("_", "."), v)
            return b.getvalue()
        self.assertEqual(self.app("PUT", "/manage/zip", z(my__index_html="<h1>one", my__css__a_css="b{}"))[0], 200); self.assertEqual(self.app("GET", "/")[1], b"<h1>one"); self.assertEqual(self.app("GET", "/css/a.css")[1], b"b{}")
        self.assertEqual(self.app("PUT", "/manage/zip", z(readme="x"))[0], 400); self.assertEqual(self.app("PUT", "/manage/zip", b"junk")[0], 400); self.assertEqual(self.app("GET", "/")[1], b"<h1>one")
        b = io.BytesIO(); a = zipfile.ZipFile(b, "w"); a.writestr("../../evil", "x"); a.writestr("index.html", "x"); a.close(); self.assertEqual(self.app("PUT", "/manage/zip", b.getvalue())[0], 400)
        for bad in ("/..%2f..%2fenv", "/%2e%2e/%2e%2e/env"): self.assertEqual(self.app("GET", bad)[0], 400, bad)
        self.assertEqual(self.app("PUT", "/manage/file?path=../x", b"x")[0], 400); self.app("PUT", "/manage/file?path=p/two.html", b"two"); self.assertEqual(self.app("GET", "/p/two.html")[1], b"two")
    def test_settings(self):
        code = "import os; print(sorted((k, v) for k, v in os.environ.items() if k.startswith('MY_')))"; self.req("PUT", "/apps/s?file=main.py", code.encode()); odd = 'a "b" \\n $HOME \'c\' é #x'
        self.assertEqual(self.js("PUT", "/apps/s/settings", {"extra": {"MY_A": odd}})[0], 200); self.js("POST", "/apps/s/start", {}); self.until(lambda: repr([("MY_A", odd)]) in self.req("GET", "/apps/s/logs")[1]); self.assertEqual(self.req("GET", "/apps/s/settings")[1]["extra"], {"MY_A": odd})
        for bad in ({"PORT": "1"}, {"lower": "x"}, {"MY_A": "a\nPORT=1"}, {"MY_A": 5}, {"DATA_DIR": "/"}): self.assertEqual(self.js("PUT", "/apps/s/settings", {"extra": bad})[0], 400, bad)
        self.assertEqual((self.apps / "s/env").stat().st_mode & 0o777, 0o600); self.assertEqual(self.js("POST", "/library/weather/install", {"name": "s"})[0], 409)
        self.assertEqual(self.req("PUT", "/apps/notes", self.tar(("main.py", b"1", tarfile.REGTYPE), ("voidcloud.json", b'{"settings": [{"key": "PASSWORD", "type": "password"}]}', tarfile.REGTYPE)))[0], 200); self.js("PUT", "/apps/notes/settings", {"values": {"PASSWORD": "pw"}}); s = self.req("GET", "/apps/notes/settings")[1]["fields"][0]; self.assertEqual((s["value"], s["set"]), ("", True)); self.js("PUT", "/apps/notes/settings", {"values": {"PASSWORD": ""}}); self.assertTrue(self.req("GET", "/apps/notes/settings")[1]["fields"][0]["set"]); self.js("PUT", "/apps/notes/settings", {"values": {}, "clear": ["PASSWORD"]}); self.assertFalse(self.req("GET", "/apps/notes/settings")[1]["fields"][0]["set"])
    def test_update_notice_and_backup(self):
        self.install("household"); self.app("POST", "/lists", {"name": "Shop"}); self.assertFalse(self.req("GET", "/apps/household")[1]["update"]); src = self.apps / "household/source.json"; src.write_text('{"library": "household", "version": 0}'); self.assertTrue(self.req("GET", "/apps/household")[1]["update"]); self.assertIn("new version of Household", json.dumps(self.req("GET", "/overview/alerts")[1]))
        with urllib.request.urlopen(self.url + self.req("POST", "/apps/household/backup")[1]["url"]) as r: self.assertIn("household-data.zip", r.headers["Content-Disposition"]); self.assertIn("data/lists.json", zipfile.ZipFile(io.BytesIO(r.read())).namelist())

class FileTools(Files):
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None
    def test_stars_recent_and_details(self):
        self.put("mine/d/a.txt", b"12345", "&parents=1"); self.put("mine/d/in/b.jpg", b"123", "&parents=1"); self.put("shared/s.txt", b"s"); star = lambda p, on=1, who="bob": self.go("POST", f"/files/star?path={p}&on={on}", who)[0]; stars = lambda who="bob": [(e["path"], e["folder"]) for e in self.go("GET", "/files/places", who)[1]["stars"]]
        self.assertEqual([star("mine/d"), star("shared/s.txt"), star("shared/s.txt", 1, "cat"), star("mine"), star("mine/nope"), star("mine/d", 1, "cat")], [200, 200, 200, 400, 404, 404]); self.assertEqual(stars(), [("mine/d", True), ("shared/s.txt", False)])
        i = self.go("GET", "/files/info?path=mine/d")[1]; self.assertEqual((i["files"], i["folders"], i["size"], i["star"], i["whole"]), (2, 1, 8, True, True)); self.assertEqual(self.go("GET", "/files/info?path=mine/d", "cat")[0], 404)
        self.go("POST", "/files/rename?path=mine/d&name=e"); self.go("POST", "/files/rename?path=shared/s.txt&name=t.txt"); self.assertEqual(stars(), [("mine/e", True), ("shared/t.txt", False)]); self.assertEqual(stars("cat"), [("shared/t.txt", False)])  # they follow, for everybody
        old = self.go("GET", "/files/recent")[1]["entries"]; self.assertEqual(self.go("POST", "/files/link?path=" + old[-1]["path"] + "&view=1&quiet=1")[0], 200); self.assertEqual(self.go("GET", "/files/recent")[1]["entries"], old); self.assertEqual([self.go("POST", "/files/seen?path=" + p)[0] for p in (old[-1]["path"], "mine/nope")], [200, 404]); self.assertEqual(self.go("GET", "/files/recent")[1]["entries"][0]["path"], old[-1]["path"])  # a small picture is not "opened"
        self.go("GET", "/files/text?path=mine/e/a.txt"); r = [e["path"] for e in self.go("GET", "/files/recent")[1]["entries"]]; self.assertEqual((r[0], sorted(r)), ("mine/e/a.txt", ["mine/e/a.txt", "mine/e/in/b.jpg", "shared/t.txt"])); self.assertEqual(self.go("GET", "/files/recent", "cat")[1]["entries"], [])
        self.go("DELETE", "/files?path=mine/e"); self.assertEqual(stars(), [("shared/t.txt", False)]); star("shared/t.txt", 0); self.assertEqual(stars(), [])
        P = self.mod["files"].places; P.save(); a = self.s.cloud.accounts; self.assertEqual(json.loads(P.file.read_text())["cat"]["stars"], ["shared/t.txt"]); a.users["cat"]["created"] += 5; self.assertEqual(P.of("cat")["stars"], [])  # someone new with an old name
    def test_rename_many_and_kinds(self):
        for n in ("a.txt", "b.txt", "c.jpg", "deep/d.JPG", "deep/pics.jpg/e.pdf"): self.put("mine/r/" + n, n.encode(), "&parents=1")
        go = lambda names, folder="mine/r", who="bob": self.go("POST", "/files/rename-many", who, json.dumps({"folder": folder, "names": names}).encode())[0]; at = self.data / "homes/bob/r"; have = lambda: {f.name: f.read_text() for f in at.iterdir() if f.is_file()}
        self.go("POST", "/files/star?path=mine/r/a.txt&on=1"); self.assertEqual(go({"a.txt": "b.txt", "b.txt": "a.txt"}), 200); self.assertEqual(have(), {"a.txt": "b.txt", "b.txt": "a.txt", "c.jpg": "c.jpg"}); self.assertEqual(self.go("GET", "/files/places")[1]["stars"][0]["path"], "mine/r/b.txt")
        self.assertEqual(go({"a.txt": "b.txt", "b.txt": "x.txt"}), 200); self.assertEqual(have()["b.txt"], "b.txt"); before = have()
        for bad, code in (({"b.txt": "c.jpg"}, 409), ({"b.txt": "q", "x.txt": "q"}, 409), ({"b.txt": "../q"}, 400), ({"../r/b.txt": "q"}, 400), ({"b.txt": ""}, 400), ({"b.txt": ".."}, 400), ({"b.txt": 3}, 400), ({}, 400), ({"b.txt": "ok", "gone": "y"}, 404), ({"b.txt": "ok", "x.txt": "a\nb"}, 400)): self.assertEqual(go(bad), code, bad)
        self.assertEqual(have(), before); self.assertEqual(go({"b.txt": "z"}, who="cat"), 404)
        find = lambda x: self.go("GET", "/files/search?path=mine/r&" + x)[1]; self.assertEqual(sorted(e["name"] for e in find("kind=pictures")["entries"]), ["c.jpg", "d.JPG"]); self.assertEqual([e["name"] for e in find("kind=documents&q=e")["entries"]], ["e.pdf"]); self.assertEqual(self.go("GET", "/files/search?path=mine/r&kind=x")[0], 400); self.assertEqual(self.go("GET", "/files/search?path=mine/r&q=")[0], 400)
        self.assertEqual({e["path"] for e in self.go("GET", "/files/search?q=c.jpg")[1]["entries"]} & {"mine/r/c.jpg"}, {"mine/r/c.jpg"}); self.assertEqual([e["path"] for e in find("q=c.jpg")["entries"]], ["mine/r/c.jpg"])  # no path: everywhere
        self.assertTrue(self.go("GET", "/files/search?q=c.jpg&turn=ab.7")[1]["complete"]); self.assertEqual(self.go("GET", "/files/search?q=c.jpg&turn=ab.6")[1], {"entries": [], "complete": False}); self.assertTrue(self.go("GET", "/files/search?q=c.jpg&turn=cd.1")[1]["complete"])  # an older search stops, another page's goes on
        self.put("mine/r/t.csv", b"a,b\n1,2\n"); self.assertEqual(self.go("GET", "/files/peek?path=mine/r/t.csv")[1]["rows"], [["a", "b"], ["1", "2"]]); self.assertEqual([self.go("GET", "/files/peek?path=" + x)[0] for x in ("mine/r/c.jpg", "mine/r", "mine/nope.csv")], [415, 400, 404]); self.assertNotEqual(self.go("GET", "/files/peek?path=mine/r/t.csv", "cat")[0], 200)
    def test_undo_and_making_a_zip(self):
        self.put("mine/a.txt", b"aaaa"); self.put("mine/d/x.jpg", b"jpg", "&parents=1"); d = self.go("DELETE", "/files?path=mine/a.txt")[1]; self.assertEqual(self.go("POST", f"/files/trash/{d['id']}/restore?space=mine")[1]["restored"], "a.txt")
        self.put("mine/d/a.txt", b"other"); self.assertEqual(self.go("POST", "/files/move?path=mine/a.txt&to=mine/d")[1]["name"], "a (2).txt")
        def pack(paths, to): k = self.go("POST", "/files/pack", body=json.dumps({"paths": paths, "to": to}).encode())[1]["job"]; return self.until(lambda: next((j for j in self.go("GET", "/files/jobs")[1]["jobs"] if j["id"] == k and j["state"] in ("done", "failed")), None))
        (self.data / "homes/bob/d/link").symlink_to("/etc/passwd"); j = pack(["mine/d"], "mine"); self.assertEqual((j["state"], j["done"]), ("done", j["size"])); self.assertIn("left out", j["note"])
        with zipfile.ZipFile(self.data / "homes/bob/d.zip") as z: self.assertEqual(z.testzip(), None); self.assertEqual(sorted(z.namelist()), ["d/", "d/a (2).txt", "d/a.txt", "d/x.jpg"]); self.assertEqual(z.getinfo("d/x.jpg").compress_type, zipfile.ZIP_STORED); self.assertEqual(z.read("d/a.txt"), b"other")
        self.put("shared/a.txt", b"3"); pack(["mine/d/a.txt", "shared/a.txt"], "mine")
        with zipfile.ZipFile(self.data / "homes/bob/Files.zip") as z: self.assertEqual(sorted(z.namelist()), ["a (2).txt", "a.txt"])
        for bad in ({"paths": [], "to": "mine"}, {"paths": ["mine/d"]}, {"paths": ["mine/d"], "to": "mine/d.zip"}): self.assertEqual(self.go("POST", "/files/pack", body=json.dumps(bad).encode())[0], 400)
        self.assertEqual(self.go("POST", "/files/pack", "cat", json.dumps({"paths": ["mine/d"], "to": "mine"}).encode())[0], 404); self.assertEqual(list((self.data / "tmp").iterdir()), [])

class Sharing(Files):
    """Share links, text files, alerts and the report."""
    def raw(self, u):
        try:
            with urllib.request.urlopen(self.url + u) as r: return r.status, r.read()
        except urllib.error.HTTPError as e: return e.code, b""
    def test_share_links(self):
        self.put("mine/a.txt", b"one"); u = self.go("POST", "/files/share?path=mine/a.txt&days=1")[1]["url"]; self.assertEqual(self.raw(u), (200, b"one")); self.assertEqual(self.raw("/s/nope")[0], 404); self.assertEqual(self.go("GET", "/files/shares", "cat")[1]["shares"], []); k = self.go("GET", "/files/shares")[1]["shares"][0]["id"]
        for p, d in (("mine", 7), ("mine/../ann", 7), ("mine/a.txt", 99)): self.assertEqual(self.go("POST", f"/files/share?path={p}&days={d}")[0], 400, p)
        self.assertEqual(self.go("DELETE", "/files/shares/" + k, "cat")[0], 404); again = core.Cloud(self.box, self.data, TOKEN); self.assertIn(k, next(m for m in again.modules if m.id == "files").shares); self.assertEqual((self.data / "private/shares.json").stat().st_mode & 0o777, 0o600)
        self.go("DELETE", "/files?path=mine/a.txt"); self.assertEqual(self.raw(u)[0], 404); self.put("mine/a.txt", b"two"); self.assertEqual(self.raw(u)[1], b"two"); self.mod["files"].shares[k]["ends"] = 1; self.assertEqual(self.raw(u)[0], 404)
        u = self.go("POST", "/files/share?path=mine/a.txt")[1]["url"]; self.go("DELETE", "/files/shares/" + u[3:]); self.assertEqual(self.raw(u)[0], 404); u = self.go("POST", "/files/share?path=mine/a.txt")[1]["url"]; self.s.cloud.accounts.remove("bob"); self.assertEqual(self.raw(u)[0], 404)
    def test_text_files(self):
        self.put("mine/a", "é\r\n".encode()); self.assertEqual(self.go("GET", "/files/text?path=mine/a")[1], {"text": "é\r\n", "whole": True, "editable": True}); self.put("mine/b", b"\xff\xfeabc"); self.assertFalse(self.go("GET", "/files/text?path=mine/b")[1]["editable"]); self.put("mine/c", b"x" * 200001); self.assertFalse(self.go("GET", "/files/text?path=mine/c")[1]["editable"]); self.put("mine/d", b"a\0b"); self.assertEqual(self.go("GET", "/files/text?path=mine/d")[0], 415)
    def test_alerts_and_report(self):
        d = self.box.disks(); d[0]["smart"].update(healthy=False, temperature=60); d[0]["parts"][0]["used"] = d[0]["parts"][0]["space"]; self.box.disks = lambda: d; t = json.dumps(self.go("GET", "/overview/alerts", "ann")[1]); [self.assertIn(x, t) for x in ("is failing", "too warm", "100% full", "2 Debian updates")]; self.assertEqual(self.go("GET", "/overview/alerts")[1]["alerts"], [])
        r = self.go("GET", "/help/report", "ann")[1]; self.assertIn("WDC", r); [self.assertNotIn(x, r) for x in ("bob", TOKEN)]
        import helper; self.assertEqual(helper.progress("dlstatus:1:50.0:Retrieving file 1 of 2"), {"percent": 20, "text": "Retrieving file 1 of 2"}); self.assertEqual(helper.progress("pmstatus:tzdata:50.0:Unpacking tzdata")["percent"], 70); self.assertIsNone(helper.progress("junk"))
for n in [n for n in dir(Files) if n.startswith("test_")]: setattr(Sharing, n, None)  # only its own tests

class Extras(Files):
    """The network drive, torrents and TV streaming."""
    NFT = "table inet filter {\n\tchain input {\n\t\tip saddr @private tcp dport { 22, 80, 873, 9001-9099 } accept\n\t\tcounter drop\n\t}\n}\n"
    def test_password_hashes(self):
        g = self.mod["extras"].start.__globals__; self.assertEqual(g["nt_hash"]("password"), "8846F7EAEE8FB117AD06BDD830B7586C"); self.assertEqual(g["md4"](b"1234567890" * 8).hex(), "e33b4ddc9c38f2199c3e7b164fcc0536")
        import hashlib; h = g["torrent_hash"]("pass word"); self.assertEqual(h[1:41], hashlib.sha1(("pass word" + h[41:]).encode()).hexdigest()); self.assertRegex(h, r"^\{[0-9a-f]{40}[A-Za-z0-9]{8}$")
    def test_turning_things_on_and_off(self):
        J = lambda d: json.dumps(d).encode()
        for w in ("bob",): self.assertEqual(self.go("GET", "/extras", w)[0], 403); self.assertEqual(self.go("POST", "/extras/netdrive/on", w, b"{}")[0], 403)
        self.assertEqual(self.go("POST", "/extras/nope/on", "ann", b"{}")[0], 404); self.assertEqual(self.go("POST", "/extras/torrents/on", "ann", b"{}")[0], 200)
        d = self.go("GET", "/extras", "ann")[1]; self.assertEqual([x["state"] for x in d["extras"]], ["off", "running", "off", "off", "off", "off", "off"]); self.assertNotIn("hash", json.dumps(d)); self.assertNotIn("secret", json.dumps(d)); f = self.data / "private/extras.json"; self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        (self.files / "Downloads").mkdir(); c, r = self.go("DELETE", "/files?path=shared/Downloads", "ann"); self.assertEqual(c, 409); self.assertIn("Torrents", r["error"])
        self.box.units = lambda names: {n: {"state": "failed", "enabled": True} for n in names}; self.assertIn("Torrents has stopped", json.dumps(self.go("GET", "/overview/alerts", "ann")[1])); del self.box.units
        self.assertEqual(self.go("POST", "/extras/torrents/off", "ann")[0], 200); self.assertEqual(self.go("DELETE", "/files?path=shared/Downloads", "ann")[0], 200); self.assertEqual(self.box.done, ["extra-on-torrents", "extra-off-torrents"])
    def test_drive_uses_the_normal_login(self):
        J = lambda **k: json.dumps(k).encode(); saved = lambda: json.loads((self.data / "private/extras.json").read_text())["netdrive"].get("people", {}); g = self.mod["extras"].start.__globals__["nt_hash"]; pw = "a new password"
        for n in ("ann", "bob", "cat"): self.assertEqual(self.go("POST", f"/people/{n}/password", "ann", J(password=pw))[0], 200)
        self.t = {n: self.req("POST", "/login", J(name=n, password=pw), "")[1]["token"] for n in ("ann", "bob", "cat")}; self.assertEqual(self.mod["extras"].part("netdrive"), {})  # nothing is kept while it is off
        self.assertEqual(self.go("POST", "/netdrive/access", "bob", J(password=pw))[0], 409); self.assertEqual(self.go("POST", "/extras/netdrive/on", "ann", J(password="wrong"))[0], 403); self.assertEqual(self.box.done, []); self.assertEqual(self.go("POST", "/extras/netdrive/on", "ann", J(password=pw))[0], 200)
        self.assertEqual(sorted(saved()), ["ann"]); self.assertEqual(self.go("GET", "/netdrive", "bob")[1], {"on": True, "ready": False, "off": False, "timemachine": False, "backup": False}); self.assertEqual(self.go("POST", "/netdrive/access", "bob", J(password="wrong"))[0], 403); self.req("POST", "/login", J(name="bob", password=pw), ""); self.assertEqual(saved()["bob"]["nt"], g(pw)); self.until(lambda: self.box.done[-1] == "extra-apply-netdrive"); n = len(self.box.done)
        self.req("POST", "/login", J(name="bob", password=pw), ""); time.sleep(.2); self.assertEqual(len(self.box.done), n)  # nothing new, nothing to do
        self.go("POST", "/people", "ann", J(name="dan", password="dans password")); self.assertEqual(saved()["dan"]["nt"], g("dans password")); self.go("POST", "/people/dan/password", "ann", J(password="another one")); self.assertEqual(saved()["dan"]["nt"], g("another one")); self.assertNotIn("another one", (self.data / "private/extras.json").read_text())
        self.go("DELETE", "/netdrive/access", "bob"); self.req("POST", "/login", J(name="bob", password=pw), ""); self.assertTrue(self.go("GET", "/netdrive", "bob")[1]["off"]); self.assertNotIn("nt", saved()["bob"]); self.go("POST", "/netdrive/access", "bob", J(password="wrong")); self.assertTrue(self.go("GET", "/netdrive", "bob")[1]["off"]); self.assertEqual(self.go("POST", "/netdrive/access", "bob", J(password=pw))[0], 200); self.assertTrue(self.go("GET", "/netdrive", "bob")[1]["ready"])
        old = dict(saved()["dan"]); self.go("DELETE", "/people/dan", "ann"); self.assertNotIn("dan", saved()); users = json.loads((self.data / "private/accounts.json").read_text()); self.assertEqual(sorted(helper.drive_people({**saved(), "dan": old, "cat": {"off": True, "created": users["cat"]["created"]}}, users)), ["ann", "bob"]); self.assertEqual(helper.drive_people({"ann]\n[x": saved()["ann"], "ann": {"nt": "bad\n", "created": 1}}, users), {})
        self.go("POST", "/extras/netdrive/off", "ann"); self.assertEqual(saved(), {})
        self.mod["extras"].part("netdrive")["on"] = True; self.mod["extras"].take = lambda *a: 1 / 0; self.assertEqual(self.req("POST", "/login", J(name="bob", password=pw), "")[0], 200)
    def test_tv_can_see_all_of_shared(self):
        T = lambda v, w="ann": self.go("POST", "/extras/tv/all", w, json.dumps({"all": v}).encode())[0]; self.assertEqual((T(True, "bob"), T("yes"), T(True)), (403, 400, 200)); self.assertEqual(self.box.done, []); self.assertTrue(self.go("GET", "/extras", "ann")[1]["tv_all"]); self.go("POST", "/extras/tv/on", "ann", b"{}"); T(False); self.assertEqual(self.box.done, ["extra-on-tv", "extra-apply-tv"])
        c = helper.tv_conf(True); self.assertIn("media_dir=/srv/data/tv/Shared\n", c); self.assertNotIn("tv/Media", c); self.assertIn("media_dir=/srv/data/tv/Downloads\n", helper.tv_conf(False)); self.assertNotIn("tv/Shared", helper.tv_conf(False))
        self.files.chmod(0o750); core.Cloud(box.Demo(), self.data, TOKEN); self.assertEqual(self.files.stat().st_mode & 0o777, 0o750); self.files.chmod(0o755); core.Cloud(box.Demo(), self.data, TOKEN); self.assertEqual(self.files.stat().st_mode & 0o777, 0o700)
    def test_settings_files(self):
        c = helper.smb_conf(["ann", "bob"]); a, b = map(helper.unix_name, ("ann", "bob")); self.assertIn(f"[private-ann]\n  path = /srv/data/voidcloud/homes/ann\n  valid users = {a}\n", c); self.assertIn(f"valid users = {a} {b}\n", c); self.assertIn("valid users = nobody", helper.smb_conf([])); self.assertNotIn("guest ok", c)
        t = helper.torrent_conf({"speed-limit-up": 5, "ratio-limit": 3, "rpc-authentication-required": False}, "ann", "{x"); self.assertEqual((t["speed-limit-up"], t["ratio-limit"], t["rpc-authentication-required"], t["rpc-port"], t["rpc-bind-address"]), (5, 3, True, 19091, "127.0.0.1"))
    def test_firewall_of_other_computers(self):
        N = (P / "server/firewall.nft").read_text(); t = helper.firewall_text(N, {"netdrive", "vpn"}); self.assertEqual(helper.firewall_text(t, set()), N); self.assertNotIn("table inet filter", t); a, b = t.index('@private tcp dport 445 accept'), t.index("\t\ttcp dport 445 drop"); self.assertLess(a, b)
        t = helper.app_ports(N, [{"port": 5000, "kind": "udp", "out": True}, {"port": 5001, "kind": "tcp", "out": False}]); self.assertLess(t.index("udp dport 5000 ct state new limit"), t.index("udp dport 5000 drop")); self.assertLess(t.index("@private tcp dport 5001 accept"), t.index("tcp dport 5001 drop")); self.assertEqual(helper.app_ports(t, []), N)
        self.assertNotIn("drop comment", helper.app_ports(helper.firewall_text(self.NFT, {"netdrive"}), [{"port": 5001, "kind": "tcp", "out": False}]))
    def test_firewall(self):
        both = helper.firewall_text(self.NFT, {"tv", "netdrive"}); self.assertEqual(both.count("ip saddr @private"), 5); self.assertIn('ip saddr @private tcp dport 445 accept comment "voidcloud extra"\n', both); self.assertEqual(helper.firewall_text(both, {"tv", "netdrive"}), both); self.assertEqual(helper.firewall_text(both, set()), self.NFT); self.assertEqual(helper.firewall_text(self.NFT, {"torrents"}), self.NFT)
        with self.assertRaises(helper.Fail): helper.firewall_text("table x {}", {"tv"})
        import re; line = re.search(r"echo '(table inet voidgate .*?)';", (P / "server/install.sh").read_text())[1]; self.assertEqual(line.count("{"), line.count("}")); more = self.NFT + line + "\n"  # the lock around the apps stays when something is turned on or off
        on = helper.firewall_text(more, {"tv"}); self.assertEqual(on.count(line), 1); self.assertTrue(on.endswith(line + "\n")); self.assertEqual(helper.firewall_text(on, set()), more)
for n in [n for n in dir(Files) if n.startswith("test_")]: setattr(Extras, n, None)

class Media(Files):
    def names(self, u, who="bob"): return [x["name"] for x in self.go("GET", "/media?fresh=1&" + u, who)[1]["items"]]
    def test_finding_things(self):
        for n in ("shared/Show/Ep%2010.mkv", "shared/Show/Ep%202.mp4", "mine/clip.avi", "mine/song.mp3", "mine/a.txt", "mine/.hidden.mp4"): self.assertEqual(self.put(n, b"x", "&parents=1"), 200)
        self.assertEqual(self.names("kind=video"), ["clip", "Ep 2", "Ep 10"]); self.assertEqual(self.names("kind=video", "cat"), ["Ep 2", "Ep 10"]); self.mod["media"].seen.clear(); self.assertEqual(self.names("kind=video&q=show+10"), ["Ep 10"]); r = self.go("GET", "/media?kind=music")[1]; self.assertEqual(r["counts"], {"video": 3, "music": 1, "photos": 0}); self.assertEqual(self.go("GET", "/media?kind=x")[0], 404)
        self.assertEqual([x["play"] for x in self.go("GET", "/media?kind=video")[1]["items"]], [False, True, True])
    def test_continue_watching(self):
        self.put("shared/f.mp4", b"x"); P = lambda at, **k: self.go("POST", "/media/position", "bob", json.dumps({"path": "shared/f.mp4", "at": at, "length": 1000, **k}).encode())[0]; going = lambda w="bob": self.go("GET", "/media?kind=video", w)[1]["going"]
        self.assertEqual(P(400, done=True), 200); self.assertEqual((going()[0]["at"], going("cat")), (400, [])); self.assertEqual(json.loads((self.data / "private/watched.json").read_text())["bob"]["shared/f.mp4"][0], 400); P(990); self.assertEqual(going(), []); self.assertEqual(P("x"), 400); self.assertEqual(P(True), 400)
    def test_small_pictures_and_subtitles(self):
        import struct
        small = b"\xff\xd8\xff\xdbSMALL\xff\xd9"; tiff = b"II*\0\x08\0\0\0\x01\0" + struct.pack("<HHIHH", 0x112, 3, 1, 6, 0) + b"\0\0\0\0" + small; part = b"Exif\0\0" + tiff
        get = self.mod["media"].start.__globals__["exif_thumb"]; out = get(b"\xff\xd8\xff\xe1" + struct.pack(">H", len(part) + 2) + part + b"\xff\xda"); self.assertTrue(out.endswith(small[2:])); self.assertEqual(struct.unpack(">H", out[out.index(b"\x01\x12") + 8:][:2])[0], 6)
        for bad in (b"", b"\xff\xd8", b"\xff\xd8\xff\xe1\0\0", b"\xff\xd8\xff\xe1\xff\xffExif\0\0II", b"junk" * 50): self.assertIsNone(get(bad))
        self.put("mine/f.mp4", b"x"); self.assertEqual(self.go("GET", "/media/subtitles?path=mine/f.mp4")[0], 404); self.put("mine/f.en.srt", b"1\r\n00:00:01,500 --> 00:00:02,000\r\nHi, 1,234\r\n"); self.assertEqual(self.go("GET", "/media/subtitles?path=mine/f.mp4")[1], "WEBVTT\n\n1\n00:00:01.500 --> 00:00:02.000\nHi, 1,234\n"); self.assertEqual(self.go("GET", "/media/subtitles?path=mine/f.mp4", "cat")[0], 404)
    def test_dates_and_stored_pictures(self):
        import struct
        g = self.mod["media"].start.__globals__; year = lambda w: time.strftime("%Y-%m-%d", time.localtime(w)); u = lambda f, *v: struct.pack("<" + f, *v)
        tiff = b"II*\0" + u("I", 8) + u("H", 1) + u("HHII", 0x8769, 4, 1, 26) + u("I", 0) + u("H", 1) + u("HHII", 0x9003, 2, 20, 44) + u("I", 0) + b"2021:07:04 10:20:30\0"; photo = b"\xff\xd8\xff\xe1" + struct.pack(">H", len(tiff) + 8) + b"Exif\0\0" + tiff + b"\xff\xd9"
        self.assertEqual(year(g["exif_when"](photo)), "2021-07-04")
        for n in range(0, len(photo), 3): g["exif_when"](photo[:n])  # cut off anywhere: no crash
        box_ = lambda k, d: struct.pack(">I4s", len(d) + 8, k) + d; film = box_(b"ftyp", b"qt  ") + box_(b"mdat", b"x" * 99) + box_(b"moov", box_(b"mvhd", b"\0\0\0\0" + struct.pack(">I", 1600000000 + 2082844800) + b"\0" * 90))
        for n, d in (("a.jpg", photo), ("b.mov", film), ("IMG_20200229_1.png", b"x"), ("c.png", b"x"), ("bad.mov", b"\0\0\0\1moov" + b"\0" * 20)): self.assertEqual(self.put("shared/" + n, d, "&modified=1700000000"), 200)
        get = lambda k="photos", x="": self.go("GET", f"/media?kind={k}&sort=new{x}")[1]; self.until(lambda: get()["dating"] == 0)
        self.assertEqual([(x["name"], year(x["when"])) for x in get()["items"]], [("c", "2023-11-14"), ("a", "2021-07-04"), ("IMG_20200229_1", "2020-02-29")]); self.assertEqual(get()["months"], [["2023-11", 1], ["2021-07", 1], ["2020-02", 1]]); self.assertEqual([x["name"] for x in get(x="&month=2021-07")["items"]], ["a"]); self.assertEqual({x["name"]: year(x["when"]) for x in get("video")["items"]}, {"bad": "2023-11-14", "b": "2020-09-13"})
        self.until(lambda: (self.data / "private/taken.json").exists()); self.assertEqual([x["name"] for x in self.go("GET", "/media/recent")[1]["new"]][:2], ["bad", "c"]); self.go("DELETE", "/files?path=shared/c.png"); self.assertEqual(get()["total"], 2)  # known at once
        t = "/media/thumb?path=shared/b.mov"; small = b"\xff\xd8\xff" + b"s" * 200 + b"\xff\xd9"; self.assertEqual(self.go("GET", t)[1], ""); self.assertEqual(self.go("PUT", t, "bob", b"<html>" * 50)[0], 400); self.assertEqual(self.go("PUT", t, "bob", small + b"x" * 150000)[0], 413); self.assertEqual(self.go("PUT", "/media/thumb?path=shared/none.mov", "bob", small)[0], 404); self.assertEqual(self.go("PUT", t, "bob", small)[0], 200)
        with urllib.request.urlopen(urllib.request.Request(self.url + t, headers={"Authorization": "Bearer " + self.t["cat"]})) as x: self.assertEqual(x.read(), small); self.assertIn("max-age", x.headers["Cache-Control"]); self.assertEqual(x.headers["Vary"], "Authorization")
        self.put("mine/p.png", b"x"); self.assertEqual(self.go("GET", "/media/thumb?path=mine/p.png", "cat")[0], 404); self.go("PUT", "/files?path=shared/b.mov&overwrite=1", "bob", film + b"new"); self.assertEqual(self.go("GET", t)[1], "")
    def test_guessed_dates(self):
        g = self.mod["media"].start.__globals__["guess_dates"]; X = lambda name, when=0, folder="": {"name": name, "folder": folder, "when": when}; far, near, other = X("IMG_0900"), X("IMG_0104"), X("IMG_0101", 0, "b"); g([X("IMG_0100", 1000), X("IMG_0110", 9000), X("holiday", 5)], [far, near, other, X("pic")]); self.assertEqual((far["when"], near["when"], near["guess"], other["when"]), (0, 1004, True, 0))
    def test_uploads_keep_dates_and_find_free_names(self):
        self.put("mine/Photos/a.jpg", b"1", "&parents=1&spare=1&modified=1600000000"); self.put("mine/Photos/a.jpg", b"2", "&spare=1&modified=99999999999"); self.put("mine/.DS_Store", b"x"); d = self.data / "homes/bob/Photos"
        self.assertEqual((sorted(f.name for f in d.iterdir()), int((d / "a.jpg").stat().st_mtime), (d / "a.jpg").read_bytes()), (["a (2).jpg", "a.jpg"], 1600000000, b"1")); self.assertLess((d / "a (2).jpg").stat().st_mtime, time.time() + 9); self.assertEqual([e["name"] for e in self.go("GET", "/files?path=mine")[1]["entries"]], ["Photos"])
for n in [n for n in dir(Files) if n.startswith("test_")]: setattr(Media, n, None)

class UpdateBar(unittest.TestCase):
    def test_installer_steps(self):
        import re
        n = [int(x) for x in re.findall(r'step (\d+) "', (P / "server/install.sh").read_text().split("\nfi\n\nstep 10")[1])]; self.assertGreater(len(n), 4); self.assertEqual(n, sorted(n))

class Releases(Server):
    """New versions, from GitHub or by hand, to helper.py, with only the installer itself left out."""
    def setUp(self):
        super().setUp(); import helper; self.h = helper; t = self.t = Path(self.tmp.name).resolve(); (t / "etc").mkdir(); (t / "opt").mkdir(); (t / "run").mkdir(); (t / "opt/VERSION").write_text("1.0.0"); (t / "opt.old").mkdir(); (t / "opt.old/VERSION").write_text("0.9.0")
        self.conf = t / "c.json"; self.conf.write_text(json.dumps({"url": self.url, "token": TOKEN, "quick": True})); self.key = t / "c-key"; subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.key)], check=True); (t / "etc/update.pub").write_bytes(b"voidcloud " + Path(str(self.key) + ".pub").read_bytes())
        patch = mock.patch.multiple(helper, KEYS=t / "etc", OWN=t / "opt", SENT=self.data / "private/release", RUN=t / "run", steps=self.steps); patch.start(); self.addCleanup(patch.stop); temp = mock.patch.object(helper.tempfile, "TemporaryDirectory", lambda prefix="", dir="", real=tempfile.TemporaryDirectory: real(prefix=prefix)); temp.start(); self.addCleanup(temp.stop)
        g = self.mod["system"].release.__globals__; self.addCleanup(g.__setitem__, "HERE", g["HERE"]); g["HERE"] = t / "opt"; self.busy, self.fail_with, self.runs = "", "", []
        def job(action, wait=True):
            if action == "light": return {}
            self.busy = action; threading.Thread(target=lambda: (time.sleep(.3), helper.main(action), setattr(self, "busy", ""))).start(); return {}
        self.box.job, self.box.job_running = job, lambda a: self.busy == a; self.box.job_result = lambda a: json.loads(f.read_text()) if (f := t / f"run/{a}.json").exists() else {}
    def steps(self, cmd, at, stamp):
        self.runs.append(cmd); self.h.save("release-progress", {"percent": 60, "text": "Restarting", **stamp}); time.sleep(1.2)
        if self.fail_with: raise self.h.Fail(self.fail_with)
        if cmd[-1] != "back":
            self.assertTrue((Path(at) / "helper.py").is_file())
            for f in ("VERSION", "release.json"): (self.t / "opt" / f).write_bytes((Path(at) / f).read_bytes())
    def test_only_signed_and_new_ones(self):
        import tarfile as tf
        def make(stamp=5, key=None, space="voidcloud-update"):
            f = self.t / "r.tar"
            with tf.open(f, "w:gz") as z: d = json.dumps({"version": "9", "sum": "x", "stamp": stamp}).encode(); i = tf.TarInfo("release.json"); i.size = len(d); z.addfile(i, io.BytesIO(d))
            Path(str(f) + ".sig").unlink(missing_ok=True); subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key or self.key), "-n", space, str(f)], check=True, capture_output=True); return f.read_bytes(), Path(str(f) + ".sig").read_bytes()
        def send(data, sig, token=TOKEN):
            import base64
            try:
                with urllib.request.urlopen(urllib.request.Request(self.url + "/system/release", data, {"Authorization": "Bearer " + token, "X-Signature": base64.b64encode(sig).decode()}, method="PUT")) as r: r.read()
            except urllib.error.HTTPError as e: return e.code
            self.until(lambda: not self.busy); return self.req("GET", "/system/release")[1]["error"]
        other = self.t / "other"; subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(other)], check=True); d, s = make()
        self.assertIn("not signed", send(d + b"x", s)); self.assertIn("not signed", send(*make(key=other))); self.assertIn("not signed", send(*make(space="file"))); self.assertEqual(send(d, b""), 400); self.assertEqual(self.runs, [])
        self.h.steps = lambda *a: self.runs.append(a); self.assertEqual(send(d, s), ""); self.assertIn("older", send(d, s)); self.assertIn("older", send(*make(4))); self.assertEqual(len(self.runs), 1)
        self.box.quick = lambda: False; self.assertEqual(send(*make(9)), 409); self.box.quick = lambda: True; self.req("POST", "/setup", b'{"name": "ann", "password": "ann-password"}'); self.req("POST", "/people", b'{"name": "bob", "password": "bob-password"}'); bob = self.req("POST", "/login", b'{"name": "bob", "password": "bob-password"}')[1]["token"]; self.assertEqual(send(*make(9), bob), 403); self.assertEqual(self.req("POST", "/system/release/back", b"", bob)[0], 403)
    def shelf(self, stamp, key=None, version="9.9.9", drop=()):
        """What GitHub would send: the tag "release", as tools/release.py makes it."""
        import tarfile as tf; f = self.t / "r.tar"
        with tf.open(f, "w:gz") as z: self.put(z, "release.json", json.dumps({"version": version, "sum": f"s{stamp}", "stamp": stamp}).encode()); self.put(z, "helper.py", b""); self.put(z, "VERSION", version.encode())
        Path(str(f) + ".sig").unlink(missing_ok=True); subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(key or self.key), "-n", "voidcloud-update", str(f)], check=True, capture_output=True); at = self.t / "github.tar.gz"
        with tf.open(at, "w:gz") as z:
            for n, d in (("voidcloud.tar.gz", f.read_bytes()), ("voidcloud.sig", Path(str(f) + ".sig").read_bytes()), ("release.json", json.dumps({"version": version, "sum": f"s{stamp}", "stamp": stamp, "title": "Better", "points": ["One", 2]}).encode()), ("../evil", b"x")):
                if n not in drop: self.put(z, "VoidCloud-release/" + n, d)
        return at
    @staticmethod
    def put(z, name, data): import tarfile as tf; i = tf.TarInfo(name); i.size = len(data); z.addfile(i, io.BytesIO(data))
    def test_versions_from_github(self):
        import releases; m = self.mod["system"]; m.new.here = self.t / "opt"; go = lambda method, p: self.req(method, "/system/release" + p, b"" if method == "POST" else None); (self.t / "opt/keys").mkdir(); (self.t / "etc/update.pub").rename(self.t / "opt/keys/release.pub"); done = self.t / "etc/update-stamp"; self.box.last_stamp = lambda: int(done.read_text()) if done.exists() else 0
        def look(at): m.new.since = -1e9; (m.new.at / "etag").unlink(missing_ok=True); p = mock.patch.object(releases, "SOURCE", Path(at).as_uri()); p.start(); r = go("POST", "/check")[1]; p.stop(); return r
        self.assertEqual(go("POST", "/install")[0], 409); self.assertIsNone(go("GET", "")[1]["next"])
        r = look(self.t / "nowhere"); self.assertIn("internet", r["look_error"]); self.assertIsNone(r["next"]); (self.t / "junk").write_bytes(b"junk" * 99); self.assertTrue(look(self.t / "junk")["look_error"]); self.assertIn("not a version", look(self.shelf(5, drop=("voidcloud.sig",)))["look_error"])
        r = look(self.shelf(5)); self.assertEqual((r["next"]["version"], r["next"]["title"], r["next"]["points"], r["look_error"]), ("9.9.9", "Better", ["One"], "")); self.assertFalse(list(self.t.rglob("evil"))); self.assertGreater(r["looked"], 0)
        care = self.mod["care"]; self.assertTrue(care.set["self"]); self.assertNotIn("is ready", json.dumps(m.alerts(None))); self.assertEqual(self.req("PUT", "/care", b'{"self": false}')[0], 200); self.assertIn("VoidCloud 9.9.9 is ready", json.dumps(m.alerts(None)))
        m.new.since = time.monotonic(); at = lambda h, days=0: time.mktime((2026, 5, 4, h, 30, 0, 0, 0, -1)) + days * 86400; os.utime(m.new.at / "release.json", (at(12), at(12)))
        self.s.cloud.used = -1e9; self.assertEqual([m.keep_up(False, at(3, 1)), m.keep_up(True, at(14)), m.keep_up(True, at(14, 1))], ["", "", ""]); self.s.cloud.used = time.monotonic(); self.assertEqual(m.keep_up(True, at(14, 9)), "")  # not wanted, too soon, someone is there
        self.assertEqual(self.runs, []); self.assertEqual(m.keep_up(True, at(3, 1)), "9.9.9"); self.assertEqual(go("POST", "/install")[0], 409); self.until(lambda: not self.busy); r = go("GET", "")[1]; self.assertEqual((r["version"], r["next"], r["error"]), ("9.9.9", None, "")); self.assertEqual(len(self.runs), 1)
        r = look(self.shelf(6, version="9.9.10")); self.assertEqual(r["next"]["version"], "9.9.10"); self.fail_with = "it did not start"; self.assertEqual(go("POST", "/install")[0], 200); self.until(lambda: not self.busy); r = go("GET", "")[1]; self.assertEqual((r["version"], r["next"]), ("9.9.9", None)); self.assertIn("did not start", r["error"])  # and not again every night
        other = self.t / "other2"; subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(other)], check=True); self.fail_with = ""; self.assertTrue(look(self.shelf(7, key=other))["next"]); n = len(self.runs); go("POST", "/install"); self.until(lambda: not self.busy); self.assertIn("not signed", go("GET", "")[1]["error"]); self.assertEqual(len(self.runs), n)
    def test_publishing(self):
        """tools/release.py, with a folder in place of GitHub, and get.sh takes what comes out."""
        git = lambda *a, at=None: subprocess.run(["git", "-C", str(at or work), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True, text=True).stdout
        hub, work = self.t / "hub.git", self.t / "work"; subprocess.run(["git", "init", "-q", "--bare", str(hub)], check=True); (work / "server/keys").mkdir(parents=True); (work / "tools").mkdir(); shutil.copy(P / "tools/release.py", work / "tools"); subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True); git("remote", "add", "origin", str(hub)); git("config", "user.name", "t"); git("config", "user.email", "t@example.com")
        def new(v): (work / "server/VERSION").write_text(v); (work / "server/NEWS.json").write_text(json.dumps({"versions": [{"version": v, "title": "T", "points": ["p"]}]})); (work / "server/install.sh").write_text("true\n")
        def publish(): p = subprocess.run([sys.executable, str(work / "tools/release.py")], env={**os.environ, "VOIDCLOUD_SIGNING_KEY": str(self.key)}, capture_output=True, text=True, stdin=subprocess.DEVNULL); return p.returncode, p.stdout + p.stderr
        (work / "server/keys/release.pub").write_bytes((self.t / "etc/update.pub").read_bytes()); new("2.0.0"); (work / ".gitignore").write_text("__pycache__\n"); git("add", "."); self.assertIn("not committed", publish()[1]); git("commit", "-qm", "x"); self.assertIn("Push it first", publish()[1]); git("push", "-q", "origin", "main"); c, out = publish(); self.assertEqual(c, 0, out)
        show = lambda n: subprocess.run(["git", "-C", str(hub), "show", "release:" + n], check=True, capture_output=True).stdout; self.assertEqual(json.loads(show("release.json"))["points"], ["p"]); self.assertIn("already out", publish()[1]); (self.t / "a").write_bytes(show("voidcloud.tar.gz")); (self.t / "b").write_bytes(show("voidcloud.sig")); self.assertTrue(self.h.signed(self.t / "a", self.t / "b", self.t / "etc/update.pub"))
        (work / "server/new.py").write_text("x = 1\n"); git("add", "."); git("commit", "-qm", "y"); git("push", "-q", "origin", "main"); self.assertIn("Raise server/VERSION", publish()[1]); new("2.0.1"); git("commit", "-qam", "z"); git("push", "-q", "origin", "main"); self.assertEqual(publish()[0], 0); self.assertEqual(json.loads(show("release.json"))["version"], "2.0.1")
        self.assertEqual(git("branch", "--format=%(refname:short)", at=hub).split(), ["main"])  # boxes take a tag, so nobody sees a second branch
        key = (P / "server/keys/release.pub").read_text().split(); self.assertEqual(key[0], "voidcloud"); self.assertEqual(len(key), 3); self.assertIn(f'KEY="{key[1]} {key[2]}"', (P / "get.sh").read_text())
    def test_go_back(self):
        self.assertEqual(self.req("POST", "/system/release/back", b"")[0], 200); self.assertEqual(self.req("POST", "/system/release/back", b"")[0], 409); self.until(lambda: not self.busy); self.assertEqual(self.runs[0][-1], "back"); (self.t / "opt.old/VERSION").unlink(); self.assertEqual(self.req("POST", "/system/release/back", b"")[0], 409)
    def test_installer_goes_back(self):
        for sick in (False, True):
            with tempfile.TemporaryDirectory() as t:
                t = Path(t); b = t / "bin"; b.mkdir(); app = t / "vc"
                for d, v in ((app, "2"), (t / "vc.old", "1")): (d / "units").mkdir(parents=True); (d / "main.py").touch(); (d / "VERSION").write_text(v)
                # the pretend python3 is the health check: a sick version 1 does not answer
                for n, s in {"id": "echo 0", "systemctl": "exit 0", "sleep": "exit 0", "python3": f'[ "$(cat {app}/VERSION)" = 2 ] || exit {int(sick)}'}.items(): (b / n).write_text("#!/bin/sh\n" + s + "\n"); (b / n).chmod(0o755)
                p = subprocess.run(["sh", str(P / "server/install.sh"), "back"], env={"PATH": f"{b}:/usr/bin:/bin", "VOIDCLOUD_APP": str(app)}, capture_output=True, text=True)
                self.assertEqual((p.returncode, (app / "VERSION").read_text(), (t / "vc.old/VERSION").read_text()), (1, "2", "1") if sick else (0, "1", "2"), p.stderr + p.stdout); self.assertFalse((t / "vc.swap").exists())
    def test_mistakes_are_not_sent(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t); (t / "tools").mkdir(); shutil.copy(P / "tools/release.py", t / "tools"); (t / "server").mkdir(); (t / "server/VERSION").write_text("9"); (t / "server/x.py").write_text("def (:"); p = subprocess.run([sys.executable, str(t / "tools/release.py")], env=os.environ, stdin=subprocess.DEVNULL, capture_output=True, text=True); self.assertEqual(p.returncode, 1); self.assertIn("server/x.py has a mistake", p.stderr); self.assertEqual(self.runs, [])
    def test_news_fits_the_version(self): n = json.loads((P / "server/NEWS.json").read_text())["versions"]; self.assertEqual(n[0]["version"], (P / "server/VERSION").read_text().strip()); self.assertTrue(all(v["title"] and v["points"] for v in n)); self.assertEqual(self.req("GET", "/health")[1]["page"], self.s.cloud.static["/"]["v"])

J = lambda **k: json.dumps(k).encode()

class Backups(Files):
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None  # only once, in Files
    def setUp(self): super().setUp(); self.box.usb = True; self.usb = self.data.resolve() / "files/USB-HOLIDAY"; self.usb.mkdir(); self.copy = self.usb / ".voidcloud-backup"
    def run_it(self):
        self.assertEqual(self.go("POST", "/backup/start", "ann", J(folder="USB-HOLIDAY"))[0], 200); self.until(lambda: self.job()["state"] != "running"); return self.job()
    def job(self): return self.go("GET", "/backup", "ann")[1]["job"]
    def test_copies_only_what_changed(self):
        self.put("shared/a/one.txt", b"one", "&parents=1"); self.put("mine/secret.txt", b"private"); j = self.run_it(); self.assertEqual((j["state"], j["copied"], j["problems"]), ("done", 3, []))  # two files, and the copy of people and settings
        self.assertEqual((self.copy / "Shared/a/one.txt").read_bytes(), b"one"); self.assertEqual((self.copy / "People/bob/secret.txt").read_bytes(), b"private"); self.assertFalse((self.copy / "Shared/USB-HOLIDAY").exists()); self.assertEqual(self.run_it()["copied"], 0)
        self.go("PUT", "/files?path=shared/a/one.txt&overwrite=1", "bob", b"one more"); (self.data / "homes/bob/secret.txt").unlink(); self.assertEqual(self.run_it()["copied"], 1); self.assertEqual((self.copy / "Shared/a/one.txt").read_bytes(), b"one more"); self.assertTrue((self.copy / "People/bob/secret.txt").exists())
    def test_nobody_can_read_it_through_the_box(self):
        import io, zipfile
        self.put("mine/secret.txt", b"private"); self.run_it(); (self.usb / "ok.txt").write_text("x")
        self.assertEqual(sorted(e["name"] for e in self.go("GET", "/files?path=shared/USB-HOLIDAY", "cat")[1]["entries"]), ["How to open the VoidCloud backup.txt", "ok.txt"])
        self.assertEqual(self.go("GET", "/files?path=shared/USB-HOLIDAY/.voidcloud-backup", "cat")[0], 404); self.assertEqual(self.go("GET", "/files?path=shared/USB-HOLIDAY/.VoidCloud-Backup/People", "cat")[0], 404); (self.usb / "VOIDCL~1").symlink_to(self.copy); self.assertEqual([self.go(m, p, "cat")[0] for m, p in (("GET", "/files?path=shared/USB-HOLIDAY/VOIDCL~1/People/bob"), ("POST", "/files/link?path=shared/USB-HOLIDAY/VOIDCL~1/People/bob/secret.txt"), ("DELETE", "/files?path=shared/USB-HOLIDAY/VOIDCL~1"))], [404] * 3); (self.usb / "VOIDCL~1").unlink(); self.assertEqual(self.go("GET", "/files/search?path=shared&q=secret", "cat")[1]["entries"], [])
        for body in ({"paths": ["shared/USB-HOLIDAY"]}, {"paths": ["shared"]}):
            u = self.go("POST", "/files/zip", "cat", json.dumps(body).encode())[1]["url"]; b = urllib.request.urlopen(self.url + u).read(); names = zipfile.ZipFile(io.BytesIO(b)).namelist(); self.assertTrue(any(n.endswith("ok.txt") for n in names)); self.assertFalse([n for n in names if "secret" in n or ".voidcloud" in n])
        self.assertEqual(self.go("GET", "/backup", "cat")[0], 403)
    def test_a_drive_that_goes_away(self):
        self.put("shared/one.txt", b"one"); self.box.usb = False; self.assertEqual(self.go("POST", "/backup/start", "ann", J(folder="USB-HOLIDAY"))[0], 404); self.assertEqual(self.go("POST", "/backup/start", "ann", J(folder="../x"))[0], 404)
        self.box.usb = True; m = self.mod["backup"]; d = m.drives()[0]; self.box.usb = False; j = {"done": 0, "size": 0, "copied": 0, "problems": []}; m.work(j, d); self.assertEqual((j["state"], j["error"]), ("failed", "the drive was disconnected")); self.assertFalse(self.copy.exists())
    def test_names_a_drive_cannot_keep_apart(self):
        self.put("mine/a.txt", b"a"); h = self.data / "homes/bob"; (h / "x:y").write_text("1"); (h / "x?y").write_text("2"); j = self.run_it(); self.assertEqual((j["missed"], (self.copy / "People/bob/x_y").read_text()), (1, "1"))

    def back(self, who="ann", **k):
        c, d = self.go("POST", "/backup/restore", who, J(folder="USB-HOLIDAY", **k))
        if c != 200: return c, d
        self.until(lambda: self.job()["state"] != "running"); return self.job()
    def look(self, path="", who="ann"): return self.go("GET", "/backup/look?folder=USB-HOLIDAY&path=" + urllib.parse.quote(path), who)
    def test_way_back(self):
        """What is gone comes back. What is on the box now is never replaced."""
        self.put("shared/a/one.txt", b"one", "&parents=1"); self.put("shared/a/two.txt", b"two"); self.go("PUT", "/files?path=mine/own.txt", "ann", b"own"); self.put("mine/secret.txt", b"private"); self.run_it(); f = self.data / "files/a"
        self.assertEqual([e["name"] for e in self.look()[1]["entries"]], ["shared", "mine"]); self.assertEqual([e["name"] for e in self.look("mine")[1]["entries"]], ["own.txt"]); self.assertEqual([self.look(p)[0] for p in ("homes/bob", "mine/../bob", "shared/.voidcloud-backup", "shared/USB-HOLIDAY", "shared/none")], [404, 400, 404, 404, 404]); self.assertEqual(self.look("shared", "cat")[0], 403)
        (f / "one.txt").unlink(); (f / "two.txt").write_text("newer words"); (self.data / "homes/bob/secret.txt").unlink(); e = {x["name"]: (x["here"], x["same"]) for x in self.look("shared/a")[1]["entries"]}; self.assertEqual(e, {"one.txt": (False, False), "two.txt": (True, False)})
        j = self.back(paths=["shared/a"]); self.assertEqual((j["state"], j["what"], j["copied"], j["differs"], (f / "one.txt").read_text(), (f / "two.txt").read_text()), ("done", "restore", 1, 1, "one", "newer words")); self.assertFalse((self.data / "homes/bob/secret.txt").exists())
        self.assertEqual(self.back(paths=["shared/a/two.txt"])["copied"], 1); self.assertEqual((f / "two (from backup).txt").read_text(), "two"); self.assertEqual((f / "two.txt").read_text(), "newer words")
        __import__("shutil").rmtree(f); j = self.back(all=True); self.assertEqual((j["state"], (f / "one.txt").read_text(), (self.data / "homes/bob/secret.txt").read_bytes()), ("done", "one", b"private")); self.assertEqual(self.back(all=True)["copied"], 0); self.assertFalse(list(self.data.rglob(".voidcloud-new")))
        self.assertEqual([self.back(paths=p)[0] for p in ([], "x", [1], ["shared/none"])], [400, 400, 400, 404]); self.assertEqual(self.back("bob", all=True)[0], 403)
        (self.copy / "Shared/link").symlink_to("/etc"); self.assertEqual(self.look("shared/link")[0], 404); self.assertNotIn("link", [e["name"] for e in self.look("shared")[1]["entries"]]); self.assertEqual(self.back(all=True)["copied"], 0); self.assertFalse((self.data / "files/link").exists())
    def test_names_the_drive_changed(self):
        h = self.data / "homes/ann"; h.mkdir(exist_ok=True); (h / "x:y").write_text("1"); (h / "d:e").mkdir(); (h / "d:e/f").write_text("2"); self.run_it(); self.assertTrue(self.look("mine")[1]["entries"][1]["here"]); self.assertEqual(self.back(all=True)["copied"], 0); (h / "d:e/f").unlink(); self.assertEqual(self.back(paths=["mine/d_e"])["copied"], 1); self.assertEqual((h / "d:e/f").read_text(), "2"); self.assertFalse((h / "d_e").exists())
    def test_apps_come_back(self):
        self.req("PUT", "/apps/k?file=main.py", b"import time; print('up', flush=True); time.sleep(60)"); (self.apps / "k/data/saved.txt").write_text("kept"); self.run_it(); self.assertEqual(self.req("DELETE", "/apps/k")[0], 200); self.assertFalse((self.apps / "k").exists())
        j = self.back(all=True); self.assertEqual((j["state"], j["apps"], j["problems"]), ("done", ["k"], [])); self.assertEqual((self.apps / "k/data/saved.txt").read_text(), "kept"); self.until(lambda: self.req("GET", "/apps/k")[1]["state"] == "running"); self.assertEqual(self.back(all=True)["apps"], [])
    def test_people_and_settings(self):
        """Yesterday's people come back, also from the drive, and everyone logs in once more."""
        import gzip, store
        C = lambda: self.go("GET", "/safety/copies", "ann")[1]["copies"]; self.assertEqual(self.go("POST", "/safety/copies", "ann")[0], 200); self.run_it(); self.assertEqual([(c["where"], c["people"]) for c in C()], [("box", ["ann", "bob", "cat"]), ("USB-HOLIDAY", ["ann", "bob", "cat"])]); one = C()[1]
        self.assertEqual((self.data / "private/settings").stat().st_mode & 0o777, 0o700); self.assertEqual(self.go("GET", "/safety/copies", "bob")[0], 403); self.assertEqual(self.go("DELETE", "/people/bob", "ann")[0], 200); self.assertNotIn("bob", self.s.cloud.accounts.users)
        self.assertEqual([self.go("POST", "/safety/restore", "ann", J(where=w, id=i))[0] for w, i in (("box", "../../x"), ("nowhere", one["id"]), ("box", "2020-01-01"))], [404, 404, 404]); self.assertEqual(self.go("POST", "/safety/restore", "ann", J(where=one["where"], id=one["id"]))[0], 200); self.until(lambda: "again" in self.box.done)
        again = core.Cloud(box.Demo(), self.data, TOKEN); self.assertEqual(sorted(again.accounts.users), ["ann", "bob", "cat"]); self.assertEqual(again.accounts.sessions, {}); self.assertFalse((self.data / "private/.back").exists()); self.assertTrue(any(c["id"].endswith("-before") and c["people"] == ["ann", "cat"] for c in C())); again.stop()
        for bad in (b"nope", gzip.compress(b"[]"), gzip.compress(json.dumps({"voidcloud": 1, "version": "1", "at": 1, "files": {"accounts.json": {"x": {"admin": False, "hash": "x"}}}}).encode()), gzip.compress(json.dumps({"voidcloud": 1, "version": "1", "at": 1, "files": {"accounts.json": {"x": {"admin": True, "hash": "x"}}, "../evil.json": {}}}).encode())):
            (self.copy / "Settings/2020-01-01.json.gz").write_bytes(bad); self.assertEqual(self.go("POST", "/safety/restore", "ann", J(where="USB-HOLIDAY", id="2020-01-01"))[0], 400)
    def test_at_night(self):
        m = self.mod["safety"]; t = lambda h: time.mktime((*time.localtime()[:3], h, 5, 0, 0, 0, -1)) + 5 * 86400; self.box.done.clear(); m.began -= 1000
        self.assertEqual(m.look_for_updates(t(3)), "check"); self.assertEqual(m.look_for_updates(t(3) + 60), ""); self.assertEqual(self.go("PUT", "/safety", "ann", J(updates=True))[0], 200); self.assertEqual(m.look_for_updates(t(12)), "check"); self.assertEqual([m.look_for_updates(t(4)), m.look_for_updates(t(4) + 60)], ["install", ""]); self.assertEqual(self.go("PUT", "/safety", "ann", J(updates="x"))[0], 400)
        d = self.box.disks(); d[0]["smart"].update(hours=50000); 
        with mock.patch.object(self.box, "disks", lambda: d): self.assertEqual(m.test_drives(t(12)), []); self.assertEqual(m.test_drives(t(4)), [d[0]["name"]]); self.assertEqual(m.test_drives(t(4) + 600), []); d[0]["smart"]["tests"][0]["passed"] = False; self.assertTrue(any("did not pass" in a["text"] for a in self.mod["disks"].alerts(None))); self.assertEqual(self.go("GET", "/safety", "ann")[1]["checks"][0]["how"], "bad")
    def test_check_up(self):
        c = {x["title"]: x for x in self.go("GET", "/safety", "ann")[1]["checks"]}; self.assertEqual(self.go("GET", "/safety", "bob")[0], 403); [self.assertIn(k, c) for k in ("Space", "Second copy", "People and settings", "Debian updates", "Login page", "Alerts on your phone")]; self.assertEqual((c["Second copy"]["how"], c["Login page"]["how"]), ("ask", "good"))
        self.mod["ports"].panel = True; c = self.go("GET", "/safety", "ann")[1]["checks"]; self.assertEqual((c[0]["how"], c[0]["title"], c[0]["page"]), ("bad", "Open to the internet", "me")); self.mod["ports"].panel = False; self.run_it(); self.assertEqual({x["title"]: x for x in self.go("GET", "/safety", "ann")[1]["checks"]}["Second copy"]["how"], "good")

class NewThings(Files):
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None  # only once, in Files
    def test_several_files_in_one_zip(self):
        import io, zipfile
        self.put("shared/a/x.txt", b"1", "&parents=1"); self.put("shared/b/x.txt", b"2", "&parents=1"); self.put("mine/own.txt", b"3"); Z = lambda who, *p: self.go("POST", "/files/zip", who, json.dumps({"paths": p}).encode())
        b = urllib.request.urlopen(self.url + Z("bob", "shared/a/x.txt", "shared/b/x.txt", "shared/a", "mine/own.txt")[1]["url"]).read(); z = zipfile.ZipFile(io.BytesIO(b)); self.assertIsNone(z.testzip()); self.assertEqual(sorted(z.namelist()), ["a/x.txt", "own.txt", "x (2).txt", "x.txt"])
        self.assertEqual(Z("cat", "mine/own.txt")[0], 404); self.assertEqual(Z("bob", "mine/../../bob/own.txt")[0], 400); self.assertEqual(Z("bob")[0], 400)
    def test_favourites_are_personal(self):
        self.put("shared/p.jpg", b"x"); self.put("shared/q.jpg", b"x"); F = lambda on, who="bob", *p: self.go("POST", "/media/favourites", who, json.dumps({"paths": p or ["shared/p.jpg"], "on": on}).encode())[0]; N = lambda who: [x["name"] for x in self.go("GET", "/media?kind=photos&fresh=1&fav=1", who)[1]["items"]]
        self.assertEqual(F(True), 200); self.assertEqual((N("bob"), N("cat")), (["p"], [])); self.assertEqual(F(True, "cat", "shared/none.jpg"), 404); self.assertEqual(F("x"), 400); self.assertEqual(F(False), 200); self.assertEqual(N("bob"), [])
    def test_deleted_over_the_network_drive(self):
        self.put("mine/a.txt", b"a"); a = self.data / "files"; b = a / ".voidcloud-bin"; (a / "Trip").mkdir(); (b / "Trip").mkdir(parents=True); (b / "Trip/one.txt").write_text("1"); (b / "Gone/deep").mkdir(parents=True); (b / "Gone/deep/two.txt").write_text("2"); h = self.data / "homes/bob/.voidcloud-bin"; h.mkdir(); (h / "own.txt").write_text("3")
        E = lambda who: {e["name"]: e for e in self.go("GET", "/files/trash", who)[1]["entries"]}; self.assertEqual({n: e["from"] for n, e in E("bob").items()}, {"one.txt": "shared/Trip", "Gone": "shared", "own.txt": "mine"}); self.assertNotIn("own.txt", E("cat")); self.assertFalse(b.exists())
        e = E("bob")["one.txt"]; self.assertEqual(self.go("POST", f"/files/trash/{e['id']}/restore?space={e['space']}", "bob")[0], 200); self.assertEqual((a / "Trip/one.txt").read_text(), "1")
    def test_time_machine(self):
        n = self.mod["extras"].part("netdrive"); n.update(on=True, people={}); T = lambda m, who="bob", **k: self.go(m, "/netdrive/timemachine", who, J(**k) if k else None)[0]; self.assertEqual(T("POST", on=True), 409)
        n["people"]["bob"] = {"nt": "x", "same": True}; self.assertEqual(T("POST", on=True), 200); self.assertIn("dk0=adVN=TimeMachine-bob,adVF=0x82", [t for s in self.mod["extras"].announced() for t in s[3]]); self.assertEqual(T("DELETE"), 409)
        d = self.data / "timemachine/bob"; d.mkdir(parents=True); (d / "band").write_text("x"); self.assertEqual(T("POST", on=False), 200); self.assertTrue(d.exists()); self.assertEqual(T("DELETE"), 200); self.until(lambda: not list(d.parent.iterdir()))
        d.mkdir(); self.s.cloud.accounts.remove("bob") if hasattr(self.s.cloud.accounts, "remove") else self.go("DELETE", "/people/bob", "ann"); self.mod["extras"].people_changed(); self.until(lambda: not list(d.parent.iterdir()))
        c = helper.smb_conf(["ann", "bob"], {"bob"}); self.assertIn("[TimeMachine-bob]", c); self.assertNotIn("[TimeMachine-ann]", c); self.assertNotIn("recycle", helper.smb_conf(["ann"], (), False))

def id3(*frames): body = b"".join(k + struct.pack(">I", len(v)) + b"\0\0" + v for k, v in frames); n = len(body); return b"ID3\x03\0\0" + bytes([n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127]) + body + b"\xff\xfb\x90\0" * 50
PIC = b"\xff\xd8\xff\xe0" + b"p" * 500
class Songs(Files):
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None
    def go(self, m, p, a=None, b=None):
        who, body = (b or "bob", a) if isinstance(a, bytes) else (a or "bob", b); return self.req(m, p, body, self.t[who])
    def setUp(self):
        super().setUp(); d = self.data / "files/Music/Album"; d.mkdir(parents=True); self.d = d
        (d / "b.mp3").write_bytes(id3((b"TIT2", b"\3First"), (b"TPE1", b"\1" + "Björk".encode("utf-16")), (b"TALB", b"\3Best"), (b"TRCK", b"\0" + b"1/9"), (b"APIC", b"\0image/jpeg\0\3\0" + PIC)))
        (d / "a.mp3").write_bytes(id3((b"TIT2", b"\3Second"), (b"TALB", b"\3Best"), (b"TPE1", b"\3Someone"), (b"TRCK", b"\0" + b"2"))); (d / "plain.wav").write_bytes(b"RIFF")
    def items(self, u): return self.go("GET", "/media?kind=music&fresh=1&" + u)[1]["items"]
    def known(self): self.until(lambda: any(x.get("title") for x in self.items("")))
    def test_song_lengths_and_years(self):
        """How long a song plays, from its first bytes and without playing it."""
        import tags, wave
        f = self.d / "a.wav"
        with wave.open(str(f), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0" * 48000)
        self.assertEqual(tags.read(str(f))["length"], 3); year = b"\0" + b"2021-05-01"; t = b"TDRC" + len(year).to_bytes(4, "big") + b"\0\0" + year
        f = self.d / "a.mp3"; f.write_bytes(b"ID3\3\0\0\0\0\0" + bytes([len(t)]) + t + (b"\xff\xfb\x90\0" + b"\0" * 413) * 383); x = tags.read(str(f)); self.assertEqual((x["length"], x["year"]), (10, 2021))
        f.write_bytes(b"\xff\xfb\x90\0" + b"\0" * 32 + b"Xing\0\0\0\1" + (3829).to_bytes(4, "big") + b"\0" * 900); self.assertEqual(tags.read(str(f))["length"], 100)
        f = self.d / "a.flac"; f.write_bytes(b"fLaC\x80\0\0\x22" + b"\0" * 10 + (44100 << 44 | 1 << 41 | 15 << 36 | 44100 * 61).to_bytes(8, "big") + b"\0" * 16); self.assertEqual(tags.read(str(f))["length"], 61)
        f = self.d / "a.opus"; f.write_bytes(b"OggS" + b"\0" * 24 + b"OpusHead" + b"\0" * 99 + b"OggS\0\4" + (48000 * 42).to_bytes(8, "little") + b"\0" * 20); self.assertEqual(tags.read(str(f))["length"], 42)
    def test_tags(self):
        import tags
        t = tags.read(str(self.d / "b.mp3"), True); self.assertEqual((t["title"], t["artist"], t["album"], t["track"], t["art"], t["cover"]), ("First", "Björk", "Best", 1, True, PIC)); self.assertNotIn("cover", tags.read(str(self.d / "b.mp3")))
        box = lambda k, b: struct.pack(">I", len(b) + 8) + k + b; val = lambda b: box(b"data", b"\0" * 8 + b); f = self.d / "x.m4a"
        f.write_bytes(box(b"ftyp", b"M4A ") + box(b"moov", box(b"udta", box(b"meta", b"\0" * 4 + box(b"ilst", box(b"\xa9nam", val("Lied".encode())) + box(b"\xa9ART", val(b"Wer")) + box(b"trkn", val(b"\0\0\0\7\0\x09\0\0")) + box(b"covr", val(PIC))))))); t = tags.read(str(f), True); self.assertEqual((t["title"], t["artist"], t["track"], t["cover"]), ("Lied", "Wer", 7, PIC))
        note = lambda *c: struct.pack("<I", 1) + b"v" + struct.pack("<I", len(c)) + b"".join(struct.pack("<I", len(x)) + x for x in c); c = note(b"title=Song", b"ARTIST=Me", b"tracknumber=3"); f = self.d / "x.flac"
        pic = struct.pack(">II", 3, 10) + b"image/jpeg" + struct.pack(">I", 0) + b"\0" * 16 + struct.pack(">I", len(PIC)) + PIC; f.write_bytes(b"fLaC\4" + len(c).to_bytes(3, "big") + c + b"\x86" + len(pic).to_bytes(3, "big") + pic); t = tags.read(str(f), True); self.assertEqual((t["title"], t["artist"], t["track"], t["cover"]), ("Song", "Me", 3, PIC))
        f = self.d / "x.ogg"; f.write_bytes(b"OggS" + b"\0" * 30 + b"\3vorbis" + c); self.assertEqual(tags.read(str(f))["title"], "Song"); f = self.d / "old.mp3"; f.write_bytes(b"\xff\xfb" * 90 + b"TAG" + b"Old one".ljust(30, b"\0") + b"Her".ljust(30, b"\0") + b"\0" * 65); self.assertEqual((tags.read(str(f))["title"], tags.read(str(f))["artist"]), ("Old one", "Her"))
        good = (self.d / "b.mp3").read_bytes()
        for name in ("b.mp3", "x.m4a", "x.flac", "x.ogg"):
            raw = (self.d / name).read_bytes()
            for n in range(0, len(raw), 7): (self.d / "cut").with_suffix(Path(name).suffix).write_bytes(raw[:n] + bytes([255, n % 256]) + raw[n + 3:]); tags.read(str((self.d / "cut").with_suffix(Path(name).suffix)), True)
    def test_albums_covers_and_playlists(self):
        self.known(); self.assertEqual([x.get("title") or x["name"] for x in self.items("sort=title")], ["First", "plain", "Second"]); self.assertEqual([x["title"] for x in self.items("q=bj%C3%B6rk")], ["First"])
        al = self.go("GET", "/media/albums")[1]["albums"]; best = next(a for a in al if a["name"] == "Best"); self.assertEqual((best["songs"], best["artist"], len(al)), (2, "Various artists", 2)); self.assertEqual([x["title"] for x in self.items("sort=new&album=" + urllib.parse.quote(best["id"]))], ["First", "Second"])
        one = "shared/Music/Album/"; art = lambda p: urllib.request.urlopen(urllib.request.Request(self.url + "/media/cover?path=" + p, headers={"Authorization": "Bearer " + self.t["bob"]})).read()
        self.assertEqual((art(best["path"]), art(one + "a.mp3")), (PIC, b"")); (self.d / "cover.jpg").write_bytes(PIC); self.assertEqual(art(one + "a.mp3"), PIC); self.assertEqual(self.go("GET", "/media/cover?path=shared/Music/Album/cover.jpg")[0], 400)
        L = "/media/playlists"; code, r = self.go("POST", L, J(name="Party", paths=[one + "b.mp3"])); self.assertEqual(code, 200); i = r["id"]; self.assertEqual(self.go("PUT", f"{L}/{i}", J(add=[one + "a.mp3", "shared/gone.mp3"]))[0], 200); r = self.go("GET", f"{L}/{i}")[1]; self.assertEqual(([x["title"] for x in r["items"]], r["missing"]), (["First", "Second"], 1))
        self.assertEqual(self.go("GET", f"{L}/{i}", "cat")[0], 404); self.assertEqual(self.go("DELETE", f"{L}/{i}", "cat")[0], 404); self.assertEqual(self.go("GET", L, "cat")[1], {"playlists": []})
        for bad in (J(name=""), J(name="x", paths="y"), J(name="x", paths=[1]), J(name="a\nb")): self.assertEqual(self.go("POST", L, bad)[0], 400)
        self.assertEqual(self.go("PUT", f"{L}/{i}", J(name="New", paths=[]))[0], 200); self.assertEqual(self.go("GET", L)[1]["playlists"], [{"id": i, "name": "New", "songs": 0, "covers": []}]); self.assertEqual(self.go("DELETE", f"{L}/{i}")[0], 200); self.assertEqual(self.go("GET", f"{L}/{i}")[0], 404)
    def test_finding_covers(self):
        """A made-up MusicBrainz: only the album that is really the same gets the picture, and each album is asked for once."""
        import covers; from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        G, asked, busy = "0" * 35, [], [1]; who = lambda n: [{"name": n, "artist": {"name": n}}]; found = [{"id": G + "1", "title": "Best Of", "artist-credit": who("Her")}, {"id": G + "2", "title": "Home (Live)", "artist-credit": who("The H\u00ebr")}, {"id": G + "3", "title": "Home", "artist-credit": who("The H\u00ebr")}, {"id": G + "4", "title": "Home", "artist-credit": who("Somebody")}]
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                asked.append(urllib.parse.unquote_plus(self.path)); b = PIC if "/pic/" in self.path and G + "3" in self.path else json.dumps({"release-groups": found, "recordings": []}).encode() if "/ws/" in self.path else b""
                self.send_response(503 if busy else 200 if b else 404); busy and busy.pop(); self.end_headers(); self.wfile.write(b)
        web = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start(); self.addCleanup(web.server_close); self.addCleanup(web.shutdown); u = f"http://127.0.0.1:{web.server_port}"
        old = covers.SEARCH, covers.PICTURES, covers.PAUSE; self.addCleanup(lambda: [setattr(covers, k, v) for k, v in zip(("SEARCH", "PICTURES", "PAUSE"), old)]); covers.SEARCH, covers.PICTURES, covers.PAUSE = u + "/ws/", u + "/pic", .01; covers.PICTURES += "/"
        for n in self.d.iterdir(): n.unlink()
        song = lambda n, who, album, title: (self.d / n).write_bytes(b"\xff\xfb" * 90 + b"TAG" + title.ljust(30, b"\0") + who.ljust(30, b"\0") + album.ljust(30, b"\0") + b"\0" * 35)
        song("1.mp3", b"Her", b"Home (Deluxe)", b"One"); song("2.mp3", b"Her", b"Home (Deluxe)", b"Two"); song("3.mp3", b"Nobody", b"Nothing", b"Three"); (self.d / "just a file.mp3").write_bytes(b"\xff\xfb" * 90); m = self.mod["media"]; c = m.covers
        def settle(done):
            for _ in range(100):
                r = {x["name"]: x for x in self.items("fresh=1")}
                if done(r): return r
                time.sleep(.1)
            self.fail(f"it did not settle: {r} {asked}")
        settle(lambda r: r["1"].get("album")); time.sleep(.3); self.assertEqual(asked, [])  # nothing is asked in tests and the demo
        self.assertEqual(self.go("PUT", "/media/covers", "bob", J(on=False))[0], 403); self.assertEqual(self.go("PUT", "/media/covers", "ann", J(on=1))[0], 400); self.go("PUT", "/media/covers", "ann", J(on=False)); c.live = True; settle(lambda r: True); m.files_changed(); settle(lambda r: True); time.sleep(.2); self.assertEqual(asked, [])  # switched off
        self.assertTrue(self.go("PUT", "/media/covers", "ann", J(on=True))[1]["on"]); r = settle(lambda r: r["1"].get("pic") and r["2"].get("pic")); self.assertNotIn("pic", r["just a file"]); settle(lambda r: not c.jobs and not c.thread.is_alive()); self.assertNotIn("pic", settle(lambda r: True)["3"])
        self.assertEqual(sum("Home" in a for a in asked), 1 + ("Home" in asked[0])); self.assertFalse([a for a in asked if "just a file" in a]); n = len(asked)
        art = lambda n: urllib.request.urlopen(urllib.request.Request(self.url + "/media/cover?path=shared/Music/Album/" + n, headers={"Authorization": "Bearer " + self.t["bob"]})).read(); self.assertEqual((art("1.mp3"), art("3.mp3")), (PIC, b"")); self.assertEqual(self.go("GET", "/media/covers", "ann")[1], {"on": True, "found": 1, "looking": 0}); self.assertTrue(next(a for a in self.go("GET", "/media/albums")[1]["albums"] if a["artist"] == "Her")["pic"])
        self.assertEqual(self.go("DELETE", "/media/cover?path=shared/Music/Album/1.mp3")[0], 200); r = settle(lambda r: "pic" not in r["1"] and "pic" not in r["2"]); time.sleep(.3); self.assertEqual((art("2.mp3"), len(asked)), (b"", n))  # a wrong one is not looked for again
        (self.d / "cover.jpg").write_bytes(PIC); m.files_changed(); self.assertEqual(settle(lambda r: r["1"].get("pic"))["1"]["pic"], "1")
    def test_next_seen_and_subtitles(self):
        d = self.data / "files/Show"; d.mkdir(); [(d / n).write_bytes(b"v") for n in ("E1.mp4", "E2.mp4", "E10.mp4", "E3.avi")]; (d / "E1.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n"); (d / "E1.nl.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHoi\n"); N = lambda n: self.go("GET", "/media/next?path=shared/Show/" + n)[1]
        self.go("GET", "/media?kind=video&fresh=1"); r = N("E2.mp4"); self.assertEqual((r["previous"]["name"], r["next"]["name"]), ("E1", "E10")); self.assertEqual((N("E1.mp4")["previous"], N("E10.mp4")["next"], N("nope.mp4")["next"]), (None, None, None))
        S = "/media/subtitles?path=shared/Show/E1.mp4"; self.assertEqual(self.go("GET", S + "&list=1")[1], {"subtitles": ["en", "nl"]}); self.assertIn("Hoi", str(self.go("GET", S + "&n=1")[1])); self.assertEqual(self.go("GET", S + "&n=2")[0], 404)
        P = lambda at: self.go("POST", "/media/position", J(path="shared/Show/E1.mp4", at=at, length=1000, done=True)); P(400); P(980); x = next(x for x in self.go("GET", "/media?kind=video")[1]["items"] if x["name"] == "E1"); self.assertTrue(x["seen"]); self.assertNotIn("at", x); self.assertEqual(self.go("GET", "/media/position?path=shared/Show/E1.mp4")[1], {"at": 0}); self.assertEqual(self.go("GET", "/media?kind=video")[1]["going"], [])

class Casting(Files):
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None
    def go(self, m, p, a=None, b=None):
        who, body = (b or "bob", a) if isinstance(a, bytes) else (a or "bob", b); return self.req(m, p, body, self.t[who])
    def setUp(self):
        super().setUp(); self.calls = calls = []; self.now = now = {"state": "STOPPED", "refuse": False}; from http.server import BaseHTTPRequestHandler, HTTPServer
        class TV(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def out(self, code, b): self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            def do_GET(self): self.out(200, b'<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><friendlyName>Living &amp; room</friendlyName><modelName>Test TV</modelName><UDN>uuid:tv-1</UDN><serviceList><service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType><controlURL>/control</controlURL></service></serviceList></device></root>')
            def do_POST(self):
                b = self.rfile.read(int(self.headers["Content-Length"])).decode(); a = self.headers["SOAPACTION"].strip('"').split("#")[1]; calls.append((a, b)); core_xml = __import__("xml.etree.ElementTree", fromlist=["x"]).fromstring(b)
                if a == "SetAVTransportURI": now["url"] = next(e.text for e in core_xml.iter() if e.tag == "CurrentURI"); now["meta"] = next(e.text for e in core_xml.iter() if e.tag == "CurrentURIMetaData")
                if a == "Play": now["state"] = "PLAYING"
                if a == "Pause": now["state"] = "PAUSED_PLAYBACK"
                if now["refuse"]: return self.out(500, b"<e><errorDescription>Illegal MIME-type</errorDescription></e>")
                self.out(200, f"<r><CurrentTransportState>{now['state']}</CurrentTransportState><RelTime>0:01:05</RelTime><TrackDuration>1:00:00.000</TrackDuration></r>".encode())
        self.tv = HTTPServer(("127.0.0.1", 0), TV); threading.Thread(target=self.tv.serve_forever, daemon=True).start(); self.loc = f"http://127.0.0.1:{self.tv.server_port}/d.xml"
        self.cast = self.mod["cast"]; self.d = self.cast.start.__globals__["describe"](self.loc, "127.0.0.1"); self.cast.found[self.d["id"]] = {**self.d, "seen": time.time()}; (self.data / "files/a & b.mp4").write_bytes(b"0123456789")
    def tearDown(self): self.tv.shutdown(); self.tv.server_close(); super().tearDown()
    def test_playing(self):
        self.assertEqual(self.go("GET", "/cast")[1]["devices"], [{"id": "uuidtv-1", "name": "Living & room", "about": "Test TV"}]); self.assertEqual(self.req("GET", "/cast", token="x")[0], 401); T = "/cast/uuidtv-1/"
        self.assertEqual(self.go("POST", T + "play", J(path="shared/a & b.mp4"))[0], 200); self.assertEqual([c[0] for c in self.calls], ["Stop", "SetAVTransportURI", "Play"]); self.assertIn("video/mp4", self.now["meta"]); self.assertIn("a &amp; b", self.now["meta"])
        r = urllib.request.Request(self.now["url"], headers={"Range": "bytes=2-4", "getcontentFeatures.dlna.org": "1"})
        with urllib.request.urlopen(r) as x: self.assertEqual((x.status, x.read(), x.headers["Content-Type"]), (206, b"234", "video/mp4")); self.assertIn("OP=01", x.headers["contentFeatures.dlna.org"])
        with urllib.request.urlopen(urllib.request.Request(self.now["url"], method="HEAD")) as x: self.assertEqual((x.headers["Content-Length"], x.read()), ("10", b""))
        self.assertEqual(self.go("GET", "/cast/uuidtv-1")[1], {"state": "playing", "at": 65, "length": 3600}); self.assertEqual(self.go("POST", T + "seek", J(at=3700))[0], 200); self.assertIn("<Target>1:01:40</Target>", self.calls[-1][1])
        self.assertEqual(self.go("POST", T + "pause")[0], 200); self.assertEqual(self.go("GET", "/cast/uuidtv-1")[1]["state"], "paused"); self.assertEqual(self.go("POST", T + "explode")[0], 404); self.assertEqual(self.go("POST", T + "seek", J(at="x"))[0], 400); self.assertEqual(self.go("POST", "/cast/other/pause")[0], 404)
        self.now["refuse"] = True; code, r = self.go("POST", T + "play", J(path="shared/a & b.mp4")); self.assertEqual(code, 502); self.assertIn("Illegal MIME-type", str(r)); self.assertEqual(self.req("GET", "/tv/nope/film.mp4", token="")[0], 404); k = next(iter(self.cast.given)); self.assertEqual(self.req("GET", f"/tv/{k}/film.mp4", token="")[0], 200); self.cast.given[k] = (*self.cast.given[k][:4], "192.168.1.77"); self.assertEqual(self.req("GET", f"/tv/{k}/film.mp4", token="")[0], 404)
        self.assertEqual(self.go("POST", T + "play", J(path="mine/secret.mp4"), "cat")[0], 404); (self.data / "files/t.txt").write_text("x"); self.assertEqual(self.go("POST", T + "play", J(path="shared/t.txt"))[0], 400)
    def test_only_the_device_itself(self):
        d = self.cast.start.__globals__["describe"]; self.assertIsNone(d(self.loc, "127.0.0.2")); self.assertIsNone(d("http://8.8.8.8/x", "8.8.8.8")); self.assertIsNone(d("file:///etc/passwd", "127.0.0.1"))
        with self.assertRaises(ValueError): self.cast.start.__globals__["xml"](b'<!DOCTYPE x [<!ENTITY a "b">]><x/>')

class Fresh(Server):
    """New in 2.7: fast loading, pages and projects as apps, and asking systemd again after a miss."""
    def test_page_is_kept_by_the_browser(self):
        import gzip, re
        G = lambda p, **h: urllib.request.urlopen(urllib.request.Request(self.url + p, headers=h)); page = G("/").read().decode(); app = re.search(r"/app\.js\?v=\w{12}", page)[0]
        with G("/") as r: self.assertEqual(r.headers["Cache-Control"], "no-cache")
        with G(app) as r: self.assertIn("immutable", r.headers["Cache-Control"]); plain = r.read()
        with G("/app.js?v=old") as r: self.assertEqual(r.headers["Cache-Control"], "no-cache")
        with G(app, **{"Accept-Encoding": "gzip"}) as r: raw = r.read(); self.assertEqual(r.headers["Content-Encoding"], "gzip"); self.assertEqual(gzip.decompress(raw), plain); self.assertLess(len(raw), len(plain) * .6)
        v = app.split("=")[1]
        for p in (P / "server/web").rglob("*.js"):
            text = G("/" + p.relative_to(P / "server/web").as_posix()).read().decode(); self.assertEqual(re.findall(r'from "(/[^"]+\.js)"', text), [], p); self.assertEqual({x for x in re.findall(r'from "/[^"]+\.js\?v=(\w+)"', text)} - {v}, set(), p)
        self.assertIn("}.js?v=" + v, plain.decode())
    def test_web_page_as_app(self):
        self.assertEqual(self.req("PUT", "/apps/page?file=index.html&new=1", b"<h1>Hi there</h1>")[0], 200); a = self.until(lambda: (x := self.req("GET", "/apps/page")[1])["state"] == "running" and x.get("web") and x)
        self.assertIn(b"Hi there", self.visit("page")[1])
    def test_fetch_from_the_internet(self):
        g = self.mod["apps"].list.__globals__; b = io.BytesIO(); asked = []
        with zipfile.ZipFile(b, "w") as z: z.writestr("proj-main/main.py", "import time\nprint('ok')\ntime.sleep(60)\n")
        real = urllib.request.urlopen
        def fake(r, *a, **k):
            u = r.full_url if hasattr(r, "full_url") else r
            if u.startswith("http://127."): return real(r, *a, **k)
            asked.append(u); return io.BytesIO(b.getvalue())
        with mock.patch.object(urllib.request, "urlopen", fake): self.assertEqual(self.js("POST", "/apps/proj/fetch", {"url": "https://github.com/some/proj", "title": "My proj"})[0], 200)
        self.assertEqual(asked, ["https://codeload.github.com/some/proj/zip/HEAD"]); self.assertEqual(self.req("GET", "/apps/proj")[1]["title"], "My proj")
        for bad in ("file:///etc/passwd", "ftp://x/y", "", "https:///x"): self.assertEqual(self.js("POST", "/apps/bad/fetch", {"url": bad, "title": "x"})[0], 400, bad)
    def js(self, m, p, d): return self.req(m, p, json.dumps(d).encode())
    def test_asks_systemd_again(self):
        b = box.Linux.__new__(box.Linux); b.show = lambda u, p: [{"ActiveState": "slow"} for _ in u]; b.rest = b.missed = 0; answers = [TimeoutError("timed out"), {"x.service": "active"}]
        def states(u):
            a = answers.pop(0)
            if isinstance(a, Exception): raise a
            return a
        with mock.patch.object(box.bus, "states", states), mock.patch("builtins.print"):
            self.assertEqual(b.query(["x.service"])["x.service"]["ActiveState"], "slow"); self.assertEqual(b.query(["x.service"])["x.service"]["ActiveState"], "slow"); self.assertEqual(len(answers), 1); b.rest = 0
            self.assertEqual(b.query(["x.service"])["x.service"]["ActiveState"], "active"); self.assertEqual(b.missed, 0)
    def test_torrents_have_room_for_threads(self):
        """One thread for each tracker: with 8 MB each, a torrent with 20 trackers crashed Transmission."""
        t = (P / "server/voidcloud-torrents.service").read_text(); self.assertIn("\nLimitSTACK=1M\n", t); self.assertIn("\nLimitDATA=160M\n", t)

class Sleeping(Server):
    PAGE = b"import os\nfrom http.server import *\nclass H(BaseHTTPRequestHandler):\n    def do_GET(s): s.send_response(200); s.send_header('Content-Length','5'); s.end_headers(); s.wfile.write(b'hello')\nThreadingHTTPServer(('0.0.0.0',int(os.environ['PORT'])),H).serve_forever()\n"
    def setUp(self):
        super().setUp(); self.req("PUT", "/apps/a?file=main.py", self.PAGE); self.port = self.until(lambda: (x := self.req("GET", "/apps/a")[1])["web"] and x)["port"]; self.m = self.mod["apps"]
    def sleep(self, **d): return self.req("POST", "/apps/a/sleep", json.dumps(d).encode())
    def state(self): return self.req("GET", "/apps/a")[1]["state"]
    def test_visitors_wake_it(self):
        import socket
        self.assertEqual(self.sleep(now=True)[1]["state"], "asleep"); self.assertEqual([a["name"] for a in self.req("GET", "/launcher")[1]["apps"]], ["a"]); s = socket.create_connection(("127.0.0.1", self.port)); time.sleep(.2); s.close(); self.assertEqual(self.fetch(f"http://127.0.0.1:{self.port}/")[0], 401); self.assertEqual(self.state(), "asleep")  # a look at the door is no visit, and strangers wake nobody
        out = []; jobs = [threading.Thread(target=lambda: out.append(self.visit("a")[1])) for _ in range(8)]; [j.start() for j in jobs]; [j.join() for j in jobs]; self.assertEqual(out, [b"hello"] * 8); self.assertEqual(self.state(), "running")
    def test_when_it_sleeps(self):
        self.box.memory_now = lambda: {"available": 60}; self.m.look_around(0); self.m.look_around(9999); self.assertEqual(self.state(), "running")  # your own code only sleeps if you say so
        self.assertEqual(self.sleep(on=True)[1]["sleeps"], True); self.m.look_around(0); self.m.look_around(899); self.assertEqual(self.state(), "running"); self.assertEqual(self.visit("a")[0], 200); self.m.look_around(1000); self.m.look_around(1800); self.assertEqual(self.state(), "running"); self.box.app_work = lambda: {"a": 50}; self.m.look_around(1850); self.m.look_around(2700); self.assertEqual(self.state(), "running"); self.m.look_around(2751); self.assertEqual(self.state(), "asleep")
        self.assertEqual(self.sleep(on=False)[1]["state"], "running"); self.sleep(on=True); self.box.memory_now = lambda: {"available": 20}; self.m.look_around(0); self.m.look_around(181); self.assertEqual(self.state(), "asleep"); self.assertEqual(self.sleep(x=1)[0], 400)
    def test_stays_awake_while_there_is_room(self):
        self.req("PUT", "/apps/b?file=main.py", self.PAGE); self.until(lambda: self.req("GET", "/apps/b")[1]["web"]); [self.req("POST", f"/apps/{n}/sleep", b'{"on": true}') for n in "ab"]; self.box.app_work = lambda: {}; self.m.gate.visitors(); states = lambda: [self.req("GET", f"/apps/{n}")[1]["state"] for n in "ab"]
        self.m.look_around(0); self.m.quiet["b"] = (-500, 0); self.m.look_around(99999); self.assertEqual(states(), ["running", "running"]); self.box.memory_now = lambda: {"available": 60}; self.m.look_around(99999); self.assertEqual(states(), ["running", "asleep"]); self.m.look_around(99999); self.assertEqual(states(), ["asleep", "asleep"])
        self.assertEqual(self.req("POST", "/apps/a/wake"), (200, {})); self.until(lambda: self.state() == "running"); self.assertEqual(self.req("POST", "/apps/zz/wake")[0], 404)
    def test_everything_else_still_works(self):
        self.sleep(now=True); self.assertEqual(self.req("POST", "/apps/a/stop")[1]["state"], "stopped"); self.assertEqual(self.visit("a")[0], 503); self.assertEqual(self.sleep(now=True)[0], 409); self.req("POST", "/apps/a/start"); self.sleep(now=True); self.assertEqual(self.req("PUT", "/apps/a?file=main.py", self.PAGE.replace(b"hello", b"other"))[0], 200); self.until(lambda: self.req("GET", "/apps/a")[1]["web"]); self.assertEqual(self.visit("a")[1], b"other")
        self.sleep(now=True); self.assertEqual(self.visit("a")[1], b"other"); self.assertEqual(self.req("DELETE", "/apps/a")[0], 200); self.assertFalse(self.m.gate.doors)
    def test_service_files(self):
        s = (P / "server/voidapp@.service").read_text(); self.assertIn("ConditionPathExists=!/srv/data/voidcloud/apps/%i/asleep", s.split("[Service]")[0]); units = (P / "server/install.sh").read_text().split('UNITS="')[1].split('"')[0].split(); self.assertEqual(sorted(units), sorted([*(f.name for f in (P / "server").glob("*.service")), "voidcloud-health.timer"]))
        self.assertEqual(subprocess.run(["sh", "-n", str(P / "server/memory.sh")]).returncode, 0)
        for squeezed, room in ((0, 117), (60, 117), (130, 67)): self.box.memory_now = lambda: {"available": 117, "squeezed": squeezed}; self.assertEqual(self.m.room(), room)
        for f in ("voidcloud-adblock.service", "voidapp@.service", "voidcloud-torrents.service"): self.assertIn("LimitSTACK=", (P / "server" / f).read_text())

class Gates(Server):
    """One login for everything: the gate in front of every app."""
    SHOW = b"import os\nfrom http.server import *\nclass H(BaseHTTPRequestHandler):\n    protocol_version = 'HTTP/1.1'\n    def go(s):\n        n = int(s.headers.get('Content-Length', 0)); b = s.rfile.read(n); out = (s.command + ' ' + s.path + '\\n' + str(s.headers) + str(len(b))).encode(); s.send_response(200); s.send_header('Content-Length', str(len(out))); s.send_header('X-Frame-Options', 'DENY'); s.send_header('Set-Cookie', 'voidcloud_app=evil'); s.send_header('Set-Cookie', 'mine=1'); s.send_header('Content-Security-Policy', \"default-src 'self'; frame-ancestors 'none'\"); s.end_headers(); s.wfile.write(out)\n    do_GET = do_POST = do_PUT = go\nThreadingHTTPServer(('0.0.0.0', int(os.environ['PORT'])), H).serve_forever()\n"
    J = lambda self, m, p, token=TOKEN, **d: self.req(m, p, json.dumps(d).encode(), token)
    def setUp(self):
        super().setUp(); self.t = {}
        for n, a in (("ann", True), ("bob", False), ("cat", False)): self.J("POST", "/setup" if a else "/people", name=n, password="long-enough-1"); self.t[n] = self.J("POST", "/login", "", name=n, password="long-enough-1")[1]["token"]
        self.req("PUT", "/apps/a?file=main.py", self.SHOW); self.port = self.until(lambda: (x := self.req("GET", "/apps/a")[1])["web"] and x)["port"]; self.at = f"http://127.0.0.1:{self.port}"
    def test_who_may_open_it(self):
        may = lambda n: self.J("POST", "/apps/a/enter", self.t[n])[0]; shown = lambda n: [a["name"] for a in self.req("GET", "/launcher", token=self.t[n])[1]["apps"]]
        self.assertEqual((may("ann"), may("bob")), (200, 200)); self.assertEqual(self.J("POST", "/apps/a/enter", "")[0], 401); self.assertEqual(self.fetch(self.at)[0], 401); self.assertEqual(self.visit("a", token=self.t["bob"])[0], 200); bob = {"Cookie": self.cookie}
        self.assertEqual(self.J("POST", "/apps/a/access", self.t["bob"], who="public")[0], 403)
        for bad in ("x", ["nobody"], 5, {}): self.assertEqual(self.J("POST", "/apps/a/access", who=bad)[0], 400, bad)
        self.J("POST", "/apps/a/access", who="admins"); self.assertEqual((may("ann"), may("bob"), shown("bob"), self.fetch(self.at, headers=bob)[0]), (200, 403, [], 403)); self.J("POST", "/apps/a/access", who=["cat"]); self.assertEqual((may("cat"), may("bob"), shown("cat")), (200, 403, ["a"]))
        self.req("DELETE", "/people/cat"); self.assertEqual(self.req("GET", "/apps/a")[1]["who"], []); self.J("POST", "/apps/a/access", who="public"); self.assertEqual(self.fetch(self.at)[0], 200)
        self.J("POST", "/apps/a/access", who="people"); self.assertEqual(self.fetch(self.at, headers=bob)[0], 200); self.J("POST", "/logout", self.t["bob"]); self.assertEqual(self.fetch(self.at, headers=bob)[0], 401)  # logging out counts everywhere, at once
    def test_what_the_app_gets_to_see(self):
        c, b = self.visit("a", "/x?y=1", self.t["bob"], headers={"X-VoidCloud-User": "ann", "X_VoidCloud_Admin": "1", "x-voidcloud-key": "made-up-key"}); b = b.decode(); self.assertIn("GET /x?y=1", b); self.assertNotIn("voidcloud_app", b); self.assertNotIn("User: ", b.replace("User-Agent: ", "")); self.assertNotIn("Admin", b); self.assertNotIn(": made-up-key", b)
        self.assertNotIn("X-Frame-Options", self.headers); self.assertEqual(self.headers.get_all("Set-Cookie"), ["mine=1"]); p = self.headers.get_all("Content-Security-Policy"); self.assertNotIn("frame-ancestors", p[0]); self.assertEqual(p[1], "frame-ancestors 'self' " + self.url)
        self.J("POST", "/apps/a/access", tell=True); b = self.visit("a", "/", self.t["bob"], headers={"Cookie": ""})[1]; self.cookie += "; other=5"; b = self.fetch(self.at, headers={"Cookie": self.cookie, "X-VoidCloud-User": "ann"})[1].decode(); self.assertIn("X-VoidCloud-User: bob\n", b); self.assertIn("X-VoidCloud-Admin: 0\n", b); self.assertIn("Cookie: other=5\n", b); self.assertNotIn("ann", b); self.assertIn("X-VoidCloud-Key: " + self.mod["apps"].key("a"), b)
        big = os.urandom(3 << 20); self.assertTrue(self.fetch(self.at, "PUT", big, {"Cookie": self.cookie})[1].endswith(str(len(big)).encode()))
    def test_tickets_and_passes(self):
        d = self.J("POST", "/apps/a/enter", self.t["bob"])[1]; go = lambda p: self.raw(f"GET {p} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n\r\n"); r = go(d["path"]); self.assertIn(b" 303 ", r); self.assertIn(b"HttpOnly; SameSite=Lax", r); self.assertIn(b" 401 ", go(d["path"]))  # once
        for to in ("//evil.example", "/\\evil", "http://evil", "/%0d%0aX:1"): self.assertIn(b"Location: /\r\n", go(f"/.voidcloud/enter?ticket={self.J('POST', '/apps/a/enter', self.t['bob'])[1]['path'].split('ticket=')[1].split('&')[0]}&to={to}"), to)
        self.visit("a", token=self.t["bob"]); good = self.cookie; self.assertEqual(self.fetch(self.url + "/logout", "POST", b"{}", {"Authorization": "Bearer nobody"})[0], 401); self.assertIn("voidcloud_app=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0", self.headers["Set-Cookie"]); key = f"voidcloud_app=key.{int(time.time()) + 999}." + good.rsplit(".", 1)[1]
        for bad in (good[:-1] + ("0" if good[-1] != "0" else "1"), key, "voidcloud_app=", good.replace("app=", "app=x")): self.assertEqual(self.fetch(self.at, headers={"Cookie": bad})[0], 401, bad)
        self.assertEqual(self.req("GET", "/files?path=shared", token=good.split("=")[1])[0], 401)  # it opens apps, and nothing else
        c, page = self.fetch(self.at, headers={"Accept": "text/html"}); self.assertEqual(c, 401); self.assertIn(f"{self.url}/#/apps/a/open".encode(), page); self.assertNotIn("WWW-Authenticate", self.headers)
    def raw(self, text):
        import socket
        with socket.create_connection(("127.0.0.1", self.port), 10) as s:
            s.sendall(text.encode("latin-1")); out = b""
            while c := s.recv(65536): out += c
        return out
    def test_odd_requests(self):
        self.visit("a"); H = f"Host: 127.0.0.1:{self.port}\r\nCookie: {self.cookie}\r\n"
        for bad in ("GET / HTTP/1.1\r\n" + H + "Content-Length: 1\r\nContent-Length: 2\r\n\r\n", "GET / HTTP/1.1\r\n" + H + "X : 1\r\n\r\n", "GET / HTTP/1.1\r\n" + H + "X: 1\n Y: 2\r\n\r\n", "GET / HTTP/1.1\r\n" + H + "Host: other\r\n\r\n", "GET http://x/ HTTP/1.1\r\n" + H + "\r\n", "GET / HTTP/1.1\r\n" + H + "Content-Length: +1\r\n\r\n", "GET / HTTP/1.1\r\nHost: a\"b\r\n\r\n"): self.assertIn(b" 400 ", self.raw(bad), bad)
        self.assertIn(b" 411 ", self.raw("POST / HTTP/1.1\r\n" + H + "Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n")); r = self.raw("POST /one HTTP/1.1\r\n" + H + "Content-Length: 2\r\n\r\nabGET /two HTTP/1.1\r\n" + H + "\r\n"); self.assertIn(b"POST /one", r); self.assertNotIn(b"/two", r)
        post = lambda o: self.fetch(self.at, "POST", b"x", {"Cookie": self.cookie, "Origin": o})[0]; self.assertEqual((post(self.at), post("http://127.0.0.1:1"), post("null"), post("http://evil.example")), (200, 403, 403, 403))
    def test_older_apps_move_behind_the_gate(self):
        m = self.mod["apps"]; m.gate.release("a"); self.box.app_stop("a"); env = self.apps / "a/env"; env.write_text(f'PORT="{self.port}"\nDATA_DIR="{self.apps}/a/data"\n'); self.assertEqual((m.key("a"), m.port("a")), ("", self.port)); self.box.app_start("a"); self.until(lambda: self.quiet()); m.move_in(); self.assertEqual(m.port("a"), self.port); self.assertTrue(m.key("a")); self.until(lambda: self.req("GET", "/apps/a")[1]["web"]); self.assertEqual(self.fetch(self.at)[0], 401); self.assertEqual(self.visit("a")[0], 200)
    def quiet(self):
        try: return self.fetch(self.at)[0] == 200
        except OSError: return False
    def test_only_the_gate_gets_in(self):
        """An app may not go around the gate to another one."""
        self.req("POST", "/library/minecraft/install", b"{}"); port = self.until(lambda: (x := self.req("GET", "/apps/minecraft")[1])["web"] and x)["port"]; h = {"X-VoidCloud-User": "ann", "X-VoidCloud-Admin": "1"}; self.assertEqual(self.fetch(f"http://127.0.0.1:{port + 10000}/state", headers=h)[0], 403); self.assertEqual(self.visit("minecraft", "/state", self.t["bob"])[0], 200)
        self.req("POST", "/library/website/install", b"{}"); self.assertEqual([self.J("POST", "/apps/website/enter", self.t[n])[1]["home"] for n in ("ann", "bob")], ["/manage", "/"])
        self.assertEqual([json.loads(self.visit("minecraft", "/state", self.t[n])[1])["admin"] for n in ("ann", "bob")], [True, False]); self.assertEqual(self.visit("minecraft", "/power", self.t["bob"], "POST", b'{"on": false}', {"X-App": "1"})[0], 403); self.assertIn("meta skuid != 0", (P / "server/install.sh").read_text())
    def test_torrents_share_the_login(self):
        import base64
        x = self.mod["extras"]; self.assertEqual(self.J("POST", "/apps/+torrents/enter", self.t["bob"])[0], 403); x.open_door = lambda: None; self.J("POST", "/extras/torrents/on"); door = x.on.__globals__["TorrentDoor"](x); self.assertEqual(self.J("POST", "/apps/+torrents/enter", self.t["ann"])[0], 200); self.assertIn("+torrents", [a["name"] for a in self.req("GET", "/launcher", token=self.t["ann"])[1]["apps"]]); self.assertNotIn("+torrents", [a["name"] for a in self.req("GET", "/launcher", token=self.t["bob"])[1]["apps"]])
        t = x.part("torrents"); self.assertEqual(base64.b64decode(dict(door.tell(None))["Authorization"][6:]).decode(), "voidcloud:" + t["secret"]); self.assertEqual(self.J("POST", "/extras/torrents/all", all=True)[0], 200); self.assertEqual(self.J("POST", "/apps/+torrents/enter", self.t["bob"])[0], 200)

class HomeVpn(Server):
    J = lambda self, m, p, **d: self.req(m, p, json.dumps(d).encode())
    def test_keys(self):
        import curve
        m = lambda k, u: curve.multiply(bytes.fromhex(k), bytes.fromhex(u)).hex(); self.assertEqual(m("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4", "e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c"), "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552")
        nine = "09" + "00" * 31; self.assertEqual(m(nine, nine), "422c8e7a6227d7bca1350b3e2bb7279f7897b87bb6854b783c60e80311ae3079"); import base64; raw = base64.b64decode; x, y = curve.private(), curve.private(); self.assertEqual(curve.multiply(raw(x), raw(curve.public(y))), curve.multiply(raw(y), raw(curve.public(x))))
    def test_devices(self):
        import curve
        self.assertEqual(self.J("POST", "/vpn/devices", name="x")[0], 409); self.assertEqual(self.req("POST", "/extras/vpn/on", b"{}")[0], 200); self.assertEqual(self.J("POST", "/vpn/devices", name="x")[0], 409)
        for bad in ("", "192.168.1.5", "home", "a b.com", "x.com\nPostUp = rm", "10.0.0.1:5"): self.assertEqual(self.J("PUT", "/vpn/address", address=bad)[0], 400, bad)
        self.assertEqual(self.J("PUT", "/vpn/address", address="Home.Example.org")[1]["address"], "home.example.org"); a = self.J("POST", "/vpn/devices", name="Phone")[1]; b = self.J("POST", "/vpn/devices", name="Laptop", all=True)[1]; self.assertIn("Endpoint = home.example.org:51820\nAllowedIPs = 10.77.0.0/24, 192.168.1.0/24\n", a["config"]); self.assertIn("AllowedIPs = 0.0.0.0/0\n", b["config"]); self.assertIn("Address = 10.77.0.3/32", b["config"]); self.assertNotIn("DNS", a["config"])
        saved = json.loads((self.data / "private/extras.json").read_text())["vpn"]; key = a["config"].split("PrivateKey = ")[1].split("\n")[0]; self.assertNotIn(key, json.dumps(saved)); self.assertEqual(curve.public(key), saved["devices"][0]["public"]); shown = json.dumps(self.req("GET", "/vpn")[1]); self.assertNotIn(saved["private"], shown); self.assertNotIn(saved["devices"][0]["shared"], shown)
        conf = helper.vpn_conf({**saved, "devices": saved["devices"] + [{**saved["devices"][0], "ip": "10.77.0.9/0\nPostUp = x"}]}); self.assertEqual(conf.count("[Peer]"), 2); self.assertIn(f"PublicKey = {curve.public(key)}\nPresharedKey", conf); self.assertIn("AllowedIPs = 10.77.0.2/32\n", conf)
        self.req("POST", "/extras/adblock/on", b"{}"); self.assertIn("DNS = 10.77.0.1\n", self.J("POST", "/vpn/devices", name="Third")[1]["config"]); self.assertEqual(self.req("DELETE", "/vpn/devices/" + a["id"])[0], 200); self.assertEqual(self.req("DELETE", "/vpn/devices/" + a["id"])[0], 404); self.assertEqual(self.box.done[-1], "extra-apply-vpn"); self.assertEqual([d["name"] for d in self.req("GET", "/vpn")[1]["devices"]], ["Laptop", "Third"]); self.assertEqual(self.J("POST", "/vpn/devices", name="New")[1]["config"].count("10.77.0.2/32"), 1)
    def test_router(self):
        import upnp
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        got = []; ip = ["81.2.69.142"]
        class R(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self): b = self.rfile.read(int(self.headers["Content-Length"])).decode(); got.append((self.headers["SOAPACTION"].split("#")[1].strip('"'), b)); no = "NewExternalPort>1<" in b; out = f"<e><errorDescription>ConflictInMappingEntry</errorDescription></e>" if no else f"<e><NewExternalIPAddress>{ip[0]}</NewExternalIPAddress></e>"; self.send_response(500 if no else 200); self.end_headers(); self.wfile.write(out.encode())
        s = ThreadingHTTPServer(("127.0.0.1", 0), R); threading.Thread(target=s.serve_forever, daemon=True).start(); D = '<root xmlns="urn:schemas-upnp-org:device-1-0"><service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType><controlURL>%s</controlURL></service></root>'
        r = upnp.Router("127.0.0.1"); r.read("http://127.0.0.1:1/d.xml", (D % "http://10.0.0.9/c").encode()); self.assertIsNone(r.control); r.read(f"http://127.0.0.1:{s.server_port}/d.xml", (D % "/ctl").encode()); self.assertEqual(r.address(), ip[0]); r.open(51820, "192.168.1.213", "a <b>"); self.assertIn("<NewInternalClient>192.168.1.213</NewInternalClient>", got[-1][1]); self.assertIn("a &lt;b&gt;", got[-1][1])
        with self.assertRaisesRegex(OSError, "Conflict"): r.open(1, "x", "y")
        with mock.patch.object(upnp.Router, "find", lambda self: setattr(self, "control", r.control) or setattr(self, "service", r.service)):
            self.req("POST", "/extras/vpn/on", b"{}"); v = self.J("POST", "/vpn/router", open=True)[1]; self.assertEqual((v["router"]["open"], v["router"]["shared"], v["address"]), (True, False, ip[0])); ip[0] = "100.64.3.2"; self.assertTrue(self.J("POST", "/vpn/router")[1]["router"]["shared"]); self.J("POST", "/vpn/devices", name="p"); ip[0] = "81.2.69.143"; self.mod["vpn"].keep_up(); self.assertIn("address changed", json.dumps(self.req("GET", "/overview/alerts")[1])); self.req("POST", "/extras/vpn/off"); self.until(lambda: got[-1][0] == "DeletePortMapping")
        s.shutdown(); s.server_close()

class AdBlocking(Server):
    """The real blocker, with a pretend internet behind it."""
    LIST = b"# x\n127.0.0.1 localhost\n0.0.0.0 0.0.0.0\n0.0.0.0 ads.example.com\n||track.example.net^\n*.wild.example\nplain.example\n<html>\n" + b"".join(b"0.0.0.0 n%d.example\n" % i for i in range(1500))
    def ask(self, name, kind=1, tcp=False, big=False):
        import socket, struct
        q = b"".join(bytes((len(p),)) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", kind, 1); i = os.urandom(2); m = i + b"\1\0\0\1\0\0\0\0\0\0" + q
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM if tcp else socket.SOCK_DGRAM) as s:
            s.settimeout(5); s.connect(("127.0.0.1", self.b.port))
            if tcp: s.sendall(struct.pack(">H", len(m)) + m); f = s.makefile("rb"); r = f.read(struct.unpack(">H", f.read(2))[0])
            else: s.send(m); r = s.recv(9000)
        self.assertEqual(r[:2], i); self.assertEqual(r[12:12 + len(q)], q); return r[3] & 15, r[-4:] if r[7] else None, bool(r[2] & 2), len(r)
    def setUp(self):
        import blocker, socket, struct
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        super().setUp(); self.asked = asked = []; self.quiet = quiet = set(); L = self.LIST
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(L)
        self.web = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.web.serve_forever, daemon=True).start(); 
        for again in range(20):  # one number that is free for both UDP and TCP
            u, t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), socket.socket(); u.bind(("127.0.0.1", 0))
            try: t.bind(u.getsockname()); break
            except OSError: u.close(); t.close()
        t.listen(4); self.up, self.tcp = u, t
        def reply(b): name, kind, q = blocker.question(b); asked.append(name.decode()); n = 60 if name.startswith(b"big.") else 1; return b[:2] + b"\x81\x80\0\1" + struct.pack(">HHH", n, 0, 0) + q + (b"\xc0\x0c\0\1\0\1" + struct.pack(">IH", 0 if name.startswith(b"short") else 60, 4) + bytes((9, 8, 7, 6))) * n
        def udp():
            while True:
                try: b, w = u.recvfrom(4000)
                except OSError: return
                if blocker.question(b)[0] in quiet: continue
                time.sleep(.02); r = reply(b); u.sendto(b"\0\0" + r[2:], w); u.sendto(r, w)  # first a forged one
        def stream():
            while True:
                try: c, _ = t.accept()
                except OSError: return
                with c: f = c.makefile("rb"); r = reply(f.read(struct.unpack(">H", f.read(2))[0])); c.sendall(struct.pack(">H", len(r)) + r)
        threading.Thread(target=udp, daemon=True).start(); threading.Thread(target=stream, daemon=True).start(); self.conf = {"lists": [f"http://127.0.0.1:{self.web.server_port}/l"], "upstream": [list(u.getsockname())], "allow": ["ok.wild.example"], "deny": ["bad.example"], "names": {"nas.home": "192.168.1.9"}}; self.dir = Path(self.tmp.name); self.c = self.dir / "c.json"; self.c.write_text(json.dumps(self.conf)); self.b = blocker.Blocker(self.c, self.dir, self.dir, 0); threading.Thread(target=self.b.serve, daemon=True).start(); self.until(lambda: self.b.size and self.b.port)
    def tearDown(self): self.web.shutdown(); self.web.server_close(); self.up.close(); self.tcp.close(); self.b.report = lambda: None; super().tearDown()
    def test_answers(self):
        no = (0, bytes(4)); a = lambda *x, **k: self.ask(*x, **k)[:2]; self.assertEqual(self.b.size, 1504)
        for n in ("ads.example.com", "ADS.example.com", "track.example.net", "a.b.track.example.net", "x.wild.example", "plain.example", "deep.bad.example"): self.assertEqual(a(n), no, n)
        yes = (0, bytes((9, 8, 7, 6)))
        for n in ("sub.ads.example.com", "example.com", "ok.wild.example", "Mixed.Example.ORG", "localhost"): self.assertEqual(a(n), yes, n)
        self.assertEqual(a("ads.example.com", 28), (0, bytes(4))); self.assertEqual(a("ads.example.com", 65), (0, None)); self.assertEqual(a("nas.home"), (0, bytes((192, 168, 1, 9)))); self.assertEqual(a("nas.home", 28), (0, None)); self.assertEqual(a("use-application-dns.net")[0], 3); self.assertEqual(a("ads.example.com", tcp=True), no); self.assertEqual(a("tcp.example.org", tcp=True), yes)
        n = len(self.asked); self.assertEqual(a("example.com"), yes); self.assertEqual(len(self.asked), n); a("short.example.org"); a("short.example.org"); self.assertEqual(self.asked.count("short.example.org"), 2)
        self.assertEqual(self.ask("big.example.org")[2], True); self.assertEqual(self.ask("big.example.org", tcp=True)[2:], (False, 12 + 21 + 960))
        self.b.report(); d = json.loads((self.dir / "stats.json").read_text()); self.assertEqual(d["names"], 1504); self.assertGreater(d["blocked"], 8); self.assertEqual(d["devices"][0][0], "127.0.0.1"); self.assertEqual(sum(h[2] for h in d["hours"]), d["blocked"]); self.assertNotIn("example.com", [x[2] for x in d["recent"]])  # only blocked names are kept
    def test_silence_junk_and_new_settings(self):
        import socket
        self.quiet.add(b"slow.example.org"); t = time.time(); out = []; jobs = [threading.Thread(target=lambda: out.append(self.raw_slow())) for _ in range(3)]; [j.start() for j in jobs]; time.sleep(.3); self.assertEqual(self.ask("quick.example.org")[0], 0); self.assertLess(time.time() - t, 1.2)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s: [s.sendto(x, ("127.0.0.1", self.b.port)) for x in (b"", b"x", b"\0" * 12, b"\0\0\1\0\0\1\0\0\0\0\0\0\x3fab", b"\xff" * 300)]
        self.c.write_text(json.dumps({**self.conf, "paused": time.time() + 60})); self.b.again = True; self.ask("a.example.org"); self.until(lambda: self.ask("ads.example.com")[1] == bytes((9, 8, 7, 6))); self.c.write_text(json.dumps({**self.conf, "lists": [], "deny": []})); self.b.again = True; self.until(lambda: self.ask("plain.example")[1] != bytes(4)); self.assertEqual(self.b.size, 0); [j.join() for j in jobs]; self.assertEqual(out, [2, 2, 2])
    def raw_slow(self):
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s: s.settimeout(9); s.sendto(b"ab\1\0\0\1\0\0\0\0\0\0\4slow\7example\3org\0\0\1\0\1", ("127.0.0.1", self.b.port)); return s.recv(500)[3] & 15
    def test_settings(self):
        J = lambda **d: self.req("PUT", "/adblock", json.dumps(d).encode()); self.assertEqual(J(level="strong", also=["adult"], allow=["https://Foo.example.com/x", "*.bar.org"])[1]["settings"]["allow"], ["bar.org", "foo.example.com"])
        for bad in ({"level": "x"}, {"deny": ["no spaces.com"]}, {"names": {"a.home": "x"}}, {"names": {"a": "1.2.3.4"}}, {"also": ["x"]}, {"nope": 1}, {"server": "8.8.8.8"}): self.assertEqual(J(**bad)[0], 400, bad)
        self.assertEqual(self.box.done, []); self.req("POST", "/extras/adblock/on", b"{}"); J(server="router"); self.assertEqual(self.req("POST", "/adblock/pause", b'{"minutes":10}')[0], 200); self.assertEqual(self.req("POST", "/adblock/pause", b'{"minutes":-1}')[0], 400); self.assertEqual(self.box.done, ["extra-on-adblock", "extra-apply-adblock", "extra-apply-adblock"])
        c = helper.adblock_conf(json.loads((self.data / "private/extras.json").read_text())["adblock"], "search home\nnameserver 127.0.0.1\nnameserver 192.168.1.254\n"); self.assertEqual(c["upstream"], ["192.168.1.254"]); self.assertEqual(len(c["lists"]), 3); self.assertEqual(helper.adblock_conf({}, "")["upstream"], ["1.1.1.1", "1.0.0.1"])
        N = Extras.NFT; t = helper.firewall_text(N, {"vpn", "adblock"}); self.assertEqual(t.count("voidcloud extra"), 6); self.assertEqual(helper.firewall_text(t, set()), N); self.assertIn("\t\tudp dport 51820 accept", t); self.assertNotIn("51820", helper.firewall_text(N, {"adblock"}))

class Watching(Library):
    """The Cameras app with a pretend camera."""
    def setUp(self):
        import fakecam
        super().setUp(); self.cam = fakecam.serve(P / "tests/camera.mp4", 0, "al", "p w", fps=60); self.at = f"127.0.0.1:{self.cam.getsockname()[1]}"
    def tearDown(self): self.cam.close(); super().tearDown()
    def boxes(self, b): import fakecam; return [k for k, _, _ in fakecam.boxes(b)]
    def test_reading(self):
        import fakecam; sys.path.insert(0, str(P / "apps/cameras")); import rtsp
        sps, pps, pics = fakecam.read(P / "tests/camera.mp4"); self.assertEqual(rtsp.size(sps), (640, 360)); c = rtsp.Camera(f"rtsp://al:p%20w@{self.at}/x"); c.open(); g = c.pictures(); got = [next(g) for _ in range(130)]; c.close(); self.assertEqual([[p for p in x[1] if p[0] & 31 not in (7, 8)] for x in got[:120]], pics); self.assertEqual({(b[0] - a[0]) & 0xFFFFFFFF for a, b in zip(got, got[1:])}, {1500})
        s = fakecam.serve(P / "tests/camera.mp4", fps=2000, lose=97); c = rtsp.Camera(f"rtsp://127.0.0.1:{s.getsockname()[1]}/x"); c.open(); g = c.pictures(); good = {b"".join(p) for p in pics}; got = [next(g) for _ in range(150)]; self.assertTrue(got[0][2]); self.assertTrue(all(b"".join(p for p in x[1] if p[0] & 31 not in (7, 8)) in good for x in got)); c.close(); s.close()  # a lost packet never gives a broken picture
        for path, who, why in (("/nothing", "al:p%20w@", "no video at that address"), ("/h265", "al:p%20w@", "H.265|H265"), ("/x", "al:no@", "did not accept"), ("/x", "", "wants a user name")):
            c = rtsp.Camera(f"rtsp://{who}{self.at}{path}")
            with self.assertRaisesRegex(rtsp.Trouble, why): c.open()
            c.close()
    def test_app(self):
        c, a = self.js("POST", "/library/cameras/install", {}); self.assertEqual(c, 200); self.base = f"http://127.0.0.1:{a['port']}"; self.visit("cameras"); self.until(lambda: self.quiet("/cameras")); url = f"rtsp://al:p%20w@{self.at}/x"
        for bad in ("rtsp://127.0.0.1/x", "rtsp://8.8.8.8/x", "file:///etc/passwd"): self.assertEqual(self.app("POST", "/cameras", {"name": "a", "url": bad})[0], 400, bad)
        self.assertEqual(self.req("PUT", "/apps/cameras/settings", json.dumps({"values": {}, "extra": {"CAMERAS_TEST": "1"}}).encode())[0], 200); time.sleep(.3); self.until(lambda: self.quiet("/cameras")); self.assertEqual(self.app("GET", "/cameras", login=False)[0], 401)
        c, r = self.app("POST", "/cameras", {"name": "a", "url": url.replace("p%20w", "bad")}); self.assertEqual(c, 502); self.assertIn("did not accept", r["error"]); i = self.app("POST", "/cameras", {"name": "Door", "url": url, "record": "always"})[1]["id"]
        c, b = self.app("GET", f"/live/{i}?after=0"); self.assertEqual((c, b[4]), (200, 1)); k = b[5]; self.assertEqual(b[6:6 + k], b"avc1.64001e"); self.assertEqual(self.boxes(b[6 + k:])[:4], [b"ftyp", b"moov", b"moof", b"mdat"]); n = int.from_bytes(b[:4], "big"); c, b = self.app("GET", f"/live/{i}?after={n}"); self.assertEqual((c, b[4], set(self.boxes(b[5:]))), (200, 0, {b"moof", b"mdat"})); self.assertGreater(int.from_bytes(b[:4], "big"), n)
        d = self.app("GET", "/cameras")[1]["cameras"][0]; self.assertEqual(d["state"], "on"); self.assertNotIn("p%20w", json.dumps(d)); self.assertEqual(self.app("PUT", "/cameras/" + i, {"record": "x"})[0], 400); self.assertEqual(self.app("PUT", "/cameras/" + i, {"record": "off"})[0], 200); day = self.until(lambda: self.app("GET", "/days/" + i)[1]["days"])[0]; t = self.until(lambda: self.app("GET", f"/clips/{i}/{day}")[1]["clips"])[0][0]; b = self.app("GET", f"/clip/{i}/{day}/{t}")[1]; self.assertEqual(self.boxes(b)[:2], [b"ftyp", b"moov"]); self.assertEqual(b[b.index(b"tfdt") + 8:][:8], bytes(8))
        h = {"Cookie": self.cookie, "Range": "bytes=4-7"}
        with urllib.request.urlopen(urllib.request.Request(self.base + f"/clip/{i}/{day}/{t}", headers=h)) as r: self.assertEqual((r.status, r.read(), r.headers["Content-Range"]), (206, b"ftyp", f"bytes 4-7/{len(b)}"))
        for bad in (f"/clip/{i}/..%2f..%2f/{t}", f"/clip/{i}/{day}/..%2fx", f"/clips/{i}/..%2f..", "/live/nope"): self.assertEqual(self.app("GET", bad)[0], 404, bad)
        self.assertEqual(self.app("DELETE", "/cameras/" + i)[0], 200); self.assertFalse((self.apps / "cameras/data/recordings" / i).exists()); self.assertEqual(self.app("GET", "/cameras")[1]["cameras"], [])
for n in [n for n in dir(Library) if n.startswith("test_")]: setattr(Watching, n, None)

class Styles(unittest.TestCase):
    def test_no_name_is_used_twice(self):
        """Every app shares one style sheet, so a class may get its own look in one place only."""
        import collections, re
        css = re.sub(r"@media[^{]*{(?:[^{}]*{[^}]*})*\s*}", "", re.sub(r"/\*.*?\*/", "", (P / "server/web/style.css").read_text(), flags=re.S)); rules = re.findall(r"([^{}]+){([^}]*)}", css)
        for what in ("display", "background", "position", "border", "cursor", "touch-action"):
            seen = collections.Counter(c for sel, body in rules if re.search(rf"(^|[; ]){what}:", body) for c in {x.strip() for x in sel.split(",")} if re.fullmatch(r"\.[\w-]+", c))
            self.assertEqual([c for c, n in seen.items() if n > 1], [], what)

class PhoneApps(Files):
    """The apps that programs on a phone talk to, with an app password."""
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None
    def up(self, app, **more):
        c, a = self.req("POST", f"/library/{app}/install", b"{}"); self.assertEqual(c, 200, a); self.app_, self.port = app, a["port"]; self.until(lambda: "is ready" in self.req("GET", f"/apps/{app}/logs")[1]); self.keys = {n: self.s.cloud.accounts.add_key(n, "phone") for n in ("ann", "bob")}
    def page(self, m, p, d=None, who="bob"):
        c, raw = self.visit(self.app_, p, self.t[who], m, json.dumps(d).encode() if isinstance(d, dict) else d, {"X-App": "1"})[:2]
        try: return c, json.loads(raw)
        except ValueError: return c, raw
    def phone(self, m, p, body=None, who="bob", key=None, **h):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15); auth = {"Authorization": "Basic " + base64.b64encode(f"{who}:{key or self.keys[who]}".encode()).decode()} if who else {}; c.request(m, p, body, {**auth, **{k.replace("_", "-"): v for k, v in h.items()}}); r = c.getresponse(); out = r.read(); self.head = r.headers; c.close(); return r.status, out.decode(errors="replace")
    def tasks_too(self):
        """A task made on the page is one on the phone, and the other way round."""
        import datetime
        L = lambda who="bob": self.page("GET", "/tasks", who=who)[1]; P = lambda m, p="/tasks", **d: self.page(m, p, d); day = lambda n: (datetime.date.today() + datetime.timedelta(n)).isoformat()
        self.assertEqual([l["id"] for l in L()["lists"]], ["tasks", "family-tasks"]); self.assertNotIn("tasks", [c["id"] for c in self.page("GET", "/state")[1]["calendars"]]); c, x = self.phone("PROPFIND", "/dav/bob/", '<propfind xmlns="DAV:"><prop><C:supported-calendar-component-set xmlns:C="urn:ietf:params:xml:ns:caldav"/></prop></propfind>', Depth="1"); self.assertIn("/dav/bob/tasks/", x); self.assertIn('name="VTODO"', x)
        self.assertEqual(P("POST", list="tasks", title="Milk", due=day(1), text="")[0], 200); t = L()["tasks"][0]; self.assertEqual((t["title"], t["due"], t["all"], t["done"]), ("Milk", day(1), True, False)); x = self.phone("GET", f"/dav/bob/tasks/{t['href']}")[1]; self.assertIn("BEGIN:VTODO", x); self.assertIn("DUE;VALUE=DATE:" + day(1).replace("-", ""), x)
        self.assertEqual(self.phone("PUT", f"/dav/bob/tasks/{t['href']}", x.replace("SUMMARY:Milk", "SUMMARY:Oat milk\r\nX-APPLE-SORT-ORDER:7").encode(), Content_Type="text/calendar")[0], 204); self.assertEqual(P("PUT", list="tasks", href=t["href"], etag=t["etag"], title="Late", text="")[0], 409); t = L()["tasks"][0]; self.assertEqual(t["title"], "Oat milk")
        self.assertEqual(P("PUT", list="tasks", href=t["href"], etag=t["etag"], title="Oat milk", due=day(1) + "T18:30", zone="Europe/London", important=True, text="two", repeat="")[0], 200); x = self.phone("GET", f"/dav/bob/tasks/{t['href']}")[1]; [self.assertIn(w, x) for w in ("TRIGGER;VALUE=DATE-TIME:", "PRIORITY:1", "X-APPLE-SORT-ORDER:7", "DUE;TZID=Europe/London:")]
        D_ = lambda t, on=True: P("POST", "/tasks/done", list=t["list"], href=t["href"], done=on); self.assertEqual(D_(t)[0], 200); r = L(); self.assertEqual((r["tasks"], len(r["done"])), ([], 1)); self.assertIn("STATUS:COMPLETED", self.phone("GET", f"/dav/bob/tasks/{t['href']}")[1]); D_(t, False); self.assertEqual(len(L()["tasks"]), 1); D_(t); self.assertEqual(self.page("DELETE", "/tasks?list=tasks")[1]["deleted"], 1); self.assertEqual(L()["done"], [])
        self.assertEqual(P("POST", list="tasks", title="Bins", text="", repeat="weekly")[0], 400); P("POST", list="tasks", title="Bins", text="", due=day(-10), repeat="weekly"); self.assertEqual(D_(L()["tasks"][0])[1]["next"], day(4)); t = L()["tasks"][0]; self.assertEqual((t["due"], t["repeat"], t["done"]), (day(4), "weekly", False)); self.assertEqual(self.page("DELETE", f"/tasks?list=tasks&href={t['href']}")[0], 200)
        P("POST", list="tasks", title="Call gran", due=day(0), text=""); t = L()["tasks"][0]; self.assertEqual(L("ann")["tasks"], []); self.assertEqual(P("PUT", list="tasks", to="family-tasks", href=t["href"], etag=t["etag"], title="Call gran", due=day(0), text="")[0], 200); self.assertEqual([(t["list"], t["title"]) for t in L("ann")["tasks"]], [("family-tasks", "Call gran")]); self.until(lambda: "Call gran" in (self.apps / "calendar/data/glance.json").read_text() if (self.apps / "calendar/data/glance.json").exists() else 0)
        self.assertEqual([P("POST", list=l, title="x", text="")[0] for l in ("calendar", "nope")], [404, 404]); self.assertEqual(self.page("DELETE", "/calendars/tasks")[0], 409); self.assertEqual(P("POST", "/calendars", name="Trip", color="#00a888", tasks=True)[0], 200); self.assertIn("Trip", [l["name"] for l in L()["lists"]])
    @unittest.skipUnless(__import__("importlib.util").util.find_spec("radicale"), "needs Radicale: put its folder in PYTHONPATH")
    def test_calendar(self):
        self.up("calendar"); ics = lambda uid, more: ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VEVENT\r\nUID:" + uid + "\r\nDTSTAMP:20260101T000000Z\r\n" + more + "END:VEVENT\r\nEND:VCALENDAR\r\n").encode()
        self.assertEqual(self.phone("PROPFIND", "/dav/", who="")[0], 401); self.assertIn("Basic", self.head["WWW-Authenticate"]); self.assertEqual(self.phone("PROPFIND", "/dav/", who="", X_App="1")[0], 401); self.assertIsNone(self.head["WWW-Authenticate"]); self.assertEqual(self.phone("PROPFIND", "/dav/", key="password-bob")[0], 401)
        self.assertEqual(self.phone("PROPFIND", "/.well-known/caldav")[0], 301); self.assertEqual(self.head["Location"], "/dav/")
        c, x = self.phone("PROPFIND", "/dav/", '<propfind xmlns="DAV:"><prop><current-user-principal/></prop></propfind>', Depth="0"); self.assertEqual(c, 207); self.assertIn("/dav/bob/", x); c, x = self.phone("PROPFIND", "/dav/bob/", Depth="1"); [self.assertIn(f"/dav/bob/{n}/", x) for n in ("calendar", "contacts", "family")]
        self.tasks_too()
        self.assertEqual(self.phone("PUT", "/dav/bob/calendar/a.ics", ics("a", "SUMMARY:Dentist\r\nDTSTART:20260310T090000Z\r\nDTEND:20260310T093000Z\r\n"), Content_Type="text/calendar")[0], 201); self.assertIn(self.phone("PUT", "/dav/ann/calendar/x.ics", ics("x", "DTSTART:20260310T090000Z\r\n"))[0], (403, 404)); self.assertIn(self.phone("GET", "/dav/+family/family/")[0], (403, 404))
        T = lambda s: int(time.mktime(time.strptime(s, "%Y-%m-%d"))); ev = lambda who="bob", a="2026-03-01", b="2026-04-15": sorted(self.page("GET", f"/events?from={T(a)}&to={T(b)}", who=who)[1]["events"], key=lambda e: str(e["start"])); e = ev(); self.assertEqual([(x["title"], x["start"], x["cal"]) for x in e], [("Dentist", 1773133200, "calendar")]); self.assertEqual(ev("ann"), [])
        new = {"cal": "family", "title": "Football; kids, two", "all": False, "zone": "Europe/London", "start": "2026-03-27T18:00", "end": "2026-03-27T19:00", "repeat": "daily", "until": "2026-04-02", "alarm": 30, "place": "Park", "text": "a\nb"}
        self.assertEqual(self.page("POST", "/events", new)[0], 200); e = [x for x in ev("ann") if x["cal"] == "family"]; self.assertEqual(len(e), 7); self.assertEqual([e[1]["start"] - e[0]["start"], e[2]["start"] - e[1]["start"]], [86400, 82800]); self.assertEqual((e[0]["title"], e[0]["alarm"], e[0]["repeat"], e[0]["until"], e[0]["text"]), ("Football; kids, two", 30, "daily", "2026-04-02", "a\nb"))  # summer time began on the 29th
        self.assertEqual(self.page("DELETE", f"/events?cal=family&href={e[3]['href']}&day={e[3]['start']}", who="ann")[0], 200); left = [x["start"] for x in ev() if x["cal"] == "family"]; self.assertEqual(len(left), 6); self.assertNotIn(e[3]["start"], left); x = self.phone("GET", f"/dav/ann/family/{e[0]['href']}", who="ann")[1]; self.assertIn("TZID:Europe/London", x); self.assertIn("EXDATE;TZID=Europe/London:20260330T180000", x)
        self.assertEqual(self.page("PUT", "/events", {**new, "href": e[0]["href"], "etag": '"old"'})[0], 409); now = next(x for x in ev() if x["cal"] == "family"); self.assertEqual(self.page("PUT", "/events", {**new, "href": now["href"], "etag": now["etag"], "all": True, "start": "2026-03-05", "end": "2026-03-06", "repeat": "", "until": "", "alarm": None, "to": "calendar"})[0], 200)
        e = ev(); self.assertEqual([(x["cal"], x["start"], x["all"]) for x in e if x["title"].startswith("Foot")], [("calendar", "2026-03-05", True)]); self.assertFalse([x for x in ev("ann") if x["cal"] == "family"])
        g = lambda: json.loads((self.apps / "calendar/data/glance.json").read_text())["items"]; day = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400 * 3)); self.page("POST", "/events", {**new, "title": "Soon", "start": day + "T10:00", "end": day + "T11:00", "repeat": "", "until": ""}); self.until(lambda: any(x["text"] == "Soon" and x["day"] == day and x["time"] == "10:00" for x in g()))
        card = {"name": "Zoë Ann Smith", "org": "Void", "tel": [{"kind": "cell", "value": "+44 1"}], "email": [{"kind": "work", "value": "z@x.org"}], "note": "", "bday": "1990-03-12"}; self.assertEqual(self.page("POST", "/contacts", card)[0], 200); c = self.page("GET", "/contacts")[1]["contacts"][0]; self.assertEqual((c["name"], c["tel"], c["bday"]), ("Zoë Ann Smith", card["tel"], "1990-03-12")); self.assertIn("Zoë Ann Smith's birthday (36)", [x["title"] for x in ev()])
        self.assertEqual(self.page("PUT", "/contacts", {**card, "book": c["book"], "href": c["href"], "etag": c["etag"], "tel": []})[0], 200); self.assertIn("N:Smith;Zoë Ann", self.phone("GET", f"/dav/bob/contacts/{c['href']}")[1]); two = b"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Al\r\nTEL;TYPE=WORK,VOICE:1\r\nEND:VCARD\r\nBEGIN:VCARD\r\nVERSION:3.0\r\nN:Bo;Li;;;\r\nFN:Li Bo\r\nEND:VCARD\r\n"
        self.assertEqual(self.page("POST", "/import/contacts", two)[1], {"added": 2, "failed": 0}); self.assertEqual(len(self.page("GET", "/contacts")[1]["contacts"]), 3); self.assertEqual(self.page("POST", "/import/calendar", two)[0], 400); more = ics("m1", "SUMMARY:One\r\nDTSTART;VALUE=DATE:20260402\r\nRRULE:FREQ=WEEKLY;BYDAY=TH,FR\r\n") + ics("m2", "SUMMARY:Two\r\nDTSTART;TZID=Nowhere/Odd:20260403T100000\r\n")
        r = self.page("POST", "/import/calendar", more); self.assertEqual(r[1]["added"], 2, r); self.assertEqual([x["repeat"] for x in ev() if x["title"] == "One"][:2], ["custom"] * 2); self.assertIn(b"SUMMARY:One", self.page("GET", "/export/calendar")[1]); k = self.page("POST", "/calendars", {"name": "Work", "color": "#00a888"}); w = next(c for c in self.page("GET", "/state")[1]["calendars"] if c["name"] == "Work"); self.assertEqual(self.page("DELETE", "/calendars/" + w["id"], who="ann")[0], 404); self.assertEqual(self.page("DELETE", "/calendars/" + w["id"])[0], 200); self.assertEqual(self.page("DELETE", "/calendars/family")[0], 409)
        self.assertEqual([self.page(m, p, d)[0] for m, p, d in (("GET", "/export/..", None), ("GET", "/events?from=a&to=b", None), ("DELETE", "/events?cal=calendar&href=../../x", None), ("POST", "/events", {**new, "end": "2026-03-01T10:00"}), ("POST", "/events", {**new, "repeat": "FREQ=SECONDLY"}))], [404, 400, 404, 400, 400])
    def epub(self, p, title="A &amp; B", extra=()):
        with zipfile.ZipFile(p, "w") as z:
            for n, t in (("mimetype", "application/epub+zip"), ("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="O/b.opf"/></rootfiles></container>'),
                ("O/b.opf", f'<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>{title}</dc:title><dc:creator>Jo Writer</dc:creator><meta name="cover" content="c"/></metadata><manifest><item id="c" href="i/c%201.jpg" media-type="image/jpeg"/><item id="a" href="t/a.xhtml" media-type="application/xhtml+xml"/><item id="b" href="t/b.xhtml" media-type="application/xhtml+xml"/><item id="n" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>'),
                ("O/nav.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol><li><a href="t/a.xhtml">One</a><ol><li><a href="t/b.xhtml#x">Two</a></li></ol></li></ol></nav></body></html>'), ("O/t/a.xhtml", "<html><body><p>Héllo</p></body></html>"), ("O/t/b.xhtml", "<html><body><p id='x'>End</p></body></html>"), ("O/i/c 1.jpg", b"JPG"), *extra): z.writestr(n, t)
    def test_books(self):
        B = self.files / "Books"; self.assertFalse(B.exists()); self.up("books"); self.assertTrue(B.is_dir()); e = self.apps / "books/env"; e.write_text(re.sub(r"SHARED_DIR=.*\n", "", e.read_text()) + f'SHARED_DIR="{B}"\n'); (B / "Sub").mkdir(); self.epub(B / "Sub/one.epub")
        with zipfile.ZipFile(B / "Hero 1.cbz", "w") as z: [z.writestr(n, b"P" + n.encode()) for n in ("p10.jpg", "p2.jpg", "p1.png", "__MACOSX/p0.jpg", "x.txt")]
        (B / "Mo - Tale.pdf").write_bytes(b"%PDF-1"); (B / "bad.epub").write_bytes(b"no"); self.epub(B / "locked.epub", extra=[("META-INF/encryption.xml", '<encryption><x Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/></encryption>')]); self.epub(B / "fonts.epub", "Fonts", [("META-INF/encryption.xml", '<encryption><x Algorithm="http://ns.adobe.com/pdf/enc#RC"/></encryption>')]); os.symlink("/etc", B / "out")
        self.req("POST", "/apps/books/restart"); self.until(lambda: self.page("POST", "/look", {})[0] == 200); s = {b["title"]: b for b in self.page("GET", "/shelf")[1]["books"]}; self.assertEqual(sorted(s), ["A & B", "Fonts", "Hero 1", "Tale", "bad"]); self.assertEqual((s["Tale"]["by"], s["Fonts"]["bad"], s["bad"]["bad"]), ("Mo", "", "This file is damaged")); al = self.page("GET", "/shelf")[1]["books"]; self.assertEqual(len(al), 6); self.assertEqual(len([b for b in al if "DRM" in b["bad"]]), 1)
        k = next(b["id"] for b in al if b["title"] == "A & B" and not b["bad"]); b = self.page("GET", "/book/" + k)[1]; self.assertEqual([c["path"] for c in b["chapters"]], ["O/t/a.xhtml", "O/t/b.xhtml"]); self.assertEqual([(c["text"], c["chapter"], c["mark"], c["deep"]) for c in b["contents"]], [("One", 0, "", 0), ("Two", 1, "x", 1)]); self.assertIn("Héllo", self.page("GET", f"/chapter/{k}/0")[1]["text"]); self.assertEqual(self.page("GET", "/cover/" + k)[1], b"JPG"); self.assertEqual(self.page("GET", f"/picture/{k}/O%2Fb.opf")[0], 404)
        c = s["Hero 1"]["id"]; self.assertEqual(self.page("GET", "/book/" + c)[1]["pages"], ["p1.png", "p2.jpg", "p10.jpg"]); self.assertEqual(self.page("PUT", "/place/" + k, {"chapter": 1, "at": .5, "part": .75})[0], 200); self.assertEqual(self.page("GET", "/book/" + k)[1]["place"]["chapter"], 1); self.assertIsNone(self.page("GET", "/book/" + k, who="ann")[1]["place"]); self.assertEqual(self.page("PUT", "/place/" + k, {"chapter": 1, "at": 2, "part": .75})[0], 400)
        import xml.etree.ElementTree as X; N = "{http://www.w3.org/2005/Atom}"; self.assertEqual(self.phone("GET", "/opds", who="")[0], 401); self.assertIn("Basic", self.head["WWW-Authenticate"]); self.assertEqual(self.phone("GET", "/opds")[0], 200); x = X.fromstring(self.phone("GET", "/opds/all")[1]); self.assertEqual([t.find(N + "title").text for t in x.iter(N + "entry")], ["A & B", "Fonts", "Hero 1", "Tale"])
        get = next(l.get("href") for l in x.iter(N + "link") if "acquisition" in l.get("rel") and "Hero" in l.get("href")); self.assertEqual(self.phone("HEAD", get)[1], ""); self.assertTrue(self.phone("GET", get)[1].startswith("PK")); self.assertEqual(len(list(X.fromstring(self.phone("GET", "/opds/search?q=jo+writer")[1]).iter(N + "entry"))), 2); self.assertEqual(self.phone("GET", "/opds/get/../../x")[0], 404); self.assertEqual(self.phone("GET", "/opds/reading")[1].count("<entry>"), 1)

class Safer(Files):
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None
    def J(self, m, p, who="bob", **d): return self.req(m, p, json.dumps(d).encode(), self.t.get(who, who))
    def test_authenticator_codes(self):
        import accounts, base64
        s = base64.b32encode(b"12345678901234567890").decode(); self.assertEqual([accounts.six(s, t // 30) for t in (59, 1111111109, 1234567890, 20000000000)], ["287082", "081804", "005924", "353130"])  # the examples of RFC 6238
    def test_two_steps(self):
        import accounts
        log = lambda **d: self.J("POST", "/login", "", name="bob", password="password-bob", **d); self.t["b2"] = log()[1]["token"]
        s = self.J("POST", "/me/two/start")[1]["secret"]; now = lambda n=0: accounts.six(s, int(time.time()) // 30 + n)
        self.assertEqual(self.J("POST", "/me/two", on=True, code=now(), password="nope")[0], 403); self.assertEqual(self.J("POST", "/me/two", on=True, code="000", password="password-bob")[0], 403); self.assertFalse(self.J("GET", "/me/security")[1]["two"])
        c, r = self.J("POST", "/me/two", on=True, code=now(-1), password="password-bob"); self.assertEqual((c, len(r["spare"])), (200, 8)); self.assertEqual(self.J("GET", "/me/security", "b2")[0], 401); self.assertEqual(self.J("GET", "/me/security")[0], 200)
        self.assertEqual(log()[1], {"code": True}); used = now(); self.assertIn("token", log(code=used)[1]); self.assertEqual(log(code=used)[0], 403)  # each code once
        self.assertIn("token", log(code=r["spare"][0].upper().replace("-", " "))[1]); self.assertEqual(log(code=r["spare"][0])[0], 403); self.assertEqual(self.J("GET", "/me/security")[1]["spare"], 7)
        raw = (self.data / "private/accounts.json").read_text(); self.assertNotIn(r["spare"][1].replace("-", ""), raw)
        for _ in range(6): log(); last = log(code="123456")
        self.assertEqual(last[0], 429); self.s.cloud.accounts.fails.clear()  # the right password doesn't give more tries
        self.assertEqual(self.J("DELETE", "/people/bob/two")[0], 403); self.assertEqual(self.req("DELETE", "/people/bob/two")[0], 200); self.assertIn("token", log()[1])
    def test_devices(self):
        r = urllib.request.Request(self.url + "/login", json.dumps({"name": "bob", "password": "password-bob"}).encode(), {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Safari/604.1"}); self.t["phone"] = json.loads(urllib.request.urlopen(r).read())["token"]
        d = self.J("GET", "/me/security")[1]["devices"]; phone = next(x for x in d if x["device"] == "Safari on iPhone"); self.assertTrue(d[0]["this"]); self.assertEqual(self.J("DELETE", "/me/devices/" + phone["id"], "cat")[0], 404)
        self.assertEqual(self.J("DELETE", "/me/devices/" + phone["id"])[0], 200); self.assertEqual(self.J("GET", "/me/security", "phone")[0], 401); self.assertEqual(self.J("DELETE", "/me/devices/others")[0], 200); self.assertEqual(len(self.J("GET", "/me/security")[1]["devices"]), 1)
    def key(self, who="bob"): c, r = self.J("POST", "/me/keys", who, label="Phone", password="password-" + ("a" if who == "ann" else who)); self.assertEqual(c, 200, r); return r["password"]
    def dav(self, m, p, body=None, auth=None, **h):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=10); c.request(m, "/dav/" + p, body, {**({"Authorization": "Basic " + base64.b64encode(auth.encode()).decode()} if auth else {}), **{k.replace("_", "-"): v for k, v in h.items()}}, encode_chunked="Transfer_Encoding" in h); r = c.getresponse(); out = r.read().decode(errors="replace"); self.head = r.headers; c.close(); return r.status, out
    def test_app_passwords(self):
        self.assertEqual(self.J("POST", "/me/keys", label="x", password="no")[0], 403); k = self.key(); a = "bob:" + k
        self.assertEqual(self.dav("PROPFIND", "", Depth="0")[0], 401); self.assertIn("Basic", self.head["WWW-Authenticate"]); self.assertEqual(self.dav("PROPFIND", "", auth="bob:password-bob", Depth="0")[0], 401); self.assertEqual(self.dav("PROPFIND", "", auth="cat:" + k, Depth="0")[0], 401); self.assertEqual(self.dav("PROPFIND", "", auth=a, Depth="0")[0], 207)
        r = urllib.request.Request(self.url + "/files?path=mine", headers={"Authorization": "Basic " + base64.b64encode(a.encode()).decode()})
        with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(r)
        self.assertEqual(e.exception.code, 401); self.assertNotIn(k.replace("-", ""), (self.data / "private/accounts.json").read_text()); i = self.J("GET", "/me/security")[1]["keys"][0]; self.assertTrue(i["used"]); self.assertEqual(self.J("DELETE", "/me/keys/" + i["id"], "cat")[0], 404)
        self.J("POST", "/me/password", old="password-bob", new="another-one-1"); self.assertEqual(self.dav("PROPFIND", "", auth=a, Depth="0")[0], 401)
    def test_files_over_webdav(self):
        a = "bob:" + self.key(); go = lambda m, p, body=None, **h: self.dav(m, p, body, a, **h); host = f"http://127.0.0.1:{self.s.server_port}/dav/"; home = self.data / "homes/bob"
        self.assertEqual(go("OPTIONS", "")[0], 200); self.assertIn("2", self.head["DAV"]); t = go("PROPFIND", "", Depth="1")[1]; self.assertIn("/dav/mine/", t); self.assertIn("/dav/shared/", t); self.assertEqual(go("PROPFIND", "mine", Depth="infinity")[0], 403)
        self.assertEqual(go("MKCOL", "mine/Photos")[0], 201); self.assertEqual(go("MKCOL", "mine/Photos")[0], 405); self.assertEqual(go("MKCOL", "mine/no/deep")[0], 409); self.assertEqual(go("PUT", "mine/Photos/a%20%26b.jpg", b"one", X_OC_Mtime="1700000000")[0], 201); f = home / "Photos/a &b.jpg"; self.assertEqual((f.read_bytes(), int(f.stat().st_mtime)), (b"one", 1700000000))
        t = go("PROPFIND", "mine/Photos", Depth="1")[1]; import xml.etree.ElementTree as X; self.assertEqual([x.text for x in X.fromstring(t).iter("{DAV:}displayname")], ["Photos", "a &b.jpg"]); self.assertEqual(go("GET", "mine/Photos/a%20%26b.jpg"), (200, "one")); self.assertEqual(go("GET", "mine/Photos/a%20%26b.jpg", Range="bytes=1-")[1], "ne"); self.assertEqual(go("HEAD", "mine/Photos/a%20%26b.jpg")[1], "")
        self.assertEqual(go("PUT", "mine/chunk.bin", iter([b"x" * 70000, b"y" * 5]), Transfer_Encoding="chunked")[0], 201); self.assertEqual((home / "chunk.bin").stat().st_size, 70005); self.assertEqual(go("PUT", "mine/chunk.bin", b"new", If_None_Match="*")[0], 412); self.assertEqual(go("PUT", "mine/chunk.bin", b"new")[0], 204); self.assertEqual(self.req("GET", "/files/trash", token=self.t["bob"])[1]["entries"][0]["name"], "chunk.bin")
        self.assertEqual(go("MOVE", "mine/chunk.bin", Destination=host + "mine/Photos/c.bin")[0], 201); self.assertEqual(go("COPY", "mine/Photos", Destination=host + "shared/P")[0], 201); self.assertEqual((self.files / "P/c.bin").read_bytes(), b"new"); self.assertTrue((home / "Photos/c.bin").exists())
        self.assertEqual(go("MOVE", "mine/Photos/c.bin", Destination=host + "shared/P/c.bin", Overwrite="F")[0], 412); self.assertEqual(go("MOVE", "mine/Photos/c.bin", Destination=host + "shared/P/c.bin")[0], 204); self.assertEqual(go("MOVE", "mine/Photos", Destination=host + "mine/Photos/in")[0], 403); self.assertEqual(go("MOVE", "mine/Photos", Destination="http://other.example/dav/mine/x")[0], 502)
        for bad in ("mine/../../private/accounts.json", "mine/%2e%2e/%2e%2e/private/accounts.json", "homes/ann", "mine/.voidcloud-bin", "shared/%2e%2e/homes/ann"): self.assertIn(go("GET", bad)[0], (400, 404), bad); self.assertIn(go("PUT", bad, b"x")[0], (400, 403, 404, 409), bad)
        for bad in ("mine", "shared", ""): self.assertEqual(go("DELETE", bad)[0], 403); self.assertEqual(go("MOVE", bad, Destination=host + "mine/x")[0], 403)
        self.assertEqual(go("LOCK", "mine/n.txt", b"<x/>")[0], 201); k = self.head["Lock-Token"]; self.assertEqual(go("PUT", "mine/n.txt", b"hi", If=f"({k})")[0], 204); self.assertEqual(go("UNLOCK", "mine/n.txt", Lock_Token=k)[0], 204); self.assertEqual(go("DELETE", "mine/n.txt")[0], 204); self.assertFalse((home / "n.txt").exists()); self.assertEqual(go("GET", "mine/n.txt")[0], 404)
        os.symlink("/etc", home / "out"); self.assertIn(go("GET", "mine/out/hosts")[0], (400, 404)); self.assertNotIn("out", go("PROPFIND", "mine", Depth="1")[1]); self.s.outside = True; self.assertEqual(go("PROPFIND", "", Depth="0")[0], 404)
    def test_netbird_tells_the_truth(self):
        self.J("POST", "/extras/netbird/on", "ann"); seen = lambda: self.J("GET", "/mesh/netbird", "ann")[1]; peer = lambda k, v: f"INFO [peer: {k}] client/internal/peer/handshaker.go:164: received offer, running version {v}, remote\n"
        self.box.unit_log = lambda u, n=100: b"Starting\n"; self.assertEqual(seen()["state"], "starting"); bad = "WARN [peer: AA/B+c=] client/internal/peer/conn.go:918: WireGuard handshake timeout detected\n"
        self.box.unit_log = lambda u, n=100: (peer("AA/B+c=", "0.83.2+e1") + bad + bad + peer("CC=", "0.86.0") + "INFO [peer: CC=] x: connection succeeded with offer\n").encode(); self.assertEqual((seen()["state"], seen()["refused"]), ("running", ["0.83.2"]))
        for host in ("100.64.103.73", "100.200.1.1"): urllib.request.urlopen(urllib.request.Request(self.url + "/modules", headers={"Authorization": "Bearer " + self.t["bob"], "Host": host})).close()
        self.assertEqual(seen()["address"], "100.64.103.73")
    def test_the_clock_after_a_power_cut(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "clock"; real = helper.Path; ok = "A,B,3,1.0,0,0,0,0,0,0,0,0,0,Normal\n"
            with mock.patch.object(helper, "Path", lambda *a: f if a == ("/usr/lib/clock-epoch",) else real(*a)):
                with mock.patch.object(helper, "run", lambda *a, **k: ok.replace("Normal", "Not synchronised")): helper.keep_time(); self.assertFalse(f.exists())
                with mock.patch.object(helper, "run", lambda *a, **k: ok): helper.keep_time(); self.assertTrue(f.exists()); os.utime(f, (1, 1)); helper.keep_time(); self.assertGreater(f.stat().st_mtime, 1e9)

class Proper(Library):
    """The bigger ready-made apps."""
    def test_official(self):
        """What comes from outside is only used if it is exactly what we know. New versions take along what people added."""
        import shutil
        def pack(at, *files):
            with tarfile.open(at, "w:gz") as z:
                for n, b, *m in files: i = tarfile.TarInfo(n); i.size = len(b); i.mode = 0o755 if m else 0o644; z.addfile(i, io.BytesIO(b))
            return at.stat().st_size, hashlib.sha256(at.read_bytes()).hexdigest()
        code = """import os,sys,json;sys.path.insert(0,sys.argv[1]);os.environ["DATA_DIR"]=sys.argv[2];sys.dont_write_bytecode=True
import official,kit;from pathlib import Path
src,size,sum_,inside,ver=sys.argv[3],int(sys.argv[4]),sys.argv[5],sys.argv[6],sys.argv[7]
official.fetch=lambda url,timeout:open(src,"rb")
o=official.Official("T",ver,"http://x/",size,None,sum=sum_,inside=inside,only=r"^(?!secret)",carry=("plugins",))
try: o.get(); r=""
except (kit.Stop,OSError) as e: r=str(e)
d=Path(sys.argv[2]);print(json.dumps([r,sorted(str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()),oct((o.at/"run").stat().st_mode&0o777) if (o.at/"run").exists() else ""]))"""
        with tempfile.TemporaryDirectory() as t:
            t = Path(t); d = t / "data"; d.mkdir(); src = t / "a.tgz"; kit = str(P / "apps/kit"); go = lambda size, s="", i="", v="1": json.loads(subprocess.run([sys.executable, "-c", code, kit, str(d), str(src), str(size), s, i, v], capture_output=True, text=True, check=True).stdout)
            size, s = pack(src, ("app-1/run", b"x", 1), ("app-1/secret", b"y"), ("app-1/plugins/own/a.php", b"z")); self.assertEqual(go(size, s), ["", ["program-1/plugins/own/a.php", "program-1/run"], "0o755"])
            (d / "program-1/plugins/mine").mkdir(); (d / "program-1/plugins/mine/b.php").write_text("b"); self.assertIn("not the file it should be", go(size, "0" * 64, v="2")[0]); self.assertIn("not the program", go(size, i="0" * 64, v="2")[0])
            self.assertEqual(go(size, s, v="2")[1], ["program-2/plugins/mine/b.php", "program-2/plugins/own/a.php", "program-2/run"])
            size, s = pack(src, ("app-1/run", b"x"), ("app-1/../../evil", b"y")); r = go(size, s, v="3"); self.assertIn("something odd", r[0]); self.assertFalse((t / "evil").exists()); self.assertTrue(all(f.startswith("program-2/") for f in r[1]))
    def test_official_pages(self):
        """Until the program is there, its page says how far it is. Nobody gets past the login."""
        self.install_quiet("ntfy"); c, s = self.app("GET", "/state"); self.assertEqual((c, s["size"] in (32304253, 31894389, 33371512)), (200, True)); self.assertIn(s["doing"], ("get", "unpack")); self.assertEqual(self.app("GET", "/state", login=False)[0], 401); self.assertIn(b"getting(", self.app("GET", "/kit/app.js")[1])
        from http.server import BaseHTTPRequestHandler
        got = []
        class H(BaseHTTPRequestHandler):
            def do_POST(h): got.append((h.path, h.rfile.read(int(h.headers["Content-Length"])))); h.send_response(200); h.end_headers()
            def log_message(h, *a): pass
        self.req("POST", "/apps/ntfy/stop", b"{}"); port = self.req("GET", "/apps/ntfy")[1]["port"] or int(self.base.rsplit(":", 1)[1]); srv = self.until(lambda: self.bind(port + 10000, H)); threading.Thread(target=srv.serve_forever, daemon=True).start()
        r = self.js("POST", "/care/push", {"app": True})[1]; self.assertRegex(r["push"], r"^app:voidcloud-[0-9a-f]{12}$"); self.assertEqual((r["ntfy"]["name"], r["ntfy"]["port"]), ("ntfy", port)); self.assertEqual(self.js("POST", "/care/push", {"test": True})[0], 200); self.assertEqual(got[0][0], "/" + r["push"][4:]); srv.shutdown(); srv.server_close()
        self.assertEqual(self.js("POST", "/care/push", {"test": True})[0], 502); self.req("DELETE", "/apps/ntfy"); self.assertIsNone(self.req("GET", "/care")[1]["ntfy"]); self.assertEqual(self.js("POST", "/care/push", {"app": True})[0], 409); self.js("POST", "/care/push", {"on": False})
    def bind(self, port, H):
        from http.server import ThreadingHTTPServer
        try: return ThreadingHTTPServer(("127.0.0.1", port), H)
        except OSError: return None
    def install_quiet(self, i):
        c, a = self.js("POST", f"/library/{i}/install", {}); self.assertEqual(c, 200, a); self.base = f"http://127.0.0.1:{a['port']}"; self.visit(i, "/kit/style.css"); self.until(lambda: self.quiet("/state"))
    def test_tasks(self):
        self.install("household"); C = lambda **k: self.app("POST", "/cards", {"title": "Paint", **k})[0]; self.assertEqual([C(), C(title="Fix", column=1, due="2027-01-05", steps=[["one", True]]), C(title="Buy")], [200] * 3)
        for bad in ({"due": "soon"}, {"title": " "}, {"color": "url(x)"}, {"steps": [["", True]]}, {"steps": [["a", 1]]}, {"column": 9}, {"column": True}): self.assertEqual(C(**bad), 400, bad)
        b = lambda: self.app("GET", "/board")[1]; a, f, y = (x["id"] for x in b()["cards"]); self.assertEqual(self.app("POST", f"/cards/{y}/move", {"column": 0, "before": a})[0], 200); self.assertEqual([x["title"] for x in b()["cards"]], ["Buy", "Paint", "Fix"]); self.assertEqual(self.app("PUT", "/cards/" + a, {"who": "Al"})[1]["title"], "Paint")
        self.assertEqual(self.app("PUT", "/columns", {"columns": [["Only", 0]]})[0], 409); self.assertEqual(self.app("PUT", "/columns", {"columns": [["Now", 1], ["Later", 0], ["New", None]]})[0], 200); self.assertEqual({x["title"]: x["column"] for x in b()["cards"]}, {"Buy": 1, "Paint": 1, "Fix": 0}); self.assertEqual(self.app("DELETE", "/cards/" + a)[0], 200); self.assertEqual(self.app("DELETE", "/cards/" + a)[0], 404)
    def test_today(self):
        import datetime
        D = lambda n: (datetime.date(2027, 2, 28) + datetime.timedelta(n)).isoformat(); T = lambda **h: self.req("GET", "/overview/today?day=" + D(0), **h)[1]["items"]
        self.install("household"); C = lambda t, **k: self.app("POST", "/cards", {"title": t, **k}); C("Late", due=D(-3)); C("Now", due=D(0)); C("Later", due=D(5)); C("Finished", due=D(0), column=2); C("Undated")
        E = lambda t, day, rep="", at="": self.assertEqual(self.app("POST", "/events", {"text": t, "day": day, "repeat": rep, "time": at})[0], 200)
        E("Rent", "2026-12-31", "month"); E("Gym", D(-6), "week", "18:30"); E("Birthday", "2020-02-28", "year", "09:00"); E("No", "2020-03-28", "year"); E("Starts later", D(7), "week")
        i = self.app("POST", "/lists", {"name": "Shop"})[1]["id"]; self.app("POST", f"/lists/{i}/items", {"text": "Milk"}); self.assertEqual([(x["text"], x["when"], x["time"]) for x in T()], [("Shop: 1 to go", "now", ""), ("Late", "late", ""), ("Rent", "today", ""), ("Now", "today", ""), ("Birthday", "today", "09:00"), ("Gym", "tomorrow", "18:30")])
        self.req("POST", "/apps/household/sleep", b'{"now":true}'); self.assertEqual(T()[0]["app"], "household"); self.assertEqual(self.req("GET", "/apps/household")[1]["state"], "asleep"); self.req("POST", "/apps/household/stop"); self.assertNotIn("household", [x["app"] for x in T()])
        self.req("POST", "/apps/household/start"); f = self.apps / "household/data/glance.json"; self.until(lambda: self.quiet("/lists")); secret = Path(self.tmp.name) / "secret"; secret.write_text('{"items":[{"text":"secret"}]}'); f.unlink(); f.symlink_to(secret); self.assertNotIn("secret", json.dumps(T())); f.unlink(); os.mkfifo(f); T(); f.unlink()
        for junk in ("[" * 9000, "[]", '{"items":5}', '{"items":[1,{"text":3},{"text":"x","day":7},{"text":"y","day":"2027-02-28","repeat":[]}]}', '{"items":[{"text":"' + "x" * 400_000 + '"}]}'): f.write_text(junk); self.assertLess(len(T()), 5)
        self.assertEqual(self.req("GET", "/overview/today?day=nope")[0], 200)
    def test_today_keeps_passwords(self):
        self.install("household"); self.js("POST", "/apps/household/access", {"who": "admins"}); d = self.apps / "household/data/glance.json"; self.until(d.exists); d.write_text('{"items":[{"text":"Private"}]}'); self.assertIn("Private", json.dumps(self.req("GET", "/overview/today")[1])); self.req("POST", "/setup", json.dumps({"name": "boss", "password": "long-enough-1"}).encode()); self.req("POST", "/people", json.dumps({"name": "kid", "password": "long-enough-2"}).encode()); t = self.req("POST", "/login", json.dumps({"name": "kid", "password": "long-enough-2"}).encode(), token="")[1]["token"]; c, r = self.req("GET", "/overview/today", token=t); self.assertEqual((c, r["items"]), (200, []))
    def test_damaged_file(self):
        self.install("household"); self.app("POST", "/lists", {"name": "One"}); self.app("POST", "/lists", {"name": "Two"}); f = self.apps / "household/data/lists.json"; again = lambda: (self.req("POST", "/apps/household/restart"), time.sleep(.3), self.until(lambda: self.quiet("/lists")))
        again(); self.assertEqual(len(self.app("GET", "/lists")[1]["lists"]), 2)
        for bad in (b"", b"\0" * 50, b'[{"id": "a'): f.write_bytes(bad); again(); self.assertEqual([x["name"] for x in self.app("GET", "/lists")[1]["lists"]], ["One", "Two"]); self.assertTrue(f.with_suffix(".damaged").exists())
    FAKE = """#!/usr/bin/env python3
import sys, os, time
say = lambda t: print("[12:00:00] " + t, flush=True)
print("\\x1b[31;1m[12:00:00] Something odd\\x1b[0m", flush=True); say("Startup complete, took 1ms!")
for l in sys.stdin:
    l = l.strip(); say(f'Executing console command: "{l}"')
    if l == "stop": say("Shutdown successful!"); break
    if l == "crash": os._exit(3)
    if l.startswith("say come "): say(f"Player {l[9:]} has joined the game")
    if l.startswith("kick "): say(f"Player {l[5:]} has left the game")
"""
    def test_minecraft(self):
        import hashlib
        lib = P / "apps/minecraft"; d = self.apps / "minecraft/data"; self.install("minecraft"); A = self.app; s = lambda: A("GET", "/state")[1]; A("POST", "/power", {"on": False}); self.until(lambda: s()["state"] == "off")
        import tarfile as T
        names = T.open(lib / "cuberite.tar.gz").getnames(); self.assertIn("LICENSE", names); self.assertFalse([n for n in names if n.startswith(("/", "world", "..")) or "webadmin" in n])
        (d / "server").mkdir(exist_ok=True); (d / "server/Cuberite").write_text(self.FAKE); (d / "server/Cuberite").chmod(0o755); (d / "server/.voidcloud").write_text(hashlib.sha256((lib / "cuberite.tar.gz").read_bytes()).hexdigest()); (d / "server/settings.ini").write_text("; mine\n[Server]\nPorts=1\nMine=yes\n\n[Worlds]\nDefaultWorld=x\nWorld=world_nether\nWorld=own\n")
        A("POST", "/power", {"on": True}); self.until(lambda: s()["state"] == "on"); ini = (d / "server/settings.ini").read_text()
        for x in ("Ports=25565", "Mine=yes", "World=own", "DefaultWorld=world", "Authenticate=1", "; mine"): self.assertIn(x, ini)
        self.assertNotIn("world_nether", ini); self.assertEqual(ini.count("Ports="), 1); self.assertIn("Enabled=0", (d / "server/webadmin.ini").read_text()); self.assertIn(["12:00:00", "Warning", "Something odd"], A("GET", "/messages")[1]["lines"])
        A("POST", "/do/say", {"text": "come Alex"}); self.until(lambda: [p["name"] for p in s()["players"]] == ["Alex"]); self.until(lambda: "Alex" in (d / "glance.json").read_text()); A("POST", "/do/kick", {"name": "Alex"}); self.until(lambda: not s()["players"])
        for p, b in (("/do/kick", {"name": "a b"}), ("/do/op", {"name": "a\nstop"}), ("/do/say", {"text": "a\nstop"}), ("/command", {"text": "x\ny"}), ("/command", {"text": "/stop"})): self.assertEqual(A("POST", p, b)[0], 400, b)
        for b in ({"mode": 9}, {"players": True}, {"players": 99}, {"name": " "}): self.assertEqual(A("PUT", "/options", b)[0], 400, b)
        self.assertEqual(A("PUT", "/options", {"invited": True})[1], {"restarted": False}); self.assertEqual(A("PUT", "/options", {"more": True, "name": "Ours"})[1], {"restarted": True}); self.until(lambda: s()["state"] == "on"); ini = (d / "server/settings.ini").read_text(); self.assertIn("World=world_nether\nWorld=world_the_end", ini); self.assertIn("Description=Ours", ini)
        A("POST", "/do/allow", {"name": "Alex"}); A("POST", "/do/allow", {"name": "alex"}); self.assertEqual(s()["allowed"], ["alex"]); w = d / "server/world/region"; w.mkdir(); (w / "r.mca").write_bytes(b"old"); self.assertEqual(A("POST", "/copies", {})[0], 200); (w / "r.mca").write_bytes(b"new"); c = s()["copies"][0]["name"]; self.until(lambda: s()["state"] == "on")
        self.assertEqual(A("POST", f"/copies/{urllib.parse.quote(c)}/back", {})[0], 200); self.assertEqual((w / "r.mca").read_bytes(), b"old"); self.assertEqual(len(s()["copies"]), 2); self.assertEqual(A("GET", "/copies/..%2f..%2fminecraft.json")[0], 404)
        self.assertEqual(A("POST", "/new", {"seed": "hi"})[0], 200); self.assertFalse(w.exists()); self.assertIn("Seed=", (d / "server/world/world.ini").read_text()); self.until(lambda: s()["state"] == "on"); A("POST", "/command", {"text": "crash"}); self.until(lambda: s()["state"] != "on"); self.until(lambda: s()["state"] == "on")
        self.assertEqual(self.js("POST", "/library/minecraft/install", {"new": True})[0], 409)
    def quick_ports(self):
        """The module, a router that keeps a list, and a function that lets time pass."""
        m = self.mod["ports"]; m.LOOK, m.over = 0, True; there = {}
        class R:
            ip, fail = "81.2.69.142", ""
            def address(s):
                if s.fail: raise OSError(s.fail)
                return s.ip
            def leads_to(s, p, k): return there.get((p, k), "")
            def open(s, p, me, what, k): there[p, k] = me
            def close(s, p, k): there.pop((p, k))
        r = R(); self.box.router = lambda: r; look = lambda: (setattr(m, "next", 0), m.look()); return m, r, there, look
    def test_minecraft_from_outside(self):
        """The router is asked by itself, only with real accounts, and never against another device."""
        m, r, there, look = self.quick_ports(); look(); self.assertEqual((there, self.box.done), ({}, [])); self.install("minecraft"); A = self.app; around = lambda: A("GET", "/state")[1]["around"]; f = self.apps / "minecraft/data/ports.json"; self.until(f.exists); G = (25565, "TCP"); me = "192.168.1.213"
        r.fail = "no UPnP"; look(); a = around(); self.assertEqual((a["home"], a["outside"], a["error"]), (True, False, "no UPnP")); r.fail = ""; there[G] = "192.168.1.9"; look(); self.assertIn("192.168.1.9", around()["error"]); self.assertEqual(there[G], "192.168.1.9"); there.clear()
        r.ip = "100.64.3.2"; look(); self.assertEqual((around()["shared"], around()["outside"], there), (True, False, {})); r.ip = "81.2.69.142"; look(); a = around(); self.assertEqual((a["outside"], a["error"], a["address"]), (True, "", r.ip)); there.clear(); look(); self.assertEqual(there, {G: me})  # the router forgot, and is told again
        A("PUT", "/options", {"real": False}); look(); self.assertEqual((there, around()["outside"], around()["home"]), ({}, False, True)); A("PUT", "/options", {"real": True}); look(); self.assertTrue(there)
        P = lambda on: self.js("POST", "/apps/minecraft/ports", {"key": "25565/tcp", "outside": on})[0]; self.assertEqual(P(False), 200); look(); self.assertEqual((there, around()["allowed"]), ({}, False)); P(True); look(); self.assertTrue(there); self.assertEqual(P("yes"), 400)
        r.fail = "gone"; A("PUT", "/options", {"outside": False}); look(); self.assertFalse(json.loads(m.file.read_text())["open"][0]["out"]); self.assertTrue(there); r.fail = ""; look(); self.assertFalse(there)  # it still closes when the router is back
        A("PUT", "/options", {"outside": True}); look(); self.assertTrue(there); secret = Path(self.tmp.name) / "s"; secret.write_text(f.read_text()); f.unlink(); f.symlink_to(secret); look(); self.assertFalse(there); f.unlink(); f.write_text(secret.read_text()); look(); self.assertTrue(there)
        self.req("DELETE", "/apps/minecraft"); look(); self.assertEqual((there, m.open), ({}, {}))
    def test_the_panel_from_outside(self):
        """Encrypted, off at first, and never with the box's own key."""
        import ssl
        m, r, there, look = self.quick_ports(); m.BIND = 0; ctx = ssl.create_default_context(); ctx.check_hostname = False; G = (8443, "TCP")
        def far(way, path, body=None, token=""):
            try:
                with urllib.request.urlopen(urllib.request.Request(f"https://127.0.0.1:{m.door.server_port}{path}", body, {"Authorization": "Bearer " + token}, method=way), timeout=10, context=ctx) as x: return x.status, x.read()
            except urllib.error.HTTPError as e: return e.code, e.read()
        self.assertFalse(self.req("GET", "/panel")[1]["on"]); self.assertEqual(self.js("POST", "/panel", {"on": True})[0], 409); look(); self.assertIsNone(m.door)  # nobody has an account yet
        self.s.cloud.accounts.add("ann", "long-pass-1", True); self.s.cloud.accounts.add("bob", "long-pass-2", False); self.assertEqual(self.js("POST", "/panel", {"on": 1})[0], 400); c, p = self.js("POST", "/panel", {"on": True}); self.assertEqual((c, p["url"], p["error"]), (200, "https://81.2.69.142:8443", "")); self.assertEqual(there, {G: "192.168.1.213"}); self.assertIn("ports", self.box.done); self.assertTrue(json.loads(m.file.read_text())["panel"])
        pem = self.data / "private/door.pem"; self.assertEqual(pem.stat().st_mode & 0o777, 0o600); self.assertEqual(sorted(x.name for x in pem.parent.glob("door*")), ["door.pem"]); self.assertEqual(len(p["mark"]), 95)
        with self.assertRaises(urllib.error.URLError): urllib.request.urlopen(f"https://127.0.0.1:{m.door.server_port}/", timeout=5)  # a browser has to be told to trust it
        ctx.verify_mode = ssl.CERT_NONE; self.assertEqual(far("GET", "/")[0], 200); self.assertEqual(far("GET", "/modules")[0], 401); self.assertEqual(far("GET", "/modules", token=TOKEN)[0], 401); self.assertEqual(self.req("GET", "/modules")[0], 200); self.assertEqual(far("GET", "/tv/x/y")[0], 404)
        self.assertEqual(far("POST", "/login", b'{"name":"ann","password":"no"}')[0], 403); c, raw = far("POST", "/login", b'{"name":"ann","password":"long-pass-1"}'); self.assertEqual(c, 200); ann = json.loads(raw)["token"]; self.assertEqual(far("GET", "/modules", token=ann)[0], 200); self.assertTrue("from outside" in str(self.req("GET", "/care/diary?n=9")[1]))
        bob = self.s.cloud.accounts.open("bob"); self.assertEqual(far("POST", "/panel", b'{"on":false}', bob)[0], 403); (self.files / "big.bin").write_bytes(big := os.urandom(3_000_000)); key = json.loads(far("POST", "/files/link?path=shared/big.bin", b"{}", ann)[1])["url"]; self.assertEqual(far("GET", key)[1], big)
        import socket
        lines = [socket.create_connection(("127.0.0.1", m.door.server_port)) for _ in range(20)]; self.until(lambda: m.door.here["127.0.0.1"] == m.door.EACH); self.assertEqual(self.req("GET", "/health")[0], 200); [x.close() for x in lines]; self.until(lambda: not m.door.here); self.assertEqual(far("GET", "/health")[0], 200)  # a crowd stays out, and the page at home still works
        a = self.s.cloud.accounts
        for i in range(core.accounts.MOST_FAR if hasattr(core, "accounts") else 40): a.far.append(time.time())
        with self.assertRaises(core.Refused) as e: a.login("ann", "long-pass-1", "9.9.9.9")
        self.assertEqual(e.exception.code, 429); self.assertTrue(a.login("ann", "long-pass-1", "192.168.1.5"))
        self.assertEqual(json.loads(far("POST", "/panel", b'{"on":false}', ann)[1])["on"], False); self.until(lambda: m.door is None); look(); self.assertEqual((there, m.open), ({}, {})); self.assertFalse(json.loads(m.file.read_text())["panel"])
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(helper, DATA=Path(d), ETC=Path(d) / "etc"), mock.patch.object(helper, "firewall", lambda *a: None):
            (Path(d) / "private").mkdir(); got = lambda x: ((Path(d) / "private/ports.json").write_text(json.dumps(x)), helper.ports(), [p["port"] for p in json.loads((Path(d) / "etc/ports.json").read_text())])[2]
            self.assertEqual(got({"open": [], "panel": True}), [8443]); self.assertEqual(got({"open": [{"port": 8443, "kind": "tcp", "out": True}], "panel": "yes"}), [])
    def test_where_the_way_in_stops(self):
        m, r, there, look = self.quick_ports(); m.BIND = 0; r.open = lambda p, me, what, k, inside=0, lease=0: there.__setitem__((p, k), me); self.s.cloud.accounts.add("ann", "long-pass-1", True); T = lambda k="8443/tcp": self.js("POST", "/ports/test", {"key": k}); self.assertEqual(T()[0], 409); self.js("POST", "/panel", {"on": True}); self.assertTrue(T()[1]["works"]); self.assertEqual(T([])[0], 409)
        self.box.outside = lambda p: False
        for got, word in (({"came": 0}, "by hand"), ({"came": 2}, "firewall"), ({"came": 2, "answered": 2}, "on the way back"), ({"came": 1, "refused": 1}, "nothing answers")): self.box.knock = lambda p, f: {"reachable": False, **got}; x = T()[1]; self.assertFalse(x["works"]); self.assertIn(word, x["text"])
        self.assertEqual((m.how, there), ((8443, 0), {(8443, "TCP"): "192.168.1.213"})); tried = []; self.box.outside = lambda p: tried.append(p) or p == 48443; self.box.knock = lambda p, f: {"reachable": False, "came": 0}
        x = T()[1]; self.assertTrue(x["works"]); self.assertEqual(tried, [8443, 28443, 48443]); self.assertEqual(there, {(48443, "TCP"): "192.168.1.213"}); self.assertEqual(self.req("GET", "/panel")[1]["url"], "https://81.2.69.142:48443"); self.assertEqual(json.loads((self.data / "private/panel.json").read_text())["how"], [48443, 3600])
        look(); self.assertEqual(list(there), [(48443, "TCP")])
        def packet(sport, dport, flags, src="9.9.9.9"): return b"\0" * 12 + b"\x08\0" + bytes([0x45]) + b"\0" * 8 + b"\x06\0\0" + bytes(map(int, src.split("."))) + b"\1\2\3\4" + struct.pack(">HHIIBB", sport, dport, 0, 0, 0x50, flags) + b"\0" * 6
        seen = dict.fromkeys(("came", "far", "answered", "joined", "refused"), 0)
        for b in (packet(5, 8443, 2), packet(5, 8443, 2, "192.168.1.9"), packet(8443, 5, 18), packet(5, 8443, 16), packet(5, 80, 2), packet(8443, 5, 4), b"short"): helper.heard(b, 8443, seen)
        self.assertEqual(seen, {"came": 2, "far": 1, "answered": 1, "joined": 1, "refused": 1})
        was = self.box.job; n = len(self.box.done); self.box.job = mock.Mock(side_effect=core.Error(500, "busy")); m.panel = False
        with self.assertRaises(core.Error): m.look()
        self.box.job = was; m.look(); self.assertEqual(self.box.done[n:].count("ports"), 1)  # a firewall that could not be told is told again
    def test_apps_choose_their_ports(self):
        m, r, there, look = self.quick_ports()
        def app(n, ports): self.assertEqual(self.req("PUT", "/apps/" + n, self.tar(("main.py", b"import time; time.sleep(99)", tarfile.REGTYPE), ("voidcloud.json", json.dumps({"ports": ports}).encode(), tarfile.REGTYPE)))[0], 200)
        show = lambda n: self.req("GET", f"/apps/{n}/ports")[1]; st = lambda n, i=0: show(n)["list"][i]["state"]; app("a", [{"port": 27015, "protocol": "udp", "name": "Play", "outside": True}, {"port": 27016}, *({"port": x} for x in (22, 9005, 5353, 70000, "80", True)), {"port": 2000, "protocol": "tcp accept"}])
        look(); look(); s = show("a"); self.assertEqual([x["key"] for x in s["list"]], ["27015/udp", "27016/tcp"]); self.assertEqual(len(s["wrong"]), 6); self.assertEqual((st("a")["home"], st("a")["allowed"], there), (True, False, {})); self.assertIn("ports", self.box.done)  # someone else's app: not to the internet until an admin says so
        self.assertEqual(self.js("POST", "/apps/a/ports", {"key": "27016/tcp", "outside": 1})[0], 400); self.assertEqual(self.js("POST", "/apps/a/ports", {"key": "9001/tcp", "outside": True})[0], 400); self.js("POST", "/apps/a/ports", {"key": "27015/udp", "outside": True}); self.js("POST", "/apps/a/ports", {"key": "27016/tcp", "outside": True}); look(); self.assertEqual(list(there), [(27015, "UDP")])
        app("Z".lower(), [{"port": 27016}]); look(); self.assertEqual(st("z")["taken"], "a"); self.assertTrue(st("a", 1)["home"]); app("aa", {"port": 1}); look(); self.assertEqual(show("aa")["list"], [])
        self.req("POST", "/apps/a/stop"); look(); look(); self.assertEqual(there, {}); self.assertTrue(st("z")["home"]); self.assertEqual([p["port"] for p in json.loads(m.file.read_text())["open"]], [27016])
        N = Extras.NFT; t = helper.app_ports(helper.firewall_text(N, {"vpn"}), [{"port": 5000, "kind": "udp", "out": True}, {"port": 5001, "kind": "tcp", "out": False}]); self.assertEqual((t.count("dport 5000"), t.count("dport 5001"), t.count("@private tcp dport 5001")), (2, 1, 1)); self.assertLess(t.index("5000"), t.index("counter drop")); self.assertEqual(helper.app_ports(t, []), helper.firewall_text(N, {"vpn"})); self.assertEqual(helper.app_ports(helper.firewall_text(t, set()), []), N)
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(helper, DATA=Path(d), ETC=Path(d)), mock.patch.object(helper, "firewall", lambda *a: None):
            (Path(d) / "private").mkdir(); (Path(d) / "private/ports.json").write_text(json.dumps({"open": [{"port": 5000, "kind": "tcp"}, {"port": 22, "kind": "tcp"}, {"port": 5001, "kind": "tcp accept; x"}, {"port": "5002", "kind": "tcp"}]})); helper.ports(); self.assertEqual([p["port"] for p in json.loads((Path(d) / "ports.json").read_text())], [5000])
    def test_navidrome(self):
        """Whoever manages the box has to be the first one in, and it only starts with a folder."""
        self.install("navidrome", ); d = self.apps / "navidrome/data"; f = d / "navidrome-0.66.0"; f.write_text("""#!/usr/bin/env python3
import os
from http.server import *
class H(BaseHTTPRequestHandler):
    def do_GET(s): open(os.environ["ND_DATAFOLDER"] + "/who", "a").write(s.headers.get("X-VoidCloud-User", "nobody") + "\\n"); b = (os.environ["ND_MUSICFOLDER"] + " " + os.environ["ND_ADDRESS"]).encode(); s.send_response(200); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
HTTPServer(("127.0.0.1", int(os.environ["ND_PORT"])), H).serve_forever()
"""); f.chmod(0o755); self.assertTrue((self.files / "Music").is_dir()); self.js("POST", "/apps/navidrome/folder", {"folder": ""}); self.until(lambda: self.quiet("/state")); self.assertEqual(self.app("GET", "/state")[1]["folder"], False)
        e = self.apps / "navidrome/env"; e.write_text(e.read_text() + 'SHARED_DIR="/music"\n'); self.req("POST", "/apps/navidrome/restart"); self.until(lambda: self.quiet("/state")); self.until(lambda: self.app("GET", "/app/")[1] == b"/music 127.0.0.1" if self.quiet("/app/") else self.quiet("/state") and False); self.assertEqual((d / "library/who").read_text().split()[0], (d / "owner").read_text())
    def test_library_of_books(self):
        import http.server
        lib = Path(self.tmp.name) / "books"; lib.mkdir(); tools = Path(self.tmp.name) / "tools"; tools.mkdir(); k = tools / "kiwix-serve"; k.write_text("""#!/usr/bin/env python3
import sys
from http.server import *
class H(BaseHTTPRequestHandler):
    def do_GET(s): b = (s.path + " " + " ".join(a.rsplit("/", 1)[-1] for a in sys.argv[9:])).encode(); s.send_response(200); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
HTTPServer(("127.0.0.1", int(sys.argv[2])), H).serve_forever()
"""); k.chmod(0o755); src = bytes(range(256)) * 5000; asked = []
        class Shop(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                at = int((self.headers.get("Range") or "bytes=0-")[6:-1]); asked.append(at); cut = len(src) // 2 if at == 0 else len(src); self.send_response(206 if at else 200); self.send_header("Content-Length", str(len(src) - at)); self.end_headers(); self.wfile.write(src[at:cut]); self.close_connection = True
        shop = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shop); threading.Thread(target=shop.serve_forever, daemon=True).start(); self.addCleanup(shop.server_close); self.addCleanup(shop.shutdown); port = 40000 + os.getpid() % 5000
        run = lib / "run.py"; run.write_text(f"""import sys; sys.path[:0] = [{str(P / 'apps/wiki')!r}, {str(P / 'apps/kit')!r}]
import kit, urllib.request
kit.fetch = lambda url, h={{}}, t=9: urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:{shop.server_port}/x", headers=h), timeout=9)
kit.fetch_all = lambda u: open({str(lib / 'feed')!r}).read()
import threading; W = threading.Event.wait; threading.Event.wait = lambda s, n=None: W(s, n and .1)
exec(compile(open({str(P / 'apps/wiki/main.py')!r}).read(), "main", "exec"))
""")
        L = lambda f, host="https://lb.download.kiwix.org", n=len(src): f'<entry><title>{f}</title><summary>s</summary><articleCount>5</articleCount><updated>2026-01-02</updated><link type="application/x-zim" href="{host}/zim/{f}" length="{n}"/></entry>'
        (lib / "feed").write_text('<feed xmlns="http://www.w3.org/2005/Atom">' + L("a_1.zim") + L("b.zim", "https://evil.example.com") + L("..zim") + "</feed>")
        p = subprocess.Popen([sys.executable, "-B", str(run)], env={"PATH": f"{tools}:{os.environ['PATH']}", "DATA_DIR": str(lib), "PORT": str(port), "VOIDCLOUD_KEY": "k"}, stdout=subprocess.DEVNULL); self.addCleanup(p.wait); self.addCleanup(p.kill); self.addCleanup(lambda: subprocess.run(["pkill", "-f", str(tools)]))
        def get(m, path, d=None, admin="1", key="k"):
            try:
                with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", d and json.dumps(d).encode(), {"X-VoidCloud-Key": key, "X-VoidCloud-User": "ann", "X-VoidCloud-Admin": admin, "X-App": "1"}, method=m), timeout=9) as r: return r.status, r.read().decode()
            except urllib.error.HTTPError as e: return e.code, e.read().decode()
            except OSError: return 0, ""
        self.until(lambda: get("GET", "/state")[0] == 200); b = json.loads(get("GET", "/find?q=x&lang=eng&kind=wikipedia")[1])["books"]; self.assertEqual([(x["file"], x["size"], x["articles"]) for x in b], [("a_1.zim", len(src), 5)]); self.assertEqual(get("GET", "/find?lang=%26")[0], 400)
        self.assertEqual(get("POST", "/books", b[0], admin="0")[0], 403)
        for bad in ({"file": "../x.zim"}, {"url": "https://evil.example.com/a_1.zim"}, {"url": "http://x.kiwix.org/a_1.zim"}, {"size": True}, {"url": 5}): self.assertEqual(get("POST", "/books", {**b[0], **bad})[0], 400, bad)
        self.assertEqual(get("POST", "/books", b[0])[0], 200); self.until(lambda: json.loads(get("GET", "/state")[1])["books"]); self.assertEqual((lib / "books/a_1.zim").read_bytes(), src); self.assertEqual(asked, [0, len(src) // 2]); self.assertEqual(get("POST", "/books", b[0])[0], 409)  # it went on where it was cut off
        self.until(lambda: get("GET", "/read/viewer")[0] == 200); self.assertEqual(get("GET", "/read/viewer?x=1")[1], "/read/viewer?x=1 a_1.zim"); self.assertEqual(get("GET", "/read/viewer", key="no")[0], 403); self.assertEqual(get("DELETE", "/books/a_1.zim")[0], 200); self.assertFalse((lib / "books/a_1.zim").exists())
    def test_retired_apps_stay(self):
        """An app that left the store keeps working and keeps its data. The page only says so."""
        self.install("weather"); s = self.apps / "weather/source.json"; self.assertFalse(self.req("GET", "/apps/weather")[1]["retired"]); s.write_text('{"library": "games", "version": 1}'); a = self.req("GET", "/apps/weather")[1]; self.assertEqual((a["retired"], a["update"], a["state"]), (True, False, "running")); self.assertEqual(self.app("GET", "/places")[0], 200)
    def test_many_new_versions(self):
        for a in ("household", "weather"):
            self.install(a); p = self.apps / a / "source.json"; d = json.loads(p.read_text()); d["version"] = 0; p.write_text(json.dumps(d))
        self.assertIn({"level": "info", "text": "2 apps have a new version.", "page": "apps"}, self.req("GET", "/overview/alerts")[1]["alerts"])
    def test_monitor_alerts(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        got = []
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self): got.append(self.rfile.read(int(self.headers["Content-Length"])).decode()); self.send_response(200); self.end_headers()
        s = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start(); self.install("monitor", PUSH_URL=f"http://127.0.0.1:{s.server_port}/x"); self.assertEqual(self.app("POST", "/targets", {"name": "Printer", "address": "127.0.0.1:1"})[0], 200); self.until(lambda: got); self.assertEqual(got, ["Printer is down: it refuses the connection"]); self.assertEqual(self.app("POST", "/try", {})[0], 200); self.assertEqual(self.app("POST", "/targets", {"name": "Mac", "address": "127.0.0.1"})[0], 200); t = self.app("GET", "/targets")[1]["targets"]; self.assertEqual([x["ok"] for x in t], [False, True]); self.assertEqual(len(self.app("GET", "/targets/" + t[1]["id"])[1]["log"]), 1); s.shutdown(); s.server_close()
for n in [n for n in dir(Library) if n.startswith("test_")]: setattr(Proper, n, None)

class Talking(unittest.TestCase):
    def test_our_name_on_the_network(self):
        import mdns, socket, struct
        n = mdns.Names("voidcloud", lambda: [("_http._tcp", "VoidCloud", 80, ["path=/"])]); n.ip = "192.168.1.5"
        ask = lambda labels, kind, cls=1, qid=0: struct.pack(">HHHHHH", qid, 0, 1, 0, 0, 0) + mdns.name(labels) + struct.pack(">HH", kind, cls)
        b, alone = n.answer(ask(("VoidCloud", "local"), mdns.A)); self.assertIn(socket.inet_aton("192.168.1.5"), b); self.assertFalse(alone); self.assertTrue(n.answer(ask(("voidcloud", "local"), mdns.A, 0x8001))[1])
        self.assertIn(b"path=/", n.answer(ask(("_http", "_tcp", "local"), mdns.PTR))[0]); self.assertIsNone(n.answer(ask(("other", "local"), mdns.A))); self.assertIsNone(n.answer(struct.pack(">HHHHHH", 0, 0x8400, 1, 0, 0, 0)))
        self.assertEqual(n.answer(ask(("voidcloud", "local"), mdns.A, 1, 77), 50000)[0][:2], struct.pack(">H", 77)); loop = struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0) + b"\xc0\x0c\0\1\0\1"; self.assertRaises(ValueError, n.answer, loop)
    def test_reading_systemd(self):
        import bus, struct
        body = b""
        for name, active in (("a.service", "active"), ("voidapp@x.service", "failed")):
            body = bus.pad(body, 8)
            for w in (name, "text", "loaded", active, "running", "", "/o"): body = bus.pad(body, 4) + bus.text(w)
            body = bus.pad(body, 4) + struct.pack("<I", 0) + bus.text("") ; body = bus.pad(body, 4) + bus.text("/")
        self.assertEqual(bus.answers(struct.pack("<II", len(body), 0) + body), {"a.service": "active", "voidapp@x.service": "failed"})

class Scripts(unittest.TestCase):
    JSC = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"
    @unittest.skipUnless(os.path.exists(JSC), "needs a Mac")
    def test_imported_names_are_not_reused(self):
        import re
        for p in (Path(core.__file__).parent / "web").rglob("*.js"):
            t = p.read_text(); names = {n.strip() for m in re.findall(r"^import \{([^}]*)\}", t, re.M) for n in m.split(",")}; body = re.sub(r"^import.*$", "", t, flags=re.M)
            for n in names - {"extra"}: self.assertNotRegex(body, rf"(?:const|let|function)\s+{n}\b|(?:const|let)\s[^;\n]*,\s{n}\s=(?!=)", f"{p.name}: {n}")
    def test_nothing_is_set_before_it_is_declared(self):
        """A rough check: every plain name that gets a value has to follow const, let or a comma, or be a parameter, somewhere in its file."""
        import re
        for f in [*(P / "server/web").rglob("*.js"), *(P / "apps").rglob("*.js")]:
            t = re.sub(r"^\s*//.*$", "", f.read_text(), flags=re.M)
            for n in set(re.findall(r"(?:^|[;{}]) *([A-Za-z_]\w*) = (?!=)", t, re.M)) - {"onbeforeunload"}: self.assertRegex(t, rf"(?:const|let|function)\s+{n}\b|(?:const|let) [\[{{][^=;]*\b{n}\b|(?:const|let) [^\n]*, {n} = |let [^=;\n]*\b{n}[,;]|let [^\n]*, {n}[,;]|\(?\b{n}\b(?:, \w+)*\)? =>|function \w+\([^)]*\b{n}\b", f"{f.name}: {n} is never declared")
    def test_page_scripts_have_no_syntax_errors(self):
        for f in [*(P / "server/web").rglob("*.js"), *(P / "apps").rglob("*.js")]:
            if not os.path.exists(self.JSC):
                p = subprocess.run(["node", "--input-type=module", "--check"], input=f.read_text(), capture_output=True, text=True); self.assertEqual(p.returncode, 0, f"{f}: {p.stderr}"); continue
            out = subprocess.run([self.JSC, "-e", f"try {{ checkModuleSyntax(readFile({json.dumps(str(f))})) }} catch (e) {{ print(e) }}"], capture_output=True, text=True).stdout; self.assertEqual(out.strip(), "", f)

class Everything(Library):
    """The button that gets VoidCloud and all ready-made apps from GitHub."""
    def go(self): self.assertEqual(self.req("POST", "/system/all", b"")[0], 200); self.until(lambda: not self.req("GET", "/system/all")[1]["busy"]); return self.req("GET", "/system/all")[1]
    def test_apps(self):
        import releases; p = mock.patch.object(releases, "SOURCE", "file:///nowhere"); p.start(); self.addCleanup(p.stop); self.assertEqual(self.req("POST", "/library/radio/install", b'{"name": "radio"}')[0], 200)
        r = self.go(); self.assertEqual(r["done"], []); self.assertEqual(len(r["bad"]), 1); self.assertIn("internet", r["bad"][0]); a = self.mod["apps"]; src = a.root / "radio/source.json"; a.private(src, json.dumps({"library": "radio", "version": 0})); self.assertTrue(a.describe("radio")["update"])
        p.stop(); s = self.mod["system"]; s.new.look = lambda: None; s.new.error = ""; r = self.go(); self.assertEqual((r["done"], r["bad"]), (["Radio"], [])); self.assertFalse(a.describe("radio")["update"]); self.assertGreater(r["at"], 0); self.assertFalse(s.note_all.exists()); self.assertIn("Updated: Radio", json.dumps(self.req("GET", "/care/diary?n=9")[1])); p.start()
    def test_goes_on_after_a_restart(self):
        s = self.mod["system"]; s.note_all.write_text("{}"); self.box.job_result = lambda a: {"error": "it did not start"} if a == "release" else {}; s.start(); self.until(lambda: not s.all["busy"]); self.assertEqual(s.all["bad"], ["VoidCloud: it did not start"]); self.assertFalse(s.note_all.exists())

class HandOver(unittest.TestCase):
    """An app with a program from other makers: our page while it arrives, then the program itself, behind the login."""
    def test_our_page_makes_room(self):
        import hashlib, socket, subprocess
        prog = b"import os, sys\nfrom http.server import *\nclass H(BaseHTTPRequestHandler):\n    def do_GET(s): b = ('program for ' + str(s.headers.get('X-Name'))).encode(); s.send_response(200); s.send_header('Content-Length', str(len(b))); s.end_headers(); s.wfile.write(b)\nHTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()\n"
        with tempfile.TemporaryDirectory() as t, socket.socket() as a, socket.socket() as b:
            t = Path(t); code = t / "code"; code.mkdir(); (t / "data").mkdir(); [s.bind(("127.0.0.1", 0)) for s in (a, b)]; port, inner = a.getsockname()[1], b.getsockname()[1]; a.close(); b.close(); (t / "prog").write_bytes(prog)
            with tarfile.open(t / "more.tar", "w") as x: x.add(t / "prog", "loose")
            for f in [*(P / "apps/kit").iterdir(), *(P / "server/web" / n for n in ("ui.js", "icons.js", "style.css", "theme.js"))]:
                if f.is_file(): (code / f.name).write_bytes(f.read_bytes())
            (code / "main.py").write_text(f"import official, front, subprocess, sys\nofficial.fetch = lambda url, timeout: open(url, 'rb')\ndef start(at): assert (at / 'more/loose').is_file(); front.run(subprocess.Popen([sys.executable, str(at / 'prog'), '{inner}']), {inner}, lambda m, p, h, who, admin: {{'X-Name': who}})\nofficial.Official('T', '1', {str(t / 'prog')!r}, {len(prog)}, start, sum={hashlib.sha256(prog).hexdigest()!r}, also=[('more', {str(t / 'more.tar')!r}, 9, '')], alone='prog').run()\n")
            p = subprocess.Popen([sys.executable, "-u", "main.py"], cwd=code, env={**os.environ, "PORT": str(port), "DATA_DIR": str(t / "data"), "VOIDCLOUD_KEY": "k", "PYTHONDONTWRITEBYTECODE": "1"}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True); got, end = b"", time.time() + 20
            try:
                while got != b"program for ann" and time.time() < end:
                    try: got = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/", headers={"X-VoidCloud-Key": "k", "X-VoidCloud-User": "ann"}), timeout=5).read()
                    except OSError: pass
                    time.sleep(.1)
            finally: os.killpg(p.pid, 15); said = p.communicate()[0]
            self.assertEqual(got, b"program for ann", said)

class Games(unittest.TestCase):
    """The part that all game servers share, with a pretend game."""
    GAME = "import sys\nprint('World made\\nDone (1.2s)! For help', flush=True)\nopen('world/level.dat', 'a').write('x' * 2000)\nfor l in sys.stdin:\n    l = l.strip()\n    print('got ' + l, flush=True)\n    if l == 'join': print('[1]: Ann joined the game', flush=True)\n    if l == 'leave': print('[1]: Ann left the game', flush=True)\n    if l == 'crash': sys.exit(3)\n    if l == 'stop': break\n"
    MAIN = "import sys\nfrom game import *\ndef start(g): (AT / 'world').mkdir(exist_ok=True); (AT / 'game.py').write_text(GAME); (AT / 'said.txt').write_text(g.conf['name'] + g.conf['seed']); return [sys.executable, 'game.py'], AT, {}\nGame('Pretend', [words('name', 'Name', 'Home', '', 20, 1), choice('size', 'Size', [[1, 'One'], [2, 'Two']], 1), switch('real', 'Real', True)], lambda g: None, start, r'Done ', lambda g: ['world'], r': (\\w+) joined', r': (\\w+) left', agree=('Terms', 'https://example.com'), closed=lambda c: '' if c['real'] else 'no', say='say {}', kick='kick {}', buttons=[('Day', 'day')], lists=[('ops', 'Ops', 'None', 'op {}', 'deop {}')], addons=('plugins', '.jar', 'Plugins', ''), seed=True).run()\n"
    def setUp(self):
        import socket, subprocess
        self.t = tempfile.TemporaryDirectory(); at = Path(self.t.name); code = at / "code"; code.mkdir(); (at / "data").mkdir(); self.at = at / "data"
        for f in [*(P / "apps/kit").iterdir(), *(P / "server/web" / n for n in ("ui.js", "icons.js", "style.css", "theme.js"))]:
            if f.is_file(): (code / f.name).write_bytes(f.read_bytes())
        (code / "main.py").write_text(f"GAME = {self.GAME!r}\n" + self.MAIN); (code / "voidcloud.json").write_text(json.dumps({"ports": [{"port": 25999, "outside": "ask"}]}))
        with socket.socket() as s: s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]
        self.p = subprocess.Popen([sys.executable, "-B", "main.py"], cwd=code, env={**os.environ, "PORT": str(self.port), "DATA_DIR": str(self.at), "VOIDCLOUD_KEY": "k"}, stdout=subprocess.DEVNULL); self.wait(lambda: self.ask("GET", "/state")[0] == 200)
    def tearDown(self): self.p.terminate(); self.p.wait(20); self.t.cleanup()
    def wait(self, f):
        end = time.time() + 20
        while time.time() < end:
            try:
                if f(): return
            except OSError: pass
            time.sleep(.1)
        self.fail("it did not happen")
    def ask(self, method, path, body=None, admin="1"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30); raw = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode(); c.request(method, path, raw, {"X-VoidCloud-Key": "k", "X-VoidCloud-User": "ann", "X-VoidCloud-Admin": admin, "X-App": "1"}); r = c.getresponse(); d = r.read(); c.close(); return r.status, json.loads(d) if d[:1] in b"{[" else d
    def state(self): return self.ask("GET", "/state")[1]
    def is_on(self): self.wait(lambda: self.state()["state"] == "on")
    def open_to(self): return json.loads((self.at / "ports.json").read_text())["outside"]
    def test_a_whole_evening(self):
        self.assertEqual(self.state()["state"], "agree"); self.assertEqual(self.ask("POST", "/power", {"on": True})[0], 409); self.assertEqual(self.ask("POST", "/agree", {}, "0")[0], 403); self.assertEqual(self.ask("POST", "/agree", {})[0], 200); self.is_on()
        say = lambda t: self.assertEqual(self.ask("POST", "/command", {"text": t})[0], 200); say("join"); self.wait(lambda: [p["name"] for p in self.state()["players"]] == ["Ann"]); say("leave"); self.wait(lambda: not self.state()["players"])
        for path, body in (("/do/Day", {}), ("/do/say", {"text": "hi all"}), ("/do/kick", {"name": "Ann"}), ("/lists/ops", {"name": "Ann", "on": True})): self.assertEqual(self.ask("POST", path, body)[0], 200, path)
        self.wait(lambda: {"got day", "got say hi all", "got kick Ann", "got op Ann"} <= set(self.ask("GET", "/messages")[1]["lines"])); self.assertEqual(self.state()["lists"][0]["names"], ["Ann"])
        for path, body in (("/command", {"text": "a\nb"}), ("/do/say", {"text": "a\nstop"}), ("/do/kick", {"name": "Ann\nstop"}), ("/lists/ops", {"name": "x;y", "on": True})): self.assertEqual(self.ask("POST", path, body)[0], 400, path)
        say("crash"); self.wait(lambda: self.state()["state"] != "on"); self.is_on()
        self.assertEqual(self.ask("POST", "/power", {"on": False})[0], 200); self.assertEqual(self.state()["state"], "off"); self.assertEqual(self.ask("POST", "/command", {"text": "x"})[0], 409)
        member = self.ask("GET", "/state", None, "0")[1]; self.assertNotIn("fields", member); self.assertNotIn("copies", member); self.assertEqual(self.ask("GET", "/messages", None, "0")[0], 403)
    def test_settings_and_copies(self):
        self.ask("POST", "/agree", {}); self.is_on(); put = lambda d: self.ask("PUT", "/options", d)
        for bad in ({"size": 3}, {"name": ""}, {"name": 'a"b'}, {"name": "a\nb"}, {"name": "x" * 21}): self.assertEqual(put(bad)[0], 400, bad)
        self.assertEqual(put({"name": "New", "size": 2})[1], {"restarted": True}); self.is_on(); self.assertEqual((self.at / "server/said.txt").read_text(), "New"); self.assertEqual(self.open_to(), []); put({"outside": True}); self.assertEqual(self.open_to(), ["25999/tcp"]); put({"real": False}); self.assertEqual(self.open_to(), []); self.is_on()
        self.assertEqual(self.ask("POST", "/copies", {})[0], 200); self.is_on(); name = self.state()["copies"][0]["name"]; f = self.at / "server/world/level.dat"; f.write_text("broken"); self.assertEqual(self.ask("POST", "/copies/" + name.replace(" ", "%20") + "/back", {})[0], 200); self.assertTrue(f.read_text().startswith("xx")); self.assertEqual(len(self.state()["copies"]), 2)
        for i in range(9): f = self.at / "copies" / f"old {i}.zip"; f.write_text("x"); os.utime(f, (i + 1, i + 1))
        self.is_on(); self.assertEqual(self.ask("POST", "/copies", {})[0], 200); left = [c["name"] for c in self.state()["copies"]]; self.assertEqual(len(left), 8); self.assertIn("old 8.zip", left); self.assertNotIn("old 2.zip", left)
        self.is_on(); self.assertEqual(self.ask("POST", "/new", {"seed": "a b;c"})[0], 400); self.assertEqual(self.ask("POST", "/new", {"seed": "77"})[0], 200); self.is_on(); self.assertEqual((self.at / "server/said.txt").read_text(), "New77")
        self.assertEqual(self.ask("PUT", "/addons/x.jar", b"PK")[0], 200); self.assertEqual(self.state()["addons"]["files"], ["x.jar"]); self.assertEqual(self.ask("PUT", "/addons/..%2Fx.jar", b"PK")[0], 400); self.assertEqual(self.ask("PUT", "/addons/x.sh", b"PK")[0], 400); self.assertEqual(self.ask("DELETE", "/addons/x.jar", b"")[0], 200); self.assertEqual(self.state()["addons"]["files"], [])

class Plugs(Library):
    """USB devices for apps, and apps that need a stronger computer."""
    def test_reading_the_list(self):
        import usb
        with tempfile.TemporaryDirectory() as t:
            def make(name, cls="00", parts=(), **more):
                d = Path(t) / name; d.mkdir(); [(d / k).write_text(v) for k, v in {"bDeviceClass": cls, "idVendor": "10c4", "idProduct": "ea60", "uevent": "DEVNAME=bus/usb/001/00" + name[-1], **more}.items()]
                for i, (c, proto, inside) in enumerate(parts):
                    p = d / f"{name}:1.{i}"; p.mkdir(); (p / "bInterfaceClass").write_text(c); (p / "bInterfaceProtocol").write_text(proto); (p / "uevent").write_text("DRIVER=x")
                    if inside: x = p / inside[0]; x.mkdir(parents=True); (x / "uevent").write_text("MAJOR=1\nDEVNAME=" + inside[1])
            make("1-1", parts=[("ff", "00", ("ttyUSB0/tty/ttyUSB0", "ttyUSB0"))], product="Zigbee  stick", serial="a b/1"); make("1-2", cls="09", parts=[("09", "00", None)]); make("1-3", parts=[("08", "50", ("host0/block/sda", "sda"))]); make("1-4", parts=[("03", "01", ("hidraw/hidraw0", "hidraw0"))]); make("1-5", parts=[("ff", "00", ("net/eth1", "x"))]); make("1-6", parts=[("0e", "00", ("video4linux/video0", "video0"))])
            r = usb.devices(Path(t)); self.assertEqual([(d["id"], d["name"], d["kind"], d["nodes"], d["raw"]) for d in r], [("10c4:ea60:a-b-1", "Zigbee stick", "serial", ["/dev/ttyUSB0"], "/dev/bus/usb/001/001"), ("10c4:ea60:@1-6", "Camera", "camera", ["/dev/video0"], "/dev/bus/usb/001/006")])
        u = usb.unit(["/dev/ttyUSB0"], ["dialout"]); self.assertIn("DevicePolicy=closed\nDeviceAllow=/dev/ttyUSB0 rw\nSupplementaryGroups=dialout\n", u)
    def test_one_app_at_a_time(self):
        for n in ("one", "two"): self.assertEqual(self.req("PUT", f"/apps/{n}?file=main.py", b"import os, time; print('has', os.environ.get('USB_DEVICE')); time.sleep(60)")[0], 200)
        d = self.req("GET", "/usb")[1]["devices"][0]; self.assertEqual((d["word"], d["app"]), ("Serial", "")); give = lambda n, on=True, i=d["id"]: self.req("POST", f"/apps/{n}/usb", J(device=i, on=on))
        self.assertEqual(give("one")[1]["usb"], [d["id"]]); self.assertIn("usb-one", self.box.done); self.until(lambda: "has /dev/ttyUSB0" in self.req("GET", "/apps/one/logs")[1]); self.assertEqual(self.req("GET", "/usb")[1]["devices"][0]["app"], "one")
        self.assertEqual(give("two")[0], 409); self.assertEqual(give("two", i="../x")[0], 400); self.assertEqual(give("two", i="1234:5678:x")[0], 404); self.assertEqual(self.req("PUT", "/apps/two/settings", b'{"extra": {"USB_DEVICE": "/dev/sda"}}')[0], 400)
        self.assertEqual(give("one", False)[1]["usb"], []); self.assertEqual(give("two")[0], 200); self.assertNotIn("USB_DEVICE", (self.apps / "one/env").read_text()); a = self.mod["apps"]; n = self.box.done.count("usb-two"); a.usb_watch(); self.assertEqual(self.box.done.count("usb-two"), n)
        self.box.plugged = lambda: []; a.usb_watch(); self.box.plugged = lambda: [{**d, "nodes": ["/dev/ttyUSB1"]}]; self.box.job = lambda x, wait=True: {"changed": True}; a.usb_watch(); self.until(lambda: "has /dev/ttyUSB1" in self.req("GET", "/apps/two/logs")[1])
        self.assertEqual(self.req("DELETE", "/apps/two")[0], 200); self.assertEqual(self.req("GET", "/usb")[1]["devices"][0]["app"], "")
    def test_stronger_computers(self):
        a = self.mod["apps"]; self.assertEqual(a.weak({}), ""); self.assertEqual(a.weak({"memory": 1800}), "Needs 1.8 GB of memory, this computer has 228 MB"); a.power = {"memory": 1850, "cores": 1}; self.assertEqual(a.weak({"memory": 2000}), ""); self.assertIn("2 cores", a.weak({"memory": 900, "cores": 2}))
        a.power = {"memory": 100, "cores": 1}; real = a.about; a.about = lambda f: {**real(f), "weak": a.weak({"memory": 500})}; r = self.req("POST", "/library/radio/install", b'{"name": "radio"}'); self.assertEqual(r[0], 409); self.assertIn("500 MB", r[1]["error"]); self.assertIn("weak", self.req("GET", "/library")[1]["apps"][0])
    def test_a_fresh_drive(self):
        r = SimpleNamespace(user=None, ip="192.168.1.9", outside=False); me = self.mod["me"]; setup = lambda **k: me.setup(SimpleNamespace(**{**vars(r), **k, "json": lambda: {"name": "ann", "password": "ann-password"}, "handler": SimpleNamespace(headers={})}))
        with self.assertRaises(core.Error): setup()
        self.box.fresh = lambda: True; self.assertTrue(self.req("GET", "/health")[1]["open"])
        for k in ({"ip": "8.8.8.8"}, {"outside": True}): self.assertRaises(core.Error, lambda: setup(**k))
        self.assertTrue(setup()["token"]); self.assertRaises(core.Error, setup); self.assertFalse(self.req("GET", "/health")[1]["open"])

class NewModule(unittest.TestCase):
    def test_the_example_module(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t).resolve(); (t / "server/modules").mkdir(parents=True); (t / "server/web/pages").mkdir(parents=True); (t / "d").mkdir(); shutil.copy(P / "examples/module/notes.py", t / "server/modules")
            c = core.Cloud(box.Demo(), t / "d", TOKEN, folder=t / "server/modules"); me = c.accounts.identify("Bearer " + TOKEN); self.assertEqual(c.menu(me)["modules"], [{"id": "notes", "title": "Notes", "group": ""}]); self.assertEqual(c.dispatch("GET", "/notes", {}, None, me), {"text": ""})

class Peeking(unittest.TestCase):
    """peek.py: a look inside documents, tables and zips."""
    def setUp(self):
        import peek, shutil; self.peek = peek; self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
    def zip(self, name, **parts):
        p = self.t / name
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z: [z.writestr(k.replace("__", "/").replace("_xml", ".xml"), v) for k, v in parts.items()]
        return p
    def bad(self, p):
        with self.assertRaises(self.peek.Unreadable): self.peek.look(p)
    def test_words(self):
        w = 'xmlns:w="w"'; para = lambda text, how="": f"<w:p><w:pPr>{how}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>"
        body = para("Plan", '<w:pStyle w:val="Heading1"/>') + para("Caf\u00e9 &amp; tea") + para("one", "<w:numPr/>") + para(""); p = self.zip("a.docx", word__document_xml=f"<w:document {w}><w:body>{body}</w:body></w:document>")
        self.assertEqual(self.peek.look(p), {"kind": "words", "blocks": [["h", "Plan"], ["p", "Caf\u00e9 & tea"], ["li", "one"]], "whole": True})
        bold = lambda text, how: f"<w:p><w:r><w:rPr>{how}</w:rPr><w:t>{text}</w:t></w:r></w:p>"; p = self.zip("g.docx", word__document_xml=f"<w:document {w}>" + bold("Day one", "<w:b/>") + bold("plain", '<w:b w:val="0"/>') + bold("z" * 200, "<w:b/>") + "</w:document>"); self.assertEqual([b[0] for b in self.peek.look(p)["blocks"]], ["h", "p", "p"])
        many = self.zip("b.docx", word__document_xml=f"<w:document {w}>" + para("x") * 2000 + "</w:document>"); r = self.peek.look(many); self.assertEqual((len(r["blocks"]), r["whole"]), (1500, False))
        long = self.zip("c.docx", word__document_xml=f"<w:document {w}>" + para("y" * 90000) * 60 + "</w:document>"); self.assertFalse(self.peek.look(long)["whole"])  # 5 MB: stops half way
        odt = self.zip("d.odt", content_xml='<o xmlns:t="t"><t:h>Top</t:h><t:p>Some <t:span>words</t:span></t:p></o>'); self.assertEqual(self.peek.look(odt)["blocks"], [["h", "Top"], ["p", "Some words"]])
        s = lambda x: f'<s xmlns:a="a"><a:p><a:r><a:t>{x}</a:t></a:r></a:p></s>'; show = self.zip("e.pptx", ppt__slides__slide10_xml=s("last"), ppt__slides__slide2_xml=s("first")); self.assertEqual([b[1] for b in self.peek.look(show)["blocks"]], ["Slide 1", "first", "Slide 2", "last"])
        book = self.t / "f.epub"
        with zipfile.ZipFile(book, "w") as z: z.writestr("META-INF/container.xml", '<c><rootfile full-path="O/b.opf"/></c>'); z.writestr("O/b.opf", '<p><item id="2" href="two.html"/><item id="1" href="one.html"/><itemref idref="1"/><itemref idref="2"/></p>'); z.writestr("O/one.html", "<style>p{}</style><h1>One</h1><p>A &amp; <b>b</b></p><script><p>no</p></script>"); z.writestr("O/two.html", "<p>Two</p>")
        self.assertEqual(self.peek.look(book)["blocks"], [["h", "One"], ["p", "A & b"], ["p", "Two"]])
    def test_tables(self):
        sheet = '<s xmlns="m"><sheetData><row r="1"><c r="A1" t="s"><v>1</v></c><c r="C1" t="inlineStr"><is><t>In</t></is></c></row><row r="3"><c r="A3" s="1"><v>45658</v></c><c r="B3"><v>12.50</v></c><c r="C3" t="b"><v>1</v></c></row></sheetData></s>'
        p = self.zip("a.xlsx", xl__worksheets__sheet1_xml=sheet, xl__worksheets__sheet2_xml=sheet, xl__sharedStrings_xml='<s xmlns="m"><si><t>no</t></si><si><r><t>Na</t></r><r><t>me</t></r></si></s>', xl__styles_xml='<s xmlns="m"><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></s>')
        self.assertEqual(self.peek.look(p), {"kind": "table", "rows": [["Name", "", "In"], ["", "", ""], ["2025-01-01", "12.5", "TRUE"]], "whole": True, "sheets": 2})
        far = self.zip("b.xlsx", xl__worksheets__sheet1_xml='<s xmlns="m"><row r="1048576"><c r="XFD1048576"><v>1</v></c></row></s>'); self.assertEqual(self.peek.look(far)["rows"], [])
        ods = self.zip("c.ods", content_xml='<o xmlns:t="t"><t:table><t:table-row><t:table-cell><t:p>a</t:p></t:table-cell><t:table-cell t:number-columns-repeated="16000"/></t:table-row><t:table-row t:number-rows-repeated="1000000"><t:table-cell/></t:table-row></t:table><t:table><t:table-row><t:table-cell><t:p>second</t:p></t:table-cell></t:table-row></t:table></o>'); self.assertEqual(self.peek.look(ods), {"kind": "table", "rows": [["a"]], "whole": True})
        for name, text, rows in (("a.csv", "a;b\n1,5;\"x;y\"\n", [["a", "b"], ["1,5", "x;y"]]), ("b.csv", "a,b\n\n", [["a", "b"]]), ("c.tsv", "a\tb,c", [["a", "b,c"]]), ("d.csv", "", [])): (self.t / name).write_text(text); self.assertEqual(self.peek.look(self.t / name)["rows"], rows, name)
        (self.t / "e.csv").write_bytes(b"caf\xe9,1\n"); self.assertEqual(self.peek.look(self.t / "e.csv")["rows"], [["caf\u00e9", "1"]])
        (self.t / "f.csv").write_text("a,b\n" * 5000); r = self.peek.look(self.t / "f.csv"); self.assertEqual((len(r["rows"]), r["whole"]), (300, False))
    def test_zip_and_bad_files(self):
        p = self.zip("a.zip", b="12345", a__c="1"); self.assertEqual(self.peek.look(p), {"kind": "archive", "files": [["a/c", 1], ["b", 5]], "count": 2, "size": 6, "whole": True})
        for name in ("x.docx", "x.xlsx", "x.zip", "x.epub", "x.pptx"): (self.t / name).write_bytes(b"not a zip" * 50); self.bad(self.t / name)
        self.bad(self.zip("y.docx", other="1")); self.bad(self.zip("y.xlsx", other="1")); self.bad(self.zip("z.docx", word__document_xml="<a><b>"))
        self.bad(self.zip("bomb.docx", word__document_xml='<!DOCTYPE a [<!ENTITY x "' + "h" * 100 + '">]><a>&x;</a>')); self.bad(self.zip("bomb2.docx", word__document_xml="<!--" + "-" * 0 + " " * 3000 + '--><!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>'))
        big = self.t / "big.docx"
        with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as z: z.writestr("word/document.xml", "<a>" + " " * 60_000_000)
        t = time.time(); self.assertEqual(self.peek.look(big)["blocks"], []); self.assertLess(time.time() - t, 3)  # 60 MB inside a tiny file: only the start is unpacked
        raw = bytearray(p.read_bytes()); at = raw.rfind(b"PK\5\6"); raw[at + 12:at + 16] = (200 << 20).to_bytes(4, "little"); (self.t / "list.zip").write_bytes(raw); self.bad(self.t / "list.zip")


class Caring(Files):
    """The status light, the diary, alerts, the memory saver and the analyser."""
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None
    def J(self, m, p, who="ann", **d): return self.req(m, p, json.dumps(d).encode() if d or m != "GET" else None, self.t[who])
    def test_light(self):
        c = self.mod["care"]; at = lambda h: time.mktime((2026, 12, 27, h, 30, 0, 0, 0, -1)); self.assertEqual(c.wanted(at(12)), ("blue", "steady", "fine"))
        self.assertEqual(self.J("PUT", "/care", light={"color": "green", "style": "drive", "night": True, "from": 23, "to": 6})[0], 200); self.assertEqual([c.wanted(at(h))[1] for h in (22, 23, 0, 5, 6)], ["drive", "off", "off", "off", "drive"])
        for bad in ({"light": {"color": "pinkish"}}, {"light": {"from": 24}}, {"light": {"from": True}}, {"light": {"style": "fast"}}, {"light": 3}, {"push": "x"}, {"auto": 1}, {"light": {"color": ["blue"]}}): self.assertEqual(self.J("PUT", "/care", **bad)[0], 400, bad)
        c.troubles = ["x"]; self.assertEqual(c.wanted(at(0))[:2], ("red", "blink")); self.J("PUT", "/care", light={"on": False}); self.assertEqual(c.wanted(at(12))[1], "off"); c.troubles = []
        self.assertEqual(self.J("POST", "/care/find")[1]["now"]["why"], "finding"); self.assertEqual(json.loads((self.data / "private/light.json").read_text()), {"rgb": [1, 1, 1], "how": "fast"}); self.assertEqual(c.wanted(time.time() + 31)[1], "off")
    def test_light_says_more(self):
        c = self.mod["care"]; noon = time.mktime((2026, 12, 27, 12, 0, 0, 0, 0, -1)); night = noon + 12 * 3600; w = lambda t=noon: c.wanted(t)[2]; self.assertEqual(w(), "fine"); b = self.mod["backup"]
        c.troubles = ["x"]; b.job["state"] = "running"; self.assertEqual(c.wanted(noon), ("cyan", "blink", "backup")); c.busy = True; self.assertEqual(c.wanted(noon), ("yellow", "blink", "busy")); self.J("PUT", "/care", light={"night": True}); self.assertEqual(w(night), "trouble"); c.troubles = []; self.assertEqual(w(night), "night"); c.busy = False; b.job["state"] = "idle"; self.J("PUT", "/care", light={"night": False})
        self.box.online = lambda: False; c.network(); c.network(); self.assertEqual(c.wanted(c.away + 10)[2], "fine"); self.assertEqual(c.wanted(c.away + 60), ("purple", "blink", "offline")); c.away -= 180; self.box.online = lambda: True; c.network(); self.assertEqual((c.away, w()), (0, "fine")); self.assertIn("gone for 3 minutes", c.diary[-1][2])
        r = self.J("POST", "/care/find", show="backup"); self.assertEqual(r[1]["now"]["why"], "backup"); self.assertEqual(json.loads((self.data / "private/light.json").read_text()), {"rgb": [0, 1, 1], "how": "blink"}); self.assertEqual(self.J("POST", "/care/find", show="disco")[0], 400); self.assertEqual(self.J("POST", "/care/find", show=["busy"])[0], 400); c.until = 0
        c.done(); self.assertEqual(self.until(lambda: c.shown == ("green", "fast")), True); c.until = 0; self.J("PUT", "/care", light={"on": False}); c.done(); self.assertEqual(c.wanted()[1], "off"); self.assertEqual(self.J("POST", "/care/find", show="busy")[0], 409); c.until = 0; self.J("PUT", "/care", light={"on": True})
        self.assertEqual(self.J("POST", "/system/restart", x=1)[0], 200); self.assertEqual(c.shown, ("yellow", "blink")); self.assertEqual(self.J("POST", "/system/shutdown", "bob")[0], 403)
    def test_light_on_the_box(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t); l = t / "leds/rgb:status"; l.mkdir(parents=True); (l / "multi_index").write_text("red green blue\n"); (t / "private").mkdir(); say = lambda **d: (t / "private/light.json").write_text(json.dumps(d))
            with mock.patch.multiple(helper, LEDS=t / "leds", DATA=t):
                say(rgb=[1, 0, 1], how="blink"); helper.light(); self.assertEqual({f.name: f.read_text() for f in l.iterdir()}, {"multi_index": "red green blue\n", "trigger": "timer", "brightness": "1", "multi_intensity": "1 0 1", "delay_on": "700", "delay_off": "700"})
                say(rgb=[0, 0, 1], how="drive"); helper.light(); self.assertEqual((l / "trigger").read_text(), "disk-activity"); say(rgb=[0, 0, 1], how="off"); helper.light(); self.assertEqual((l / "brightness").read_text(), "0"); say(rgb=[1, 1, 1], how="../x"); self.assertRaises(helper.Fail, helper.light)
    def test_diary_and_restarts(self):
        c = self.mod["care"]; texts = lambda: [r[2] for r in self.J("GET", "/care/diary")[1]["diary"]]; self.assertEqual(self.J("GET", "/care/diary", "bob")[0], 403); alive = self.data / "private/alive.json"; said = []; c.tell = said.append
        self.assertFalse(any("restarted" in t for t in texts())); d = json.loads(alive.read_text()); alive.write_text(json.dumps({**d, "boot": "other", "bye": False})); c.came_up(); self.assertIn("without being asked", texts()[0]); self.assertEqual(len(said), 1); c.odd = time.time(); self.assertEqual(len(c.alerts(None)), 1)
        self.s.cloud.stop(); self.assertTrue(json.loads(alive.read_text())["bye"]); alive.write_text(json.dumps({**d, "boot": "other", "bye": True})); c.came_up(); self.assertEqual(texts()[0], "The box was started"); alive.write_text(json.dumps({**d, "version": "1.0", "bye": True})); c.came_up(); self.assertIn("updated to", texts()[0]); self.assertEqual(len(said), 1)
        self.J("POST", "/people", name="dora", password="password-3"); self.assertIn("dora", texts()[0]); alive.write_text("broken"); c.came_up()
    def test_trouble_is_told_once(self):
        c, said, bad = self.mod["care"], [], [{"level": "bad", "text": "Only 20 MB is free", "page": "apps"}]; c.tell = said.append; self.mod["system"].alerts = lambda u: bad; c.look(); self.assertEqual(said, []); bad[0]["text"] = "Only 18 MB is free"; c.look(); c.look(); self.assertEqual(len(said), 1); self.assertEqual(c.wanted()[0], "red")
        self.mod["system"].alerts = lambda u: []; c.look(); self.assertEqual(c.troubles, []); self.assertTrue(c.diary[-1][2].startswith("Solved: ")); self.mod["system"].alerts = lambda u: bad; c.look(); c.look(); self.assertEqual(len(said), 1)
    def test_push(self):
        got = []
        class H(__import__("http.server").server.BaseHTTPRequestHandler):
            def do_POST(h): got.append((h.path, h.rfile.read(int(h.headers["Content-Length"])))); h.send_response(200); h.end_headers()
            def log_message(h, *a): pass
        s = __import__("http.server").server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start(); self.assertEqual(self.J("POST", "/care/push", test=True)[0], 409)
        for bad in ("ftp://x/y", "https://ntfy.sh", "https://a b/c", "file:///etc/passwd"): self.assertEqual(self.J("POST", "/care/push", url=bad)[0], 400, bad)
        self.assertEqual(self.J("POST", "/care/push", url=f"http://127.0.0.1:{s.server_port}/me")[0], 200); self.assertEqual(self.J("POST", "/care/push", test=True)[0], 200); self.assertEqual(got[0][0], "/me"); s.shutdown(); s.server_close(); self.assertEqual(self.J("POST", "/care/push", on=False)[1]["push"], ""); a = self.J("POST", "/care/push", on=True)[1]["push"]; self.assertRegex(a, r"^https://ntfy.sh/voidcloud-[0-9a-f]{20}$")
    def test_memory_saver(self):
        c = self.mod["care"]; self.box.job = lambda a, wait=True: jobs.append(a) or {}; jobs = []; c.save_memory(); self.assertEqual(jobs, []); self.box.memory_now = lambda: {"total": 228, "available": 90}; c.save_memory(); self.assertEqual(jobs, ["squeeze"]); self.J("PUT", "/care", saver=False); c.save_memory(); self.assertEqual(jobs, ["squeeze"])
    def test_analyser(self):
        st = self.mod["storage"]; big = b"a" * (6 << 20); (self.files / "Films/Old").mkdir(parents=True); (self.files / "Films/x.mp4").write_bytes(big); (self.files / "Films/Old/y.mp4").write_bytes(big); (self.files / "Films/z.pdf").write_bytes(b"b" + big[1:]); os.utime(self.files / "Films/z.pdf", (1, 1)); home = self.data / "homes/bob"; home.mkdir(parents=True, exist_ok=True); (home / "secret.mp4").write_bytes(big)
        self.assertEqual(self.J("GET", "/usage", "bob")[0], 403); self.assertEqual(self.J("POST", "/usage/measure")[0], 200); self.until(lambda: not st.busy and st.file.exists()); u = self.J("GET", "/usage")[1]; self.assertGreaterEqual(u["kinds"]["videos"][0], 18 << 20); self.assertEqual(u["kinds"]["videos"][1], 3)
        self.assertEqual({x["path"] for x in u["big"]}, {"shared/Films/x.mp4", "shared/Films/Old/y.mp4", "shared/Films/z.pdf"}); self.assertEqual([x["path"] for x in u["old"]], ["shared/Films/z.pdf"]); self.assertNotIn("secret", json.dumps(u)); self.assertEqual(u["people"][0][0], "bob")
        f = self.J("GET", "/usage/folder?path=shared/Films")[1]; self.assertEqual([(i["name"], i["files"]) for i in f["items"]], [("Files in this folder", 2), ("Old", 1)]); self.assertEqual(sum(i["size"] for i in f["items"]), f["size"]); self.assertEqual(sum(i["size"] for i in self.J("GET", "/usage/folder?path=")[1]["items"]), self.J("GET", "/usage/folder?path=")[1]["size"])
        for p in ("homes/bob", "mine/../bob", "shared/nope", "apps", "../etc"): self.assertEqual(self.J("GET", "/usage/folder?path=" + p)[0], 404, p)
        self.J("POST", "/usage/copies"); self.until(lambda: not st.busy and st.twice.exists()); c = self.J("GET", "/usage/copies")[1]; self.assertEqual([g["files"] for g in c["groups"]], [["shared/Films/Old/y.mp4", "shared/Films/x.mp4"]]); self.assertEqual(c["waste"], 6 << 20); (self.files / "Films/x.mp4").unlink(); self.assertEqual(self.J("GET", "/usage/copies")[1]["groups"], [])
    def test_waking_frees_the_address(self):
        import inspect, gate
        t = inspect.getsource(gate.Gate.release); self.assertLess(t.index("shutdown(socket.SHUT_RDWR)"), t.index("d[0].close()"))  # only Linux shows the difference: without it a sleeping app never wakes

class Stations(Files):
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None
    J = Caring.J
    def test_names(self):
        sort = self.mod["video"].all.__globals__["sort"]; X = lambda name, folder="", size=1 << 30: sort({"name": name, "folder": folder, "size": size})
        for name, want in {"The.Big.Film.2019.1080p.BluRay.x264": ("The Big Film", 2019), "2001 A Space Odyssey (1968)": ("2001 A Space Odyssey", 1968), "Up": ("Up", 0), "Blade Runner 2049 (2017) [4K]": ("Blade Runner 2049", 2017)}.items(): r = X(name); self.assertEqual((r["what"], r["label"], r["year"]), ("film", *want), name)
        for name, folder, want in (("My.Show.S02E11.The.End.720p.WEB", "", ("My Show", 2, 11, "The End")), ("my show 1x05", "", ("my show", 1, 5, "")), ("S01E03", "Good Show/Season 1", ("Good Show", 1, 3, "")), ("03 - Pilot", "Good Show/Season 4", ("Good Show", 4, 3, "03 - Pilot"))): r = X(name, folder); self.assertEqual((r["what"], r["show"], r["season"], r["episode"], r["label"]), ("episode", *want), name)
        for name in ("IMG_2031", "VID_20240101_120000", "20240101_120000", "GOPR0034 1"): self.assertEqual(X(name)["what"], "home", name)
        self.assertEqual(X("birthday", size=9 << 20)["what"], "home")
    def test_video_station(self):
        d = self.files / "Series/Cats/Season 1"; d.mkdir(parents=True); [(d / f"Cats S01E0{i}.mp4").write_bytes(b"x" * i) for i in (1, 2, 3)]; (d.parent / "tvshow.nfo").write_text("<tvshow><title>Cats &amp; co</title><plot>About <b>cats</b></plot><genre>Fun</genre></tvshow>"); (d.parent / "poster.jpg").write_bytes(b"\xff\xd8\xffP"); (self.files / "A Film (2001).mkv").write_bytes(b"x"); (self.files / "A Film (2001).nfo").write_text("<movie><plot>Hm</plot><rating>7.5</rating></movie>")
        v = self.J("GET", "/video?fresh=1", "bob")[1]; self.assertEqual([(s["label"], s["episodes"]) for s in v["shows"]], [("Cats", 3)]); self.assertEqual([(f["label"], f["play"]) for f in v["films"]], [("A Film", True)]); i = v["shows"][0]["id"]; first = v["shows"][0]["next"]["path"]
        s = self.J("GET", "/video/show/" + i, "bob")[1]; self.assertEqual((s["about"]["title"], s["about"]["plot"], s["next"]["episode"]), ("Cats & co", "About cats", 1)); self.assertEqual(self.J("GET", "/video/show/nope", "bob")[0], 404); self.assertEqual(self.J("GET", "/video/about?path=" + urllib.parse.quote("shared/A Film (2001).mkv"), "bob")[1]["about"], {"plot": "Hm", "rating": "7.5"})
        self.assertEqual(self.J("POST", "/video/seen", "bob", paths=[first], on=True)[0], 200); v = self.J("GET", "/video", "bob")[1]; self.assertEqual((v["shows"][0]["seen"], v["shows"][0]["next"]["episode"], [x["episode"] for x in v["going"]]), (1, 2, [2])); self.assertEqual(self.J("GET", "/video", "ann")[1]["shows"][0]["seen"], 0); self.J("POST", "/video/seen", "bob", paths=[first], on=False); self.assertEqual(self.J("GET", "/video", "bob")[1]["shows"][0]["seen"], 0)
        get = lambda q: urllib.request.urlopen(urllib.request.Request(self.url + "/video/poster?" + urllib.parse.urlencode(q), headers={"Authorization": "Bearer " + self.t["bob"]})).read(); self.assertEqual(get({"path": first, "show": 1}), b"\xff\xd8\xffP"); self.assertEqual(get({"path": first}), b""); self.assertEqual(self.J("GET", "/video/poster?path=shared/../private/token", "bob")[0], 400)
    def test_audio_station(self):
        d = self.files / "Music"; d.mkdir(); [(d / f"{n}.mp3").write_bytes(id3((b"TIT2", b"\3" + n.encode()), (b"TPE1", b"\3" + a))) for n, a in (("one", b"Ann"), ("two", b"ann"), ("three", b"Bob"))]; (d / "one.lrc").write_text("[ti:x]\n[00:12.50]Second\n[00:01.00][00:20.00]Chorus\n"); (d / "two.txt").write_text("Just\nwords")
        self.until(lambda: len(self.J("GET", "/audio/artists?fresh=1", "bob")[1]["artists"]) == 2); a = self.J("GET", "/audio/artists", "bob")[1]["artists"]; self.assertEqual([(x["name"].lower(), x["songs"]) for x in a], [("ann", 2), ("bob", 1)]); self.assertEqual(len(self.J("GET", "/audio/artist?name=ANN", "bob")[1]["items"]), 2)
        for _ in range(2): self.assertEqual(self.J("POST", "/audio/played", "bob", path="shared/Music/one.mp3")[0], 200)
        self.J("POST", "/audio/played", "bob", path="shared/Music/two.mp3"); h = self.J("GET", "/audio", "bob")[1]; self.assertEqual(({x["path"][13:] for x in h["last"]}, [(x["title"], x["times"]) for x in h["most"]], h["count"]), ({"one.mp3", "two.mp3"}, [("one", 2)], 3)); self.assertEqual(self.J("GET", "/audio", "ann")[1]["last"], [])
        mix = lambda k: {x["title"] for x in self.J("GET", "/audio/mix?kind=" + k, "bob")[1]["items"]}; self.assertEqual((mix("all"), mix("most"), mix("forgotten"), mix("favourites")), ({"one", "two", "three"}, {"one"}, {"three"}, set())); self.assertEqual(self.J("GET", "/audio/mix?kind=x", "bob")[0], 404); self.assertEqual(self.J("POST", "/audio/played", "bob", path="shared/nope.mp3")[0], 404)
        w = lambda n: self.J("GET", f"/audio/lyrics?path=shared/Music/{n}.mp3", "bob")[1]["lines"]; self.assertEqual((w("one"), w("two"), w("three")), ([[1.0, "Chorus"], [12.5, "Second"], [20.0, "Chorus"]], [[None, "Just"], [None, "words"]], []))

class Networks(Files):
    test_basics = test_paths_cannot_escape = test_private_spaces = test_trash = test_move_copy_search = test_disk_full_and_usb = test_big_uploads_are_exact = test_cut_short_and_failed_writes = test_downloads = None
    J = Caring.J
    def test_tailscale(self):
        self.assertEqual(self.J("GET", "/mesh/tailscale", "bob")[0], 403); self.assertEqual(self.J("GET", "/mesh/tailscale")[0], 409); self.assertEqual(self.J("GET", "/mesh/vpn")[0], 404); self.J("POST", "/extras/tailscale/on"); self.assertEqual(self.J("GET", "/mesh/tailscale")[1]["state"], "login"); self.assertEqual(self.J("POST", "/mesh/tailscale/login")[1]["state"], "running")
        self.assertEqual(self.J("POST", "/mesh/tailscale/home", on="yes")[0], 400); self.assertEqual(self.J("POST", "/mesh/tailscale/home", on=True)[0], 200); s = json.loads((self.data / "private/extras.json").read_text())["tailscale"]; self.assertTrue(s["home"] and s["net"]); self.J("POST", "/mesh/tailscale/leave"); self.assertEqual(self.box.done[-2:], ["extra-off-tailscale", "mesh-forget-tailscale"])
    def test_tailscale_on_the_box(self):
        calls = []; status = {"BackendState": "NeedsLogin", "AuthURL": "https://login.tailscale.com/a/1234", "Self": {"TailscaleIPs": None}}
        def ts(*a, **k): calls.append(a); return json.dumps(status) if a[0] == "status" else ""
        with mock.patch.multiple(helper, tailscale=ts, settings=lambda: {"tailscale": {"home": True, "net": "192.168.1.0/24"}}):
            self.assertEqual(helper.tailscale_login()["login"], status["AuthURL"]); self.assertIn("--advertise-routes=192.168.1.0/24", calls[0]); status.update(AuthURL="javascript:alert(1)"); self.assertEqual(helper.tailscale_status()["login"], "")
            status.update(BackendState="Running", Self={"TailscaleIPs": ["100.1.2.3"], "DNSName": "voidcloud.x.ts.net."}, Peer={"a": {"HostName": "phone", "OS": "iOS", "Online": True, "TailscaleIPs": ["100.1.2.4"]}}); r = helper.tailscale_status(); self.assertEqual((r["state"], r["addresses"], r["name"], r["devices"][0]["name"]), ("running", ["100.1.2.3"], "voidcloud.x.ts.net", "phone"))
        for net in ("8.8.8.0/24", "x --ssh"):
            with mock.patch.multiple(helper, tailscale=ts, settings=lambda: {"tailscale": {"home": True, "net": net}}): self.assertRaises((helper.Fail, ValueError), helper.tailscale_login)
    def test_netbird(self):
        self.J("POST", "/extras/netbird/on")
        for bad in ({"server": "http://x.org"}, {"server": "https://x.org\nNB_X=1"}, {"key": "short"}, {"key": "a" * 30 + "\nX=1"}): self.assertEqual(self.J("PUT", "/mesh/netbird", **bad)[0], 400, bad)
        self.assertEqual(self.J("PUT", "/mesh/netbird", server="https://nb.example.org", key="A1B2-" * 6 + "XY")[0], 200); self.assertNotIn("A1B2", (self.data / "private/extras.json").read_text()); self.box.unit_log = lambda u, n=100: b"Please do the SSO login\nhttps://login.netbird.io/activate?user_code=ABCD-EFGH\n"; self.assertEqual(self.J("GET", "/mesh/netbird")[1]["login"], "https://login.netbird.io/activate?user_code=ABCD-EFGH")
        self.box.unit_log = lambda u, n=100: b"https://login.netbird.io/activate?user_code=ABCD-EFGH\nConnected\n"; self.assertEqual(self.J("GET", "/mesh/netbird")[1]["state"], "running")
        with tempfile.TemporaryDirectory() as t, mock.patch.multiple(helper, ETC=Path(t), settings=lambda: {"netbird": {"server": "https://nb.example.org", "key": "K" * 36}}): helper.configure("netbird"); f = Path(t) / "netbird.env"; self.assertEqual((f.read_text(), f.stat().st_mode & 0o777), (f"NB_HOSTNAME=voidcloud\nNB_MANAGEMENT_URL=https://nb.example.org\nNB_SETUP_KEY={'K' * 36}\n", 0o600))
    def test_fetching(self):
        """Signature keys come with VoidCloud, and only the program itself is kept."""
        for name, (url, _, key, _) in helper.OTHERS.items(): self.assertTrue(url.startswith("https://")); self.assertGreater((P / "server/keys" / key).stat().st_size, 1000)
        with tempfile.TemporaryDirectory() as t:
            t, real, done = Path(t), helper.Path, []
            def run(*a, **k):
                if a[0] == "dpkg": return "armhf\n"
                out = Path(a[3]); (out / "usr/bin").mkdir(parents=True); (out / "usr/bin/netbird").write_bytes(b"ELF"); (out / "postinst").write_text("no")
            def apt(*a): done.append(a); a[-2] == "download" and Path("netbird_0.85.2_armhf.deb").write_bytes(b"x")
            here = os.getcwd()
            try:
                with mock.patch.multiple(helper, run=run, apt=apt, save=lambda *a: None, PROGRAMS=t / "opt", Path=lambda p="", *a: real(str(p).replace("/var/cache", str(t / "cache")), *a)): helper.fetch("netbird")
            finally: os.chdir(here)
            self.assertEqual({f.name for f in (t / "opt/netbird").iterdir()}, {"netbird", "version"}); self.assertEqual((t / "opt/netbird/version").read_text(), "0.85.2"); self.assertFalse((t / "cache/voidcloud-extras/netbird").exists()); self.assertIn("APT::Update::Error-Mode=any", done[0])

class Store(unittest.TestCase):
    """The apps come from GitHub. Here a small server plays GitHub."""
    def pack(self, files, links=()):
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w:gz") as t:
            for n, d in files.items(): i = tarfile.TarInfo("apps-main/" + n); d = d.encode(); i.size = len(d); t.addfile(i, io.BytesIO(d))
            for n in links: i = tarfile.TarInfo("apps-main/" + n); i.type, i.linkname = tarfile.SYMTYPE, "/etc/passwd"; t.addfile(i)
        return b.getvalue()
    def test_store(self):
        import shelf; from http.server import BaseHTTPRequestHandler, HTTPServer; good = {"apps.json": '{"needs": "1.0", "front": ["a", 5], "shelves": [["x", "X", ["a", {}]], "bad", [1, 2, 3]]}', "kit/kit.py": "k", "a/voidcloud.json": '{"version": 1}', "a/main.py": "1"}; now = {"body": self.pack(good), "tag": '"1"', "code": 200}; seen = []
        class H(BaseHTTPRequestHandler):
            def do_GET(s):
                seen.append(s.headers.get("If-None-Match")); same = now["code"] == 200 and seen[-1] == now["tag"]; b = b"" if same else now["body"]; s.send_response(304 if same else now["code"]); s.send_header("ETag", now["tag"]); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
            def log_message(s, *a): pass
        web = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=web.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as t, mock.patch.object(shelf, "SOURCE", f"http://127.0.0.1:{web.server_port}/"), mock.patch.dict(os.environ, {"VOIDCLOUD_APPS": ""}), mock.patch("builtins.print"):
            f = Path(t) / "shelf"; s = shelf.Shelf(f); self.assertFalse(s.ready); look = lambda: (setattr(s, "tried", -1e9), s.fresh(wait=True, age=0), s.error)[2]; v = lambda: json.loads((f / "apps/a/voidcloud.json").read_text())["version"]
            now["code"] = 500; self.assertIn("500", look()); self.assertFalse(s.ready); now["code"] = 200
            self.assertEqual(look(), ""); self.assertTrue(s.ready); self.assertEqual(s.plan(), {"shelves": [["x", "X", ["a"]]], "front": ["a"]}); self.assertEqual(look(), ""); self.assertEqual(seen, [None, None, '"1"'])  # not sent twice
            n = len(seen); s.fresh(wait=True, age=3600); self.assertEqual(len(seen), n)  # looked a moment ago
            two = {**good, "a/voidcloud.json": '{"version": 2}'}; bad = {"cut": self.pack(two)[:-60], "no archive": b"hello", "not the apps": self.pack({"a/main.py": "1"}), "damaged": self.pack({**two, "a/voidcloud.json": "{"}), "too new": self.pack({**two, "apps.json": '{"needs": "99.1"}'})}
            for why, body in bad.items(): now.update(body=body, tag='"x"'); self.assertTrue(look(), why); self.assertEqual(v(), 1, why)
            self.assertIn("99.1", s.error); now["body"] = self.pack({**two, "../../evil": "1", "a/../../evil": "1", ".github/x": "1", "a/b/deep": "1", "README.md": "1"}, ["a/link"]); self.assertEqual(look(), ""); self.assertEqual(v(), 2)
            self.assertEqual(sorted(x.relative_to(f).as_posix() for x in Path(t).rglob("*") if x.is_file()), ["apps/a/main.py", "apps/a/voidcloud.json", "apps/apps.json", "apps/kit/kit.py", "etag"])
            with mock.patch.object(shelf, "MOST", 10): now["tag"] = '"y"'; self.assertIn("too big", look())
            with mock.patch.object(shelf, "SOURCE", "http://127.0.0.1:1/"): self.assertIn("internet", look()); self.assertEqual(v(), 2)
            (f / "apps").rename(f / "old"); (f / "new-1").mkdir(); s = shelf.Shelf(f); self.assertTrue(s.ready); self.assertEqual(sorted(p.name for p in f.iterdir()), ["apps", "etag"])  # the power went in the middle
        web.shutdown(); web.server_close()

if __name__ == "__main__": unittest.main()
