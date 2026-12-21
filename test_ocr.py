"""Self-check: synthetic scan PDF (image only, no text layer) -> OCR path -> epub with chapters and maps.
Run: python3 test_ocr.py"""
import io
import zipfile
import pymupdf
from app import ocr_doc, ocr_chapters, build_epub, _blocks, _scan_figures


def make_scan() -> bytes:
    src = pymupdf.open()
    p = src.new_page(width=612, height=792)
    p.insert_text((72, 100), "Chapter 1", fontsize=24)
    for i in range(22):
        p.insert_text((72, 140 + i * 20),
                      "The quick brown fox jumps over the lazy dog.", fontsize=12)

    m = src.new_page(width=612, height=792)
    for i in range(8):
        m.draw_line((72, 120 + i * 60), (372, 120 + i * 60))
        m.draw_line((72 + i * 43, 120), (72 + i * 43, 540))
    m.insert_text((150, 220), "Map label inside figure", fontsize=6)
    m.insert_text((72, 600), "Map 1 A test map", fontsize=9)

    q = src.new_page(width=612, height=792)
    q.insert_text((72, 100), "Chapter 2", fontsize=24)
    for i in range(10):
        q.insert_text((72, 140 + i * 20),
                      "The quick brown fox jumps over the lazy dog.", fontsize=12)

    scan = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=300)
        sp = scan.new_page(width=page.rect.width, height=page.rect.height)
        sp.insert_image(sp.rect, stream=pix.tobytes("png"))
    return scan.tobytes()


def main():
    doc = pymupdf.open(stream=make_scan(), filetype="pdf")
    assert not list(_blocks(doc)), "fake scan must have no text layer"

    pages = ocr_doc(doc, layout=True)
    assert pages, "tesseract missing"
    texts = [t for t, _ in pages]
    text = "\n".join(texts)
    assert "quick brown fox" in text.lower(), f"OCR text bad: {text[:200]}"

    figs = _scan_figures(doc, pages)
    assert len(figs) == 1, f"expected one map page, got {[(len(t), round(c, 3)) for t, c in pages]}"

    chapters = ocr_chapters(texts, figs)
    heads = [t for ch in chapters for k, t in ch if k == "h1"]
    assert any("chapter 1" in h.lower() for h in heads), f"no chapter 1: {chapters}"
    assert any("chapter 2" in h.lower() for h in heads), f"no chapter 2: {chapters}"
    imgs = [t for ch in chapters for k, t in ch if k == "img"]
    assert len(imgs) == 1 and imgs[0][0][:4] == b"\x89PNG", "scan map not rasterised"
    assert all("Map 1" not in t and "Map label" not in t
               for ch in chapters for k, t in ch if k != "img"), "map text leaked into prose"

    data = build_epub(chapters, "t", "a")
    assert data[:2] == b"PK", "not an epub zip"
    z = zipfile.ZipFile(io.BytesIO(data))
    assert any(n.endswith("fig1.png") for n in z.namelist()), "map missing from epub"
    z.close()
    doc.close()
    print("ok — headings:", heads, "figures:", len(imgs))


def heads_with_misread_numbers():
    """11-10 Telugu novel: "మాయ 77" headers whose page number OCR misread as letters stayed in."""
    from app import ocr_chapters
    body = "ఒక చిన్న గ్రామంలో ఒక రైతు ఉండేవాడు. అతను ప్రతి రోజు పొలానికి వెళ్ళేవాడు."
    nums = ["7", "డే", "ర్\u200c1", "9", "క్\u200c", "11", "డ9", "13"]
    pages = [f"మాయ {n}\n\n{body} {i}" for i, n in enumerate(nums)]
    text = " ".join(t for ch in ocr_chapters(pages) for k, t in ch)
    assert "మాయ" not in text, text[:200]
    assert text.count("గ్రామంలో") == len(nums), "body text was dropped with the headers"
    # a short line that only starts some pages is dialogue, not a header
    talk = [f"“అంటే?” అన్నాడు\n\n{body}" if i % 4 == 0 else body for i in range(8)]
    assert "అంటే" in " ".join(t for ch in ocr_chapters(talk) for k, t in ch), "dialogue dropped as a header"
    print("ok — misread running heads dropped")


