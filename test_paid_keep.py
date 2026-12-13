"""12-13 (user "ok"): the mailed "Your EPUB is ready" link worked once and died an hour after the book was done,
in the container's /tmp that a deploy wipes; a buyer reading it the next morning had to upload a 758-page scan
again (an hour). A paid book is now kept 7 days on the data volume and the link serves it as often as asked.

Run: python3 test_paid_keep.py
"""
import os, tempfile, time
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["JOB_DIR"] = tempfile.mkdtemp()
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app


class Resp:
    def __init__(self, body=b"PK epub"):
        self.body, self.headers = body, {}


def run(jid, cid):
    (app.JOB_DIR / f"{jid}.json").write_text('{"state": "queued"}')
    (app.JOB_DIR / f"{jid}.name").write_text("Treasury.pdf")
    app._job_run(jid, lambda: Resp(), email="", name="Treasury.pdf", cid=cid)


def kept_and_served():
    paid, free = "P" * 24, "F" * 24
    run(paid, "75c63fb6")
    run(free, "")
    assert (app.KEEP_DIR / f"{paid}.epub").exists(), "FAIL paid book not kept"
    assert not (app.KEEP_DIR / f"{free}.epub").exists(), "FAIL free book kept"
    for ext in ("epub", "name", "json"):  # a deploy wiped /tmp
        (app.JOB_DIR / f"{paid}.{ext}").unlink(missing_ok=True)
    for _ in range(3):
        r = app.job_file(paid)
        assert Path(r.path).read_bytes() == b"PK epub" and "Treasury" in r.headers["content-disposition"], "FAIL served"
    try:
        app.job_file(free + "x")
        raise AssertionError("FAIL unknown job served")
    except app.HTTPException as e:
        assert e.status_code == 404
    old = time.time() - 8 * 86400
    os.utime(app.KEEP_DIR / f"{paid}.epub", (old, old))
    app._job_sweep()
    assert not (app.KEEP_DIR / f"{paid}.epub").exists(), "FAIL kept past 7 days"
    print("ok a paid book is kept 7 days and its link works again and again, even after /tmp is wiped")


if __name__ == "__main__":
    kept_and_served()
