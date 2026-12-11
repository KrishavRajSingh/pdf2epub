"""Text PDFs are free at any length up to 2,000 pages; scans still stop at the free OCR pages.

User yes 12-10: the 13 paid orders were nearly all scans, so the 150-page text wall only turned
away readers that Calibre and convert2epub serve free. Run: python3 test_text_free.py
"""
import os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
from fastapi.testclient import TestClient
import app as pdf2epub


def text_pdf(n: int) -> bytes:
    doc = pymupdf.open()
    for i in range(n):
        page = doc.new_page()
        if i % 30 == 0:
            page.insert_text((72, 100), f"Chapter {i // 30 + 1}", fontsize=22)
        page.insert_textbox(pymupdf.Rect(72, 130, 520, 700),
                            f"Page {i + 1} of a long novel. " * 20, fontsize=11)
    raw = doc.tobytes(); doc.close()
    return raw


def scan_pdf(n: int) -> bytes:
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 280), False)
    pix.set_rect(pix.irect, (240, 240, 240))
    for _ in range(n):
        doc.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pix)
    raw = doc.tobytes(); doc.close()
    return raw


def main():
    assert pdf2epub.MAX_PAGES >= 2000
    c = TestClient(pdf2epub.app)
    r = c.post("/convert", files={"f": ("long.pdf", text_pdf(320), "application/pdf")})
    assert r.status_code == 200, (r.status_code, r.text[:200])
    assert r.headers["content-type"].startswith("application/epub"), r.headers
    assert "X-Cap" not in r.headers, r.headers.get("X-Cap")
    r = c.post("/convert", files={"f": ("scan.pdf", scan_pdf(pdf2epub.FREE_OCR_PAGES + 10), "application/pdf")})
    assert r.status_code == 402, (r.status_code, r.text[:200])
    assert pdf2epub.credit_cost("text", 1500) == 0
    assert pdf2epub.credit_cost("ocr", 100) == 100 - pdf2epub.FREE_OCR_PAGES
    print("ok text free to 2,000 pages, scans still walled")


if __name__ == "__main__":
    main()
