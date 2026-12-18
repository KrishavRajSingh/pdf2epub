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

ch = app.ocr_chapters(["A long first page of the book with plenty of words in it so it reads as text.\n\n"
                       "The conse- quence was plain, a well- known consequence; the well-known road ran "
                       "past Wehr- und Rassenpolitik and pro- and anti-British men.\n\n1"])
flat = " ".join(t for c in ch for k, t in c if isinstance(t, str))
assert "The consequence was" in flat and "well-known consequence" in flat, flat
assert "Wehr- und" in flat and "pro- and" in flat, flat

ch = app.ocr_chapters(["A long first page of the book with plenty of words in it so it reads as text.\n\n"
                       "In 1941- 1945 the U- boats sailed, see pages 83- 124, vis- à- vis Britain.\n\n1"])
flat = " ".join(t for c in ch for k, t in c if isinstance(t, str))
assert "1941-1945" in flat and "U-boats" in flat and "83-124" in flat and "vis-à-vis" in flat, flat
print("ok line splits")

# a section title the page prints with its number, over two lines, or glued to its first words
PRO = "The army moved east through the forest and the generals argued about the plan for many weeks. " * 3
pg = [PRO, "2. ECONOMIC PREPARATIONS FOR THE WAR\n\nAGAINST THE SOVIET UNION\n\n" + PRO,
      PRO, "9. THE REPULSE OF THE GERMAN ATTACK ON Moscow Since the battle the front had held.\n\n" + PRO, PRO]
ch = app.ocr_chapters(pg, None, app.DeepToc({0: "Chapter"}),
                      {1: ["Economic Preparations For The War Against The Soviet Union"],
                       3: ["The Repulse Of The German Attack On Moscow"]})
rows = [r for c in ch for r in c]
assert ("s2", "Economic Preparations For The War Against The Soviet Union") in rows, rows
assert ("s2", "The Repulse Of The German Attack On Moscow") in rows, rows
assert any(k == "p" and t.startswith("Since the battle") for k, t in rows), rows
print("ok sections")

# scan notes Drive read badly: a spaced marker, a quote for a raised 1, two notes in one paragraph, a lost digit
BODY = ("The army advanced to the river and the generals argued about the plan for many weeks before the attack. " * 2)
pg = ["Chapter One\n\n" + BODY + "He was prevented by Hitler's belief. 14 As Halder had been convinced, the line was"
      " to be secured as quickly as possible.'5 The decision was defended against the doubts of Hitler. 16\n\n"
      + BODY + "\n\n14 Halder, Diaries, 181-2 (29 June 1941).\n\n"
      "15 KTB OKW i. 423 (30 June 1941), operations order (n. 13 above). 16 Halder, Diaries, 987-8."]
rows = [r for c in app.ocr_chapters(pg + [BODY] * 2, {}, {}, {}) for r in c]
fns = [t for k, t in rows if k == "fn"]
assert len(fns) == 3 and fns[2].startswith("16 Halder"), fns
text = " ".join(t for k, t in rows if k == "p")
assert "belief.\u00b9\u2074 As" in text and "possible.\u00b9\u2075 The" in text and "Hitler.\u00b9\u2076" in text, text
seq = ["Chapter One\n\n" + BODY + " firms.29 More.30 And.31 Then.33 End.34\n\n29 See letter A.\n\n30 Letter B.\n\n"
       "31 See C.\n\n14 See D.\n\n33 Note E.\n\n3 Note F."]
fns = [t for k, t in (r for c in app.ocr_chapters(seq + [BODY] * 2, {}, {}, {}) for r in c) if k == "fn"]
assert [f.split()[0] for f in fns] == ["29", "30", "31", "32", "33", "34"], fns
print("ok scan notes")

run = ["Chapter One\n\n" + BODY + " The army stood.13\n\n13 Bock objected to the plan; other",
       BODY + " To give the attack\n\nfactors played a role (Tagebuch (1, 7 July 1941), BA-MA N 22/9); Halder, Diaries, 983.\n\n"
       "14 Halder, Diaries, 181-2.", BODY + " the necessary momentum.14 And so on."]
rows = [r for c in app.ocr_chapters(run, {}, {}, {}) for r in c]
fns = [t for k, t in rows if k == "fn"]
assert any(f.startswith("13 Bock") and "BA-MA N 22/9" in f for f in fns), fns
assert not any(k == "p" and "factors played" in t for k, t in rows), rows
print("ok note run-on")
