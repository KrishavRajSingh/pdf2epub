"""12-26: two files that failed outright. Run: python3 test_crash_1226.py

1. A reader from r/eink sent a 64-page scan 3 times: its page list points at a missing object, and
   doc.select() raised "not a dict (null)" before the free 20 pages.
2. 12-24: a text block with an empty list of lines raised IndexError in _prose_chars_in.
"""
import io, os, tempfile, zipfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["JOB_DIR"] = tempfile.mkdtemp()
import pymupdf
from fastapi.testclient import TestClient
import app as a
from test_phone_later import layer_pdf
from test_text_free import scan_pdf


def broken(raw, at=5):
    """The same PDF with one entry of its page list pointing at an object that does not exist."""
    d = pymupdf.open(stream=raw, filetype="pdf")
    root = int(d.xref_get_key(d.pdf_catalog(), "Pages")[1].split()[0])
    kids = [f"{d.page_xref(i)} 0 R" for i in range(len(d))]
    kids.insert(at, "99999 0 R")  # only a hole inside the first 20 pages breaks select()
    d.xref_set_key(root, "Kids", "[" + " ".join(kids) + "]")
    d.xref_set_key(root, "Count", str(len(kids)))
    return d.tobytes()


def test_first_pages():
    raw = broken(layer_pdf(40))
    d = pymupdf.open(stream=raw, filetype="pdf")
    try:
        d.select(range(20))
    except Exception as e:
        assert "not a dict" in str(e), e
    else:
        raise AssertionError("the sample no longer breaks select(), so it tests nothing")
    d = a._first_pages(pymupdf.open(stream=raw, filetype="pdf"), 20)
    text = "".join(p.get_text() for p in d)
    assert len(d) == 20 and all(f"Page {i} words" in text for i in range(1, 20)), (len(d), text[-200:])
    good = pymupdf.open(stream=layer_pdf(40), filetype="pdf")
    good.set_metadata({"title": "Kept"})
    d = a._first_pages(good, 20)
    assert len(d) == 20 and d is good and d.metadata["title"] == "Kept"


def test_reader_gets_free_part():
    c, seen = TestClient(a.app), []
    real, key = (a.DRIVE_REFRESH, a.layer_scan_pages, a.ocr_doc, a.ocr_lang), a.shelf_key

    def pages(doc, *x, **k):
        seen.append(len(doc))
        return [(f"Chapter {i + 1}\n\n" + "Real words of the book that a reader can read. " * 20, 1.0) for i in range(len(doc))]
    a.DRIVE_REFRESH, a.layer_scan_pages, a.ocr_doc = "x", pages, pages
    a.ocr_lang = lambda doc: ("eng", "en")
    try:
        for raw, kind in ((broken(layer_pdf(64)), "layer"), (broken(scan_pdf(64)), "ocr")):
            a._HITS.clear(); seen.clear()
            r = c.post("/convert", data={"scan_free": "1"}, files={"f": ("s.pdf", raw, "application/pdf")})
            assert r.status_code == 200, (kind, r.status_code, r.text[:300])
            assert seen == [a.FREE_OCR_PAGES] and r.headers["x-cap"].startswith(kind + ":"), (kind, seen, r.headers)
            assert "The rest of this book" in "".join(
                z.read(n).decode() for z in [zipfile.ZipFile(io.BytesIO(r.content))] for n in z.namelist() if n.endswith("html"))
            # a buyer's run is not cut: the whole broken file must come out as well
            seen.clear(); a.shelf_key = lambda request: "KEYTEST"
            r = c.post("/convert", files={"f": ("s.pdf", raw, "application/pdf")}); a.shelf_key = key
            assert r.status_code == 200 and seen[0] == 65, (kind, r.status_code, seen, r.text[:200])
    finally:
        a.DRIVE_REFRESH, a.layer_scan_pages, a.ocr_doc, a.ocr_lang = real
        a.shelf_key = key


def test_block_without_lines():
    box = pymupdf.Rect(0, 0, 100, 100)
    for b in ({"type": 0, "bbox": (0, 0, 9, 9), "lines": []}, {"type": 0, "bbox": (0, 0, 9, 9)}):
        assert a._prose_chars_in(box, [b]) == 0


if __name__ == "__main__":
    for t in (test_first_pages, test_reader_gets_free_part, test_block_without_lines):
        t(); print("ok", t.__name__)
