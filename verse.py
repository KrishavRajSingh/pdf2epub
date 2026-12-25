"""Poetry books: keep the printed lines, their indents and the gaps between stanzas.

ponytail (12-25, a reader on r/eink asked "what about poetry with odd line breaks?"): four poems through the
converter came out with lines joined in pairs, Easter Wings without its shape and scattered words as one
sentence. PDF blocks say nothing about verse, so the page decides: a line is broken on purpose when the first
word of the next line would still have fitted on it. Prose breaks like that only at a paragraph's end.

Only books that are mostly verse are touched (BOOK_SHARE of all lines). A poem quoted in a novel stays with
_paragraphs in app.py.
"""
import re
from collections import Counter

BREAK = "\u2028"  # app.VERSE_BREAK
NB = "\u00a0"
BOOK_SHARE = 0.5  # poetry books measured 0.67-0.86, slide-like and code books 0.20-0.22 (12-25)
MIN_LINES = 4
LISTY = re.compile(r"\s*(?:[•◦▪●■□‣\-–*]\s|\(?\d{1,3}[.)]\s|\(?[a-z][.)]\s)|.*(?:\.{3,}|\s)\d{1,4}\s*$")
SPOKEN = re.compile(r"\s*[\"“„«‘'—–]")
CODE = re.compile(r"[{}=<>|\\_]\s*$|^\s*(?:\$|>>>|#|//)|\w\(")


def _text(line) -> str:
    return "".join(s["text"] for s in line["spans"])


def _rows(raw, body):
    """The page's body lines, pieces on one baseline together: [y0, y1, x0, x1, [(x0, x1, text)], block, size, ok, PDF lines]."""
    got = []
    for bi, b in enumerate(raw):
        for ln in b.get("lines", []) if b.get("type") == 0 else []:
            t = _text(ln)
            if not t.strip():
                continue
            x0, y0, x1, y1 = ln["bbox"]
            sizes = [s["size"] for s in ln["spans"] if s["text"].strip()]
            size = max(sizes)
            bold = all(s["flags"] & 16 or "bold" in s["font"].lower() for s in ln["spans"] if s["text"].strip())
            ok = abs(size - body) <= 0.08 * body and not bold and abs(ln.get("dir", (1, 0))[1]) < 0.01
            row = got[-1] if got else None
            if row and abs(row[1] - y1) < 0.35 * size and x0 >= row[3] - 1 and row[7] == ok:
                row[3] = x1
                row[4].append((x0, x1, t))
                row[5].add(bi)
                row[8].append(ln)
            else:
                got.append([y0, y1, x0, x1, [(x0, x1, t)], {bi}, size, ok, [ln]])
    return got


def _line(row, left: float) -> str:
    """One printed line, its indent and inner gaps as no-break spaces (a quarter em each)."""
    q = 0.25 * row[6]
    out, at = "", None
    for x0, x1, t in row[4]:
        lead = len(t) - len(t.lstrip())
        t = t.strip()
        if at is None:
            out = NB * min(40, round(max(0.0, x0 + lead * q - left) / q))
        else:
            gap = round((x0 + lead * q - at) / q)
            out += NB * min(40, gap) if gap >= 3 else " "
        out += re.sub(r"\s{3,}", lambda m: NB * min(40, len(m[0])), t)
        at = x1
    return out


def _runs(rows, right: float):
    """Lists of consecutive rows that read as verse."""
    def on_purpose(a, b):
        word = b[4][0][2].split()
        x0, x1, t = b[4][0]
        w = (x1 - x0) * len(word[0]) / max(1, len(t.strip()))
        return a[3] + w + 0.3 * a[6] < right

    out, cur = [], []
    for r in rows + [None]:
        if r and r[7] and (not cur or -0.3 * r[6] < r[0] - cur[-1][1] < 4 * r[6]):
            cur.append(r)
            continue
        if len(cur) >= MIN_LINES:
            texts = ["".join(p[2] for p in c[4]) for c in cur]
            n = len(cur)
            if sum(on_purpose(a, b) for a, b in zip(cur, cur[1:])) >= 0.7 * (n - 1) \
                    and sum(bool(LISTY.match(t)) for t in texts) < 0.25 * n \
                    and sum(bool(SPOKEN.match(t)) for t in texts) < 0.35 * n \
                    and sum(bool(CODE.search(t)) for t in texts) < 0.2 * n:
                out.append(cur)
        cur = [r] if r and r[7] else []
    return out


def _columns(rows) -> bool:
    """Text set side by side: every line of a column stops short of the page's edge, so it would pass for verse."""
    ys = sorted((r[0], r[1]) for r in rows)
    return sum(b[0] < a[1] - 0.5 * (a[1] - a[0]) for a, b in zip(ys, ys[1:])) >= 3


