"""Captioned tables come out as tables (Snail 12-17, The Complete History of the Black Death; bench31 NIST, Fed).
Run: python3 test_tables.py"""
import html
import io
import os
import re
import tempfile
import zipfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
import app
import tables

PROSE = ("The plague went on along the coast and the towns there lost a third of their people before the winter came. "
         "Nothing in the registers of the parish says how many of them had left in time. ")


def page(doc, top, rows, xs, cap="Table 8. Institutions to parish cures in Somerset", rules=(), late_caption=False, size=9.5):
    """Prose, caption, cells at xs, prose. rows: lists of cell texts ("" = empty)."""
    p = doc.new_page(width=480, height=680)
    if late_caption:
        p.insert_text((90, top - 22), cap, fontsize=10)
    p.insert_textbox((60, 60, 420, top - 40), PROSE * 2 + "The towns that were spared", fontsize=10.5)
    if not late_caption:
        p.insert_text((90, top - 22), cap, fontsize=10)
    y = top
    for row in rows:
        for x, t in zip(xs, row):
            if t:
                p.insert_text((x, y), t, fontsize=size)
        y += 14
    for k in rules:
        p.draw_line((xs[0] - 4, top + 14 * k + 4), (420, top + 14 * k + 4))
    p.insert_textbox((60, y + 12, 420, 640), "did not stay so for long. " + PROSE * 3, fontsize=10.5)
    return p


def convert(doc):
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    data = app.build_epub(app._structure(app._text_blocks(doc), doc), "T", "A")
    z = zipfile.ZipFile(io.BytesIO(data))
    return "".join(z.read(n).decode() for n in z.namelist() if re.search(r"ch\d+\.xhtml", n))


def cells(t):
    return [[html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"(?s)<t[dh]\b[^>]*?(?:/>|>(.*?)</t[dh]>)", r)]
            for r in re.findall(r"(?s)<tr.*?</tr>", t)]


MONTHS = [["Month", "Sep", "Oct", "Nov", "Total"], ["Gasquet", "", "", "9", "235"], ["Lunn", "0", "3", "8", "182"], ["Total", "0", "3", "17", "417"]]
XS = [70, 150, 210, 270, 340]


def filler(doc):
    for _ in range(2):
        doc.new_page(width=480, height=680).insert_textbox((60, 60, 420, 640), PROSE * 12, fontsize=10.5)


def simple():
    for late in (False, True):  # the caption stored before the text above it, or after
        doc = pymupdf.open()
        page(doc, 220, MONTHS, XS, rules=(0,), late_caption=late)
        filler(doc)
        out = convert(doc)
        assert out.count("<table") == 1 and "<img" not in out, out[:1500]
        assert cells(out) == MONTHS, cells(out)
        assert "spared did not stay so" in re.sub(r"\s+", " ", out), "the sentence goes on past the table"
        cap = re.findall(r"(?s)<p[^>]*>\s*(?:<b>)?\s*Table 8\..*?</p>", out)
        assert len(cap) == 1 and "The plague" not in cap[0] and out.index("Table 8.") < out.index("<table"), cap


def boxed():
    """Lines between all rows: the label at mid-height and the cells' lines are one row (NIST 4-1)."""
    doc = pymupdf.open()
    rows = [["Requirement", "Level 1", "Level 2"], ["", "Memorized secret;", "Crypto device;"], ["Types", "look-up secret;", "software and"],
            ["", "one-time device", "memorized secret"], ["Reuse", "30 days", "12 hours"], ["Intent", "Not required", "Required"]]
    page(doc, 220, rows, [70, 170, 300], cap="Table 4-1 Summary of requirements", rules=(-1, 0, 3, 4, 5))
    filler(doc)
    got = cells(convert(doc))
    assert got == [["Requirement", "Level 1", "Level 2"], ["Types", "Memorized secret; look-up secret; one-time device",
                                                             "Crypto device; software and memorized secret"],
                   ["Reuse", "30 days", "12 hours"], ["Intent", "Not required", "Required"]], got


def unclear():
    """The same without the lines: nobody can tell which line is whose, so a picture."""
    doc = pymupdf.open()
    rows = [["Requirement", "Level 1", "Level 2"], ["", "Memorized secret;", "Crypto device;"], ["Types", "look-up secret;", "software and"],
            ["", "one-time device", "memorized secret"], ["", "SMS code", "two factors"], ["Reuse", "thirty days", "twelve hours"]]
    page(doc, 220, rows, [70, 170, 300], rules=(0,))
    filler(doc)
    out = convert(doc)
    assert "<table" not in out and "<img" in out and "look-up secret" not in out, out[:1500]


def no_table():
    """A paper's two text columns beside a caption, and a sentence that opens on "Table 7.": text stays text."""
    doc = pymupdf.open()
    for _ in range(3):
        p = doc.new_page(width=600, height=780)
        p.insert_textbox((50, 60, 290, 700), PROSE * 9, fontsize=10)
        p.insert_text((310, 70), "Table 9: Zero-shot results of the models.", fontsize=9)
        p.insert_textbox((310, 90, 550, 700), PROSE * 9, fontsize=10)
    out = convert(doc)
    assert "<table" not in out, out[:800]
    assert all(not tables.find(p, 10) for p in doc)


def over_the_page():
    doc = pymupdf.open()
    doc.new_page(width=480, height=680)
    doc.new_page(width=480, height=680)
    p = doc[0]
    p.insert_textbox((60, 60, 420, 400), PROSE * 4, fontsize=10.5)
    p.insert_text((90, 440), "Table 5. First outbreaks in mainland Italy", fontsize=10)
    q = doc[1]
    names = [f"Town {c}" for c in "ABCDEFGHIJKLMNOP"]
    for k, n in enumerate(["Place"] + names):
        pg, y = (p, 462 + 14 * k) if k < 12 else (q, 60 + 14 * (k - 12))
        pg.insert_text((70, y), n, fontsize=9.5)
        pg.insert_text((240, y), "Time" if not k else f"March {k}", fontsize=9.5)
    q.insert_textbox((60, 160, 420, 600), PROSE * 5, fontsize=10.5)
    filler(doc)
    out = convert(doc)
    got = [r for t in re.findall(r"(?s)<table.*?</table>", out) for r in cells(t)]
    assert [r[0] for r in got] == ["Place"] + names, got


if __name__ == "__main__":
    simple(); boxed(); unclear(); no_table(); over_the_page()
    print("ok: captioned tables are tables, unclear ones pictures, text stays text")
