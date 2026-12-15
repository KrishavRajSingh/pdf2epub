"""Scans with someone else's OCR layer are read again (davehasl19, The Feasting Dead, 11-21):
blue pen ink painted out, Drive OCR for every reader, AI on inked pages for paid keys, the old
layer kept when Drive fails. And the scan chapter finder on Drive's output: page number and
running head as two paragraphs, drop caps on their own line, a page number "11" read as "II",
a title page split in lines, a ghost of handwriting in CAPS mid-page.

Run: python3 test_layer_scan.py
"""
import io, json, os, re, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
import app as pdf2epub

LINE = "the quiet house stood on the hill and nobody went near it after dark"


def _layer_doc(n=4, ink=(1,)):
    """Pages of black print with an invisible junk OCR layer; pages in `ink` get a blue pen note."""
    d = pymupdf.open()
    for i in range(n):
        art = pymupdf.open()  # the printed page, flattened to a picture like a scan
        ap = art.new_page(width=320, height=520)
        for k in range(12):
            ap.insert_text((30, 60 + k * 30), LINE[:44], fontsize=10)
        if i in ink:
            ap.draw_line((30, 64), (200, 64), color=(0.1, 0.2, 0.9), width=1.5)
            ap.insert_text((260, 100), "what are", fontsize=12, color=(0.1, 0.2, 0.9))
        png = ap.get_pixmap(dpi=150).tobytes("png")
        pg = d.new_page(width=320, height=520)
        pg.insert_image(pg.rect, stream=png)
        for k in range(12):
            pg.insert_text((30, 60 + k * 30), "strained O* on aXe 073) " + LINE[:20], fontsize=10, render_mode=3)
    return d


def reread():
    d = _layer_doc()
    assert pdf2epub._ocr_layer(d), "fixture must look like an OCR-layer scan"
    img, inked = pdf2epub._strip_pen(d[1])
    assert inked and img[:2] == b"\xff\xd8", "blue ink not found on the annotated page"
    assert not pdf2epub._strip_pen(d[0])[1], "a clean page counted as inked"
    pix = pymupdf.Pixmap(img)
    blue = sum(1 for k in range(0, len(pix.samples), pix.n) if pix.samples[k] < 128)
    assert blue > 0, "print painted out with the ink"

    asked = []
    clean = " ".join([LINE] * 3)

    def drive(img, lang):
        asked.append(lang)
        return clean

    pages = pdf2epub.layer_scan_pages(d, "en", "", drive=drive)
    assert [t for t, _ in pages] == [clean] * 4 and asked == ["en"] * 4, "free reader not read by Drive"

    # paid key: the inked page alone goes to the AI reader, and only it is charged
    pdf2epub.SHELF_KEYS.write_text("cid KEYLIB until=2099-01-01 sharp=5\n")
    pages = pdf2epub.layer_scan_pages(d, "en", "KEYLIB", drive=drive, read=lambda img, l: "ai " + clean)
    assert [t[:3] for t, _ in pages] == ["the", "ai ", "the", "the"], [t[:12] for t, _ in pages]
    assert pdf2epub.sharp_left("KEYLIB") == 4

    # Drive down on most pages: None, the caller keeps the old layer
    assert pdf2epub.layer_scan_pages(d, "en", "", drive=lambda i, l: None) is None
    assert pdf2epub.layer_scan_pages(d, "en", "", drive=None) is None or not pdf2epub.DRIVE_REFRESH
    print("ok — layer scans read again, ink out, AI on inked pages, old layer on failure")


def chapters():
    body = ("It was an afternoon in October and Denis had been sitting with a book upon "
            "his knees for an hour or more, looking out at the lawn and the cedar")
    end = body + ", and"  # a page that ends mid-sentence
    cont = "then he rose and went in without a word to anyone in the house."
    pages = [
        "THE FEASTING\n\nDEAD\n\nJOHN METCALFE\n\nVALANCOURT BOOKS",        # title page in lines
        f"O\n\nI\n\nUR boy, Denis, had at no time been very strong.\n\n{end}",  # drop cap after numeral
        f"6\n\nJOHN METCALFE\n\n{cont}\n\n{body}.",                        # folio then head
        f"THE FEASTING DEAD\n\nII\n\n{body}.\n\nHOW\n\n{body}.",            # "11" read as "II"; ghost CAPS
        f"8\n\nJOHN METCALFE\n\n{body}.",
        f"T\n\nII\n\nHEY were black days that followed.\n\n{body}.",        # drop cap before numeral
        f"THE FEASTING DEAD\n\n9\n\n{body}.",
        f"Q\n\nIII\n\nUESTION and answer between us tumbled.\n\n{body}.",
        f"10\n\nJOHN METCALFE\n\n{body}.",
    ]
    chs = pdf2epub.ocr_chapters(pages)
    heads = [t for c in chs for k, t in c if k == "h1"]
    assert heads == ["THE FEASTING DEAD", "I", "II", "III"], heads
    text = " ".join(t for c in chs for k, t in c if k == "p")
    for good in ("OUR boy", "THEY were", "QUESTION and", end + " " + cont):
        assert good in text, good
    body_text = " ".join(t for c in chs[1:] for k, t in c if k == "p")
    assert "JOHN METCALFE" not in body_text, "running head kept in the chapters"
    print("ok — scan chapters: heads, drop caps, folios, title page, ghosts")


