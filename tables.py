"""Captioned tables of a text PDF as real tables: rows, columns and header read from where the words stand.

ponytail (Snail 12-17, The Complete History of the Black Death): 25 of its 65 tables had no picture, because the old
test wanted a certain look, and the cells came out as a column of loose lines ("J", "F", "M", "A"). A picture is the
second best anyway: a 13-column one is unreadable on a 6-inch screen and its words can't be enlarged or searched.

"Table 12." over words that stand in columns is the sign. Every word keeps its own text; only its place decides its
row and column. Where the grid is not clear, the same area goes out as a picture, never as loose lines.
"""
import html
import re
from collections import Counter

import pymupdf

SUP = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
LIG = str.maketrans({"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\u2002": " ",
                     "\u2003": " ", "\xa0": " ", "\t": " ", "\xad": "-"})
CAPTION = re.compile(r"^\s*(?:table|tabelle|tabla|tabela|tableau)\s+((?:[A-Z]{1,3}[.-]?)?\d{1,3}(?:[.-]\d{1,3})*[A-Za-z]?|[IVXL]{1,6})\b(\s*[.:\u2014\u2013|]|\s*$)?", re.I)
MENTION = re.compile(r"^\s*(?:table|tabelle|tabla|tabela|tableau)\s", re.I | re.M)
NOTE = re.compile(r"^(?:sources?|notes?|n\.b\.|quelle|fuente)\b\s*[.:]|^[*†‡§]\s*\S", re.I)
BOLD, UP, DOWN = "\ue013", "\ue014", "\ue015"  # a bold cell; a raised letter ("61.1" + a) between UP and DOWN
CELL_CSS = "padding:.15em .5em;vertical-align:top;text-align:{}"


class Seg:
    """Words standing together: the text of one cell, or a piece of it."""
    __slots__ = ("x0", "y0", "x1", "y1", "text", "size", "bold", "words")

    def __init__(self, x0, y0, x1, y1, text, size, bold, words=None):
        self.words = words or []  # [x0, index in text] of each word
        self.x0, self.y0, self.x1, self.y1, self.text, self.size, self.bold = x0, y0, x1, y1, text, size, bold


def _turn(page) -> int:
    """0 for upright text, 90 / -90 when the page's words run up or down (a wide table set sideways)."""
    dirs = Counter()
    for b in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for ln in b.get("lines", []):
            dirs[(round(ln["dir"][0]), round(ln["dir"][1]))] += sum(len(s["text"]) for s in ln["spans"])
    top = dirs.most_common(1)[0][0] if dirs else (1, 0)
    return {(0, -1): 90, (0, 1): -90}.get(top, 0)


def segments(page, turn=0) -> list:
    """The page's words grouped where they stand close together, cut at a tab or a wide gap."""
    W, H = page.rect.width, page.rect.height

    def place(b):
        if turn == 90:  # read upward: right on paper is up on the page
            return H - b[3], b[0], H - b[1], b[2]
        if turn == -90:
            return b[1], W - b[2], b[3], W - b[0]
        return b

    out = []
    want = {0: (1, 0), 90: (0, -1), -90: (0, 1)}[turn]
    for b in page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for ln in b.get("lines", []):
            if (round(ln["dir"][0]), round(ln["dir"][1])) != want:
                continue
            cur = None
            big = max((s["size"] for s in ln["spans"]), default=10)
            for sp in ln["spans"]:
                raised = sp["flags"] & 1 or sp["size"] < 0.75 * big and sp["bbox"][3] < ln["bbox"][3] - 0.15 * big and not turn
                for c in sp["chars"]:
                    ch = c["c"].translate(LIG)
                    x0, y0, x1, y1 = place(c["bbox"])
                    if not ch.strip():
                        if c["c"] == "\t":
                            cur = None
                        continue
                    gap = x0 - cur.x1 if cur else 0
                    if cur is None or gap > 0.95 * big or gap < -2 * big:
                        cur = Seg(x0, y0, x1, y1, "", big, True, [[x0, 0]])
                        out.append(cur)
                    elif gap > 0.16 * sp["size"]:
                        cur.text += " "
                        cur.words.append([x0, len(cur.text)])
                    cur.bold = cur.bold and bool(sp["flags"] & 16)
                    up = ch.translate(SUP) if raised else ch
                    cur.text += UP + ch + DOWN if raised and up == ch and ch.isalpha() else up
                    cur.x0, cur.x1 = min(cur.x0, x0), max(cur.x1, x1)
                    if not raised:
                        cur.y0, cur.y1 = min(cur.y0, y0), max(cur.y1, y1)
    return [s for s in out if s.text.strip()]


