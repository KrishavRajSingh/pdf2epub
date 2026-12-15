"""A PDF with no bookmarks: the printed contents page becomes the EPUB's contents.

ponytail (r/ebooks 12-12, anotherlevl): the built contents matched nothing the book printed, the
printed contents stayed in as dead text, and a chapter title alone at the top of its first page was
dropped because the running head repeats it on every page of the chapter.
Run: python3 test_printed_contents.py
"""
import io, os, tempfile, zipfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
import app as pdf2epub

TITLES = ["The Long Road North", "A House by the Water", "Winter Comes Early", "What the River Kept"]
BODY = ("She walked along the bank for most of the morning and thought about the letter in her coat. "
        "Nobody had told her the town would be this quiet, or that the bridge would be gone. ") * 6


def make_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((200, 300), "THE RIVER BOOK", fontsize=24)
    toc = doc.new_page()
    toc.insert_text((72, 90), "Contents", fontsize=16)
    starts, pg = [], 1
    for t in TITLES:
        starts.append(pg)
        pg += 3
    for i, (t, s) in enumerate(zip(TITLES, starts)):
        toc.insert_text((72, 140 + 24 * i), t, fontsize=11)
        toc.insert_text((480, 140 + 24 * i), str(s), fontsize=11)
    folio = 1
    for t in TITLES:
        for k in range(3):
            page = doc.new_page()
            # running head = the chapter's own title, same size as the title line on its first page
            if k == 0:
                page.insert_text((72, 50), t, fontsize=11)
            else:
                page.insert_text((200, 40), t, fontsize=9)
            page.insert_textbox(pymupdf.Rect(72, 90, 520, 760), BODY, fontsize=11)
            page.insert_text((300, 800), str(folio), fontsize=9)
            folio += 1
    assert not doc.get_toc()
    raw = doc.tobytes()
    doc.close()
    return raw


def main():
    doc = pymupdf.open(stream=make_pdf(), filetype="pdf")
    chapters = pdf2epub._structure(pdf2epub._text_blocks(doc), doc)
    heads = [c[0][1] for c in chapters if c and c[0][0] == "h1"]
    for t in TITLES:
        assert t in heads, (t, heads)
    text = " ".join(str(x[1]) for c in chapters for x in c)
    # the printed contents page is gone: its entries are the EPUB's contents now
    assert "Contents" not in heads, heads
    assert text.count("The Long Road North") <= 2, text.count("The Long Road North")
    print("ok printed contents -> chapters:", heads)


def make_ebook_pdf() -> bytes:
    """anotherlevl 12-12 (Thinking, Fast and Slow): an ebook-made PDF, contents with no page numbers over
    two pages, numbered chapters under unnumbered "Part I. ..." lines, "Part 1" alone on a page and the
    part's title alone on the next, chapter 6 named like Part II, sections in heading type."""
    doc = pymupdf.open()
    doc.new_page().insert_text((200, 300), "THE RIVER BOOK", fontsize=24)
    rows = ["Contents", "Introduction", "Part I. Two Shores"] + [f"{i}. {t}" for i, t in enumerate(CH[:4], 1)]
    more = [f"{i}. {t}" for i, t in enumerate(CH[4:6], 5)] + ["Part II. Long Water", f"6. {CH[6]}", "Notes", "Index"]
    for page_rows in (rows, more):
        pg = doc.new_page()
        for k, r in enumerate(page_rows):
            pg.insert_text((72, 90 + 24 * k), r, fontsize=16 if r == "Contents" else 11)

    def text_page(title=None, sect=None, extra=""):
        pg = doc.new_page()
        y = 90
        if title:
            pg.insert_text((72, 60), title, fontsize=18)
        if sect:
            pg.insert_text((72, 90), sect, fontsize=14)
            y = 110
        pg.insert_textbox(pymupdf.Rect(72, y, 520, 760), extra + BODY, fontsize=11)

    text_page("Introduction")
    for part, name, chs in (("Part 1", "Two Shores", CH[:6]), ("Part 2", "Long Water", CH[6:])):
        doc.new_page().insert_text((250, 300), part, fontsize=22)
        doc.new_page().insert_text((230, 300), name, fontsize=22)
        for t in chs:
            text_page(t)
            text_page(None, "Speaking of " + t)
    text_page("Notes", None, "1. A note on the shore. ")
    text_page("Index", None, "bridge 12, river 40. ")
    assert not doc.get_toc()
    return doc.tobytes()


