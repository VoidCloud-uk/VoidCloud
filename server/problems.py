"""What went wrong, in one place: errors in VoidCloud itself, in the page, in apps and in copies. Shown on the System page."""
import errno, re, threading, time, traceback
import store

WORDS = {errno.ENOSPC: (507, "the disk is full. Empty the trash or delete something, then try again"), errno.EDQUOT: (507, "the disk is full"),
         errno.EIO: (500, "the drive could not read or write that. Its cable may be loose, or it is wearing out. Look at the Disks page"),
         errno.EROFS: (500, "this drive can only be read, not changed. If it is a USB drive, eject it, check it on a computer, and plug it in again"),
         errno.EFBIG: (413, "that file is too big for this drive. FAT32 drives hold files up to 4 GB. Format it as exFAT on a computer to fit bigger ones"),
         errno.ENAMETOOLONG: (400, "that name is too long"), errno.EINVAL: (400, "this drive doesn't allow that name. Leave out signs such as : ? * < > |"),
         errno.ENOENT: (404, "that is gone. It was moved or deleted, or its drive was unplugged"), errno.ENODEV: (404, "that drive was unplugged"), errno.ENXIO: (404, "that drive was unplugged"), errno.ENOTCONN: (404, "that drive was unplugged"),
         errno.EACCES: (403, "the box is not allowed to touch that"), errno.EPERM: (403, "the box is not allowed to touch that"),
         errno.EBUSY: (409, "something is still using that. Wait a moment and try again"), errno.ENOTEMPTY: (409, "that folder is not empty any more. Try again"), errno.EEXIST: (409, "that name is already used"),
         errno.ENOTDIR: (404, "that is gone. It was moved or deleted"), errno.EISDIR: (400, "that is a folder"), errno.ENOMEM: (503, "the box is short of memory. Turn off an app you don't need"), errno.EMFILE: (503, "the box is very busy. Try again in a moment")}
EXPECTED = {errno.ENOSPC, errno.EDQUOT, errno.ENAMETOOLONG, errno.ENOENT, errno.EEXIST, errno.EINVAL, errno.EFBIG, errno.EBUSY, errno.ENOTDIR, errno.EISDIR, errno.ENOTEMPTY}  # someone can do something about these at once: nothing to write down

def words(e):
    """An error of the system as (code, plain words)."""
    if isinstance(e, OSError) and e.errno in WORDS: return WORDS[e.errno]
    if isinstance(e, MemoryError): return WORDS[errno.ENOMEM]
    return 500, "something went wrong. It was written down under System, Problems"
def trace(e): return "".join(traceback.format_exception(type(e), e, e.__traceback__))[-3000:]


class Problems:
    MOST = 60
    def __init__(self, file): self.file, self.lock, self.saved, self.late = file, threading.Lock(), -1e9, None; self.list = [p for p in store.load(file, []) if isinstance(p, dict) and {"id", "where", "text", "at", "first", "times"} <= set(p)]
    def add(self, where, text, detail=""):
        """The same problem again only counts up."""
        text, detail = str(text)[:400], str(detail)[-3000:]; key = f"{where}|{re.sub(r'[0-9]+', '#', text)}"; now = int(time.time())
        with self.lock:
            old = next((p for p in self.list if p.get("key") == key), None)
            if old: self.list.remove(old); old.update(at=now, times=old["times"] + 1, text=text, detail=detail or old.get("detail", "")); self.list.append(old)
            else: self.list.append({"id": f"{time.time_ns():x}", "key": key, "where": str(where)[:80], "text": text, "detail": detail, "first": now, "at": now, "times": 1}); self.list = self.list[-self.MOST:]
            if time.monotonic() - self.saved > 20: self.write()
            elif not self.late: self.late = threading.Timer(20, self.flush); self.late.daemon = True; self.late.start()  # many at once must not wear on the disk
    def caught(self, where, e):
        if isinstance(e, OSError) and e.errno in EXPECTED: return print(f"{where}: {e!r}"[:500], flush=True)
        print(f"{where}: {trace(e)}", flush=True); self.add(where, words(e)[1] if isinstance(e, OSError) and e.errno in WORDS else f"{type(e).__name__}: {e}", trace(e))
    def write(self):
        self.saved = time.monotonic()
        try: store.save(self.file, self.list, False)
        except OSError as e: print("could not write down a problem:", e, flush=True)
    def flush(self):
        with self.lock:
            if self.late: self.late.cancel(); self.late = None
            self.write()
    def clear(self, one=""):
        with self.lock: self.list = [p for p in self.list if one and p["id"] != one]; self.write()
    def show(self): return [{k: v for k, v in p.items() if k != "key"} for p in self.list[::-1]]