def clean_layer_page_kept():
    """A real-text page (English copyright page) in an OCR'd book keeps its own text."""
    from app import _clean_layer
    d = pymupdf.open()
    d.new_page().insert_textbox(pymupdf.Rect(72, 72, 520, 400),
        "SURYADEVARA RAM MOHANA RAO\nPublished by Test Press, Hyderabad 500 096\nFirst edition 2019", fontsize=12)
    got = _clean_layer(d[0])
    assert got and "Test Press" in got[0], got
    img = pymupdf.open()  # a scan page with a stamp keeps going to OCR
    pg = img.new_page()
    pg.insert_image(pg.rect, stream=d[0].get_pixmap(dpi=72).tobytes("png"))
    pg.insert_text((72, 820), "Downloaded from somelibrary.org on 2026-11-10 by a reader", fontsize=7)
    assert _clean_layer(pg) is None, "a scanned page with a stamp skipped OCR"
    print("ok — clean text pages keep their layer")


def mixed_page_second_pass():
    """A page printed half in English inside a Telugu book (cover, web links) read with the
    Telugu model alone came out as "111౮1 & 4018010" junk (11-10)."""
    css = ('@font-face {font-family: tel; src: url("Telugu MN.ttc");} body {font-family: tel; font-size: 15px;}')
    src = pymupdf.open().new_page()
    src.insert_text((72, 90), "For My eBooks : www.example.com", fontsize=16)
    src.insert_text((72, 120), "For My Web Magazine Serials : www.gotelugu.com", fontsize=16)
    src.insert_htmlbox(pymupdf.Rect(72, 160, 520, 400), "<p>ఒక చిన్న గ్రామంలో ఒక రైతు ఉండేవాడు.</p>",
                       css=css, archive=pymupdf.Archive("/System/Library/Fonts/Supplemental"))
    d = pymupdf.open()
    pg = d.new_page()
    pg.insert_image(pg.rect, stream=src.get_pixmap(dpi=150).tobytes("png"))
    text = ocr_doc(d, lang="tel")[0]
    assert "www.example.com" in text and "గ్రామంలో" in text, text
    print("ok — mixed English/Telugu page reads both")


def library_sample_rules():
    """11-10 library sample (18 Telugu books and magazines): paragraph rules on OCR text."""
    from app import ocr_chapters, _no_language, pdf_toc
    rows = lambda pages: [(k, t) for ch in ocr_chapters(pages) for k, t in ch]
    body = "ఆ రోజు ఉదయం అతను పొలానికి వెళ్ళాడు. సాయంత్రం ఇంటికి వచ్చాడు."
    # a stray Latin capital in Telugu text is not an ALL CAPS heading
    r = rows([f"{body} SHY ఇంకా కొంచెం."])
    assert all(k == "p" for k, _ in r), r
    # a lone "|" from a column rule is not a paragraph
    assert "|" not in [t for _, t in rows([f"{body}\n\n|\n\n( |\n\n{body}"])]
    # running head with mangled page numbers and brackets: dropped by its repeated words
    nums = ["C48)", "G27)", "52", "(౩", "C22)", "61", "G75)", "80"]
    text = " ".join(t for _, t in rows([f"[38 కాలిబర్‌ {n}\n\n{body}" for n in nums]))
    assert "కాలిబర్" not in text and text.count("పొలానికి") == len(nums), text[:200]
    # a story collection: numbered short titles become chapters
    titles = ["1. ఆ కిటికీ", "2. అమ్మకూచి", "3. రాత్రి వేళ", "4. వర్షం"]
    heads = [t for k, t in rows([f"{x}\n\n{body}" for x in titles]) if k == "h1"]
    assert heads == titles, heads
    # but one numbered line in prose stays a paragraph
    assert all(k == "p" for k, _ in rows([f"1. ఒకటే వాక్యం\n\n{body}"]))
    # ASCII-mapped old fonts read as no language; real prose does
    assert _no_language("NSRV Ligi xqsLi NRPLi ÌÁÕÁ LiÂÁ Fnmsi " * 40)
    assert not _no_language("It was the best of times, it was the worst of times, and the city slept. " * 20)
    assert not _no_language("Der Hund und die Katze sind nicht da, aber das Haus ist groß und alt. " * 20)
    # merged PDFs keep the file name as the bookmark
    d = pymupdf.open(); d.new_page(); d.set_toc([[1, "38CaliberStoriesPart2.pdf", 1]])
    assert pdf_toc(d) == {0: "38CaliberStoriesPart2"}, pdf_toc(d)
    # second batch of the sample: contents lines, native-digit junk, page-list bookmarks
    from app import _mixed_share, _clean_layer, _garbled
    toc_page = ["01. గతించని గతం 18\n\n02. పాపఫలం 44\n\n03. కథ ముగింపు 75\n\n" + body]
    assert all(k == "p" for k, _ in rows(toc_page)), rows(toc_page)
    junk = rows([f"{body}\n\n౬౧.౦) ౧-౧ ౫:7 ఇ ౫౨-౧౨-౨ --\n\n{body}"])
    assert not any("౫౨" in t for _, t in junk), junk
    d = pymupdf.open()
    for i in range(60):
        d.new_page()
    d.set_toc([[1, f"Cinema Rangam_1958_02_{i:03d}", i + 1] for i in range(60)])
    assert pdf_toc(d) == {}, "a bookmark per page is a page list, not chapters"
    assert _mixed_share("6l$ssa I 6;aqg6c{F%a6€e5 € Eeg erde)ErdocsEf,D r gdroqdssootS " * 20) > 0.25
    assert _mixed_share("The year was 1990 and the U.S. economy can't wait, e.g. for COVID-19 data. " * 20) < 0.25
    t = pymupdf.open(); t.new_page().insert_text((72, 100), "చేస్ానానడు అజాఞనానిన " * 6, fontsize=11,
        fontfile="/System/Library/Fonts/Supplemental/Telugu MN.ttc", fontname="tel")
    assert _clean_layer(t[0]) is None, "a Telugu text layer must not skip OCR"
    print("ok — library sample paragraph rules")


