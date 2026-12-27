# Adding a module

A module is one feature: a Python file for the work and a JavaScript file for its page. VoidCloud finds both by name and adds the page to the menu.

    cp examples/module/notes.py server/modules/
    cp examples/module/notes.js server/web/pages/
    python3 tests/demo.py       try it on your computer

If a module has a mistake that stops it loading, the others keep working and the page says which one failed.

## The Python side

```python
from core import Error, Module, route

class Notes(Module):
    title, order = "Notes", 50              # menu text and position. page = False hides it

    def start(self):                        # runs once
        self.file = self.data / "notes.txt" # self.data is /srv/data/voidcloud

    @route("GET", "/notes")
    def read(self, req):
        return {"text": self.file.read_text() if self.file.exists() else ""}

    @route("POST", "/notes/{name}/done")    # {name} is passed as an argument
    def done(self, req, name):
        if name != "today": raise Error(404, "no such note")
        return {"ok": True}
```

- Addresses of your own scripts and styles get `?v=...` by themselves, so browsers keep them until they change. Write them as `"/pages/notes.js"`, in one piece.
- Return a dict (JSON), bytes (text) or `core.Download(path)`. Give `Download` a list of paths to send them as one .zip.
- `req.get("key")` reads `?key=value`. `req.save_file(path)` stores an upload the fast way.
- Use `core.safe_path()` on any path that comes from a user.
- `alerts(self, user)` can return things for "Needs attention" on the overview: `[{"level": "bad", "text": "...", "page": "notes"}]`.
- `kept(self)` can return folders your module needs, as `{path: why}`. Files then refuses to delete, move or rename them.
- `people_changed(self)` is called after someone's account was removed, so you can forget what you stored about them.
- `closing(self)` is called when the box shuts down or VoidCloud restarts.
- `self.cloud.note("Notes was tidied")` adds a line to "What happened".
- Routes are for admins only. Add `access="user"` for anyone logged in, or `access="public"` for no login at all. Set `access = "user"` on the class to show its page to members.
- `req.user.name` and `req.user.admin` say who is asking. `req.json()` reads JSON that was sent.
- System commands go in `box.py`, with a harmless version in `Demo`. VoidCloud itself runs locked down, so anything that needs full rights must be a new fixed action in `helper.py`, started with `self.box.job("action")`.

## The page

```js
import { api, head, section, item, button, ask, note } from "/ui.js";

export default async function (view, ctx) {
  view.append(head(ctx.title, button("Save", async () => { await api("POST", "/notes/today/done"); note("Saved"); }, "main")));
}
```

| Piece | Use |
|---|---|
| `head(title, ...buttons)`, `section(title, ...)` | Page title and groups |
| `item(name, ...)`, `empty(text)`, `num(text)`, `state("running")` | Lists |
| `button(text, fn, "main", "Saving")` | Switches off while `fn` runs and shows errors. The last text adds a progress bar |
| `await work("Copying", async step => { step(0.5, "Halfway") })` | A progress bar. `step(null)` when nobody knows how far it is |
| `await live("/notes", draw)` | Draws the last known answer at once, then again if the new one differs |
| `ctx.on("uploaded", fn)` | Runs `fn` after an upload, while your page is open |
| `pictures(ctx).add(box, item)`, `look`, `watch`, `play` | From `/player.js`: small pictures, and opening photos, videos and music |
| `cast(item)`, `queue(songs)`, `cover(box, song)`, `press("play", "Play", fn)` | Also from `/player.js`: play on a TV, play next, a song's cover, a button with only an icon |
| `detail("More options", ...)` | A part that starts closed |
| `await ask("Delete it?", "Delete")` | Confirmation, or a text question with a third argument |
| `stat(...)`, `meter(part)`, `chart(title)`, `output()` | Numbers, bars, a line over time, log text |
| `ring(...)`, `panel(title, ...)`, `toggle(...)` | A round gauge, a box with a heading, an on/off switch |
| `note("Moved", false, ["Undo", fn])` | A message with a button |
| `menu(event, items)`, `dots(label, () => items)` | A menu next to a button or the mouse, from `/menu.js`. An item is `{ text, icon, run, href, danger }`, and `null` draws a line |
| `upload(path, file, progress)` | Upload; `progress(bytes)` is called as it goes |
| `popup(title, content, [buttons])` | A window over the page |
| `session.user`, `session.admin` | Who is logged in |
| `ctx.every(ms, fn)` | Repeat while the page is open and visible |
| `ctx.path` | What follows the page name in the address, e.g. `#/notes/today` |

