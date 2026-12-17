"""The printed book's page numbers in the EPUB: "go to page 42" lands on the words page 42 opens with.

The finished chapters no longer know their pages, so each PDF page's first words are found again in the text
(as app._mark_italics does for italics). A wrong page is worse than none: a page whose words are not found, or
stand out of order, gets no mark.

pages = [(label, text)] in PDF order, from labelled().
"""
import bisect
import html
import io
import re
import zipfile
from collections import Counter

MARK = "\ue016"  # a page starts here, inside a paragraph's text (E010-E013 italics and bold, E013-E015 tables.py)
RUN = 5  # words that must match in a row
SKIP = 80  # words at a page's top that may be missing from the book (running head, caption, figure labels)
ROMAN = re.compile(r"m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})", re.I)


def _core(w: str) -> str:
    return re.sub(r"[\W_]", "", w.lower())


def _edges(text: str) -> list:
    lines = [x.strip() for x in text.split("\n") if x.strip()]
    return lines[:2] + lines[-2:]


def _edge_numbers(text: str) -> set:
    """Numbers a page may be numbered with: alone, or at either end of one of its first or last two lines."""
    out = set()
    for x in _edges(text):
        for m in (re.match(r"\W*(\d{1,4})(?![\d.,]*\d)\b", x), re.search(r"(?<![\d.,])\b(\d{1,4})\W*$", x)):
            if m:
                out.add(int(m.group(1)))
    return out


def labelled(texts: list, own: list | None = None) -> list:
    """[(label, text)]: the number printed on the page where the book shows one, else the PDF's own page label,
    else the PDF page count. own = the PDF's labels, "" where it has none.

    The printed number is trusted only when the pages around it count on with it, so a year or a figure
    number at the foot of one page never names it. Pages before the count starts stay without one."""
    n = len(texts)
    own = own if own and len(own) == n else [""] * n
    offs = [{i + 1 - x for x in _edge_numbers(t)} for i, t in enumerate(texts)]
    printed, odd = [], set()
    for i in range(n):
        votes = Counter(o for s in offs[max(0, i - 6):i + 7] for o in s)
        best = votes.most_common(2)
        mine = max(offs[i], key=lambda o: votes[o], default=None)
        if mine is not None and votes[mine] >= 3 and best[0][0] not in offs[i]:
            best = [(mine, 99)]  # where the count jumps (a page added, "60A"), the page's own number wins
        elif best and any(0 < abs(o - best[0][0]) <= 3 for o in offs[i]) and best[0][0] not in offs[i]:
            odd.add(i)  # it shows another number than its neighbours say: named by neither
            best = []
        if any(re.search(r"\b\d{1,4}[A-F]\W*$", x) for x in _edges(texts[i])):
            odd.add(i)  # "102A", a page added between 102 and 103
            best = []
        ok = best and best[0][1] >= 5 and (len(best) < 2 or best[0][1] > best[1][1])
        printed.append(i + 1 - best[0][0] if ok and i + 1 > best[0][0] else None)
    # opening and closing pages often carry no number but are counted ("8" is the first one printed)
    for rng, d in ((range(n - 2, -1, -1), 1), (range(1, n), -1)):
        for i in rng:
            if printed[i] is None and i not in odd and printed[i + d] is not None and printed[i + d] - d >= 1 \
                    and not ROMAN.fullmatch(own[i] or "-"):
                printed[i] = printed[i + d] - d
    got = [x for x in printed if x is not None]
    # opinions bound together, each from page 1: "page 7" would name several pages, so the PDF's count is clearer
    if len(got) < max(5, n * .4) or len(set(got)) < .9 * len(got):
        plain = len(set(own)) < n
        labels = [str(i + 1) if plain else own[i] for i in range(n)]
    else:
        # front matter: the PDF's own roman number, nothing made up
        labels = [str(x) if x is not None else (own[i] if own[i] and ROMAN.fullmatch(own[i]) else "")
                  for i, x in enumerate(printed)]
    seen, out = set(), []
    for lab, t in zip(labels, texts):
        out.append(("" if lab in seen else lab, t))
        seen.add(lab)
    return out


def of_doc(doc, texts: list | None = None) -> list:
    """The pages of a PDF; texts = what OCR read on them, when the book was built from that."""
    try:
        own = [p.get_label() or "" for p in doc] if doc.get_page_labels() else None
    except Exception:
        own = None
    if texts is None:
        texts = [p.get_text() for p in doc]
    return labelled(texts, own)