def plan(doc, body: float) -> dict:
    """{page: right edge of its text} for a verse book, {} for any other."""
    pages, heads = {}, Counter()
    for i, page in enumerate(doc):
        if page.rotation:
            continue
        rows = _rows(page.get_text("dict")["blocks"], body)
        pages[i] = rows
        for r in rows[:1] + rows[-1:]:
            heads[_key(r)] += 1
    full = [i for i, rows in pages.items() if len(rows) >= MIN_LINES]
    if not full:
        return {}
    # the measure: the longest lines of the whole book, so a page of short lines knows how much room it had
    ends = sorted(r[3] for i in full for r in pages[i] if r[7])
    right = ends[int(0.98 * (len(ends) - 1))] if ends else 0
    repeated = {k for k, n in heads.items() if n >= 3}
    verse, inside, total = set(), 0, 0
    for i, rows in pages.items():
        rows = [r for r in rows if _key(r) not in repeated]
        total += len(rows)
        if len(rows) >= MIN_LINES and not _columns(rows) and (runs := _runs(rows, right)):
            verse.add(i)
            inside += sum(map(len, runs))
    # where the text starts at the highest (some pages open with a gap): a first line far above the next one is a running head, not text
    tops = []
    for i in verse:
        rows = [r for r in pages[i] if _key(r) not in repeated]
        k = 1 if rows[1][0] - rows[0][0] > 2.5 * rows[0][6] else 0
        tops.append(rows[k][0])
    top = sorted(tops)[len(tops) // 10] if tops else 0
    return {"right": right, "heads": repeated, "pages": verse, "top": top} if inside >= BOOK_SHARE * total else {}


def _key(row) -> str:
    return re.sub(r"[\d\W]+", "", "".join(p[2] for p in row[4])).lower()


def _stanzas(run, right: float) -> list:
    """A run of verse rows as blocks, one a stanza, each with its finished text in "verse"."""
    # where most lines start; a rare line further out (a number in the margin) does not push the rest in
    left = sorted(r[2] for r in run)[len(run) // 10]
    steps = sorted(b[0] - a[0] for a, b in zip(run, run[1:]))
    pitch = steps[len(steps) // 3]
    got, prev = [], None
    for k, r in enumerate(run):
        text = _line(r, left)
        if prev is None or r[0] - prev[0] > 1.35 * pitch:
            got.append(([r], [text]))
        else:
            first = text.split()[0]
            room = prev[3] + (r[3] - r[2]) * len(first) / max(1, len(text.strip())) <= right - 0.5 * r[6]
            # and the line after it is back where the long one began (Easter Wings steps further in each line)
            after = run[k + 1] if k + 1 < len(run) else None
            back = after is None or after[0] - r[0] > 1.35 * pitch or after[2] < prev[2] + 0.5 * r[6]
            if r[2] > prev[2] + r[6] and not room and back:
                got[-1][1][-1] += " " + text.strip(NB)  # a long line carried over, set further in
            else:
                got[-1][1].append(text)
            got[-1][0].append(r)
        prev = r
    return [dict(_block([ln for r in rs for ln in r[8]]), verse=BREAK.join(lines), size=rs[0][6], at=min(rs[0][5])) for rs, lines in got]


def _block(lines) -> dict:
    bb = [ln["bbox"] for ln in lines]
    return {"type": 0, "lines": lines, "bbox": (min(b[0] for b in bb), min(b[1] for b in bb), max(b[2] for b in bb), max(b[3] for b in bb))}


def merge(raw, body: float, book: dict) -> list:
    """The page's blocks with every stanza as one block. A line outside the verse (a title, a running head, a page
    number) keeps its place, also when the PDF put it in one block with the poem: no line is ever dropped."""
    rows = _rows(raw, body)
    runs = _runs([r for r in rows if _key(r) not in book["heads"]], book["right"])
    home = {id(r): n for n, run in enumerate(runs) for r in run}
    moved = {bi for run in runs for r in run for bi in r[5]}
    while more := {bi for r in rows if r[5] & moved for bi in r[5]} - moved:
        moved |= more
    pieces, seen, last = [], set(), None
    for r in rows:
        n = home.get(id(r))
        if n is not None:
            if n not in seen:
                seen.add(n)
                pieces += _stanzas(runs[n], book["right"])
            last = None
        elif r[5] & moved:
            if last and last["at"] == min(r[5]):
                last.update(_block(last["lines"] + r[8]))
            else:
                last = dict(_block(list(r[8])), at=min(r[5]))
                pieces.append(last)
        else:
            last = None
    out = []
    for bi, b in enumerate(raw):
        if bi in moved:
            out += [p for p in pieces if p["at"] == bi]
        else:
            out.append(b)
    return out
