"""Regression suite: one sample PDF per kind of file people upload, run through the same
pipeline the site uses, checked two ways:

  1. Rules written by hand (path, phrases that must or must not appear, pictures kept).
     These say what correct means and never change by accident.
  2. A snapshot in tests/golden.json (chapter count, headings, paragraphs, pictures, words).
     Any drift fails, so a fix for one kind of file can't quietly change another.

Run:      python3 test_regression.py
Accept:   python3 test_regression.py --update   (after a change you meant; review the diff)
Add a kind: write a make_* function, add it to CASES with its rules, run --update.
"""
from concurrent.futures import ProcessPoolExecutor
import json, sys
from pathlib import Path

import pymupdf
from app import cover_title_author, _ocr_layer, _text_blocks, _structure, ocr_doc, ocr_chapters, _scan_figures, ocr_ok, ocr_lang, pdf_toc, doc_lang

import app


def fake_read(img):  # inline word pictures (Greek in an English book) without an AI call
    return "λόγος"


app._read_word_pic = fake_read
GOLDEN = Path(__file__).parent / "tests" / "golden.json"
PROSE = ("It was a bright cold day in April, and the clocks were striking thirteen. "
         "Winston Smith slipped quickly through the glass doors of Victory Mansions. ")


def _page_png(text, color=False, dpi=150):
    p = pymupdf.open().new_page()
    if color:  # comic panel: coloured shapes plus a speech bubble
        p.draw_rect(pymupdf.Rect(40, 40, 555, 400), fill=(0.9, 0.5, 0.2))
        p.draw_circle((300, 600), 150, fill=(0.2, 0.4, 0.8))
        p.draw_oval(pymupdf.Rect(80, 420, 330, 520), fill=(1, 1, 1), color=(0, 0, 0))
        p.insert_textbox(pymupdf.Rect(95, 440, 320, 510), text, fontsize=14)
    else:
        p.insert_textbox(pymupdf.Rect(72, 72, 520, 760), text, fontsize=12)
    return p.get_pixmap(dpi=dpi).tobytes("png")


def _doc():
    return pymupdf.open()


def make_novel():
    """Born-digital book: chapter titles, running header, page numbers."""
    d = _doc()
    for ch in (1, 2):
        for k in range(3):
            pg = d.new_page()
            pg.insert_text((200, 40), "NINETEEN EIGHTY-FOUR", fontsize=8)
            pg.insert_text((290, 810), str((ch - 1) * 3 + k + 1), fontsize=8)
            y = 80
            if k == 0:
                pg.insert_text((72, 110), f"Chapter {ch}", fontsize=22)
                y = 140
            pg.insert_textbox(pymupdf.Rect(72, y, 520, 780), PROSE * 6, fontsize=11)
    return d


def make_title_page():
    """11-24 store check: no /Title or /Author in the PDF, both printed big on page 1 (Little Brother came out
    as "littlebro" with no author, and stores read those fields)."""
    d = _doc()
    pg = d.new_page()
    pg.insert_text((120, 300), "The Quiet Harbor", fontsize=30)
    pg.insert_text((200, 360), "Jane Ellison", fontsize=16)
    for k in range(2):
        pg = d.new_page()
        pg.insert_textbox(pymupdf.Rect(72, 80, 520, 780), PROSE * 6, fontsize=11)
    return d


def make_ia_layer():
    """Internet Archive style: page image plus an invisible OCR text layer."""
    d, png = _doc(), _page_png(PROSE * 6)
    for _ in range(3):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), PROSE * 6, fontsize=12, render_mode=3)
    return d


def make_ia_under_image():
    """ABBYY "text under the page image": the OCR text is drawn in a plain visible font, then the
    scan is painted over it, so a reader sees the picture and the text path got junk like
    "T H E CO R PSE" and 75 running-head chapters (Tales of Terror, 11-24). It is an OCR layer."""
    d, png = _doc(), _page_png(PROSE * 6)
    for _ in range(3):
        pg = d.new_page()
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), PROSE * 6, fontsize=12)
        pg.insert_image(pg.rect, stream=png)
    return d


def make_page_background():
    """Born-digital page on a full-page picture (paper texture) with the text drawn on top: not a layer."""
    d, png = _doc(), _page_png("")
    for _ in range(3):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), PROSE * 6, fontsize=12)
    return d


def make_ia_photos_heads():
    """reddit 11-18 (Spiritual-Willow2778): Internet Archive scans of a photo book and a memoir.
    Photos printed in the page image were all dropped (the page is one big image); running heads
    alternate book title / chapter title, so neither was on half the pages and both came out as
    headings on every page; the chapter title in a display face OCRed to junk."""
    d = _doc()
    for k in range(8):
        src = pymupdf.open().new_page()
        src.insert_text((230, 40), "SLOW WATERS" if k % 2 else "THE RIVER BOOK", fontsize=10)
        top = 90
        if k == 0:
            src.insert_text((200, 120), "SLOW WATERS", fontsize=22)
            top = 160
        if k in (2, 5):  # a photo between paragraphs
            src.draw_rect(pymupdf.Rect(150, 300, 450, 520), fill=(0.55, 0.35, 0.25))
            src.draw_circle((300, 410), 70, fill=(0.15, 0.3, 0.5))
            src.insert_textbox(pymupdf.Rect(72, top, 520, 290), PROSE * 3, fontsize=12)
            src.insert_textbox(pymupdf.Rect(72, 540, 520, 760), PROSE * 3, fontsize=12)
        else:
            src.insert_textbox(pymupdf.Rect(72, top, 520, 760), PROSE * 9, fontsize=12)
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=src.get_pixmap(dpi=150).tobytes("png"))
        pg.insert_text((230, 40), "SLOW WATERS" if k % 2 else "THE RIVER BOOK", fontsize=10, render_mode=3)
        if k == 0:
            pg.insert_text((200, 120), "SL0W VVATFRS", fontsize=22, render_mode=3)
        if k in (2, 5):
            pg.insert_textbox(pymupdf.Rect(72, top, 520, 290), PROSE * 3, fontsize=12, render_mode=3)
            pg.insert_textbox(pymupdf.Rect(72, 540, 520, 760), PROSE * 3, fontsize=12, render_mode=3)
            pg.insert_text((200, 400), "~ gf ,.\\ ;", fontsize=9, render_mode=3)  # OCR read the photo
        else:
            pg.insert_textbox(pymupdf.Rect(72, top, 520, 760), PROSE * 9, fontsize=12, render_mode=3)
    return d


def make_ia_two_layer():
    """reddit 11-18 (Spiritual-Willow2778, Ageless Spine): Internet Archive pages are a low-res
    picture layer (paper, photos, drawings) under a masked layer holding only the letters. Thin
    light anatomy drawings and people cut out on white have little dark ink; found on the picture
    layer they are kept, and the letters on top never pass for a picture."""
    d = _doc()
    for k in range(4):
        bg = pymupdf.open().new_page()
        bg.draw_rect(bg.rect, fill=(0.93, 0.92, 0.9), color=None)
        if k in (1, 2):  # a thin light-red line drawing between paragraphs
            for j in range(12):
                bg.draw_line((250 + j * 8, 320), (300 + (j % 3) * 20, 560), color=(0.85, 0.55, 0.5), width=1.2)
            bg.draw_circle((300, 300), 22, color=(0.85, 0.55, 0.5), width=1.2)
        fg = pymupdf.open().new_page()
        fg.insert_textbox(pymupdf.Rect(72, 72, 520, 260), PROSE * 3, fontsize=12)
        fg.insert_textbox(pymupdf.Rect(72, 600, 520, 780), PROSE * 2, fontsize=12)
        ink = fg.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY)
        alpha = pymupdf.Pixmap(pymupdf.csGRAY, ink.irect, False)
        alpha.set_rect(alpha.irect, (0,))
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=bg.get_pixmap(dpi=50).tobytes("jpg"))
        black = pymupdf.Pixmap(pymupdf.csGRAY, ink.irect, False)
        black.set_rect(black.irect, (0,))
        mask = pymupdf.Pixmap(ink.tobytes("png"))
        mask.invert_irect()
        pg.insert_image(pg.rect, stream=black.tobytes("png"), mask=mask.tobytes("png"))
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 260), PROSE * 3, fontsize=12, render_mode=3)
        pg.insert_textbox(pymupdf.Rect(72, 600, 520, 780), PROSE * 2, fontsize=12, render_mode=3)
    return d


def make_ia_memoir():
    """Internet Archive scan like Marcela's Divine Challenge (11-14): chapter lines in body type
    ("Chapter | - Childhood", OCR read the 1 as |), Bible verses set big, and a handwritten
    letter whose OCR is junk. Came out as 207 chapters, one per verse or letter line."""
    d, png = _doc(), _page_png(PROSE * 6)
    junk = "Gue Sf hewW muck gar Lthw aad anch ttm vaihd Yete Pande fhe COitsee aclecn tft Arsene " * 4
    verses = ["27What I tell you in darkness, that speak ye in light.",
              "31Fear ye not therefore, ye are of more value than many sparrows.",
              "32Whosoever therefore shall confess me before men, him will I confess also."]
    heads = {2: "Chapter | - Childhood", 12: "Chapter 2 - The Convent", 22: "Chapter 3 - The Trial"}
    for i in range(32):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        if i == 1:
            for j, v in enumerate(verses):
                pg.insert_textbox(pymupdf.Rect(72, 72 + j * 90, 520, 160 + j * 90), v, fontsize=17, render_mode=3)
            pg.insert_textbox(pymupdf.Rect(72, 360, 520, 760), PROSE * 3, fontsize=11, render_mode=3)
            continue
        if i == 27:
            pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), junk, fontsize=11, render_mode=3)
            continue
        top = 72
        if i in heads:
            pg.insert_textbox(pymupdf.Rect(72, 72, 520, 100), heads[i], fontsize=11, render_mode=3)
            top = 120
        pg.insert_textbox(pymupdf.Rect(72, top, 520, 760), PROSE * 5, fontsize=11, render_mode=3)
    return d


