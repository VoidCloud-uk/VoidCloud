#!/usr/bin/env python3
"""Start the app in the current directory (runs inside the app's sandbox). VoidCloud also asks plan() how an upload would start."""
import hashlib, json, os, re, shlex, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__)); NODE = ["node", "--max-old-space-size=96"]
RUNTIMES = {".py": ["python3", "-u"], ".js": NODE, ".mjs": NODE, ".cjs": NODE, ".sh": ["sh"], ".pl": ["perl"]}
NAMES, PAGES = ("app", "server", "run", "start", "bot", "wsgi", "__main__", "index"), ("dist", "build", "public", "www", "site", "_site", "out", "docs", "html", "htdocs")
PACKAGES = ".voidcloud-packages"  # in the app's data folder

class NoPlan(Exception): pass

def text(p, limit=400_000):
    try:
        with open(p, encoding="utf-8", errors="replace") as f: return f.read(limit)
    except OSError: return ""
def table(p):
    try: d = json.loads(text(p))
    except ValueError: return None
    return d if isinstance(d, dict) else None
def program(p):
    """A finished program, not a script."""
    try:
        with open(p, "rb") as f: return f.read(4) == b"\x7fELF"
    except OSError: return False
def shell(line): return ["sh", "-c", "exec " + line if not re.search(r"[;&|]", line) else line]

def plan(at=".", start=""):
    """(command, what it is in words). start: what someone typed in as the start command."""
    has = lambda n: os.path.isfile(os.path.join(at, n)); read = lambda n: text(os.path.join(at, n)); files = sorted(f for f in os.listdir(at) if has(f) and not f.startswith("."))
    if start: return shell(start), "Your start command"
    if has("voidcloud.json"):
        d = table(os.path.join(at, "voidcloud.json"))
        if d is None: raise NoPlan("voidcloud.json can't be read. It has a typing mistake, such as a missing comma")
        run = d.get("run")
        if isinstance(run, str) and run.strip(): return shell(run), "Started by voidcloud.json"
        if run is not None:
            if not (isinstance(run, list) and run and all(isinstance(x, str) for x in run)): raise NoPlan('voidcloud.json needs "run": ["command", "argument"]')
            return run, "Started by voidcloud.json"
    if has("main"): return ["./main"], "A program"
    for end, kind in ((".py", "Python"), (".js", "Node.js"), (".mjs", "Node.js"), (".sh", "Shell script"), (".pl", "Perl")):
        if has("main" + end): return python(at, "main.py", read) if end == ".py" else (RUNTIMES[end] + ["main" + end], f"{kind}, from main{end}")
    if m := re.search(r"^web:\s*(.+)$", read("Procfile"), re.M): return shell(m[1].strip()), "Started by its Procfile"
    if has("package.json") and (d := table(os.path.join(at, "package.json"))) is not None:
        go = d["scripts"].get("start") if isinstance(d.get("scripts"), dict) else None; first = d.get("main")
        if isinstance(go, str) and go.strip(): return shell(go), "Node.js, from package.json"
        for f in (first, "server.js", "app.js", "index.js"):
            if isinstance(f, str) and has(f) and ".." not in f: return NODE + [f], f"Node.js, from {f}"
    if has("manage.py") and "django" in read("manage.py").lower(): return ["sh", "-c", 'python3 manage.py migrate --noinput; exec python3 manage.py runserver --noreload "127.0.0.1:$PORT"'], "Django"
    for n in NAMES:
        if has(n + ".py"): return python(at, n + ".py", read)
    if has("index.html") and not has("package.json"): return static("."), "Web pages"
    for n in NAMES:
        for end in (".js", ".mjs", ".cjs", ".sh", ".pl"):
            if has(n + end): return RUNTIMES[end] + [n + end], f"{'Node.js' if 'js' in end else 'Perl' if end == '.pl' else 'Shell script'}, from {n + end}"
    for d in PAGES:
        if has(d + "/index.html"): return static(d), f"Web pages, from the folder {d}"
    built = [f for f in files if program(os.path.join(at, f))]
    if len(built) == 1: return ["./" + built[0]], f"The program {built[0]}"
    code = [f for f in files if os.path.splitext(f)[1] in RUNTIMES and not re.match(r"(setup|conftest|test_.*|.*_test|.*\.config|.*\.test)\.\w+$", f)]
    if len(code) == 1: f = code[0]; return python(at, f, read) if f.endswith(".py") else (RUNTIMES[os.path.splitext(f)[1]] + [f], f"The file {f}")
    pages = [f for f in files if f.lower().endswith((".html", ".htm"))]
    if len(pages) == 1 and not code: return static("."), "Web pages"
    if code: raise NoPlan(f"it isn't clear which file starts it: {', '.join(code[:6])}. Name one of them main{os.path.splitext(code[0])[1]}, or fill in the start command")
    if has("Dockerfile") or has("docker-compose.yml") or has("compose.yml"): raise NoPlan("this project is made for Docker, which is too big for this box. If it has a normal way to start, fill in the start command")
    hint = {"go.mod": "Go", "Cargo.toml": "Rust", "pom.xml": "Java", "build.gradle": "Java", "CMakeLists.txt": "C++", "Makefile": "C"}
    for f, lang in hint.items():
        if has(f): raise NoPlan(f"this is {lang} source code, which has to be built first. Build it for Linux and this kind of processor, and upload the finished program")
    raise NoPlan("nothing here can be started. " + (f"It has {', '.join(files[:6])}{' and more' if len(files) > 6 else ''}. " if files else "") + "Include a main.py, main.js, main.sh or index.html")