CH = ["The Long Road North", "A House by the Water", "Winter Comes Early", "What the River Kept",
      "The Ferryman", "Salt and Iron", "Long Water"]


def ebook():
    doc = pymupdf.open(stream=make_ebook_pdf(), filetype="pdf")
    chapters = pdf2epub._structure(pdf2epub._text_blocks(doc), doc)
    heads = [c[0][1] for c in chapters if c and c[0][0] == "h1"]
    want = ["Introduction", "Part I. Two Shores", *CH[:6], "Part II. Long Water", CH[6], "Notes", "Index"]
    assert heads[-len(want):] == want, heads
    secs = [x[1] for c in chapters for x in c if x[0] == "s2"]
    assert "Speaking of The Ferryman" in secs, secs  # a heading the contents does not list is a section
    print("ok ebook contents, no page numbers, parts:", len(heads), "chapters")


DESIGNED = [("Acknowledgments", "ix", None), ("Prelude", "1", None),
            ("Toward a Politics of Immediation", "15", "one"),
            ("Experimenting Immediation: Collaboration and the Politics of Fabulation", "33", "two"),
            ("Me Lo Dijo un Pajarito: Neurodiversity, Black Life, and the University as We Know It", "51", "three"),
            ("Notes", "69", None)]


def make_designed_pdf() -> bytes:
    """(Jon 12-15, Erin Manning's Duke books) the contents on a spread: the left page only bare chapter
    numbers and two entries, the right page "Contents" with titles over two rows and " * " before the
    page number in small caps ("notEs * 69"); each chapter page sets its number word and title after
    the body text in the PDF, a long title over three rows; the notes are headed "Chapter 1. ..."."""
    doc = pymupdf.open()
    doc.new_page().insert_text((200, 300), "Immediation", fontsize=24)
    left = doc.new_page()
    left.insert_text((72, 200), "acknowlEDgMEnts   ix", fontsize=10)
    left.insert_text((72, 230), "PrEluDE   1", fontsize=10)
    for k in range(1, 4):  # the numbers of the 3 chapters, in a column of their own
        left.insert_text((500, 200 + 40 * k), str(k), fontsize=10)
    right = doc.new_page()
    right.insert_text((400, 60), "Contents", fontsize=12)
    rows = ["Toward a Politics of Immediation * 15", "Experimenting Immediation: Collaboration",
            "and the Politics of Fabulation * 33", "Me Lo Dijo un Pajarito: Neurodiversity, Black Life,",
            "and the University as We Know It * 51", "notEs * 69"]
    for k, r in enumerate(rows):
        right.insert_text((72, 200 + 24 * k), r, fontsize=10)
    for title, _, word in DESIGNED:
        for k in range(3):
            page = doc.new_page()
            page.insert_textbox(pymupdf.Rect(72, 200, 520, 760), BODY, fontsize=10)
            if k == 0:  # the title goes in after the body: last in the PDF's reading order
                lines = [title] if len(title) < 40 else \
                    ([title[:40], title[40:]] if "Fabulation" in title else
                     ["Me Lo Dijo un Pajarito:", "Neurodiversity, Black Life, and", "the University as We Know It"])
                if word:
                    page.insert_text((72, 100), word, fontsize=10)
                for j, ln in enumerate(lines):
                    page.insert_text((72, 120 + 16 * j), ln.strip(), fontsize=11)
            if title == "Notes" and k == 1:
                page.insert_text((72, 180), "Chapter 1. Toward a Politics of Immediation", fontsize=11)
    raw = doc.tobytes()
    doc.close()
    return raw


def designed():
    doc = pymupdf.open(stream=make_designed_pdf(), filetype="pdf")
    chapters = pdf2epub._structure(pdf2epub._text_blocks(doc), doc)
    heads = [c[0][1] for c in chapters if c and c[0][0] == "h1"]
    want = [t for t, _, _ in DESIGNED]  # "acknowlEDgMEnts", "PrEluDE", "notEs": small caps set right
    assert heads[-len(want):] == want, heads
    firsts = [c[1][1] for c in chapters if c and c[0][0] == "h1" and len(c) > 1]
    assert not any(f in ("one", "two", "three") for f in firsts), firsts  # the number word goes with the title
    secs = [x[1] for c in chapters for x in c if x[0] == "s2"]
    assert "Chapter 1. Toward a Politics of Immediation" in secs, secs  # a notes head, not a chapter
    print("ok designed contents spread, wrapped titles, small caps:", len(heads), "chapters")


if __name__ == "__main__":
    main()
    ebook()
    designed()