def make_ia_word_lines():
    """Internet Archive scan whose OCR layer (LuraDocument, reddit 11-18 novel) stores a justified
    line as one "line" per word and guesses a size per word (4-11pt). Each word was a line and
    any line with one big word a heading: 954 chapters. Chapter titles are one word in capitals
    under a bare number, so they appear once and failed the recurring-words junk check."""
    import random
    rnd = random.Random(7)
    d, png = _doc(), _page_png(PROSE * 6)
    words = (PROSE * 30).split()
    heads = {0: "JACKKNIFED", 10: "APPLEJACK", 20: "CRACKERJACK"}
    k = 0
    for i in range(30):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        y = 80
        if i in heads:
            pg.insert_text((290, y), str(len([h for h in heads if h <= i])), fontsize=9, render_mode=3)
            pg.insert_text((200, y + 30), heads[i], fontsize=12, render_mode=3)
            y += 70
        for line in range(40):
            x = 90 if line % 8 == 0 else 72  # paragraph first lines indented
            while x < 480:
                w = words[k % len(words)]
                k += 1
                size = rnd.uniform(9.5, 11.5) if line % 8 == 0 else rnd.uniform(5.5, 8.5)
                pg.insert_text((x, y), w, fontsize=size, render_mode=3)
                x += len(w) * 5 + 14
            y += 16
    return d


def make_ia_anthology():
    """Anthology scan with an OCR layer (reddit 11-19, 552 pages, 30 stories in 5 chapters).
    Introduction / Preface / Prologue counted as "Chapter N" lines, so the scan split on those
    only and story titles never started a chapter. The running head's page number OCRs as junk
    ("go The Long Road", "4612 The Long Road") so it never repeats; set big it became a heading. A title
    ends in an OCR "!" or starts with an ornament read as "¥ "."""
    d, png = _doc(), _page_png(PROSE * 6)
    lines = [PROSE[i:i + 60] for i in range(0, len(PROSE) - 60, 60)] * 4
    heads = {0: "INTRODUCTION", 1: "PREFACE", 2: "PROLOGUE", 3: "THE TRUMPET SOUNDS",
             7: "A SPOILED PRIEST!", 11: "¥ BLACK ROCK"}
    nums = ["go", "4612", "1p", "Za", "58", "60"]
    for i in range(15):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        pg.insert_text((200, 22), f"{nums[i % len(nums)]} The Long Road Home",
                       fontsize=12 if i % 3 == 0 else 9.8, render_mode=3)
        y = 90
        if i in heads:
            pg.insert_text((180, y), heads[i], fontsize=14, render_mode=3)
            y += 50
        for k, ln in enumerate(lines[:36]):
            pg.insert_text((72, y), ln, fontsize=10, render_mode=3)
            y += 18 if k % 6 != 5 else 26
    return d


def make_scan(prose=PROSE * 14):
    """Plain scan, no text at all. Full pages of prose, as in a real book."""
    d, png = _doc(), _page_png(prose)
    for _ in range(3):
        pg = d.new_page(); pg.insert_image(pg.rect, stream=png)
    return d


def make_scan_quotes():
    """Scan with dialogue: a word starting with a straight quote made the TSV parser swallow
    the following rows, so OCR coordinates ("5 1 2 1 5 4 402 452 90 61 95.07") filled the book (11-10)."""
    return make_scan(('He looked up. "Stop there, he said, and do not move. ' + PROSE) * 8)


def make_scan_stamped():
    """Scan with a 'Downloaded from' footer: used to come out empty (11-05)."""
    d = make_scan()
    for pg in d:
        pg.insert_text((250, 820), "Downloaded from somelibrary.org", fontsize=7)
    return d


def make_form_scan():
    """Scanned form with one filled field: reddit report 11-05."""
    d, png = _doc(), _page_png("Membership Application Form\n\nPlease fill in all fields below. "
                               "Return the form to the club secretary.\n\nFull name:\n\nAddress:")
    pg = d.new_page(); pg.insert_image(pg.rect, stream=png)
    w = pymupdf.Widget()
    w.field_type, w.field_name = pymupdf.PDF_WIDGET_TYPE_TEXT, "name"
    w.rect, w.field_value = pymupdf.Rect(170, 150, 500, 170), "Jane Doe"
    pg.add_widget(w)
    return d


def make_scan_short_page():
    """Scan whose last page is a short chapter end (a few lines)."""
    d = make_scan()
    pg = d.new_page(); pg.insert_image(pg.rect, stream=_page_png("The end of the short last page. " * 4))
    return d


def make_form_text():
    """Born-digital fillable form."""
    d = _doc(); pg = d.new_page()
    pg.insert_text((72, 60), "Membership Application Form", fontsize=18)
    pg.insert_textbox(pymupdf.Rect(72, 80, 520, 120), "Please fill in all fields below. Return the "
                      "form to the club secretary before the end of the month.", fontsize=10)
    for i, lab in enumerate(["Full name", "Address", "Phone"]):
        pg.insert_text((72, 164 + i * 40), lab + ":", fontsize=11)
        w = pymupdf.Widget()
        w.field_type, w.field_name = pymupdf.PDF_WIDGET_TYPE_TEXT, f"f{i}"
        w.rect, w.field_value = pymupdf.Rect(170, 150 + i * 40, 500, 170 + i * 40), ("Jane Doe" if i == 0 else "")
        pg.add_widget(w)
    return d


def make_comic():
    """Comic: full-page colour art, a speech bubble in the art, a real page number."""
    d = _doc()
    for k in range(4):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=_page_png(f"Look out, Captain! Page {k + 1}!", color=True))
        pg.insert_text((290, 830), str(k + 1), fontsize=8)
    return d


def make_photo_book():
    """Photo book: full-bleed photos with a one-line caption each."""
    d = _doc()
    for k in range(4):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=_page_png("", color=True))
        pg.insert_text((72, 820), f"Plate {k + 1}. The harbour at dawn, 1931.", fontsize=9)
    return d


def make_text_with_plates():
    """Born-digital book with two full-page scanned plates in it."""
    d, png = _doc(), _page_png("", color=True)
    for k in range(6):
        pg = d.new_page()
        if k in (2, 4):
            pg.insert_image(pg.rect, stream=png)
        else:
            pg.insert_textbox(pymupdf.Rect(72, 72, 520, 780), PROSE * 6, fontsize=11)
    return d


# Telugu prose written for this test (not from any book). Needs tesseract's "tel" and "osd"
# data locally (the Railway image installs tesseract-ocr-tel) and macOS's Telugu MN font.
TEL = ("ఒక చిన్న గ్రామంలో ఒక రైతు ఉండేవాడు. అతను ప్రతి రోజు ఉదయాన్నే పొలానికి వెళ్ళేవాడు. "
       "సాయంత్రం ఇంటికి వచ్చి పిల్లలకు కథలు చెప్పేవాడు. ")
TEL_FONTS = "/System/Library/Fonts/Supplemental"


def make_legacy_font():
    """Indian-language book in an old non-Unicode font (reddit 11-10, two Telugu novels): the
    page shows Telugu, but the text layer extracts as font codes like "ã¨∂~°º^Õ=~°"."""
    css = '@font-face {font-family: tel; src: url("Telugu MN.ttc");} body {font-family: tel; font-size: 14px;}'
    d = _doc()
    for k in range(4):
        # running header "title + page number" on every page, and a dingbat scene break line
        page = pymupdf.open()
        hp = page.new_page()
        hp.insert_htmlbox(pymupdf.Rect(250, 30, 450, 60), f"<p>మాయ {k + 7}</p>", css=css, archive=pymupdf.Archive(TEL_FONTS))
        hp.insert_htmlbox(pymupdf.Rect(72, 110, 520, 700), "<p>" + TEL * 4 + "</p>", css=css, archive=pymupdf.Archive(TEL_FONTS))
        hp.insert_htmlbox(pymupdf.Rect(200, 710, 450, 740), "<p>ర ర ర ర ర</p>", css=css, archive=pymupdf.Archive(TEL_FONTS))
        png = hp.get_pixmap(dpi=150).tobytes("png")
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), "ã¨ÕåÑÏ «û~°O... U„Ñ≤ÖÒ Jã≤ÃÕ =~°Í Åˆ " * 20,
                          fontsize=11, render_mode=3)
    return d


def make_scan_running_head():
    """Scan with a running header and page number on every page (11-10): OCR kept them as
    paragraphs. The PDF's own bookmarks give the chapters."""
    d = _doc()
    for k in range(4):
        src = pymupdf.open().new_page()
        src.insert_text((230, 50), f"THE LONG ROAD    {k + 12}", fontsize=10)
        src.insert_textbox(pymupdf.Rect(72, 90, 520, 760), PROSE * 12, fontsize=12)
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=src.get_pixmap(dpi=150).tobytes("png"))
    d.set_toc([[1, "Part One", 1], [1, "Part Two", 3]])
    return d


HIN = "एक छोटे गाँव में एक किसान रहता था। वह हर सुबह अपने खेत पर जाता था। शाम को वह बच्चों को कहानियाँ सुनाता था। "
PT = ("Ele não está em casa hoje. A canção da manhã começou cedo e a ação continuou. "
      "Você já viu o coração da cidade? Ela disse que não, mas que isso era muito bonito. ")
