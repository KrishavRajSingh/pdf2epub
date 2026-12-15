"""A compound split at a line end keeps its hyphen; a word the typesetter split is joined
(anotherlevl 12-15, r/ebooks: "bargain-priced" came out "bargainpriced", "single-minded" "singleminded").

No word list decides: the book's own text does. Run: python3 test_hyphen_compounds.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as pdf2epub

FILL = ("A bargain-basement sale drew an open-minded crowd. The priced goods were minded by "
        "the clerk, and the stock sat on the shelf for a week. ")
BARE = "A bargain is a bargain and a single man stays single. The stock sat on the shelf for a week. "


def body(chapters):
    return " ".join(t for ch in chapters for _, t in ch if isinstance(t, str))


def scan_path():
    page = ("Chapter One\n\nThe shop sold bargain-\npriced goods to a single-\nminded crowd that came every "
            "morning for a dis-\ncount on old stock, and some-\nthing else. Something new.\n\n" + FILL)
    out = body(pdf2epub.ocr_chapters([page]))
    for want in ("bargain-priced", "single-minded", "discount", "something else"):
        assert want in out, (want, out)
    assert "bargainpriced" not in out and "some-thing" not in out and "dis-count" not in out, out
    # both halves plain words, but never in a compound in this book: no hyphen ("notice-able", "under-stood")
    out = body(pdf2epub.ocr_chapters(["It was notice-\nable and under-\nstood, black-\nness.\n\nA black-haired man. " + BARE]))
    assert "noticeable" in out and "understood" in out and "blackness" in out, out
    # written hyphenated elsewhere in the book: hyphen kept even for short halves ("co-op")
    out = body(pdf2epub.ocr_chapters(["The co-\nop shop opened.\n\nThe co-op shop closed. " + FILL]))
    assert out.count("co-op") == 2, out
    # written joined elsewhere: joined ("cooperate"), though "co" is no word
    out = body(pdf2epub.ocr_chapters(["They would co-\noperate.\n\nThey cooperate now. " + FILL]))
    assert "co-operate" not in out and out.count("cooperate") == 2, out


def text_path():
    pdf2epub._HY.seen = pdf2epub.Counter()
    assert pdf2epub._join(["the shop sold bargain-", "priced goods"]) == "the shop sold bargainpriced goods"
    ch = [[("h1", "One"), ("p", pdf2epub._join(["the shop sold bargain-", "priced goods and a dis-", "count."])),
           ("p", FILL)]]
    out = body(pdf2epub._rehyphen(ch))
    assert "bargain-priced" in out and "discount" in out, out
    # soft hyphens (InDesign) are always the typesetter's: never put back
    pdf2epub._HY.seen = pdf2epub.Counter()
    out = body(pdf2epub._rehyphen([[("p", pdf2epub._join(["bargain\xad", "priced"])), ("p", FILL)]]))
    assert "bargainpriced" in out, out


if __name__ == "__main__":
    scan_path()
    text_path()
    print("ok: compounds keep their hyphen across a line end, split words join")
