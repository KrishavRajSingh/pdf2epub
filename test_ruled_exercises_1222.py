"""Exercises ruled off from each other, photos left and steps right, are text with photos, not tables.

Nardeen 12-22 (Hanna, Somatics, 162-p scan with an OCR layer, a paying reader):
- the rules between exercises and the photos' sides made "tables": ~4,800 words went into pictures cut
  mid-sentence, some steps were in neither the text nor a picture;
- a thin rule joined the photo on its left to the text on its right, and the photo box painted steps out;
- low photos (a figure lying down) and photos stacked with white between them were missed;
- each chapter opened on a picture of its own title;
- a chapter's running head on 2-5 pages stayed mid-sentence ("Trauma: The Role of Injury 81 shoulder").
Run: python3 test_ruled_exercises_1222.py
"""
import io, os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
from PIL import Image, ImageDraw
import app as pdf2epub

W, H = 427, 573
PHOTOS = [(56, 180, 214, 228), (56, 240, 214, 290), (56, 420, 214, 466)]  # low photos, two of them stacked
RULES = [168, 408]
STEPS = {184: "Turn over onto your stomach, plac-", 196: "ing your left cheek down on the", 208: "back of your right hand with the left",
         220: "hand lying alongside your body.", 244: "Slowly lift up the right elbow three", 256: "times and feel which muscles in the",
         268: "shoulder are contracting while you", 280: "breathe in and out very slowly.", 424: "Simultaneously lift elbow and hand",
         436: "and head to look over right shoul-", 448: "der and notice the contraction of", 460: "muscles from the shoulder down."}
PROSE = "This lesson allows you to understand why these exercises must be unrushed and slow"


def page(doc, steps=True, table=False):
    im = Image.new("RGB", (W * 2, H * 2), (250, 250, 250))
    d = ImageDraw.Draw(im)
    if steps:
        for y in RULES:
            d.rectangle([56 * 2, y * 2, 398 * 2, y * 2 + 1], fill=(20, 20, 20))
        for x0, y0, x1, y1 in PHOTOS:
            for x in range(x0 * 2, x1 * 2):  # grey ground, a dark figure across it
                d.line([(x, y0 * 2), (x, y1 * 2)], fill=(150 + x % 40,) * 3)
            d.rectangle([x0 * 2 + 30, y0 * 2 + 20, x1 * 2 - 30, y1 * 2 - 20], fill=(25, 25, 25))
    if table:
        for y in (170, 200, 300):
            d.rectangle([56 * 2, y * 2, 398 * 2, y * 2 + 1], fill=(20, 20, 20))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    p = doc.new_page(width=W, height=H)
    p.insert_image(p.rect, stream=buf.getvalue())

    def line(x, y, t):  # the scan's print, with the OCR layer's words on it
        p.insert_text((x, y + 8), t, fontsize=9)
    for y in range(60, 150, 12):
        line(56, y, PROSE)
    if steps:
        for y, t in STEPS.items():
            line(236, y, t)
        line(222, 184, "2.")
    if table:
        for k, row in enumerate(["Exercise", "Lying down", "Sitting up", "Walking", "Standing"]):
            line(60, 180 + 24 * k, row)
            line(200, 180 + 24 * k, "Times" if not k else str(10 * k))
            line(300, 180 + 24 * k, "Minutes" if not k else str(5 * k))


def main():
    doc = pymupdf.open()
    for _ in range(4):
        page(doc)
    page(doc, steps=False, table=True)
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")

    assert pdf2epub._exhibit_boxes(doc[0]) == [], pdf2epub._exhibit_boxes(doc[0])
    assert len(pdf2epub._exhibit_boxes(doc[4])) == 1, "a real ruled table is still a picture"

    pics = pdf2epub.layer_pics(doc)
    boxes = [pymupdf.Rect(a * W, b * H, c * W, d * H) for a, b, c, d in pics.get(0, [])]
    for ph in PHOTOS:
        r = pymupdf.Rect(ph)
        assert any((r & b).get_area() > 0.9 * r.get_area() for b in boxes), ("photo missed", ph, boxes)
    for w in doc[0].get_text("words"):
        assert not any((pymupdf.Rect(w[:4]) & b).get_area() > 0 for b in boxes), ("text in a photo box", w[4], boxes)

    line = lambda y, t: {"x0": 60, "x1": 60 + 6 * len(t), "y0": y, "y1": y + 12, "words": [(0, 0, 0, 0, w) for w in t.split()]}
    assert pdf2epub._opener_lines([line(50, "Chapter 2"), line(80, "James (32 Years): The Nightmare Back")])
    assert not pdf2epub._opener_lines([line(50, "Total Current Assets"), line(80, "$8,000")])

    body = " ".join(["The arm of the client hung a little lower than it should and he felt it when he walked."] * 4)
    front = ["A Book"] * 4
    pages = front + [
        "Trauma\n\nThe Role of Injury\n\n" + body,
        "80 Somatics\n\n" + body,
        "Trauma: The Role of Injury 81 shoulder and the hip. " + body,
        "82 Somatics\n\n" + body,
        "Trauma: The Role of Injury\n\n" + body,
        "84\n\nPRIVATE GASPARD\n\nA rumor was current. " + body,
        body,
        "86\n\nPRIVATE GASPARD\n\nA well known tune. " + body,
    ]
    got = pdf2epub._drop_page_heads(pages)
    assert got[6].startswith("shoulder and the hip."), got[6][:60]
    assert got[8] == body, got[8][:60]
    assert "A rumor was current." in got[9] and "A well known tune." in got[11], (got[9][:60], got[11][:60])
    assert got[4] == pages[4] and got[10] == body, "an opening or a page of text is left as it is"
    # two pages that happen to open alike, no number beside: text
    same = front + ["He did not answer me. " + body, "x " + body, "He did not answer her. " + body]
    assert pdf2epub._drop_page_heads(same) == same

    # a bookmark set the chapter's title: the printed one does not open it again
    title = "05: Alexander (81 Years): Los Viejitos"
    for lead in (["Chapter 5", "Alexander (81 Years): Los Viejitos"], ["Chapter 5 Alexander (81 Years):", "Los Viejitos"],
                 ["29", "Chapter 5", "Alexander (81 Years):", "Los Viejitos"]):
        assert pdf2epub._drop_opening_title(lead + [body], title)[-1] == body
        assert len(pdf2epub._drop_opening_title(lead + [body], title)) == 1 + (lead[0] == "29"), lead
    assert pdf2epub._drop_opening_title(["Alexander was eighty-one.", body], title) == ["Alexander was eighty-one.", body]
    # a head on one page only, proven by the open chapter's title
    cut = pdf2epub._cut_open_title
    assert cut("The Muscular Reflexes of Stress 47\n\n" + body, "07: The Muscular Reflexes of Stress") == body
    assert cut("The Muscular Reflexes of the arm", "07: The Muscular Reflexes of Stress").startswith("The Muscular")
    # a step's label at the end of the step before
    steps = ["A. MOVEMENT\n\nLift.\n\nB. MOVEMENT\n\nLower."] * 3 + ["Rest on the floor. C. MOVEMENT\n\nLift the leg."]
    assert pdf2epub._split_labels(steps)[3] == "Rest on the floor.\n\nC. MOVEMENT\n\nLift the leg."
    assert pdf2epub._split_labels(["He joined the C. ARMY", "x"]) == ["He joined the C. ARMY", "x"]
    print("ok test_ruled_exercises_1222")


if __name__ == "__main__":
    main()
