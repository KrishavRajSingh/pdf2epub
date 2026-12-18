"""Nick Lowe 12-18 (a scan of Stern's Palaephatus): "6 Palaephatus, Peri Apiston" over every left page was a
chapter because the contents page holds the same words; the 52 numbered tales in the PDF's own bookmarks were
missing. Run: python3 test_scan_bookmarks_1218.py
"""
import os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
import app as a

PROSE = ("The people of the country told the story to every traveller who came to the harbour, and the author "
         "explains what really happened in those days.")
TALES = {12: "1: The Centaurs", 15: "2: Pasiphae", 16: "3: The Spartoi", 19: "4: Actaeon", 22: "5: Lynceus"}


def pages():
    out = ["On Unbelievable Tales", "Contents\n\nPreface ..... 3\n\nIntroduction ..... 5\n\nA. Palaephatus ..... 5\n\n"
           "D. Palaephatus, Peri Apiston ..... 9\n\nTranslation ..... 12\n\nBibliography ..... 27"]
    for n in range(2, 30):
        head = f"{n} Palaephatus, Peri Apiston" if n % 2 == 0 else (
            f"Introduction {n}" if n < 11 else f"Translation {n}" if n < 27 else f"Bibliography {n}")
        body = [PROSE, PROSE]
        if n in TALES and n == 19:  # the page reader glued the running head to the title
            head = f"{head} {TALES[n]}"
        elif n in TALES and n == 16:  # ... or a note above it
            body.insert(1, "\u00b9For the bronze wall see Odyssey 10.3. " + TALES[n])
        elif n in TALES:
            body.insert(1, TALES[n] + ("\u00b9" if n == 22 else ""))
        if n in (4, 11, 27):  # a chapter's first page prints its title, no running head
            head = {4: "Introduction", 11: "Translation", 27: "Bibliography"}[n]
        out.append("\n\n".join([head] + body))
    return out


d = pymupdf.open()
for _ in pages():
    d.new_page()
d.set_toc([[1, "Contents", 2], [1, "Introduction", 5], [1, "Translation", 12]]
          + [[2, t.replace("Pasiphae", "\u03a1asiphae"), n + 1] for n, t in TALES.items()] + [[1, "Bibliography", 28]])
toc, subs = a.pdf_toc(d), a.pdf_subs(d)
assert sum(map(len, subs.values())) == 5, subs
ch = a.ocr_chapters(pages(), {}, toc, subs)
h1 = [t for c in ch for k, t in c if k == "h1"]
assert [t for t in h1 if t in ("Introduction", "Translation", "Bibliography")] == ["Introduction", "Translation", "Bibliography"], h1
allt = [t for c in ch for k, t in c if isinstance(t, str)]
assert not any("Peri Apiston" in t and len(t) < 45 for t in allt), [t for t in allt if len(t) < 45]
assert not any(t.startswith(("Introduction ", "Translation ", "Bibliography ")) for t in allt if len(t) < 30), allt
assert [t for c in ch for k, t in c if k == "s2"] == list(TALES.values()), [t for c in ch for k, t in c if k == "s2"]
assert sum(t.count("explains what really happened") for t in allt) == 56, "prose lost"
assert "\u00b9For the bronze wall see Odyssey 10.3." in allt, "the note above a title keeps its mark"
# no bookmarks: no sections, and the running heads still go
plain = a.ocr_chapters(pages(), {}, {}, {})
assert not any("Peri Apiston" in t and len(t) < 45 for c in plain for k, t in c if isinstance(t, str) and k == "h1")
print("ok — scan: numbered running heads dropped, second-level bookmarks are sections")

# a note marker the page reader wrote as plain digits ("excess rain.30 Like") pairs with note 30 at the foot
pg = ["Chapter One\n\n" + PROSE + " The river was flooding from excess rain.30 Likewise the poets told it.\n\n" + PROSE
      + "\n\n29 See Wipprecht, 24.\n\n30 Pearson, 184."] + [PROSE + "\n\n" + PROSE] * 3
rows = [r for c in a.ocr_chapters(pg, {}, {}, {}) for r in c]
assert any(k == "p" and "rain.\u00b3\u2070 Likewise" in t for k, t in rows), [t[:90] for k, t in rows if "rain" in t]
assert ("fn", "30 Pearson, 184.") in rows, [r for r in rows if r[0] == "fn"]
print("ok — scan notes: plain-digit marker raised when its note is at the foot")

# a book shot open: each text is a left page then a right page whose running head sits mid-text; the left
# page's notes belong to the left page (Lowe 12-18, the two-page Palaephatus)
spreads = []
for n in range(2, 22, 2):
    left = [f"{n} Palaephatus, Peri Apiston", PROSE + f" The story is false.{n * 2 - 1} " + PROSE,
            f"{n * 2 - 1} Wipprecht, {n}."]
    right = [f"Translation and Commentary {n + 1}", f"{n // 2}: Tale number {n // 2}",
             PROSE + f" And this is the truth.{n * 2} " + PROSE, f"{n * 2} Grant, {n}."]
    spreads.append("\n\n".join(left + right))
halves, owner = a._split_spreads(spreads)
assert len(halves) == 20 and owner[:4] == [0, 0, 1, 1], (len(halves), owner[:4])
rows = [r for c in a.ocr_chapters(spreads, {}, {}, {}) for r in c]
assert [t for k, t in rows if k == "s2"] == [f"{k}: Tale number {k}" for k in range(1, 11)], [t for k, t in rows if k == "s2"]
assert not any("Peri Apiston" in t or "Translation and Commentary" in t for k, t in rows if len(t) < 50), rows[:6]
assert sum(k == "fn" for k, _ in rows) == 20 and "\u00b3" in "".join(t for k, t in rows if k == "p"), [r for r in rows if r[0] == "fn"][:3]
print("ok — scan spreads: split at the right page's head, notes stay with their page")