def magazine_page_rules():
    """11-11: English ad lines in a Telugu magazine are not chapters; textured pages retry blurred;
    a 33-inch page (300dpi scan saved at 72dpi) is not rendered at 6700px."""
    import app
    tel = "దర్శకుడు కుటుంబంలోని తల్లి వంటి వాడైతే, నిర్మాత తండ్రి వంటి వాడు. " * 8
    rows = [r for ch in ocr_chapters([tel + "\n\nMITSUBISHI PAPER MILLS LTD.\n\n" + tel] * 3) for r in ch]
    assert not any(k == "h1" for k, _ in rows), "English caps ad became a chapter in a Telugu book"
    eng = "The quick brown fox jumps over the lazy dog again and again. " * 8
    rows = [r for ch in ocr_chapters([eng + "\n\nTHE LONG WINTER\n\n" + eng] * 3) for r in ch]
    assert any(k == "h1" for k, _ in rows), "caps heading lost in an English book"
    big = pymupdf.open(); big.new_page(width=2406, height=2902)
    assert app._ocr_dpi(big[0]) * 2902 / 72 <= app.OCR_MAX_PX + 72
    a4 = pymupdf.open(); a4.new_page(width=595, height=842)
    assert app._ocr_dpi(a4[0]) == app.OCR_DPI
    calls, real = [], app._tess
    def fake(png, w, h, lang="eng", conf=False):
        calls.append(png)
        if len(calls) == 1:
            return ("బం", 0.1, 50.0, [(0.05, 0.0, 0.96, 0.96)])
        return ("కూచోడం కాదు దర్శకుడు " * 50, 0.5, 70.0, [])
    app._tess = fake
    try:
        pm = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), 0)
        text, cov, pics, _ = app._tess_mixed(pm.tobytes("png"), 40, 40, "tel")
    finally:
        app._tess = real
    assert len(calls) == 2 and "దర్శకుడు" in text and pics == [], "page read as one picture was not retried"
    # spine shadow: a word-free block over a column of read words is text, not a picture
    col = [(100, 100 + 30 * k, 400, 125 + 30 * k) for k in range(20)]
    assert app._covers_text(80, 80, 420, 720, col), "text column kept as a picture"
    assert not app._covers_text(500, 80, 900, 720, col), "real picture next to text dropped"
    assert not app._covers_text(80, 80, 900, 720, col[:2]), "picture with a caption dropped"
    # old typefaces: ra-vattu read as "(" or "|"; real brackets stay
    for a, b in [("(పాణి", "ప్రాణి"), ("(ప్రజలు", "ప్రజలు"), ("విశ్వామి(త్రుడు", "విశ్వామిత్రుడు"), ("(శీ", "శ్రీ"),
                 ("|శ్రమల", "శ్రమల"), ("(స్తీ", "స్త్రీ"), ("కామేశ్వ(ర్రావు.", "కామేశ్వర్రావు."),
                 ("అతను (రాముడు) వచ్చాడు", "అతను (రాముడు) వచ్చాడు"), ("ఆమె (నవ్వుతూ అంది)", "ఆమె (నవ్వుతూ అంది)"),
                 ("(1945)", "(1945)")]:
        assert app._fix_vattu(a) == b, (a, app._fix_vattu(a))
    # Tamil (12-21): ZWNJ after pulli dropped, ந read as ௩ or ங fixed by shape; real digits and ங்க stay
    for a, b in [("நல்\u200cகல்\u200c", "நல்கல்"), ("௩ல்கான்", "நல்கான்"), ("பண்௩லம்", "பண்நலம்"),
                 ("குடைஙிழல்", "குடைநிழல்"), ("தங்கம்", "தங்கம்"), ("அங்ஙனம்", "அங்ஙனம்"), ("௩ ௧௯", "௩ ௧௯")]:
        assert app._fix_tamil(a) == b, (a, app._fix_tamil(a))
    # a tesseract timeout retries once instead of returning an empty page (11-11)
    import subprocess as sp
    real_run, calls2 = sp.run, []
    def slow_once(cmd, **kw):
        calls2.append(kw.get("timeout"))
        assert kw["env"]["OMP_THREAD_LIMIT"] == "1"
        if len(calls2) == 1:
            raise sp.TimeoutExpired(cmd, kw.get("timeout"))
        return real_run(cmd, **kw)
    sp.run = slow_once
    try:
        pm = pymupdf.open(); pg = pm.new_page(width=300, height=120)
        pg.insert_text((10, 60), "The quick brown fox jumps.", fontsize=16)
        pix = pg.get_pixmap(dpi=150)
        text = app._tess(pix.tobytes("png"), pix.width, pix.height)[0]
    finally:
        sp.run = real_run
    assert len(calls2) == 2 and "quick" in text, (calls2, text)
    # a running head that lands mid-page (Drive OCR column order) is still dropped
    body = "గుణనిధి చంద్రుణ్ణి పిలకరించి కుటుంబ పరిస్థితి గురించి కవిత్వం చెప్పాడు. " * 4
    pages = [f"చందమామ\n\n{body}\n\nజూలై 2004\n\n{body}\n\nజూలై 2004" for _ in range(6)]
    pages[2] = f"{body}\n\nజూలై 2004\n\n{body}"
    rows = [t for ch in ocr_chapters(pages) for k, t in ch if k == "p"]
    assert not any("జూలై" in r for r in rows), "mid-page footer kept"
    print("ok — magazine page rules")