def python(at, f, read):
    """Web frameworks that need a server in front of them get it."""
    code, mod = read(f), os.path.splitext(f)[0]
    if m := re.search(r"^(\w+)\s*(?::\s*\w+\s*)?=\s*(?:fastapi\.)?(FastAPI|Starlette|Quart)\(", code, re.M):
        if "uvicorn.run(" not in code and not re.search(rf"\b{m[1]}\.run\(", code): return ["sh", "-c", f'exec python3 -m uvicorn {mod}:{m[1]} --host 127.0.0.1 --port "$PORT"'], f"{m[2]}, from {f}"
    if m := re.search(r"^(\w+)\s*=\s*(?:flask\.)?Flask\(", code, re.M):
        if not re.search(r"\.run\(|serve\(|make_server\(", code): return ["sh", "-c", f'exec python3 -m flask --app {mod}:{m[1]} run --host 127.0.0.1 --port "$PORT"'], f"Flask, from {f}"
        return ["python3", "-u", f], f"Flask, from {f}"
    if re.search(r"^\s*import streamlit|^\s*from streamlit", code, re.M): raise NoPlan("Streamlit is too big for this box")
    return ["python3", "-u", f], f"Python, from {f}"
def static(folder): return ["python3", os.path.join(HERE, "shim/pages.py"), folder]  # plain web pages

def needs(at="."):
    """Packages it asks for: ("python", its requirements.txt) or ("node", their names)"""
    if os.environ.get("VOIDCLOUD_PACKAGES") or any(l.strip() and not l.strip().startswith("#") for l in text(os.path.join(at, "requirements.txt")).splitlines()): return "python"
    d = table(os.path.join(at, "package.json")) or {}
    if isinstance(d.get("dependencies"), dict) and d["dependencies"] and not os.path.isdir(os.path.join(at, "node_modules")): return "node"
    return ""

def packages(data, more=""):
    """What requirements.txt lists, and what someone added by hand, put into the app's own data folder. Only finished packages: building them would take this box hours."""
    at, wish = os.path.join(data, PACKAGES), text("requirements.txt"); more = more.split(); mark = hashlib.sha256((sys.version + wish + "|".join(more)).encode()).hexdigest()
    if text(os.path.join(at, ".done")) == mark: return at
    import importlib.util, subprocess
    if not importlib.util.find_spec("pip"): sys.exit("pip is not installed on this box")
    busy, new, tmp = os.path.join(data, ".voidcloud-doing"), at + "-new", os.path.join(data, ".voidcloud-tmp")
    with open(busy, "w") as f: f.write("Getting the packages it needs")
    try:
        for d in (new, tmp): shutil.rmtree(d, True); os.makedirs(d)
        print("Getting the packages it needs. This can take some minutes the first time.", flush=True)
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--no-input", "--disable-pip-version-check", "--no-cache-dir", "--no-compile", "--progress-bar", "off", "--only-binary", ":all:", "--prefer-binary", "--extra-index-url", "https://www.piwheels.org/simple", "--target", new, *(["-r", "requirements.txt"] if wish else []), *(["--", *more] if more else [])], env={**os.environ, "TMPDIR": tmp, "HOME": tmp})  # piwheels: ready-made packages for small ARM computers
        if r.returncode: sys.exit("The packages could not be installed")
        with open(os.path.join(new, ".done"), "w") as f: f.write(mark)
        shutil.rmtree(at, True); os.rename(new, at); print("The packages are ready", flush=True); return at
    finally:
        for d in (new, tmp): shutil.rmtree(d, True)
        os.path.exists(busy) and os.unlink(busy)

