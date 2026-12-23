"""How a scanned page looks is kept (anotherlevl 12-23, Silver, a 402-page photo scan with no text layer): a big set-off
title is a heading, centred lines stay centred, a limerick keeps its lines and indents, a giant "!" is a picture in its
place, italics are italic, text in the spine's shadow is read, a blank leaf is no picture.
Run: python3 test_look_1223.py"""
import os, re, sys, tempfile, zipfile
from io import BytesIO
os.environ["LOG_DIR"] = tempfile.mkdtemp()
os.environ["OPENROUTER_API_KEY"] = ""
import pymupdf
import numpy as np
from PIL import Image
import app

PROSE = ("The harbour lay quiet under a thin fog and the boats knocked softly against the piles while the keeper walked "
         "along the wall with his lamp held low. He counted the ropes as he had done each night for thirty years and he "
         "found them all in their places. Nobody came down from the town at that hour except the baker who wanted fish "
         "for his cat and a word about the weather. They spoke of the wind and of the price of flour and then the baker "
         "went home again up the steep street. ")


def page(doc, parts, folio, shade=False):
    """parts: (kind, text) set on a page of its own, then turned into a photo of that page."""
    src = pymupdf.open()
    p = src.new_page(width=420, height=640)
    if folio:
        p.insert_text((60, 40), f"{folio} The Quiet Harbour", fontname="tiro", fontsize=9)
    y = 70
    for kind, t in parts:
        if kind == "prose":
            words, line, first = t.split(), "", True
            for w in words + [None]:
                x = 60 + (14 if first else 0)
                if w is None or pymupdf.get_text_length((line + " " + w).strip(), "tiro", 11) > 300 - (14 if first else 0):
                    # full lines run to the margin, as set in a book
                    gap = 0
                    if w is not None and " " in line:
                        gap = (300 - (14 if first else 0) - pymupdf.get_text_length(line, "tiro", 11)) / line.count(" ")
                    for q in line.split():
                        f = "tiit" if q.startswith("_") else "tiro"
                        q = q.strip("_")
                        p.insert_text((x, y), q, fontname=f, fontsize=11)
                        x += pymupdf.get_text_length(q + " ", f, 11) + gap
                    y, line, first = y + 14, w or "", False
                else:
                    line = (line + " " + w).strip()
        elif kind in ("head", "center"):
            size = 16 if kind == "head" else 11
            y += 18
            for ln in t.split("/"):
                w = pymupdf.get_text_length(ln, "tiro", size)
                p.insert_text((210 - w / 2, y), ln, fontname="tiro", fontsize=size)
                y += size * 1.3
            y += 16
        elif kind == "verse":
            y += 14
            for ln in t.split("/"):
                p.insert_text((90 + 12 * (len(ln) - len(ln.lstrip(">"))), y), ln.lstrip(">"), fontname="tiro", fontsize=11)
                y += 14
            y += 14
        elif kind == "bang":
            p.insert_text((200, y + 90), "!", fontname="hebo", fontsize=120)
            y += 120
    pm = p.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    g = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.width).astype(np.float32)
    if shade:
        g = g * np.linspace(1, .45, pm.width)[None, :]
    buf = BytesIO()
    Image.fromarray(g.astype(np.uint8)).save(buf, "JPEG", quality=88)
    q = doc.new_page(width=420, height=640)
    q.insert_image(q.rect, stream=buf.getvalue())


doc = pymupdf.open()
P = ("prose", PROSE)
for n in range(1, 8):
    page(doc, [P, P, P], n)
page(doc, [P, ("head", "The Keeper Counts the Ropes/in the Winter of the Flood"), ("center", "All ropes are equal in the dark./Old saying"), P], 8)
page(doc, [P, ("verse", "There was a young keeper of Dover/>Whose lamp had been tilted right over/He said with a sigh/>>As the boats drifted by/I should have grown barley and clover"), P], 9)
page(doc, [P, ("bang", ""), P], 10)
page(doc, [("prose", PROSE.replace("each night for thirty years", "_each_ _night_ _for_ _thirty_ _years_")), P], 11)
page(doc, [], 0, shade=True)
page(doc, [("center", "The tide keeps no promises to anyone./A harbour song")], 0, shade=True)

look, pics, confs = {}, {}, {}
pages = app.ocr_doc(doc, layout=True, lang="eng", pics=pics, confs=confs, look=look)
texts = [t for t, _ in pages]
figs = app._scan_figures(doc, pages, pics, look)
chapters = app.ocr_chapters(texts, figs, {}, {}, look)
rows = [r for ch in chapters for r in ch]
kinds = lambda k: [t for kk, t in rows if kk == k]
bad = []


def ok(what, cond, got=None):
    if not cond:
        bad.append(what)
        print("FAIL", what, got if got is not None else "")


