"""Scan pictures carry no text into the book, and footnotes that lost their markers still go to Notes.

Esteban 12-16 (El mundo en el oído, chapter 1 as a 41-p PDF):
- p. 32, a Kircher plate: the ink finder's box took the plate, its caption and half a page of prose;
- the AI / Drive read the Latin lettering inside the plates, and "OSSICVLA ORGANI AVDITVS DIVERSORVM
  ANIMALIVM", "TRYXAPERAVDIT V", "LIBER.X. TRAGIL DE POTENTIS" each opened a chapter;
- Drive drops raised note markers from the prose, so "2 Aurora IV, 250." stayed in the text.
Run: python3 test_scan_pic_text_1216.py
"""
import io, os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
from PIL import Image, ImageDraw
import app as pdf2epub

LINE = "dando a entender la rapidez y sensibilidad de este sentido y de igual manera"
W, H = 400, 660
PLATE = pymupdf.Rect(90, 60, 300, 400)  # the plate, laid over the page scan as its own image


def img(w, h, draw):
    im = Image.new("RGB", (w, h), (250, 250, 250))
    draw(ImageDraw.Draw(im))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def page_doc():
    doc = pymupdf.open()
    p = doc.new_page(width=W, height=H)

    def paper(d):  # the scan: text lines as ink, the plate's place inked too, the caption beside it
        for y in list(range(20, 50, 14)) + list(range(420, 640, 14)):
            d.rectangle([40, y, 360, y + 6], fill=(30, 30, 30))
        for y in range(120, 220, 14):
            d.rectangle([310, y, 380, y + 6], fill=(30, 30, 30))
        d.rectangle([PLATE.x0, PLATE.y0, PLATE.x1, PLATE.y1], fill=(60, 60, 60))
    p.insert_image(p.rect, stream=img(W, H, paper))

    def plate(d):  # an engraving with lettering in it
        for k in range(0, 210, 5):
            d.line([(k, 0), (210 - k, 340)], fill=(15, 15, 15), width=2)
    p.insert_image(PLATE, stream=img(int(PLATE.width), int(PLATE.height), plate))
    for y in list(range(26, 56, 14)) + list(range(426, 646, 14)):  # the old OCR layer: prose and caption only
        p.insert_text((40, y), LINE, fontsize=7, render_mode=3)
    for k, y in enumerate(range(126, 226, 14)):
        p.insert_text((310, y), ["8. Athanasius", "Kircher,", "Musurgia", "universalis", "(1650).", "Sistema",
                                 "auditivo", "externo."][k], fontsize=7, render_mode=3)
    return pymupdf.open(stream=doc.tobytes(), filetype="pdf")