def find(files: list, pages: list) -> dict:
    """{(file, row): [(offset, label)]}; files = lists of (kind, text) rows."""
    stream, where = [], []
    for i, ch in enumerate(files):
        for j, (k, t) in enumerate(ch):
            if k not in ("img", "fn", "tcap") and isinstance(t, str):
                for m in re.finditer(r"\S+", t):
                    if c := _core(m.group()):
                        stream.append(c)
                        where.append((i, j, m.start()))
    pos = {}
    for p in range(len(stream) - RUN + 1):
        pos.setdefault(tuple(stream[p:p + RUN]), []).append(p)
    cand = []  # (page, stream position): the first words of the page that stand in the book exactly once
    for q, (_, text) in enumerate(pages):
        words = [c for w in text.split() if (c := _core(w))]
        for s in range(min(SKIP, len(words) - RUN + 1)):
            got = pos.get(tuple(words[s:s + RUN]))
            if got and len(got) == 1:
                cand.append((q, _back(stream, got[0], words, s)))
                break
    keep = _rising(cand)
    # a page of formulas, or one whose words come twice: shorter runs, looked for only between its neighbours
    at, more = dict(keep), []
    for q, (_, text) in enumerate(pages):
        if q in at or not at:
            continue
        lo = max((p for x, p in at.items() if x < q), default=-1)
        hi = min((p for x, p in at.items() if x > q), default=len(stream))
        near = {}
        for p in range(lo + 1, min(hi, lo + 3000) - 2):
            near.setdefault(tuple(stream[p:p + 3]), []).append(p)
        words = [c for w in text.split() if (c := _core(w))]
        for s in range(min(SKIP, len(words) - 2)):
            got = near.get(tuple(words[s:s + 3]))
            if got and len(got) == 1 and len("".join(words[s:s + 3])) >= 8:
                more.append((q, max(_back(stream, got[0], words, s), lo + 1)))
                break
    out = {}
    for q, p in _rising(sorted(keep + more)):
        if pages[q][0]:
            i, j, off = where[p]
            out.setdefault((i, j), []).append((off, pages[q][0]))
    return out


def _back(stream: list, p: int, words: list, s: int) -> int:
    """The page's first words often stand in the book more than once ("This ECG was recorded from" opens every
    case of an ECG atlas), so the match is made further in; the words before it that match too are the page's
    own, and its mark goes before them (12-18, a page jump landed after "This ECG")."""
    while s and p and stream[p - 1] == words[s - 1]:
        p, s = p - 1, s - 1
    return p


def _rising(cand: list) -> list:
    """The longest run of candidates whose positions rise with their pages."""
    # pages come in order: the longest run of rising positions is kept, a chance hit falls out
    tails, idx, back = [], [], []
    for c, (_, p) in enumerate(cand):
        x = bisect.bisect_left(tails, p)
        back.append(idx[x - 1] if x else None)
        tails[x:x + 1] = [p]
        idx[x:x + 1] = [c]
    keep, c = [], idx[-1] if idx else None
    while c is not None:
        keep.append(cand[c])
        c = back[c]
    return keep[::-1]


def tag(n: int, label: str) -> str:
    lab = html.escape(label)
    return f'<span epub:type="pagebreak" role="doc-pagebreak" id="pg{n}" title="{lab}" aria-label="{lab}"></span>'


def add_list(epub: bytes, marks: list) -> bytes:
    """The page list itself, for the reader's "go to page": marks = [(href, label)]. ebooklib's own takes every
    element with an epub:type for a page, note links too, so it is written here."""
    if not marks:
        return epub
    li = "".join(f'<li><a href="{h}">{html.escape(x)}</a></li>' for h, x in marks)
    # the nav file is also the book's contents page: the numbers must not show on it
    nav = f'<nav epub:type="page-list" role="doc-pagelist" id="pages" hidden="" style="display:none"><ol>{li}</ol></nav>'
    ncx = '<pageList><navLabel><text>Pages</text></navLabel>' + "".join(
        f'<pageTarget type="{"normal" if x.isdigit() else "special"}" id="pt{n}"'
        + (f' value="{x}"' if x.isdigit() else "") +
        f'><navLabel><text>{html.escape(x)}</text></navLabel><content src="{h}"/></pageTarget>'
        for n, (h, x) in enumerate(marks, 1)) + "</pageList>"
    nums = [int(x) for _, x in marks if x.isdigit()]
    src, buf = zipfile.ZipFile(io.BytesIO(epub)), io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for it in src.infolist():
            data = src.read(it)
            if it.filename.endswith("nav.xhtml"):
                data = data.decode().replace("</body>", nav + "</body>", 1).encode()
            elif it.filename.endswith(".ncx"):
                s = data.decode().replace("</navMap>", "</navMap>" + ncx, 1)
                s = s.replace('content="0" name="dtb:totalPageCount"', f'content="{len(marks)}" name="dtb:totalPageCount"')
                data = s.replace('content="0" name="dtb:maxPageNumber"',
                                 f'content="{max(nums, default=0)}" name="dtb:maxPageNumber"').encode()
            z.writestr(it, data, compress_type=it.compress_type)
    return buf.getvalue()


SPAN = re.compile(r'<span\b[^>]*role="doc-pagebreak"[^>]*(?:/>|></span>)')
LISTS = re.compile(r'<nav\b[^>]*role="doc-pagelist".*?</nav>|<pageList>.*?</pageList>', re.S)


def out_of_text(xhtml: str) -> str:
    """Page marks set before their paragraph instead of inside it, so a translator never sees them."""
    def one(m):
        s = SPAN.findall(m.group())
        return "".join(s) + SPAN.sub("", m.group()) if s else m.group()
    return re.sub(r"<(p|h[1-6])\b[^>]*>.*?</\1>", one, xhtml, flags=re.S)
