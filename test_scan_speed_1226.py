"""12-26 (a buyer: "heaps slow"): scan pages are read many at once and in order, and a busy reader is asked again."""
import threading
import time
import urllib.error

import pymupdf

import app

doc = pymupdf.open()
for k in range(40):
    p = doc.new_page()
    p.insert_text((72, 90), f"Page number {k} has a few plain words on it for the reader to find.")
live, most, lock, full = 0, 0, threading.Lock(), threading.Event()


def slow(img, lang):
    global live, most
    with lock:
        live += 1
        most = max(most, live)
        if live >= 12:
            full.set()
    full.wait(30)  # nobody answers until 12 pages are being read together, however slow this computer is
    with lock:
        live -= 1
    return "read %d" % len(img)


pages = app.layer_scan_pages(doc, "en", drive=slow)
assert len(pages) == 40 and most >= 12, most

# pages come back in their own order, whichever finishes first
order = iter(range(40))
seen = {}


def uneven(img, lang):
    with lock:
        k = next(order)
    time.sleep(0.05 * (k % 3))
    return seen.setdefault(img, f"The reader saw picture number {k} here.")


got = [x for x, _ in app.layer_scan_pages(doc, "en", drive=uneven)]
assert [int(x.split("number ")[1].split()[0]) for x in got] == list(range(40)), got[:5]

# a reader that says "too many requests" twice is asked a third time, after a pause
naps, calls = [], []
app.time = type("T", (), {"sleep": staticmethod(naps.append), "time": staticmethod(time.time)})
real = app.urllib.request.urlopen


def busy(req, *a, **k):
    calls.append(1)
    if len(calls) < 3:
        raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
    import io
    return io.BytesIO(b'{"choices":[{"finish_reason":"stop","message":{"content":"All of the page."}}]}')


app.urllib.request.urlopen = busy
try:
    assert app._sharp_page(b"x", "en") == "All of the page."
finally:
    app.urllib.request.urlopen, app.time = real, time
assert len(naps) == 2 and naps[0] >= 3 and naps[1] >= 10, naps
print("ok: scan speed")
