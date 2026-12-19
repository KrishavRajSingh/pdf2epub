"""davehasl19 12-20 (Futures Unlimited, browned 1969 paperback, key run): faint printed lines fell under the gap
finder's ink cut, so the step across them read as a scene gap: 4-6 false gaps a page, each a Tesseract call, and the
244-page run took over an hour. A faint line between two dark ones is not a gap; a blank one still is.
Run: python3 test_faint_gaps_1220.py
"""
import os, tempfile, io, shutil

os.environ["LOG_DIR"] = tempfile.mkdtemp()
from PIL import Image, ImageDraw, ImageFont
import app

if not shutil.which("tesseract"):
    print("(no tesseract here: skipped)")
    raise SystemExit
try:
    font = ImageFont.truetype("DejaVuSerif.ttf", 34)
except OSError:
    font = ImageFont.load_default(size=34)
WORDS = "the ship sailed on through the night while the crew slept below deck"


def page(faint: int | None) -> bytes:
    """12 lines on browned paper; line 5 printed faint (or left out for a real gap)."""
    im = Image.new("L", (1400, 2000), 170)
    d = ImageDraw.Draw(im)
    y = 150
    for n in range(12):
        if n == 5:
            if faint is not None:
                d.text((140, y), "Faint words " + WORDS, fill=faint, font=font)
        else:
            d.text((140, y), f"Line {n} " + WORDS, fill=20, font=font)
        y += 60
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return buf.getvalue()


assert app._page_gaps(page(120)) == [], app._page_gaps(page(120))  # faint line: no gap, no Tesseract call
blank = app._page_gaps(page(None))
assert len(blank) == 1 and blank[0].startswith("Line 6"), blank  # blank paper: still a gap
print("ok — a faint printed line is not a scene gap; a blank one still is")