ES = ("El niño no está en casa. La canción de la mañana empezó temprano y ella dijo que sí, "
      "pero los días eran muy largos y el camino del pueblo estaba lleno de flores. ")


def make_hindi_old_font():
    """Hindi in an old Kruti Dev style font: the text layer is plain ASCII ("dk;Z dj jgs gSa"),
    so only the font name gives it away (11-10)."""
    css = ('@font-face {font-family: dev; src: url("Devanagari Sangam MN.ttc");} '
           'body {font-family: dev; font-size: 15px;}')
    d = _doc()
    for _ in range(3):
        src = pymupdf.open().new_page()
        src.insert_htmlbox(pymupdf.Rect(72, 72, 520, 760), "<p>" + HIN * 11 + "</p>", css=css,
                           archive=pymupdf.Archive(TEL_FONTS))
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=src.get_pixmap(dpi=150).tobytes("png"))
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), "dk;Z dj jgs gSa vkSj ;g ,d NksVk xk¡o gS " * 20,
                          fontsize=11, render_mode=3)
    for pg in d:
        for f in pg.get_fonts():
            d.xref_set_key(f[0], "BaseFont", "/KrutiDev010")
    return d


TAM = "ஒரு சிறிய கிராமத்தில் ஒரு விவசாயி வாழ்ந்து வந்தான். அவன் தினமும் காலையில் வயலுக்குச் சென்றான். "


def make_tamil_old_font():
    """Tamil in an old TSCII font: the text layer is Latin-1 junk ("ÜÈ¢ð¼¡÷"), only the font name
    (TSC_Avarangal) gives it away. Project Madurai books are made this way (12-21, r/xteinkHax)."""
    css = ('@font-face {font-family: tam; src: url("Tamil Sangam MN.ttc");} '
           'body {font-family: tam; font-size: 15px;}')
    d = _doc()
    for _ in range(3):
        src = pymupdf.open().new_page()
        src.insert_htmlbox(pymupdf.Rect(72, 72, 520, 760), "<p>" + TAM * 9 + "</p>", css=css,
                           archive=pymupdf.Archive(TEL_FONTS))
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=src.get_pixmap(dpi=150).tobytes("png"))
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), "ÜÈ¢ð¼¡÷ ¦¸¡ñ¼ ¿¢¨Ã ¦¾¡ðÎ þÁ¢Øõ " * 20,
                          fontsize=11, render_mode=3)
    for pg in d:
        for f in pg.get_fonts():
            d.xref_set_key(f[0], "BaseFont", "/TSC_Avarangal")
    return d


def make_portuguese_scan():
    """Portuguese scan: read with the English model it lost every ã and ç (11-10)."""
    d, png = _doc(), _page_png(PT * 13)
    for _ in range(3):
        d.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), stream=png)
    return d


def make_spanish_text():
    d = _doc()
    for _ in range(3):
        d.new_page().insert_textbox(pymupdf.Rect(72, 72, 520, 780), ES * 8, fontsize=11)
    return d


def _tel_png(text, size=14):
    css = '@font-face {font-family: tel; src: url("Telugu MN.ttc");} body {font-family: tel; font-size: %dpx;}' % size
    src = pymupdf.open().new_page()
    src.insert_htmlbox(pymupdf.Rect(72, 72, 520, 760), "<p>" + text + "</p>", css=css, archive=pymupdf.Archive(TEL_FONTS))
    return src.get_pixmap(dpi=150).tobytes("png")


def make_scan_margins():
    """Scan pasted into Word: page image with margins covers ~75% of the page, so it was taken
    for a text PDF with no text and came out empty (11-10 library sample)."""
    d, png = _doc(), _page_png(PROSE * 14)
    for _ in range(3):
        pg = d.new_page(width=612, height=792)
        pg.insert_image(pymupdf.Rect(48, 36, 564, 748), stream=png)
        pg.insert_text((300, 780), " ", fontsize=8)
    return d


def make_ascii_old_font():
    """Telugu in an old font mapped onto ASCII and Latin-1 letters, under a generic font name
    ("F1"): came out as a "Spanish" text book of junk (TL-TTHemalatha, 11-10)."""
    d, png = _doc(), _tel_png(TEL * 5)
    for _ in range(3):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), "NSRV Ligi xqsLi NRPLi ÌÁÕÁ LiÂÁ Fnmsi LRiLigS zmsÖÁy "
                          * 25, fontsize=11, render_mode=3)
    for pg in d:
        for f in pg.get_fonts():
            d.xref_set_key(f[0], "BaseFont", "/F1")
    return d


def make_control_code_layer():
    """English scan whose OCR layer (PDF24 Tools - OCR) extracts as ASCII control codes:
    "\x02\x05\x01˖ \x16\x01\x04\x14\x05˖". The non-ASCII junk check scored it 0.12 and the text
    path built an EPUB of junk (The Stranger, mailed 11-16)."""
    d, png = _doc(), _page_png(PROSE * 14)
    junk = "\x02\x05\x01 \x16\x01\x04\x14\x05 \x06\x06\x03\x07 \x07\x10 \x0c\x13 \x05\x01\x12 \x04\x0e "
    for _ in range(3):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        pg.insert_textbox(pymupdf.Rect(72, 72, 520, 760), junk * 40, fontsize=11, render_mode=3)
    return d


def make_broken_unicode_telugu():
    """Unicode Telugu made in Word: the page shows the right text, the text layer has vowel signs
    in the wrong order ("చేస్ానానడు"), so the text path copied broken words (11-10)."""
    broken = "".join(TEL[i + 1] + TEL[i] if i + 1 < len(TEL) and "\u0c3e" <= TEL[i + 1] <= "\u0c4d" and i % 3 == 0
                     else TEL[i] for i in range(len(TEL)))
    d, png = _doc(), _tel_png(TEL * 5)
    for _ in range(3):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        y, line = 90, (broken * 5)
        for k in range(20):
            pg.insert_text((72, y), line[k * 40:k * 40 + 40], fontfile=TEL_FONTS + "/Telugu MN.ttc", fontname="tel",
                           fontsize=11, render_mode=3)
            y += 30
    return d


def make_blank_layer_telugu():
    """Telugu in a font whose glyphs have no Unicode map (Gautami via iText, Loya Nunchi
    Sikharaniki, 11-18): the page shows Telugu, the text layer is 98% spaces with a stray
    అ, ి or త, and the text path built an EPUB of lone letters."""
    d, png = _doc(), _tel_png(TEL * 5)
    stray = ("        అ      ి     " + " " * 40 + "\n" + " " * 55 + "త  \n") * 30
    for _ in range(3):
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=png)
        pg.insert_textbox(pymupdf.Rect(30, 30, 580, 820), stray, fontfile=TEL_FONTS + "/Telugu MN.ttc",
                          fontname="tel", fontsize=8, render_mode=3)
    return d


def make_magazine_scan():
    """Magazine scan: text above a coloured illustration. The pictures were dropped and only the
    text kept (Chandamama, 11-10); Tesseract's word-free blocks are now cropped as figures."""
    d = _doc()
    for k in range(3):
        src = pymupdf.open().new_page()
        src.insert_textbox(pymupdf.Rect(60, 50, 535, 470), PROSE * 6, fontsize=11)
        src.draw_rect(pymupdf.Rect(80, 500, 515, 790), fill=(0.55, 0.8, 0.95))
        src.draw_circle((200, 640), 70, fill=(0.95, 0.6, 0.2))
        src.draw_oval(pymupdf.Rect(300, 560, 480, 760), fill=(0.3, 0.6, 0.3))
        src.draw_rect(pymupdf.Rect(120, 700, 260, 780), fill=(0.6, 0.3, 0.5))
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=src.get_pixmap(dpi=150).tobytes("png"))
    return d


def make_accented_text():
    """Portuguese prose, accents everywhere: must stay on the text path, not count as font codes."""
    d = _doc()
    for _ in range(3):
        d.new_page().insert_textbox(pymupdf.Rect(72, 72, 520, 780),
            "São João não está à espera da ação. Você já viu a canção do coração? " * 12, fontsize=11)
    return d


