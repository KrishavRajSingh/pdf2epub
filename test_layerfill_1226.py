"""Self-check: a scan with an OCR layer gets back the lines, first letter and paragraph breaks its reader lost
(Linda 12-25: two paid novels, Drive skipped the lines beside each chapter's big first letter and ran speakers
together). Run: python3 test_layerfill_1226.py"""
import pymupdf

import layerfill

LINES = [  # (indented, text) as printed; the first two sit beside a two-line drop cap
    (2.4, "nce certain the horse was breathing normally, Mary"),
    (2.4, "felt relieved that it had lain down. She wished it"),
    (0, "had done so sooner to spare its leg. By the time she"),
    (0, "finished with the bandage the kettle had come to a boil."),
    (1.2, "\u201cYou should have called me,\u201d her brother said."),
    (1.2, "\u201cYou were asleep.\u201d"),
    (1.2, "\u201cThen wake me next time.\u201d He carried the lamp over to"),
    (0, "the stall and held it up. The horse watched them both"),
    (0, "with one dark eye and did not move."),
    (1.2, "They sat down on the straw to wait for the morning."),
    (0, "Nobody spoke for a long while, and the lamp burned low"),
    (0, "until only the edge of the stall could be seen."),
    (1.2, "At dawn the horse stood up on its own."),
    (0, "Mary laughed out loud and ran to open the wide door."),
]


def page(lines=LINES, dx=0.0, cap="O"):
    doc = pymupdf.open()
    p = doc.new_page(width=300, height=440)
    p.insert_text((110, 50), "Chapter 6", fontsize=16)
    if cap:
        p.insert_text((30, 104), cap, fontsize=30)
    for k, (ind, t) in enumerate(lines):
        p.insert_text((30 + ind * 11 + dx * k, 90 + 15 * k), t.replace("\u201c", '"').replace("\u201d", '"'), fontsize=10)
    return doc, p


READER = """Chapter 6

nce certain the horse was breathing normally, Mary

Once

had done so sooner to spare its leg. By the time she finished with the bandage the kettle had come to a boil.

"You should have called me," her brother said. "You were asleep."

"Then wake me next time." He carried the lamp over to the stall and held it up. The horse watched them both with one dark eye and did not move.

They sat down on the straw to wait for the morning. Nobody spoke for a long while, and the lamp burned low until only the edge of the stall could be seen.

At dawn the horse stood up on its own. Mary laughed out loud and ran to open the wide door."""
GOOD = READER.replace("Mary\n\nOnce\n\nhad", "Mary felt relieved that it had lain down. She wished it had").replace(
    "said. \"You were", "said.\n\n\"You were")

for dx in (0.0, 0.25):  # straight, and a crooked scan
    doc, p = page(dx=dx)
    got = layerfill.repair(p, READER)
    assert got == GOOD, got
    assert layerfill.repair(p, got) == got  # nothing to add twice
    text, opening = layerfill.open_cap(p, got, lambda *a: "", READER)  # the letter from the reader's stray "Once"
    assert text.startswith("Chapter 6\n\nOnce certain the horse"), text[:80]
    assert opening == "Once certain the horse", opening
    assert layerfill.open_cap(p, got, lambda *a: "")[0] == text  # the layer's own "O" on a line by itself
    doc, p = page(dx=dx, cap="")
    assert layerfill.repair(p, READER) == GOOD
    assert layerfill.open_cap(p, got, lambda *a: "O")[0] == text  # or read off the picture
    assert layerfill.open_cap(p, got, lambda *a: "")[0] == got  # no letter seen: left as read
    doc, p = page(dx=dx, cap="eae ay")  # an ornament read as letters never goes into the text
    assert layerfill.repair(p, READER) == GOOD

# the reader cut the first lines off as paragraphs of their own; the print runs on
doc, p = page()
cut = GOOD.replace("Mary felt", "Mary\n\nfelt").replace("She wished it had", "She wished it\n\nhad")
assert layerfill.repair(p, cut) == GOOD, layerfill.repair(p, cut)
# a list's short lines stay apart
doc, p = page([(0, t) for t in ("two eggs", "Sugar and salt", "one cup of flour", "Butter for the pan", "a spoon of oil",
                                "Milk to taste", "some ripe plums", "Honey if you like it")] + LINES[4:])
listed = "two eggs\n\nSugar and salt\n\none cup of flour\n\nButter for the pan\n\na spoon of oil\n\nMilk to taste" \
         "\n\nsome ripe plums\n\nHoney if you like it\n\n" + GOOD.split("\n\n", 2)[2]
assert layerfill.repair(p, listed) == listed, layerfill.repair(p, listed)

lone = "Chapter 6\n\nT\n\nhe next morning the rain had stopped and the road was dry."
assert layerfill.glue_cap(lone) == lone.replace("T\n\nhe", "The")
assert layerfill.glue_cap("Plate\n\nA\n\nhouse by the sea at night") == "Plate\n\nA\n\nhouse by the sea at night"

# a page number under a full last line stays on its own
doc, p = page(LINES[:7] + [(0, "the stall and held it up while the horse watched them")] + LINES[9:12] + [(0, "73")])
assert "low\n\n73" in layerfill.repair(p, GOOD.replace(" until only the edge of the stall could be seen.", "\n\n73"))

# a page that runs on from the last one keeps its lowercase start
doc, p = page([(0, t) for _, t in LINES[2:4]] + LINES[4:])
body = GOOD.split("\n\n", 2)[2]
assert layerfill.open_cap(p, body, lambda *a: "X") == (body, "")

# the reader's own word stays where the layer reads it worse: nothing is corrected
doc, p = page([(i, t.replace("bandage", "bandagc").replace("straw", "stravv")) for i, t in LINES])
assert layerfill.repair(p, READER) == GOOD

# a running head read as letters in the middle of the layer stays out
doc, p = page(LINES[:8] + [(0, "Tims Tunnel A ms ee na")] + LINES[8:])
assert layerfill.repair(p, READER) == GOOD

# a junk layer adds nothing
doc, p = page([(i, " ".join(w[::-1] for w in t.split())) for i, t in LINES])
assert layerfill.repair(p, READER) == READER

# verse (no straight left edge) keeps the reader's lines
doc, p = page([((k * 7) % 5, t) for k, (_, t) in enumerate(LINES)])
assert layerfill.repair(p, READER) == READER
print("ok: layerfill")
