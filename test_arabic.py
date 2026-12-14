"""Self-check: Arabic books (r/Onyx_Boox u/Needo76, 12-14, a 641-page Arabic history book whose
letters were saved as drawn shapes). Run: python3 test_arabic.py"""
import io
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

print("ok test_arabic")
