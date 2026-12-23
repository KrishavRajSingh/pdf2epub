"""How a scanned page looks, kept for the EPUB: big set-off titles, centred lines, verse line breaks and
indents, ink that is no text (as a picture), italics.

(anotherlevl 12-23, Silver by Matthew Remski, a 402-page photo scan) "the formatting that breaks up the text and
makes it more readable should be preserved better than it is." The scan route kept Tesseract's words and threw
away where they stood. Nothing here reads or changes a word: measure() runs per page beside Tesseract on its word
boxes and the page image, finish() runs once all pages are in and compares each page with the book's own body text.
"""
import re
from collections import Counter

import numpy as np
from PIL import Image

BREAK = "\u2028"  # a line break kept inside a paragraph (app.VERSE_BREAK)
CELL = 8  # pixels per cell of the ink map
SURE = 70  # a line Tesseract read with this mean confidence is text
SHEARS = np.tan(np.radians(np.array([0, 3, 5, 7, 9, 11, 13, 15])))
FIG = "\u27e6fig %d\u27e7"  # app.FIG_MARK


def med(v, default=0.0):
    v = sorted(v)
    return v[len(v) // 2] if v else default


def _core(w: str) -> str:
    return re.sub(r"[\W_]", "", w.lower())


def _size(w) -> float:
    """The type size a word box stands for: its height, set right for letters with no tops or tails."""
    t = w[5]
    up, down = bool(re.search(r"[A-Zbdfhklt\d]", t)), bool(re.search(r"[gjpqyQ]", t))
    return (w[3] - w[1]) / (1.0 if up and down else .75 if up or down else .52)


def _slant(a) -> float | None:
    """How much better the word's strokes line up when leaned back 3-15 degrees than as they stand (log)."""
    lo, hi = np.percentile(a, 20), np.percentile(a, 97)
    if hi - lo < 25:
        return None
    a = np.clip((a - lo) / (hi - lo), 0, 1)
    ys, xs = np.nonzero(a > .35)
    if len(ys) < 40:
        return None
    v, score = a[ys, xs], []
    for t in SHEARS:
        x = np.rint(xs + ys * t).astype(int)
        p = np.bincount(x - x.min(), v)
        score.append(float((np.diff(p) ** 2).sum()) + 1e-6)
    return float(np.log(max(score[1:]) / score[0]))


def _paper(g):
    """The paper's own grey round each spot: a photographed page is darker towards the spine."""
    H, W = g.shape
    t = 48
    hh, ww = max(1, H // t), max(1, W // t)
    if H < t or W < t:
        return np.full_like(g, np.percentile(g, 80))
    tiles = np.percentile(g[:hh * t, :ww * t].reshape(hh, t, ww, t).transpose(0, 2, 1, 3).reshape(hh, ww, -1), 80, axis=2)
    return np.asarray(Image.fromarray(tiles.astype(np.float32)).resize((W, H), Image.BILINEAR))


def flatten(img: Image.Image) -> Image.Image:
    """The page with its shadow taken out, for a second read."""
    g = np.asarray(img.convert("L"), dtype=np.float32)
    return Image.fromarray(np.clip(g / np.maximum(_paper(g), 1) * 235, 0, 255).astype(np.uint8))


def bars(rows: list) -> list:
    """An upright bar standing alone among English words is the word I ("Sweet queen, | will come"); a row with two
    or more bars is a table."""
    n = Counter(r[0] for r in rows if r[6] == "|")
    out = list(rows)
    for k, r in enumerate(rows):
        if r[6] == "|" and n[r[0]] == 1 and k + 1 < len(rows) and re.match(r"[a-z]{2}", rows[k + 1][6]) \
                and (rows[k + 1][0] == r[0] or k and rows[k - 1][0] == r[0]):
            out[k] = (*r[:6], "I")
    return out


def unread(m: dict) -> bool:
    """Ink away from the page's edges that no line accounts for, more than dust: words may have been missed."""
    w, h = m["w"], m["h"]
    return sum(b[4] for b in m["blobs"] if b[0] > .02 * w and b[2] < .98 * w and b[1] > .02 * h and b[3] < .98 * h) >= 900


def sure_words(rows: list) -> int:
    return sum(r[5] >= 60 and len(_core(r[6])) >= 2 for r in rows)


def _lettering(ln: dict, usual: float) -> bool:
    """Drawn letters: far bigger than the page's type and read as mostly capitals. A pen line under prose is tall too."""
    t = [c for c in _text(ln) if c.isalpha()]
    return med([_size(x) for x in ln["words"]]) >= 1.8 * usual and sum(c.isupper() for c in t) >= .4 * len(t)


def measure(rows: list, img: Image.Image) -> dict:
    """rows: (line key, left, top, width, height, confidence, word) in Tesseract's order. img: the page it read.
    {"w","h","lines":[{"x0","y0","x1","y1","conf","words":[(x0,y0,x1,y1,conf,text,slant)]}],"blobs":[(x0,y0,x1,y1,ink)]}"""
    g = np.asarray(img.convert("L"), dtype=np.float32)
    H, W = g.shape
    paper = _paper(g)
    dark = g < paper * .62
    lines, keyed = [], {}
    for key, x, y, w, h, c, word in rows:
        keyed.setdefault(key, []).append((x, y, x + w, y + h, c, word))
    for key, ws in keyed.items():
        ws.sort()
        out = []
        for x0, y0, x1, y1, c, word in ws:
            a = 255 - g[max(0, y0):y1, max(0, x0):x1]
            s = _slant(a) if a.size > 50 and c >= 30 and len(_core(word)) >= 2 else None
            out.append((x0, y0, x1, y1, c, word, s))
        lines.append({"key": key, "x0": out[0][0], "x1": max(w[2] for w in out), "y0": min(w[1] for w in out),
                      "y1": max(w[3] for w in out), "words": out,
                      "conf": sum(w[4] * len(w[5]) for w in out) / sum(len(w[5]) for w in out)})
    left = dark.copy()  # the ink no sure line accounts for
    usual = med([_size(x) for ln in lines if ln["conf"] >= 90 for x in ln["words"]] or [1e9])
    for ln in lines:
        if ln["conf"] >= (82 if _lettering(ln, usual) else SURE):  # half-read lettering is still ink to explain
            for x0, y0, x1, y1, c, word, _ in ln["words"]:
                left[max(0, y0 - 5):y1 + 6, max(0, x0 - 5):x1 + 6] = False
    gh, gw = H // CELL, W // CELL
    cells = left[:gh * CELL, :gw * CELL].reshape(gh, CELL, gw, CELL).sum(axis=(1, 3))
    on = {(int(r), int(c)) for r, c in zip(*np.nonzero(cells >= 5))}
    blobs = []
    while on:
        todo, seen = [on.pop()], []
        while todo:
            r, c = todo.pop()
            seen.append((r, c))
            for q in ((r + a, c + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
                if q in on:
                    on.remove(q)
                    todo.append(q)
        rs, cs = [r for r, _ in seen], [c for _, c in seen]
        blobs.append((min(cs) * CELL, min(rs) * CELL, (max(cs) + 1) * CELL, (max(rs) + 1) * CELL,
                      int(sum(cells[r, c] for r, c in seen))))
    return {"w": W, "h": H, "lines": lines, "blobs": blobs}


def _edge(lines: list, side: str, w: float):
    """x of the text column's edge at height y: a straight line through the wide lines' ends (photographed
    pages lean), without the first lines of paragraphs or the short last ones."""
    pts = [((ln["y0"] + ln["y1"]) / 2, ln[side]) for ln in lines]
    lo = med([x for _, x in pts])
    pts = [p for p in pts if abs(p[1] - lo) < .06 * w]
    for _ in range(3):
        if len(pts) < 4:
            break
        b, a = np.polyfit([p[0] for p in pts], [p[1] for p in pts], 1)
        near = [p for p in pts if (p[1] - a - b * p[0]) * (1 if side == "x0" else -1) < .008 * w]
        if len(near) == len(pts):
            return lambda y: a + b * y
        pts = near
    if len(pts) < 4:
        x = med([p[1] for p in pts], lo)
        return lambda y: x
    b, a = np.polyfit([p[0] for p in pts], [p[1] for p in pts], 1)
    return lambda y: a + b * y


def _mid(ln) -> float:
    return med([(w[1] + w[3]) / 2 for w in ln["words"]])


def _text(ln) -> str:
    return " ".join(w[5] for w in ln["words"])


def _frame(p: dict) -> dict | None:
    """The page's body text: column edges, type size, line pitch. None with too little prose to tell."""
    w = p["w"]
    wide = [ln for ln in p["lines"] if ln["conf"] >= SURE and len(ln["words"]) >= 6 and ln["x1"] - ln["x0"] >= .4 * w]
    if len(wide) < 6:
        return None
    full = sorted(ln["x1"] - ln["x0"] for ln in wide)[int(.8 * len(wide))]
    wide = [ln for ln in wide if ln["x1"] - ln["x0"] >= .9 * full]
    if len(wide) < 5:
        return None
    ys = sorted(map(_mid, wide))
    pitch = med([b - a for a, b in zip(ys, ys[1:]) if b - a > 5])
    return {"L": _edge(wide, "x0", w), "R": _edge(wide, "x1", w), "pitch": pitch,
            "size": med([_size(x) for ln in wide for x in ln["words"] if len(_core(x[5])) >= 3])}


def _running(pages: dict) -> set:
    """Letters of the lines that head or foot three pages or more ("Silver", "Matthew Remski")."""
    n = Counter()
    for p in pages.values():
        ls = sorted((ln for ln in p["lines"] if ln["conf"] >= 50), key=_mid)
        for k in {re.sub(r"[\W\d_]", "", _text(ln).lower()) for ln in ls[:1] + ls[-1:]}:
            n[k] += 1
    return {k for k, c in n.items() if k and c >= 3}


def _beside(a, b) -> bool:
    return min(a["y1"], b["y1"]) - max(a["y0"], b["y0"]) > .5 * min(a["y1"] - a["y0"], b["y1"] - b["y0"]) \
        and (a["x1"] < b["x0"] or b["x1"] < a["x0"])


def _columns(ls: list) -> bool:
    """Three or more lines standing side by side: columns, a timeline, a diagram."""
    return sum(_beside(a, b) for k, a in enumerate(ls) for b in ls[k + 1:]) >= 3


def _opens(a, b, f: dict, indent: float, new: bool) -> bool:
    """Does line b open a paragraph under line a? By the printed indent when it is plain, else as Tesseract said (new)."""
    W = f["R"](_mid(b)) - f["L"](_mid(b))
    la, lb = (a["x0"] - f["L"](_mid(a))) / W, (b["x0"] - f["L"](_mid(b))) / W
    t = _text(b)
    if a["conf"] < SURE or b["conf"] < SURE:
        return new
    if abs(la) < .3 * indent and .6 * indent < lb < 1.6 * indent and not t[:1].islower():
        return True
    if abs(lb) < .3 * indent and (f["R"](_mid(a)) - a["x1"]) / W < .03 and -.3 * indent < la < 1.6 * indent:
        return False  # a full line, and the next one starts at the margin
    return new


def _rule(b, f) -> bool:
    """A thin printed line at least half the column wide."""
    m = (b[1] + b[3]) / 2
    return b[3] - b[1] <= .7 * f["pitch"] and b[2] - b[0] >= .5 * (f["R"](m) - f["L"](m)) and b[4] < 9 * (b[2] - b[0])


def _odd(ln) -> bool:
    """A dotted row ("Asphaltum ....... 8 ounces") or l e t t e r s set apart, run together by the reader."""
    return ln["conf"] < 90 and bool(re.search(r"\.{4}", _text(ln))) \
        or any(len(_core(x[5])) >= 20 and not re.search(r"[-/\u2014@]|www", x[5]) for x in ln["words"])


def _with_odd(box: tuple, body: list, pitch: float) -> tuple:
    """An unread row's box with the like rows next to it, so a list or a stretched line is one picture."""
    x0, y0, x1, y1 = box
    todo = [ln for ln in body if _odd(ln)]
    while near := [ln for ln in todo if -pitch < ln["y0"] - y1 < .6 * pitch or -pitch < y0 - ln["y1"] < .6 * pitch]:
        x0, y0 = min(x0, *(ln["x0"] - 9 for ln in near)), min(y0, *(ln["y0"] - 5 for ln in near))
        x1, y1 = max(x1, *(ln["x1"] + 9 for ln in near)), max(y1, *(ln["y1"] + 5 for ln in near))
        todo = [ln for ln in todo if ln not in near]
    return max(0, x0), max(0, y0), x1, y1


def trim(m: dict, pic: tuple) -> tuple:
    """A photo box that cuts through a line of print ends short of it: the line is in the text."""
    a, b, c, d = pic
    for ln in m["lines"]:
        y0, y1 = ln["y0"] / m["h"], ln["y1"] / m["h"]
        if ln["conf"] >= 85 and len(_core(_text(ln))) >= 4 and ln["x0"] < c * m["w"] and ln["x1"] > a * m["w"]:
            if y0 < d < y1 + .004 and y0 - b > .5 * (d - b):
                d = y0 - .002
            elif y0 - .004 < b < y1 and d - y1 > .5 * (d - b):
                b = y1 + .002
    return a, b, c, d


def _pictures(p: dict, f: dict, body: list, line: bool = False, part: tuple = ()) -> tuple[list, bool]:
    """Boxes (pixels) of ink that is no readable line: lettering, handwriting, text in a spiral, a drawing.
    True with it when the drawing runs among the page's text, so the whole page is the picture."""
    w, h, pitch = p["w"], p["h"], f["pitch"]

    def huge(ln):
        return _lettering(ln, f["size"])

    def texty(ln):  # a poorly printed line of prose is still text; huge letters half read are lettering
        if huge(ln):
            return ln["conf"] >= 82
        return ln["conf"] >= SURE or ln["conf"] >= 45 and ln["y1"] - ln["y0"] < 1.6 * pitch \
            and sum(len(_core(x[5])) for x in ln["words"]) >= (3 if len(ln["words"]) >= 5 else 6) * len(ln["words"])

    text = [ln for ln in body if id(ln) not in part and texty(ln) and (len(ln["words"]) >= 3 or len(_core(_text(ln))) >= 7)]
    blobs = []
    for x0, y0, x1, y1, ink in p["blobs"]:
        m = (y0 + y1) / 2
        if x0 < .012 * w or x1 > .988 * w or y0 < .012 * h or y1 > .985 * h \
                or x0 < f["L"](m) - .05 * w or x1 > f["R"](m) + .05 * w or max(x1 - x0, y1 - y0) < .5 * pitch:
            continue
        if any(a * w - 9 <= x0 and b * h - 9 <= y0 and x1 <= c * w + 9 and y1 <= d * h + 9 for a, b, c, d in p.get("pics", ())):
            continue  # part of a photo Tesseract found
        blobs.append((x0, y0, x1, y1, ink))
    tall = [b for b in blobs if b[3] - b[1] >= .2 * h and b[4] >= 1500]
    if tall and _columns(text) and max(b[3] for b in tall) - min(b[1] for b in tall) >= .3 * h:
        return [(0, 0, w, h)], True
    blobs = [b for b in blobs if not _rule(b, f)]
    alone = [b for b in blobs if not any(min(b[3], ln["y1"]) - max(b[1], ln["y0"]) > .3 * min(b[3] - b[1], ln["y1"] - ln["y0"])
                                         for ln in text)]
    bands = []
    for b in sorted(alone, key=lambda b: b[1]):
        if bands and b[1] - max(q[3] for q in bands[-1]) <= .9 * pitch \
                and not any(max(q[3] for q in bands[-1]) <= _mid(ln) <= b[1] for ln in text):
            bands[-1].append(b)
        else:
            bands.append([b])
    out = []
    for bs in bands:
        x0, y0, x1, y1 = min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)
        ink, big = sum(b[4] for b in bs), max(b[3] - b[1] for b in bs)
        if line and y1 < .1 * h and big < 1.5 * f["size"]:
            continue  # a running head badly read
        if ink < 900 or not line and not (y1 - y0 >= 1.5 * pitch or big >= 1.5 * f["size"]):
            continue
        for ln in body:  # the part's number over its lettering
            if (re.fullmatch(r"[IVXLT]{1,5}|\d{1,2}", _text(ln)) or len(_text(ln)) <= 5 and huge(ln)) and -2 * pitch < _mid(ln) - (y0 if _mid(ln) < y0 else y1) < 2 * pitch:
                x0, y0, x1, y1 = min(x0, ln["x0"]), min(y0, ln["y0"]), max(x1, ln["x1"]), max(y1, ln["y1"])
        pad = .3 * pitch
        near = [ln for ln in text if ln["conf"] >= 85 and ln["x0"] < x1 and ln["x1"] > x0]  # its padding stops at print
        y0, y1 = max([0, y0 - pad] + [ln["y1"] + 1 for ln in near if ln["y1"] <= y0 + CELL + 2]), \
            min([h, y1 + pad] + [ln["y0"] - 1 for ln in near if ln["y0"] >= y1 - CELL - 2])
        if line and big < 1.5 * f["size"]:  # a line of type nobody could read: all its width, and none of its neighbours
            x0, x1 = min(x0, f["L"](y0)), max(x1, f["R"](y0))
            y0 = max([y0] + [ln["y1"] for ln in text if _mid(ln) < y0 + pad])
            y1 = min([y1] + [ln["y0"] for ln in text if _mid(ln) > y1 - pad])
        out.append((max(0, x0 - pad), y0, min(w, x1 + pad), y1))
    # the top of a spiral half read as a line of its own ("cre* out Menge,", Silver p. 23) is the picture's
    more = {id(ln) for ln in text if ln["conf"] < (90 if len(ln["words"]) <= 4 else 85) and any(
        ln["x0"] < x1 and ln["x1"] > x0 and ln["y0"] < y1 and ln["y1"] > y0 and y1 - y0 > 3 * pitch for x0, y0, x1, y1 in out)}
    out = [_with_odd(q, body, pitch) for q in out]
    if more:
        return _pictures(p, f, body, line, (*part, *more))
    for ln in body:  # ink that counted as read is in no blob: the box takes in the line itself
        for k, (x0, y0, x1, y1) in enumerate(out):
            if (id(ln) in part or ln["conf"] >= SURE and not texty(ln)) and ln["x0"] < x1 and ln["x1"] > x0 and ln["y0"] < y1 and ln["y1"] > y0:
                e = .12 * pitch
                out[k] = (max(0, min(x0, ln["x0"] - e)), max(0, min(y0, ln["y0"] - e)), min(w, max(x1, ln["x1"] + e)), min(h, max(y1, ln["y1"] + e)))
    return out, False


def _blocks(ls: list, f: dict) -> list:
    """Lines with no blank space between them. Bigger type is set with more space, so a title's lines hold together."""
    out, big = [], [med([_size(x) for x in ln["words"]]) / f["size"] for ln in ls]
    for n, ln in enumerate(ls):
        if out and _mid(ln) - _mid(out[-1][-1]) < 1.42 * f["pitch"] * max(1, min(big[n], big[n - 1], 2.5)):
            out[-1].append(ln)
        else:
            out.append([ln])
    return out


def _style(bl: list, f: dict, indent: float, first: bool, last: bool):
    """(kind, [lines], [indent in ems]) for a block set off from the prose, or None for prose."""
    W = max(1.0, f["R"](_mid(bl[0])) - f["L"](_mid(bl[0])))
    li = [(ln["x0"] - f["L"](_mid(ln))) / W for ln in bl]
    ri = [(f["R"](_mid(ln)) - ln["x1"]) / W for ln in bl]
    size = med([_size(x) for ln in bl for x in ln["words"]])
    texts = [_text(ln) for ln in bl]
    if all(abs(a - b) < .07 for a, b in zip(li, ri)) and max(li) > .07 and (len(bl) == 1 or max(li) - min(li) > .015):
        big = size >= 1.1 * f["size"]
        if not big:
            joined = [texts[0]]
            for k in range(len(bl) - 1):  # a line as wide as the column was broken by the column, not the author
                nxt = bl[k + 1]["words"][0]
                if (li[k] + ri[k]) * W > (nxt[2] - nxt[0]) + 1.5 * f["size"]:
                    joined.append(texts[k + 1])
                else:
                    joined[-1] += " " + texts[k + 1]
            texts = joined
        said = re.match("[\u201c\"]", texts[0]) and (len(texts) > 1 and re.match("[\u2014\u2013-]", texts[-1]) or len(bl) > 2)
        if big and len(bl) <= 5 and sum(map(len, texts)) <= 220 and not said:  # not a quote with its source
            return ("head", texts, [0] * len(bl))
        return ("center", texts, [0] * len(texts))
    if len(bl) < 2 or min(li) < (max(.03, 1.7 * indent) if first or last else max(.025, .75 * indent)):
        return None
    low = min(li)
    keep = []
    for k in range(len(bl) - 1):  # would the next line's first word have fitted? then the break is the author's
        nxt = bl[k + 1]["words"][0]
        room = f["R"](_mid(bl[k])) - (low * W if min(ri) > .6 * low else 0) - bl[k]["x1"]
        keep.append(room > (nxt[2] - nxt[0]) + .9 * f["size"])
    if not any(keep):
        return ("quote", [" ".join(texts)], [0])
    lines, ems = [texts[0]], [li[0]]
    for k, brk in enumerate(keep):
        if brk:
            lines.append(texts[k + 1])
            ems.append(li[k + 1])
        else:
            lines[-1] += " " + texts[k + 1]
    ems = [min(12, round((e - low) * W / (1.1 * f["size"]))) for e in ems]
    return ("verse", lines, ems)


def _italics(pages: dict, run: set) -> dict:
    """The ids of the word boxes set in italics. How far each word leans is compared with what its letters do when
    upright (an f or a 7 always leans a little), learned from this book; then a line of words is italic or not as
    a run, so one unclear short word goes with its neighbours."""
    abc = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    at = {c: k for k, c in enumerate(abc)}
    seq = {}
    for i, p in pages.items():
        ls = sorted(p["lines"], key=_mid)
        ends = {id(ln) for ln in ls[:1] + ls[-1:] if re.sub(r"[\W\d_]", "", _text(ln).lower()) in run}
        if _columns([ln for ln in ls if ln["conf"] >= SURE]):
            ls = p["lines"]  # as Tesseract read them, one column after the other
        seq[i] = [x for ln in ls for x in ln["words"] if id(ln) not in ends]
    fit = [x for ws in seq.values() for x in ws if x[6] is not None and x[4] >= 60 and any(c in at for c in x[5])]
    if len(fit) < 500:
        return set()

    def row(t):  # its letters, and its pairs of small letters ("ey", "ay": the tail of the y runs on)
        v = np.zeros(len(abc) + 1 + 676, dtype=np.float32)
        cs = [at[c] for c in t if c in at]
        for c in cs:
            v[c] += 1 / len(cs)
        for a, b in zip(cs, cs[1:]):
            if a < 26 and b < 26:
                v[len(abc) + 1 + 26 * a + b] += 1 / len(cs)
        v[len(abc)] = 1
        return v
    fit = fit[::-(-len(fit) // 16000)]
    X, y = np.array([row(x[5]) for x in fit]), np.array([x[6] for x in fit])
    pull, sd = np.ones(len(fit)), .05
    for _ in range(12):  # least absolute error: the italic words are few and must not bend the fit
        A = X * pull[:, None]
        w = np.linalg.solve(A.T @ X + .05 * np.eye(X.shape[1]), A.T @ y)
        r = np.abs(y - X @ w)
        sd = max(.03, 1.48 * float(np.median(r)))
        pull = 1 / np.maximum(r / sd, .5)
    lean = lambda x: x[6] - float(row(x[5]) @ w)
    own = {}  # a short word whose every print leans alike ("way", "very") is upright so; one with two kinds is not
    for ws in seq.values():
        for x in ws:
            if x[6] is not None and len(_core(x[5])) <= 5 and any(c in at for c in x[5]):
                own.setdefault(re.sub(r"\W", "", x[5]), []).append(lean(x))
    own = {t: med(v) for t, v in own.items() if len(v) >= 8 and np.percentile(v, 85) - np.percentile(v, 15) < 7 * sd}
    caps = lambda x: len(_core(x[5])) > 1 and x[5].upper() == x[5] and any(c.isalpha() for c in x[5])

    def alone(ws, k, z):
        """One word between upright ones is italic only when it leans clearly, more so if its letters are slanted
        strokes anyway (cozy, waxy); a number, or a capital word among capitals, never."""
        t = _core(ws[k][5])
        if not any(c.isalpha() for c in t) or ws[k][4] < SURE:
            return False
        if caps(ws[k]) and any(0 <= q < len(ws) and caps(ws[q]) for q in (k - 1, k + 1)):
            return False
        return z >= (11 if 2 * sum(c in "vwxyz" for c in t) >= len(t) else 7 if len(t) >= 4 else 9)

    def mark(way):
        out = {}
        for i, ws in seq.items():
            tilt = med([lean(x) for x in ws if x[6] is not None and len(_core(x[5])) >= 3])
            tilt = tilt if abs(tilt) < 2.5 * sd else 0.0  # a page photographed askew, not a page in italics
            ev, zs = [], []
            for x in ws:
                n = len(_core(x[5]))
                if x[6] is None or not any(c in at for c in x[5]):
                    ev.append(0.0)
                    zs.append(0.0)
                    continue
                z = (lean(x) - max(0.0, way * own.get(re.sub(r"\W", "", x[5]), 0.0)) * way - tilt) * way / sd
                zs.append(z)
                ev.append(max(-3.0, min(3.5, (z - 2.6) * .8)) * (.45 if n <= 2 else .75 if n == 3 else 1))
            # the likelier of two states word by word; changing over costs, so runs win
            cost, best, back = 1.1, [0.0, -1.1], []
            for e in ev:
                up = (0, best[0]) if best[0] >= best[1] - cost else (1, best[1] - cost)
                it = (1, best[1]) if best[1] >= best[0] - cost else (0, best[0] - cost)
                back.append((up[0], it[0]))
                best = [up[1], it[1] + e]
            st, res = int(best[1] > best[0]), []
            for b0, b1 in reversed(back):
                res.append(st)
                st = b1 if st else b0
            res.reverse()
            for k, x in enumerate(ws):  # one word alone needs to lean clearly
                if res[k] and not (k and res[k - 1]) and not (k + 1 < len(res) and res[k + 1]) and not alone(ws, k, zs[k]):
                    res[k] = 0
            out[i] = [(id(x), bool(k)) for x, k in zip(ws, res)]
        return out

    out, back = mark(1), mark(-1)
    hits = [sum(f for ws in o.values() for _, f in ws) for o in (out, back)]
    # nothing is printed leaning backwards: finding that too means the scan is too rough to tell
    if hits[1] > .2 * hits[0]:
        return set()
    many = {i: (sum(f for _, f in out[i]), sum(f for _, f in back[i])) for i in out}  # a page scrawled over in pen, too
    return {t for i, ws in out.items() if 2 * many[i][1] <= many[i][0] for t, f in ws if f}


GAP = "\ue015"  # app.GAP


def finish(pages: dict) -> dict:
    """{page: {"text", "figs" (page fractions), "whole", "styles", "ital", "conf"}} from every page's measure()."""
    frames = {i: _frame(p) for i, p in pages.items()}
    good = [(pages[i], f) for i, f in frames.items() if f]
    if len(good) < 5:
        return {}
    frac = {k: med([v(p, f) for p, f in good]) for k, v in {
        "l": lambda p, f: f["L"](p["h"] / 2) / p["w"], "r": lambda p, f: f["R"](p["h"] / 2) / p["w"],
        "pitch": lambda p, f: f["pitch"] / p["h"], "size": lambda p, f: f["size"] / p["h"]}.items()}
    ind = []
    for p, f in good:
        W = f["R"](0) - f["L"](0)
        ind += [x for ln in p["lines"] if ln["conf"] >= SURE and len(ln["words"]) >= 6
                if .015 < (x := (ln["x0"] - f["L"](_mid(ln))) / W) < .12]
    indent = med(ind, .04)
    lines = sum(len(p["lines"]) for p, _ in good)  # does the book open its paragraphs with an indent?
    indented = sum(.6 * indent < x < 1.6 * indent for x in ind) >= max(8, .03 * lines)
    run = _running(pages)
    ital, out = _italics(pages, run), {}
    for i, p in pages.items():
        w, h = p["w"], p["h"]
        f = frames[i]
        ls = sorted(p["lines"], key=_mid)
        heads = [ln for ln in ls[:1] + ls[-1:] if re.sub(r"[\W\d_]", "", _text(ln).lower()) in run]
        if not f:
            # few words: the column is where the book has it, moved so its middle is this page's
            half = (frac["r"] - frac["l"]) * w / 2
            mids = [(ln["x0"] + ln["x1"]) / 2 for ln in p["lines"] if ln["conf"] >= SURE and ln not in heads]
            c = med(mids, (frac["l"] + frac["r"]) * w / 2)
            if abs(c - (frac["l"] + frac["r"]) * w / 2) > .12 * w:
                c = (frac["l"] + frac["r"]) * w / 2
            f = {"L": lambda y, c=c, half=half: c - half, "R": lambda y, c=c, half=half: c + half,
                 "pitch": frac["pitch"] * h, "size": frac["size"] * h}
        body = [ln for ln in p["lines"] if ln not in heads]
        figs, whole = _pictures(p, f, body, line=bool(frames[i]))  # a line nobody could read is kept as its picture
        if whole:
            out[i] = {"text": "", "figs": [(0, 0, 1, 1)], "whole": True, "styles": [], "ital": [], "conf": 100.0}
            continue

        def gone(ln):  # read off a picture, or dust on a blank stretch
            c = ((ln["x0"] + ln["x1"]) / 2, _mid(ln))
            if any(a <= c[0] <= x and b <= c[1] <= y for a, b, x, y in figs):
                return ln["conf"] < 90 or len(ln["words"]) < 4 or _odd(ln)
            return ln["conf"] < 40 and len(_core(_text(ln))) <= 5
        body = [ln for ln in body if not gone(ln)]
        cols = _columns(body)
        if not cols:
            body.sort(key=_mid)
        paras, styles, titles, drawn = [], [], set(), 0

        def put(kind, text):
            paras.append((kind, text))
        for ln in heads:
            if ln is ls[0]:
                put(None, _text(ln))
        rules = [q for q in p["blobs"] if frames[i] and not cols and _rule(q, f) and q[1] > .15 * h
                 and any(_mid(ln) < q[1] for ln in body) and any(_mid(ln) > q[3] for ln in body)]
        foot = [ln for ln in body if rules and _mid(ln) > rules[-1][3]] if len(rules) == 1 else []
        over = [ln for ln in body if ln not in foot]
        if foot and med([_size(x) for ln in foot for x in ln["words"]]) > .93 * med([_size(x) for ln in over for x in ln["words"]]):
            foot = []  # a rule between two parts of the text
        if foot:
            body = [ln for ln in body if ln not in foot]
        todo = sorted(enumerate(figs), key=lambda e: e[1][1])
        top = []
        if cols:  # the title and the lead-in over the columns
            y = min(min(a["y0"], b["y0"]) for k, a in enumerate(body) for b in body[k + 1:] if _beside(a, b))
            top = sorted((ln for ln in body if ln["y1"] <= y + 9), key=_mid)
            body = top + [ln for ln in body if ln not in top]
        blocks = ([[ln] for ln in top[:1]] + [top[1:], body[len(top):]] if top else [body]) if cols else _blocks(body, f)
        blocks = [bl for bl in blocks if bl]
        if top and not frames[i]:  # the columns' outer edges are the page's
            sure = [ln for ln in body if ln["conf"] >= SURE]
            a, z = min(ln["x0"] for ln in sure), max(ln["x1"] for ln in sure)
            f = {**f, "L": lambda y, a=a: a, "R": lambda y, z=z: z}
        spots = [q for q in p.get("pics", ()) if (q[2] - q[0]) * (q[3] - q[1]) < .85] if len(body) < 9 and not cols else []
        for b, bl in enumerate(blocks):
            while todo and bl and todo[0][1][1] < bl[0]["y0"] and not cols:
                put(None, FIG % todo.pop(0)[0])
            st = _style(bl, f, indent, b == 0, b == len(blocks) - 1) if not cols or top and b == 0 else None
            if cols and st and st[0] != "head":
                st = None
            if st and st[0] == "head" and sum(ln["conf"] for ln in bl) < 80 * len(bl) \
                    and not re.match(r"(chapter|part|book|prologue|epilogue)\b|[\dIVXL]+\b", st[1][0], re.I):
                # a title in type the reader does not know (blackletter, Silver p. 25): the title as printed
                e = .15 * f["pitch"]
                put(None, FIG % len(figs))
                figs.append((max(0, min(ln["x0"] for ln in bl) - e), max(0, min(ln["y0"] for ln in bl) - e),
                             min(w, max(ln["x1"] for ln in bl) + e), min(h, max(ln["y1"] for ln in bl) + e)))
                titles.update(id(x) for ln in bl for x in ln["words"])
                drawn += 1
                continue
            if st:
                if st[0] == "head":
                    titles.update(id(x) for ln in bl for x in ln["words"])
                styles.append(st)
                put("st", " ".join(st[1]))
                continue
            if b and paras and paras[-1][0] == "tx" and not cols and frames[i]:
                put(None, GAP)
            key, cur, was = None, [], None
            for ln in bl:
                new = key is not None and (ln["key"][:2] != key or len(ln["key"]) > 3 and ln["key"][3])
                if was and indented and frames[i] and not cols:
                    new = _opens(was, ln, f, indent, new)
                was = ln
                if new:
                    put("tx", "\n".join(cur))
                    cur = []
                key = ln["key"][:2]
                cur.append(_text(ln))
            if cur:
                put("tx", "\n".join(cur))
        for n, _ in todo:
            put(None, FIG % n)
        low = [n for n, q in enumerate(p.get("pics", ())) if q in spots and body and q[1] * h > max(map(_mid, body))]
        for n in low:  # "Dorothy's Fatal Wound" over its black circle: not the circle first
            put(None, FIG % (len(figs) + n))
        notes = []
        for ln in foot:  # under the rule: the page's footnotes, one a star or number opens each
            t = _text(ln)
            if not notes or re.match(r"[*\u2020\u2021]|\d{1,3}\s", t):
                notes.append([])
            notes[-1].append(t)
        for q in notes:
            styles.append(("note", [" ".join(q)], [0]))
            put("st", " ".join(q))
        for ln in heads:
            if ln is not ls[0]:
                put(None, _text(ln))
        words = [x for ln in body + foot for x in ln["words"]]
        if i < 12 and not frames[i] and drawn + sum(k == "head" for k, _, _ in styles) >= 2 and len(body) <= 10:
            # the title page is lettering: its picture, not "SILUE(" (see app.scan_title_pages)
            out[i] = {"text": "", "figs": [(0, 0, 1, 1)], "whole": True, "styles": [], "ital": [], "conf": 100.0}
            continue
        out[i] = {"heads": [re.sub(r"^[\W\d_]+|[\W\d_]+$", "", _text(ln)) for ln in heads], "cap": p.get("cap"), "text": "\n\n".join(t for _, t in paras), "whole": False, "styles": styles,
                  # a title is no paragraph: its words between two italic lines would hide both from app._mark_italics
                  "ital": [(x[5], id(x) in ital) for x in words if id(x) not in titles],
                  "figs": [(a / w, b / h, x / w, y / h) for a, b, x, y in figs],
                  "conf": sum(x[4] for x in words) / len(words) if words else 100.0}
    return out


def style_of(para: str, styles: list, used: set):
    """The style row a finished paragraph is, by its letters; close is enough, another reader may have read it."""
    from difflib import SequenceMatcher
    k = _core(para)
    for n, (kind, lines, ems) in enumerate(styles):
        if n in used:
            continue
        s = _core("".join(lines))
        if k == s or min(len(k), len(s)) > 8 and abs(len(k) - len(s)) <= .15 * len(s) and SequenceMatcher(None, k, s).ratio() >= .85:
            used.add(n)
            words, cut, out = para.split(), 0, []
            if sum(len(x.split()) for x in lines) != len(words):
                # read again with other words: each line takes as many letters as it had
                total, need = 0, 0
                for x in lines:
                    need += len(_core(x))
                    a = cut
                    while cut < len(words) and total + len(_core(words[cut])) / 2 <= need:
                        total += len(_core(words[cut]))
                        cut += 1
                    out.append(" ".join(words[a:cut]))
                out[-1] = (out[-1] + " " + " ".join(words[cut:])).strip()
            else:
                for x in lines:
                    a, cut = cut, cut + len(x.split())
                    out.append(" ".join(words[a:cut]))
            return kind, BREAK.join("\u2003" * e + t for t, e in zip(out, ems) if t)
    return None


def put_figs(old: str, new: str) -> str:
    """A page read again (new) with the picture marks of the first read (old) at the same share of its words."""
    marks = re.findall(r"\u27e6fig \d+\u27e7", old)
    if not marks or marks[0] in new:
        return new
    parts, total = re.split(r"\u27e6fig \d+\u27e7", old), max(1, len(re.sub(r"\u27e6fig \d+\u27e7", "", old).split()))
    paras = [q for q in re.split(r"\n\s*\n", new) if q.strip()]
    n, seen, k, out = max(1, len(new.split())), 0, 0, []
    before = 0
    for part, mark in zip(parts, marks):
        before += len(part.split())
        while k < len(paras) and (seen + len(paras[k].split()) / 2) / n <= before / total:
            seen += len(paras[k].split())
            out.append(paras[k])
            k += 1
        out.append(mark)
    return "\n\n".join(out + paras[k:])


ENTRY = re.compile(r"((?:[IVXL]{1,6}|\d{1,2}|chapter|part)\b.*?\S|[A-Z].*?\S)\s*(?:\u2014|\u2013|\.{3,}|(?:\. ){2,}\.?)\s*(\d{1,3})", re.I)


def contents(pages: dict, texts: list) -> tuple[dict, set]:
    """({page: title}, the contents' own pages) from a printed contents whose lines end in "\u2014 13", when the page numbers in the running heads
    say which page 13 is and most of the pages named look like openers (few words)."""
    lines = {i: [_text(ln) for ln in sorted(p["lines"], key=_mid)] for i, p in pages.items()}
    start = next((i for i in sorted(lines)[:30] if any(re.fullmatch(r"(table of )?contents", t.strip(), re.I) for t in lines[i][:3])), None)
    if start is None:
        return {}, set()
    got, own = [], set()
    for i in range(start, start + 8):
        rows = [m for t in lines.get(i, []) if (m := ENTRY.fullmatch(t.strip()))]
        if i > start and not rows:
            break
        got += [(m.group(1), int(m.group(2))) for m in rows]
        own.add(i)
    off = Counter()
    for i, ls in lines.items():
        for t in ls[:1] + ls[-1:]:
            for m in (re.match(r"(\d{1,3})\b", t), re.search(r"\b(\d{1,3})$", t)):
                if m:
                    off[i - int(m.group(1))] += 1
    if len(got) < 4 or not off or off.most_common(1)[0][1] < .4 * len(lines):
        return {}, set()
    o = off.most_common(1)[0][0]
    out = {n + o: t for t, n in got if 0 <= n + o < len(texts)}
    nums = [n for _, n in got]
    if nums != sorted(nums) or len(out) != len(got) or sum(len(texts[i].split()) <= 90 for i in out) < .7 * len(out):
        return {}, set()
    return out, own


def bare(m: dict, pic: tuple) -> bool:
    """A "picture" with no ink in it: the empty lower half of a chapter's last page, shaded by the light."""
    a, b, c, d = pic[0] * m["w"], pic[1] * m["h"], pic[2] * m["w"], pic[3] * m["h"]
    ink = sum(q[4] for q in m["blobs"] if a - 9 <= (q[0] + q[2]) / 2 <= c + 9 and b - 9 <= (q[1] + q[3]) / 2 <= d + 9)
    return ink < .005 * (c - a) * (d - b)


def missed(m: dict) -> list:
    """Strips (pixels) with ink no line accounts for: a line Tesseract passed over, or a picture."""
    f = _frame(m)
    if not f:
        return []
    boxes, whole = _pictures(m, f, m["lines"], line=True)
    if whole:
        return []
    out = []
    for x0, y0, x1, y1 in boxes:
        if y1 - y0 <= 6 * f["pitch"]:
            y = (y0 + y1) / 2
            out.append((int(max(0, f["L"](y) - .4 * f["pitch"])), int(y0), int(min(m["w"], f["R"](y) + .4 * f["pitch"])), int(y1)))
    return out[:12]


def strip_image(m: dict, flat: Image.Image, box: tuple, more: int = 6) -> Image.Image:
    """The strip on its own, with some more above and below (on a leaning page the next line's low end cuts into the
    box): the lines already read are painted out, and a leaning page is set straight."""
    from PIL import ImageDraw
    x0, y0, x1, y1 = box
    im = flat.crop((x0, y0 - more, x1, y1 + more))
    d = ImageDraw.Draw(im)
    for ln in m["lines"]:
        if ln["conf"] >= SURE:
            for w in ln["words"]:
                if w[3] > y0 - more and w[1] < y1 + more and not (w[1] >= y0 and w[3] <= y1):
                    d.rectangle((w[0] - x0 - 3, w[1] - y0 + more - 4, w[2] - x0 + 3, w[3] - y0 + more + 3), fill=235)
    f = _frame(m)
    lean = float(np.degrees(np.arctan((f["L"](1000) - f["L"](0)) / 1000)))
    return im.rotate(-lean, Image.BICUBIC, fillcolor=235) if abs(lean) > .6 else im


def agree(a: list, b: list) -> list:
    """The surer of two reads of one strip, counted as sure when both have the same letters ("Siiiiiilllverrrr...")."""
    from difflib import SequenceMatcher
    ta, tb = ("".join(_core(r[6]) for r in q) for q in (a, b))
    best = max((a, b), key=lambda q: sum(r[5] * len(r[6]) for r in q) / max(1, sum(len(r[6]) for r in q)))
    if min(len(ta), len(tb)) >= 4 and SequenceMatcher(None, ta, tb, autojunk=False).ratio() >= .85:
        return [(*r[:5], max(r[5], SURE + 5), r[6]) for r in best]
    return a


def add_strip(m: dict, rows: list, strip: list, box: tuple) -> list:
    """rows with the words read from one strip put in, when they read as sure text; else rows as they were."""
    f = _frame(m)
    strip = [r for r in strip if r[5] >= 30 or len(_core(r[6])) > 3]
    good = [r for r in strip if len(_core(r[6])) >= 1]
    n = sum(len(r[6]) for r in good)
    if not f or n < (4 if min((r[5] for r in good), default=0) >= 75 else 6) or sum(r[5] * len(r[6]) for r in good) < 70 * n \
            or sum(c.isalpha() for r in good for c in r[6]) < (.75 if len(good) > 1 else .6) * n or n < 2.2 * len(good):
        return rows
    x0, y0, x1, y1 = box
    inside = lambda r: y0 <= r[2] + r[4] / 2 <= y1 and x0 <= r[1] + r[3] / 2 <= x1
    kept = [r for r in rows if not inside(r)]
    above = [ln for ln in m["lines"] if _mid(ln) < y0 and ln["conf"] >= SURE]
    k = max(above, key=_mid)["key"] if above else (0, 0, 0)
    new = {}
    for r in strip:
        new.setdefault(r[0], []).append(r)
    for j, (_, ws) in enumerate(sorted(new.items())):
        left, y = min(r[1] for r in ws) + x0, y0 + ws[0][2]
        opens = left - f["L"](y) > .02 * m["w"]
        ws = [((k[0], k[1], k[2] + (j + 1) / 100, opens), r[1] + x0, r[2] + y0, *r[3:]) for r in sorted(ws, key=lambda r: r[1])]
        end = ws[-1]
        for q in kept:  # "ne" + "xt": the line's other half was read, cut inside a word
            if -.1 * f["size"] <= q[1] - end[1] - end[3] < .16 * f["size"] and abs(q[2] + q[4] / 2 - end[2] - end[4] / 2) < .4 * f["size"]:
                kept.remove(q)
                line = [r for r in kept if r[0] == q[0]]
                kept = [r for r in kept if r[0] != q[0]] + [(ws[0][0], *r[1:]) for r in line]
                ws[-1] = (*end[:3], q[1] + q[3] - end[1], max(end[4], q[4]), min(end[5], q[5]), end[6] + q[6])
                break
        kept += ws
    return kept


def tall_cap(m: dict, img: Image.Image):
    """(row's word box, x where the big letter ends, line's right end, next word) for a page's drop cap set on its
    word ("O" + "n"), or None."""
    f = _frame(m)
    if not f:
        return None
    for ln in sorted(m["lines"], key=_mid):
        x0, y0, x1, y1, c, t, _ = ln["words"][0]
        if len(ln["words"]) < 4 or not 1.45 * f["size"] < y1 - y0 < 4 * f["size"] or abs(x0 - f["L"](y1)) > .05 * m["w"] \
                or x1 - x0 > 5 * f["size"]:
            continue
        g = np.asarray(img.convert("L"), dtype=np.float32)[y0:y1, x0:x1]
        dark = g < np.percentile(g, 85) * .62
        top = np.nonzero(dark[:max(2, int(.3 * (y1 - y0)))].any(axis=0))[0]
        if not len(top):
            continue
        end = int(top[-1]) + 1
        cols = dark.sum(axis=0)
        while end < len(cols) - 1 and cols[end] > 0 and end < top[-1] + .3 * f["size"]:
            end += 1
        if len(cols) - end < .25 * f["size"]:
            if len(t) == 1 and t.isalpha():
                return None  # the letter stands alone and reads as one ("T" + "he": app._drop_caps)
            end = len(cols)
        return (x0, y0, x1, y1), x0 + end, ln["x1"], [w[5] for w in ln["words"][1:4]], t, f["size"]
    return None
