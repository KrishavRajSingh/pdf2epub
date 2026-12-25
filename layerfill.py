"""Put back what a page reader lost, from the scan's own OCR layer: whole printed lines, and paragraph breaks.

ponytail (Linda 12-25, two paid novels, Internet Archive layer): Drive skips the lines beside a two-line drop cap
("Once certain Zach was breathing normally, Laura" | "Once" | "he had done so sooner": the line between is gone, at
nearly every chapter), once lost three paragraphs in the middle of a page, and ran speakers together where the print
indents a new line (~300 places in two books). The layer's letters are worse than Drive's but its words are all there
and it knows where each line starts. Nothing here corrects a word: a run of layer words goes in only where the words
on both sides of it match, only when the reader has none of it, and a break goes in only at a printed indent."""
import re
import statistics
from difflib import SequenceMatcher

_key = lambda w: re.sub(r"[\W_]+", "", w).lower()
_END = re.compile(r"[.!?…:][\"'”’)]*$|[-—–][\"”’']+$|[\"”]$")
_CAP = re.compile(r"[\"'“‘¡¿(]*[A-Z0-9À-Ý]")
_WORD = re.compile(r"[\"'“‘(]*[A-Za-zÀ-ÿ]+(?:[-'’—–][A-Za-zÀ-ÿ]+)*[-—–]?[.,;:!?…]*[\"'”’)]*[.,;:!?]*$")
RUN_MAX = 260  # words: a lost half page; more is a page the reader and the layer order differently


def _lines(page) -> list:
    """The layer's printed lines top to bottom: [(x0, y0, y1, [words])], pieces on one baseline joined."""
    rows = {}
    for w in page.get_text("words"):
        rows.setdefault((w[5], w[6]), []).append(w)
    out = []
    for ws in rows.values():
        x0, y0, x1, y1 = ws[0][0], min(w[1] for w in ws), ws[-1][2], max(w[3] for w in ws)
        last = out[-1] if out else None
        if last and x0 >= last[4] - 2 and min(y1, last[2]) - max(y0, last[1]) > 0.5 * min(y1 - y0, last[2] - last[1]):
            last[3].extend(w[4] for w in ws)
            last[4] = max(last[4], x1)
        else:
            out.append([x0, y0, y1, [w[4] for w in ws], x1])
    return out


def _indents(lines, height: float) -> dict:
    """{line index: indent in line heights}, measured from the page's own left edge, which a crooked scan tilts.
    Empty when no straight edge holds enough lines (verse, a list, two columns)."""
    body = [j for j, ln in enumerate(lines) if len(ln[3]) >= 3 and .06 < ln[1] / height < .95]
    if len(body) < 8:
        return {}
    h = statistics.median(lines[j][2] - lines[j][1] for j in body) or 1
    best = None
    for u in body:
        for v in body:
            dy = lines[v][1] - lines[u][1]
            if dy < height * .15:
                continue
            slope = (lines[v][0] - lines[u][0]) / dy
            if abs(slope) > .04:
                continue
            res = [lines[j][0] - lines[u][0] - slope * (lines[j][1] - lines[u][1]) for j in body]
            score = sum(abs(e) < .25 * h for e in res) - 2 * sum(e < -.4 * h for e in res)
            if best is None or score > best[0]:
                best = (score, slope, u)
    if not best or best[0] < max(4, len(body) * .2):
        return {}
    _, slope, u = best
    ind = {j: (ln[0] - lines[u][0] - slope * (ln[1] - lines[u][1])) / h for j, ln in enumerate(lines)}
    # one block of prose: nearly every line is flush or a paragraph's indent
    return ind if sum(abs(ind[j]) < .4 or .7 <= ind[j] <= 3.4 for j in body) >= .85 * len(body) else {}