def chapter_running_head():
    """Jon (email 11-21, Unpayable Debt, 328 p scan): left pages carry "22 / CHAPTER 1" as the
    running head. Drive gives it as ["222", "CHAPTER 1", text] (page number read twice or with a
    stray digit) and a line starting "CHAPTER" was never counted as a head, so every left page
    began a chapter: ~150 "CHAPTER 1" entries. The real opener has no page number above it."""
    body = ("the papers would not matter because then and there the law already held that the "
            "enslaved person was property, whatever any document happened to say about it")
    pages = [
        'CHAPTER 1\n\n"Not even by the law here"',                       # opener page, title alone
        f'"Not even by the law here"\n\n21\n\n{body}.',
        f"222\n\nCHAPTER 1\n\n{body}.",                                   # folio misread, then head
        f'"Not even by the law here"\n\n23\n\n{body}.',
        f"24\n\nCHAPTER 1\n\n{body}.",
        f"26\n\n26\n\nCHAPTER 1\n\n{body}.",                              # folio read twice
        f'CHAPTER 2\n\n"a foreign language"\n\n{body}.',                  # opener with text below
        f'"a foreign language"\n\n29\n\n{body}.',
        f"30\n\n303\n\nCHAPTER 2\n\n{body}.",
        f'"a foreign language"\n\n31\n\n{body}.',
    ]
    chs = pdf2epub.ocr_chapters(pages)
    heads = [t for c in chs for k, t in c if k == "h1"]
    assert len(chs) == 2 and all(h.startswith(("CHAPTER 1", "CHAPTER 2")) for h in heads), heads
    text = " ".join(t for c in chs for k, t in c if k == "p")
    assert "CHAPTER" not in text and "222" not in text and "303" not in text, text[:300]
    print("ok — scan chapters: a CHAPTER N running head under the page number")


def contents_page_chapters():
    """Same book: the printed contents page names the sections. An intro "Future Perfect" in plain
    case was no chapter, a frontispiece caption and back-cover ads in CAPS were, back matter
    (BIBLIOGRAPHY on each of its pages) began a chapter per page, and the contents page's own
    lines became chapters."""
    body = ("the papers would not matter because then and there the law already held that the "
            "enslaved person was property, whatever any document happened to say about it")
    pages = [
        "CONTENTS\n\nFuture Perfect\n\n3\n\nCHAPTER 1 \"Not even by the law here\"\n\n5\n\nBIBLIOGRAPHY\n\n9",
        f"CAPITOL AT WASHINGTON-EAST FRONT.\n\nA LOBBYIST.\n\n{body}.",       # frontispiece caption
        "Future Perfect",
        f"Future Perfect\n\n3\n\n{body}.",
        'CHAPTER 1\n\n"Not even by the law here"',
        f'"Not even by the law here"\n\n5\n\n{body}.',
        f"6\n\nCHAPTER 1\n\n{body}.",
        f"BIBLIOGRAPHY\n\n9\n\nAgamben, Giorgio. Homo Sacer. {body}.",
        f"10\n\nBIBLIOGRAPHY\n\nButler, Judith. Bodies That Matter. {body}.",
        f"BIBLIOGRAPHY\n\n11\n\nDouglass, Frederick. {body}.",
        f"THE BLACK TECHNICAL OBJECT:\n\nWHAT WE DO IS SECRET:\n\n{body}.",    # series ad
    ]
    chs = pdf2epub.ocr_chapters(pages)
    heads = [t for c in chs for k, t in c if k == "h1"]
    want = ["Future Perfect", 'CHAPTER 1 "Not even by the law here"', "BIBLIOGRAPHY"]
    assert heads[-3:] == want and len(heads) <= 4, heads
    assert not any("CAPITOL" in h or "SECRET" in h for h in heads), heads
    print("ok — scan chapters: the printed contents page decides the chapters")


def untitled_front_name():
    """The front matter before the first chapter has no heading; the menu showed "ch1"."""
    import io, zipfile, re
    z = zipfile.ZipFile(io.BytesIO(pdf2epub.build_epub([[("p", "cover")], [("h1", "Future Perfect"), ("p", "x")]],
                                                       "Unpayable Debt", "")))
    nav = next(z.read(n).decode() for n in z.namelist() if "nav" in n)
    names = [re.sub(r"\s+", " ", a).strip() for a in re.findall(r"<a[^>]*>(.*?)</a>", nav, re.S)]
    assert names == ["Unpayable Debt", "Future Perfect"], names
    print("ok — untitled front matter is named after the book")


def scan_cover_page():
    """A scan's first page is the cover: a picture, not OCR words read off the artwork."""
    import io, zipfile
    d = pymupdf.open()
    for _ in range(20):
        d.new_page().draw_rect(pymupdf.Rect(50, 50, 300, 400), fill=(0.3, 0.3, 0.3))
    texts = ["Unpayable\n\ndence, the the once deve\n\nDenise Ferreira", "real text " * 30]
    figs = {0: [b"x"]}
    cover = pdf2epub.scan_cover(d, texts, figs)
    assert cover and cover[:2] == b"\xff\xd8" and texts[0] == "" and 0 not in figs
    z = zipfile.ZipFile(io.BytesIO(pdf2epub.build_epub([[("h1", "One"), ("p", "x")]], "Book", "", cover=cover)))
    assert any(n.endswith("cover.jpg") for n in z.namelist()), z.namelist()
    prose = ["word " * 60]
    assert pdf2epub.scan_cover(d, prose) is None and prose[0].startswith("word"), "prose page kept"
    short = pymupdf.open()
    short.new_page()
    form = ["Membership Application\n\nJane Doe"]
    assert pdf2epub.scan_cover(short, form) is None and form[0], "one-page form keeps its text"
    print("ok — scan cover: first page is the cover picture")


def text_pdf_cover():
    """A text PDF whose page 1 is a picture (or a few words) gets it as the cover; prose page 1 does not."""
    d = pymupdf.open()
    p = d.new_page()
    pm = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 80), 0)
    pm.clear_with(120)
    p.insert_image(p.rect, pixmap=pm)
    for _ in range(25):
        d.new_page().insert_text((72, 72), "body " * 80)
    c = pdf2epub.text_cover(d)
    assert c and c[:2] == b"\xff\xd8"
    t = pymupdf.open()
    # a typeset title page (display type); a half-title in body type is no cover (Jon 11-26, test_cover.py)
    t.new_page().insert_text((72, 100), "The Quiet Harbor", fontsize=30)
    for _ in range(25):
        t.new_page()
    assert pdf2epub.text_cover(t), "title-only page 1 = cover"
    prose = pymupdf.open()
    for _ in range(25):
        pg = prose.new_page()
        for y in range(80, 700, 14):
            pg.insert_text((72, y), "words of a paper that opens on its abstract")
    assert pdf2epub.text_cover(prose) is None, "prose page 1 is no cover"
    short = pymupdf.open()
    short.new_page().insert_image(short[0].rect, pixmap=pm)
    assert pdf2epub.text_cover(short) is None, "short PDF: no cover"
    print("ok — text PDF cover: page 1 picture on the shelf")


