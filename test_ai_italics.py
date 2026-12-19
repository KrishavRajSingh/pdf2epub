"""Mike 12-19 (Manila Galleon, AI-read scan): "your tool ignored italics ... the italicized names of all the ships".
The AI reader now marks italic words *like this*; the marks come out of the text and the words go to _mark_italics,
so the EPUB has <i>Wager</i>. A footnote asterisk or a "* * *" break stays as printed. Run: python3 test_ai_italics.py
"""
import os, tempfile, zipfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import pymupdf
import app

t, w = app._ai_italics("But of *Wager* there was no mention; to clear *Centurion*'s rudder.\n\n* * *\n\nA note* here.")
assert t == "But of Wager there was no mention; to clear Centurion's rudder.\n\n* * *\n\nA note* here.", t
assert [x for x, it in w if it] == ["Wager", "Centurion's"], w
assert app._ai_italics("No italics on this page, 2 * 3 = 6.") == ("No italics on this page, 2 * 3 = 6.", [])
t, w = app._ai_italics("He read *The Voyage of the Centurion*, twice.")
assert [x for x, it in w if it] == ["The", "Voyage", "of", "the", "Centurion,"], w

BODY = ("For himself there was little mail. Not that he expected much, being unmarried and with both parents "
        "long dead. But of *Wager* there was no mention; she must indeed have gone down with all hands off Cape "
        "Noire, and the *Centurion*'s crew mourned her. ")


def scan():
    d = pymupdf.open()
    for k in range(4):
        p = d.new_page(width=400, height=600)
        for y in range(80, 540, 14):
            p.draw_line((60, y), (340, y), width=3)
    return pymupdf.open(stream=d.tobytes())


calls = []


def fake_api(img, lang):  # the real _sharp_page's own tail: parse the marks, keep the words for this thread
    calls.append(1)
    text, app._AI_TLS.italics = app._ai_italics(BODY * 4)
    return text


app.OPENROUTER_KEY, app.DRIVE_REFRESH = "k", ""
app._sharp_page = fake_api
app._strip_pen = lambda page, colour: (page.get_pixmap(dpi=40).tobytes("png"), False)
app.ai_key_use = lambda *a, **k: None
doc = scan()
ital = {}
pages = app.layer_scan_pages(doc, "en", "", paid=True, italics=ital)
assert pages and calls and "*" not in pages[0][0] and "of Wager there" in pages[0][0], pages[0][0][:200]
assert sorted(ital) == [0, 1, 2, 3], ital.keys()
words = app.scan_italics(doc, ital)
chapters = [[("h1", "One"), ("p", t)] for t, _ in pages]
data = app.build_epub(chapters, "T", "A", "en", None, words)
z = zipfile.ZipFile(__import__("io").BytesIO(data))
xhtml = "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))
assert "<i>Wager</i>" in xhtml and "<i>Centurion" in xhtml, xhtml[:600]
assert "<i>mail" not in xhtml and "<i>Cape" not in xhtml

# no AI italics: the layer's own, as before
assert app.scan_italics(doc, {}) == app.italic_runs(doc)
print("ok — AI-read scans keep italics (ship names), stray asterisks stay")
