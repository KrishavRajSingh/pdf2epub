"""Scanned textbooks (K L, Essentials of Treasury Management, 758-page $1 layer scan, 12-12):
Drive read every number of a formula or table ("$8,000 $3,400", "= 2.35", "$ 9,200"), but
ocr_chapters dropped each paragraph with no letter in it, so formulas and tables lost all their
figures. And the page foot "(c)2016 ASSOCIATION FOR FINANCIAL PROFESSIONALS. ALL RIGHTS RESERVED."
(68 characters) stayed on 699 pages: running heads were only looked for up to 50 characters.

Run: python3 test_scan_data.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as pdf2epub

BODY = ("The quick ratio is a more stringent measure of liquidity than the current ratio, as it excludes "
        "inventory due to that current asset's lower liquidity. The quick ratio is calculated as follows:")
FOOT = "©2016 ASSOCIATION FOR FINANCIAL PROFESSIONALS. ALL RIGHTS RESERVED."
LEFT = "ESSENTIALS OF TREASURY MANAGEMENT, FIFTH EDITION"
RIGHT = "CHAPTER 9: FINANCIAL ANALYSIS"


def _page(n: int, extra: list[str]) -> str:
    head = LEFT if n % 2 == 0 else RIGHT
    foot = FOOT if n % 7 else FOOT[:-6]  # Drive sometimes cuts the foot short ("ALL RIGHTS RES")
    return "\n\n".join([head, BODY] + extra + [BODY, str(280 + n), foot])


def _book():
    pages = [_page(n, []) for n in range(30)]
    pages[6] = _page(6, ["Current Ratio", "=", "Total Current Assets", "Total Current Liabilities",
                         "$8,000 $3,400", "= 2.35"])
    pages[9] = _page(9, ["Annual Revenues", "$15,000", "Annual Cost of Goods Sold", "$ 9,200",
                         "Ending Accounts Payable", "$ 1,600", "(1,500)", "75%"])
    return pages


def _text(chapters) -> list[str]:
    return [t for ch in chapters for k, t in ch if k != "img"]


def numbers_kept():
    out = _text(pdf2epub.ocr_chapters(_book()))
    flat = "\n".join(out)
    for want in ("$8,000 $3,400", "= 2.35", "$15,000", "$ 9,200", "$ 1,600", "(1,500)", "75%"):
        assert want in flat, f"FAIL number dropped: {want!r}"
    for n in range(30):
        assert str(280 + n) not in out, f"FAIL page number {280 + n} kept as a paragraph"
    print("ok numbers in formulas and tables are kept, page numbers are not")


def long_foot_dropped():
    out = _text(pdf2epub.ocr_chapters(_book()))
    feet = [t for t in out if "ASSOCIATION FOR FINANCIAL" in t]
    assert not feet, f"FAIL page foot kept {len(feet)} times"
    heads = [t for t in out if "ESSENTIALS OF TREASURY" in t]
    assert not heads, f"FAIL running head kept {len(heads)} times"
    assert sum(t == BODY for t in out) >= 55, "FAIL body text lost with the running heads"
    print("ok a 68-character page foot repeated on every page is dropped")



PROSE = ("The quick ratio is a more stringent measure of liquidity than the current ratio as it excludes "
         "inventory due to that current asset lower liquidity and prepaid expenses which have little to no "
         "likelihood of converting to cash in the near term for most firms").split()


def _scan_page(doc, formula=True, table=True):
    """A scanned page (a picture) with an OCR layer: prose, a fraction with its bar, a ruled table."""
    import pymupdf
    art = pymupdf.open()
    ap = art.new_page(width=420, height=600)
    lay = []  # (x, y, text) for the invisible layer

    def put(x, y, t, size=9):
        ap.insert_text((x, y), t, fontsize=size)
        lay.append((x, y, t, size))

    y = 70
    def prose_lines(n):
        nonlocal y
        for k in range(n):
            put(40, y, " ".join(PROSE[(k * 11) % 40:(k * 11) % 40 + 12]))
            y += 13
    prose_lines(6)
    if formula:
        y += 10
        put(60, y + 4, "Current Ratio =")
        put(170, y - 4, "Total Current Assets")
        ap.draw_line((165, y), (290, y), width=1)
        put(170, y + 10, "Total Current Liabilities")
        put(300, y - 4, "$8,000")
        ap.draw_line((298, y), (335, y), width=1)
        put(300, y + 10, "$3,400")
        put(340, y + 4, "= 2.35")
        y += 35
        prose_lines(4)
    if table:
        y += 10
        for k, (a, b) in enumerate([("Annual Revenues", "$15,000"), ("Annual Cost of Goods Sold", "$ 9,200"),
                                     ("Ending Inventory", "$ 2,600")]):
            ap.draw_rect((120, y + k * 16, 340, y + k * 16 + 16), width=0.8)
            ap.draw_line((260, y + k * 16), (260, y + k * 16 + 16), width=0.8)
            put(125, y + k * 16 + 11, a)
            put(270, y + k * 16 + 11, b)
        y += 60
        prose_lines(4)
    png = ap.get_pixmap(dpi=150).tobytes("png")
    pg = doc.new_page(width=420, height=600)
    pg.insert_image(pg.rect, stream=png)
    for x, yy, t, size in lay:
        pg.insert_text((x, yy), t, fontsize=size, render_mode=3)
    return pg


def exhibits_as_pictures():
    """K L (12-13): formulas, tables and diagrams on a layer scan become pictures in place."""
    import pymupdf
    doc = pymupdf.open()
    _scan_page(doc)
    _scan_page(doc, formula=False, table=False)
    boxes = pdf2epub._exhibit_boxes(doc[0])
    assert len(boxes) == 2, f"FAIL want a box for the formula and one for the table: {boxes}"
    f, t = sorted(boxes, key=lambda b: b.y0)
    assert f.y0 < 170 < f.y1 and t.y0 < 270 < t.y1, f"FAIL boxes off: {boxes}"
    assert not pdf2epub._exhibit_boxes(doc[1]), "FAIL a prose page got a picture"
    jpg = pdf2epub._strip_pen(doc[0])[0]  # the picture the layer scan already read for Drive, reused
    again = pdf2epub._exhibit_boxes(doc[0], pdf2epub._exhibit_thumb(jpg, doc[0]))
    assert len(again) == 2 and all(abs(a.y0 - b.y0) < 6 for a, b in zip(sorted(again, key=lambda b: b.y0), (f, t))), \
        f"FAIL thumbnail boxes differ: {again}"
    body = " ".join(PROSE[:12])
    drive = "\n\n".join([body, "Current Ratio =", "Total Current Assets", "Total Current Liabilities",
                         "$8,000 $3,400", "= 2.35", body, "Annual Revenues", "Annual Cost of Goods Sold",
                         "$15,000", "$ 9,200", "Ending Inventory", "$ 2,600", body])
    figs = {}
    out = pdf2epub._exhibits(doc, [drive, body], figs, {})
    paras = out[0].split("\n\n")
    assert paras == [body, "⟦fig 0⟧", body, "⟦fig 1⟧", body], f"FAIL page text: {paras}"
    assert len(figs[0]) == 2 and out[1] == body, "FAIL pictures"
    rows = [k for ch in pdf2epub.ocr_chapters(out, figs) for k, _ in ch]
    assert rows.count("img") == 2 and rows.index("img") > 0, f"FAIL pictures not in place: {rows}"
    print("ok formulas and ruled tables on a layer scan come out as pictures in place, prose pages none")


def textbook_contents():
    """K L (12-13): chapters open on "CHAPTER 14" / title over their section list; parts list their chapters;
    the index's "term, 285-286" rows are no chapters."""
    prose = " ".join(PROSE) + "."
    pages = ["CONTENTS\n\nCHAPTER 1: ROLE OF TREASURY.. 3\n\nI. Introduction.. 3\n\nCHAPTER 2: PAYMENTS.. 9"]
    pages += ["PART I\n\nIntroduction\n\nCHAPTER 1\n\nRole of Treasury"]
    for n, name in ((1, "Role of Treasury"), (2, "Payments")):
        pages.append(f"CHAPTER {n}\n\n{name}\n\nI. INTRODUCTION\n\nII. THE ROLE\n\nA. Scope\n\nB. Duties\n\nIII. SUMMARY")
        pages += [f"CHAPTER {n}: {name.upper()}\n\n{prose}\n\n{prose}\n\n{10 + k}" for k in range(8)]
    rows = ["current ratio, 285-286", "cash, 12, 40", "high-yield bonds, 133, 554n9", "FX. See foreign exchange",
            "float", "days' inventory, 287-288", "debt, 130", "equity, 548-554", "leases, 543", "loans, 61",
            "money market, 110-112", "NWC, 286"]
    pages += ["\n\n".join(rows)] * 4
    pages = [prose] * 12 + pages  # the index sits in the book's second half
    hs = [(k, t) for ch in pdf2epub.ocr_chapters(pages) for k, t in ch if k in ("h1", "part")]
    names = [t for _, t in hs]
    assert ("part", "PART I Introduction") in hs, f"FAIL part: {hs}"
    assert ("part", "CHAPTER 1 Role of Treasury") in hs and ("part", "CHAPTER 2 Payments") in hs, f"FAIL chapters: {hs}"
    assert ("part", "Index") in hs and not any("285" in t or "See" in t for t in names), f"FAIL index: {hs}"
    assert not any(t.startswith(("II. THE ROLE", "A. Scope", "CHAPTER 2: PAYMENTS")) for t in names), f"FAIL junk: {hs}"
    body = [t for ch in pdf2epub.ocr_chapters(pages) for k, t in ch if k == "p"]
    assert not any(t.startswith("CHAPTER 2: PAYMENTS") for t in body), "FAIL chapter running head kept in the text"
    print("ok textbook chapters open on their opener page, parts and the index are one entry each")


if __name__ == "__main__":
    numbers_kept()
    long_foot_dropped()
    exhibits_as_pictures()
    textbook_contents()