def layer_scan_photos():
    """Drive re-read of a layer scan keeps the photos (Ageless Spine 206 -> 0 on 11-25)."""
    import io
    from PIL import Image, ImageDraw
    d = pymupdf.open()
    for k in range(3):
        p = d.new_page(width=400, height=600)
        im = Image.new("RGB", (800, 1200), (245, 240, 230))
        dr = ImageDraw.Draw(im)
        for y in range(100, 1100, 30):
            if not 500 < y < 800:
                dr.rectangle((80, y, 720, y + 12), fill=(30, 30, 30))
        if k == 1:
            for x in range(150, 650, 6):
                dr.line((x, 500, x + 60, 800), fill=(120, 60, 40), width=4)
        b = io.BytesIO()
        im.save(b, "JPEG")
        p.insert_image(p.rect, stream=b.getvalue())
        for y in range(60, 560, 15):
            if not 250 < y < 400:
                p.insert_text((40, y), "the quick brown fox jumps over lazy dogs again", render_mode=3, fontsize=9)
    pics = pdf2epub.layer_pics(d)
    assert list(pics) == [1], pics
    figs = pdf2epub._scan_figures(d, [("text " * 50, 1.0)] * 3, pics)
    assert list(figs) == [1] and len(figs[1]) == 1, figs.keys()
    print("ok — layer scan: photos found for the Drive re-read")


def preview_contents_page():
    """Free preview = first 20 pages. The contents page on page 7 was past the 1/5 window (4 pages),
    so its lines became chapters ("CHAPTER 2 ...", "CHAPTER 4 ...") with nothing in them."""
    body = ("the papers would not matter because then and there the law already held that the "
            "enslaved person was property, whatever any document happened to say about it")
    pages = ["", "Unpayable Debt", "", "", "", "",
             "CONTENTS\n\nFuture Perfect\n\n11\n\nCHAPTER 1 \"Not even\"\n\n19\n\nCHAPTER 2 \"hallucination\"\n\n83",
             "", "", "", "", "", "Future Perfect"] + [f"Future Perfect\n\n{13 + k}\n\n{body}." for k in range(7)]
    chs = pdf2epub.ocr_chapters(pages)
    heads = [t for c in chs for k, t in c if k == "h1"]
    assert heads == ["Future Perfect"], heads
    print("ok — scan chapters: contents page found in a 20-page preview")


def contents_heading_not_first():
    """Ageless Spine via Drive OCR (11-22): "CONTENTS" came fifth on its page, the second contents
    page had no heading, and the entries are spelled "Acknowlegements"/"Forward". Every dotted line
    became a chapter, and the real ACKNOWLEDGMENTS and FOREWORD were dropped."""
    body = ("the spine was never meant to be held stiff and upright by effort, it was meant to rest "
            "on the bones below it, the way stones rest in an arch that stands for a thousand years")
    pages = ["", "", "",
             "Acknowlegements\n\nForward...........\n\nCONTENTS\n\nPART I - A Body of Knowledge\n\nVII\n\n"
             "Chapter One - The Shape We're In...\n\nChapter Two - Design for Life............\n\n3\n\n15",
             "Goose Neck........\n\nOpen Your Eyes..........\n\nPART III - Putting It All Together..\n\n"
             "How to Sit\n\nHow to Stand..\n\nHow to Walk..\n\nIndex...\n\n165",
             f"ACKNOWLEDGMENTS\n\n{body}.", f"{body}.", f"FOREWORD\n\n{body}.", f"{body}.",
             f"Chapter One\n\nThe Shape We're In\n\n{body}.", f"{body}."]
    chs = pdf2epub.ocr_chapters(pages)
    heads = [t for c in chs for k, t in c if k == "h1"]
    assert heads == ["ACKNOWLEDGMENTS", "FOREWORD", "Chapter One The Shape We're In"], heads
    print("ok — scan chapters: contents heading mid-page, dotted second page, near spellings")


def drive_drop_caps():
    """Drive loses a two-line drop cap like the old layer does ("ere's a quick start", Ageless Spine
    11-22). The letter comes back from the picture only; no word list decides (user, 11-23): a
    line printed lowercase on purpose at the margin, a sidebar's frame line and a line Drive read
    with its capital already all stay as they are."""
    body = "a quick start to understanding this whole book is to lie down on the floor and rest. " * 4
    d = pymupdf.open()
    layer = []
    for k in range(3):
        art = pymupdf.open()
        ap = art.new_page()
        if k == 0:  # drop cap H beside the first two lines
            ap.insert_text((72, 186), "H", fontsize=44)
            ap.insert_textbox(pymupdf.Rect(110, 150, 520, 190), "ere's " + body[:80], fontsize=11)
            ap.insert_textbox(pymupdf.Rect(72, 192, 520, 700), body, fontsize=11)
            layer.append([(pymupdf.Rect(110, 150, 520, 190), "ere's " + body[:80]),
                          (pymupdf.Rect(72, 192, 520, 700), body)])
        elif k == 1:  # a sidebar box: its frame line sits left of an indented lowercase line
            ap.draw_rect(pymupdf.Rect(80, 140, 520, 330), color=(0.2, 0.5, 0.5), width=1)
            ap.insert_textbox(pymupdf.Rect(110, 150, 500, 320), "injury or pain. " + body[:150], fontsize=11)
            ap.insert_textbox(pymupdf.Rect(72, 360, 520, 700), body, fontsize=11)
            layer.append([(pymupdf.Rect(110, 150, 500, 320), "injury or pain. " + body[:150]),
                          (pymupdf.Rect(72, 360, 520, 700), body)])
        else:  # lowercase on purpose, at the margin
            ap.insert_textbox(pymupdf.Rect(72, 150, 520, 700), "e. e. cummings wrote " + body, fontsize=11)
            layer.append([(pymupdf.Rect(72, 150, 520, 700), "e. e. cummings wrote " + body)])
        pg = d.new_page()
        pg.insert_image(pg.rect, stream=ap.get_pixmap(dpi=150).tobytes("png"))
        for r, t in layer[-1]:
            pg.insert_textbox(r, t, fontsize=11, render_mode=3)
    said = ["ere's " + body, "injury or pain. " + body, "e. e. cummings wrote " + body]
    it = iter(said)
    got = [t for t, _ in pdf2epub.layer_scan_pages(d, "en", "", drive=lambda img, l: next(it))]
    assert got[0].startswith("Here's a quick start"), got[0][:30]
    assert got[1:] == said[1:], [g[:20] for g in got[1:]]
    it = iter(["Here's " + body] + said[1:])  # Drive already read the capital: no second one
    got = [t for t, _ in pdf2epub.layer_scan_pages(d, "en", "", drive=lambda img, l: next(it))]
    assert got[0].startswith("Here's a quick"), got[0][:30]
    print("ok — Drive path: drop cap read off the picture, frame lines and lowercase text left alone")


