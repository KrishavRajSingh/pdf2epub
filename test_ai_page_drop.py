"""George 12-18: a paid scan lost 214 of 218 pages' text. The AI read every page, but the old OCR layer was garbled,
so each AI page "shared under 10% of its words" with it and was blanked, with no other read. Lowe 12-18: a scan with
no text layer at all had every AI page blanked the same way. Run: python3 test_ai_page_drop.py
"""
import os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
import app

REAL = ("The galleon left Acapulco in the spring with silver for the merchants of Manila, and the voyage across "
        "the Pacific took nearly four months of calms, storms and sickness among the crew. ")
GARBLED = "Tlie gaUeon Ieft Acapnlco iu tbe spriug witb siIver fcr tbe mercbauts cf MauiIa aud tbe vcyage acrcss " * 8


def scan(layer):
    d = pymupdf.open()
    for k in range(6):
        p = d.new_page(width=400, height=600)
        for y in range(80, 540, 14):  # ink on the page, as a scan has (a blank leaf is skipped before any read)
            p.draw_line((60, y), (340, y), width=3)
        if layer:
            p.insert_textbox((40, 40, 360, 560), layer, fontsize=9, render_mode=3)  # invisible, like an OCR layer
    return pymupdf.open(stream=d.tobytes())


drove = []
app.OPENROUTER_KEY, app.DRIVE_REFRESH = "k", "r"
app._sharp_page = lambda img, lang: REAL * 2
app._drive_page = lambda img, lang: drove.append(1) or "Drive read: " + REAL
app._strip_pen = lambda page, colour: (page.get_pixmap(dpi=40).tobytes("png"), False)
app.ai_key_use = lambda *a, **k: None

# a garbled layer: the AI pages disagree with it, Drive reads them instead of leaving them empty
pages = app.layer_scan_pages(scan(GARBLED), "en", "", paid=True)
assert pages and all(t.strip() for t, _ in pages), [t[:40] for t, _ in pages]
assert len(drove) == 6 and all(t.startswith("Drive read") for t, _ in pages), (len(drove), pages[0][0][:40])

# no layer at all: nothing to judge the AI by, its pages stay
drove.clear()
pages = app.layer_scan_pages(scan(""), "en", "", paid=True)
assert pages and all(REAL[:30] in t for t, _ in pages) and not drove, [t[:40] for t, _ in pages]

# a good layer: the AI pages agree and stay, no Drive calls
pages = app.layer_scan_pages(scan(REAL * 2), "en", "", paid=True)
assert all(REAL[:30] in t for t, _ in pages) and not drove

# the model says "no text" where the layer has a page of words: Drive reads it
app._sharp_page = lambda img, lang: ""
pages = app.layer_scan_pages(scan(REAL * 2), "en", "", paid=True)
assert all(t.startswith("Drive read") for t, _ in pages), [t[:40] for t, _ in pages]
print("ok — AI pages: a doubted or empty AI page is read by Drive, never left blank; no layer, nothing to doubt")
