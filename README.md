# VoidCloud

Your own cloud at home: files, photos, music and films, apps, backups and a network drive, on one simple web page.
It runs on any computer with Debian: a PC, a Raspberry Pi, or an old WD My Cloud with 256 MB of memory, which it was made for.
Python standard library and plain JavaScript only: no packages to install, no build step.

## Get it

**On an empty drive:** the [installer](https://github.com/VoidCloud-uk/installer) has files for PCs, Raspberry Pis and the first WD My Cloud. Write one to a drive, start from it, open the page.

**On a computer that has Linux:** you need Debian 12 or newer, or a system made from it such as Ubuntu 22.04 or Raspberry Pi OS, and port 80 must be free. Run this on that computer:

    curl -fsSL https://raw.githubusercontent.com/VoidCloud-uk/VoidCloud/main/get.sh | sudo sh

It shows a link at the end. Open it in your browser and make your account. That is all.

- **Updates** come by themselves, at night. If a new version doesn't start, the one before comes back. System, Updates has a button to do it right away, and a switch to turn it off. The makers sign every version, and boxes refuse anything else.
- **Your files** are in `/srv/data/voidcloud`. To keep them on another drive, mount it at `/srv/data` before you install.
- **Forgot your password?** `sudo voidcloud link` on that computer gives you a new way in.
- **Take it off again:** `sudo voidcloud remove`. Your files stay.
- **What it touches:** its own folders, its own services and its own firewall rules, which let only your home network in. Docker, web servers on other ports and the rest of your firewall stay as they are.
- **What only a My Cloud has:** the status light.

## What runs on it

VoidCloud looks at the memory and the processor, and offers what they can carry.

| Computer | For example |
|---|---|
| 256 MB, such as an old My Cloud | Files, photos, music, films, network drive, torrents, VPN, ad blocker, light Minecraft, FreshRSS, Kanboard, a terminal |
| 1 GB and up | Gitea, Node-RED, OctoPrint, Zigbee2MQTT |
| 2 GB and up | Jellyfin, Minecraft with Paper, Terraria, Factorio, VS Code, Stirling PDF |
| 4 GB and up | Valheim, whole Linux systems in virtual machines |
| 12 GB and up | Palworld |

Apps can use what is plugged into USB: Zigbee sticks, 3D printers, cameras and other serial devices. You choose which app gets which.

## The projects

| Project | What |
|---|---|
| [VoidCloud](https://github.com/VoidCloud-uk/VoidCloud) | The system itself. You are here |
| [apps](https://github.com/VoidCloud-uk/apps) | The ready-made apps. Every box gets its store from there |
| [installer](https://github.com/VoidCloud-uk/installer) | Files that put VoidCloud on an empty drive |
| [case](https://github.com/VoidCloud-uk/case) | A 3D-printed case |

To work on it, keep the apps next to `server/`, because the demo and the tests use them:

    git clone https://github.com/VoidCloud-uk/VoidCloud
    cd VoidCloud
    git clone https://github.com/VoidCloud-uk/apps
    python3 tests/demo.py

## For developers

A push to `main` runs every test, also on fresh Debian and Ubuntu computers. To give a version to everyone: raise `server/VERSION`, write in `server/NEWS.json` what is new, push, and run `python3 tools/release.py`. It signs the version, and every VoidCloud gets it from GitHub by itself.

## More

- [How to add a feature or an app](docs/MODULES.md)
- [What is where in the code](docs/FILES.md)
- [Security: who can see and do what](docs/SECURITY.md)

## Licence

[MIT](LICENSE).