Put text on the page with these pieces or `textContent`, never `innerHTML`.

Override `files_changed()` if your module remembers something about people's files.

Set `group = "box"` in the module to list its page under "Manage the box".

Add an icon for the menu in `server/web/icons.js`, under the module's name.

# Adding a ready-made app

The ready-made apps are a project of their own, [apps](https://github.com/VoidCloud-uk/apps). Each is a folder with three files:

- `voidcloud.json`: `title`, `about`, `version` and `settings`. Raise `version` when you change the app, and installed copies offer an update. `machines`: only if the app runs on some computers only, such as `["armv7"]`. The others are `arm64` and `x86_64`.
- `main.py`: the server part, using `kit.py`.
- `app.js`: the page, using the same pieces as above from `/kit/ui.js`.

```python
from kit import App, Store, text
app, names = App("Guests"), Store("names.json", [])

@app.on("GET", "/names")
def all(r): return {"names": names.value}

@app.on("POST", "/names")
def add(r):
    with names: names.value.append(text(r.json(), "name")); names.save(); return {"ok": True}

app.run()
```

What the store says about it stands in `"store"` in the same `voidcloud.json`: `points` (short lines), and if they fit `by`, `web`, `needs` and `memory`. Add the app to a shelf in `apps.json`. Boxes find it within six hours, or when someone opens Add an app. Raise `"needs"` in `apps.json` if an app needs a newer VoidCloud: older boxes then keep the apps they have.

For something from the internet, use `fetch(url)` or `fetch_all(url)` from `kit`: they refuse addresses inside the home network. Return `Stream(fetch(url))` to pass on sound while it arrives.

Add `"sleep": true` to `voidcloud.json` if the app has nothing to do while nobody looks at it. When memory runs short, it is stopped after 15 quiet minutes and started again by the next visitor, so save everything before you answer. `push("text")` from `kit` sends a phone alert to the address in the setting `PUSH_URL`.

To show something on the home page, call `glance([{"text": "Bins out", "day": "2026-12-31", "time": "18:30"}])` whenever it changes, for example with `names.after = my_function`, which runs after every save. It works while the app sleeps. `kit.py` lists the other fields.

### Who is there

Nobody reaches an app directly. VoidCloud answers on its address, checks the login, and passes the request on to the port in `PORT` (the public one plus 10000). So an app needs no login of its own.

- `"access"` in `voidcloud.json` says who may open the app at first: `"people"` (everyone with an account, the default), `"admins"` or `"public"`. An admin can change it on the app's page.
- With `kit`, `r.user` is the name of the visitor ("" for a stranger in a public app) and `r.admin` is true for admins.
- Your own code gets the headers `X-VoidCloud-User` and `X-VoidCloud-Admin` (1 or 0) if `voidcloud.json` has `"user": true`, or if an admin turns on "Tell the app who is using it". A browser can't fake them, because VoidCloud removes them first. Before you trust them, compare `X-VoidCloud-Key` with the environment variable `VOIDCLOUD_KEY`: another app on the box doesn't know it.
- `"home": "/manage"` is the page that opens in VoidCloud. `"private": "/manage"` is a part of a public app that still needs a login.
- Apps are shown in a frame. A ready-made app that plays sound goes on playing when people open another page, and other apps are closed then.

### Projects that were not made for VoidCloud

`plan()` in `server/launch.py` finds out how an upload starts, in this order: the start command someone typed in, `"run"` in `voidcloud.json` (a line or a list), `main` or `main.py/.js/.mjs/.sh/.pl`, the `web:` line of a `Procfile`, `package.json`, Django's `manage.py`, `app.py`, `server.py`, `run.py` and the like, `index.html` (also in `dist`, `build`, `public`), a finished program, or the only code file there is. Flask and FastAPI apps without a server of their own get one.

- **Port**: listen on the number in `PORT`. If the code has a fixed port instead, the files in `server/shim/` give it the right one without a change to the code (Python and Node.js).
- **Python packages**: those in `requirements.txt`, and those added on the app's page, are put into the app's data folder at the first start. Only finished packages from pypi.org and piwheels.org are used, because building them would take this box hours.
- **Node.js** and the tool for Python packages are installed when someone presses the button. Upload `node_modules` with your project: the box doesn't run npm.
- `"icon"` and `"color"` (1 to 8) in `voidcloud.json` choose how the app looks. The names of the icons are in `LOOKS` in `server/web/icons.js`. Someone can change both under Picture and colour.
- `DATA_DIR` and `HOME` are the folder where the app may save things.
- `SHARED_DIR` is there if an admin chose a folder under Settings, Your files. The app can read everything in that folder of Shared, and change nothing. It restarts when the choice changes.
- The code before the last update is kept. "Go back" on the app's page swaps the two.

### When something goes wrong

Raise `Error(404, "no such note")` for what a person can understand and solve. Any other exception is written down under System, Problems, and the person sees a plain sentence. In work that runs in the background, call `self.cloud.problems.caught("Reading songs", e)`. Mistakes in a page are reported by themselves.

Save settings with `store.save(path, data)` and read them with `store.load(path, {})`: they survive a power cut, and a damaged file is replaced by the copy from before.

`"computer": {"memory": 1800, "cores": 2}` says what the app needs, in MB and processor cores. Weaker computers show it on a shelf of its own and don't install it. `"usb": "serial"` (or `camera`, `printer`, `sound`, `input`) says that it uses something in the USB port: an admin chooses which, and the app gets it as `USB_DEVICE`. `"kvm": true` lets it use the processor's help for virtual machines.

A game server needs little of its own: `kit/game.py` and `kit/game.js` do the page, the settings, players, messages, copies and the port. See `apps/terraria/main.py`. Programs from other makers use `kit/official.py`, and `kit/front.py` if they can't be told who is there. A program with no login of its own listens on a socket in the app's folder, not on a port, so that other apps can't get at it.

`voidcloud.json` of a ready-made app may also have `"one": true` (it can be installed once), `"tool": "kiwix"` (a program from `TOOLS` in `apps.py` and `helper.py` that the box installs first, by itself) and `"reads": "Music"` (a folder of Shared it may read from the start, if that folder is there).

### Ports of its own

A web page needs nothing: it goes through `PORT`. An app that speaks something else, such as a game server, lists its ports, and VoidCloud opens them in the firewall while the app runs:

```json
{"ports": [{"port": 27015, "protocol": "udp", "name": "The game", "outside": true}]}
```

- `outside` is for the internet. `false` (or left out): only the home network. `true`: also the internet, whenever the app runs. `"ask"`: the app decides while it runs, by writing `{"outside": ["27015/udp"]}` to `ports.json` in `DATA_DIR` (`kit.outside("27015/udp")` does it).
- VoidCloud then also asks the router, over UPnP, and keeps asking, because routers forget. It closes everything when the app stops or is deleted.
- An app you uploaded yourself only gets its ports open to the internet after an admin allows it once, on the app's settings page. Ready-made apps may from the start, and an admin can forbid it there.
- Ports go from 1024 to 65535. Ones VoidCloud uses itself, such as 9000 to 9099, are refused, and the page says so. An app can have 8. The first app that has a port keeps it.
- Nobody logs in to VoidCloud on such a port. The app has to keep strangers out itself.
- The app hears how it went in the header `X-VoidCloud-Ports` (`r.ports` in the kit).

An app can hand part of its addresses to another program it runs: `@app.through("/read")` on a function that returns `Through(port)`. See `wiki` in the apps project. Several parts can also share one app, as in `household`.

Any app you upload can have settings too: list them in its `voidcloud.json`, and read them as environment variables.

```json
{"title": "Weather", "settings": [{"key": "CITY", "label": "City", "default": "London"}, {"key": "API_KEY", "label": "Key", "type": "password", "required": true}]}
```

### Programs that log in

`"clients": true` in `voidcloud.json` lets other programs in, such as a phone's calendar: with the person's name and an app password (My account), sent as `Authorization: Basic`. The gate checks it and takes it out, so the app sees the same headers as for the page. App passwords open such apps and `/dav/` only, never VoidCloud's own API.

In an app made with `kit`, `@app.programs(lambda method, path: path.startswith("/dav/"))` marks a function `(h, path, user, admin)` that answers such programs. Return a `Reply(body, kind, code, headers)`. See `calendar` and `books` in the apps project.

The tests of the calendar need Radicale. On a computer without it they are skipped; put the folder with the `radicale` package in `PYTHONPATH` to run them.