def _rows(segs) -> list:
    rows = []
    for s in sorted(segs, key=lambda s: ((s.y0 + s.y1) / 2, s.x0)):
        mid = (s.y0 + s.y1) / 2
        if rows and abs(rows[-1][0] - mid) < 0.4 * s.size:
            rows[-1][1].append(s)
        else:
            rows.append([mid, [s]])
    return [sorted(r, key=lambda s: s.x0) for _, r in rows]


def _rules(page, turn=0) -> list:
    """Horizontal lines on the page, as (y, x0, x1)."""
    W, H = page.rect.width, page.rect.height
    out = []
    for dr in page.get_cdrawings():
        for it in dr["items"]:
            if it[0] == "l":
                r = (min(it[1][0], it[2][0]), min(it[1][1], it[2][1]), max(it[1][0], it[2][0]), max(it[1][1], it[2][1]))
            elif it[0] == "re":
                r = tuple(it[1])
            else:
                continue
            x0, y0, x1, y1 = (H - r[3], r[0], H - r[1], r[2]) if turn == 90 else (r[1], W - r[2], r[3], W - r[0]) if turn else r
            if x1 - x0 > 20 and y1 - y0 < 2:
                out.append(((y0 + y1) / 2, x0, x1))
    return sorted(out)


def _prose(row, width, body) -> bool:
    """A line of running text: one piece, across the column, made of lowercase words."""
    if len(row) > 2 or len(row) == 2 and row[0].x1 - row[0].x0 > 25:
        return False
    s = row[-1]
    words = len(re.findall(r"\b[^\W\d_A-Z]{2,}", s.text))
    return s.x1 - s.x0 > 0.72 * width and words >= 5 or s.size >= body * 0.985 and words >= 4 and s.x1 - s.x0 > 0.4 * width


def _columns(rows) -> list:
    """[[x0, x1]] of the columns, from the pieces that stand over one column only."""
    cols = []
    for row in sorted(rows, key=len, reverse=True):
        for s in row:
            hit = [c for c in cols if min(c[1], s.x1) - max(c[0], s.x0) > 0.5]
            if not hit:
                cols.append([s.x0, s.x1])
                cols.sort()
            elif len(hit) == 1:
                k = cols.index(hit[0])
                lo = cols[k - 1][1] + 1 if k else -1e9
                hi = cols[k + 1][0] - 1 if k + 1 < len(cols) else 1e9
                hit[0][0], hit[0][1] = max(lo, min(hit[0][0], s.x0)), min(hi, max(hit[0][1], s.x1))
    return cols


def _grid(rows, rules, cols):
    """([[(column, span, text)]], header rows, share of doubtful pieces)."""
    out, odd, total = [], 0, 0
    for row in rows:
        cells, row = [], _split_at(row, cols)
        for s in row:
            total += 1
            hit = [k for k, c in enumerate(cols) if min(c[1], s.x1) - max(c[0], s.x0) > 0.5] or \
                  [min(range(len(cols)), key=lambda k: abs((cols[k][0] + cols[k][1]) - (s.x0 + s.x1)))]
            if cells and cells[-1][0] + cells[-1][1] > hit[0]:
                k, n, t = cells[-1]
                cells[-1] = (k, max(n, hit[-1] - k + 1), t + " " + s.text)
                odd += 1
            else:
                cells.append((hit[0], len(hit), (BOLD if s.bold else "") + s.text))
        out.append(cells)
    first = next((y for y, x0, x1 in rules if y > rows[0][0].y1 - 2 and x1 - x0 > 0.3 * (cols[-1][1] - cols[0][0])
                  or y > rows[0][0].y1 - 2 and sum(abs(y - q) < 1.5 for q, _, _ in rules) > 2), None)
    head = sum(1 for r in rows if first is not None and (r[0].y0 + r[0].y1) / 2 < first)
    return out, head if 0 < head <= min(5, len(rows) - 1) else 1, odd / max(total, 1)


