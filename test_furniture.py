"""Page furniture keys (11-22 QA): a footer whose page number is a symbol-font glyph must key the
same on every page, and a glyph alone must key to "" so it is dropped, not kept as a heading."""
from app import _furn_key, DROP_CAP

assert _furn_key(" Free eBooks at Planet eBook.com") == _furn_key(" Free eBooks at Planet eBook.com") \
    == "free ebooks at planet ebook.com"
assert _furn_key("Moby Dick ") == _furn_key("Moby Dick 12") == "moby dick"
assert _furn_key("") == "" and _furn_key("\x18") == "" and _furn_key("214") == ""
assert _furn_key("It was a bright cold day") == "it was a bright cold day"
assert all(DROP_CAP.fullmatch(t) for t in ("I", "W", "‘", "‘I"))
assert not any(DROP_CAP.fullmatch(t) for t in ("It", "a", "12", "IV"))

# (IulianXD 12-18) a book page on a bigger sheet: its foot is far above the sheet's edge, and the series name
# beside the folio came out between two paragraphs of the story
import pymupdf
import app

SENT = ("The old house stood near the river and nobody", "walked past its garden before the morning work", "began, so the dog slept on.")


def book(foot, note=False, pages=24):
    d = pymupdf.open()
    for n in range(1, pages + 1):
        p = d.new_page(width=420, height=595)
        for k in range(24):
            word = f"{chr(97 + n)}{chr(97 + k)}"  # no two lines alike: a line on every page is furniture itself
            p.insert_text((60 + (14 if k % 3 == 0 else 0), 60 + 14 * k), SENT[k % 3].replace("the", "the " + word, 1), fontsize=11)
        p.insert_text((190, foot - 8), str(n), fontsize=10)
        if note:
            p.insert_text((60, foot - 45 + n % 3 * 5), f"{n} See the {chr(96 + n) * 3} letter of May {1900 + n}", fontsize=7.5)
        p.insert_text((205, foot), "fiction connection" if n % 2 == 0 else "Paula Hawkins", fontsize=7.5)
    d = pymupdf.open(stream=d.tobytes(), filetype="pdf")
    return " | ".join(t for ch in app._structure(app._text_blocks(d), d) for _, t in ch if isinstance(t, str))


for foot in (560, 485, 440):
    out = book(foot)
    assert "fiction connection" not in out and "Paula Hawkins" not in out, (foot, out[:400])
    assert out.count("walked past its garden before the") == 24 * 8, (foot, out.count("walked past its garden before the"))
out = book(485, note=True)  # a footnote at the same place is not a running foot
assert out.count(" letter of May 19") == 24 and "fiction connection" not in out, out[-400:]
print("ok: furniture keys")
