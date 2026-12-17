"""Printed page numbers in the EPUB (AClockworkLobster 12-17: "keep the proper pagination so I know what page
I'm on"). Run: python3 test_pagelist.py"""
import io
import random
import re
import zipfile

import pymupdf
from lxml import etree

import app
import book_translate
import pagelist

rnd = random.Random(7)
WORDS = [a + b for a in "ba ko mi tu re sal dor fen gri pol".split() for b in "len mar tik vos nar dil pam".split()]


def text(n):
    return " ".join(rnd.choice(WORDS) for _ in range(n))


# the number printed on the page wins over the PDF count; unnumbered front pages are never given a made-up one
pages = [text(40) for _ in range(4)] + [f"THE BOOK\n{text(40)}\n{n}" for n in range(1, 21)]
got = [x for x, _ in pagelist.labelled(pages)]
assert got == [""] * 4 + [str(n) for n in range(1, 21)], got
# ... but keep the PDF's own roman numbers
got = [x for x, _ in pagelist.labelled(pages, ["i", "ii", "iii", "iv"] + [str(n) for n in range(1, 21)])]
assert got[:5] == ["i", "ii", "iii", "iv", "1"], got
# an opening page without its number is counted on from its neighbours
p2 = [re.sub(r"\n\d+$", "", p) if i in (4, 12) else p for i, p in enumerate(pages)]
got = [x for x, _ in pagelist.labelled(p2)]
assert got[4] == "1" and got[12] == "9", got
# no numbers printed: the PDF's count. A year at a page's foot is no page number
got = [x for x, _ in pagelist.labelled([text(40) + ("\n1984" if i % 3 == 0 else "") for i in range(12)])]
assert got == [str(n) for n in range(1, 13)], got
# several papers bound together, each from page 1: "page 3" would name three pages
got = [x for x, _ in pagelist.labelled([f"{text(40)}\n{n}" for _ in range(3) for n in range(1, 11)])]
assert got == [str(n) for n in range(1, 31)], got
# a page added between two ("12A") takes no neighbour's number
p3 = [f"{text(40)}\n{n}" for n in range(1, 13)] + [text(40) + "\n12A."] + [f"{text(40)}\n{n}" for n in range(13, 25)]
got = [x for x, _ in pagelist.labelled(p3)]
assert got[11:14] == ["12", "", "13"] and got[-1] == "24", got

# a page that opens mid-paragraph is marked at its own first word, not at the paragraph
a, b = text(30), text(30)
files = [[("h1", "One"), ("p", a + " " + b), ("fn", "1 " + b)]]
marks = pagelist.find(files, [("7", "One\n" + a), ("8", "RUNNING HEAD 8\n" + b)])
assert marks[0, 1] == [(len(a) + 1, "8")], marks
# a page whose words are not in the book gets no mark, and no neighbour's place
marks = pagelist.find(files, [("7", a), ("x", text(30)), ("8", b)])
assert sorted(x for v in marks.values() for _, x in v) == ["7", "8"], marks

# a page that opens with words the book uses again and again is still marked at its first word
same = "This trace was recorded from"
tail1, tail2 = text(20), text(20)
files = [[("p", same + " " + tail1), ("p", same + " " + tail2)]]
marks = pagelist.find(files, [("1", "ECG 1\n" + same + " " + tail1), ("2", "ECG 2\n" + same + " " + tail2)])
assert marks == {(0, 0): [(0, "1")], (0, 1): [(0, "2")]}, marks

# the whole way: PDF -> EPUB
doc = pymupdf.open()
first, all_words = {}, []
for n in range(1, 13):
    pg = doc.new_page(width=420, height=600)
    body = text(100)
    all_words += body.split()
    first[n] = " ".join(body.split()[:4])
    pg.insert_textbox((50, 60, 370, 560), body, fontsize=11)
    pg.insert_text((205, 585), str(n + 40), fontsize=9)
doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
# paragraphs of 130 words on pages of 100: most pages open mid-paragraph
rows = [[("h1", "One")] + [("p", " ".join(all_words[k:k + 130])) for k in range(0, 1200, 130)]]
data = app.build_epub(rows, "T", "A", "en", pages=pagelist.of_doc(doc))
z = zipfile.ZipFile(io.BytesIO(data))
assert z.namelist()[0] == "mimetype" and z.infolist()[0].compress_type == zipfile.ZIP_STORED
for n in z.namelist():
    if n.endswith((".xhtml", ".ncx", ".opf")):
        etree.fromstring(z.read(n))
nav = z.read("EPUB/nav.xhtml").decode()
assert nav.count('epub:type="page-list"') == 1 and 'id="pages" hidden=""' in nav
links = re.findall(r'href="(ch\d+\.xhtml)#(pg\d+)">([^<]*)<', nav)
assert [x for *_, x in links] == [str(n + 40) for n in range(1, 13)], links
for f, i, lab in links:  # each number leads to the page's first words
    s = z.read("EPUB/" + f).decode()
    after = re.sub(r"<[^>]+>", "", s[s.index(f'id="{i}"'):].split(">", 1)[1])
    assert " ".join(after.split()).startswith(first[int(lab) - 40]), (lab, after[:60])
ncx = z.read("EPUB/toc.ncx").decode()
assert ncx.count("<pageTarget ") == 12 and 'content="52" name="dtb:maxPageNumber"' in ncx
# the words themselves are the same with and without the marks
words = lambda d: [re.sub(r"<[^>]+>", "", zipfile.ZipFile(io.BytesIO(d)).read(n).decode()).split()
                   for n in z.namelist() if re.search(r"ch\d+\.xhtml", n)]
assert words(data) == words(app.build_epub(rows, "T", "A"))

# marks live beside note links and italics, and a note's own row keeps its way back
on, off = app.IT_ON, app.IT_OFF
ch = [[("h1", "One"), ("p", f"Alpha beta gamma delta epsilon.¹ {on}Zeta eta theta iota kappa{off} lambda."), ("fn", "1 Smith 1914: 4.")]]
s = zipfile.ZipFile(io.BytesIO(app.build_epub(ch, "T", "A", pages=[("5", "Alpha beta gamma delta epsilon"),
                    ("6", "Zeta eta theta iota kappa lambda")]))).read("EPUB/ch1.xhtml").decode()
assert 'id="pg1"' in s and 'id="pg2"' in s and 'id="r1"' in s and 'id="n1"' in s and "<i>" in s, s
etree.fromstring(s.encode())
# ... and beside bold, whose mark once was the same character
assert pagelist.MARK not in app.BO_ON + app.BO_OFF + on + off and app._clean("a" + pagelist.MARK) == "a"
ch = [[("h1", "One"), ("p", f"Alpha beta gamma delta epsilon {app.BO_ON}zeta eta theta iota kappa{app.BO_OFF} lambda mu.")]]
s = zipfile.ZipFile(io.BytesIO(app.build_epub(ch, "T", "A", pages=[("5", "Alpha beta gamma delta epsilon"),
                    ("6", "theta iota kappa lambda mu")]))).read("EPUB/ch1.xhtml").decode()
assert re.search(r"<b>zeta eta <span[^>]*(/>|></span>)theta iota kappa</b>", s) and s.count('id="pg') == 2, s
etree.fromstring(s.encode())

# a translator gets no page marks to carry, and the translated book still has its page list
seen = []


def ask(*a, **k):
    seen.append(str(a))
    return None


real = book_translate.translate_items
book_translate.translate_items = lambda items, lang, *a, **k: (seen.extend(items), [x.upper() if "<" not in x else x for x in items])[1]
try:
    tr = zipfile.ZipFile(io.BytesIO(book_translate.translate_epub(data, "es")))
finally:
    book_translate.translate_items = real
assert seen and not any("pagebreak" in x for x in seen)
ids = {i for n in tr.namelist() if n.endswith("html") for i in re.findall(r'id="(pg\d+)"', tr.read(n).decode())}
assert ids == {i for _, i, _ in links} and tr.read("EPUB/nav.xhtml").decode().count("#pg") == 12
for n in tr.namelist():
    if n.endswith((".xhtml", ".ncx")):
        etree.fromstring(tr.read(n))
print("ok: printed page numbers")