def make_paper():
    """Journal offprint (reddit 11-16, Springer AI & Society): offprint cover + notice pages,
    10pt body, short 10pt verse lines, 8.5pt footnotes with one carried over as "Footnote 1
    (continued)", and an 8.5pt reference list with hanging indents. The small blocks outnumber
    the body blocks, which made every verse line a heading."""
    d = _doc()
    d.new_page().insert_text((72, 200), "A Paper About Golems", fontsize=24)
    d.new_page().insert_textbox(pymupdf.Rect(72, 72, 520, 300),
        "Your article is protected by copyright. This e-offprint is for personal use only.", fontsize=11)
    for k in range(3):
        pg = d.new_page()
        if k == 0:
            pg.insert_text((72, 90), "A Paper About Golems", fontsize=16)
        if k == 1:  # a section starts before note 1 carries on, so note 1 sits in the last chapter
            pg.insert_text((72, 90), "2 The Sorcerer's Apprentice", fontsize=12)
        pg.insert_textbox(pymupdf.Rect(72, 110, 520, 300), PROSE * 4, fontsize=10)
        for j, line in enumerate(("I like to think", "of a cybernetic meadow", "where mammals and computers")):
            pg.insert_text((100, 320 + j * 14), line, fontsize=10)
        pg.insert_textbox(pymupdf.Rect(72, 370, 520, 520), PROSE * 3, fontsize=10)
        y = 560
        if k == 1:  # 11-18: label and text are separate blocks, and the prose above ends mid-sentence
            pg.insert_text((72, 535), "and the machines were explicitly touched upon, not", fontsize=10)
            pg.insert_text((72, y), "Footnote 1 (continued)", fontsize=8.5)
            pg.insert_text((72, y + 22), "and the golem story goes on here.", fontsize=8.5)
            y += 44
        for n in range(3):
            pg.insert_text((72, y), f"{k * 3 + n + 1} A note about golems and machines, number {k * 3 + n + 1}.",
                           fontsize=8.5)
            y += 16
    for _ in range(3):  # text set high on the page, like the Springer paper (starts at y=54)
        d.new_page().insert_textbox(pymupdf.Rect(72, 46, 520, 700), PROSE * 9, fontsize=10)
    pg = d.new_page()
    pg.insert_text((72, 80), "References", fontsize=12)
    y = 100
    for n in range(14):
        pg.insert_text((72, y), f"Author{chr(65 + n)} X (2019) A long title of a book about thinking", fontsize=8.5)
        pg.insert_text((90, y + 11), "machines. Some Press, Cambridge", fontsize=8.5)
        y += 24
    # 11-18: a short entry first on the next page was cut as a "running head" (y < 60, has digits)
    pg = d.new_page()
    pg.insert_text((300, 30), "AI & SOCIETY (2020) 35:1009", fontsize=8.5)
    pg.insert_text((72, 62), "Lancaster BL (1997) The golem as a transpersonal image 1(3):5", fontsize=8.5)
    pg.insert_text((72, 86), "Latour B (1987) Science in action. Harvard University Press", fontsize=8.5)
    return d


# name -> (maker, rules). path / path_in: which pipeline. has / hasnt: phrases. imgs: minimum
# pictures kept. known: problems we know about and accept for now (error prefixes); they print
# as KNOWN instead of failing. When one goes away, the run says so: drop it from known.
# Local runs have no calibre (it is only in the Railway image), so "calibre" means the site
# would serve an image-only EPUB from it.
def make_math_paper():
    """Preprint with display equations (11-19 lead, two papers "did not convert well"): equations
    in a math font with a number at the right margin, a footer whose page number changes, and a
    page with two figures and prose between them (a 1999 journal paper lost 4 of its 6 figures)."""
    d = _doc()
    pic = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 80), 0)
    pic.set_rect(pic.irect, (40, 90, 160))
    for k in range(3):
        pg = d.new_page()
        if k == 2:
            pg.insert_image(pymupdf.Rect(100, 60, 500, 200), pixmap=pic)
            pg.insert_textbox(pymupdf.Rect(72, 215, 520, 400), PROSE * 3, fontsize=10)
            pg.insert_image(pymupdf.Rect(100, 420, 500, 560), pixmap=pic)
            pg.insert_textbox(pymupdf.Rect(72, 580, 520, 780), PROSE * 2 + "and the paper ends", fontsize=10)
        else:
            pg.insert_textbox(pymupdf.Rect(72, 72, 520, 260), PROSE * 4, fontsize=10)
            pg.insert_text((180, 290), "a = b + g", fontname="symb", fontsize=12)
            pg.insert_text((490, 290), f"({k + 1})", fontsize=10)
            pg.insert_textbox(pymupdf.Rect(72, 320, 520, 790), PROSE * 9 + "and so the sentence runs on to", fontsize=10)
        pg.insert_text((72, 815), f"Smith and Jones: Preprint submitted to Elsevier Page {k + 1} of 3", fontsize=8)
    return d


def make_ebook_site():
    """11-22 QA (1984/Moby-Dick from an ebook site): small page, footer with the page number on every
    other page only, drop cap at each chapter, paragraphs running across page ends."""
    d = _doc()
    for ch in (1, 2):
        for k in range(4):
            pg = d.new_page(width=322, height=484)
            n = (ch - 1) * 4 + k + 1
            if n % 2 == 0:
                pg.insert_text((31, 418), f"{n} Free eBooks at Example eBook.com", fontsize=7)
            y = 50
            if k == 0:
                pg.insert_text((31, 66), f"Chapter {ch}", fontsize=20)
                pg.insert_text((30, 132), "I", fontsize=28)
                pg.insert_textbox(pymupdf.Rect(44, 110, 290, 160), "t was a bright cold day in April, and the",
                                  fontsize=10)
                y = 170
            body = ("Winston kept his back turned to the telescreen and he did not "
                    "move at all. " * 9 + "The voice from the plaque went on and on about the figures for pig "
                    "iron, the")
            pg.insert_textbox(pymupdf.Rect(31, y, 290, 400), (("start of page %d " % n) if k else "") + body,
                              fontsize=10)
    return d


def make_latex_book():
    """11-22 QA (Think Python/Stats): letter page, running head at y~61 that changes with the section,
    so no text repeats; it split paragraphs at page ends and came back as headings."""
    d = _doc()
    for k in range(8):
        pg = d.new_page()
        head = "Chapter 1. Getting started" if k % 2 == 0 else f"1.{k}. Section number {k}"
        pg.insert_text((72, 70), head, fontsize=10)
        pg.insert_text((520, 70), str(k + 1), fontsize=10)
        if k == 0:
            pg.insert_text((72, 140), "Chapter 1", fontsize=24)
        pg.insert_textbox(pymupdf.Rect(72, 160 if k == 0 else 88, 540, 720),
                          ("continued here and " if k else "") + PROSE * 8 + "and this sentence runs on to the",
                          fontsize=10)
    return d


def make_court_opinion():
    """bench31 11-28 (303 Creative v. Elenis, a Supreme Court slip opinion): running heads at 14% and
    17% of a letter page, "Cite as: 600 U. S. ____ (2023)" beside the page number and "Opinion of the
    Court" under it, below the 12% band, so they were glued into paragraphs 34 times. The first pages
    (the syllabus) are set smaller than the opinion."""
    d = _doc()
    for k in range(8):
        pg = d.new_page()
        pg.insert_text((156, 122), str(k + 2), fontsize=9)
        pg.insert_text((244, 122), "Cite as: 600 U. S. ____ (2023)" if k % 2 else "303 CREATIVE LLC v. ELENIS",
                       fontsize=9)
        pg.insert_text((263, 145), "Syllabus" if k < 3 else "Opinion of the Court", fontsize=9)
        pg.insert_textbox(pymupdf.Rect(156, 156, 456, 720),
                          ("continued here and " if k else "") + PROSE * (5 if k < 3 else 4) + "and this sentence runs on to the",
                          fontsize=9 if k < 3 else 11)
    return d


def _press_page(d, foot=None, top=54):
    """A 432x648 university-press page of 10.5pt prose with a 9pt running foot at y=588."""
    pg = d.new_page(width=432, height=648)
    pg.insert_textbox(pymupdf.Rect(60, top, 372, 560), f"On page {len(d)} the story goes on. " + PROSE * 2, fontsize=10.5)
    if foot:
        pg.insert_text((62, 596), foot, fontsize=9)
    return pg


def make_press_outline():
    """Jon 11-26, The Political Clinic (InDesign): running foot "Introduction 11" / "32 Democracy's
    Children" at the page foot (one word, so every one became a chapter); the outline says "1. On Good
    Authority: Anna Freud, ..." while the page prints the title and a two-line subtitle in three blocks,
    under a "CHAPTER ONE" label (contents split into "On Good Authority" + "Politics of Authority"); a
    part page "PART ONE" over "Democracy's Children" for the bookmark "Part I. Democracy's Children"."""
    d = _doc()
    pg = _press_page(d, top=230)
    pg.insert_text((180, 160), "Introduction", fontsize=17)
    pg.insert_text((120, 190), "On Neutrality and Other Fictions", fontsize=14)
    for k in (3, 4, 5):
        _press_page(d, f"{k} Introduction" if k % 2 == 0 else f"Introduction {k}")
    pg = d.new_page(width=432, height=648)
    pg.insert_text((180, 250), "PART ONE", fontsize=12)
    pg.insert_text((140, 290), "Democracy's Children", fontsize=17)
    pg = _press_page(d, top=250)
    pg.insert_text((180, 92), "CHAPTER ONE", fontsize=9)
    pg.insert_text((150, 160), "On Good Authority", fontsize=17)
    pg.insert_text((90, 190), "Anna Freud, Child Analysis, and the", fontsize=14)
    pg.insert_text((140, 210), "Politics of Authority", fontsize=14)
    for k in range(8, 22):  # a long chapter: the introduction's 3 feet are under a fifth of the pages
        _press_page(d, f"{k} Democracy's Children" if k % 2 == 0 else f"On Good Authority {k}")
    d.set_toc([[1, "Introduction: On Neutrality and Other Fictions", 1],
               [1, "Part I. Democracy's Children", 5],
               [2, "1. On Good Authority: Anna Freud, Child Analysis, and the Politics of Authority", 6]])
    return d


