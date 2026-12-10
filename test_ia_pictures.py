"""Internet Archive scans: an illustration laid over the page scan as its own image is a picture.

Run: python3 test_ia_pictures.py
"""
import io, os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
from PIL import Image, ImageDraw
import app as pdf2epub


def png(w, h, art):
    im = Image.new("RGB", (w, h), (236, 230, 214))
    if art:  # a woodcut: dense dark strokes
        d = ImageDraw.Draw(im)
        for k in range(0, w, 6):
            d.line([(k, 0), (w - k, h)], fill=(20, 20, 20), width=3)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def main():
    doc = pymupdf.open()
    p = doc.new_page(width=400, height=660)
    p.insert_image(p.rect, stream=png(400, 660, False))  # the page scan
    p.insert_image(pymupdf.Rect(110, 20, 285, 305), stream=png(175, 285, True))  # the woodcut
    p.insert_text((60, 400), "I picked up the book and regarded it with interest.", fontsize=9)
    q = doc.new_page(width=400, height=660)
    q.insert_image(q.rect, stream=png(400, 660, False))
    q.insert_image(pymupdf.Rect(40, 316, 380, 331), stream=png(340, 15, True))  # a thin strip: not a picture
    q.insert_text((60, 400), "The strip above is a scrap of print, not an illustration.", fontsize=9)
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    pics = pdf2epub.layer_pics(doc)
    assert 0 in pics and len(pics[0]) == 1, pics
    x0, y0, x1, y1 = pics[0][0]
    assert abs(x0 - 110 / 400) < 0.02 and abs(y1 - 305 / 660) < 0.02, pics[0]
    assert 1 not in pics, pics
    print("ok test_ia_pictures")


if __name__ == "__main__":
    main()
