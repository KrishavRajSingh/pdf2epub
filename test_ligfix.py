"""Ligatures whose text layer says only "T" or "f" (Snail 12-17: "Te Black Death", "frst", "feas") come
back whole, decided per font shape; plain T and f, small books and healthy files stay as they are.
Run: python3 test_ligfix.py"""
import re

import pymupdf
import app
import ligfix

FONT = "/System/Library/Fonts/Supplemental/Georgia.ttf"
F = pymupdf.Font(fontfile=FONT)
W = lambda s: sum(F.glyph_advance(ord(c)) for c in s)
# Georgia has no Th: any glyph about as wide as T+h stands in for one, only its width and map matter
TH = next(c for c in "ЊЉЮЖЩM" if 0.85 <= W(c) / W("Th") <= 1.1)
LINES = ["The fleas first reached the office in Florence. This was",
         "different: they found five officers, and the staff offered",
         "a fine figure of the flour. There is often a flaw in it. Two",
         "Tartars of Tabriz told Tom that fifty flies left for Africa.",
         "They suffered a difficult affliction; the final effect was fierce."]


def draw(lines, th=TH):
    for a, b in (("ffi", "ﬃ"), ("ffl", "ﬄ"), ("ff", "ﬀ"), ("fi", "ﬁ"), ("fl", "ﬂ"), ("Th", th)):
        lines = [x.replace(a, b) for x in lines]
    return lines


def xrefs(doc, key):
    return [(x, int(doc.xref_get_key(x, key)[1].split()[0])) for x in range(1, doc.xref_length())
            if doc.xref_get_key(x, key)[0] == "xref"]


def broken(lines, pages=1):
    """A PDF drawn with ligature glyphs, its map cut to the first letter."""
    doc = pymupdf.open()
    for _ in range(pages):
        p = doc.new_page(width=420, height=300)
        p.insert_font(fontname="G", fontfile=FONT)
        p.insert_text((20, 80), "\n".join(draw(lines)), fontname="G", fontsize=11, lineheight=1.4)
    x, tu = xrefs(doc, "ToUnicode")[0]
    cmap, size = ligfix._cmap(doc.xref_stream(tu).decode("latin-1"))
    cut = {ord(TH): "T", **{0xFB00 + k: "f" for k in range(5)}}
    change = {c: cut[ord(t)] for c, t in cmap.items() if len(t) == 1 and ord(t) in cut}
    return ligfix._patched(doc, {x: (size, change)})


def fixed(doc):
    return ligfix.repair(doc, app.LIG_KEYS, app.LIG_WORDS)


def two_byte():
    doc = broken(LINES, 3)
    raw = doc[0].get_text()
    assert "Te feas frst" in raw and "ofce" in raw and "diferent" in raw, raw
    out = fixed(doc)
    for p in out:
        assert p.get_text().split() == " ".join(LINES).split(), p.get_text()


def inline_descendant():
    """The descendant font written inside the font itself (bench31 fcm200)."""
    doc = broken(LINES)
    x = xrefs(doc, "ToUnicode")[0][0]
    d = int(re.search(r"(\d+) 0 R", doc.xref_get_key(x, "DescendantFonts")[1]).group(1))
    doc.xref_set_key(x, "DescendantFonts", "[" + doc.xref_object(d, compressed=True) + "]")
    out = fixed(pymupdf.open(stream=doc.tobytes(), filetype="pdf"))
    assert out[0].get_text().split() == " ".join(LINES).split(), out[0].get_text()


def heading_only():
    # a heading font that draws the shape once or twice has few words to go by
    out = fixed(broken(["The Return of the Black Death"]))
    assert "The Return" in out[0].get_text(), out[0].get_text()
    out = fixed(broken(["Thompson and Theophanes", "The Third"]))
    assert "Thompson and Theophanes" in out[0].get_text(), out[0].get_text()