def make_press_no_outline():
    """Jon 11-26, Dark Continents (PDFium, no outline): chapter titles at 11.5pt on a 10.5pt body
    (x1.095, under the heading cut) so no chapter was found; the running foot is two blocks, the folio
    "6" and "Introduction", so "Introduction" became a chapter on every page and "Worlding
    Psychoanalysis" stayed in the prose."""
    d = _doc()
    d.new_page(width=432, height=666).insert_text((100, 200), "A Center Book", fontsize=10.5)
    for title, feet in (("Introduction. Worlding Psychoanalysis", ("Introduction", "Worlding Psychoanalysis")),
                        ("1. Psychoanalysis and Archaeology", ("Genealogies", "Psychoanalysis and Archaeology")),
                        ("2. Freud in the Sacred Grove", ("Genealogies", "Freud in the Sacred Grove"))):
        for k in range(7):
            pg = d.new_page(width=432, height=666)
            pg.insert_textbox(pymupdf.Rect(66, 140 if k == 0 else 58, 372, 590), f"On page {len(d)} the story goes on. " + PROSE * 2,
                              fontsize=10.5)
            if k == 0:
                pg.insert_text((90, 112), title, fontsize=11.5)
            else:
                pg.insert_text((66 if k % 2 else 300, 621), str(len(d) + 1), fontsize=9.5)
                pg.insert_text((80 if k % 2 else 200, 621), feet[k % 2], fontsize=9.5)
    pg = d.new_page(width=432, height=666)  # endnotes: the number and its note are two blocks on one line
    pg.insert_text((90, 112), "Notes", fontsize=11.5)
    for k in range(1, 4):
        pg.insert_text((68, 150 + k * 40), str(k), fontsize=8.5)
        pg.insert_text((84, 150 + k * 40), f"Mannoni, Prospero and Caliban, {30 + k}.", fontsize=8.5)
    # a poem quoted in a chapter: verse lines start lowercase, so they were glued into one line
    d[5].insert_text((88, 300), "vibrate\nvibrate you very essence of the dark\nthe word in the night\n"
                     "sprung fully armed from the howling\nof a poisonous flower", fontsize=10.5)
    # the index: entries hang (a wrapped entry goes on indented) and ran together as one paragraph
    pg = d.new_page(width=432, height=666)
    pg.insert_text((90, 112), "Index", fontsize=11.5)
    for k, (x, t) in enumerate([(58, "Arendt, Hannah, 207"), (58, "Argentina: Dirty War in, 9, 81, 121; Langer in,"),
                                (70, "5, 9; reparations in, 81"), (58, "Aron, Lewis, 18-19"),
                                (58, "authority, of the analyst, 44")]):
        pg.insert_text((x, 150 + k * 12), t, fontsize=9)
    return d


def make_ia_layer_quirks():
    """11-22 corpus (Ageless Spine, Reminiscences): a scan with an OCR layer whose drop cap is only in the
    picture ("an you imagine"), a photo between the two halves of a paragraph, and a running head that
    OCR misreads on some pages ("I;AST SIXTY-FIVE YEARS")."""
    body = "Can you sit well? You can, and you can stand well too. " * 2 + PROSE * 3
    d = _doc()
    for k in range(6):
        src = pymupdf.open().new_page()
        src.insert_text((200, 40), f"LAST SIXTY-FIVE YEARS. {k + 10}", fontsize=13)
        layer = []  # (rect or point, text, size) for the invisible OCR layer
        if k == 0:
            src.insert_text((72, 110), "Chapter 1", fontsize=26)
            src.insert_text((72, 186), "C", fontsize=44)  # the drop cap, in the picture only
            first = "an you imagine a bird straining its wings all day long? " + body
            # the first two lines wrap around the drop cap, the rest start at the margin
            src.insert_textbox(pymupdf.Rect(110, 150, 520, 190), first[:100], fontsize=11)
            src.insert_textbox(pymupdf.Rect(72, 192, 520, 760), first[100:], fontsize=11)
            layer = [(pymupdf.Rect(110, 150, 520, 190), first[:100]), (pymupdf.Rect(72, 192, 520, 760), first[100:])]
        elif k == 2:
            top = PROSE * 2 + "The spine has to carry the weight of the body and other"
            src.insert_textbox(pymupdf.Rect(72, 80, 520, 260), top, fontsize=11)
            src.draw_rect(pymupdf.Rect(150, 300, 450, 520), fill=(0.55, 0.35, 0.25))
            src.draw_circle((300, 410), 70, fill=(0.15, 0.3, 0.5))
            rest = "stresses of the day, and the muscles share that load. " + PROSE * 2
            src.insert_textbox(pymupdf.Rect(72, 560, 520, 760), rest, fontsize=11)
            layer = [(pymupdf.Rect(72, 80, 520, 260), top), (pymupdf.Rect(72, 560, 520, 760), rest)]
        else:
            src.insert_textbox(pymupdf.Rect(72, 80, 520, 760), body * 2, fontsize=11)
            layer = [(pymupdf.Rect(72, 80, 520, 760), body * 2)]
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=src.get_pixmap(dpi=150).tobytes("png"))
        head = ("I;AST SIXTY-FIVE YEARS. " if k in (2, 4) else "LAST SIXTY-FIVE YEARS. ") + str(k + 10)
        pg.insert_text((200, 40), head, fontsize=13, render_mode=3)
        for r, t in layer:
            pg.insert_textbox(r, t, fontsize=11, render_mode=3)
    return d


def make_print_ready_academic():
    """Jon 11-23, Schizoanalytic Cartographies: a print-ready InDesign export. Crop marks and a bleed
    frame on every page (all diagrams were dropped as "full-page"), contents set with en spaces (came
    out as chapters), an outline with a typo ("Asemblages"), a running foot per essay, two diagrams
    on one page with prose between, a legend between a diagram and its caption, a notation set big."""
    tnr = "/System/Library/Fonts/Supplemental/Times New Roman.ttf"
    d = _doc()
    W, H, M = 430, 625, 32  # sheet; the trim sits M in from each side

    def page():
        pg = d.new_page(width=W, height=H)
        pg.draw_rect(pymupdf.Rect(0, 0, W, H), color=(1, 1, 1), width=0.5)  # bleed frame
        for x, y in ((M, 8), (W - M, 8), (M, H - 20), (W - M, H - 20)):  # crop marks outside the trim
            for k in range(12):
                pg.draw_line((x - 6 + k, y), (x - 6 + k, y + 10), width=0.3)
        return pg

    def text(pg, x, y, s, size=10):
        pg.insert_text((M + x, M + y), s, fontsize=size, fontfile=tnr, fontname="tnr")

    def prose(pg, y0, y1, n=3):
        pg.insert_textbox(pymupdf.Rect(M + 36, M + y0, M + 330, M + y1), PROSE * n, fontsize=10,
                          fontfile=tnr, fontname="tnr")

    def diagram(pg, y, legend=False):
        for k in range(4):  # four boxes joined by arrows, labels in small type
            x = 50 + k * 70
            pg.draw_rect(pymupdf.Rect(M + x, M + y, M + x + 50, M + y + 30), width=0.8)
            text(pg, x + 4, y + 18, "Flows" if k % 2 else "Phyla", 8)
            if k:
                pg.draw_line((M + x - 20, M + y + 15), (M + x, M + y + 15), width=0.8)
        text(pg, 120, y + 52, "deterritorialized option", 8)
        if legend:
            text(pg, 50, y + 75, "F  material Flow = initial unformed state of redundancies", 8)
            text(pg, 50, y + 86, "T  substantial Territory = non-discursive operator", 8)
            return y + 86
        return y + 52

    pg = page()
    text(pg, 60, 120, "Cartographies", 24)
    pg = page()
    text(pg, 36, 30, "CONTENTS", 12)
    for k, (t, n) in enumerate([("Preliminary", "1"), ("The Cycle of Assemblages", "3"), ("Filters", "4"),
                                ("Smoothings and striations", "5"), ("Notation", "6"), ("Index", "9")]):
        text(pg, 36, 60 + k * 16, f"{t}  {n}", 10)
    pg = page()
    text(pg, 36, 40, "Preliminary", 20)
    prose(pg, 70, 480)
    for k in range(4):  # the second essay, each page with its own running foot
        pg = page()
        if k == 0:
            text(pg, 36, 40, "The Cycle of Assemblages", 20)
            prose(pg, 70, 480)
        elif k == 1:  # two diagrams with prose between, each captioned
            y = diagram(pg, 20)
            text(pg, 36, y + 22, "Figure 1.1 Domains of the unconscious", 8.5)
            prose(pg, y + 40, y + 150, 1)
            y = diagram(pg, y + 170)
            text(pg, 36, y + 22, "Figure 1.2 The cycle of the assemblages", 8.5)
        elif k == 2:  # a legend between the diagram and its caption
            y = diagram(pg, 20, legend=True)
            text(pg, 36, y + 22, "Figure 1.3 Module of the sensible smoothing", 8.5)
            prose(pg, y + 50, 480, 2)
        else:
            text(pg, 140, 60, "-o-oo--oo--o oo-oo- -o- -oo", 13)
            prose(pg, 90, 480)
        n = 4 + k
        text(pg, 4 if n % 2 == 0 else 150, 505, f"{n} The Cycle of Assemblages" if n % 2 == 0
             else f"The Cycle of Assemblages {n}", 8)
    for k in range(3):  # the index foots its pages with one word and the page number
        pg = page()
        if k == 0:
            text(pg, 36, 40, "Index", 20)
        for j in range(12):
            text(pg, 36 + (j % 2) * 150, 80 + (j // 2) * 14, f"assemblage {j + 3}, {j + 40}", 9)
        text(pg, 4 if k % 2 else 150, 505, f"{8 + k} Index" if k % 2 else f"Index {8 + k}", 8)
    d.set_toc([[1, "Preliminary", 3], [1, "The Cycle of Asemblages", 4], [1, "Index", 8]])
    for p in d:
        p.set_cropbox(pymupdf.Rect(M, M, W - M, H - M))
    return d


def make_routledge():
    """Jon 12-01, Adorno, Negative Dialectics (Routledge e-library, PageMaker): each Greek word is a
    tiny picture inside a text line, and PyMuPDF cut the paragraph at every one ("Ratio is not merely"
    / ", an ascent ..."); a long note starts above mid-page and another note runs on, unmarked, at the
    next page's foot, both went into the prose and cut it; section heads in capitals at 11pt on a 10pt
    body never reached the contents; part pages "PART ONE" / "RELATION TO THINGS" and "ONE" over the
    chapter title were contents entries of their own, the half-title came back before a part."""
    d = _doc()
    pic = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 12), False)
    pic.clear_with(200)
    pic = pic.tobytes("png")

    def page():
        return d.new_page(width=396, height=612)

    def body(pg, y0, y1, text):
        pg.insert_textbox(pymupdf.Rect(60, y0, 336, y1), text, fontsize=10)
    page().insert_text((80, 130), "NEGATIVE THINGS", fontsize=26)
    pg = page()
    pg.insert_text((150, 90), "PART ONE", fontsize=14)
    pg.insert_text((90, 140), "RELATION TO THINGS", fontsize=18)
    pg = page()
    pg.insert_text((170, 95), "ONE", fontsize=20)
    pg.insert_text((90, 140), "THE FIRST NEED", fontsize=18)
    for k in range(6):
        pg = page()
        if k == 4:  # the page after the run-on note: the open paragraph goes on at the top
            body(pg, 70, 110, "the inevitable, the sheer existence of men.")
        pg.insert_text((60, 130 if k == 4 else 90), f"SECTION HEAD {'ABCDEF'[k]}", fontsize=11)
        body(pg, 140 if k == 4 else 100, 330, f"Section {k} opens here. " + PROSE * 4)
        if k == 1:  # a Greek word as a picture in the middle of a line
            pg.insert_text((60, 350), "Ratio is not merely", fontsize=10)
            pg.insert_image(pymupdf.Rect(150, 342, 190, 352), stream=pic)
            pg.insert_text((190, 350), ", an ascent from the scattered phenomena.", fontsize=10)
        if k == 2:  # a long note from above mid-page, and its rest at the next page's foot
            body(pg, 100, 180, "The page body runs short here and stops. " + PROSE)  # over the section's text
            pg.insert_textbox(pymupdf.Rect(60, 200, 336, 560), "* A long note that fills the page foot. "
                              + "It talks about golems and machines at length. " * 12 + "It ends here.", fontsize=9)
        if k == 3:
            body(pg, 340, 480, "This paragraph goes on over the note and the page, as Existentialism raises")
            pg.insert_textbox(pymupdf.Rect(60, 500, 336, 560), "Nominalism parted company with it only where "
                              "idealism made objective claims about the world and its things.", fontsize=9)
    page().insert_text((80, 130), "NEGATIVE THINGS", fontsize=26)
    pg = page()
    pg.insert_text((150, 90), "PART TWO", fontsize=14)
    pg.insert_text((90, 140), "MODELS", fontsize=18)
    pg = page()
    pg.insert_text((170, 95), "TWO", fontsize=20)
    pg.insert_text((90, 140), "FREEDOM", fontsize=18)
    body(pg, 160, 560, PROSE * 8)
    return d


