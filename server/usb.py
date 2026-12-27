"""What is plugged in over USB and can be given to an app: Zigbee and serial sticks, 3D printers, cameras, printers.
Not in the list: hubs, drives (Storage looks after those), network cards and keyboards."""
import os, re
from pathlib import Path

ROOT = Path("/sys/bus/usb/devices")
KINDS = (("tty", "serial"), ("video4linux", "camera"), ("usbmisc", "printer"), ("sound", "sound"), ("hidraw", "input"))
WORDS = {"serial": "Serial", "camera": "Camera", "printer": "Printer", "sound": "Sound", "input": "Input", "other": "USB device"}
KEY = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}:[\w.@-]{1,80}")


def text(p):
    try: return p.read_text(errors="replace").strip()
    except OSError: return ""
def name_in(folder): return next((l[8:] for l in text(folder / "uevent").splitlines() if l.startswith("DEVNAME=")), "")
def devices(root=None):
    """[{"id", "name", "kind", "nodes": ["/dev/ttyUSB0"], "raw": "/dev/bus/usb/001/004"}]. The id stays the same after unplugging."""
    root, out = root or ROOT, []
    for d in sorted(root.glob("[0-9]*-[0-9]*")):
        if ":" in d.name or text(d / "bDeviceClass") == "09": continue
        parts = list(d.glob(d.name + ":*")); classes = {text(p / "bInterfaceClass") for p in parts}
        if not parts or classes == {"08"} or any((p / "net").is_dir() for p in parts) or any(text(p / "bInterfaceClass") == "03" and text(p / "bInterfaceProtocol") == "01" for p in parts): continue
        nodes, kinds = [], set()
        for p in parts:
            for at, dirs, _ in os.walk(p):
                if at == str(p) or not (n := name_in(Path(at))) or not re.fullmatch(r"[\w/.-]{1,60}", n) or ".." in n: continue
                nodes.append("/dev/" + n); kinds |= {k for k_dir, k in KINDS if f"/{k_dir}/" in at + "/"}
        ids = f"{text(d / 'idVendor')}:{text(d / 'idProduct')}:" + (re.sub(r"[^\w.-]", "-", text(d / "serial"))[:60] or "@" + d.name)
        if not KEY.fullmatch(ids): continue
        kind = next((k for _, k in KINDS if k in kinds), "other"); raw = name_in(d)
        out.append({"id": ids, "name": re.sub(r"\s+", " ", f"{text(d / 'manufacturer')} {text(d / 'product')}").strip()[:80] or WORDS[kind], "kind": kind, "nodes": sorted(set(nodes)), "raw": "/dev/" + raw if re.fullmatch(r"bus/usb/\d+/\d+", raw) else ""})
    return out
def nodes(d): return d["nodes"] + ([d["raw"]] if d["raw"] else [])
def unit(paths, groups):
    """What systemd needs to know so that one app sees these, and nothing else in /dev."""
    return "# Written by VoidCloud: the USB devices this app may use\n[Service]\nPrivateDevices=no\nDevicePolicy=closed\n" + "".join(f"DeviceAllow={p} rw\n" for p in paths) + (f"SupplementaryGroups={' '.join(groups)}\n" if groups else "")
