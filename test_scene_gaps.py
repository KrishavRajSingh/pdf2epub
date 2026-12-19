"""Mike 12-19 (Manila Galleon p329, AI-read scan): "scene breaks / intentional spaces between paragraphs are not
picked up ... it can be confusing for a scene to change with no visual indication". The AI model could not judge the
spacing (1 run in 2, and once a gap that is not there), so the page picture is measured: a gap of 1.4x the line pitch
or more becomes a blank line before the paragraph it opens. Printed stars stay "* * *". Run: python3 test_scene_gaps.py
"""
import os, tempfile, zipfile, io, shutil

os.environ["LOG_DIR"] = tempfile.mkdtemp()
from PIL import Image, ImageDraw, ImageFont
import app

LINES = ["Mr. Henry Ettrick, our Chief Surgeon, is again dispensing pills",
         "and drops to those who will take them, though to my mind they",
         "cause no lasting benefit to any man aboard the ship.",
         None,
         "Later the same day Vesey wiped a drop of sweat from his nose,",
         "then dipped into a leaden ink bottle and wrote a long letter.",
         "That night he was struck by an idea and went in search of Waxter.",
         "Do you think you could find some dried peas, he asked him.",
         "Why? Are you drunk, or have you gone out of your head?",
         None, None,
         "Only a few days after the scurvy had made its reappearance a",
         "serious crack opened in the foremast and the carpenters came.",
         "Anson at once dispatched to the consort his whole gang of men.",
         None,
         "[329]"]


def page() -> bytes:
    im = Image.new("L", (1400, 2000), 235)
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("DejaVuSerif.ttf", 34)
    except OSError:
        font = ImageFont.load_default(size=34)
    y = 150
    for ln in LINES:
        if ln:
            d.text((140 if ln != "[329]" else 650, y), ln, fill=20, font=font)
        y += 60
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return buf.getvalue()


AI = ("Mr. Henry Ettrick, our Chief Surgeon, is again dispensing pills and drops to those who will take them, though "
      "to my mind they cause no lasting benefit to any man aboard the ship.\n\n"
      "Later the same day Vesey wiped a drop of sweat from his nose, then dipped into a leaden ink bottle and wrote a "
      "long letter.\n\nThat night he was struck by an idea and went in search of Waxter.\n\n"
      "Do you think you could find some dried peas, he asked him.\n\nWhy? Are you drunk, or have you gone out of your head?"
      "\n\nOnly a few days after the scurvy had made its reappearance a serious crack opened in the foremast and the "
      "carpenters came.\n\nAnson at once dispatched to the consort his whole gang of men.\n\n[329]")

if shutil.which("tesseract"):
    firsts = app._page_gaps(page())
    assert len(firsts) == 2 and firsts[0].startswith("Later") and firsts[1].startswith("Only"), firsts
else:
    firsts = ["Later the same day Vesey wiped", "Only a few days after the scurvy"]
    print("(no tesseract here: gap reading not checked, only the marking)")
marked = app._mark_gaps(AI, firsts + ["serious crack opened in the foremast"])  # a mid-paragraph line: no match
assert marked.count(app.GAP_LINE) == 2, marked
ch = app.ocr_chapters([app._sharp_norm(marked)], {}, [], [])
kinds = [k for c in ch for k, _ in c]
assert kinds.count("brk") == 2, kinds
data = app.build_epub(ch, "T", "A", "en", None)
x = "".join(zipfile.ZipFile(io.BytesIO(data)).read(n).decode() for n in zipfile.ZipFile(io.BytesIO(data)).namelist()
            if n.endswith(".xhtml"))
assert x.count('class="brk"') == 2 and ">\xa0</p>" in x and "[[gap]]" not in x and "\ue015" not in x

# printed stars: "* * *", once; never at a chapter's start
ch = app.ocr_chapters([app._sharp_norm("* * *\n\nOne two three four five six seven eight nine ten eleven.\n\n* * *\n\n"
                                       "Twelve thirteen fourteen fifteen sixteen seventeen.")], {}, [], [])
kinds = [k for c in ch for k, _ in c]
assert kinds == ["p", "brk", "p"], kinds
data = app.build_epub(ch, "T", "A", "en", None)
x = "".join(zipfile.ZipFile(io.BytesIO(data)).read(n).decode() for n in zipfile.ZipFile(io.BytesIO(data)).namelist()
            if n.endswith(".xhtml"))
assert ">* * *</p>" in x
print("ok — a scan page's wider gaps and printed stars come through as breaks")
