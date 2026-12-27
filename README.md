# VoidCloud

Your own cloud at home: files, photos, music and films, apps, backups and a network drive, on one simple web page.
It runs on any computer with Debian: a PC, a Raspberry Pi, or an old WD My Cloud with 256 MB of memory, which it was made for.
Python standard library and plain JavaScript only: no packages to install, no build step.

## Put it on a computer

You need Debian 12 or newer, or a system made from it such as Ubuntu 22.04 or Raspberry Pi OS, and port 80 must be free. Run this on that computer:

    curl -fsSL https://raw.githubusercontent.com/VoidCloud-uk/VoidCloud/main/get.sh | sudo sh

It shows a link at the end. Open it in your browser and make your account. That is all.

- **Updates** come by themselves, at night. If a new version doesn't start, the one before comes back. System, Updates has a button to do it right away, and a switch to turn it off. The makers sign every version, and boxes refuse anything else.
- **Your files** are in `/srv/data/voidcloud`. To keep them on another drive, mount it at `/srv/data` before you install.
- **Forgot your password?** `sudo voidcloud link` on that computer gives you a new way in.
- **Take it off again:** `sudo voidcloud remove`. Your files stay.
- **What it touches:** its own folders, its own services and its own firewall rules, which let only your home network in. Docker, web servers on other ports and the rest of your firewall stay as they are.
- **What only a My Cloud has:** the status light. Minecraft is made for 32-bit ARM so far.

