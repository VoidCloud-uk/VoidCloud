# What is where

| Path | What |
|---|---|
| `server/core.py` | Web server, login, module loader |
| `server/box.py` | Everything that touches the operating system, plus a demo stand-in |
| `server/accounts.py` | People, passwords and logins |
| `server/transfer.py` | Fast uploads for the slow CPU |
| `server/launch.py`, `server/shim/` | Finds out how an app starts, gets its packages, and gives it its port |
| `server/NEWS.json` | What is new in each version. Add to it together with `server/VERSION` |
| `server/places.py` | Starred and recent files of each person |
| `get.sh` | Puts VoidCloud on a computer |
| `server/releases.py` | Looks on GitHub for a new version of VoidCloud |
| `server/usb.py` | What is plugged in over USB and can be given to an app |
| `tools/release.py` | Signs a version and gives it to everyone |
| `examples/` | A small app and a small module to start from |
| `server/drives.py` | Names of drives, and which ones the computer needs itself |
| `server/firewall.nft` | The firewall rules on any computer but a My Cloud |
| `server/voidcloud.sh` | The `voidcloud` command on the computer |
| `server/shelf.py` | The store: gets the apps from GitHub and keeps the last good copy |
| `server/modules/safety.py` | Daily copies of people and settings, update checks, drive tests and the check-up |
| `server/store.py` | Settings files that survive a power cut |
| `server/problems.py` | The list of what went wrong, in plain words |
| `server/bus.py` | Asks systemd what is running, without starting a program each time |
| `server/tags.py` | Song title, artist, album and cover from music files |
| `server/mdns.py` | Makes `http://voidcloud.local` work, and Macs find the box |
| `server/gate.py` | Stands in front of every app: checks the VoidCloud login, wakes the app and tells it who is there |
| `server/blocker.py` | The ad blocker: a small DNS server |
| `server/curve.py`, `server/upnp.py` | Keys for the VPN, and asking the router to open its port |
| `server/memory.sh` | Squeezes idle memory so more fits |
| `server/helper.py` | The only code with full rights: a fixed list of actions |
| `server/modules/` | One Python file per feature |
| `server/web/ui.js` | Shared UI kit: buttons, lists, charts, dialogs |
| `server/web/care.js`, `storage.js`, `mesh.js` | Status light and alerts, what fills the drive, and Tailscale and NetBird |
| `server/keys/` | The public keys that prove Tailscale and NetBird come from their makers |
| `server/web/player.js` | Video and music player, photo viewer, Play on TV |
| `server/web/pages/` | One JavaScript file per page |
| `server/web/extras.js`, `homenet.js`, `qr.js` | The pages of the big apps, the VPN and the ad blocker |
| `server/voidapp@.service` | The sandbox every app runs in |
| `server/voidcloud-*.service` | How the network drive, torrents, TV streaming, VPN, ad blocker, Tailscale and NetBird run |
| `server/install.sh` | Runs on the box. Puts the old version back if the new one doesn't start |
| `tests/onbox.py` | Tries an installed VoidCloud. GitHub runs it on Debian and Ubuntu, on PC and ARM, after every change |
| `tests/` | `sh tests/run.sh`, and `python3 tests/demo.py` to try the page on your computer |
