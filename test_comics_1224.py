"""12-24: a buyer's 436-page manga came out as loose speech-bubble words, the drawings gone. A comic is spotted
and keeps every page as a picture; a scanned novel still goes to the text converter."""
import io
import random
import zipfile

import pymupdf
from fastapi.testclient import TestClient
from lxml import etree
from PIL import Image, ImageDraw

import app as a
import comics
import i18n


def pic(kind, k):
    img, rnd = Image.new("RGB", (700, 1000), (244, 240, 232)), random.Random(k)
    d = ImageDraw.Draw(img)
    if kind == "comic":
        for x in (40, 360):
            for y in (40, 350, 660):
                d.rectangle((x, y, x + 300, y + 290), outline=(0, 0, 0), width=5)
                for _ in range(7):
                    cx, cy = x + rnd.randint(40, 260), y + rnd.randint(40, 250)
                    d.line((cx, y + 10, cx + rnd.randint(-30, 30), cy), fill=(10, 10, 10), width=8)
                    d.ellipse((cx - 30, cy - 35, cx + 30, cy + 35), fill=(20, 20, 20))
    else:  # lines of type
        for y in range(80, 920, 22):
            x = 70
            while x < 620:
                w = rnd.randint(14, 60)
                d.rectangle((x, y, x + w, y + 10), fill=(30, 28, 26)); x += w + 9
    b = io.BytesIO(); img.save(b, "JPEG", quality=80)
    return b.getvalue()


def scan(kind, n, words=""):
    d = pymupdf.open()
    for i in range(n):
        p = d.new_page(width=350, height=500); p.insert_image(p.rect, stream=pic(kind, i))
        if words:
            p.insert_textbox((20, 20, 330, 480), words, fontsize=5, render_mode=3)
    return d


def test_spotting():
    assert comics.is_comic(scan("comic", 24)) and comics.is_comic(scan("comic", 24, "HEY! WHAT WAS THAT?"))
    assert not comics.is_comic(scan("text", 24)), "a scanned novel is not a comic"
    assert not comics.is_comic(scan("comic", 24, "word " * 400)), "pages full of prose stay text"
    assert not comics.is_comic(scan("comic", 2)), "one or two pages say too little"
    d = pymupdf.open()
    for i in range(12):
        p = d.new_page(); p.draw_rect((50, 50, 500, 700), fill=(0, 0, 0)); p.insert_text((60, 60), "Slide")
    assert not comics.is_comic(d), "slides with real shapes are not scanned pictures"


def book(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.namelist()[0] == "mimetype" and z.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
    for n in z.namelist():
        if n.endswith((".xhtml", ".opf", ".ncx", ".xml")):
            etree.fromstring(z.read(n))
    opf = z.read("EPUB/content.opf").decode()
    assert "pre-paginated" in opf
    for h in etree.fromstring(opf.encode()).iter("{*}item"):
        assert f"EPUB/{h.get('href')}" in z.namelist(), h.get("href")
    return z, sum(n.endswith(".jpg") for n in z.namelist())


def test_build():
    d = scan("comic", 40); d.set_toc([[1, "One & <two>", 3]])
    raw = d.tobytes(); d = pymupdf.open(stream=raw)
    z, n = book(comics.build(d, "A & B", "X <Y>"))
    assert n == 40 and z.read("EPUB/p1.jpg") == pic("comic", 0), "a page that is one JPEG is kept untouched"
    nav = z.read("EPUB/nav.xhtml").decode()
    assert "One &amp; &lt;two&gt;" in nav and "p3.xhtml" in nav
    d = scan("comic", 5); d[0].set_rotation(90)
    data, w, h = comics.page_picture(d, 0, 10 ** 6)
    assert w > h, "a turned page comes out as the reader sees it"
    assert len(comics.page_picture(d, 1, 30_000)[0]) < 60_000, "a long book gets smaller pictures"


def test_upload():
    c, free, real = TestClient(a.app), a.FREE_OCR_PAGES, (a.shelf_key, a.DRIVE_REFRESH, a.layer_scan_pages, a.ocr_doc)

    def up(d, data=None):
        a._HITS.clear()
        return c.post("/convert", data=data or {}, files={"f": ("s.pdf", d.tobytes(), "application/pdf")})
    seen = []
    try:
        a.DRIVE_REFRESH = "x"
        a.layer_scan_pages = a.ocr_doc = lambda doc, *x, **k: seen.append(len(doc)) or [
            ("Real words of the book that a reader can read. " * 20, 1.0) for _ in doc]
        for words, kind, price in (("HEY! WHAT WAS THAT?", "layer", "$1"), ("", "ocr", "$3")):
            r = up(scan("comic", 40, words), {"scan_free": "1"})
            assert r.status_code == 200 and r.headers["x-cap"] == f"{kind}:40:comic", (r.status_code, r.headers)
            z, n = book(r.content)
            assert n == free and f"The whole book is {price}" in z.read("EPUB/end.xhtml").decode()
            assert up(scan("comic", 40, words)).status_code == 402
        assert not seen, "a comic is never read by OCR or AI"
        r = up(scan("comic", 40, "HEY!"), {"scan_free": "1", "look": "text"})
        assert r.headers["x-cap"] == "layer:40" and seen == [free], "the reader can ask for the text"
        r = up(scan("text", 12), {"look": "pages"})
        assert r.headers["x-cap"] == "::comic" and book(r.content)[1] == 12, "or for the pages"
        a.shelf_key = lambda request: "KEYTEST"
        r = up(scan("comic", 40, "HEY!"), {"scan_free": "1"})
        z, n = book(r.content)
        assert n == 40 and "EPUB/end.xhtml" not in z.namelist() and r.headers["x-cap"] == "::comic", "a paid comic is whole"
    finally:
        a.shelf_key, a.DRIVE_REFRESH, a.layer_scan_pages, a.ocr_doc = real


def test_page():
    for code in [None, *i18n.LANGS]:
        p = a._page(code) if code else a._page()
        assert "data-look=" in p and "lookOf(f0)" in p, code
        assert "/[?&]comic=1/.test(location.search)?'pages'" in p, "a comic link keeps the pages whatever the spotter says"
        for s in i18n._COMIC_EN:
            assert (s in p) == (code is None), (code, s)


if __name__ == "__main__":
    test_spotting(); test_build(); test_upload(); test_page()
    print("ok")