def one_byte(differences, tounicode):
    """A simple font: codes 1-5 are ligatures, letters are themselves."""
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 72), "x", fontname="tiro")
    fx = p.get_fonts()[0][0]
    tiro = pymupdf.Font("tiro")
    adv = lambda s: round(1000 * sum(tiro.glyph_advance(ord(c)) for c in s))
    ligs = ["Th", "fi", "ffi", "fl", "ff"]
    widths = [0] + [int(adv(g) * 0.95) for g in ligs] + [0] * 26 + [adv(chr(c)) for c in range(32, 127)]
    names = " ".join("/" + "_".join(g) for g in ligs) if differences else "/T/f/f/f/f"
    doc.xref_set_key(fx, "Encoding", f"<</Type/Encoding/BaseEncoding/WinAnsiEncoding/Differences[1{names}]>>")
    doc.xref_set_key(fx, "FirstChar", "0")
    doc.xref_set_key(fx, "LastChar", "126")
    doc.xref_set_key(fx, "Widths", "[" + " ".join(map(str, widths)) + "]")
    body = "\n".join(LINES)
    for k, g in sorted(enumerate(ligs, 1), key=lambda kv: -len(kv[1])):
        body = body.replace(g, chr(k))
    ops = "BT /tiro 10 Tf 12 TL 40 700 Td " + " ".join(f"({ln}) Tj T*" for ln in body.split("\n")) + " ET"
    doc.update_stream(p.get_contents()[0], ops.encode("latin-1"))
    if tounicode:
        rows = "".join(f"<{c:02X}> <{ord(t):04X}>\n" for c, t in zip(range(1, 6), "Tffff"))
        x = doc.get_new_xref()
        doc.update_object(x, "<<>>")
        doc.update_stream(x, ("begincmap\n1 begincodespacerange\n<00> <FF>\nendcodespacerange\n5 beginbfchar\n" + rows +
                              "endbfchar\n1 beginbfrange\n<20> <7E> <0020>\nendbfrange\nendcmap").encode())
        doc.xref_set_key(fx, "ToUnicode", f"{x} 0 R")
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    norm = lambda d: d[0].get_text().translate(app.PRESENTATION_LIGS).split()
    assert "Te" in norm(doc), norm(doc)
    out = norm(fixed(doc))
    assert out == " ".join(LINES).split(), (differences, tounicode, out)


def untouched():
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_font(fontname="G", fontfile=FONT)
    p.insert_text((40, 80), "\n".join(LINES + ["Te Deum, Tis Pity, of if for off"]), fontname="G", fontsize=10)
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    assert fixed(doc) is doc, "a healthy map must not be rewritten"
    # typewriter face: f is as wide as h there
    doc = pymupdf.open()
    doc.new_page().insert_text((40, 80), "\n".join(LINES), fontname="cour", fontsize=10)
    assert fixed(doc) is doc
    # a wide shape that stands where a real T does ("Tabriz", "To") is a wide T, not Th
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_font(fontname="G", fontfile=FONT)
    p.insert_text((40, 80), "\n".join(f"{TH}o {TH}abriz {TH}wo {TH}ime Ta h i l f" for _ in range(4)), fontname="G", fontsize=10)
    x, tu = xrefs(doc, "ToUnicode")[0]
    cmap, size = ligfix._cmap(doc.xref_stream(tu).decode("latin-1"))
    doc = ligfix._patched(doc, {x: (size, {c: "T" for c, t in cmap.items() if t == TH})})
    assert "To Tabriz Two Time" in fixed(doc)[0].get_text(), fixed(doc)[0].get_text()


def lone_shape():
    # one f shape in the font, drawn wide: "soft", "of" are whole words and must stay (corpus run 12-17)
    for text in ("soft of after if half", "ofÒ fÒ çf"):
        doc = pymupdf.open()
        p = doc.new_page()
        p.insert_font(fontname="G", fontfile=FONT)
        p.insert_text((40, 80), text.replace("f", "ﬁ") + " h i l", fontname="G", fontsize=10)
        x, tu = xrefs(doc, "ToUnicode")[0]
        cmap, size = ligfix._cmap(doc.xref_stream(tu).decode("latin-1"))
        doc = ligfix._patched(doc, {x: (size, {c: "f" if t == "ﬁ" else "q" for c, t in cmap.items() if t in ("ﬁ", "f")})})
        assert fixed(doc) is doc, fixed(doc)[0].get_text()


def alarm():
    assert ligfix.lost_letters("Te frst of the feas. Tis was diferent. " * 10)
    assert not ligfix.lost_letters("The first of the fleas. This was different. " * 10 + "Te Deum")


def chain():
    """One "south-east-" / "ern" must not cut "-eastern" in the rest of the book."""
    app._HY.seen, app._HY.chain = app.Counter(), set()
    ps = [app._join(["the plague came to south-east-", "ern England and to plague-in-", "fected villages, not to fly-as-", "species"]),
          "Eastern trade. The eastern ports of north-eastern Italy. An infected rat, a plague-infected house."]
    out = " ".join(t for ch in app._rehyphen([[("p", t) for t in ps]]) for _, t in ch)
    assert "south-eastern England" in out and "north-eastern Italy" in out, out
    assert out.count("plague-infected") == 2 and "fly-as-species" in out, out


if __name__ == "__main__":
    two_byte()
    inline_descendant()
    heading_only()
    for d, t in ((True, False), (True, True), (False, True)):
        one_byte(d, t)
    untouched()
    lone_shape()
    alarm()
    chain()
    print("ok: ligatures keep all their letters, healthy files untouched")
