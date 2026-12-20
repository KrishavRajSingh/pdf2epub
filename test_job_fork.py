"""Each background book converts in its own forked process (12-20, OtFXAR/NSbV1T worker deaths).

A book that holds the GIL for minutes, crashes or hangs must fail alone: the worker stays responsive,
the job file says what happened. Run: python3 test_job_fork.py
"""
import json, os, signal, tempfile, threading, time

os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["JOB_DIR"] = tempfile.mkdtemp()
import app as pdf2epub
from fastapi import HTTPException
from fastapi.responses import Response

pdf2epub.RESEND_KEY = ""
pdf2epub._send_mail = lambda *a, **k: ("", "")


def run(work, limit=120):
    jid = "t" + os.urandom(12).hex()
    pdf2epub.FREE_JOB_LIMIT = limit
    pdf2epub.JOB_FORK = True
    pdf2epub._job_write(jid, state="queued", paid=False)
    pdf2epub._job_run(jid, work)
    s = json.loads((pdf2epub.JOB_DIR / f"{jid}.json").read_text())
    leftovers = [p.name for p in pdf2epub.JOB_DIR.glob(f"{jid}.*") if p.suffix in (".res", ".out", ".tmp")]
    assert not leftovers, leftovers
    return jid, s


def main():
    # a good book: the EPUB bytes and the cap header come back through the parent
    jid, s = run(lambda: Response(b"EPUB" * 1000, headers={"X-Cap": "ocr:40"}))
    assert s["state"] == "done" and s["cap"] == "ocr:40", s
    assert (pdf2epub.JOB_DIR / f"{jid}.epub").read_bytes() == b"EPUB" * 1000

    # a refused book keeps its status and message
    def refuse():
        raise HTTPException(402, "scanned PDF - the whole book is $5")
    _, s = run(refuse)
    assert s["state"] == "error" and s["status"] == 402 and "$5" in s["detail"], s

    # a crash, a kill (segfault, OOM) and a hang fail that book only
    err = os.dup(2)
    os.dup2(os.open(os.devnull, os.O_WRONLY), 2)  # the crash's traceback is expected
    try:
        _, s = run(lambda: 1 / 0)
    finally:
        os.dup2(err, 2)
    assert s["state"] == "error" and s["status"] == 500 and "converter failed" in s["detail"], s
    _, s = run(lambda: os.kill(os.getpid(), signal.SIGKILL))
    assert s["state"] == "error" and s["status"] == 500 and "converter failed" in s["detail"], s
    t0 = time.time()
    _, s = run(lambda: time.sleep(60), limit=2)
    assert time.time() - t0 < 10, "the stuck book was not stopped at its limit"
    assert s["state"] == "error" and "too long" in s["detail"], s

    # the real bug: native code holding the GIL. In the worker it froze every thread (uvicorn's health ping
    # too); in the child the worker's threads keep running.
    gaps, stop = [], threading.Event()

    def tick():
        last = time.monotonic()
        while not stop.is_set():
            time.sleep(0.05)
            now = time.monotonic()
            gaps.append(now - last)
            last = now
    t = threading.Thread(target=tick, daemon=True)
    t.start()
    t0 = time.monotonic()
    _, s = run(lambda: (sum(range(150_000_000)), Response(b"x"))[1])
    held = time.monotonic() - t0
    stop.set()
    t.join()
    assert s["state"] == "done", s
    assert held > 1 and max(gaps) < 0.5, f"worker froze {max(gaps):.2f}s while the book held the GIL {held:.1f}s"
    # a real upload as a background job: the whole converter runs in the child, the page polls the parent
    import pymupdf
    from fastapi.testclient import TestClient
    doc = pymupdf.open()
    for head in ("Chapter One", "Chapter Two"):
        page = doc.new_page()
        page.insert_text((72, 120), head, fontsize=22)
        page.insert_textbox(pymupdf.Rect(72, 150, 520, 420), "A plain paragraph of the sample book. " * 8, fontsize=11)
    raw = doc.tobytes()
    doc.close()
    c = TestClient(pdf2epub.app)
    r = c.post("/convert", files={"f": ("fork.pdf", raw, "application/pdf")}, headers={"x-job": "1"})
    assert r.status_code == 202, (r.status_code, r.text[:200])
    jid = r.json()["job"]
    for _ in range(600):
        st = c.get(f"/job/{jid}").json()
        if st["state"] not in ("queued", "running"):
            break
        time.sleep(0.1)
    assert st["state"] == "done", st
    epub = c.get(f"/job/{jid}/epub")
    assert epub.status_code == 200 and epub.content[:2] == b"PK" and b"Chapter Two" in __import__("zipfile").ZipFile(
        __import__("io").BytesIO(epub.content)).read("EPUB/nav.xhtml"), epub.status_code
    print(f"ok: book held the GIL {held:.1f}s, worker's longest pause {max(gaps):.2f}s")


if __name__ == "__main__":
    main()
