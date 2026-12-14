"""Self-check: Arabic books (r/Onyx_Boox u/Needo76, 12-14, a 641-page Arabic history book whose
letters were saved as drawn shapes). Run: python3 test_arabic.py"""
import io
import re
import subprocess
import zipfile
from unittest import mock

import pymupdf
import app


def outlined_pdf(pages=3) -> pymupdf.Document:
    """Pages with no text and no image, only hundreds of small drawn shapes, like outlined type."""
    doc = pymupdf.open()
    for _ in range(pages):
        p = doc.new_page(width=468, height=666)
        for row in range(25):
            for k in range(20):
                x, y = 40 + k * 19, 60 + row * 22
                p.draw_rect(pymupdf.Rect(x, y, x + 12, y + 9), fill=(0, 0, 0))
    return doc


# 1. outlined text is a scan, not a text book of page pictures
assert app._mostly_scanned(outlined_pdf()), "outlined pages should go to OCR"
assert app._text_blocks(outlined_pdf()) == [], "outlined pages should have no text-path blocks"
plain = pymupdf.open()
pg = plain.new_page()
for i in range(30):
    pg.insert_text((72, 80 + i * 20), "A plain line of real text in a born digital book.", fontsize=11)
assert not app._mostly_scanned(plain), "a text page stays on the text path"

# 2. PDFsam bookmarks "Page 4", "Page 5" are page numbers, not chapters
d = outlined_pdf(5)
d.set_toc([[1, f"Page {i + 4}", i + 1] for i in range(5)])
assert app.pdf_toc(d) == {}, app.pdf_toc(d)
d.set_toc([[1, "Chapter One", 1], [1, "Chapter Two", 3]])
assert app.pdf_toc(d) == {0: "Chapter One", 2: "Chapter Two"}

# 3. Arabic letters give the EPUB language "ar"
assert app.text_lang("الدولة العثمانية عوامل النهوض وأسباب السقوط " * 5) == "ar"
assert app.text_lang("the cat and the dog went to the house with his friend " * 3) == "en"

# 4. Tesseract's Arabic words are joined right to left: the rightmost word starts the line
tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
       "5\t1\t1\t1\t1\t1\t900\t10\t80\t20\t95\tيأمر\n"
       "5\t1\t1\t1\t1\t2\t700\t10\t80\t20\t95\tولا\n"
       "5\t1\t1\t1\t1\t3\t500\t10\t80\t20\t95\tينهى\n")
done = subprocess.CompletedProcess([], 0, stdout=tsv.encode(), stderr=b"")
with mock.patch.object(app.subprocess, "run", return_value=done):
    assert app._tess(b"", 1000, 100, "ara")[0] == "يأمر ولا ينهى", app._tess(b"", 1000, 100, "ara")[0]
    assert app._tess(b"", 1000, 100, "eng")[0] == "ينهى ولا يأمر"  # left to right for other scripts

# 5. an Arabic EPUB reads right to left
data = app.build_epub([[("h1", "الفصل الأول"), ("p", "يأمر ولا ينهى")]], "كتاب", "", "ar")
z = zipfile.ZipFile(io.BytesIO(data))
opf = z.read("EPUB/content.opf").decode()
ch = z.read("EPUB/ch1.xhtml").decode()
assert 'page-progression-direction="rtl"' in opf and "<dc:language>ar" in opf, opf[:400]
assert 'dir="rtl"' in ch and 'lang="ar"' in ch, ch[:400]
en = zipfile.ZipFile(io.BytesIO(app.build_epub([[("p", "hello")]], "b", "", "en")))
assert "rtl" not in en.read("EPUB/content.opf").decode() and "rtl" not in en.read("EPUB/ch1.xhtml").decode()