def repair(page, text: str) -> str:
    lines = _lines(page)
    ind = _indents(lines, page.rect.height)
    if not ind or not text.strip():
        return text
    lay = []  # [key, printed word, line, first in line]
    for j, ln in enumerate(lines):
        for k, w in enumerate(ln[3]):
            if lay and k == 0 and lay[-1][1][-1:] in "-\u00ad" and len(lay[-1][1]) > 1 and w[:1].islower():
                lay[-1][1] = lay[-1][1][:-1] + w  # "break-" + "fast"
                lay[-1][0] = _key(lay[-1][1])
            elif _key(w):
                lay.append([_key(w), w, j, k == 0])
    toks = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", re.sub("([-\u00ad]) (?=[a-z])", "\\1\u2060", text))]
    toks = [t for t in toks if _key(t[2])]
    if len(lay) < 40 or len(toks) < 25:
        return text
    a, b = [t[0] for t in lay], [_key(t[2]) for t in toks]
    ops = SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    same = {i + k: j + k for op, i, i2, j, _ in ops if op == "equal" for k in range(i2 - i)}
    if len(same) < .8 * len(toks):
        return text  # the layer is junk, or the reader read another order
    starts = {k for k, t in enumerate(toks) if k == 0 or "\n" in text[toks[k - 1][1]:t[0]]}
    edits = []  # (from, to, new text)
    for n, (op, i, i2, j, j2) in enumerate(ops):
        if op == "equal" or not i2 - i >= 4:
            continue
        run, had = lay[i:i2], b[j:j2]
        # an ornament under the chapter title, read as letters: "eae", "ay) ea a", "Si SS ee"
        while n <= 6 and run and (size := sum(t[2] == run[0][2] for t in run)) <= 5 and len(lines[run[0][2]][3]) <= 5 \
                and sum(len(t[0]) for t in run[:size]) / size < 3.3:
            run = run[size:]
        if len(run) < 4:
            continue
        if len(run) > RUN_MAX or n == 0 or n == len(ops) - 1 or len(had) > max(3, .34 * len(run)):
            continue
        # the reader's few words in the hole are the run's own ("Once", a letter short "aura") or a lost word's rest
        keys = [t[0] for t in run]
        if any(h not in keys and not any(k.endswith(h) or h.endswith(k) for k in keys + [a[i - 1]]) for h in had if len(h) > 1):
            # the big letter printed beside the lines, read as the word it starts: "Once" after "nce certain"
            if not (len(had) == 1 and n <= 6):
                continue
        words = [t[1] for t in run]
        if sum(len(t[0]) for t in run) / len(run) < 3.3:
            continue  # a running head read as letters ("Tims Tunnel A ms ee na"); prose runs over 4 a word
        if sum(bool(_WORD.fullmatch(w)) for w in words) < .8 * len(words) \
                or sum(len(_key(w)) > 1 or w in "aAI" for w in words) < .85 * len(words):
            continue
        flat = " " + " ".join(b) + " "
        if any(" " + " ".join(g) + " " in flat for g in (keys[:4], keys[-4:])):
            # the reader has it, somewhere else on the page: leave it, unless all it has is a scrap line of the same
            # words near the top ("Ramon Zach to Zach telling Laura of" over "amon awoke when Zach came")
            pool = set(keys) | set(a[max(0, i - 12):i])
            scrap = next((m for m in re.finditer(r"[^\n]+", text[:400]) if 4 <= len(m.group().split()) <= 10
                          and any(" ".join(g) in " ".join(map(_key, m.group().split())) for g in (keys[:4], keys[-4:]))
                          and all(_key(w) in pool or _key(w)[1:] in pool for w in m.group().split())), None)
            if not scrap or scrap.end() > toks[j - 1][0]:
                continue
            edits.append((scrap.start(), min(len(text), scrap.end() + 2), ""))
        if any(re.sub(r"\W", "", w).isupper() for w in words if len(w) > 3) and len({t[2] for t in run}) == 1:
            continue  # a running head
        new = ""
        for k, t in enumerate(run):
            brk = t[3] and .8 <= ind[t[2]] <= 3.2 and _CAP.match(t[1])
            new += ("\n\n" if brk else " " if k else "") + t[1]
        nxt = lay[i2]
        tail = "\n\n" if nxt[3] and .8 <= ind[nxt[2]] <= 3.2 and _CAP.match(nxt[1]) else " "
        edits.append((toks[j - 1][1], toks[j2][0], ("" if new.startswith("\n") else " ") + new + tail))
    held = [(x, y) for x, y, _ in edits]
    for i, k in same.items():
        t = lay[i]
        if not (t[3] and .8 <= ind[t[2]] <= 3.2) or k in starts or not k or not _CAP.match(toks[k][2]):
            continue
        if k > 1 and _key(toks[k - 1][2]) == "i" and k - 1 not in same.values() and k - 1 not in starts:
            k -= 1  # the layer lost the "I" that opens the line
        x, y = toks[k - 1][1], toks[k][0]
        if _END.search(toks[k - 1][2]) and not any(p <= x < q for p, q in held) and same.get(i - 1, k - 1) >= k - 1:
            edits.append((x, y, "\n\n"))
    # a break the print does not have: a full line and the next one right under it, in the middle of a sentence. The
    # reader cuts the lines beside a big first letter off, and the chapter finder then takes them for the title
    right = sorted(ln[4] for ln in lines)[int(len(lines) * .7)]
    back = {k: i for i, k in same.items()}
    whole = {t[0]: t for t in lay}
    for k in sorted(starts):
        if not k or any(p <= toks[k - 1][1] < q for p, q in held):
            continue
        x, y, prev = toks[k - 1][1], toks[k][0], toks[k - 1][2]
        if prev[-1:] == "-" and toks[k][2][:1].islower() and b[k - 1] + b[k] in whole:
            edits.append((x - 1, y, ""))  # "grap-" | "pling"
            continue
        i = back.get(k)
        if not i or not lay[i][3] or not re.search(r"[a-z,;]$", prev):
            continue
        last = lay[i - 1][0]  # "th": the word may be cut at the scan's edge in one of the two
        if last != b[k - 1] and not (len(last) > 1 and b[k - 1].startswith(last)):
            continue
        beside = k <= 25 and max(ind[lay[i - 1][2]], ind[lay[i][2]]) >= 1.4  # a line beside the big letter
        if not (toks[k][2][:1].islower() and not toks[k][2].startswith("www") or beside and toks[k][2][:1].isalpha()):
            continue  # a page number, an address, a list's next line
        up, ln = lines[lay[i - 1][2]], lines[lay[i][2]]
        if up[4] > right - 1.5 * (up[2] - up[1]) and ln[1] - up[1] < 1.9 * (up[2] - up[1]):
            edits.append((x, y, " "))
    for x, y, new in sorted(edits, reverse=True):
        text = text[:x] + new + text[y:]
    return text


