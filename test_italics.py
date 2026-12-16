"""Italics in the PDF stay italic in the EPUB (anotherlevl 12-16: "typography not reproduced";
Greenblatt's book titles and stressed words came out plain).

Run: python3 test_italics.py
"""
import io, os, sys, tempfile, zipfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
from fastapi.testclient import TestClient
import app as pdf2epub

ON, OFF = pdf2epub.IT_ON, pdf2epub.IT_OFF


def text_pdf():
    doc = pymupdf.open()
    body = ("Plain words fill this line so the page reads as a book. " * 6)
    for i in range(3):
        page = doc.new_page()
        page.insert_htmlbox(page.rect + (72, 72, -72, -72),
            f"<h1>Chapter {i + 1}</h1><p>{body}Each morning he read <i>The Wall Street Journal</i> "
            f"before work, and you <i>can</i> too. The Wall Street was quiet. {body}</p>")
    return doc.tobytes()


def epub_text(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))


def main():
    # text PDF, through the site
    r = TestClient(pdf2epub.app).post("/convert", files={"f": ("it.pdf", text_pdf(), "application/pdf")})
    assert r.status_code == 200, r.text[:200]
    x = epub_text(r.content)
    assert x.count("<i>The Wall Street Journal</i>") == 3, x[:2000]
    assert x.count("you <i>can</i> too") == 3, x[:2000]
    assert "The Wall Street was quiet" in x and "<i>The Wall Street was" not in x

    # scan path: the old layer's words find the Drive text by their neighbours
    words = [(w, False) for w in "and Okay so my friend said reruns of".split()] + [("Gilligaris", True), ("Island", True)] \
        + [(w, False) for w in "hold more appeal".split()] + [("can", True)] + [("help", False)]
    ch = [[("h1", "Chapter 1"), ("p", "Okay so my friend said reruns of Gilligan's Island hold more appeal.")],
          [("p", "It can help, and you can see why.")]]
    out = pdf2epub._mark_italics(ch, words)
    assert out[0][1][1] == f"Okay so my friend said reruns of {ON}Gilligan's Island{OFF} hold more appeal.", out[0][1]
    # the layer lost two words: "said" ... "hold" now spans 4 words for a 2-word run, too far to mark
    gap = [w for w in words if w[0] not in ("reruns", "of")]
    assert ON not in pdf2epub._mark_italics(ch, gap)[0][1][1]
    # "can" alone with "appeal" before it in the layer (no such text here) and "help" after: not near
    # enough context for a 3-letter word, so the second "can" stays plain too
    assert out[1][0][1].count(ON) <= 1 and "you can see" in out[1][0][1], out[1][0]
    assert pdf2epub._ital(f"A {ON}B & C{OFF}") == "A <i>B &amp; C</i>"
    assert pdf2epub._clean(f"{ON}x{OFF}") == "x"

    # a book set wholly in a font named Italic: nothing to tell apart, nothing marked
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page().insert_text((72, 72), "All of this is one italic face. " * 5, fontname="tiit")
    assert pdf2epub.italic_runs(doc) == []
    print("ok")


if __name__ == "__main__":
    main()
