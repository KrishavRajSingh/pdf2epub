"""Comics and manga: every page stays the picture it is. The text converter never sees them.

(12-24, a $9 pass buyer's 436-page manga scan) the scan route read the speech bubbles and threw the drawings
away: 12,000 loose words, 19 cut-out pictures. is_comic() spots such a book, build() makes a fixed-layout EPUB
with one picture a page. No OCR and no AI, so a comic costs nothing to convert.
"""
import html
import io
import re
import uuid
import zipfile
from datetime import datetime, timezone

import numpy as np
import pymupdf
from PIL import Image

# Measured 12-24 on 18 comics (colour, black and white, stick figures) and 70 other books (novels, textbooks,
# X-rays, Telugu scans): comics 0.79-1.00, a 1945 girls' magazine 0.42, every other book 0.33 or less.
SHARE = 0.6
DRAWN = 0.35  # a page is drawn when this share of its cells holds a tall dark stroke
WORDS = 330   # a page with more words than this is prose, drawings or not
LONG = 1800   # pixels on a page's long side
BOOK_BYTES = 300 << 20  # a whole book stays about this small: Send to Kindle takes 200 MB, phones have little memory


def _picture_page(page) -> bool:
    """The page is mostly one or more pictures. A slide or a form with real text and shapes is not."""
    area = abs(page.rect) or 1
    return sum(abs(pymupdf.Rect(im["bbox"]) & page.rect) for im in page.get_image_info()) / area >= 0.6


def drawn(page) -> float:
    """Share of the page's cells that hold a dark stroke at least 3.7% of the page tall. A letter is never that
    tall and a line gap ends it, however dark the scan; panel borders and drawings are full of them."""
    z = 600 / (max(page.rect.width, page.rect.height) or 1)
    px = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False, colorspace=pymupdf.csGRAY)
    a = np.frombuffer(px.samples, np.uint8).reshape(px.h, px.stride)[:, :px.w].astype(int)
    h, w = a.shape
    a = a[int(h * .06):int(h * .94), int(w * .06):int(w * .94)]  # a scan's black edge is no drawing
    n = 22
    if a.shape[0] < n + 10 or a.shape[1] < 8:
        return 0.0
    ink = a < np.percentile(a, 90) - 70
    d = ink.copy()
    d[:, 1:] |= ink[:, :-1]
    d[:, :-1] |= ink[:, 1:]
    c = np.cumsum(np.vstack([np.zeros((1, d.shape[1]), int), d]), 0)
    run = (c[n:] - c[:-n]) == n
    gh, gw = run.shape[0] // 10, run.shape[1] // 8
    if not gh or not gw:
        return 0.0
    return float(run[:gh * 10, :gw * 8].reshape(10, gh, 8, gw).any((1, 3)).mean())


def is_comic(doc) -> bool:
    """True when most pages are pictures full of drawing with few words. Looks at up to 24 pages."""
    n = len(doc)
    if n < 4:  # a form, a poster, one scanned letter
        return False
    idx = sorted({int((k + .5) * n / 24) for k in range(24)})
    if sum(_picture_page(doc[i]) for i in idx) < SHARE * len(idx):
        return False
    need, left, hits = SHARE * len(idx), len(idx), 0
    for i in idx[::2] + idx[1::2]:  # spread out first, so a novel is let go after about ten pages
        left -= 1
        page = doc[i]
        if len(re.findall(r"\w{2,}", page.get_text())) < WORDS and drawn(page) > DRAWN:
            hits += 1
        if hits >= need:
            return True
        if hits + left < need:
            return False
    return False


def _own_jpeg(doc, page, most: int) -> tuple | None:
    """(bytes, width, height) when the page is one upright JPEG and nothing else: it is kept untouched."""
    infos = page.get_image_info(xrefs=True)
    if len(infos) != 1 or page.rotation or page.get_cdrawings():
        return None
    im = infos[0]
    a, b, c, d = im["transform"][:4]
    if not im["xref"] or im.get("has-mask") or abs(b) > .01 or abs(c) > .01 or a <= 0 or d <= 0:
        return None
    r = pymupdf.Rect(im["bbox"])
    if abs(r & page.rect) < .97 * abs(page.rect) or abs(r) > 1.03 * abs(page.rect):
        return None
    x = doc.extract_image(im["xref"])
    if x.get("ext") != "jpeg" or x.get("colorspace") not in (1, 3) or len(x["image"]) > most:
        return None
    return x["image"], x["width"], x["height"]


def page_picture(doc, i: int, most: int) -> tuple:
    """Page i as (jpeg bytes, width, height), about `most` bytes at the largest."""
    page = doc[i]
    own = _own_jpeg(doc, page, most)
    if own:
        return own
    z = LONG / (max(page.rect.width, page.rect.height) or 1)
    # no bigger than the scan itself: a small scan blown up is only a bigger file (4 MB came out as 18)
    dots = [im["width"] / (pymupdf.Rect(im["bbox"]).width or 1) for im in page.get_image_info()]
    if dots:
        z = min(z, max(max(dots), 900 / (max(page.rect.width, page.rect.height) or 1)))
    px = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False, colorspace=pymupdf.csRGB)
    img = Image.frombytes("RGB", (px.w, px.h), px.samples)
    small = np.asarray(img.resize((64, 64))).astype(int)
    if np.percentile(small.max(2) - small.min(2), 98) < 12:
        img = img.convert("L")  # black and white: smaller, and no colour noise on e-ink
    for q, side in ((85, LONG), (70, LONG), (65, 1400), (55, 1100)):
        if max(img.size) > side:
            img.thumbnail((side, side))
        b = io.BytesIO()
        img.save(b, "JPEG", quality=q, optimize=True)
        if b.tell() <= most:
            break
    return b.getvalue(), img.width, img.height


