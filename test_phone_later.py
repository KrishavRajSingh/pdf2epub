"""12-17: (1) a phone reader can mail the checkout link to the computer; (2) a long scan uploads once.

Phones made 17 Holiday checkout clicks and 1 sale (12-08..12-15), desktops 14 and 4-5. And every scan over
the free pages was uploaded twice: refused, then sent again for the free part. Run: python3 test_phone_later.py
"""
import io, json, os, tempfile, threading, time, zipfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["JOB_DIR"] = tempfile.mkdtemp()
import pymupdf
from fastapi.testclient import TestClient
from PIL import Image
import app as a
from test_text_free import text_pdf, scan_pdf

PHONE = {"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148 Safari/604.1",
         "x-v": "phonereader1"}


def rows():
    return [json.loads(x) for x in a.LOG.read_text().splitlines()] if a.LOG.exists() else []


def send_later():
    c = TestClient(a.app)
    sent, real = [], (a._send_mail, a.RESEND_KEY, a.holiday_state)
    a._send_mail = lambda to, subj, body: (sent.append((to, subj, body)), ("ftak.net", ""))[1]
    a.RESEND_KEY = "re_test"
    a.holiday_state = lambda: {"on": True, "price": 9, "url": "https://buy.polar.sh/x"}
    post = lambda h=PHONE, **d: c.post("/sendlater", data=d, headers=h)
    try:
        r = post(email="Reader@Example.com", offer="holiday")
        assert r.status_code == 200, r.text
        to, subj, body = sent[0]
        assert to == "reader@example.com", to
        assert "https://epub.ftak.net/go/holiday?why=mail-later&v=phonereader1" in body, body
        assert "refund" not in body.lower()
        log = rows()
        assert any(x.get("err") == "lead:sendlater" and x.get("email") == "reader@example.com" for x in log)
        assert any(x.get("ev") == "sendlater" and x.get("offer") == "holiday" and x["v"] == "phonereader1" for x in log)
        # the mailed link is counted as the same reader
        go = c.get("/go/holiday?why=mail-later&v=phonereader1", headers={"user-agent": "Mozilla/5.0 (Macintosh)"},
                   follow_redirects=False)
        assert go.status_code == 302 and go.headers["location"] == "https://buy.polar.sh/x"
        for offer in ("layer", "short", "onebook", "shelf"):
            a._LATER.clear()
            assert post(email="b@example.com", offer=offer).status_code == 200
            assert f"/go/{offer}?why=mail-later" in sent[-1][2], sent[-1][2]
        # nobody can aim this at other people, or put their own words in the mail
        a._LATER.clear(); n = len(sent)
        for bad in ("", "nope", "a@b", "a@b.com\nBcc: x@y.com", "a b@c.com"):
            assert post(email=bad, offer="holiday").status_code == 400, bad
        assert post(email="a@example.com", offer="https://evil.example").status_code == 400
        assert post(h={"user-agent": "curl/8"}, email="a@example.com", offer="holiday").status_code == 400
        assert len(sent) == n, "a refused request was mailed"
        assert [post(email="same@example.com", offer="holiday").status_code for _ in range(3)] == [200, 200, 429]
        a._LATER.clear()
        codes = [post(email=f"u{i}@example.com", offer="holiday").status_code for i in range(6)]
        assert codes == [200] * 5 + [429], codes
        # a mail that could not be sent says so, and the address is still kept as a lead
        a._LATER.clear()
        a._send_mail = lambda *x: ("", "500")
        assert post(email="lost@example.com", offer="holiday").status_code == 502
        assert any(x.get("email") == "lost@example.com" for x in rows())
        assert "later_open" in a.BEACONS and "preview_auto" in a.BEACONS
    finally:
        a._send_mail, a.RESEND_KEY, a.holiday_state = real
        a._LATER.clear()
    for path in ("/", "/es/", "/pt/", "/fr/", "/de/", "/it/", "/nl/"):
        page = c.get(path).text
        assert 'class="laterslot"' in page and "/sendlater" in page, path
        assert (path == "/") == ("Email me this link for later" in page), path


def layer_pdf(n):
    img = io.BytesIO(); Image.new("RGB", (60, 80), (240, 236, 228)).save(img, "JPEG")
    d = pymupdf.open()
    for i in range(n):
        p = d.new_page(); p.insert_image(p.rect, stream=img.getvalue())
        p.insert_text((72, 100), f"Page {i + 1} words of an old scan read long ago.", render_mode=3)
    return d.tobytes()


