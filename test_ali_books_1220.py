"""Ali 12-20, two medical books (Pre-Rotation Book, Chest X-ray Made Easy): a chapter tab on every page made a
chapter per page, a two-column contents with each chapter's authors was thrown away, the chapters' own short
contents took the sections, a red title bar and a cropped photo turned titles into pictures, a two-column list
became a picture. Run: python3 test_ali_books_1220.py
"""
import io, os, re, tempfile, zipfile
from xml.dom import minidom

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
from fastapi.testclient import TestClient
import app as a

BODY = ("Measure the interval between two beats and count the large squares between them on the strip, "
        "then divide three hundred by that number to find the rate of the heart. ") * 3
NAMES = ["Heart Tracings", "Cardiac Emergencies", "Brain Scans", "Nerve Emergencies", "Fluids Given by Vein",
         "Salts in the Blood", "Acid and Base Balance"]
AUTHORS = ["Khalid Faris M.B.Ch.B", "Ali Neamah M.B.Ch.B", "Hagar Algburi M.B.Ch.B"]


def convert(pdf: bytes):
    r = TestClient(a.app).post("/convert", files={"f": ("t.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text[:200]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    pages = [z.read(n).decode() for n in z.namelist() if re.search(r"ch\d+\.xhtml$", n)]
    for x in pages:
        minidom.parseString(x.encode())
    nav = z.read(next(n for n in z.namelist() if n.endswith("nav.xhtml"))).decode().split('role="doc-pagelist"')[0]
    names = [re.sub("<[^>]+>", "", x).strip() for x in re.findall(r"<a [^>]*>(.*?)</a>", nav, re.S)]
    return "".join(pages), names


def tabbed_book():
    """Two-column contents with bylines, a divider page per chapter, a tab on every page of a chapter."""
    d = pymupdf.open()
    for title in ("Pre", "Rotation", "Book"):
        d.new_page(width=600, height=850).insert_text((80, 300), title, fontsize=40)
    c = d.new_page(width=600, height=850)
    c.insert_text((40, 60), "Contents", fontsize=24)
    folios, folio = [], 5
    for k in range(len(NAMES)):
        folios.append(folio)
        folio += 1 + 4 + (k % 3)
    for k, name in enumerate(NAMES):
        x, y = (40, 110 + 150 * k) if k < 4 else (320, 110 + 150 * (k - 4))
        c.insert_text((x, y), f"Chapter {k + 1}: {name}\u2026.{folios[k]}", fontsize=11)
        for j, au in enumerate(AUTHORS[: 2 + k % 2]):
            c.insert_text((x, y + 18 * (j + 1)), au, fontsize=10)
    for k, name in enumerate(NAMES):
        while len(d) < folios[k] - 1:
            d.new_page(width=600, height=850)
        dv = d.new_page(width=600, height=850)
        dv.insert_text((80, 160), f"Chapter {k + 1}", fontsize=36)
        dv.insert_text((80, 230), name, fontsize=32)
        dv.insert_text((540, 820), str(len(d)), fontsize=9)
        for j in range(4 + k % 3):
            p = d.new_page(width=600, height=850)
            ty = 30 + 6 * k  # the tab sits at another height in each chapter
            p.insert_text((40, ty), str(k + 1), fontsize=40)
            p.insert_text((80, ty - 10), "Chapter", fontsize=11)
            p.insert_text((80, ty + 6), name, fontsize=15)
            p.insert_text((40, 150), f"Topic {k + 1}.{j + 1} in this chapter", fontsize=16)
            assert p.insert_textbox((40, 180, 560, 330), BODY, fontsize=14) > 0
            p.insert_text((540, 820), str(len(d)), fontsize=9)
    return d.tobytes()


t, names = convert(tabbed_book())
chapters = [n for n in names if n.startswith("Chapter")]
assert [re.sub(r"^Chapter \d+[:.]?\s*", "", n) for n in chapters] == NAMES, names
assert not any(n.strip().lower() == "chapter" for n in names), names
assert not any("M.B.Ch.B" in n for n in names), "the authors' names went into the chapter titles"
assert all(sum(nm in n for n in names) == 1 for nm in NAMES), "the tab's title came back as a section"
assert len(names) == len(NAMES) + sum(4 + k % 3 for k in range(len(NAMES))), names


def xray_book():
    """Printed contents with numbered sections; each chapter opens with its own short contents; a section
    title in text type on a red bar beside a small sketch; a photo under it; a two-column list of phrases."""
    d = pymupdf.open()
    d.new_page(width=348, height=526).insert_text((40, 200), "Chest Book", fontsize=30)
    c = d.new_page(width=348, height=526)
    c.insert_text((40, 40), "Contents", fontsize=16)
    rows, folio, plan = [], 1, []
    for ch in range(1, 5):
        rows.append((f"{ch}. Chapter title {ch}", folio))
        plan.append(("ch", ch, 0, folio))
        folio += 1
        for s in range(1, 4):
            rows.append((f"{ch}.{s}\u2002 Section words {ch} {s}", folio))
            plan.append(("sec", ch, s, folio))
            folio += 2
    for k, (row, f) in enumerate(rows):
        c.insert_text((40, 70 + 12 * k), f"{row}\u2003 {f}", fontsize=8)
    off = len(d)  # printed page 1 is the next PDF page
    photo = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 300), False)
    photo.set_rect(photo.irect, (90, 90, 90))
    for kind, ch, s, f in plan:
        while len(d) < f - 1 + off:
            p = d.new_page(width=348, height=526)
            assert p.insert_textbox((40, 60, 310, 300), BODY, fontsize=9, fontname="tiro") > 0
        p = d.new_page(width=348, height=526)
        if kind == "ch":
            p.insert_text((100, 75), "CHAPTER", fontsize=12)
            p.insert_text((150, 150), f"Chapter title {ch}", fontsize=24)
            for k in range(1, 4):
                p.insert_text((170, 250 + 12 * k), f"{ch}.{k}\u2002 Section words {ch} {k} .  .  .  .  .  . {f + 2 * k - 1}",
                              fontsize=8)
            continue
        p.draw_rect((42, 17, 348, 34), color=(0.8, 0.2, 0.3), fill=(0.8, 0.2, 0.3))  # running-head strip
        p.insert_text((48, 30), f"Section words {ch} {s}", fontsize=8.5, color=(1, 1, 1))
        p.draw_line((34, 92), (226, 92), color=(0.8, 0.2, 0.3), width=6)  # the title bar's rules
        p.draw_line((34, 99), (226, 99), color=(0.8, 0.2, 0.3), width=0.5)
        p.insert_text((40, 90), f"{ch}.{s}\u2002 Section words {ch} {s}", fontsize=9, fontname="hebo")
        for k in range(16):  # the small lung sketch beside the title
            p.draw_line((240 + 4 * k, 40), (300 - 3 * k, 104), width=0.6)
        p.draw_rect((230, 38, 314, 106), color=(0, 0, 0), width=0.5)
        p.insert_image((34, 122, 318, 398), pixmap=photo)
        assert p.insert_textbox((40, 410, 310, 500), "The film shows the lungs and the heart in a patient sitting up, "
                                "taken from the front with the patient breathing in.", fontsize=9, fontname="tiro") > 0
    p = d.new_page(width=348, height=526)  # a list of causes in two columns, in a tinted box
    p.draw_rect((35, 57, 314, 234), fill=(0.95, 0.85, 0.85), color=None)
    p.insert_text((40, 70), "Some causes of the disease", fontsize=9, fontname="hebo")
    for k, (l, r) in enumerate([("Lung trauma", "Drowning"), ("Pneumonia", "Fat embolism after trauma"),
                                ("Radiation", "Hypersensitivity reactions"), ("Sepsis", "Transfusion reactions"),
                                ("Aspiration of gas", "Drugs of abuse")]):
        p.insert_text((40, 120 + 10 * k), l, fontsize=7.5)
        p.insert_text((195, 120 + 10 * k), r, fontsize=7.5)
    assert p.insert_textbox((40, 260, 310, 400), BODY, fontsize=9, fontname="tiro") > 0
    return d.tobytes()


t, names = convert(xray_book())
secs = [n for n in names if re.match(r"\d\.\d\W", n)]
assert len(secs) == 12, names
assert [n for n in names if re.match(r"\d\. ", n)] == [f"{k}. Chapter title {k}" for k in range(1, 5)], names
assert not any(n.strip().lower() == "chapter" or re.search(r"\.\s*\d+$", n) for n in names), names
assert "Section words 2 3 .  ." not in t, "the chapter's short contents stayed in the text"
assert "Transfusion reactions" in t and "Lung trauma" in t, "a two-column list became a picture"
print("ok")