# 6. Arabic scans: Drive reads every page, not just the unsure ones
layout = [("كلمة " * 30, 0.1), ("كلمة " * 30, 0.1)]
confs = {0: 95.0, 1: 40.0}
seen = []
doc = outlined_pdf(2)
app.reread_pages(doc, layout, confs, "ar", "", drive=lambda img, lang: seen.append(lang) or "نص " * 30, every=True)
assert len(seen) == 2 and seen[0] == "ar", seen
seen.clear()
app.reread_pages(doc, [("w " * 30, .1), ("w " * 30, .1)], {0: 95.0, 1: 40.0}, "en", "",
                 drive=lambda img, lang: seen.append(lang) or "t " * 30)
assert len(seen) == 1, seen  # other languages: only the unsure page

# 7. merge: Tesseract's order, Drive's words; a word Drive lifted out of its line goes back in place
tess = "وذكر المؤرخون مجموعةً مں الأسباب التي ساهمت » فالبعض يرى"
drive = "وذكر المؤرخون مجموعةً الأسباب التي ساهمت ، فالبعض يرى\n\nمن"
m = app._merge_rtl(tess, drive)
assert m == "وذكر المؤرخون مجموعةً من الأسباب التي ساهمت ، فالبعض يرى", m
# a stray Tesseract misread with no Drive partner is dropped; Drive's ornament "6" too
m = app._merge_rtl("قال م م الله أكبر", "قال الله أكبر\n\n6")
assert m == "قال الله أكبر", m
# Tesseract's paragraphs are kept
assert app._merge_rtl("أ ب ج\n\nد ه و", "أ ب ج د ه و") == "أ ب ج\n\nد ه و"

# 8. chapters from running heads, openers, sections, page notes, paragraphs over a page
BOOK, CH1 = "الدولة العثمانية عوامل النهوض", "الفصل الأول: جذور الأتراك وأصولهم"
body = "كان لظهور السلاجقة على مسرح الأحداث أثر كبير في تغير الأوضاع السياسية في تلك المنطقة"
drive, pages = {}, []
def page(dl, merged):
    drive[len(pages)] = "\n\n".join(dl)
    pages.append(merged)
page(["المقدمة", body + " ."], body + " .")                                     # 0 opener, no head
for k in range(1, 7):
    head = BOOK if k % 2 == 0 else "مقدمة"
    page([head, str(10 + k), body + " ."], f"{head} {10 + k}\n\n{body} .")
page(["الفصل الأول", "جذور الأتراك وأصولهم", "المبحث الأول", "أصل الأتراك ، ومواطنهم", body, "(۱) انظر : تاريخ الترك ، ص(١٠٦) ."],
     "الفصل الأول جذور الأتراك وأصولهم المبحث الأول أصل الأتراك ، ومواطنهم\n\n" + body + "\n\n(۱) انظر : تاريخ الترك ، ص(١٠٦) .")  # 7
for k in range(8, 14):
    head = BOOK if k % 2 == 0 else CH1
    page([head, str(10 + k), "تتمة الكلام عن السلاجقة ."], f"{head} {10 + k}\n\nتتمة الكلام عن السلاجقة .")
page([CH1, "25", "المبحث الثاني", "قيام الدولة السلجوقية", body], f"{CH1} 25 المبحث الثاني\n\nقيام الدولة السلجوقية\n\n{body}")  # 14
page([BOOK, "26", "وانتهى الأمر ."], f"{BOOK} 26\n\nوانتهى الأمر .")  # 15: carries page 14's paragraph on
ch = app.arabic_chapters(pages, drive)
titles = [t for c in ch for k, t in c if k == "h1"]
assert titles == ["مقدمة", CH1], titles
secs = [t for c in ch for k, t in c if k == "s2"]
assert secs == ["المبحث الأول: أصل الأتراك ، ومواطنهم", "المبحث الثاني: قيام الدولة السلجوقية"], secs
c1 = ch[-1]
assert ("note", "(۱) انظر : تاريخ الترك ، ص(١٠٦) .") in c1, c1
assert not any(BOOK in t or CH1 in t for c in ch for k, t in c if k == "p"), "running heads stay out of the text"
assert not any(re.match(r"\d", t) for c in ch for k, t in c if k == "p"), "page numbers stay out of the text"
assert c1[-1] == ("p", body + " وانتهى الأمر ."), c1[-1]  # one paragraph over the page turn
# notes render under a rule and keep the contents list
data = app.build_epub(ch, "كتاب", "", "ar")
z = zipfile.ZipFile(io.BytesIO(data))
nav = z.read("EPUB/nav.xhtml").decode()
assert nav.count("<a ") >= 4, nav
assert 'class="note"' in "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))

