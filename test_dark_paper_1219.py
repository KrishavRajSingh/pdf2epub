"""davehasl19 12-19 (r/ebooks DM, Futures Unlimited, a browned 1969 paperback scan, 20-page preview):
the contents page, the acknowledgments and a page of prose went into pictures, and the first story's
title went into a picture too, so the preview's contents was "PYRAMID BOOKS / A PYRAMID BOOK" and
the story opened under the copyright page.

Two causes in _exhibit_boxes: the paper was grey 140, as dark as the fixed ink cut, so blank paper
made "rules"; and the story's title is ruled off from its byline, which read as a one-rule table.

Run: python3 test_dark_paper_1219.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
import app as pdf2epub

W, H = 276, 490
PROSE = ("Latour the great little French doctor drew himself out of the depths of the big chair and "
         "the light from the fireplace fell ruddily upon his keen face as he spoke of the war and of "
         "the clinic unsurpassed for the psychologist even more than for the surgeon who worked there")


def lines(text, n=9):
    ws, out = text.split(), []
    while ws:
        out.append(" ".join(ws[:n]))
        ws = ws[n:]
    return out


def page(doc, paper, ink, title=False, table=False, short=False):
    p = doc.new_page(width=W, height=H)
    p.draw_rect(p.rect, color=None, fill=(paper,) * 3)
    y = 60
    if title:
        p.insert_text((20, y), "THREE LINES OF", fontname="hebo", fontsize=16, color=(ink,) * 3)
        p.insert_text((20, y + 20), "OLD FRENCH", fontname="hebo", fontsize=16, color=(ink,) * 3)
        p.draw_line((15, y + 30), (262, y + 30), color=(ink,) * 3, width=1.5)
        p.insert_text((170, y + 48), "by A. MERRITT", fontname="hebo", fontsize=9, color=(ink,) * 3)
        y += 75
    if table:
        p.draw_line((15, y), (262, y), color=(ink,) * 3, width=1.5)
        for k, row in enumerate(["Total current assets 8,000", "Total current liabilities 3,400", "Ratio = 2.35"]):
            p.insert_text((20, y + 14 + 12 * k), row, fontsize=8, color=(ink,) * 3)
        y += 60
    for k, ln in enumerate(lines(PROSE * 3)[:24]):
        if short and k % 4:
            ln = " ".join(ln.split()[:3])
        if k % 4 == 3 and not short:
            ln = '"Nothing." It was the surgeon'  # dialogue: short lines, as on the book's page 12
        p.insert_text((15 if k % 4 else 24, y), ln, fontsize=8.5, color=(ink,) * 3)
        y += 12
    return p


def main():
    doc = pymupdf.open()
    page(doc, 0.55, 0.3)  # paper grey 140, ink grey 77
    page(doc, 0.55, 0.3, title=True)
    page(doc, 1.0, 0.0, title=True)
    page(doc, 1.0, 0.0, table=True)
    page(doc, 0.55, 0.3, short=True)  # the old scan layer cut lines into bits of 1-4 words
    brown, titled, white_title, white_table, brown_bits = doc
    assert pdf2epub._exhibit_boxes(brown_bits) == [], "browned paper read as rules: page of short lines boxed"
    assert pdf2epub._exhibit_boxes(brown) == [], "browned paper read as rules: prose page boxed"
    assert pdf2epub._exhibit_boxes(titled) == [], "story title + rule + byline boxed on browned paper"
    assert pdf2epub._exhibit_boxes(white_title) == [], "story title + rule + byline boxed"
    assert pdf2epub._exhibit_boxes(white_table), "a ruled table with figures must still be a picture"

    # the contents page as Drive read it: bylines under (or after) the titles, page numbers in a heap
    contents = ("CONTENTS\n\n1. THREE LINES OF OLD FRENCH\n\nby A. Merritt\n\n2. THE CALLISTAN MENACE by Isaac Asimov"
                "\n\n3. THE HASHISH MAN\n\nby Lord Dunsany\n\n4. THE WEIGHER OF SOULS\n\nby Andre Maurois\n\n"
                "5. THE HORROR OF THE HEIGHTS\n\n7\n\n28\n\n45\n\n50\n\nby A. Conan Doyle\n\n..109\n\n"
                "6. IT HAPPENED TOMORROW\n\n7. EXILE OF THE EONS\n\nby Robert Bloch\n\nby Arthur C. Clarke\n\n.154\n\n.193")
    got = [t for _, t in pdf2epub._contents_entries([contents])]
    assert got == ["THREE LINES OF OLD FRENCH", "THE CALLISTAN MENACE", "THE HASHISH MAN", "THE WEIGHER OF SOULS",
                   "THE HORROR OF THE HEIGHTS", "IT HAPPENED TOMORROW", "EXILE OF THE EONS"], got
    prose = " ".join(PROSE.split()) + "."
    pages = ["FUTURES UNLIMITED\n\nEdited by ALDEN NORTON", contents,
             "THREE LINES OF\n\nOLD FRENCH\n\nby A. MERRITT\n\n" + prose]
    for n in range(8, 20):
        head = "%d\n\nFUTURES UNLIMITED" % n if n % 2 == 0 else \
            {9: "Three Lines of Old French e 9", 11: "Three Lines of Ola French \u2022 11"}.get(n, "Three Lines of Old French \u2022 %d" % n)
        pages.append(head + "\n\n" + prose)
    pages.append("THE CALLISTAN\n\nMENACE\n\nby ISAAC ASIMOV\n\n" + prose)
    h1 = [t for ch in pdf2epub.ocr_chapters(pages) for k, t in ch if k == "h1"]
    assert h1 == ["THREE LINES OF OLD FRENCH", "THE CALLISTAN MENACE"], h1
    print("ok test_dark_paper_1219")


if __name__ == "__main__":
    main()
