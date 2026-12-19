"""Mike 12-19 (Manila Galleon p125/126, AI-read scan): "for these" / "Chasms are nearly perpendicular" stayed two
paragraphs: the old text capitalises its nouns, and a sentence went on over the page only when the next page started
lowercase. 11 more in the same book ("the" / "Tower", "laughed" / "Ramster"). Verse lines and map labels stay apart.
Run: python3 test_capital_page_join.py
"""
import os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import app

F = "Filler sentence about the voyage across the wide Pacific under a hot sun. "


def paras(a, b):
    return [t for c in app.ocr_chapters([app._sharp_norm(a), app._sharp_norm(b)], {}, [], []) for k, t in c if k == "p"]


ps = paras(F * 3 + "\n\nThe Hills which bear them are generally Separated by Narrow Clefts, which appear as if the Country "
           "had been rent by Earthquakes; for these\n\n[125]",
           "Chasms are nearly perpendicular, and extend through the Substance of the main Rocks.\n\n" + F * 3)
assert any("for these Chasms are" in p for p in ps), ps
ps = paras(F * 3 + "\n\nWith a captaincy almost within his grasp, a terrible indecision racked Samuel",
           "Salt. He paced the quarterdeck until the glass was turned and the watch was called.\n\n" + F * 2)
assert any("racked Samuel Salt." in p for p in ps), ps
# a poem's lines, a map's labels and a sentence that ended stay apart
ps = paras(F * 3 + "\n\nThen, my Lucasta, might I crave", "Pity from blustering wind or swallowing wave.\n\n" + F * 3)
assert "Then, my Lucasta, might I crave" in ps, ps
ps = paras(F * 3 + "\n\nCape of Good Hope", "Tryall Centurion Squadron sailing south in the year of our Lord.\n\n" + F)
assert "Cape of Good Hope" in ps, ps
ps = paras(F * 3 + "\n\nHe had waited three days and the wind did not come round.",
           "Next morning the Commodore sent for him and the whole squadron weighed anchor.\n\n" + F)
assert any(p.startswith("Next morning") for p in ps), ps
print("ok — a sentence that goes on over the page with a capital joins; verse and labels stay")
