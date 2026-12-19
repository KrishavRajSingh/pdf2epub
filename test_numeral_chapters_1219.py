"""anotherlevl 12-19 (r/ebooks buyer, Time Tunnel, a browned 1964 paperback scan, whole book paid):
the chapters open on a big "2" over a double rule, no title. The number was dropped as a page number,
so the book had no chapters: the novel ran on under the title page and the copyright lines. Two openers
went into pictures (number + rules + three lines of prose, those lines twice), the cover was only the
shelf tile, and the title page came out as three loose lines.

Run: python3 test_numeral_chapters_1219.py
"""
import io, os, sys, tempfile, zipfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
import app as pdf2epub

W, H = 390, 690
PROSE = ("When Harrison woke next morning before he opened his eyes he was aware of violently conflicting "
         "emotional states and on the one hand he wished bitterly that he had never essayed to write a "
         "doctoral thesis that needed research in the old libraries of Paris and the provinces")


def lines(text, n=10):
    ws, out = text.split(), []
    while ws:
        out.append(" ".join(ws[:n]))
        ws = ws[n:]
    return out


def opener(doc, paper, ink, num="2", fraction=False):
    p = doc.new_page(width=W, height=H)
    p.draw_rect(p.rect, color=None, fill=(paper,) * 3)
    c = (ink,) * 3
    p.insert_text((60, 280), num, fontname="hebo", fontsize=40, color=c)
    p.draw_line((15, 296), (190, 296), color=c, width=1.5)  # the double rule, half the column wide
    p.draw_line((30, 304), (160, 304), color=c, width=1.0)
    y = 325
    if fraction:
        p.insert_text((20, y), "Total = $8,000 / $3,400 = 2.35", fontsize=9, color=c)
        y += 20
    for k, ln in enumerate(lines(PROSE * 3)[:22]):
        p.insert_text((40 if k == 0 else 15, y), " ".join(ln.split()[:6]) if k == 0 else ln, fontsize=9, color=c)
        y += 14
    return p


def main():
    doc = pymupdf.open()
    opener(doc, 0.55, 0.3)
    opener(doc, 1.0, 0.0)
    opener(doc, 1.0, 0.0, fraction=True)
    brown, white, frac = doc
    assert pdf2epub._exhibit_boxes(brown) == [], "chapter number + double rule + prose boxed (browned paper)"
    assert pdf2epub._exhibit_boxes(white) == [], "chapter number + double rule + prose boxed"
    assert pdf2epub._exhibit_boxes(frac), "a rule with a sum under it must still be a picture"

    prose = " ".join(PROSE.split()) + "."
    pages = ["PYRAMID BOOKS\n\nMURRAY LEINSTER\n\nTIME TUNNEL",
             "COMMUTERS IN TIME\n\n\u25baTHE SCIENTIST\n\nwho feared to meddle with the past\n\n\u25baTHE MERCHANT\n\ngreedy",
             "TIME TUNNEL\n\nMURRAY LEINSTER\n\nPYRAMID BOOKS \u2022 NEW YORK",
             "TIME TUNNEL\n\nA PYRAMID BOOK\u2014First printing, July 1964\n\nCopyright, 1964, by Will F. Jenkins",
             prose]  # chapter 1: the reader missed its big "1"
    n = 8
    for k in range(3):
        pages.append(("%d\n\nTime Tunnel\n\n" if n % 2 == 0 else "Time Tunnel\n\n%d\n\n") % n + prose)
        n += 1
    for ch in range(2, 6):
        for k in range(4):
            if k == 0:
                pages.append("%d\n\n%s" % (ch, prose))
            else:
                pages.append(("%d\n\nTime Tunnel\n\n" if n % 2 == 0 else "Time Tunnel\n\n%d\n\n") % n + prose)
            n += 1
    assert pdf2epub._numeral_chapters(pages) == {4: 1, 8: 2, 12: 3, 16: 4, 20: 5}, pdf2epub._numeral_chapters(pages)
    chs = pdf2epub.ocr_chapters(pages)
    h1 = [t for ch in chs for k, t in ch if k == "h1"]
    assert h1 == ["1", "2", "3", "4", "5"], h1
    assert not any("Copyright" in t for ch in chs[1:] for _, t in ch), "copyright lines inside chapter 1"
    # page numbers that count up page by page over prose are no chapters
    folios = ["%d\n\n%s" % (k, prose) for k in range(3, 30)]
    assert pdf2epub._numeral_chapters(folios) == {}, "page numbers read as chapter numbers"

    # the cover is a page of the book (first, in reading order), not only the shelf tile
    cover = pdf2epub._jpeg(brown.get_pixmap(dpi=30))
    data = pdf2epub.build_epub(chs, "Time Tunnel", "Murray Leinster", "en", cover, cover_page=True)
    opf = next(zipfile.ZipFile(io.BytesIO(data)).read(n).decode() for n in zipfile.ZipFile(io.BytesIO(data)).namelist()
               if n.endswith(".opf"))
    spine = opf[opf.index("<spine"):]
    assert spine.index('idref="cover"') < spine.index('idref="nav"'), "cover page not first"
    assert 'idref="cover" linear="no"' not in spine, "cover page skipped by readers"

    # the title page goes in as a picture of the page, its loose lines dropped
    book = pymupdf.open()
    for _ in range(24):
        book.new_page(width=W, height=H)
    texts = ["", "", "TIME TUNNEL\n\nMURRAY LEINSTER\n\nPYRAMID BOOKS \u2022 NEW YORK"] + [prose] * 21
    figs = {}
    pdf2epub.scan_title_pages(book, texts, figs, "Time Tunnel")
    assert 2 in figs and texts[2] == "", "title page not kept as a picture"
    assert 3 not in figs, "a prose page went into a picture"
    print("ok test_numeral_chapters_1219")


if __name__ == "__main__":
    main()
