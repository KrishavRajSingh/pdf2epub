"""A line at the very top of a page stays after the reference entry still open from the page above.

ponytail (12-12, Pro Git + Thinking, Fast and Slow): after a "References" or "Index" heading the
open entry was held across the page break, while the next page's first line (inside the 60 pt head
band) went out at once: "Pull Request #3 and Issue #3..." came after the next page's first line, and
the last line of the Acknowledgments landed in the Notes.
Run: python3 test_refs_page_top.py
"""
import os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
import app as pdf2epub


def main():
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 80), "References", fontsize=11)
    y = 110
    for k in range(25):
        p.insert_text((72, y), f"Line {k} of the section that talks about how to reference things.", fontsize=11)
        y += 16
    p.insert_text((72, 790), "LAST LINE OF THE FIRST PAGE goes on over the break", fontsize=11)
    q = doc.new_page()
    q.insert_text((72, 45), "FIRST LINE OF THE SECOND PAGE carries the sentence on.", fontsize=11)
    for k in range(10):
        q.insert_text((72, 80 + 16 * k), f"More text {k} on the second page of the chapter here.", fontsize=11)
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    text = [str(b[3]) for b in pdf2epub._text_blocks(doc)]
    last = next(i for i, t in enumerate(text) if "LAST LINE OF THE FIRST PAGE" in t)
    first = next(i for i, t in enumerate(text) if "FIRST LINE OF THE SECOND PAGE" in t)
    assert last < first, text[max(0, first - 2):last + 2]
    print("ok page-top line after the open reference entry")


if __name__ == "__main__":
    main()
