"""deploy guard: a paid job with no result yet blocks the deploy, finished or stale ones don't.

Run: python3 test_paid_busy.py
"""
import importlib.util, json
from pathlib import Path

spec = importlib.util.spec_from_file_location("pb", Path(__file__).parent / "scripts" / "paid_busy.py")
pb = importlib.util.module_from_spec(spec); spec.loader.exec_module(pb)
from datetime import datetime


def L(t, **f):
    return json.dumps({"t": f"2026-11-24T02:{t}:00+00:00", **f})


def main():
    now = datetime.fromisoformat("2026-11-24T02:50:00+00:00")
    lines = [
        L("10", ev="start", v="done1", paid=True), L("12", ok=True, v="done1", err=""),  # finished
        L("44", ev="start", v="buyer", paid=True),                                        # running: the 11-24 case
        L("45", ev="start", v="free1", paid=False),                                       # free jobs never block
        json.dumps({"t": "2026-11-24T01:50:00+00:00", "ev": "start", "v": "old", "paid": True}),  # 60 min old, dead
        L("05", ev="start", v="long", paid=True),       # 45 min in, still running
        L("40", ev="start", v="two", paid=True), L("41", ok=False, v="two", err="crash x"),
        L("42", ev="start", v="two", paid=True),                                          # second book of a batch, running
        L("46", ev="checkout_click", v="buyer"),                                          # ev lines are not results
        L("47", ev="start", v="", paid=True),                                             # API job, no visitor id
        L("48", ev="start", v="", paid=True), L("48", ok=True, v="", err=""),                                          # ev lines are not results
    ]
    lines += [L("30", ev="start", v="crash", paid=True),                               # died, no result
              L("46", ev="start", v="crash", paid=True), L("47", ok=True, v="crash", err="")]  # re-run, done
    got = pb.busy(lines, now)
    assert got == ["-", "buyer", "long", "two"], got
    # the batch page retries a book once when a restart cut it (502 / job lost / network), instead of skipping it
    import os, tempfile
    os.environ.setdefault("LOG_DIR", tempfile.mkdtemp())
    from fastapi.testclient import TestClient
    import app as a
    land = TestClient(a.app).get("/?k=x").text
    assert "why:'batch-retry'" in land and "[502,503].includes(st)" in land, "batch retry missing"
    # a $5 one-book purchase (?paid=CHECKOUT) logs its start as paid, or the guard cannot see it (12-12)
    import pymupdf
    d = pymupdf.open(); d.new_page().insert_text((72, 72), "hello"); pdf = d.tobytes()
    TestClient(a.app).post("/convert?paid=chk-test", files={"f": ("b.pdf", pdf, "application/pdf")})
    starts = [json.loads(x) for x in (Path(os.environ["LOG_DIR"]) / "conversions.log").read_text().splitlines()
              if '"ev": "start"' in x]
    assert starts and starts[-1]["paid"] is True, starts[-1:]
    print("ok paid_busy")


if __name__ == "__main__":
    main()
