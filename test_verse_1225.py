"""Poetry books keep their lines, indents and stanza gaps; other books are never read as verse (12-25)."""
import re
from collections import Counter

import pymupdf

import app
import verse

NB, BR = verse.NB, verse.BREAK
STOP = ["Because I could not stop for Death;", "He kindly stopped for me;", "The Carriage held but just Ourselves", "And Immortality.", None,
        "We slowly drove, He knew no haste;", "And I had put away", "My labor and my leisure too,", "For His Civility"]
WINGS = [(0, "Lord, who createdst man in wealth and store,"), (20, "Though foolishly he lost the same,"), (45, "Decaying more and more,"),
         (70, "Till he became"), (90, "Most poore:"), (90, "With thee"), (70, "O let me rise"), (45, "As larks, harmoniously,")]
WIND = [(0, "the wind      came"), (110, "down"), (40, "and"), (150, "the leaves"), (0, "went      where"), (80, "nobody   asked")]
PROSE = "The morning was cold and the road ran on between the hedges before it turned toward the river, and nobody spoke. " * 14


def book(poems, prose=0, one_block=False):
    doc = pymupdf.open()
    for n, (title, rows) in enumerate(poems, 1):
        p = doc.new_page(width=420, height=600)
        p.insert_text((60, 80), title, fontsize=16, fontname="tibo")
        y, tw = 120, []
        for r in rows:
            if r:
                dx, t = r if isinstance(r, tuple) else (0, r)
                p.insert_text((60 + dx, y), t, fontsize=11, fontname="tiro")
            y += 15
        p.insert_text((205, 570), str(n), fontsize=9, fontname="tiro")
    for _ in range(prose):
        doc.new_page(width=420, height=600).insert_textbox(pymupdf.Rect(60, 60, 360, 540), PROSE, fontsize=11, fontname="tiro", align=3)
    return pymupdf.open(stream=doc.tobytes(), filetype="pdf")


def words(s):
    return Counter(re.findall(r"\w+", s))


doc = book([("Because", STOP), ("Easter Wings", WINGS), ("Wind", WIND), ("Again", STOP)])
chapters = app._structure(app._text_blocks(doc), doc)
text = [t for ch in chapters for k, t in ch if isinstance(t, str)]
assert BR.join(STOP[:4]) in text and BR.join(STOP[5:]) in text, text  # stanzas apart, every line kept
wings = next(t for t in text if t.startswith("Lord,"))
ind = [len(x) - len(x.lstrip(NB)) for x in wings.split(BR)]
assert len(ind) == 8 and ind[0] == 0 and ind[1] < ind[2] < ind[3] < ind[4] == ind[5] > ind[6] > ind[7] > 0, ind  # the wing
wind = next(t for t in text if t.startswith("the wind"))
assert wind.count(BR) == 5 and re.search("wind" + NB + "{3,}came", wind), repr(wind)  # the gap inside the line
assert not words(" ".join(p.get_text() for p in doc)) - words(" ".join(text)) - Counter("1234"), "words lost"
epub = app.build_epub(chapters, "Poems", "x", "en")
print("ok: stanzas, indents and gaps inside a line are kept, no word lost")

# a poem running on at the very top of a page keeps its line there; a running head above the text still goes
top = pymupdf.open()
for n, first in enumerate(("And easy sweeps of sky.", "Of cathedral tunes.", "Has anybody found?", "At recess in the ring")):
    p = top.new_page(width=420, height=600)
    p.insert_text((60, 40), first, fontsize=11, fontname="tiro")
    for k, x in enumerate(STOP + WINGS):
        if x:
            p.insert_text((60, 55 + 15 * k), x if isinstance(x, str) else x[1], fontsize=11, fontname="tiro")
got = " ".join(t for ch in app._structure(app._text_blocks(top), top) for k, t in ch if isinstance(t, str))
assert all(x in got for x in ("sweeps of sky", "cathedral tunes", "anybody found", "in the ring")), got[:300]
heads = pymupdf.open()
for n in range(6):
    p = heads.new_page(width=420, height=600)
    p.insert_text((150, 40), "Collected Poems", fontsize=11, fontname="tiro")
    for k, x in enumerate(STOP + WINGS):
        if x:
            p.insert_text((60, 90 + 15 * k), x if isinstance(x, str) else x[1], fontsize=11, fontname="tiro")
got = " ".join(t for ch in app._structure(app._text_blocks(heads), heads) for k, t in ch if isinstance(t, str))
assert "Collected Poems" not in got and got.count("Because I could not stop for Death") == 6
print("ok: a line at the top of a page stays, a running head goes")

# prose with one poem, and two columns, are left alone
assert verse.plan(d := book([("Because", STOP)], prose=8), app._body_size(d)) == {}
cols = pymupdf.open()
for _ in range(6):
    p = cols.new_page(width=600, height=600)
    for x in (50, 320):
        p.insert_textbox(pymupdf.Rect(x, 60, x + 230, 540), PROSE, fontsize=11, fontname="tiro")
assert verse.plan(cols, 11.0) == {}
# dialogue: a short line a paragraph, but spoken
talk = [f"“{w} it is,” said Ann." for w in ("Cold", "Late", "Dark", "Odd", "True", "Far", "Low", "Dry")]
assert verse.plan(d := book([("Talk", talk)] * 4), app._body_size(d)) == {}
print("ok: prose, two columns and dialogue are not verse")
# two poems and a title in one PDF block: nothing dropped, order kept
raw = book([("T", STOP)])[0].get_text("dict")["blocks"]
one = [{"type": 0, "bbox": (60, 60, 300, 580), "lines": [ln for b in raw for ln in b["lines"]]}]
got = verse.merge(one, 11.0, {"right": 360, "heads": set(), "pages": {0}})
flat = [verse._text(ln).strip() for b in got for ln in b["lines"]]
assert flat == [verse._text(ln).strip() for ln in one[0]["lines"]] and sum("verse" in b for b in got) == 2, flat
print("ok: a title sharing the poem's block keeps its place")