def main():
    doc = page_doc()
    # the box the ink finder gave on his p. 32: plate, caption and the prose under it
    real = pdf2epub._scan_photos
    pdf2epub._scan_photos = lambda page, blocks, known: [pymupdf.Rect(0.22 * W, 0.07 * H, 0.96 * W, 0.94 * H)]
    try:
        pics = pdf2epub.layer_pics(doc)
    finally:
        pdf2epub._scan_photos = real
    assert 0 in pics and len(pics[0]) == 1, pics
    x0, y0, x1, y1 = pics[0][0]
    # the plate only: not the prose under it, not the caption beside it
    assert y1 <= 405 / H and x1 <= 305 / W and (x1 - x0) * (y1 - y0) >= 0.8 * PLATE.get_area() / (W * H), pics[0]

    seen = {}

    def reader(image, lang):
        seen["img"] = image
        return "texto"
    pdf2epub.layer_scan_pages(doc, "es", "", drive=reader, pics=pics)
    pm = pymupdf.Pixmap(seen["img"])
    gray = pymupdf.Pixmap(pymupdf.csGRAY, pm) if pm.n > 1 else pm

    def dark(rx0, ry0, rx1, ry1):  # share of dark pixels in a page-fraction box of the read image
        n = d = 0
        for yy in range(int(ry0 * gray.height), int(ry1 * gray.height), 3):
            for xx in range(int(rx0 * gray.width), int(rx1 * gray.width), 3):
                n += 1
                d += gray.pixel(xx, yy)[0] < 128
        return d / max(1, n)
    assert dark(*[v / s for v, s in zip((PLATE.x0 + 5, PLATE.y0 + 5, PLATE.x1 - 5, PLATE.y1 - 5), (W, H, W, H))]) < 0.02
    assert dark(40 / W, 420 / H, 360 / W, 640 / H) > 0.2  # the prose is still there to read

    # (anotherlevl 12-16, Greenblatt) a chapter opener whose title block made a box over 69% of the
    # page: painting it out lost the title and first paragraphs; such a box is read as before
    opener = page_doc()[0]
    big = [(0.05, 0.03, 0.86, 0.88)]
    raw = opener.get_pixmap(dpi=72).tobytes("jpg")
    assert pdf2epub._blank_pics(opener, raw, big) == raw

    # a page of prose with the binding's shadow down its margin is no table (17 of his 41 pages were)
    sh = pymupdf.open()
    q = sh.new_page(width=W, height=H)

    def shadow(d):
        for x in range(4, 24):
            d.line([(x, 100), (x, 500)], fill=(40 + 8 * (x % 3), 40, 40), width=1)
        for y in range(60, 600, 14):
            for x in range(40, 360, 26):  # words, not a rule
                d.rectangle([x, y, x + 20, y + 6], fill=(30, 30, 30))
    q.insert_image(q.rect, stream=img(W, H, shadow))
    # his old layer cuts words up ("in stru m e nto", "coincid e ncia"): no line of it counts as prose
    broken = " ".join(" ".join(w[k:k + 2] for k in range(0, len(w), 2)) for w in LINE.split())
    for y in range(66, 606, 14):
        q.insert_text((40, y), broken, fontsize=4, render_mode=3)
    sh = pymupdf.open(stream=sh.tobytes(), filetype="pdf")
    assert pdf2epub._exhibit_boxes(sh[0]) == [], pdf2epub._exhibit_boxes(sh[0])

    # a box that takes in an engraving and the prose beside it does not replace the engraving's crop
    real_boxes = pdf2epub._exhibit_boxes
    pdf2epub._exhibit_boxes = lambda page, img=None: [pymupdf.Rect(20, 20, 390, 640)]
    try:
        figs = {0: [b"engraving"]}
        texts = [LINE + "\n\n" + LINE]
        out = pdf2epub._exhibits(doc, texts, figs, pics, {})
    finally:
        pdf2epub._exhibit_boxes = real_boxes
    assert figs == {0: [b"engraving"]} and out == texts, (figs, out)

    # (anotherlevl 12-16, Greenblatt p. 257) a photo goes where it stands on the page, not at the page top
    # inside the paragraph carried over from the page before
    above = "Esto explica un proceso cultural."
    below = " ".join([LINE] * 8)
    placed = pdf2epub._place_pics(doc, ["carried over from the last page\n\n" + above + "\n\n" + below],
                                  {0: [b"engraving"]}, pics)
    assert placed[0].split("\n\n")[2] == "⟦fig 0⟧", placed

    # what is left of a label strip outside the box: caps lines over the caption go, the running head stays
    paras = ["OÍDO Y CONOCIMIENTO", "Esto explica un proceso cultural extraordinario, una singladura de indecible riqueza.",
             "AVDITYS", "TRYXAPERAVDIT V", "3. Georg Pencz, Los cinco sentidos («El oído») (h. 1545)",
             "Lo mismo que el silencio, la música es un fragmento de nuestro origen."]
    assert pdf2epub._drop_pic_labels(paras) == [paras[0], paras[1]] + paras[4:], pdf2epub._drop_pic_labels(paras)
    head_then_caption = ["I. EL SONIDO DEL ORIGEN", "8. Athanasius Kircher, Musurgia universalis (1650).", "texto"]
    assert pdf2epub._drop_pic_labels(head_then_caption) == head_then_caption

    body = ("Así, el vocabulario estaba estrechamente hermanado con el valor sonoro de cada palabra. Pero "
            "mientras el lenguaje era el encargado de fijar el concepto, fueron la evocación y la trascendencia.")
    page = [body, "2 Aurora IV, 250.", "3 El origen musical de los animales-símbolos, Barcelona, 1958.", "14"]
    b, notes = pdf2epub._page_notes(page, 1)
    assert notes == ["2 Aurora IV, 250.", "3 El origen musical de los animales-símbolos, Barcelona, 1958."], notes
    assert b == [body, "14"], b
    assert pdf2epub._page_notes(page, 0) == (page, [])  # no note yet in the book: no proof these are notes
    assert pdf2epub._page_notes(page, 7) == (page, [])  # numbers that do not carry on from note 7
    recipe = [body, "1 cup of flour, sifted twice", "2 eggs, beaten", "3 spoons of sugar"]
    assert pdf2epub._page_notes(recipe, 0) == (recipe, [])

    # in a chapter: the plate's lettering opens no chapter, notes numbered on go to Notes
    pages = [
        "I\n\nEL SONIDO DEL ORIGEN",
        "OÍDO Y CONOCIMIENTO\n\n" + body + "¹ " + body + "\n\n¹ La música XIV, 44.\n\n13",
        "I. EL SONIDO DEL ORIGEN\n\n" + body + "\n\nOSSICVLA ORGANI AVDITVS DIVERSORVM ANIMALIVM\n\nHOMINIS\n\n"
        "8. Athanasius Kircher, Musurgia universalis (1650).\n\n" + body + "\n\n2 Aurora IV, 250.\n\n14",
    ]
    chapters = pdf2epub.ocr_chapters(pages, {2: [b"fig"]})
    heads = [t for ch in chapters for k, t in ch if k in ("h1", "h2", "part")]
    assert not any("OSSICVLA" in h or "HOMINIS" in h for h in heads), heads
    rows = [(k, t) for ch in chapters for k, t in ch]
    assert ("fn", "2 Aurora IV, 250.") in rows, rows
    assert not any(k == "p" and ("HOMINIS" in t or t.startswith("2 Aurora")) for k, t in rows), rows
    print("ok test_scan_pic_text_1216")


if __name__ == "__main__":
    main()