ok("title is a heading in one piece", "The Keeper Counts the Ropes in the Winter of the Flood" in kinds("s2"), kinds("s2"))
ok("no other heading", len(kinds("s2")) == 1, kinds("s2"))
ok("centred lines keep their break", any(re.fullmatch("All ropes are equal in the dark.\u2028Old saying", t) for t in kinds("pc")), kinds("pc"))
v = (kinds("pv") or [""])[0].split("\u2028")
ok("limerick keeps five lines", len(v) == 5, v)
ok("and its indents", [len(x) - len(x.lstrip("\u2003")) for x in v] == [0, 1, 0, 2, 0], v)
ok("one picture, the exclamation mark", len(kinds("img")) == 1 and sorted(figs) == [9], sorted(figs))
j = next((n for n, r in enumerate(rows) if r[0] == "img"), 0)
ok("in its place between the paragraphs", j and rows[j - 1][0] == "p" and rows[j + 1][0] == "p")
ok("shaded page is read", any("The tide keeps no promises to anyone." in t for _, t in rows if isinstance(t, str)))
data = app.build_epub(chapters, "T", "", "en", None, app.scan_italics(doc, {}, look))
z = zipfile.ZipFile(BytesIO(data))
h = "".join(z.read(n).decode() for n in z.namelist() if re.search(r"ch\d+\.xhtml", n))
ok("italics, only those", re.findall(r"<i>(.*?)</i>", h) == ["each night for thirty years"], re.findall(r"<i>(.*?)</i>", h))
ok("centred in the EPUB", 'text-align:center;margin:1em 0">All ropes' in h)
ok("prose is whole", len(re.findall("wanted fish for his cat", h)) == sum(t.count("wanted fish") for t in texts) >= 28, len(re.findall("wanted fish for his cat", h)))
# a book with no printed contents: its chapters are still found by the old rules, whatever the look says
import pagelook
tx = ["PREFACE.\n\n" + PROSE, PROSE, "1 A PAIR OF JACKS OR BETTER\n\n" + PROSE, PROSE]
lk = {i: {"text": t, "figs": [], "whole": False, "ital": [], "conf": 96.0, "styles": []} for i, t in enumerate(tx)}
lk[0]["styles"] = [("center", ["PREFACE."], [0])]
lk[2]["styles"] = [("center", ["1 A PAIR OF JACKS OR BETTER"], [0])]
got = [t for ch in app.ocr_chapters(tx, {}, {}, {}, lk) for k, t in ch if k == "h1"]
ok("chapters stay chapters", got == ["PREFACE.", "1 A PAIR OF JACKS OR BETTER"], got)
m = {"w": 1000, "h": 1500, "blobs": [(0, 700, 10, 760, 300), (300, 300, 600, 600, 30000)]}
ok("empty shaded paper is no picture", pagelook.bare(m, (0, .45, 1, 1)) and not pagelook.bare(m, (.25, .15, .65, .45)))
# lettering half read (Silver p. 215, the server's Tesseract): "VII" as "Ul", 64 sure. A picture, no heading
row = lambda t, x, y, ww, hh, c: (x, y, x + ww, y + hh, c, t, None)
line = lambda ws: {"words": ws, "x0": ws[0][0], "y0": min(w[1] for w in ws), "x1": ws[-1][2], "y1": max(w[3] for w in ws), "conf": sum(w[4] for w in ws) / len(ws)}
letters = [line([row("Ul", 450, 300, 60, 70, 90)]), line([row(t, 200 + 130 * n, 400, 110, 70, 64) for n, t in enumerate(["CHE", "BA(DOE", "OF", "BABY", "FAC"])])]
prose = [line([row("harbour", 100 + 100 * n, 700 + 45 * k, 90, 30, 96) for n in range(8)]) for k in range(6)]
blobs = [(q[0], q[1], q[2], q[3], 2500) for ln in letters for q in ln["words"]]
frame = {"pitch": 45, "size": 30, "L": lambda y: 100, "R": lambda y: 890}
got = pagelook._pictures({"w": 1000, "h": 1500, "blobs": blobs}, frame, letters + prose)[0]
ok("half-read lettering is one picture, numeral and all", len(got) == 1 and got[0][1] <= 300 and got[0][3] >= 470, got)
top = line([row("cre*", 400, 1010, 60, 50, 72), row("Menge,", 470, 1010, 90, 50, 72)])
ring = [(400, 1015, 460, 1060, 1500), (470, 1015, 560, 1060, 1500), (300, 1050, 380, 1300, 6000), (600, 1050, 680, 1300, 6000)]
got = pagelook._pictures({"w": 1000, "h": 1500, "blobs": ring}, frame, prose + [top])[0]
ok("a spiral is whole, its half-read top too", len(got) == 1 and got[0][1] <= 1015, got)
print("FAILED" if bad else "ok: look")
sys.exit(bool(bad))
