"""12-17: a long scan uploads once; 12-19: phones see what they buy before the checkout.

(The "email me this link" line for phones was here too, dropped 12-26.) Every scan over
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
    for bit in ("phonesheet_show", "phonesheet_pay", ".psheet{"):
        assert bit in page, bit
    assert "Email me this link" not in page and "/sendlater" not in page  # 12-26: 1 real reader used it in 9 days, 0 link clicks
    assert r"\/go\/([a-z]+)" in page  # the regex survived the Python string
    for n in ("phonesheet_show", "phonesheet_pay", "phonesheet_close"):
        assert n in a.BEACONS, n
        r = c.post("/e", content=json.dumps({"n": n, "v": "phonereader1", "why": "layer"}), headers=PHONE)
        assert r.status_code in (200, 204), (n, r.status_code)
    assert sum(1 for x in rows() if x.get("ev") in ("phonesheet_show", "phonesheet_pay")) >= 2, rows()[-4:]


if __name__ == "__main__":
    one_upload()
    print("ok — a long scan gives its free part on the first upload")
    test_phone_sheet()
    print("ok — phones see what they buy before Polar")