def make_tax_table_page():
    """IRS Pub 501 (bench31, 12-07): a bookmarked book whose page 2 holds prose plus a filing chart whose
    rows end in numbers ("under 65  $15,750"). Five such lines made the page a printed contents page,
    and the whole page was dropped."""
    d = _doc()
    d.new_page().insert_textbox(pymupdf.Rect(72, 72, 520, 700), "Who Must File. " + PROSE * 6, fontsize=10)
    pg = d.new_page()
    pg.insert_text((72, 80), "Reminders", fontsize=12)
    pg.insert_textbox(pymupdf.Rect(72, 95, 520, 400), "Future developments come first here. " + PROSE * 5, fontsize=10)
    for j, (who, age, amt) in enumerate((("single", "under 65", "15,750"), ("head of household", "under 65", "23,625"),
                                          ("married filing jointly", "under 65", "31,500"),
                                          ("qualifying surviving spouse", "under 65", "31,500"), ("married filing separately", "under 65", "5"))):
        pg.insert_text((72, 430 + j * 16), who, fontsize=9)  # chart cells are separate lines, as in the IRS file
        pg.insert_text((250, 430 + j * 16), age, fontsize=9)
        pg.insert_text((380, 430 + j * 16), f"${amt}", fontsize=9)
    d.new_page().insert_textbox(pymupdf.Rect(72, 72, 520, 700), "Filing Status. " + PROSE * 6, fontsize=10)
    d.set_toc([[1, "Who Must File", 1], [1, "Reminders", 2], [1, "Filing Status", 3]])
    return d


def make_magazine_columns():
    """Full Circle #200 (bench31, 12-07): a landscape magazine page in three narrow prose columns.
    Short lines side by side read as table rows, and 12 of 67 pages went in as whole-page pictures."""
    d = _doc()  # a wide-column editorial page sets the body size, as the magazine's other pages do
    d.new_page(width=842, height=595).insert_textbox(pymupdf.Rect(40, 60, 800, 560), PROSE * 8, fontsize=12)
    words = (PROSE * 3).split()
    for k in range(2):
        pg = d.new_page(width=842, height=595)
        pg.insert_text((100, 50), f"COMMAND AND CONQUER PART {k + 1}", fontsize=24)
        for c in range(3):
            pg.insert_textbox(pymupdf.Rect(14 + c * 275, 90, 14 + c * 275 + 195, 370),
                              f"Column {c + 1} of page {k + 1} begins. " + " ".join(words[c * 20:c * 20 + 60]),
                              fontsize=12)
    return d


def make_soft_hyphen():
    """Moby-Dick from Planet eBook (12-14): an InDesign book whose line-end hyphens are soft hyphens
    (U+00AD) in the text layer. Every broken word came out in two ("up per", "substi tute"), 2,834 in
    the book, and the one at the foot of a page did too. A browser's "Save as PDF" with auto hyphens
    breaks with U+2010 instead (The Secret Garden 12-14, "bro‐ ken")."""
    cuts = {"upper": (2, "\xad"), "substitute": (6, "\u2010"), "middle": (3, "\xad")}

    def wrap(text, width=44):  # greedy lines; a word in cuts breaks with a soft hyphen when it doesn't fit
        lines, cur = [], ""
        for w in text.split():
            if len(cur) + 1 + len(w) <= width or not cur:
                cur = f"{cur} {w}".strip()
            elif w in cuts and len(cur) + 1 + cuts[w][0] < width:
                lines.append(f"{cur} {w[:cuts[w][0]]}{cuts[w][1]}")
                cur = w[cuts[w][0]:]
            else:
                lines.append(cur)
                cur = w
        return lines + [cur]

    text = (PROSE * 2 + "such an upper hand of me " + PROSE + "my substitute for pistol and ball. "
            + PROSE + "and so the page ends in the very middle of a word. " + PROSE * 2)
    lines = wrap(text)
    for need in ("upper", "substitute", "middle"):  # pad with "so" until the word falls at a line end
        k = next(n for n, ln in enumerate(lines) if need[:cuts[need][0]] in ln.split()[-1:] or need in ln)
        while not lines[k].endswith(cuts[need][1]):
            text = text.replace(need, "so " + need, 1) if not text.startswith(need) else text
            lines = wrap(text)
            k = next(n for n, ln in enumerate(lines) if ln.endswith(need[:cuts[need][0]] + cuts[need][1]) or need in ln.split())
    d = _doc()
    end = next(n for n, ln in enumerate(lines) if ln.endswith("mid\xad")) + 1
    for n, part in enumerate((lines[:end], lines[end:])):
        pg = d.new_page(width=322, height=484)
        tw = pymupdf.TextWriter(pg.rect)
        y = 60
        if n == 0:
            tw.append((31, y), "Chapter 1", fontsize=20)
            y = 100
        for ln in part[:28]:
            tw.append((31, y), ln, fontsize=10)
            y += 13
        tw.write_text(pg)
    return d


