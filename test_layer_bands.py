"""Scans stored as image bands: a band of text is no picture; a band with an engraving keeps only the engraving.

Esteban 12-16 (El mundo en el oído, 576-p scan): 110 'pictures', half of them text bands.
Run: python3 test_layer_bands.py
"""
import io, os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
from PIL import Image, ImageDraw
import app as pdf2epub

LINE = "dando a entender la rapidez y sensibilidad de este sentido y de igual manera"


def png(w, h, art=None):
    im = Image.new("RGB", (w, h), (236, 230, 214))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 8, h], fill=(40, 40, 40))  # the dark spine shadow down the band's edge
    if art:  # an engraving: dense dark strokes in its own box
        x0, y0, x1, y1 = art
        for k in range(x0, x1, 6):
            d.line([(k, y0), (x1 - (k - x0), y1)], fill=(20, 20, 20), width=3)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def main():
    doc = pymupdf.open()
    p = doc.new_page(width=400, height=660)
    p.insert_image(p.rect, stream=png(400, 660))  # the page's paper
    # band 1 (top half): header, engraving on the right, caption on the left
    p.insert_image(pymupdf.Rect(0, 0, 400, 330), stream=png(400, 330, art=(150, 50, 380, 320)))
    p.insert_text((130, 30), "OIDO Y CONOCIMIENTO", fontsize=9)
    for k, t in enumerate(["1. Cesare Ripa,", "Iconologia,", "Sabiduria humana", "(1613)."]):
        p.insert_text((40, 250 + 12 * k), t, fontsize=8)
    # band 2 (bottom half): body text only
    p.insert_image(pymupdf.Rect(0, 330, 400, 660), stream=png(400, 330))
    for y in range(350, 640, 14):
        p.insert_text((40, y), LINE, fontsize=8)
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    pics = pdf2epub.layer_pics(doc)
    assert 0 in pics and len(pics[0]) == 1, pics  # the text band is gone
    x0, y0, x1, y1 = pics[0][0]
    assert x0 >= 0.3 and y0 >= 30 / 660 and y1 <= 0.52, pics[0]  # no caption, no header, no body text
    assert (x1 - x0) * (y1 - y0) >= 0.5 * (230 / 400) * (270 / 660), pics[0]  # the engraving itself is kept
    print("ok test_layer_bands")


if __name__ == "__main__":
    main()
