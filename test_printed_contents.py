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


if __name__ == "__main__":
    main()
