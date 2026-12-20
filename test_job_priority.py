"""12-12 (user: "paid ones always on priority", "say it's running in the background, mail the book"):
Syaqir paid on 12-10, then waited ~30 min behind a Batch key's scans, and a worker that died took his book.

- paid books start before free ones; a key with nothing running beats a key that already has books in
- a paid book is mailed to the buyer's Polar email (the page says "you can close this tab")
- a free reader can attach an email to a running book
- a book whose worker died is marked, the page re-sends it (X-Retry-Of), and when nobody does, the reader
  gets a sorry-mail and we get an alert
- uvicorn no longer kills a worker after 5 s without a health answer

Run: python3 test_job_priority.py
"""
import json
import os
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("LOG_DIR", tempfile.mkdtemp())


class Resp:
    def __init__(self, body=b"PK epub"):
        self.body = body
        self.headers = {}


def main():
    from fastapi.testclient import TestClient
    import app as a

    a.JOB_FORK = False  # the gates below are in-memory and can't reach a forked book; test_job_fork.py covers fork
    tmp = Path(tempfile.mkdtemp())
    real = (a.JOB_DIR, a.RESEND_KEY, a._mail_link, a._send_mail, a._order_email, a.SHELF_KEYS)
    a.JOB_DIR = tmp
    mailed, sent = [], []
    a.RESEND_KEY = "test"
    a._mail_link = lambda jid, to, name: mailed.append((jid, to, name))
    a._send_mail = lambda to, subj, body: (sent.append((to, subj, body)) or ("test", ""))
    a._order_email = lambda cid: "buyer@example.com" if cid == "c" * 36 else ""
    try:
        # --- priority: block both runners, queue free then paid, release, record the order
        gate, order = threading.Event(), []
        started = threading.Semaphore(0)

        def blocker():
            started.release()
            gate.wait(10)
            return Resp()

        def rec(tag):
            def w():
                order.append(tag)
                return Resp()
            return w

        a._job_start(blocker, name="b1")
        a._job_start(blocker, name="b2")
        assert started.acquire(timeout=5) and started.acquire(timeout=5), "runners did not pick up the blockers"
        a._job_start(rec("free"), name="f")
        a._job_start(rec("batch-1"), name="k1", cid="c" * 36, owner="KEYA")
        a._job_start(rec("batch-2"), name="k2", cid="c" * 36, owner="KEYA")
        a._job_start(rec("other-buyer"), name="o", cid="d" * 36, owner="KEYB")
        # the other buyer (nothing running) jumps the batch's second book; free goes last. Checked on the
        # queue itself: with 2 runners the last two run side by side and can finish in either order (12-12,
        # failed 2 of 2 deploy runs under the full suite as [..., 'free', 'batch-2'] while the queue was right)
        queued = [args[3] for _, _, _, _, args in sorted(a._JOB_Q.queue)]
        assert queued == ["k1", "o", "k2", "f"], queued
        gate.set()
        for _ in range(100):
            if len(order) == 4:
                break
            time.sleep(0.05)
        # finish order is not checked: runner 1 can finish batch-1 and start batch-2 before runner 2 records
        # other-buyer (12-12: 1 in 6 local runs). The queue order above is the priority check.
        assert sorted(order) == ["batch-1", "batch-2", "free", "other-buyer"], order

        # --- a paid book is mailed to the buyer's Polar email, a free one without email is not
        mailed.clear()
        done = threading.Event()
        def w_done():
            return Resp()
        jp = a._job_start(w_done, name="paid.pdf", cid="c" * 36, owner="KEYA")
        jf = a._job_start(w_done, name="free.pdf")
        for _ in range(100):
            if json.loads((tmp / f"{jf}.json").read_text()).get("state") == "done" and \
               json.loads((tmp / f"{jp}.json").read_text()).get("state") == "done":
                break
            time.sleep(0.05)
        time.sleep(0.2)
        assert (jp, "buyer@example.com", "paid.pdf") in mailed, mailed
        assert not any(m[0] == jf for m in mailed), "free book without an email got mailed"

        # --- a free reader adds an email to a finished (or running) book
        c = TestClient(a.app)
        r = c.post(f"/job/{jf}/email", json={"email": "reader@example.com"})
        assert r.status_code == 200, r.text
        assert (tmp / f"{jf}.mail").read_text() == "reader@example.com"
        time.sleep(0.2)
        assert (jf, "reader@example.com", "free.pdf") in mailed, mailed
        assert c.post(f"/job/{jf}/email", json={"email": "nope"}).status_code == 400

        # --- a worker died mid-book: marked orphan, no mail while a tab could still re-send it
        jo = "o" * 24
        (tmp / f"{jo}.json").write_text(json.dumps({"t": time.time(), "state": "running", "paid": True,
                                                    "proc": "999999:x"}))
        (tmp / f"{jo}.name").write_text("big.pdf")
        (tmp / f"{jo}.cid").write_text("c" * 36)
        s = c.get(f"/job/{jo}").json()
        assert s["state"] == "error" and s["status"] == 503 and s["orphan"] == 1, s
        assert "restarted" in s["detail"]
        # nobody re-sent it: the reader gets a sorry-mail, we get an alert, only once
        sent.clear()
        a._orphan_mail(jo, json.loads((tmp / f"{jo}.json").read_text()))
        assert any(t == "buyer@example.com" and "screenshot" in b for t, _, b in sent), sent
        assert any(t == a.SHELF_MAIL and "PAID" in subj for t, subj, _ in sent), sent
        assert json.loads((tmp / f"{jo}.json").read_text()).get("mailed") == 1

        # --- the page re-sent it: the old job is marked retried, so the watcher never mails
        jr = "r" * 24
        (tmp / f"{jr}.json").write_text(json.dumps({"t": time.time(), "state": "error", "orphan": 1}))
        import pymupdf
        d = pymupdf.open()
        d.new_page().insert_text((72, 72), "Hello there. A short book.")
        r = c.post("/convert", files={"f": ("b.pdf", d.tobytes(), "application/pdf")},
                   headers={"x-job": "1", "x-retry-of": jr})
        assert r.status_code == 202, r.text
        assert json.loads((tmp / f"{jr}.json").read_text())["state"] == "retried"

        # --- a key maps to the checkout it was minted for (manual keys map to nothing)
        kf = tmp / "keys.txt"
        kf.write_text(f"{'e' * 8}-{'e' * 4}-{'e' * 4}-{'e' * 4}-{'e' * 12} KEY123456789 until=2027-12-10\n"
                      "owner-demo-x KEYOWNER\n")
        a.SHELF_KEYS = kf
        assert a.key_checkout("KEY123456789") == f"{'e' * 8}-{'e' * 4}-{'e' * 4}-{'e' * 4}-{'e' * 12}"
        assert a.key_checkout("KEYOWNER") == "" and a.key_checkout("") == ""

        # --- the page: silent re-send, paid "close this tab", the free mail ask
        land = c.get("/").text
        assert "'X-Retry-Of':j" in land and "function mailAsk(" in land, "page retry / mail ask missing"
        # davehasl19 12-20: a gift (manual) key has no paid-with address, so the page also says it picks up here
        assert "You can close this tab: open this page again within 6 hours and it picks up here. If you bought your key, we also email" in land
        assert "--timeout-worker-healthcheck 120" in (Path(__file__).parent / "Dockerfile").read_text()
    finally:
        (a.JOB_DIR, a.RESEND_KEY, a._mail_link, a._send_mail, a._order_email, a.SHELF_KEYS) = real
    print("ok job_priority")


if __name__ == "__main__":
    main()
