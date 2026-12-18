"""(Snail 12-18, Germany and the Second World War IV, 1,379-p scan) a hand-made outline with its chapters under
wrapper bookmarks, and a numbered section head ("1. Land Warfare") over every right page of the section."""
import pymupdf
import app

# the head on later pages is the section already open, numbers or not
assert app._same_title("1. Land Warfare", "1. LAND WARFARE")
assert app._same_title("1. Land Warfare", "1. Land Warfare")
assert app._same_title("III. Published Sources", "III. Published Sources")
assert not app._same_title("2. The German Air Force", "1. Land Warfare")
assert app._same_title("CHAPTER 2", "CHAPTER 2 The Storm")  # unchanged: chapter words keep their number

doc = pymupdf.open()
for _ in range(600):
    doc.new_page()
toc = [[1, "Front Cover", 1], [1, "Contents", 3], [2, "PART I - The War", 10]]
for c in range(12):
    toc.append([3, f"1.{c + 1} Chapter {c + 1}", 11 + c * 45])
    toc.append([4, f"1.{c + 1}.1 First Section Of {c + 1}", 12 + c * 45])
doc.set_toc(toc)
assert app._toc_depth(doc) == 3
t = app.pdf_toc(doc)
assert isinstance(t, app.DeepToc) and t[9] == "PART I - The War" and t[10] == "Chapter 1", t
s = app.pdf_subs(doc)
assert s[11] == ["First Section Of 1"], s

# a plain outline, chapters at level 1, keeps the old rules
doc2 = pymupdf.open()
for _ in range(200):
    doc2.new_page()
doc2.set_toc([[1, f"Chapter {c + 1}", 1 + c * 20] for c in range(10)] + [[2, "A part", 5]])
assert app._toc_depth(doc2) == 1 and not isinstance(app.pdf_toc(doc2), app.DeepToc)
print("ok")

ch = app.ocr_chapters(["A long first page of the book with plenty of words in it so it reads as text.\n\n"
                       "The Major- General met the German- Soviet commission, see BA- MA RH 19.\n\n1"])
flat = " ".join(t for c in ch for k, t in c if isinstance(t, str))
assert "Major-General" in flat and "German-Soviet" in flat and "BA-MA" in flat, flat