def telugu_story_book():
    """ysvsr 11-25, Humourology 1/3: a Telugu story book printed as two-page spreads. The contents
    page is headed "కథా సూచిక" (or not at all: "ఇందులో ..."), numbers sit on their own line, each
    story opens mid-page and every page foot says "story title  page"."""
    from app import ocr_chapters
    body = "ఒక చిన్న గ్రామంలో ఒక రైతు ఉండేవాడు. అతను ప్రతి రోజు పొలానికి వెళ్ళేవాడు. అక్కడ చాలా పని ఉంది."
    titles = ["దొంగలొస్తున్నారు", "శంకర్ దాదా జిందాబాద్", "కరాటే చదువులు", "వరుడు కావలెను",
              "క్రికెట్! క్రికెట్!", "నిరాహార దీక్ష", "బంద్ - 1999"]
    for head in ("కథా సూచిక", "ఇందులో ..."):
        toc = [head] + [x for n, t in enumerate(titles, 1) for x in (f"{n}.", t, str(5 + 20 * n))]
        toc += ["232", "హ్యూమారాలజీ"]  # the facing page's foot under the last page number: no entry
        pages = ["\n\n".join(toc)]
        for t in titles:
            for k in range(3):  # story opens under the last story's long text, then two page feet
                pages.append("\n\n".join([body, t, body] if k == 0 else [body, f"{t} {40 + k}", body]))
        chs = ocr_chapters(pages)
        heads = [t for ch in chs for k, t in ch if k == "h1"]
        assert heads == titles, (head, heads)
        text = " ".join(t for ch in chs for k, t in ch if k == "p")
        assert "41" not in text and "42" not in text, "page foot kept as text"
        assert "హ్యూమారాలజీ" not in heads
    print("ok — Telugu story book: contents order opens each story, page feet dropped")


