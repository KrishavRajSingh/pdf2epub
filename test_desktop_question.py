"""12-18: the "Mac app" fake door asks whether a reader would pay $9 once, before anything is built.

13 clicks and 8 emails since 10-25 said interest, not money. Run: python3 test_desktop_question.py
"""
import json, os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
from fastapi.testclient import TestClient
import app as a

c = TestClient(a.app)
for path in ("/", "/es/", "/pt/", "/fr/", "/de/", "/it/", "/nl/"):
    page = c.get(path).text
    assert 'id="deskq" hidden' in page and 'data-desk="yes"' in page and 'data-desk="no"' in page, path
    assert "WANT==='desktop'&&!K" in page, "a paid key must not be asked for more money"
    assert "$9" in (q := page.split('id="deskq"')[1][:400]) or "9 $US" in q, path
    assert (path == "/") == ("It is not built yet" in page), path
ua = {"user-agent": "Mozilla/5.0 (Macintosh) Safari/605"}
for n in ("desktop_yes", "desktop_no"):
    c.post("/e", content=json.dumps({"n": n, "v": "deskreader1"}), headers=ua)
got = [json.loads(x).get("ev") for x in a.LOG.read_text().splitlines()]
assert "desktop_yes" in got and "desktop_no" in got, got
print("ok — desktop app question: asked, counted, not shown to paid keys")