_CSS = ("html,body{margin:0;padding:0}img{display:block;width:100%;height:100%}"
        ".end{font-family:sans-serif;font-size:44px;line-height:1.5;padding:300px 120px 0}")


def _page(title: str, w: int, h: int, body: str) -> str:
    return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml">'
            f'<head><title>{title}</title><meta name="viewport" content="width={w}, height={h}"/>'
            f'<link rel="stylesheet" type="text/css" href="c.css"/></head><body>{body}</body></html>')


def _contents(doc, n: int, title: str) -> list:
    """[(entry, page index)]: the PDF's bookmarks, else the start and every 25th page of a long book."""
    out = [(re.sub(r"\s+", " ", t).strip()[:120], p - 1) for lv, t, p in doc.get_toc() if lv < 3 and 1 <= p <= n]
    out = [e for e in out if e[0]]
    if out:
        return out
    return [(title, 0)] + ([(f"Page {k + 1}", k) for k in range(25, n, 25)] if n > 30 else [])


def build(doc, title: str, author: str = "", lang: str = "en", end: str = "", buy: tuple | None = None) -> bytes:
    """The fixed-layout EPUB. `end` is the text of one last page (the free part), `buy` its (link, words)."""
    esc = lambda s: html.escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s))
    n, t = len(doc), esc(title)
    most = min(1_500_000, max(60_000, BOOK_BYTES // n))
    uid, now = f"urn:uuid:{uuid.uuid4()}", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    toc = [(esc(e), i) for e, i in _contents(doc, n, title)]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:'
                   'opendocument:xmlns:container"><rootfiles><rootfile full-path="EPUB/content.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("EPUB/c.css", _CSS)
        man, spine, size = [], [], (1200, 1600)
        for i in range(n):
            data, w, h = page_picture(doc, i, most)
            size = size if i else (w, h)
            z.writestr(f"EPUB/p{i + 1}.jpg", data, zipfile.ZIP_STORED)
            z.writestr(f"EPUB/p{i + 1}.xhtml", _page(f"Page {i + 1}", w, h, f'<img src="p{i + 1}.jpg" alt="Page {i + 1}"/>'))
            man.append(f'<item id="i{i + 1}" href="p{i + 1}.jpg" media-type="image/jpeg"'
                       + (' properties="cover-image"' if not i else "") + "/>"
                       f'<item id="p{i + 1}" href="p{i + 1}.xhtml" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="p{i + 1}"/>')
        if end:
            link = f'<p><a href="{html.escape(buy[0])}">{esc(buy[1])}</a></p>' if buy else ""
            z.writestr("EPUB/end.xhtml", _page("The rest of this book", 1200, 1600,
                       f'<div class="end"><h1>The rest of this book</h1><p>{esc(end)}</p>{link}</div>'))
            man.append('<item id="end" href="end.xhtml" media-type="application/xhtml+xml"/>')
            spine.append('<itemref idref="end"/>')
            toc.append(("The rest of this book", None))
        href = lambda i: "end.xhtml" if i is None else f"p{i + 1}.xhtml"
        z.writestr("EPUB/nav.xhtml", '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
                   f'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>{t}</title></head><body>'
                   '<nav epub:type="toc"><ol>' + "".join(f'<li><a href="{href(i)}">{e}</a></li>' for e, i in toc)
                   + '</ol></nav><nav epub:type="page-list" hidden="hidden"><ol>'
                   + "".join(f'<li><a href="p{i + 1}.xhtml">{i + 1}</a></li>' for i in range(n)) + "</ol></nav></body></html>")
        z.writestr("EPUB/toc.ncx", '<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" '
                   f'version="2005-1"><head><meta name="dtb:uid" content="{uid}"/></head><docTitle><text>{t}</text></docTitle><navMap>'
                   + "".join(f'<navPoint id="n{k}" playOrder="{k}"><navLabel><text>{e}</text></navLabel>'
                             f'<content src="{href(i)}"/></navPoint>' for k, (e, i) in enumerate(toc, 1)) + "</navMap></ncx>")
        who = f"<dc:creator>{esc(author)}</dc:creator>" if author else ""
        z.writestr("EPUB/content.opf", '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
                   f'unique-identifier="uid" xml:lang="{lang}" prefix="rendition: http://www.idpf.org/vocab/rendition/#">'
                   f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">{uid}</dc:identifier><dc:title>{t}</dc:title>'
                   f'<dc:language>{lang}</dc:language>{who}<meta property="dcterms:modified">{now}</meta>'
                   # one page at a time: two side by side would put a right-to-left manga's pages in the wrong order
                   '<meta property="rendition:layout">pre-paginated</meta><meta property="rendition:spread">none</meta>'
                   '<meta property="rendition:orientation">auto</meta><meta name="cover" content="i1"/>'
                   '<meta name="fixed-layout" content="true"/>'
                   f'<meta name="original-resolution" content="{size[0]}x{size[1]}"/></metadata>'
                   '<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                   '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/><item id="css" href="c.css" media-type="text/css"/>'
                   + "".join(man) + '</manifest><spine toc="ncx">' + "".join(spine) + "</spine></package>")
    return out.getvalue()
