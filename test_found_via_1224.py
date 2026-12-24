"""12-24: links leave "direct" as the 2nd source of visitors and buyers, so a reader is asked "How did you find us?"
after a real download or a payment. Answers must be logged, joined to the payment, and shown in /funnel."""
import json, os, tempfile
from datetime import datetime, timezone

os.environ["LOG_DIR"] = tempfile.mkdtemp()
from fastapi.testclient import TestClient
import app as A
import i18n

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"


def test_logged():
    c = TestClient(A.app)
    c.post("/e", content=json.dumps({"n": "found_via", "v": "foundreader1", "why": "reddit", "status": "free"}), headers={"user-agent": UA})
    got = [json.loads(x) for x in A.LOG.read_text().splitlines()]
    assert any(r.get("ev") == "found_via" and r["why"] == "reddit" for r in got), got


def test_joined_to_source_and_payment():
    now = datetime.now(timezone.utc).isoformat()
    row = lambda **k: json.dumps({"t": now, "ua": UA, **k})
    d = A.funnel_data([
        row(ev="view", v="a", src="direct"), row(ev="found_show", v="a"), row(ev="found_via", v="a", why="google"),
        row(ev="found_via", v="a", why="reddit"),  # the last answer counts, once
        row(ev="paid", checkout_id="c1"), row(ev="return", v="a", cid="c1"),
        row(ev="found_via", v="b", why="ai", src="hn", status="paid"),  # first seen on the thanks page
        row(ev="found_via", v="c", why="<script>"),
    ], 7)
    assert d["found_asked"] == 1
    assert d["found"] == {"reddit": {"people": 1, "paid": 1, "by_src": {"direct": 1}},
                          "ai": {"people": 1, "paid": 1, "by_src": {"hn": 1}}}, d["found"]


def test_every_language_and_funnel_page():
    for code in ("en", *i18n.LANGS):
        page = A._page(code)
        assert f"\n {code}:['" in page and "foundAsk(m&&m.contains(a)?m:a" in page, code
    old, A.FUNNEL_KEY = A.FUNNEL_KEY, "k"
    try:
        r = TestClient(A.app).get("/funnel?k=k")
    finally:
        A.FUNNEL_KEY = old
    assert r.status_code == 200 and "How did you find us?" in r.text


if __name__ == "__main__":
    for t in (test_joined_to_source_and_payment, test_logged, test_every_language_and_funnel_page):
        t()
    print("ok")