def glue_cap(text: str) -> str:
    """"T" on a line of its own over "he next morning": one word again. "A" and "I" are words too and stay."""
    return re.sub(r"(?m)^([B-HJ-Z])\n\n(?=[a-z]\S*(?: \S+){3})", r"\1", text[:500]) + text[500:]


def open_cap(page, text: str, read_cap, raw: str = "") -> tuple:
    """(text, opening words or ""): the big first letter back on a chapter's first paragraph, when the reader began it
    in lowercase ("aura resolved to keep") and the layer has only noise for it. read_cap(page, bbox) reads the letter
    off the picture; the box is the line's first word in the layer. raw is the reader's text before repair(): it often
    leaves the word whole on a line of its own ("nce certain Zach" ... "Once")."""
    paras = text.split("\n\n")
    for q, p in enumerate(paras[:5]):
        ws = p.split()
        if len(ws) < 6 or not ws[0][:1].islower():
            continue
        if any(len(x.split()) > 12 for x in paras[:q]):
            return text, ""  # the page runs on from the last one
        want = [_key(w) for w in ws[:5]]
        pw = page.get_text("words")
        keys = [_key(w[4]) for w in pw]
        for k in range(min(len(pw) - 3, 40)):
            if keys[k + 1:k + 3] == want[1:3]:
                stray = [x.strip() for x in (raw or text).split("\n\n")[:q + 4]
                         if re.fullmatch(r"[A-Z]\w*", x.strip()) and x.strip()[1:] == ws[0]]
                one = re.sub(r"[\W_]", "", pw[k][4])
                if stray:
                    cap = stray[0][0]
                elif len(one) == 1 and one.isupper() and one.lower() != want[0]:
                    cap = one  # "T" for "The": the layer kept the big letter and lost the small ones
                elif one[:1].isupper() and one[1:] == re.sub(r"[\W_]", "", ws[0]):
                    cap = one[0]  # the layer has letter and word as one: "Zach"
                else:
                    own = keys[k] == want[0]
                    side = re.sub(r"[\W_]", "", pw[k - 1][4]) if own and k else ""
                    x0, y0, x1, y1 = pw[k if own else k + 1][:4]
                    if not own:  # the layer lost the word's small letters too ("LL sunset"): look left of where it stood
                        x0 -= (len(want[0]) * .5 + .3) * (y1 - y0)
                    if side and side.isalpha() and side[0].isupper() and len(set(side.lower())) == 1 and pw[k - 1][3] > y0:
                        cap = side[0]  # "C" "oncealed", "Zz," "ach": the letter as a word of its own
                    else:
                        up = (y1 - y0) * .5  # a letter can stand well above its line (White Palace's thin "T")
                        cap = read_cap(page, (x0, y0, x1, y1)) or read_cap(page, (x0, y0 - up, x1, y1 - up)) \
                            or ("I" if own and k and pw[k - 1][4] in ("|", "l", "I") else "")
                if not cap:
                    return text, ""
                first = re.search(r"[\"“”]", p)
                quote = '"' if first and re.match(r"[.,!?—-]", p[first.start() - 1]) else ""
                paras[q] = quote + cap + p.lstrip()
                return "\n\n".join(paras), quote + cap + " ".join(ws[:4])
        return text, ""
    return text, ""