def front_matter_and_caps_title():
    """Signal to Noise via Drive (davehasl19, 11-23): the cover's ISBN, the back-cover review quote,
    the "Other Avon Books by" list and the copyright page were chapters, and the chapter's drop cap
    "T" (its own line, before "2" and the title) was glued onto the title: "TJACKKNIFED", "he hum"."""
    body = ("the taxi crossed the bridge in the rain and the driver said nothing at all about the "
            "fare or the weather or the way the city lights shook on the black water below them")
    pages = ["ISBN 0-380-79292-3\n\n9780380792924",
             '"A BRAVE NEW VISION OF THE FUTURE...WELL-CONCEIVED AND\n\n' + body + ".",
             "Other Avon Books by Eric S. Nylund\n\nDRY WATER\n\nA GAME OF UNIVERSE",
             "AVON BOOKS, INC.\n\nISBN: 0-380-79292-3\n\nWCD 10 9 8 7 6 5 4 3 2 1",
             "T\n\n2\n\nJACKKNIFED\n\nhe hum of the taxi was in Jack's head.\n\n" + body + ".",
             body + "."]
    chs = pdf2epub.ocr_chapters(pages)
    heads = [t for c in chs for k, t in c if k == "h1"]
    assert heads == ["JACKKNIFED"], heads
    text = [t for c in chs for k, t in c if k == "p"]
    assert any(t.startswith("The hum of the taxi") for t in text), text
    print("ok — scan chapters: no chapters from cover/copyright/also-by pages, drop cap not on the title")


def anthology_contents():
    """Tales of Terror (11-24): numbered contents ("III. THE CORPSE LIGHT 51"), an entry split over
    lines, story numerals under the running head, quoted titles, running heads with page numbers
    and a sequel whose pages carry the first story's title."""
    body = "It was a dark night and the wind howled about the old house on the moor for hours. " * 6
    pages = [
        "CONTENTS\n\n1.\n\nTHE WOMAN WITH THE\n\nOILY EYES'\n\nII.\n\nTHE STORY OF ANNETTE THE WOMAN WITH THE\n\n"
        "BEING THE SEQUEL TO\n\n41\n\nIII. THE CORPSE LIGHT\n\n51\n\nIV. THE RED LILY.\n\n66\n\nV.\n\nTHE PIRATE'S TREASURE\n\n95",
        "TALES OF TERROR\n\nI\n\nTHE WOMAN WITH THE OILY EYES'\n\nALTHOUGH often urged. " + body,
        "THE WOMAN WITH THE 'OILY EYES' II\n\n" + body,
        "41\n\nII\n\nSEQUEL TO THE WOMAN WITH THE\n\n'OILY EYES'\n\nTHE STORY OF ANNETTE\n\n" + body,
        "THE WOMAN WITH THE 'OILY EYES' 43\n\n" + body,
        "51\n\nIII.\n\nTHE CORPSE LIGHT,\n\n" + body,
        "66\n\nTALES OF TERROR\n\nIV\n\n'RED LILY'\n\n" + body,
        "'RED LILY'\n\n67\n\n" + body,
        "95\n\nV\n\nTHE PIRATE'S TREASURE\n\nAT the time the events occurred. " + body,
        "THE PIRATE'S TREASURE 97\n\n" + body,
    ] + ["TALES OF TERROR\n\n" + body] * 6
    chs = pdf2epub.ocr_chapters(pages)
    heads = [t for ch in chs for k, t in ch if k == "h1"]
    want = ["OILY EYES", "ANNETTE", "CORPSE LIGHT", "RED LILY", "PIRATE"]
    assert len(heads) == 5 and all(w in h for w, h in zip(want, heads)), heads
    text = " ".join(t for ch in chs for k, t in ch if k == "p")
    assert "IALTHOUGH" not in text and "VAT the" not in text and "AT the time" in text, text[:300]
    # Century of Creepy Stories (12-02): the numeral sits under the story's title (and a dedication)
    paras = pdf2epub._drop_caps(["A LITTLE GHOST", "I", "GHOSTS? I looked across the table."])
    assert "GHOSTS? I looked across the table." in paras and "IGHOSTS?" not in " ".join(paras), paras
    paras = pdf2epub._drop_caps(["THE SMILE OF KAREN", "(To June)", "I", "ALTHOUGH the sleigh had come"])
    assert "ALTHOUGH the sleigh had come" in paras, paras
    paras = pdf2epub._drop_caps(["THE DUENNA", "“Que vous me coutez cher, O, mon cœur, pour vos plaisirs.”", "I",
                                 "LAURA DELACOURT, after a long"])  # a quote under the title
    assert "LAURA DELACOURT, after a long" in paras, paras
    paras = pdf2epub._drop_caps(["and so he went home.", "I", "NTO the dark they rode"])  # mid-story: a drop cap
    assert "INTO the dark they rode" in paras, paras
    paras = pdf2epub._drop_caps(["THE SNOW", "T", "HE second Mrs. Ryder was a"])  # a real drop cap still joins
    assert "THE second Mrs. Ryder was a" in paras, paras