def telugu_cut_paragraphs():
    """ysvsr 11-25, Villain: Telugu has no lowercase, so a sentence cut by the line end never rejoined
    ("చెప్పింది దేవిక జాకెట్టు" / "వేసుకుంటూ."), and "చుట్టు -కున్న" kept its line-break hyphen."""
    from app import ocr_chapters
    page = ("చెప్పింది దేవిక జాకెట్టు\n\nవేసుకుంటూ.\n\n“ఏమిటి?” అడిగాడు.\n\n"
            "వంటికి చుట్టు -కున్న టవల్తో వచ్చింది. ఆమె నవ్వింది - అతను చూశాడు.")
    other = "అక్కడ చాలా పని ఉంది. రైతు పొలానికి వెళ్ళాడు."  # different pages: a repeated top line is a head
    paras = [t for ch in ocr_chapters([page, other, other + " మళ్ళీ."]) for k, t in ch if k == "p"]
    assert paras[0] == "చెప్పింది దేవిక జాకెట్టు వేసుకుంటూ.", paras[:3]
    assert paras[1] == "“ఏమిటి?” అడిగాడు.", "a quote opens its own paragraph"
    assert "చుట్టుకున్న" in paras[2] and "నవ్వింది - అతను" in paras[2], paras[2]
    echo = ocr_chapters(["Edition :\n\n" * 8 + "అక్కడ చాలా పని ఉంది.", other, other + " మళ్ళీ."])
    assert [t for ch in echo for k, t in ch if k == "p"].count("Edition :") == 1, "echoed line kept 8 times"
    print("ok — Telugu paragraphs cut by the line end rejoin")


def spread_mid_heads():
    """ysvsr 11-25, Villain: two book pages per scan; the right page's head "విలన్" sat mid-text on
    every page and stayed in the book 40 times. Short dialogue that repeats is kept."""
    from app import ocr_chapters
    body = "అతను ప్రతి రోజు పొలానికి వెళ్ళేవాడు. అక్కడ చాలా పని ఉంది."
    pages = [f"{2*i} మల్లాది వెంకట కృష్ణమూర్తి\n\n{body} {i}\n\nవిలన్\n\n“అవును.”\n\n{body} రెండు {i}"
             for i in range(12)]
    paras = [t for ch in ocr_chapters(pages) for k, t in ch if k == "p"]
    assert not any(p.strip() == "విలన్" for p in paras), paras[:6]
    assert sum(p == "“అవును.”" for p in paras) == 12, "repeated dialogue dropped as a head"
    print("ok — spread heads mid-page dropped")


def big_chapter_split():
    """ysvsr 11-25: a Telugu scan with no chapter titles was ONE 830k-character xhtml file and showed as
    2 blank pages. Files stay under ~80k characters; an untitled book lists each file in the contents."""
    import re as _re
    from app import build_epub, FILE_CHARS
    para = "అతను ప్రతి రోజు పొలానికి వెళ్ళేవాడు. " * 20
    for named in (False, True):
        rows = ([("h1", "నరుడు")] if named else []) + [("p", para)] * (FILE_CHARS * 5 // len(para))
        z = zipfile.ZipFile(io.BytesIO(build_epub([rows], "నరుడు", "", "te")))
        files = [n for n in z.namelist() if _re.match(r"EPUB/ch\d+\.xhtml", n)]
        assert len(files) >= 4 and all(z.getinfo(n).file_size < 300_000 for n in files), files
        nav = _re.findall(r"<a [^>]*>(.*?)</a>", z.read("EPUB/nav.xhtml").decode())
        assert len(nav) == (1 if named else len(files)), nav
        assert sum(z.read(n).decode().count("<p>") for n in files) == len(rows) - named, "paragraphs lost"
    print("ok — big chapters split into small files")


if __name__ == "__main__":
    main()
    telugu_story_book()
    telugu_cut_paragraphs()
    spread_mid_heads()
    big_chapter_split()
    heads_with_misread_numbers()
    clean_layer_page_kept()
    mixed_page_second_pass()
    library_sample_rules()
    magazine_page_rules()