CASES = {
    # 12-14 Moby-Dick (Planet eBook) / browser-printed PDF: soft hyphens and U+2010 at line and page ends join
    "soft_hyphen": (make_soft_hyphen, {"path": "text", "has": ["upper hand of me", "substitute for pistol",
                                                               "middle of a word"],
                                       "hasnt": ["\xad", "\u2010", "up per", "substi tute", "mid dle"]}),
    "routledge": (make_routledge, {
        "path": "text", "has": ["Ratio is not merely λόγος, an ascent"],
        "toc": ["NEGATIVE THINGS", "PART ONE. RELATION TO THINGS", "ONE. THE FIRST NEED", "SECTION HEAD A",
                "SECTION HEAD B", "SECTION HEAD C", "SECTION HEAD D", "SECTION HEAD E", "SECTION HEAD F",
                "PART TWO. MODELS", "TWO. FREEDOM"],
        "hasnt": ["merely\n"],
        "para": ["This paragraph goes on over the note and the page, as Existentialism raises the inevitable, "
                 "the sheer existence of men."]}),
    # Jon 11-26: one-word running feet, outline titles printed as title + subtitle blocks, part label
    "press_outline": (make_press_outline, {
        "path": "text", "has": ["clocks were striking"],
        "hasnt": ["Introduction 3", "4 Introduction", "8 Democracy", "On Good Authority 9", "PART ONE",
                  "CHAPTER ONE"],
        "toc": ["Introduction On Neutrality and Other Fictions", "Part I. Democracy's Children",
                "1. On Good Authority: Anna Freud, Child Analysis, and the Politics of Authority"]}),
    # Jon 11-26: no outline, chapter titles one size step over the body, two-block running feet
    "press_no_outline": (make_press_no_outline, {
        "path": "text", "has": ["clocks were striking"],
        "hasnt": ["Worlding Psychoanalysis Introduction", "Psychoanalysis Worlding", "Genealogies"],
        "para": ["2 Mannoni, Prospero and Caliban, 32.", "vibrate\u2028vibrate you very essence of the dark\u2028the word in the night\u2028"
                 "sprung fully armed from the howling\u2028of a poisonous flower", "Arendt, Hannah, 207", "Aron, Lewis, 18-19", "authority, of the analyst, 44",
                 "Argentina: Dirty War in, 9, 81, 121; Langer in, 5, 9; reparations in, 81"],
        "toc": ["Introduction. Worlding Psychoanalysis", "1. Psychoanalysis and Archaeology",
                "2. Freud in the Sacred Grove", "Notes", "Index"]}),
    # Jon 11-23: print-ready InDesign book (crop marks, en-space contents, essay running feet, diagrams)
    "print_ready_academic": (make_print_ready_academic, {
        "path": "text", "has": ["The Cycle of Assemblages", "clocks were striking"],
        "hasnt": ["CONTENTS", "Asemblages", "The Cycle of Assemblages 5", "4 The Cycle", "Figure 1.",
                  "material Flow", "deterritorialized option", "Index 9", "Index 8", "10 Index"],
        "imgs": 3, "ch_max": 4}),
    # 11-22 corpus: OCR layer quirks (lost drop cap, photo inside a paragraph, misread running head)
    "ia_layer_quirks": (make_ia_layer_quirks, {"path": "text", "has": ["Can you imagine", "body and other stresses"],
                                               "hasnt": ["I;AST", "SIXTY-FIVE"], "ch_max": 1, "imgs": 1}),
    # 11-22 QA: footer + drop cap + page-end joins on an ebook-site PDF
    "ebook_site": (make_ebook_site, {"path": "text", "has": ["It was a bright cold day", "the start of page 2"],
                                     "hasnt": ["Free eBooks", " t was a bright"], "ch_max": 2, "h_min": 2}),
    # bench31 11-28: court slip opinion, running heads at 14-17% of the page
    "court_opinion": (make_court_opinion, {"path": "text", "has": ["continued here", "clocks were striking"],
                                           "hasnt": ["Cite as", "Opinion of the Court", "CREATIVE LLC",
                                                     "Syllabus"]}),
    # 11-22 QA: section running head at y~61 on a letter page
    "latex_book": (make_latex_book, {"path": "text", "has": ["the continued here", "Chapter 1"],
                                     "hasnt": ["Getting started", "Section number"], "ch_max": 1}),
    # 11-19 lead: equations as pictures, footer "Page N of M" gone, both figures on page 3 kept
    "math_paper": (make_math_paper, {"path": "text", "has": ["clocks were striking", "and the paper ends"],
                                     "hasnt": ["Preprint submitted", "a = b + g", "α = β"], "imgs": 4}),
    "novel": (make_novel, {"path": "text", "has": ["Chapter 1", "Chapter 2", "clocks were striking"],
                           "hasnt": ["NINETEEN EIGHTY-FOUR"], "h_min": 2, "lang": "en", "cover": ("", "")}),
    "title_page": (make_title_page, {"path": "text", "has": ["clocks were striking"],
                                     "cover": ("The Quiet Harbor", "Jane Ellison")}),
    "ia_layer": (make_ia_layer, {"path": "text", "has": ["clocks were striking"], "layer": True}),
    # 11-24 lead: scan painted over a visible OCR text layer must be read again like any OCR layer
    "ia_under_image": (make_ia_under_image, {"path": "text", "has": ["clocks were striking"], "layer": True}),
    "page_background": (make_page_background, {"path": "text", "has": ["clocks were striking"], "layer": False}),
    "ia_two_layer": (make_ia_two_layer, {"path": "text", "has": ["clocks were striking"], "imgs": 2}),
    "ia_photos_heads": (make_ia_photos_heads, {"path": "text", "has": ["SLOW WATERS", "clocks were striking"],
                                               "hasnt": ["THE RIVER BOOK", "SL0W", "gf ,."], "imgs": 2,
                                               "ch_max": 2}),
    # ch_max: verses and letter lines set big must not each start a chapter (Marcela 11-14)
    "ia_memoir": (make_ia_memoir, {"path": "text", "has": ["Chapter 1 - Childhood", "Chapter 3 - The Trial",
                                                        "many sparrows"],
                                   "hasnt": ["hewW", "Chapter | -"], "ch_max": 4, "imgs": 1}),
    # 11-18: one OCR "line" per word with a random size each: every paragraph start was a chapter
    "ia_word_lines": (make_ia_word_lines, {"path": "text", "has": ["JACKKNIFED", "CRACKERJACK",
                                                                "the clocks were striking thirteen"],
                                           "ch_max": 4, "h_min": 3}),
    # 11-19: an anthology's stories each start a chapter, running heads with junk page numbers gone
    "ia_anthology": (make_ia_anthology, {"path": "text", "has": ["THE TRUMPET SOUNDS", "A SPOILED PRIEST",
                                                              "BLACK ROCK"],
                                         "hasnt": ["The Long Road Home", "¥"], "ch_min": 6}),
    # p_max: a scan must not come out one paragraph per printed line (10-23..11-05 bug)
    "scan": (make_scan, {"path": "ocr", "has": ["clocks were striking"], "p_max": 9}),
    "scan_quotes": (make_scan_quotes, {"path": "ocr", "has": ["Stop there", "clocks were striking"],
                                       "hasnt": ["\t", " 1 2 1 "]}),
    "scan_stamped": (make_scan_stamped, {"path": "ocr", "has": ["clocks were striking"], "p_max": 9}),
    # low-ink page: kept as a picture and, since 11-06, its OCR text too
    "scan_short_page": (make_scan_short_page, {"path": "ocr", "has": ["end of the short last page"]}),
    # one short page: OCR text is under 200 chars, used to fall to calibre (reddit 11-06)
    "form_scan": (make_form_scan, {"path": "ocr", "has": ["Membership Application", "Jane Doe"]}),
    # 11-06: title was cut as a "repeated header" on a 1-page PDF; field value ended the page as a heading
    "form_text": (make_form_text, {"path": "text", "has": ["Membership Application Form", "Full name: Jane Doe"],
                                   "h_max": 0}),
    "comic": (make_comic, {"path_in": ["ocr", "calibre"]}),
    "photo_book": (make_photo_book, {"path_in": ["ocr", "calibre"]}),
    "text_with_plates": (make_text_with_plates, {"path": "text", "has": ["clocks were striking"], "imgs": 2,
        "known": ["0 pictures kept"]}),  # _figure_rect skips images over 80% of the page
    # 11-10: legacy-font text layer was copied as junk, and OCR only read English
    "legacy_font": (make_legacy_font, {"path": "ocr", "has": ["గ్రామంలో ఒక రైతు"],
                                       "hasnt": ["ã¨", "Ñ", "మాయ", "యాయ", "ర ర ర"], "lang": "te"}),
    "scan_running_head": (make_scan_running_head, {"path": "ocr", "has": ["clocks were striking"],
                                                   "hasnt": ["LONG ROAD"], "h_min": 2}),
    "accented_text": (make_accented_text, {"path": "text", "has": ["São João não está"], "lang": "pt"}),
    "magazine_scan": (make_magazine_scan, {"path": "ocr", "has": ["clocks were striking"], "imgs": 3}),
    "scan_margins": (make_scan_margins, {"path": "ocr", "has": ["clocks were striking"]}),
    "ascii_old_font": (make_ascii_old_font, {"path": "ocr", "has": ["గ్రామంలో"], "hasnt": ["NSRV"], "lang": "te"}),
    "control_code_layer": (make_control_code_layer, {"path": "ocr", "has": ["clocks were striking"], "lang": "en"}),
    "broken_unicode_telugu": (make_broken_unicode_telugu, {"path": "ocr", "has": ["గ్రామంలో ఒక రైతు"], "lang": "te"}),
    "blank_layer_telugu": (make_blank_layer_telugu, {"path": "ocr", "has": ["గ్రామంలో ఒక రైతు"], "lang": "te"}),
    "hindi_old_font": (make_hindi_old_font, {"path": "ocr", "has": ["किसान"], "hasnt": ["dk;Z"], "lang": "hi"}),
    "tamil_old_font": (make_tamil_old_font, {"path": "ocr", "has": ["விவசாயி"], "hasnt": ["¦¸¡ñ¼"], "lang": "ta"}),
    "portuguese_scan": (make_portuguese_scan, {"path": "ocr", "has": ["não está em casa", "canção"], "lang": "pt"}),
    "spanish_text": (make_spanish_text, {"path": "text", "has": ["El niño no está"], "lang": "es"}),
    # 11-16: verse lines became chapters, footnotes sat in the text, references ran together
    "paper": (make_paper, {"path": "text", "ch_max": 3, "hasnt": ["e-offprint", "Footnote 1 (continued)", "touched upon, not and the golem", "AI & SOCIETY"],
                           "has": ["I like to think"],
                           "para": ["AuthorA X (2019) A long title of a book about thinking machines. Some Press, Cambridge",
                                    "Lancaster BL (1997) The golem as a transpersonal image 1(3):5"],
                           "fn": ["1 A note about golems and machines, number 1. and the golem story goes on here."]}),
    # 12-07 bench31: prose pages that lines ending in numbers made "contents" (dropped), and
    # magazine prose columns read as a table (whole page as a picture)
    "tax_table_page": (make_tax_table_page, {"path": "text", "has": ["Future developments come first here", "Filing Status"]}),
    "magazine_columns": (make_magazine_columns, {"path": "text",
                         "has": ["Column 2 of page 1 begins", "Column 3 of page 2 begins"]}),
}