def page_end_hyphen():
    """A word split at the page foot ("com-" / "pany") whose faint hyphen Drive read as "com.":
    the picture says hyphen, so the word joins and the paragraph goes on (davehasl19, Tales of
    Terror 11-26). A real full stop at the foot, before a lowercase page, stays a full stop."""
    def doc(last):
        d = pymupdf.open()
        for words in (["She", "had", "been", "chartered", "by", "a", "Glasgow", last], ["pany,", "and", "was"]):
            art = pymupdf.open()
            ap = art.new_page(width=320, height=520)
            ap.insert_text((30, 480), " ".join(words), fontsize=11, fontname="tiro")
            png = ap.get_pixmap(dpi=200).tobytes("png")
            pg = d.new_page(width=320, height=520)
            pg.insert_image(pg.rect, stream=png)
            pg.insert_text((30, 480), " ".join(words), fontsize=11, fontname="tiro", render_mode=3)
        return d
    nxt = "TALES OF TERROR\npany, and was then loading up at the West Quay."
    d = doc("com-")
    got = pdf2epub._page_end_hyphen(d[0], "She had been chartered by a Glasgow com.", nxt)
    assert got.endswith("Glasgow com-"), got
    paras = [t for ch in pdf2epub.ocr_chapters(["STORY\n" + got, nxt.split("\n", 1)[1]]) for k, t in ch if k == "p"]
    assert any("Glasgow company, and was" in t for t in paras), paras
    d = doc("men.")
    got = pdf2epub._page_end_hyphen(d[0], "She had been chartered by a Glasgow men.", nxt)
    assert got.endswith("Glasgow men."), got
    print("ok page_end_hyphen")


def lone_words():
    """Justified type leaves wide gaps after a full stop; Drive cut the word before or after the gap
    into a block of its own and printed it after the paragraph: "the whole busi- The woman ..."
    then "ness." alone, and "Three" alone before "'You may well ... true, weeks after" (davehasl19,
    Tales of Terror 11-28). The old layer has the words in order, so a lone word goes back between
    the two words it sits between there. A short line that really is its own paragraph stays."""
    lines = ["doctor, there is something uncanny about the whole busi-",
             "ness. The woman is an unnatural woman. She is a she-",
             "devil. And from my heart I pity and sorrow for my poor boy.'",
             "'Good heavens, you don't say so !'",
             "'You may well look surprised, but it's true. Three",
             "weeks after our marriage Jack and I were at Wiesbaden.",
             "'Yes.'", "upon me. upon me, and then he left."]
    d = pymupdf.open()
    pg = d.new_page(width=420, height=520)
    for k, ln in enumerate(lines):
        pg.insert_text((30, 40 + k * 14), ln, fontsize=9, render_mode=3)
    drive = ("doctor, there is something uncanny about the whole busi- The woman is an unnatural woman. "
             "She is a she- devil. And from my heart I pity and sorrow for my poor boy.'\n\nness.\n\n"
             "'Good heavens, you don't say so !'\n\nThree\n\n"
             "'You may well look surprised, but it's true, weeks after our marriage Jack and I were at Wiesbaden.\n\n"
             "'Yes.'\n\nupon me. upon me, and then he left.")
    got = pdf2epub._lone_words(pg, drive)
    want = ("doctor, there is something uncanny about the whole busi- ness. The woman is an unnatural woman. "
            "She is a she- devil. And from my heart I pity and sorrow for my poor boy.'\n\n"
            "'Good heavens, you don't say so !'\n\n"
            "'You may well look surprised, but it's true, Three weeks after our marriage Jack and I were at Wiesbaden.\n\n"
            "'Yes.'\n\nupon me. upon me, and then he left.")
    assert got == want, got
    assert pdf2epub._lone_words(pg, want) == want  # already in place: nothing moves
    print("ok lone_words")

def lone_phrases():
    """A Century of Creepy Stories (davehasl19 12-07, The Apple Tree p. 183): the gap after
    "contracted." cut "'She went to the dress" (5 words) out of its line and the reader printed it
    two paragraphs later, so the EPUB read "Simon's manner contracted. / rehearsal," he said".
    Phrases of up to 8 words go back the same way lone words do; a line that sits in its own
    place ("Well, here we are; here we") stays."""
    lines = ["\u201cI don't think we're bad for a village,\u201d said Simon modestly,",
             "Simon's manner contracted. \u201cShe went to the dress",
             "rehearsal,\u201d he said quickly. \u201cDoesn't she act herself?\u201d",
             "\u201cI can't get her to try.... Well, here we are; here we",
             "are!\u201d Simon shouted, stamping across the terrace."]
    d = pymupdf.open()
    pg = d.new_page(width=420, height=520)
    for k, ln in enumerate(lines):
        pg.insert_text((30, 40 + k * 14), ln, fontsize=9, render_mode=3)
    drive = ("\u201cI don't think we're bad for a village,\u201d said Simon modestly,\n\n"
             "Simon's manner contracted.\n\nrehearsal,\u201d he said quickly. \u201cDoesn't she act herself?\u201d\n\n"
             "\u201cI can't get her to try.\n\n\u201cShe went to the dress\n\nWell, here we are; here we\n\n"
             "are!\u201d Simon shouted, stamping across the terrace.")
    got = pdf2epub._lone_words(pg, drive)
    want = ("\u201cI don't think we're bad for a village,\u201d said Simon modestly,\n\n"
            "Simon's manner contracted. \u201cShe went to the dress\n\nrehearsal,\u201d he said quickly. "
            "\u201cDoesn't she act herself?\u201d\n\n\u201cI can't get her to try.\n\nWell, here we are; here we\n\n"
            "are!\u201d Simon shouted, stamping across the terrace.")
    assert got == want, got
    assert pdf2epub._lone_words(pg, want) == want
    paras = [t for ch in pdf2epub.ocr_chapters(["THE APPLE TREE\n" + got]) for k, t in ch if k == "p"]
    assert any("contracted. \u201cShe went to the dress rehearsal,\u201d he said" in t for t in paras), paras
    d2 = pymupdf.open()  # never glued to a page number or running head (p. 523, p. 612)
    pg2 = d2.new_page(width=420, height=520)
    for k, ln in enumerate(["THE ROCKING-HORSE WINNER", "523", "She went away to town without saying more.",
                            "But in the afternoon Uncle Oscar appeared."]):
        pg2.insert_text((30, 40 + k * 14), ln, fontsize=9, render_mode=3)
    keep = ("THE ROCKING-HORSE WINNER\n\nShe went away to town without saying more.\n\n523\n\n"
            "But in the afternoon Uncle Oscar appeared.")
    assert pdf2epub._lone_words(pg2, keep) == keep, pdf2epub._lone_words(pg2, keep)
    cut = ['"Thy words are good; thy offering acceptable unto-', 'Her words were drowned in a great shout.']
    paras = [t for ch in pdf2epub.ocr_chapters(["THE TREE\n\nOnce more the drums beat in the night, and the people came.\n\n" + "\n\n".join(cut)]) for k, t in ch if k == "p"]
    assert all(c in paras for c in cut), paras  # speech cut off by a dash is not a broken word
    cut = ["A ship on fire-somewhere-", "He was almost certain she had said she was on fire."]
    paras = [t for ch in pdf2epub.ocr_chapters(["THE TREE\n\nOnce more the drums beat in the night, and the people came.\n\n"
                                                + "\n\n".join(cut)]) for k, t in ch if k == "p"]
    assert all(c in paras for c in cut), paras  # a compound-looking dash on the same page: not a page-end break
    sys.path.insert(0, str(Path(__file__).parent / "scripts"))
    import scan_order
    assert scan_order.out_of_order(pg.get_text(), drive) == ["\u201cShe went to the dress"], scan_order.out_of_order(pg.get_text(), drive)
    assert scan_order.out_of_order(pg.get_text(), want) == []
    print("ok lone_phrases")