def _split_at(row, cols):
    """"Coventry & Lichfield Shropshire from the R. Severn": the first column reaches the second, with a word's
    space between them. A word that starts right on a column's left edge starts that column's cell."""
    out = []
    for s in row:
        cut = [at for x, at in s.words[1:] if any(abs(x - c[0]) < 1.5 for c in cols[1:])
               and sum(min(c[1], s.x1) - max(c[0], s.x0) > 0.5 for c in cols) >= 2]
        if len(cut) != 1:
            out.append(s)
            continue
        x = next(w[0] for w in s.words if w[1] == cut[0])
        out += [Seg(s.x0, s.y0, x - 1, s.y1, s.text[:cut[0]].strip(), s.size, s.bold),
                Seg(x, s.y0, s.x1, s.y1, s.text[cut[0]:], s.size, s.bold)]
    return out


def _glue(a: str, b: str) -> str:
    """Two lines of one cell: "agri-" / "culture" is one word, "Verifier-" / "Impersonation" keeps its hyphen."""
    if re.search(r"[^\W\d_]-$", a):
        return a[:-1] + b if b[:1].islower() else a + b
    return a + " " + b


def _join_boxed(rows, rules, cols):
    """Rows with a printed line between each two: all that stands between two lines is one row. None when the
    lines only set off the head and the totals (two numbers of one column between them are two rows)."""
    x0, x1 = cols[0][0], cols[-1][1]
    ys = []
    for y in sorted({round(q[0], 1) for q in rules}):
        reach = sum(min(b, x1 + 8) - max(a, x0 - 8) for q, a, b in rules if abs(q - y) < 1 and b > x0 and a < x1)
        if reach > 0.8 * (x1 - x0) and (not ys or y - ys[-1] > 4):
            ys.append(y)
    if len(ys) < 4:
        return None
    bands = {}
    for r in rows:
        mid = (r[0].y0 + r[0].y1) / 2
        bands.setdefault(sum(y < mid for y in ys), []).append(r)
    out = []
    for _, rs in sorted(bands.items()):
        merged, numbers = {}, Counter()
        for r in rs:
            for s in _split_at(r, cols):
                hit = [k for k, c in enumerate(cols) if min(c[1], s.x1) - max(c[0], s.x0) > 0.5]
                k = hit[0] if hit else 0
                if re.fullmatch(r"[\W_]*\d[\d.,:%/\s\u2013-]*", s.text):
                    numbers[k] += 1
                p = merged.get(k)
                if p is None:
                    merged[k] = Seg(s.x0, s.y0, s.x1, s.y1, s.text, s.size, s.bold)
                else:
                    p.text = _glue(p.text, s.text)
                    p.x0, p.x1, p.y1, p.bold = min(p.x0, s.x0), max(p.x1, s.x1), max(p.y1, s.y1), p.bold and s.bold
        if max(numbers.values(), default=0) > 1:
            return None
        out.append([merged[k] for k in sorted(merged)])
    return out if len(out) >= 3 else None


def _join_wrapped(rows, cols):
    """A cell's second line, set tighter than the rows stand apart, goes on in the cell above it."""
    k = 1
    while k < len(rows):  # "Bedford-" / "shire, Huntingdon": a word cut at the line end, whatever the spacing
        if len(rows[k]) == 1 and re.match(r"[a-z]", rows[k][0].text):
            s = rows[k][0]
            up = next((p for p in rows[k - 1] if re.search(r"[a-z]-$", p.text) and min(p.x1, s.x1) - max(p.x0, s.x0) > 0.5), None)
            if up:
                up.text, up.x1, up.y1 = up.text[:-1] + s.text, max(up.x1, s.x1), s.y1
                rows = rows[:k] + rows[k + 1:]
                continue
        k += 1
    if len(rows) < 4:
        return rows
    gaps = [b[0].y0 - a[0].y0 for a, b in zip(rows, rows[1:])]
    size = Counter(round(s.size, 1) for r in rows for s in r).most_common(1)[0][0]
    wide = sorted(gaps)[int(len(gaps) * 0.75)]
    if wide < 1.28 * min(gaps) or min(gaps) > 1.35 * size:
        return rows
    out = [rows[0]]
    for g, r in zip(gaps, rows[1:]):
        starts_left = r[0].x0 < cols[0][1]
        if g < 0.82 * wide and (not starts_left or len(r) == 1 and re.match(r"[a-z(&]", r[0].text)):
            prev = [Seg(s.x0, s.y0, s.x1, s.y1, s.text, s.size, s.bold) for s in out[-1]]
            for s in r:
                over = next((p for p in prev if min(p.x1, s.x1) - max(p.x0, s.x0) > 0.5), None)
                if over:
                    over.text = _glue(over.text, s.text)
                    over.x0, over.x1, over.y1 = min(over.x0, s.x0), max(over.x1, s.x1), s.y1
                else:
                    prev.append(s)
            out[-1] = sorted(prev, key=lambda s: s.x0)
        else:
            out.append(r)
    return out


