"""Give joined letters back to fonts whose text map names only their first letter.

ponytail (Unidentified_Snail 12-17, The Complete History of the Black Death, 550k words): the PDF draws
"Th", "fi", "fl", "ff", "ffi", "ffl" as one glyph each, and its text layer calls that glyph plain "T" or
"f". We wrote "Te", "Tis", "frst", "feas" 13,400 times. app._lig_map can't see it: it looks for junk
characters, and "T" is not junk.

Nothing is spell-checked: a book may misspell on purpose. What is decided is one letter shape per font,
from the font itself, and then it holds for every place that shape is drawn:
  1. the glyph's own name ("T_h", "f_f_i"), or
  2. its width: the shape is as wide as T+h or f+i, where a real "T" or "f" is not; fi and fl are about
     equally wide, so the words that use the shape pick between them.
The PDF's text map is corrected before anything reads the text, so headings, contents and the junk-page
checks all see the right words. A file without the fault is returned untouched.
"""
import re
from collections import Counter, defaultdict

import pymupdf

LIGS = ("ffi", "ffl", "ff", "fi", "fl")
NAMED = re.compile(r"^([A-Za-z](?:_[A-Za-z]){1,3})(?:\.\w+)?$")
# what follows "T" when the h is gone: "Te", "Tis", "Tey". Real words on T ("To", "Two", "Table") are not here
TH_TAIL = re.compile(r"(?:e|is|ey|ere|eir|em|en|ese|at|an|us|ose|ough|rough|ree|ird|ink|ing|ings|ose|ursday|omas)(?![A-Za-z])")
# ponytail (corpus run 12-17): a font with one f shape has nothing to compare its width with, and "soft", "of"
# came out "sofft", "off" in three healthy files (also where a scan program calls capital F "f"). There only whole dictionary words count, and not these
PLAIN = {"of", "if", "f"}
PUA = 0xF0000  # plane 15: no book's own private codes (U+E000-F8FF) can clash with the probe


def _val(doc, xref, key):
    """The text of a dictionary value, following one reference."""
    kind, v = doc.xref_get_key(xref, key)
    if kind == "xref":
        return doc.xref_object(int(v.split()[0]), compressed=True)
    return "" if kind == "null" else v