def ai_first():
    """Layer scans: the AI reads first, up to AI_LAYER_PAGES and the day budget; Drive reads the rest
    and any page the AI fails (11-28). The AI's text is put in Drive's shape: a running head and its
    page number on one line become two, a heading block on single lines becomes paragraphs."""
    d = _layer_doc(n=4, ink=())
    calls = []
    def ai(img, lang):
        calls.append("ai")
        return None if len(calls) == 2 else "THE CAVE OF BLOOD 181\nX\nTHE STORY\n" + LINE + " ai."
    keep = (pdf2epub._sharp_page, pdf2epub._drive_page, pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH,
            pdf2epub.AI_LAYER_PAGES, pdf2epub.DRIVE_THREADS)
    try:
        pdf2epub._sharp_page, pdf2epub._drive_page = ai, lambda img, lang: LINE + " drive."
        pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH, pdf2epub.AI_LAYER_PAGES = "k", "r", 3
        pdf2epub.DRIVE_THREADS = 1
        got = [t for t, _ in pdf2epub.layer_scan_pages(d, "en", "", paid=True)]
    finally:
        (pdf2epub._sharp_page, pdf2epub._drive_page, pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH,
         pdf2epub.AI_LAYER_PAGES, pdf2epub.DRIVE_THREADS) = keep
    assert got[0].startswith("THE CAVE OF BLOOD\n\n181\n\nX\n\nTHE STORY"), got[0][:60]
    assert got[1].endswith("drive.") and got[2].endswith("ai.") and got[3].endswith("drive."), [g[-6:] for g in got]
    assert calls == ["ai"] * 3, calls  # page 4 is past AI_LAYER_PAGES: Drive only
    day, pdf2epub.AI_DAY_PAGES = pdf2epub.AI_DAY_PAGES, 5
    try:
        pdf2epub._AI_DAY.update(d="", n=0)
        assert [pdf2epub._ai_reserve(3), pdf2epub._ai_reserve(3), pdf2epub._ai_reserve(3)] == [3, 2, 0]
    finally:
        pdf2epub.AI_DAY_PAGES = day
    print("ok ai_first")


def anthology_groups():
    """A Century of Creepy Stories (davehasl19 12-01): contents grouped by author over 5 pages
    ("viii CONTENTS PAGE" heads the later ones, leaders are spaced dots, pages run past 999), each
    author on a page of its own that lists its stories, running heads misread ("B. ONE"), one
    author page read as a single line, and two authors with a story of the same name. Authors are
    parts, their stories nest under them in the contents, the list lines open nothing."""
    import zipfile
    body = "It was a dark night and the wind howled about the old house on the moor for hours. " * 6
    pages = [
        "CONTENTS\n\nPAGE\n\nANNA ONE\n\nTHE SNOW . . . . . . . . 15\n\nTHE TARN . . . . . . 25\n\n"
        "BERT TWO\n\nTHE STRANGER . . . . . . . 1125\n\nvii",
        "viii CONTENTS PAGE\n\nBERT TWOS\n\nTHE COSY ROOM . . . . . . 1140\n\n"
        "DORA FOUR\n\nTHE STRANGER . . . . . . . 1165\n\nOPENING THE DOOR . . . . 1170",
        "ANNA ONE\n\nThe Snow\n\nThe Tarn\n\nAnna One, the famous novelist, wrote many books about the hills.",
        "THE SNOW\n\nTHE second Mrs. Ryder was not easily frightened. " + body,
        "16\n\nANNA ONE\n\n" + body,
        "THE TARN\n\n" + body,
        "26\n\nANAA ONE\n\n" + body,
        "BERT TWO\n\nThe Stranger\n\nBert Two was a soldier and a journalist in the west.",
        "THE STRANGER\n\n" + body,
        "1126\n\nB. TWO\n\n" + body,
        "BERT TWOS The Cosy Room\n\nBert Twos wrote ghost stories for thirty years in London.",
        "THE COSY ROOM\n\n" + body,
        "DORA FOUR\n\nThe Stranger\n\nOpening the Door\n\nDora Four lived in Kent all her life.",
        "THE STRANGER\n\n" + body,
        "THE STRANGER 1167 the house was quiet again and she slept. " + body,
        "OPENING THE DOOR\n\n" + body,
    ] + ["DORA FOUR\n\n" + body] * 4
    chs = pdf2epub.ocr_chapters(pages)
    heads = [(k, t) for ch in chs for k, t in ch if k in ("h1", "part")]
    want = [("part", "ANNA ONE"), ("h1", "THE SNOW"), ("h1", "THE TARN"), ("part", "BERT TWO"),
            ("h1", "THE STRANGER"), ("part", "BERT TWOS"), ("h1", "THE COSY ROOM"), ("part", "DORA FOUR"),
            ("h1", "THE STRANGER"), ("h1", "OPENING THE DOOR")]
    assert heads == want, heads
    text = " ".join(t for ch in chs for k, t in ch if k == "p")
    assert "The Cosy Room" in text and "the house was quiet again" in text and "1167" not in text, text[:200]
    z = zipfile.ZipFile(io.BytesIO(pdf2epub.build_epub(chs, "Anthology", "", "en")))
    nav = z.read([n for n in z.namelist() if n.endswith("nav.xhtml")][0]).decode()
    assert re.search(r"DORA FOUR</a>\s*<ol>\s*<li>\s*<a[^>]*>THE STRANGER</a>\s*</li>\s*<li>\s*<a[^>]*>OPENING THE DOOR", nav), nav
    # Drive reads the contents in columns: titles, then the page numbers in a block of their own;
    # the authors' own pages (name, then its stories' titles) still say who the authors are
    drive = ["CONTENTS\n\nPAGE\n\nANNA ONE\n\nTHE SNOW\n\nTHE TARN\n\nBERT TWO\n\nTHE STRANGER\n\n15\n\n25\n\n1125",
             "viii\n\nCONTENTS\n\nBERT TWOS\n\nTHE COSY ROOM\n\nDORA FOUR\n\nTHE STRANGER\n\nOPENING THE DOOR\n\n1140\n\n1165 1170"]
    chs = pdf2epub.ocr_chapters(drive + pages[2:])
    assert [(k, t) for ch in chs for k, t in ch if k in ("h1", "part")] == want
    print("ok anthology_groups")


