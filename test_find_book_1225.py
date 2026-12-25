"""12-25: a buyer on an iPhone tapped Download, could not find the book, and never saw the mail with the link.
Now the mail carries the book, the page says where the file went, and the paid page shows the book again."""
import json, os, tempfile, time
os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["JOB_DIR"] = tempfile.mkdtemp()
from fastapi.testclient import TestClient
import app as a

CID, JID = "38e32ad0-0000-4000-8000-000000000001", "P" * 24
sent = []
a.RESEND_KEY, a.MAIL_AFTER = "x", 0
a.onebook_pages = lambda cid: 2000 if cid == CID else 0
real_send = a._send_mail
a._send_mail = lambda to, subj, body, attach=None: (sent.append((to, subj, body, attach)), ("ftak.net", ""))[1]


class Resp:
    body, headers = b"PK epub", {}


def job(jid, cid, state="running"):
    a._job_write(jid, state=state, paid=bool(cid))
    (a.JOB_DIR / f"{jid}.name").write_text('My "Book" </script>.pdf')
    if cid:
        (a.JOB_DIR / f"{jid}.cid").write_text(cid)


def page(cid=CID):
    return TestClient(a.app).get("/onebook?checkout_id=" + cid).text


def paid_page():
    fresh = page()
    assert "Payment confirmed" in fresh and "const PREV={};" in fresh and "<details" not in fresh
    job(JID, CID)
    assert a.onebook_job(CID) == {"job": JID, "name": 'My "Book" </script>.pdf', "done": False}
    h = page()
    assert "Your book is converting." in h and JID in h and h.count("</script>") == 1, "a file name must not close the script"
    a._job_mail_to, real = (lambda *x: ""), a._job_mail_to
    a._job_run(JID, lambda: Resp(), name="My Book.pdf", cid=CID)
    a._job_mail_to = real
    a._job_drop(JID)  # downloaded, the working copy is gone
    assert a.onebook_job(CID)["done"] is True
    assert "<b>Your book is ready.</b>" in page()
    assert a.onebook_job("other") == {} and "<b>Your book is" not in page("other") and "const PREV={};" in page("other"), "only the buyer's own link shows it"
    assert TestClient(a.app).get(f"/job/{JID}/epub").content == b"PK epub"
    print("ok paid page: empty, converting, ready")


def mail():
    a._mail_link(JID, "r@example.com", "My Book.pdf")  # no working copy left = already downloaded in the tab
    assert len(sent) == 1 and sent[0][3] == ("My Book.epub", b"PK epub") and f"/job/{JID}/epub" in sent[0][2], sent
    two = "Q" * 24
    for ext, v in (("epub", "PK"), ("name", "My Book.pdf"), ("cid", CID)):
        (a.KEEP_DIR / f"{two}.{ext}").write_text(v)
    a._mail_link(two, "r@example.com", "My Book.pdf")
    assert len(sent) == 1, "the same purchase is not mailed twice in an hour"
    old = time.time() - 4000
    os.utime(a.KEEP_DIR / f"{JID}.sent", (old, old))
    a.MAIL_ATTACH_MAX = 1
    a._mail_link(two, "r@example.com", "My Book.pdf")
    assert len(sent) == 2 and sent[1][3] is None and "is ready:" in sent[1][2], "a big book goes as a link"
    a.MAIL_ATTACH_MAX = 10**6
    key = "K" * 24  # a pass key's book taken in the tab: still no mail
    (a.JOB_DIR / f"{key}.epub").write_text("PK"); (a.JOB_DIR / f"{key}.got").touch()
    a._mail_link(key, "r@example.com", "x.pdf")
    assert len(sent) == 2
    (a.JOB_DIR / f"{key}.got").unlink()
    a._send_mail = lambda to, subj, body, attach=None: (sent.append((to, subj, body, attach)), ("", "413") if attach else ("ok", ""))[1]
    a._mail_link(key, "r@example.com", "x.pdf")
    assert [bool(s[3]) for s in sent[2:]] == [True, False] and "attached" not in sent[-1][2], "refused attachment falls back to the link"
    print("ok mail: attached once, link when big or refused")


def payload():
    got = []

    class R:
        def __enter__(self): return self
        def __exit__(self, *x): return False
    real, a.urllib.request.urlopen = a.urllib.request.urlopen, lambda req, timeout: (got.append(json.loads(req.data)), R())[1]
    try:
        assert real_send("r@example.com", "s", "b", attach=("n.epub", b"PK"))[0]
        real_send("r@example.com", "s", "b")
    finally:
        a.urllib.request.urlopen = real
    assert got[0]["attachments"] == [{"filename": "n.epub", "content": "UEs=", "content_type": "application/epub+zip"}]
    assert "attachments" not in got[1]
    print("ok resend payload")


def saved_note():
    js = a.TRACK_JS
    assert "Files app, in Downloads" in js and "savedNote(" in js
    for lang in ("en", "pt", "es", "fr", "de", "it", "nl"):
        assert f"\n {lang}:[" in js[js.index("const SAVED_T"):js.index("function savedNote")], lang
    print("ok saved note in 7 languages")


if __name__ == "__main__":
    paid_page(); mail(); payload(); saved_note()
