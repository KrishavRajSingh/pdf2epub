"""A printed contents page read by its page numbers (Snail 12-17, The Complete History of the Black Death):
two chapters called "Italy", titles that go on under their page number, parts, lists of maps after it.
Run: python3 test_paged_contents.py"""
import os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
import app

PROSE = "The plague went on along the coast and the towns there lost a third of their people. " * 3
CH = [("PART", "I", "The Spread"), ("1", "The Original Outbreak and Early Spread in the Lands of the", "Golden Horde"), ("2", "Italy", ""),
      ("3", "The Kingdom of France and its Towns", ""), ("PART", "II", "Mortality in the Black Death"),
      ("4", "Structures of Medieval Demography", ""), ("5", "Italy", ""), ("6", "Patterns of Conquest", "")]


def make():
    doc, folio, rows = pymupdf.open(), 1, []
    body = pymupdf.open()
    for num, title, more in CH:
        if num == "PART":
            rows.append((f"PART {title}", more, ""))
            p = body.new_page()
            p.insert_text((200, 300), f"PART {title}", fontsize=18)
            p.insert_text((150, 340), more, fontsize=18)
            folio += 1
            continue
        rows.append((f"{num}\t{title}", more, str(folio)))
        for k in range(3):
            p = body.new_page()
            y = 90
            if not k:
                for size, line in ((16, num), (16, title), (16, more), (12.5, "1. Introduction")):
                    if line:
                        p.insert_text((72, y), line, fontsize=size)
                        y += 34
            else:
                p.insert_text((72, 40), f"{num}  {title.lower()[:40]}", fontsize=8)
            p.insert_textbox((72, y, 520, 700), PROSE, fontsize=11)
            p.insert_text((300, 800), str(folio), fontsize=9)
            folio += 1
    doc.new_page().insert_text((100, 200), "The Complete History", fontsize=26)
    c, y = doc.new_page(), 80
    c.insert_text((72, y), "Contents", fontsize=16)
    for left, under, page in rows + [("Maps", "", ""), ("1\tSpread of the Black Death in the Old World", "", "2"), ("2\tThe presence of black rats", "", "5"),
                                     ("3\tDorset and the counties around it", "", "6"), ("4\tContemporary Poland", "", "9")]:
        y += 22
        c.insert_text((72, y), left, fontsize=11)
        if page:
            c.insert_text((520, y), page, fontsize=11)
        if under:
            y += 14
            c.insert_text((90, y), under, fontsize=11)
    doc.insert_pdf(body)
    return pymupdf.open(stream=doc.tobytes(), filetype="pdf")


def head_over_paragraph():
    """One PDF block: a 12pt section title and the 10.5pt paragraph under it."""
    row = lambda t, sz, y, x1: (t, sz, (72, y, x1, y + sz))
    box = (72, 100, 420, 160)
    body = [row("In the Middle Ages, people knew nothing about bacteria and the way they", 10.5, 120, 420),
            row("spread among rats and men.", 10.5, 133, 220)]
    got = app._paragraphs([row("3. Contemporary notions of contagion", 12.0, 100, 300)] + body, box)
    assert [ls[0][:15] for _, _, ls in got] == ["3. Contemporary", "In the Middle A"] and got[0][1] == 12.0 and got[1][1] == 10.5, got
    # a first line set large that runs on into the next is no heading
    run_on = app._paragraphs([row("It was a bright cold day in April, and the clocks were", 12.0, 100, 419),
                              row("striking thirteen, and Winston Smith slipped quickly through the doors", 10.5, 120, 420)], box)
    assert len(run_on) == 1, run_on


if __name__ == "__main__":
    head_over_paragraph()
    doc = make()
    got = app._printed_outline(doc)
    want = ["Part I. The Spread", "1. The Original Outbreak and Early Spread in the Lands of the Golden Horde", "2. Italy",
            "3. The Kingdom of France and its Towns", "Part II. Mortality in the Black Death", "4. Structures of Medieval Demography",
            "5. Italy", "6. Patterns of Conquest"]
    assert [t for _, t, _ in got] == want, got
    assert [q for _, _, q in got] == [2, 3, 6, 9, 12, 13, 16, 19], got
    ch = app._structure(app._text_blocks(doc), doc)
    h1 = [t for c in ch for k, t in c if k == "h1"]
    sq = [app._squash(t) for t in want]  # ("2 Italy", "2. Italy": the page's own spelling may stay)
    assert [app._squash(t) for t in h1 if app._squash(t) in sq] == sq, h1
    assert sum(t == "1. Introduction" for c in ch for k, t in c if k in ("s2", "s3")) >= 1, "sections sit under their chapter"
    assert not any("Contemporary Poland" in str(t) for c in ch for _, t in c), "the printed contents is replaced"
    print("ok: contents read by page numbers")
