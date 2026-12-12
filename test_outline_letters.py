"""Jon 12-11, In the Break (Fred Moten): four outline/paragraph fixes on one synthetic book.

1. index letters "A".."W" as bookmarks no longer make the whole outline count as page navigation
2. a section title in body type at the start of a block with its paragraph becomes the section
3. "This page intentionally left blank" is dropped, never a chapter
4. a PDF that stores each printed line as its own block: a full line with no sentence end runs on
   into the next line even when that one opens with a capital ("Beauford to the clinic")
Run: python3 test_outline_letters.py
"""
import os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
import app as pdf2epub

LINES = ["The painter had been unwell for most of that winter and his friends drove",
         "Beauford to the clinic on the hill where he was placed under the care of",
         "Doctor Ferdiere, who had once treated the mental disorders of the dramatist",
         "Antonin Artaud and had written about the handling of such cases in Paris."]


def make_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 300), "This page intentionally left blank", fontsize=10)
    p = doc.new_page()
    p.insert_text((72, 80), "1. The First Chapter", fontsize=16)
    y = 120
    for _ in range(3):
        for ln in LINES:
            p.insert_text((72, y), ln, fontsize=10)  # one block per printed line
            y += 14
        y += 10
    q = doc.new_page()
    q.insert_textbox(pymupdf.Rect(72, 300, 520, 500), "Sound in Florescence (A Floating Garden) "
                     + "No reading of the words marks a ritual of the kind the music asks for here. " * 3, fontsize=10)
    for i in range(3):
        doc.new_page().insert_text((72, 80), f"More text on page {i}. " * 3, fontsize=10)
    toc = [[1, "1. The First Chapter", 2], [2, "Sound in Florescence (A Floating Garden)", 3], [1, "Index", 4]]
    toc += [[2, chr(65 + i), 4 + (i % 3)] for i in range(20)]  # A..T, more than half the outline
    doc.set_toc(toc)
    return doc.tobytes()


def main():
    doc = pymupdf.open(stream=make_pdf(), filetype="pdf")
    assert len(pdf2epub._bookmarks(doc)) >= 3, "outline thrown away"
    chapters = pdf2epub._structure(pdf2epub._text_blocks(doc), doc)
    items = [x for c in chapters for x in c if isinstance(x[1], str)]
    text = " ".join(t for _, t in items)
    assert "intentionally left blank" not in text.lower(), "blank-page line kept"
    heads = [t for k, t in items if k in ("h1", "h2", "s2", "s3")]
    assert "Sound in Florescence (A Floating Garden)" in heads, heads
    paras = [t for k, t in items if k == "p"]
    assert any("drove Beauford to the clinic" in t and "dramatist Antonin Artaud" in t for t in paras), paras[:3]
    print("ok outline letters, glued title, blank page, line-per-block paragraphs")


if __name__ == "__main__":
    main()
