"""marius 12-20 (Whyte, The Social Life of Small Urban Spaces, ABBYY layer scan read by Drive): chapters
6 and 9 were missing from the contents and three titles kept their number ("Effective Capacity 7").
- the number set beside a title is not part of it when the printed contents has the title without it
- Drive read the display-face title "Concourses and Megastructures" as "5082": the old layer's title goes back
- the opening photo's box took in the title "The 'Undesirables'" over it: a contents title stays text
- shop signs in photos ("TOMERS FLOWERS") came out as headings: a CAPS line the layer lacks goes"""
import pymupdf
import app

PROSE = ("So far, we have been considering ways of making city spaces attract more people. Now let us turn "
         "to another question, what if we were to succeed too well and crowd out the values that drew them. ") * 6
CONTENTS = ("Contents\n\nPreface\n\n8\n\n1 The Life of Plazas\n\n16\n\n2 Effective Capacity\n\n66\n\n"
            "3 Indoor Spaces\n\n76\n\n4 Concourses and Megastructures\n\n82\n\n5 Triangulation\n\n94")
pages = [CONTENTS, "Preface\n\n" + PROSE, "The Life of Plazas\n\n1\n\n" + PROSE, "Effective Capacity 7\n\n66\n\n" + PROSE,
         "Indoor Spaces 8\n\n" + PROSE, "Concourses and Megastructures\n\n9\n\n" + PROSE, "Triangulation\n\n" + PROSE]
heads = [t for ch in app.ocr_chapters(pages) for k, t in ch if k == "h1"]
assert "Effective Capacity" in heads and "Indoor Spaces" in heads, heads
assert not any(h.endswith((" 7", " 8")) for h in heads), heads

# a title Drive skipped comes back from the old layer
doc = pymupdf.open()
for layer in ("Contents Preface 8", "Concourses and Megastructures 9 Unfortunately, more and more entrances"):
    pg = doc.new_page(width=600, height=840)
    pg.insert_text((60, 80), layer, fontsize=11, render_mode=3)
read = [(CONTENTS, 1.0), ("5082\n\nUnfortunately, more and more entrances to downtown complexes", 1.0)]
app._layer_titles(doc, read, {0, 1})
assert read[1][0].startswith("Concourses and Megastructures\n\n5082"), read[1][0][:60]
assert read[0][0] == CONTENTS  # a page Drive read right is left alone
read = [(CONTENTS, 1.0), ("Concourses and Megastructures\n\n9\n\nUnfortunately, more", 1.0)]
app._layer_titles(doc, read, {0, 1})
assert read[1][0].startswith("Concourses and Megastructures\n\n9"), read[1][0][:60]

# a photo's lettering read in CAPS goes; the layer's own CAPS head stays
pg = pymupdf.open().new_page(width=600, height=840)
pg.insert_textbox(pymupdf.Rect(90, 60, 520, 800), "SITTING HEIGHTS\n" + PROSE, fontsize=10, render_mode=3)
got = app._drop_strip_lines("SITTING HEIGHTS\n\nTOMERS FLOWERS\n\nOFF-TRACK BETTING\n\n" + PROSE.strip(), pg)
assert got.startswith("SITTING HEIGHTS\n\nSo far"), got[:80]
print("ok contents titles")
