"""Names of drives, the same on every kind of computer: sda1 on a USB or SATA drive, nvme0n1p1 on an SSD, mmcblk0p1 on a memory card."""
import re

DRIVE = r"(?:sd[a-z]|vd[a-z]|nvme\d{1,2}n\d{1,2}|mmcblk\d{1,2})"
PART = r"(?:(?:sd|vd)[a-z]\d{0,2}|(?:nvme\d{1,2}n\d{1,2}|mmcblk\d{1,2})(?:p\d{1,3})?)"


def whole(part):
    """sda1 -> sda, nvme0n1p2 -> nvme0n1"""
    return re.match(DRIVE, part)[0]
def tree(d):
    yield d
    for c in d.get("children") or []: yield from tree(c)
def places(d): return [m for m in d.get("mountpoints") or [] if m]
def needed(d, files):
    """Does the computer itself use this drive? Then nothing here may eject or open it. files: the folder where USB drives are opened.
    So a drive counts as yours only if it is a plain one, and not in use anywhere else."""
    return any(x.get("type") not in ("disk", "part") or any(not m.startswith(f"{files}/") for m in places(x)) for x in tree(d))