def _html(grid, head, ncols) -> str:
    num = [0] * ncols
    seen = [0] * ncols
    for row in grid[head:]:
        for k, n, t in row:
            if n == 1:
                seen[k] += 1
                num[k] += bool(re.match(r"^[\W_]*\d[\d.,:%/\s\u2013\u2012-]*\D{0,3}$", t))
    align = ["right" if seen[k] and num[k] >= 0.6 * seen[k] else "left" for k in range(ncols)]
    out = []
    for i, row in enumerate(grid):
        tag, at, cells = ("th" if i < head else "td"), 0, []
        for k, n, t in row:
            cells += [f"<{tag}></{tag}>"] * (k - at)
            css = CELL_CSS.format("center" if n > 1 else align[k])
            span = f' colspan="{n}"' if n > 1 else ""
            strong, t = t.startswith(BOLD) and i >= head, html.escape(re.sub(r"[\x00-\x1f]", "", t.replace(BOLD, "")))
            t = t.replace(DOWN + UP, "").replace(UP, "<sup>").replace(DOWN, "</sup>")
            t = f"<b>{t}</b>" if strong else t
            cells.append(f'<{tag}{span} style="{css}">{t}</{tag}>')
            at = k + n
        cells += [f"<{tag}></{tag}>"] * (ncols - at)
        line = ' style="border-bottom:1px solid #888"' if i == head - 1 else ""
        out.append(f"<tr{line}>{''.join(cells)}</tr>")
    return ('<table style="border-collapse:collapse;margin:.6em auto 1.2em;font-size:.8em;line-height:1.25">'
            f"<thead>{''.join(out[:head])}</thead><tbody>{''.join(out[head:])}</tbody></table>")


class Table:
    """rect on the page, its number, the rows as cells, and the HTML ("" when only a picture is safe)."""

    def __init__(self, rect, name, grid, head, html_, rows):
        self.rect, self.name, self.grid, self.head, self.html, self.rows = rect, name, grid, head, html_, rows


def _build(rows, rules, name):
    """A Table (in reading coordinates) from the rows under a caption, or None when they are no table."""
    while rows and (NOTE.match(rows[-1][0].text) or len(rows) > 2 and len(rows[-1]) == 1 and re.fullmatch(r"\d{1,4}", rows[-1][0].text)
                    and rows[-1][0].y0 - max(s.y1 for s in rows[-2]) > 1.2 * rows[-1][0].size or len(rows[-1]) == 1 and len(rows[-1][0].text) > 45):
        rows = rows[:-1]
    multi = [r for r in rows if len(r) >= 2]
    if len(multi) < 2 or len(multi) < 0.3 * len(rows) or _side_by_side(rows) > 0.5 * len(rows) and len(rows) > 8:
        return None
    cols = _columns(multi)
    # "a  sev. = several" under the last row: its text stands across the columns
    while len(rows) > 2:
        last = rows[-1]
        over = max(sum(min(c[1], s.x1) - max(c[0], s.x0) > 0.5 for c in cols) for s in last)
        if len(last) <= 2 and (over >= 2 and len(last[-1].text) > 12 or len(last) == 2 and len(re.sub("[\ue013-\ue015]", "", last[0].text)) <= 2
                               and not last[0].text.isdigit() and last[0].x1 - last[0].x0 < 8 and len(last[1].text) > 8):
            rows = rows[:-1]
            cols = _columns([r for r in rows if len(r) >= 2])
        else:
            break
    boxed = _join_boxed(rows, rules, cols)
    rows = boxed or _join_wrapped(rows, cols)
    if len(rows) < 2 or len(cols) < 2:
        return None
    grid, head, odd = _grid(rows, rules, cols)
    body = grid[head:]
    spans = sum(any(n > 1 for _, n, _ in r) for r in body) / max(len(body), 1)
    x0, x1 = min(s.x0 for r in rows for s in r), max(s.x1 for r in rows for s in r)
    rect = (x0, min(s.y0 for s in rows[0]), x1, max(s.y1 for s in rows[-1]))
    # (IRS 501 table 7, NIST 4-1) labels set at mid-height beside several lines: which line is whose can't be told
    blank = [r[0][0] > 0 and r[0][1] == 1 for r in body]
    # (rows of numbers under one name, "Lincoln" / six towns, are no such lines)
    wordy = [b and not any(re.match(r"\W*\d", t) for _, _, t in r) for b, r in zip(blank, body)]
    clear = not blank[:1] == [True] and sum(wordy) <= 0.34 * len(blank)
    fine = clear and odd <= 0.06 and (spans <= 0.2 or spans * len(body) < 1.5) and len(cols) <= 18
    return Table(rect, name, grid, head, _html(grid, head, len(cols)) if fine else "", rows)


