"""Work on a book's pages in a few helper processes, in page order.

12-26 (Linda, 418-page scan, 13 min: "heaps slow"): PyMuPDF holds the GIL, so threads cannot draw pages side by
side; getting a page ready costs ~1 s of processor and a 400-page scan spent 6-8 min of it on one core of four.
The helpers are forks: they have the open book already and leave each answer in a file. A page a helper did not
deliver (crash, out of memory, an error) is done here, so the result is the same with or without them."""
import os
import pickle
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pymupdf

HELPERS = 3
ROOM = 2500  # MB that must stay free on the server; each helper may take ~400
STUCK = 120  # seconds without an answer before the page is done here


def _helpers() -> int:
    """How many helpers there is memory for now. Linux only: macOS frameworks are not fork-safe (see JOB_FORK)."""
    if not sys.platform.startswith("linux") or os.environ.get("PAGE_HELPERS") == "0":
        return 0
    try:
        free = next(int(ln.split()[1]) // 1024 for ln in open("/proc/meminfo") if ln.startswith("MemAvailable"))
    except (OSError, StopIteration, ValueError):
        return 0
    return max(0, min(HELPERS, (free - ROOM) // 400))


def _child(fn, todo, out: Path, parent: int):
    try:
        for i in todo:
            if os.getppid() != parent:
                break  # the job is gone
            try:
                data = pickle.dumps(fn(i))
                (out / f"{i}.tmp").write_bytes(data)
                (out / f"{i}.tmp").rename(out / str(i))
            except OSError:
                break  # the folder is gone or the disk is full
            except Exception:
                pass  # done again by the job, which meets the same error where it can be handled
            pymupdf.TOOLS.store_shrink(100)
    finally:
        os._exit(0)


def each(doc, fn, n: int, helpers: int | None = None):
    """An iterator over fn(0), fn(1), ... fn(n - 1). The helpers start now, before the caller starts any thread."""
    h = _helpers() if helpers is None else helpers
    # a book opened from a path shares its file position with a fork, so both would read the wrong bytes
    if h < 1 or n < 8 or not getattr(doc, "stream", None):
        return (fn(i) for i in range(n))
    out, pids, me = Path(tempfile.mkdtemp(prefix="pages-")), {}, os.getpid()
    try:
        for k in range(h):
            pid = os.fork()
            if pid == 0:
                _child(fn, range(k, n, h), out, me)
            pids[k] = pid
    except OSError:
        pass  # no room for one more process: its pages are done here
    return _collect(fn, n, h, out, pids)


def _gone(pids: dict, k: int) -> bool:
    if k in pids:
        try:
            if os.waitpid(pids[k], os.WNOHANG)[0]:
                del pids[k]
        except ChildProcessError:
            del pids[k]
    return k not in pids


def _stop(pid: int):
    try:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    except OSError:
        pass


def _collect(fn, n, h, out, pids):
    try:
        for i in range(n):
            f, end = out / str(i), time.monotonic() + STUCK
            while not f.exists() and not _gone(pids, i % h) and time.monotonic() < end:
                if any((out / str(j)).exists() for j in range(i + h, min(n, i + 3 * h + 1), h)):
                    break  # the helper is past this page: it met an error there
                time.sleep(0.01)
            if time.monotonic() >= end and i % h in pids:
                _stop(pids.pop(i % h))  # it hangs: the rest of its pages are done here too
            try:
                got = pickle.loads(f.read_bytes())
                f.unlink()
            except Exception:
                got = fn(i)
            yield got
    finally:
        for pid in pids.values():
            _stop(pid)
        shutil.rmtree(out, ignore_errors=True)
