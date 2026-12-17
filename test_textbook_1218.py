"""Ali 12-18, a medical textbook: diagrams in labelled boxes were dropped, running heads became chapters,
bold words and coloured headings came out plain. Run: python3 test_textbook_1218.py
"""
import io, os, re, tempfile, zipfile
from xml.dom import minidom

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
from fastapi.testclient import TestClient
import app as a

RED = (0xed / 255, 0x18 / 255, 0x49 / 255)
BODY = ("The electrical discharge for each cardiac cycle normally starts in a special area of the atrium and "
        "then spreads through the muscle fibres of the heart in a regular order. ") * 3


def book():
    d, toc = pymupdf.open(), []
    for i in range(36):
        p, ch, sec = d.new_page(width=584, height=584), i // 12 + 1, i // 3 + 1
        p.insert_text((90, 52), f"Section name {sec}" if i % 2 else f"Chapter name {ch}", fontsize=13)
        y = 95
        if i % 12 == 0:
            p.insert_text((90, y), f"Chapter name {ch}", fontsize=16); toc.append([1, f"Chapter name {ch}", i + 1]); y += 30
        if i % 3 == 0:
            p.insert_text((90, y), f"Section name {sec}".upper(), fontsize=13); toc.append([2, f"Section name {sec}", i + 1]); y += 22
        if i % 3 == 1:
            p.insert_text((90, y), f"INNER TOPIC {sec}", fontsize=12.2, fontname="hebo", color=RED); y += 20
        assert p.insert_textbox((90, y, 500, y + 130), BODY, fontsize=10.5) > 0
        p.insert_text((90, y + 145), "This is called the", fontsize=10.5)
        p.insert_text((172, y + 145), f"sinus{'abcdefghijklmnopqrstuvwxyzabcdefghij'[i]}x rhythm", fontsize=10.5, fontname="hebo")
        p.insert_text((262, y + 145), "and it is the normal one in healthy people.", fontsize=10.5)
        if i % 3 == 2:  # the label sits on the box, inside its top edge; notes under the drawing stay text
            p.draw_rect((90, 330, 500, 520), color=RED, width=1)
            p.insert_text((96, 341), f"Fig. {ch}.{sec}", fontsize=8)
            p.insert_text((96, 356), f"The wiring diagram number {sec} of the heart", fontsize=10, fontname="hebo", color=RED)
            for k in range(5):
                p.draw_line((150, 380 + k * 12), (400, 400 + k * 8), width=1)
            p.insert_text((110, 400), "Bundle of His", fontsize=9)
            p.insert_textbox((96, 470, 490, 518), "Compare this trace with the one before it, recorded from the same patient "
                             "on the next morning after a night of rest.", fontsize=9)
        if i == 4:  # a note beside the trace, inside the box: the picture keeps it, and so does the text
            p.draw_rect((90, 330, 500, 520), color=RED, width=1)
            p.insert_text((96, 341), "Fig. 9.9", fontsize=8)
            for k in range(5):
                p.draw_line((100, 380 + k * 12), (300, 400 + k * 8), width=1)
            p.insert_textbox((320, 380, 495, 480), "\u2022 Regular P waves at a rate of 75 per minute, "
                             "each one followed by a narrow complex", fontsize=9)
        if i == 7:  # a tracing in a box labelled "ECG 1", not "Fig."
            p.draw_rect((90, 330, 500, 470), color=RED, width=1)
            p.insert_text((96, 341), "ECG 1", fontsize=9)
            for k in range(6):
                p.draw_line((100 + k * 60, 400), (130 + k * 60, 360), width=1)
            p.insert_text((150, 380), "V1", fontsize=9)
    ix = d.new_page(width=584, height=584)  # an index in 8pt with a rule between its columns: text, not a picture
    ix.insert_text((90, 52), "Index", fontsize=13)
    ix.draw_line((292, 90), (292, 520), width=0.5)
    for k in range(40):
        for x in (90, 300):
            ix.insert_text((x, 95 + k * 10.5), f"entry number {k} in column {x}, 12, 34, 56", fontsize=8)
    toc.append([1, "Index", 37])
    d.set_toc(toc)
    return d.tobytes()


r = TestClient(a.app).post("/convert", files={"f": ("t.pdf", book(), "application/pdf")})
assert r.status_code == 200, r.text[:200]
z = zipfile.ZipFile(io.BytesIO(r.content))
pages = [z.read(n).decode() for n in z.namelist() if re.search(r"ch\d+\.xhtml$", n)]
for x in pages:
    minidom.parseString(x.encode())
t, nav = "".join(pages), z.read(next(n for n in z.namelist() if n.endswith("nav.xhtml"))).decode()
names = [re.sub("<[^>]+>", "", x).strip() for x in re.findall(r"<a [^>]*>(.*?)</a>", nav.split('role="doc-pagelist"')[0], re.S)]  # chapters, not page numbers
assert t.count("<img") == 14, ("figures", t.count("<img"))
assert "<p>V1</p>" not in t, "a tracing's lead label ran into the text"
assert "Regular P waves at a rate of 75 per minute" in t, "a note beside the trace must be text too"
assert t.count("entry number 39 in column 300") == 1, "the index page must stay text"
assert "Bundle of His" not in t, "a diagram's label ran into the text"
assert t.count("recorded from the same patient") == 12, "the note under the trace must stay text"
assert len(names) <= 3 + 12 + 12 + 1 and len(set(names)) == len(names), names
assert sum(n.startswith("INNER TOPIC") for n in names) == 12 and sum(n.startswith("SECTION NAME") for n in names) == 12, names
assert "Section name 1<" not in t, "a running head is in the text"
assert "<b>sinusax rhythm</b>" in t, re.findall(r"This is called.{80}", t)[:1]
assert re.search(r'<h3 id="[^"]+" style="color:#ed1849">INNER TOPIC 1<', t), re.findall("<h3.{60}", t)[:2]
# crossing bold and italic runs stay well-formed; colours unreadable in dark mode are left out
s = a._ital(f"a {a.BO_ON}b {a.IT_ON}c{a.BO_OFF} d{a.IT_OFF} e")
minidom.parseString(f"<p>{s}</p>"); assert s == "a <b>b </b><b><i>c</i></b><i> d</i> e", s
assert a._contrast(0x003366, 0.0) < 3 <= a._contrast(0xed1849, 0.0)
print("ok — textbook: boxed figures, sections, bold and heading colour")
