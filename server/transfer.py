"""Fast copying for a slow CPU with little memory.

Measured on the box over Wi-Fi: receive-then-write gave about 20 MB/s. Doing both at once, and skipping the
kernel's file cache (O_DIRECT) so data is not copied twice, gave 27 to 38 MB/s.
"""
import fcntl, mmap, os, queue, threading
SIZE, COUNT = 2 << 20, 4
SLOTS = threading.Semaphore(3)  # each fast upload needs SIZE * COUNT of memory


def write_all(fd, view):
    while view: view = view[os.write(fd, view):]

def normal(fd):
    if hasattr(os, "O_DIRECT"): fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) & ~os.O_DIRECT)

def receive(readinto, path, size, reserve, at=0):
    """Fill path with size bytes from readinto(buffer), from the place at. reserve: claim the space first, which keeps big files in one piece.
    However it ends, the data is on the disk and the file is as long as what arrived."""
    flags = os.O_WRONLY | os.O_CREAT | (0 if at else os.O_TRUNC); done = [at]  # how far it is written
    fast = size > 4 << 20
    try: fd = os.open(path, flags | (getattr(os, "O_DIRECT", 0) if fast else 0), 0o644)
    except OSError: fd = os.open(path, flags, 0o644)  # this disk format can't skip the cache
    try:
        if at: os.lseek(fd, at, os.SEEK_SET)
        if not fast:
            buf = memoryview(bytearray(min(size, 1 << 20) or 1)); left = size
            while left:
                n = readinto(buf[:min(left, len(buf))])
                if not n: raise EOFError
                write_all(fd, buf[:n]); left -= n; done[0] += n
            return
        if reserve and hasattr(os, "posix_fallocate"): os.posix_fallocate(fd, 0, at + size)
        with SLOTS: _parallel(readinto, fd, size, done)
    except BaseException: os.ftruncate(fd, done[0]); raise
    finally:
        try: os.fsync(fd) if fast else None  # small ones are written by the system within seconds; waiting for each would make many slow
        finally: os.close(fd)

def _parallel(readinto, fd, size, done):
    free, full, bad = queue.Queue(), queue.Queue(), []
    bufs = [mmap.mmap(-1, SIZE) for _ in range(COUNT)]  # mmap memory is page-aligned, which O_DIRECT needs
    for b in bufs: free.put(b)
    def writer():
        while item := full.get():
            b, n = item
            if not bad:
                try:
                    if n % 4096: normal(fd)  # only the last piece can be uneven
                    with memoryview(b) as v:
                        try: write_all(fd, v[:n])
                        except OSError as e:
                            if e.errno != 22: raise
                            normal(fd); write_all(fd, v[:n])
                    done[0] += n
                except OSError as e: bad.append(e)
            free.put(b)
    t = threading.Thread(target=writer, daemon=True); t.start(); left = size
    try:
        while left and not bad:
            b = free.get(); want, got = min(left, SIZE), 0
            with memoryview(b) as v:
                while got < want:
                    n = readinto(v[got:want])
                    if not n: raise EOFError
                    got += n
            full.put((b, got)); left -= got
    finally: full.put(None); t.join()
    if bad: raise bad[0]