def _side_by_side(rows) -> int:
    """Rows where two pieces of running text stand next to each other."""
    return sum(sum(len(re.findall(r"\b[a-z]{2,}", s.text)) >= 4 for s in r) >= 2 for r in rows)


def find(page, body, open_table=None, math=None):
    """Tables on a page: those under a "Table N" caption, and one that goes on from the page before."""
    if not open_table and not MENTION.search(page.get_text()):
        return []  # (the words' places cost 30 ms a page)
    turn = _turn(page)
    segs = segments(page, turn)
    W, H = (page.rect.height, page.rect.width) if turn else (page.rect.width, page.rect.height)
    rows = _rows(segs)
    if not rows:
        return []
    long = sorted(s.x1 - s.x0 for r in rows for s in r if len(r) == 1 and len(s.text) > 45)
    width = long[len(long) // 2] if long else W * 0.72
    rules = _rules(page, turn)
    starts = []
    for k, r in enumerate(rows):
        m = CAPTION.match(" ".join(s.text for s in r))
        up = rows[k - 1] if k else None
        inside = up and len(up) == 1 and r[0].y0 - up[0].y1 < 0.45 * r[0].size and abs(up[0].size - r[0].size) < 0.3 \
            and len(re.findall(r"\b[a-z]{2,}", up[0].text)) >= 4  # "... see the chart in / Table 7. Their deduction is": running text
        if m and len(r) <= 3 and not inside and (m.group(2) or r[0].size < body * 0.985):
            starts.append((k, m.group(1)))
    if open_table and not (starts and starts[0][0] <= 2):
        # the first rows under the running head, when they stand in the open table's columns
        k = next((k for k, r in enumerate(rows) if r[0].y0 > 45 and len(r) >= 2), None)
        if k is not None and k <= 4:
            starts.insert(0, (k - 1, open_table.name + "+"))
    # a page set in columns (a paper): a caption in one column speaks for that column only
    prose = [s for s in segs if len(re.findall(r"\b[a-z]{2,}", s.text)) >= 4 and s.x1 - s.x0 < 0.5 * W]
    sides = [sum(s.x1 < W * 0.53 for s in prose), sum(s.x0 > W * 0.47 for s in prose)]
    if min(sides) >= 5 or len(prose) >= 20 and len({round(s.x0 / 12) for s in prose}) >= 3 and _side_by_side(rows) >= 8:
        return []  # ponytail: their tables stand above the caption as often as under it; the old picture rule keeps them
    out = []
    for q, (k, name) in enumerate(starts):
        end = starts[q + 1][0] if q + 1 < len(starts) else len(rows)
        j, cont = k + 1, name.endswith("+")
        if not cont:  # the caption's own next lines
            while j < end and len(rows[j]) == 1 and rows[j][0].y0 - rows[j - 1][0].y1 < 0.45 * rows[j][0].size \
                    and -1.6 < rows[j][0].size - rows[k][0].size < 0.3 and not any(rows[j - 1][0].y1 - 2 < y < rows[j][0].y0 + 2 for y, _, _ in rules):
                j += 1
        take = []
        for r in rows[j:end]:
            if take and r[0].y0 - max(s.y1 for s in take[-1]) > 3.2 * r[0].size:
                break
            # a cell's text that runs long still starts where its column starts; the page's prose does not
            inside = any(abs(r[-1].x0 - x) < 2 for x in {s.x0 for t in take for s in t[1:]})
            if not inside and _prose(r, width, body) and (not take or len(r) == 1 or r[-1].size >= body * 0.985):
                break
            if r[0].y0 > H - 45 and len(r) <= 2:
                break
            if len(r) >= 2 and len(r[0].text) <= 3 and r[0].size < 0.72 * r[1].size and len(r[1].text) > 12:
                break  # the page's footnotes: a small "142", then its note
            take.append(r)
        t = _build(take, [x for x in rules if take and take[0][0].y0 - 6 < x[0] < take[-1][0].y1 + 8], name) if take else None
        if t is None or cont and abs(len(_columns([r for r in t.rows if len(r) > 1])) - max(a + n for r in open_table.grid for a, n, _ in r)) > 1:
            continue
        x0, y0, x1, y1 = t.rect
        t.last = y1 > H * 0.72 and all(len(r) <= 2 for r in rows[j + len(take):][:1])
        box = (y0, H - x1, y1, H - x0) if turn == 90 else (W - y1, x0, W - y0, x1) if turn else t.rect
        if turn == 90:
            box = (y0, page.rect.height - x1, y1, page.rect.height - x0)
        elif turn == -90:
            box = (page.rect.width - y1, x0, page.rect.width - y0, x1)
        t.box, t.turn = pymupdf.Rect(box) + (-3, -3, 3, 3), turn
        t.caption, t.cap_boxes = "", []
        if not cont:
            for row in rows[k:j]:  # the caption goes with the table: glued to the text it stood by in the file else
                x = " ".join(s.text for s in row)
                t.caption = t.caption[:-1] + x if re.search(r"[a-z]-$", t.caption) and x[:1].islower() else (t.caption + " " + x).strip()
                for s in row:
                    b = (s.x0, s.y0, s.x1, s.y1)
                    t.cap_boxes.append(pymupdf.Rect((s.y0, page.rect.height - s.x1, s.y1, page.rect.height - s.x0) if turn == 90
                                                    else (page.rect.width - s.y1, s.x0, page.rect.width - s.y0, s.x1) if turn else b) + (-1, -1, 1, 1))
            t.caption = t.caption.replace(UP, "").replace(DOWN, "")
        want = {0: (1, 0), 90: (0, -1), -90: (0, 1)}[turn]
        if any((round(ln["dir"][0]), round(ln["dir"][1])) != want and "".join(sp["text"] for sp in ln["spans"]).strip() for b in
               page.get_text("dict", clip=t.box, flags=pymupdf.TEXTFLAGS_TEXT)["blocks"] for ln in b.get("lines", [])):
            t.html = ""  # column heads set sideways have no place in the grid: the picture shows them
        if math and any(pymupdf.Rect(sp["bbox"]).intersects(t.box) and math.search(sp["font"]) for b in
                        page.get_text("dict", clip=t.box, flags=pymupdf.TEXTFLAGS_TEXT)["blocks"] for ln in b.get("lines", []) for sp in ln["spans"]):
            t.html = ""  # symbol fonts whose letters mean other signs: the picture is the truth
        out.append(t)
    return out


def take_lines(raw, found) -> list:
    """The page's text blocks without the lines that stand in a table or its caption."""
    out, boxes = [], [x for t in found for x in [t.box] + t.cap_boxes]
    for b in raw:
        if b.get("type") != 0:
            out.append(b)
            continue
        keep = [ln for ln in b.get("lines", []) if not any(
            pymupdf.Point((ln["bbox"][0] + ln["bbox"][2]) / 2, (ln["bbox"][1] + ln["bbox"][3]) / 2) in x for x in boxes)]
        if len(keep) == len(b.get("lines", [])):
            out.append(b)
        elif keep:
            u = pymupdf.Rect(keep[0]["bbox"])
            for ln in keep[1:]:
                u |= pymupdf.Rect(ln["bbox"])
            out.append(dict(b, lines=keep, bbox=tuple(u)))
    return out
