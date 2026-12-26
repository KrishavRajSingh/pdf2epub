"""12-26: a pass buyer whose browser forgot the key typed the invoice number instead, was refused six times and only
saw the price again. A wrong key is named, and a buyer can have the pass mailed again. Run: python3 test_invoice_key_1226.py
"""
import json, os, tempfile, time

os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["JOB_DIR"] = tempfile.mkdtemp()
from fastapi.testclient import TestClient
import app as a

C1, C2, C3 = ("%08d-0000-4000-8000-000000000000" % n for n in (1, 2, 3))
GOOD, ENDED, OTHER = "GoodKey1234567890abc", "EndedKey234567890abc", "OtherKey234567890abc"
a.SHELF_KEYS.write_text(f"{C1} {GOOD} until=2999-01-01\n{C2} {ENDED} until=2020-01-01\n{C3} {OTHER} until=2999-01-01\n"
                        "manual ManualKey4567890abcd\nmanual EmptyPack4567890abcd credits=0\n")
c = TestClient(a.app)
sent = []
a._send_mail = lambda to, subject, body, attach=None: (sent.append((to, subject, body)), ("epub.ftak.net", ""))[1]
a._order_email = lambda cid: {C1: "Buyer@Example.com", C2: "buyer@example.com", C3: "other@example.com"}[cid]


def rows():
    return [json.loads(x) for x in a.LOG.read_text().splitlines()] if a.LOG.exists() else []


def wait(name, n):
    for _ in range(100):
        got = [r for r in rows() if r.get("ev") == name]
        if len(got) >= n:
            return got
        time.sleep(0.05)
    raise AssertionError(f"no {name} event")


def states():
    st = lambda k: c.get("/key", params={"k": k}).json()["state"]
    assert st(GOOD) == "ok" and st("ManualKey4567890abcd") == "ok"
    assert st("EmptyPack4567890abcd") == "ok"  # an empty pack keeps its top-up link
    assert st(ENDED) == "ended"
    assert st("PDF2EPUB-ABCDEFGHIJ-0001") == "bad" and st("nonsense99") == "bad" and st("") == "bad"
    assert [r["why"] for r in wait("key_bad", 3)] == ["invoice", "other", "other"]


def convert_still_reads_keys():
    class R:
        def __init__(s, q): s.query_params, s.headers = q, {}
    assert a.shelf_key(R({"k": GOOD})) == GOOD
    assert a.shelf_key(R({"k": ENDED})) == "" and a.shelf_key(R({"k": "EmptyPack4567890abcd"})) == ""
    assert a.shelf_key(R({"k": "PDF2EPUB-ABCDEFGHIJ-0001"})) == "" and a.shelf_key(R({})) == ""


def mail_again():
    r1 = c.post("/keymail", data={"email": " buyer@example.COM "})
    wait("key_resent", 1)
    r2 = c.post("/keymail", data={"email": "stranger@example.com"})
    ev = wait("key_resent", 2)
    assert (r1.status_code, r1.json()) == (r2.status_code, r2.json()) == (200, {"ok": True})  # tells nobody who paid
    assert [e["found"] for e in ev] == [1, 0]
    assert len(sent) == 1 and sent[0][0] == "buyer@example.com"
    assert f"/?k={GOOD}" in sent[0][2] and ENDED not in sent[0][2] and OTHER not in sent[0][2]
    assert "example.com" not in json.dumps(ev)
    assert c.post("/keymail", data={"email": "no address"}).status_code == 400


def limits():
    a._KEYMAIL_HITS.clear(); sent.clear()
    before = len([r for r in rows() if r.get("ev") == "key_resent"])
    codes = [c.post("/keymail", data={"email": "buyer@example.com"}).status_code for _ in range(7)]
    assert codes == [200] * 6 + [429], codes
    wait("key_resent", before + 3); time.sleep(0.3)
    assert len(sent) == 3, len(sent)  # one address gets three a day, whoever asks


def page():
    h = c.get("/").text
    assert "not your pass key" in h and 'data-mykey="foot"' in h and 'data-mykey="wall"' in h
    assert "__SHELFMAIL__" not in h and "I already bought a pass" in h


for t in (states, convert_still_reads_keys, mail_again, limits, page):
    t(); print("ok", t.__name__)
