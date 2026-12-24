"""12-25: the flashcards fake door (an Anki deck from the book) asks $5 per book before anything is built.

It took the phone app's place in the list (0 clicks in 14 days). Run: python3 test_flashcards_question.py
"""
import json, os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
from fastapi.testclient import TestClient
import app as a

c = TestClient(a.app)
for path in ("/", "/es/", "/pt/", "/fr/", "/de/", "/it/", "/nl/"):
    page = c.get(path).text
    body = page.split('id="next" hidden')[1].split('id="wantf"')[0]
    assert body.count("data-want=") == 7 and 'data-want="phoneapp"' not in body, path
    assert 'id="cardq" hidden' in body and 'data-card="yes"' in body and 'data-card="no"' in body, path
    q = body.split('id="cardq"')[1]
    assert "$5" in q or "5 $US" in q, path
    for en in ("Flashcards from this book", "Would you pay", "is fine", "not for me"):
        assert (path == "/") == (en in body), (path, en)
ua = {"user-agent": "Mozilla/5.0 (Macintosh) Safari/605"}
for n in ("flashcards_click", "flashcards_yes", "flashcards_no"):
    c.post("/e", content=json.dumps({"n": n, "v": "cardreader1"}), headers=ua)
w = c.get("/stats").json()["wants"]
assert w["flashcards_click"] == w["flashcards_yes"] == w["flashcards_no"] == 1, w
print("ok: flashcards question asked in 7 languages and counted")