# 9. a running head found loosely in the page's first words, page number with it; text mentions stay
paras = ["۱۸ الدولة العثمانية عوامل النهوض وأسباب السقوط وتناسوا أن الدولة قامت"]
assert app._ar_strip_run(paras, BOOK.split() + ["وأسباب", "السقوط"], 12) == ["وتناسوا أن الدولة قامت"]
txt = ["إن الحمد لله نحمده ونستعينه ثم قال إن أسباب سقوط الدولة العثمانية كثيرة"]
assert app._ar_strip_run(txt, "أسباب سقوط الدولة العثمانية".split(), 6) == txt  # too far in: the text's own words
assert app._ar_strip_run(["إنَّ الحمد لله"], ["المقدمة"], 12) == ["إنَّ الحمد لله"]  # near spelling is not a match

# 10. Drive's "6" where Tesseract saw a comma mark is the Arabic comma
assert app._merge_rtl("حلم الأجداد » وأمل الأجيال", "حلم الأجداد 6 وأمل الأجيال") == "حلم الأجداد ، وأمل الأجيال"

# 11. an opener whose title wraps ("الفصل الرابع السلاطين الأقوياء" / "بعد" / "محمد الفاتح") leaves none of it
CH4 = "الفصل الرابع: السلاطين الأقوياء بعد محمد الفاتح"
drive, pages = {}, []
first_line = "بعد وفاة السلطان محمد الفاتح تولى ابنه بايزيد الثاني السلطة في البلاد ."
page(["الفصل الرابع السلاطين الأقوياء", "بعد", "محمد الفاتح", first_line],
     "الفصل الرابع السلاطين الأقوياء\n\nبعد\n\nمحمد الفاتح\n\n" + first_line)
for k in range(1, 8):
    head = CH4 if k % 2 == 0 else BOOK  # the book's title heads the most pages
    page([head, str(176 + k), "تتمة الكلام ."], f"{head} {176 + k}\n\nتتمة الكلام .")
ch = app.arabic_chapters(pages, drive)
c4 = next(c for c in ch if ("h1", CH4) in c)
assert c4[1] == ("p", first_line), c4[:3]

# 12. subheads by ordinal word, not number (Needo76 12-15): "ثانياً : نظام الملك :" on its own line, or run in
body2 = "قال عنه الذهبي الوزير الكبير نظام الملك قوام الدين أبو علي الحسن بن علي ."
runin = "رابعاً : عزل قائد الأسطول : بعد هذه المعركة بيومين عزل السلطان قائد أسطوله ."
drive, pages = {}, []
page(["مقدمة", "ثانياً : نظام الملك :", body2, runin], "ثانياً : نظام الملك :\n\n" + body2 + "\n\n" + runin)
for k in range(1, 8):
    head = "مقدمة" if k % 2 else BOOK
    page([head, str(k), "تتمة الكلام ."], f"{head} {k}\n\nتتمة الكلام .")
ch = app.arabic_chapters(pages, drive)
rows = ch[0]
assert ("s3", "ثانياً : نظام الملك") in rows, rows[:5]
assert ("s3", "رابعاً : عزل قائد الأسطول") in rows, rows[:6]
assert ("p", "بعد هذه المعركة بيومين عزل السلطان قائد أسطوله .") in rows, rows[:6]
assert ("p", body2) in rows
nav = zipfile.ZipFile(io.BytesIO(app.build_epub(ch, "كتاب", "", "ar"))).read("EPUB/nav.xhtml").decode()
assert "نظام الملك" in nav and "عزل قائد الأسطول" in nav

print("ok test_arabic")