def _cmap(data: str):
    """{code: text} and the code length in bytes from a ToUnicode stream."""
    out, size = {}, 1

    def txt(h):
        h = re.sub(r"\s", "", h)
        return bytes.fromhex(h.zfill(-(-len(h) // 4) * 4)).decode("utf-16-be", "replace")

    m = re.search(r"begincodespacerange\s*<\s*([0-9A-Fa-f]+)\s*>", data)
    if m:
        size = max(1, len(m.group(1)) // 2)
    # in file order: a later row for the same code wins, as it does in the PDF reader
    for kind, sec in re.findall(r"beginbf(char|range)(.*?)endbf", data, re.S):
        if kind == "char":
            for a, b in re.findall(r"<\s*([0-9A-Fa-f]+)\s*>\s*<\s*([0-9A-Fa-f\s]+)>", sec):
                out[int(a, 16)] = txt(b)
            continue
        for a, b, one, arr in re.findall(
                r"<\s*([0-9A-Fa-f]+)\s*>\s*<\s*([0-9A-Fa-f]+)\s*>\s*(?:<\s*([0-9A-Fa-f\s]+)>|\[(.*?)\])", sec, re.S):
            lo, hi = int(a, 16), int(b, 16)
            if hi - lo > 0xFFFF:
                continue
            if one:
                t = txt(one)
                for k in range(hi - lo + 1):
                    if t and ord(t[-1]) + k < 0x110000:
                        out[lo + k] = t[:-1] + chr(ord(t[-1]) + k)
            else:
                for k, h in enumerate(re.findall(r"<\s*([0-9A-Fa-f\s]+)>", arr)):
                    out[lo + k] = txt(h)
    return out, size


def _names(doc, xref):
    """{code: glyph name} from a simple font's /Differences."""
    m = re.search(r"/Differences\s*\[(.*?)\]", _val(doc, xref, "Encoding"), re.S)
    out, code = {}, 0
    for tok in re.findall(r"/[^\s/\[\]]+|\d+", m.group(1) if m else ""):
        if tok[0] == "/":
            out[code] = tok[1:]
            code += 1
        else:
            code = int(tok)
    return out


def _widths(doc, xref, sub):
    """{code: width}; {} when the font does not say."""
    num = r"-?\d*\.?\d+"
    if sub != "Type0":
        first, arr = _val(doc, xref, "FirstChar"), _val(doc, xref, "Widths")
        if not first or not arr:
            return {}
        return {int(first) + k: float(w) for k, w in enumerate(re.findall(num, arr))}
    if "Identity" not in _val(doc, xref, "Encoding"):
        return {}  # the code is not the glyph's number there, so /W can't be looked up
    desc = _val(doc, xref, "DescendantFonts").strip()
    ref = re.match(r"\[?\s*(\d+) 0 R", desc)
    # (bench31 fcm200: the descendant font may stand inline, "[<</Type/Font ... /W 76 0 R>>]")
    desc = doc.xref_object(int(ref.group(1)), compressed=True) if ref else desc
    m = re.search(r"/W\s*(?:(\d+) 0 R|(?=\[))", desc)
    if not m:
        return {}
    if m.group(1):
        arr = doc.xref_object(int(m.group(1)), compressed=True)
    else:
        depth, end = 0, m.end()
        for end in range(m.end(), len(desc)):
            depth += {"[": 1, "]": -1}.get(desc[end], 0)
            if not depth:
                break
        arr = desc[m.end():end + 1]
    arr = re.sub(r"(\d+) 0 R", lambda r: doc.xref_object(int(r.group(1)), compressed=True), arr)
    toks, out, k = re.findall(rf"\[|\]|{num}", arr.strip()[1:-1]), {}, 0
    while k < len(toks):
        if toks[k] in "[]":
            k += 1
        elif k + 1 < len(toks) and toks[k + 1] == "[":
            c, k = int(float(toks[k])), k + 2
            while k < len(toks) and toks[k] != "]":
                out[c] = float(toks[k])
                c, k = c + 1, k + 1
            k += 1
        elif k + 2 < len(toks):
            lo, hi = int(float(toks[k])), int(float(toks[k + 1]))
            if hi - lo <= 0xFFFF and toks[k + 2] not in "[]":
                out.update((c, float(toks[k + 2])) for c in range(lo, hi + 1))
            k += 3
        else:
            break
    return out


def _wide(cmap, width):
    """{code: ligatures as wide as that shape} for shapes called "T" or "f" that are too wide to be one."""
    w = {}
    for c, t in cmap.items():
        if len(t) == 1 and width.get(c, 0) > 0:
            w.setdefault(t, []).append((width[c], c))
    low = {t: min(v)[0] for t, v in w.items()}
    h, i, l = low.get("h"), low.get("i"), low.get("l")
    if i and h and i > 0.9 * h:
        return {}  # typewriter face: every shape is equally wide
    out = {}
    near = lambda got, want: 0.8 <= got / want <= 1.15
    for wd, c in w.get("T", []):
        T = low["T"]
        if (wd > 1.3 * T and (not h or near(wd, T + h))) or (h and wd >= 1.6 * h):
            out[c] = ("Th",)
    plain = [wd for wd, _ in w.get("f", []) if not h or wd < 0.8 * h]
    f = min(plain) if plain else (0.6 * h if h else None)
    for wd, c in w.get("f", []):
        if not f or wd < 1.3 * f:
            continue
        want = {"ff": 2 * f, "fi": i and f + i, "fl": l and f + l, "ffi": i and 2 * f + i, "ffl": l and 2 * f + l}
        fits = tuple(g for g in LIGS if not want[g] or near(wd, want[g]))
        if fits:
            out[c] = fits
    return out


def _two_cases(cmap, width):
    """FineReader (creepy-v2) calls a capital "F" "f" when it read the line in small letters, so a wide "f"
    there is a capital: h, n, o have a second, wider shape too."""
    n = 0
    for ch in "hnoae":
        w = [width[c] for c, t in cmap.items() if t == ch and width.get(c)]
        n += len(w) > 1 and max(w) > 1.2 * min(w)
    return n >= 2


def _patched(doc, changes):
    """A copy of doc whose fonts read code -> text as given: {xref: (code size, {code: text})}."""
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    for xref, (size, codes) in changes.items():
        rows = "".join(f"<{c:0{size * 2}X}> <{t.encode('utf-16-be').hex().upper()}>\n" for c, t in codes.items())
        # bfchar sections hold at most 100 rows; a font has a handful of ligatures
        add = f"{len(codes)} beginbfchar\n{rows}endbfchar\nendcmap"
        kind, v = doc.xref_get_key(xref, "ToUnicode")
        old = doc.xref_stream(int(v.split()[0])).decode("latin-1") if kind == "xref" else (
            "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapType 2 def\n"
            "1 begincodespacerange\n<00> <FF>\nendcodespacerange\nendcmap\nend\nend")
        new = doc.get_new_xref()  # its own map: two fonts may share one
        doc.update_object(new, "<<>>")
        doc.update_stream(new, old.replace("endcmap", add, 1).encode("latin-1"))
        doc.xref_set_key(xref, "ToUnicode", f"{new} 0 R")
    return pymupdf.open(stream=doc.tobytes(), filetype="pdf")


def _word(t, k):
    """The letters left and right of position k, accents included."""
    return re.search(r"[^\W\d_]*$", t[max(0, k - 30):k]).group(), re.match(r"[^\W\d_]*", t[k + 1:k + 31]).group()


def find(doc, keys, words=frozenset()) -> dict:
    """{font xref: (code size, {code: ligature})} for the shapes the text layer cuts to one letter.
    keys: app.LIG_KEYS, the "<2 before>|lig|<2 after>" windows of dictionary words; words: app.LIG_WORDS."""
    pages, fonts = defaultdict(set), {}
    for p in range(len(doc)):
        for f in doc.get_page_fonts(p):
            pages[f[0]].add(p)
            fonts[f[0]] = f
    fix, ask, strict = {}, {}, set()
    for x, f in fonts.items():
        if f[2] == "Type3" or not x:  # (x 0: a font written straight into the page, seen in a Google Books PDF)
            continue
        kind, v = doc.xref_get_key(x, "ToUnicode")
        cmap, size = {}, 1
        if kind == "xref" and doc.xref_is_stream(int(v.split()[0])):
            cmap, size = _cmap(doc.xref_stream(int(v.split()[0])).decode("latin-1"))
        if f[2] != "Type0":
            for c, n in _names(doc, x).items():
                m = NAMED.match(n)
                if m and (cmap.get(c) == n[0] or not cmap and not re.match(r"f_[fil](_[il])?$", n)):
                    # (without a map MuPDF knows f_i, f_f_l itself, and reads T_h as "T")
                    fix.setdefault(x, (size, {}))[1][c] = m.group(1).replace("_", "")
        if cmap:
            width = _widths(doc, x, f[2])
            for c, fits in _wide(cmap, width).items():
                if c not in fix.get(x, (0, {}))[1]:
                    ask.setdefault(x, (size, {}))[1][c] = fits
                    if sum(t == cmap[c] for t in cmap.values()) == 1 or _two_cases(cmap, width):
                        strict.add((x, c))
    if not ask:
        return fix
    # draw every doubtful shape as a letter of its own, and read which words it stands in
    probe, owner = {}, {}
    for x, (size, codes) in ask.items():
        for c in codes:
            ch = chr(PUA + len(owner))
            owner[ch] = (x, c)
            probe.setdefault(x, (size, {}))[1][c] = ch
    seen, votes = Counter(), defaultdict(Counter)
    pdoc = _patched(doc, probe)
    for p in sorted(set().union(*(pages[x] for x in ask))):
        t = pdoc[p].get_text()
        for m in re.finditer("[\U000F0000-\U000FFFFD]", t):
            ch, k = m.group(), m.start()
            if ch not in owner:
                continue
            seen[ch] += 1
            x, c = owner[ch]
            if ask[x][1][c] == ("Th",):
                votes[ch]["Th"] += bool(TH_TAIL.match(t, k + 1))
                continue
            l, r = _word(t, k)
            if not (l + r).isascii() or not l + r:
                continue  # a legacy Telugu font, a lone "f": says nothing about English ligatures
            l, r = l.lower(), r.lower()
            for g in ask[x][1][c]:
                if (x, c) in strict:
                    votes[ch][g] += l + g + r in words and l + "f" + r not in PLAIN
                else:
                    votes[ch][g] += (("^" if len(l) < 2 else "") + l[-2:] + "|" + g + "|" + r[:2]
                                     + ("$" if len(r) < 2 else "")) in keys
    pdoc.close()
    for ch, n in seen.items():
        x, c = owner[ch]
        fits = ask[x][1][c]
        best = votes[ch].most_common(2)
        if not best:
            continue
        g, v = best[0]
        clear = len(best) < 2 or v > best[1][1]
        # the width already says "not one letter"; a shape seen once or twice in a heading font may stand
        # only in names ("Thompson"), so there one possible reading is enough
        if v >= 0.4 * n and v and clear or n < 5 and len(fits) == 1 and (x, c) not in strict:
            fix.setdefault(x, (ask[x][0], {}))[1][c] = g
    return fix


def repair(doc, keys, words=frozenset()):
    """doc with its ligatures readable: the same object when nothing is wrong, or when anything fails."""
    try:
        fix = find(doc, keys, words)
        if not fix:
            return doc
        new = _patched(doc, fix)
        if len(new) != len(doc):
            return doc
        print("ligfix:", {x: codes for x, (_, codes) in fix.items()}, flush=True)
        doc.close()
        return new
    except Exception as e:
        print(f"ligfix: {type(e).__name__}: {str(e)[:120]}", flush=True)
        return doc


# words that exist only when a ligature lost its tail; "fed", "fat", "Ten", "of" are words and stay out
LOST = re.compile(r"\b(?:Te|Tis|Tey|Tere|Tese|frst|fnd|fnal|fve|diferent|efect|ofce|specifc|signifcant|difcult|refect)\b")
KEPT = re.compile(r"\b(?:The|This|They|There|These|first|find|final|five|different|effect|office|specific|significant|difficult|reflect)\b")


def lost_letters(text: str) -> bool:
    """The finished book still reads "Te frst": the fault in a form repair() does not know. Log only."""
    n = len(LOST.findall(text))
    return n >= 10 and n > 0.2 * len(KEPT.findall(text))