# AI-read scan pages (layer pass): page text as the vision model returns it, through the same
# _sharp_norm + ocr_chapters the site runs. 12-06 Dream Boats foreword: roman folio + running head
AI_PAGE_CASES = {
    "ai_roman_folio": ([
        "Dream Boats",
        "THE SUNLIT SEA\n\nA FOREWORD\n\nTHERE is a far-away blue sea of unending wonder and belief. "
        "A fragile craft is launched from a Mother's arms, upon its waters.\n\nBack into the bay of youth, "
        "where lies the haven of a Mother's arms, each little vessel will drift if the pilot does not "
        "stupidly keep his wheel turned to the point on the compass that reads Grow-up-\nvii",
        "viii A FOREWORD\n\nSouth by As-fast-as-you-can-East. The craft laden with a cargo, that is your "
        "heart, will surely return to the pleasant waters of youth.",
        "THE SPECTRE OF RISLIP ABBEY 179\n\nThe abbey stood on the hill above the village, and nobody "
        "went near it after dark if they could help it at all.\n\n180",
    ], {"has": ["reads Grow-up-South by As-fast", "The abbey stood"],
        "hasnt": ["vii", "viii", "180", "Grow-upvii"], "ch_max": 3}),
}


# 12-06 Dream Boats, 20-page free preview as the AI read it on the live site: a letter-spaced
# "C O N T E N T S" head, leaders of hundreds of dots, the 2nd contents page past the front window;
# without them the title page, copyright lines and "FACING PAGE" were 23 chapters
AI_PAGE_CASES["ai_dreamboats_preview"] = (
    json.loads((Path(__file__).parent / "tests" / "ai_pages_dreamboats.json").read_text()),
    {"has": ["reads Grow-up-South by As-fast", "COPYRIGHT, 1918"], "hasnt": ["Grow-upvii"], "ch_max": 3,
     "toc": ["THE SUNLIT SEA", "HISTORIES"]})


# 12-10 davehasl19, The Haunted Omnibus (IA scan, 17 pages as the AI read them on the server): contents
# entries end in ", Author"; titles set over 2-5 short lines ("THE HALF" / "PINT FLASK", letter-spaced
# "T H E" / "T R E A S U R E"); "THE HAUNTED OMNIBUS" + "9" and author names head the inner pages
AI_PAGE_CASES["ai_haunted_anthology"] = (
    json.loads((Path(__file__).parent / "tests" / "ai_pages_haunted.json").read_text()),
    {"has": ["I picked up the book", "There was once a poor Brahman", "DuBose Heyward"],
     "hasnt": ["THE HAUNTED OMNIBUS", "DUBOSE HEYWARD", "W. F. HARVEY", "T R E A S U R E", "PINT FLASK I picked"],
     "ch_max": 4,
     "toc": ["AUGUST HEAT", "THE HALF PINT FLASK", "THE BRAHMAN, THE THIEF, AND THE GHOST", "THE TREASURE OF ABBOT THOMAS"]})


def ai_page_checks():
    errs = []
    for name, (pages, rules) in AI_PAGE_CASES.items():
        chapters = ocr_chapters([app._sharp_norm(t) for t in pages])
        items = [it for ch in chapters for it in ch]
        text = " ".join(t for k, t in items if isinstance(t, str))
        e = [f"missing {x!r}" for x in rules["has"] if x not in text]
        e += [f"should be gone: {x!r}" for x in rules["hasnt"] if x in text.split() or x in text and len(x) > 4]
        heads = [t for k, t in items if k == "h1"]
        if "toc" in rules and heads != rules["toc"]:
            e.append(f"contents {heads}, want {rules['toc']}")
        if len(chapters) > rules["ch_max"]:
            e.append(f"{len(chapters)} chapters, want at most {rules['ch_max']}")
        print(f"{'FAIL' if e else 'ok  '} {name:18} ai      ch={len(chapters)}")
        errs += [f"  {name}: {x}" for x in e]
    return errs


def convert(doc):
    """Same choice as /convert: text path, else OCR (paywall and calibre fallback left out)."""
    blocks = _text_blocks(doc)
    if blocks:
        return "text", _structure(blocks, doc)
    pics, look = {}, {}
    pages = ocr_doc(doc, layout=True, pics=pics, look=look) or []
    texts = [t for t, _ in pages]
    if not ocr_ok(texts):
        return "calibre", []  # the site falls back to calibre here: an image-only EPUB
    return "ocr", ocr_chapters(texts, _scan_figures(doc, pages, pics, look), pdf_toc(doc), look=look)


def summary(path, chapters):
    items = [it for ch in chapters for it in ch]
    text = " ".join(t for k, t in items if isinstance(t, str))
    return {"path": path, "chapters": len(chapters),
            "headings": [t for k, t in items if k in ("h1", "h2")][:12],
            "paragraphs": sum(k == "p" for k, _ in items),
            "imgs": sum(k == "img" for k, _ in items),
            "words": len(text.split())}, " ".join(text.split())


def check(name, rules, s, text):
    errs = []
    if "path_in" in rules and s["path"] not in rules["path_in"]:
        errs.append(f"path {s['path']}, want one of {rules['path_in']}")
    if "path" in rules and s["path"] != rules["path"]:
        errs.append(f"path {s['path']}, want {rules['path']}")
    errs += [f"missing {p!r}" for p in rules.get("has", []) if p not in text]
    errs += [f"should be gone: {p!r}" for p in rules.get("hasnt", []) if p in text]
    if "layer" in rules and rules["layer"] != rules["_layer"]:
        errs.append(f"OCR layer {rules['_layer']}, want {rules['layer']}")
    if s["imgs"] < rules.get("imgs", 0):
        errs.append(f"{s['imgs']} pictures kept, want {rules['imgs']}")
    if s["paragraphs"] > rules.get("p_max", 10**9):
        errs.append(f"{s['paragraphs']} paragraphs, want at most {rules['p_max']} (one per printed line?)")
    if s["chapters"] > rules.get("ch_max", 10**9):
        errs.append(f"{s['chapters']} chapters, want at most {rules['ch_max']}: {s['headings']}")
    if s["chapters"] < rules.get("ch_min", 0):
        errs.append(f"{s['chapters']} chapters, want at least {rules['ch_min']}: {s['headings']}")
    if "toc" in rules and rules["_toc"] != rules["toc"]:
        errs.append(f"contents {rules['_toc']}, want {rules['toc']}")
    if len(s["headings"]) < rules.get("h_min", 0):
        errs.append(f"headings {s['headings']}")
    return errs


def drift(old, new):
    out = []
    for k in new:
        a, b = old.get(k), new[k]
        if k == "words" and a and b and abs(a - b) <= max(5, a * 0.05):
            continue  # ponytail: tesseract versions differ by a word or two
        if a != b:
            out.append(f"{k}: {a} -> {b}")
    return out


def run_case(name):
    """One kind of PDF, converted and checked: (summary, errors). Runs in its own process."""
    make, rules = CASES[name]
    doc = pymupdf.open(stream=make().tobytes(), filetype="pdf")
    path, chapters = convert(doc)
    s, text = summary(path, chapters)
    # every contents entry, in order: chapter titles and outline sections
    toc = [t for ch in chapters for k, t in ch if k in ("h1", "s2", "s3") and isinstance(t, str)]
    errs = check(name, dict(rules, _layer=_ocr_layer(doc), _toc=toc), s, text)
    items = [it for ch in chapters for it in ch]
    for kind, key in (("p", "para"), ("fn", "fn")):  # whole paragraphs / notes, not phrases
        errs += [f"no {kind} block {p!r}" for p in rules.get(key, []) if (kind, p) not in items]
    if "cover" in rules and (got := cover_title_author(doc)) != tuple(rules["cover"]):
        errs.append(f"title/author {got}, want {tuple(rules['cover'])}")
    if "lang" in rules and (got := ocr_lang(doc)[1] if s["path"] == "ocr" else doc_lang(doc)) != rules["lang"]:
        errs.append(f"epub language {got}, want {rules['lang']}")
    return s, errs


def main():
    update = "--update" in sys.argv
    golden = json.loads(GOLDEN.read_text()) if GOLDEN.exists() else {}
    fails, new = ai_page_checks(), {}
    with ProcessPoolExecutor(4) as ex:  # the cases do not depend on each other; map keeps their order
        results = list(ex.map(run_case, CASES))
    for (name, (_, rules)), (s, errs) in zip(CASES.items(), results):
        new[name] = s
        known = [e for e in errs if any(e.startswith(k) for k in rules.get("known", []))]
        errs = [e for e in errs if e not in known]
        for k in rules.get("known", []):
            print(f"     {name}: KNOWN {k}" if any(e.startswith(k) for e in known)
                  else f"     {name}: known issue gone? '{k}' passes now, drop it from known")
        if not update and name in golden:
            errs += [f"changed {d}" for d in drift(golden[name], s)]
        elif not update:
            errs.append("no snapshot yet: run with --update")
        print(f"{'FAIL' if errs else 'ok  '} {name:18} {s['path']:7} ch={s['chapters']} p={s['paragraphs']} "
              f"img={s['imgs']} words={s['words']}")
        fails += [f"  {name}: {e}" for e in errs]
    if update:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(new, indent=1, ensure_ascii=False) + "\n")
        print(f"snapshot written: {GOLDEN}")
    if fails:
        print("\n".join(fails))
        sys.exit(1)
    print("ok: every kind of PDF converts as before")


if __name__ == "__main__":
    main()
