"""_suspect flags books whose structure a glance would call broken (log only).

Run: python3 test_suspect.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
import app
from app import _suspect, suspect_rebuild

PARA = ("p", "word " * 400)


def book(n_ch, paras=3):
    return [[("h1", f"Chapter {i}")] + [PARA] * paras for i in range(n_ch)]


def main():
    # 11-18 novel before the fix: 954 chapters in 404 pages
    assert _suspect(book(954, 0), 404) == "chapters"
    # 11-14 memoir before the fix: 207 chapters in 370 pages
    assert _suspect(book(207), 370) == "chapters"
    # the same novel after the fix, a normal novel, a short paper
    assert _suspect(book(54), 404) == ""
    assert _suspect(book(30), 300) == ""
    assert _suspect(book(3), 12) == ""
    # many chapters of a sentence or two each: paragraph starts read as headings
    assert _suspect([[("h1", "x"), ("p", "a few words here")]] * 30, 200) == "tiny-chapters"
    print("ok: suspect")
    rebuild()


def rebuild():
    # P-suspect-ai-pass (12-09): a paid book flagged suspect is read again from the page pictures.
    # Fake reader: each page is a chapter opening, so 6 pages make a few real chapters, not hundreds.
    doc = pymupdf.open()
    for i in range(6):
        doc.new_page().insert_textbox(pymupdf.Rect(72, 72, 520, 760), ("word " * 300), fontsize=11)
    body = "It was a bright cold day in April, and the clocks were striking thirteen. " * 12
    def read(img, lang):
        return "CHAPTER ONE\n\n" + body + "\n\n" + body
    ch = suspect_rebuild(doc, read=read)
    assert ch and not _suspect(ch, len(doc)), ch and len(ch)
    words = sum(len(t.split()) for c in ch for k, t in c if k == "p" and isinstance(t, str))
    assert words > 1000, words
    # a failed read keeps the book as it was
    assert suspect_rebuild(doc, read=lambda img, lang: None) is None
    print("ok: suspect rebuild")


if __name__ == "__main__":
    main()