def one_upload():
    c = TestClient(a.app)
    free = a.FREE_OCR_PAGES
    seen = []
    words = "Real words of the book that a reader can read. " * 20
    real = (a.DRIVE_REFRESH, a.layer_scan_pages, a.ocr_doc, a.ocr_lang, a.shelf_key)
    gate = threading.Event(); gate.set()

    def pages(doc, *x, **k):
        seen.append(len(doc)); gate.wait(20)
        return [(f"Chapter {i + 1}\n\n" + words, 1.0) for i in range(len(doc))]
    a.DRIVE_REFRESH, a.layer_scan_pages, a.ocr_doc = "x", pages, pages
    a.ocr_lang = lambda doc: ("eng", "en")
    up = lambda raw, d=None, h=None: c.post("/convert", data=d or {}, headers=h or {},
                                            files={"f": ("s.pdf", raw, "application/pdf")})
    try:
        for raw, kind in ((layer_pdf(40), "layer"), (scan_pdf(40), "ocr")):
            a._HITS.clear(); seen.clear(); before = len(rows())
            r = up(raw, {"scan_free": "1"}, PHONE)
            assert r.status_code == 200, (kind, r.status_code, r.text[:200])
            assert r.headers.get("x-cap") == f"{kind}:40", (kind, r.headers)
            assert seen == [free], (kind, seen)
            z = zipfile.ZipFile(io.BytesIO(r.content))
            text = "".join(z.read(x).decode() for x in z.namelist() if x.endswith("html"))
            # 12-18: the free part's last page said $5 to everyone; it must match the offer on the page, with a link
            offer, price = ("layer", "$1") if kind == "layer" else ("short", "$3")
            assert "The rest of this book" in text and f"The whole book is {price}" in text and "$5" not in text, kind
            assert f'href="https://epub.ftak.net/go/{offer}?why=epub&amp;v=phonereader1"' in text, text[-600:]
            assert sum(x.get("err") == "ocr-wall" for x in rows()[before:]) == 1, "the wall is counted once"
            assert up(raw).status_code == 402, "without the flag the old wall still answers"
            # a paid key still gets the whole book
            seen.clear(); a.shelf_key = lambda request: "KEYTEST"
            r = up(raw, {"scan_free": "1"}); a.shelf_key = real[4]
            assert r.status_code == 200 and "x-cap" not in r.headers and seen[0] == 40, (kind, r.status_code, seen)
            # a short scan is not cut
            seen.clear()
        assert a._rest("ocr", 401)[:2] == ("onebook", "$5") and a._rest("ocr", 400)[:2] == ("short", "$3")
        r = up(layer_pdf(free), {"scan_free": "1"})
        assert r.status_code == 200 and "x-cap" not in r.headers, r.headers
        # text: free whole below the limit, still a hard stop above it
        a._HITS.clear(); cap, a.MAX_PAGES = a.MAX_PAGES, 60
        assert up(text_pdf(50), {"scan_free": "1"}).status_code == 200
        assert up(text_pdf(70), {"scan_free": "1"}).status_code == 413
        a.MAX_PAGES = cap
        a.JOB_FORK = False  # the gate is in-memory and can't reach a forked book; test_job_fork.py covers fork
        # while it runs, the job tells the page it is a scan
        gate.clear()
        jid = up(layer_pdf(40), {"scan_free": "1"}, {"x-job": "1"}).json()["job"]
        st = {}
        for _ in range(100):
            st = c.get(f"/job/{jid}").json()
            if st.get("scan"): break
            time.sleep(.05)
        assert st.get("scan") == "layer:40" and st["state"] == "running" and st["paid"] is False, st
        gate.set()
        for _ in range(100):
            st = c.get(f"/job/{jid}").json()
            if st["state"] == "done": break
            time.sleep(.05)
        assert st["state"] == "done" and st["cap"] == "layer:40", st
    finally:
        gate.set()
        a.DRIVE_REFRESH, a.layer_scan_pages, a.ocr_doc, a.ocr_lang, a.shelf_key = real
    home = c.get("/").text
    assert "fd.append('scan_free','1')" in home and "freePart" in home


def test_phone_sheet():
    """12-19 (P-phone-checkout-12-20): phones paid 1 of 25 checkout clicks; a sheet says what you buy before Polar."""
    c = TestClient(a.app)
    page = c.get("/", headers=PHONE).text
    for bit in ("phonesheet_show", "phonesheet_pay", "Or email me this link for my computer", ".psheet{"):
        assert bit in page, bit
    assert r"\/go\/([a-z]+)" in page  # the regex survived the Python string
    for n in ("phonesheet_show", "phonesheet_pay", "phonesheet_later", "phonesheet_close"):
        assert n in a.BEACONS, n
        r = c.post("/e", content=json.dumps({"n": n, "v": "phonereader1", "why": "layer"}), headers=PHONE)
        assert r.status_code in (200, 204), (n, r.status_code)
    assert sum(1 for x in rows() if x.get("ev") in ("phonesheet_show", "phonesheet_pay")) >= 2, rows()[-4:]


if __name__ == "__main__":
    send_later()
    print("ok — phone readers can mail themselves the checkout link")
    one_upload()
    print("ok — a long scan gives its free part on the first upload")
    test_phone_sheet()
    print("ok — phones see what they buy before Polar")