def blank_page_unread():
    """A blank leaf is not sent to the AI: it made up a page of text for one (davehasl19 12-01)."""
    d = _layer_doc(n=2, ink=())
    d.new_page(width=320, height=520)
    calls = []
    def ai(img, lang):
        calls.append(1)
        return "The following is a list of the most common types of errors."
    keep = (pdf2epub._sharp_page, pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH, pdf2epub.DRIVE_THREADS)
    try:
        pdf2epub._sharp_page = ai
        pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH, pdf2epub.DRIVE_THREADS = "k", "", 1
        pdf2epub._AI_DAY.update(d="", n=0)
        got = [t for t, _ in pdf2epub.layer_scan_pages(d, "en", "", paid=True)]
    finally:
        pdf2epub._sharp_page, pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH, pdf2epub.DRIVE_THREADS = keep
    assert got[2] == "" and len(calls) == 2, (got, calls)
    # a portrait plate has ink, so it is read; the model's "no text here" answer is no text, and
    # Drive is not asked to read the face as letters
    drove = []
    reply = {"n": 0}
    def ai2(img, lang):
        reply["n"] += 1
        return "" if reply["n"] == 1 else LINE + " ai."
    keep = (pdf2epub._sharp_page, pdf2epub._drive_page, pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH,
            pdf2epub.DRIVE_THREADS)
    try:
        pdf2epub._sharp_page, pdf2epub._drive_page = ai2, lambda img, lang: drove.append(1) or "drive junk"
        pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH, pdf2epub.DRIVE_THREADS = "k", "r", 1
        pdf2epub._AI_DAY.update(d="", n=0)
        got = [t for t, _ in pdf2epub.layer_scan_pages(_layer_doc(n=2, ink=()), "en", "", paid=True)]
    finally:
        (pdf2epub._sharp_page, pdf2epub._drive_page, pdf2epub.OPENROUTER_KEY, pdf2epub.DRIVE_REFRESH,
         pdf2epub.DRIVE_THREADS) = keep
    assert got[0] == "" and got[1].endswith("ai.") and not drove, (got, drove)
    assert all(pdf2epub.AI_NO_TEXT.search(r) for r in (
        "This page contains no printed text.", "There is no printed text on this page.",
        "I cannot transcribe any text from this image because it is completely blank.",
        "The following is a list of the most common types of errors that occur in the transcription process:",
        "The following is a list of the most common types of questions that are asked in the context of"))
    assert not pdf2epub.AI_NO_TEXT.search("The page was blank, she said, and the following night")
    # a portrait plate read as a loop of unread marks is no text; a page with a few [?] words is text
    keep = (pdf2epub.OPENROUTER_KEY, pdf2epub.urllib.request.urlopen)
    def reply(text):
        class R(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): pass
        return lambda *a, **k: R(json.dumps({"choices": [{"message": {"content": text}}]}).encode())
    try:
        pdf2epub.OPENROUTER_KEY = "k"
        pdf2epub.urllib.request.urlopen = reply("The list of the " + "[?] " * 400)
        loop = pdf2epub._sharp_page(b"img", "en")
        pdf2epub.urllib.request.urlopen = reply("He read the [?] letter twice. " * 30)
        some = pdf2epub._sharp_page(b"img", "en")
    finally:
        pdf2epub.OPENROUTER_KEY, pdf2epub.urllib.request.urlopen = keep
    assert loop == "" and some.startswith("He read"), (loop[:40], some[:40])
    print("ok blank_page_unread")