def knows_port():
    """Does the code read the PORT variable itself?"""
    n = 0
    for d, dirs, files in os.walk("."):
        dirs[:] = [x for x in dirs if x not in ("node_modules", "venv", "tests", "test") and not x.startswith(".")]
        for f in files:
            if f == "voidcloud.json" or f.endswith((".py", ".js", ".mjs", ".cjs", ".ts")):
                n += 1
                if n > 300: return False
                if re.search(r"(environ|getenv|env)\b[^\n]{0,24}\bPORT\b|\$\{?PORT\b", text(os.path.join(d, f))): return True
    return False

def ready_made(cmd):
    """The apps that come with VoidCloud need nothing special, so they run in this same Python. Starting a second one takes this box most of a second."""
    return cmd == ["python3", "-u", "main.py"] and os.path.isfile("kit.py") and "The shared base of the ready-made apps" in text("kit.py", 400) and not needs()
def run_here():
    import runpy
    sys.path.insert(0, os.getcwd()); sys.argv = ["main.py"]; sys.dont_write_bytecode = True
    for out in (sys.stdout, sys.stderr): out.reconfigure(line_buffering=True)
    runpy.run_path("main.py", run_name="__main__")

def main():
    env = os.environ; data = env.get("DATA_DIR", "."); start = env.pop("VOIDCLOUD_START", "")
    try: cmd, _ = plan(".", start)
    except NoPlan as e: sys.exit(str(e))
    # Programs keep things in the home folder. An app has none, so that is its data folder.
    env["HOME"] = data; env.setdefault("HOST", "127.0.0.1"); env.setdefault("NODE_ENV", "production"); paths = [os.path.join(HERE, "shim")]
    if ready_made(cmd): os.environ["PYTHONUNBUFFERED"] = os.environ["PYTHONDONTWRITEBYTECODE"] = "1"; return run_here()
    need = needs()
    if need == "python": paths.append(packages(data, env.pop("VOIDCLOUD_PACKAGES", ""))); env["PATH"] = os.path.join(paths[-1], "bin") + ":" + env.get("PATH", "")
    if need == "node": print("package.json lists packages, but there is no node_modules folder", flush=True)
    if os.path.isdir("node_modules/.bin"): env["PATH"] = os.path.abspath("node_modules/.bin") + ":" + env.get("PATH", "")
    if "$PORT" not in " ".join(cmd) and not knows_port():  # it has a port of its own in the code: the shim gives it the right one
        env["VOIDCLOUD_SHIM"] = "1"; env["NODE_OPTIONS"] = f"--require={os.path.join(HERE, 'shim/shim.cjs')}"
    env["PYTHONPATH"] = ":".join(paths + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])); env["PYTHONUNBUFFERED"] = "1"; env["PYTHONDONTWRITEBYTECODE"] = "1"
    if not shutil.which(cmd[0]): sys.exit(f"{cmd[0]} is not installed on this box (or is not executable)")
    if cmd[0] == "sh" and "sh" == os.path.basename(cmd[0]) and len(cmd) == 3 and (m := re.match(r"(?:exec )?(node|npm|npx|php|ruby|java|deno|bun)\b", cmd[2])) and not shutil.which(m[1]): sys.exit(f"{m[1]} is not installed on this box (or is not executable)")
    try: os.execvp(cmd[0], cmd)
    except OSError as e: sys.exit(f"cannot start {cmd[0]}: {e.strerror} (programs must be built for Linux on this kind of processor, {os.uname().machine})")
if __name__ == "__main__": main()