For a first-generation WD My Cloud, see [installer](https://github.com/VoidCloud-uk/installer).

## The projects

| Project | What |
|---|---|
| [VoidCloud](https://github.com/VoidCloud-uk/VoidCloud) | The system itself. You are here |
| [apps](https://github.com/VoidCloud-uk/apps) | The ready-made apps. Every box gets its store from there |
| [installer](https://github.com/VoidCloud-uk/installer) | Writes the system to a drive |
| [case](https://github.com/VoidCloud-uk/case) | A 3D-printed case |

To work on it, keep the apps next to `server/`, because the demo and the tests use them:

    git clone https://github.com/VoidCloud-uk/VoidCloud
    cd VoidCloud
    git clone https://github.com/VoidCloud-uk/apps
    python3 tests/demo.py

## For developers

A push to `main` runs every test, also on fresh Debian and Ubuntu computers. To give a version to everyone: raise `server/VERSION`, write in `server/NEWS.json` what is new, push, and run `python3 tools/release.py`. It signs the version, and every VoidCloud gets it from GitHub by itself.

## What is where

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

To add a feature, see [docs/MODULES.md](docs/MODULES.md).

## Security

- People log in with a name and password. Admins control everything; members only see their own files, the shared files and the overview.
- The first account is made with the link from the installer. If you forget the admin password, use `sudo voidcloud link` on the computer, and set a new one under My account.
- `/etc/voidcloud/token` holds the computer's own key, which has admin rights. Only root can read it.
- Private files are kept from other people on the page, but they are not encrypted. Whoever has the root password can read them.
- Apps open inside VoidCloud and use its login. There are no separate app passwords. Everyone with an account can open an app, unless you choose otherwise on its settings page: only admins, some people, or everyone on your network without a login. Cameras starts with admins only. Website shows its pages to everyone, and only admins change them.
- An app never gets your password or your login. VoidCloud tells ready-made apps the name of whoever is there, and tells your own apps only if you turn that on. Logging out ends the access to apps, too.
- A program that calls one of your own apps without a browser can't log in. Set that app to "Everyone on my network, without a login".
- The big apps (network drive, torrents, TV streaming) are Debian packages, installed only when you turn them on. Turning one off stops it and closes its firewall opening, but leaves it installed.
- The network drive uses everyone's VoidCloud name and password. Windows needs a weaker kind of scrambled copy of those passwords, which is kept in files only root can read, and only while the drive is on. That is one more reason to use a password you use nowhere else.
- Torrents is for admins, unless you open it to everyone with an account. It uses the VoidCloud login.
- TV streaming has no password. Everyone on your network can play what is in Shared/Media and Shared/Downloads, and nothing else. An admin can open all of Shared to TVs instead. Private files are never shown.
- Play on TV gives the TV an address that works without logging in, for that one file, that one TV and at most 12 hours. The box asks the network for players only when you press the button.
- Radio, Podcasts and Weather contact radio-browser.info, itunes.apple.com, open-meteo.com and the stations and podcasts you choose. They refuse addresses inside your home network.
- The store comes from github.com/VoidCloud-uk/apps, over https. The box looks there every six hours and when you open Add an app, and sends nothing about you. Whoever may change that project decides what the ready-made apps do, inside the sandbox every app runs in.
- An app you get from the internet is someone else's code. It runs in the same sandbox as every app.
- Files deleted over the network drive go to the trash too, except on USB drives.
- Time Machine backups can be opened only by the person they belong to. They are erased together with that account.
- The USB backup holds everyone's private files, unencrypted. The box keeps it hidden in Files, but whoever has the drive can read it.
- The box tells your home network its name (`voidcloud.local`), and that it has a web page and a network drive. With Time Machine on, that includes the names of the people using it.
- Share links work without logging in until they end. You can end them early under Files > Links.
- Deleted files stay in the trash for 30 days. USB drives have no trash.
- The page uses plain HTTP, so passwords are readable by anyone who can listen in on your network. Use a password you use nowhere else, and keep the box on your home network. Don't forward port 80 to the internet. System has a switch for that, see the next line.
- "Open VoidCloud from the internet" (System) is off at first. It serves the same pages on port 8443 with encryption, and asks your router to let that port in. The box makes the certificate itself, so browsers warn once per device: compare the fingerprint. "Test it" asks ifconfig.co to knock on that port. The box's own access key is refused there, apps don't open there, and after 40 wrong passwords an hour from the internet nobody can log in from there for a while. Whoever knows an admin's password can control the whole box, so use long ones.
- Apps run as an unprivileged user and can't see your files, other apps' files or the token. They can use your network, so only run code you trust.
- The VPN (WireGuard) lets the phones and laptops you add reach your home from anywhere. It needs one open port on your router, UDP 51820, which VoidCloud only asks for when you press the button, and closes again when you turn the VPN off. Strangers get no answer from it. A device's key is shown once and not kept. Remove a lost device on the VPN page.
- Tailscale and NetBird come from their makers' own package archives, checked against the keys in `server/keys/`, and only when you press Install. They run without rights on the box. Everyone in that network can reach the box, and with "whole home network" on, everything at home. Their makers' servers know which devices you have.
- Alerts on your phone go through ntfy.sh, your own server, or the ntfy app on this box. Anyone who knows the long random topic name can read them, so keep it to yourself.
- Storage shows other people's private files only as one total, never by name.
- The VPN can use DuckDNS to give your home a fixed name. That service then knows your home's internet address.
- The ad blocker sees the names of the sites your devices look up. It keeps counts, and the names it blocked most recently. Other names are passed to your router or the DNS service you choose, and not written down.
- Cameras keeps its recordings and the camera passwords on the box, in the app's own folder. Only admins can open it, unless you let others in. Phone alerts go through ntfy.sh or the address you choose, without pictures.
- Monitor sends the name of what went down to the alert address you choose.
- Apps that may sleep are only put to sleep when memory runs short. A sleeping app is stopped, and keeps its data. The first visitor who is allowed in wakes it.
- Minecraft runs Cuberite (cuberite.org, Apache licence), a light server that comes with the app. "Friends can join from outside" is on at first, see the next line. It never works without real Minecraft accounts, and never takes the port from another device. "Only real Minecraft accounts" asks Mojang's servers who a player is. Anyone at home can see who is playing, only admins can change things.
- Apps can ask for ports in their `voidcloud.json`. VoidCloud opens them for the home network while the app runs. For the internet it also asks your router, over UPnP: right away for ready-made apps, and for others only after an admin allows it on the app's settings page. Such a port has no VoidCloud login in front of it.
- Offline library gets its books from kiwix.org and its mirrors, over https, and shows them with Debian's kiwix-tools. Reading them asks nothing from the internet.
- Navidrome comes from its makers on GitHub, once, and is only used if it is exactly the file VoidCloud knows. It reads one folder of Shared and can't change it. The admin who opens it first manages it, and others get their own account in it by themselves.
- FreshRSS, Kanboard, DokuWiki and ntfy come from their makers, once, and are only used if they are exactly what VoidCloud knows (`kit/official.py` in the apps project). They see your VoidCloud name, not your password. FreshRSS contacts the sites you follow. For iPhones, ntfy tells ntfy.sh that a message came, but not what it says.
- Apps that left the store keep working and keep their data, until you delete them.
- An app you upload sees nothing of your files, until an admin lets it read one folder of Shared. It can never change anything there.
- The home page shows what is on today from Household, Minecraft and Monitor to everyone with an account. Everyone only sees what comes from apps they may open.
- An app sees a USB device only after an admin chose it for that app, and no other app sees it then. Hubs, drives, network cards and keyboards can't be chosen.
- Drives are never formatted. The system drive can't be ejected.
- One old drive is not a backup. Use the Backup page with a USB drive. It copies files, private files, apps, people and settings, but not trash or Mac backups. The copy of people holds scrambled passwords, the VPN's keys and the like. The same page puts things back: it never replaces or deletes what is on the box, and shows nobody other people's private files.
- Going back to an older copy of people and settings brings back the passwords from then, and logs everyone out. How it was just before is kept as a copy too.