def dave_feedback():
    """Century of Creepy Stories, Dave's read (12-05): made-up AI pages, paper-stain 'pictures',
    a running head after a misread page number."""
    layer = "seriously of the possibility some day too when she is groping her way through that other world " * 3
    real = "seriously; of the possibility some day, too-when she is groping her way through that other world " * 3
    made = "The following is a list of the principal officers of the United States, with the dates of " \
           "their appointment, and the duration of their service. PRESIDENTS. George Washington, of Virginia"
    assert not pdf2epub._made_up(real, layer) and pdf2epub._made_up(made, "ve Minis Yo auiine oan wedinont ae bh dees wrsagerey rorkgey Bias atte sate Fedele")
    assert pdf2epub._made_up(made * 2, "")  # an empty layer and a long page: still made up
    assert not pdf2epub._made_up("A CENTURY OF CREEPY STORIES Made and Printed in Great Britain", "")  # too short to judge
    import pymupdf
    from PIL import Image
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.draw_rect(pymupdf.Rect(0, 0, 400, 600), color=None, fill=(0.85, 0.78, 0.65))  # yellowed paper
    rnd = __import__("random").Random(1)
    photo = Image.new("L", (120, 120))
    photo.putdata([rnd.choice((20, 120, 230)) for _ in range(120 * 120)])
    buf = io.BytesIO(); photo.save(buf, "PNG")
    page.insert_image(pymupdf.Rect(150, 200, 270, 320), stream=buf.getvalue())
    assert pdf2epub._flat_region(page, pymupdf.Rect(0, 450, 160, 600))  # a stain at the page foot
    assert not pdf2epub._flat_region(page, pymupdf.Rect(150, 200, 270, 320))  # a photo
    assert pdf2epub._strip_used_head("9c L. P. HARTLEY", ["L. P. HARTLEY"]) == ""
    assert pdf2epub._strip_used_head("1930 was a dry year", ["L. P. HARTLEY"]) is None
    body = "He was proud of himself. At last he had done what he meant to do, and he turned up " * 5
    pages = pdf2epub._drop_signatures([body + "\n\nB", "the collar of his coat. " * 10,
                                       "Flavia Richardson is well-known as a writer.\n\nD*",
                                       body + "\n\n137\n\nE*", body + "\n\nV", "The silence extended. " * 10,
                                       body + "\n\nX", "into nothingness. " * 10])
    assert pages[0] == body.rstrip() and pages[2].endswith("writer.") and pages[3] == body.rstrip(), pages[:4]
    assert pages[4].endswith("V") and pages[6] == body.rstrip(), pages[4:]  # V before a new sentence: a numeral
    print("ok dave_feedback")


def layer_drop_caps():
    """davehasl19, A Century of Creepy Stories v2 (12-08): the ABBYY layer keeps a story's drop cap
    as a line of its own; the reader's text lost it ("HIS thing"), misplaced it ("CNOLONEL",
    "'N 1779") or spaced it ("A S Foster"). "A"/"I" are words: "A / MAN stepped" stays two words.
    A title starting with the same word is not the story's first line ("THE STRANGER" / "HE flat")."""
    L = lambda cap, line: "THE STORY\n" + cap + "\n" + line + "\nmore text on the page"
    cases = [(L("T", "HIS thing is so rare"), "TITLE\n\nHIS thing is so rare", "TITLE\n\nTHIS thing is so rare"),
             (L("C", "OLONEL CHARTRES DANE"), "TITLE\n\nCNOLONEL CHARTRES DANE", "TITLE\n\nCOLONEL CHARTRES DANE"),
             (L("I", "N 1779, the year"), "TITLE\n\n'N 1779, the year", "TITLE\n\nIN 1779, the year"),
             (L("A", "S Foster moved"), "TITLE\n\nA S Foster moved", "TITLE\n\nAS Foster moved"),
             (L("M", "R. BUNSTABLE\u2019S book-shop"), "TITLE\n\nR. BUNSTABLE'S book-shop", "TITLE\n\nMR. BUNSTABLE'S book-shop"),
             (L("T", "HE flat lay deadly"), "THE STRANGER\n\nHE flat lay deadly", "THE STRANGER\n\nTHE flat lay deadly"),
             (L("A", "MAN stepped out"), "TITLE\n\nMAN stepped out", "TITLE\n\nMAN stepped out"),
             (L("T", "HE second Mrs. Ryder"), "TITLE\n\nTHE second Mrs. Ryder", "TITLE\n\nTHE second Mrs. Ryder"),
             ("THE STORY\ni\nW\nITH one foot", "TITLE\n\nWITH one foot", "TITLE\n\nWITH one foot")]
    for layer, said, want in cases:
        got = pdf2epub._fix_caps(said, pdf2epub._layer_caps(layer))
        assert got == want, (layer[:30], got)
    print("ok layer_drop_caps")


def colour_book():
    """Syaqir 12-12 (365 Stories and Rhymes): black text printed on purple pictures lost letters to
    the pen cleaner ("An  hat was  hen their"). A colour book keeps every pixel; a pen book still
    gets its ink painted out."""
    d = pymupdf.open()
    for i in range(6):
        art = pymupdf.open()
        ap = art.new_page(width=320, height=520)
        ap.draw_rect(ap.rect, fill=(0.75, 0.6, 0.9))  # purple page, as in the book
        ap.draw_circle((160, 380), 90, fill=(0.2, 0.4, 0.9))
        for k in range(8):
            ap.insert_text((30, 60 + k * 26), LINE[:44], fontsize=11)
        png = ap.get_pixmap(dpi=150).tobytes("png")
        pg = d.new_page(width=320, height=520)
        pg.insert_image(pg.rect, stream=png)
        for k in range(8):
            pg.insert_text((30, 60 + k * 26), LINE[:44], fontsize=11, render_mode=3)
    assert pdf2epub._colour_book(d), "purple picture book not seen as colour print"
    assert not pdf2epub._colour_book(_layer_doc(n=6, ink=(1, 3))), "pen-marked book taken for colour print"

    def dark(img):
        pix = pymupdf.Pixmap(img)
        return sum(1 for k in range(0, len(pix.samples), pix.n) if pix.samples[k] < 90)

    kept, inked = pdf2epub._strip_pen(d[0], True)
    stripped, _ = pdf2epub._strip_pen(d[0])
    assert not inked, "colour print counted as pen ink"
    assert dark(kept) > dark(stripped) * 1.1, (dark(kept), dark(stripped))

    seen = []
    pages = pdf2epub.layer_scan_pages(d, "en", "", drive=lambda img, lang: seen.append(dark(img)) or LINE)
    assert len(pages) == 6 and min(seen) >= dark(kept) * 0.9, (seen, dark(kept))
    print("ok colour_book")


if __name__ == "__main__":
    colour_book()
    layer_drop_caps()
    dave_feedback()
    anthology_groups()
    blank_page_unread()
    ai_first()
    lone_words()
    lone_phrases()
    page_end_hyphen()
    anthology_contents()
    reread()
    chapters()
    chapter_running_head()
    contents_page_chapters()
    untitled_front_name()
    scan_cover_page()
    text_pdf_cover()
    layer_scan_photos()
    preview_contents_page()
    contents_heading_not_first()
    drive_drop_caps()
    front_matter_and_caps_title()
