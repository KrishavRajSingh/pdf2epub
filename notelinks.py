"""Pair each note marker in the prose with its note, so a tap opens the note and another tap goes back.

ponytail (Unidentified_Snail 12-17): an AI-made EPUB of a 550k-word history book had 2,900 tappable notes, ours
none. The converter already raises markers ("text¹²") and gathers notes at a chapter's end ("12 Smith 1914: 4.").
Here they are paired by number, order and place. A wrong link is worse than none: whatever is not clear stays
plain text, as it was.

Rows are the book's files as build_epub writes them: a list of chapters, each a list of (kind, text).
"""
import re
from collections import defaultdict

SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"
DIGIT = str.maketrans(SUP, "0123456789")
MARK = re.compile(f"[{SUP}]+")
UNIT = re.compile(r"(?:^|[^^\W\d_]|[\s\d(/])(?:[kcdmµ]?m|ft|in|mi|yd)$")  # "400 km²" is an area, not note 2
IT = "\ue010\ue011\ue012\ue013"  # app.IT_ON / IT_OFF, BO_ON / BO_OFF
# "12 Smith", "12. Smith", "¹²Smith", "1https://..." ("1st" is no note)
HEAD = re.compile(rf"^([{IT}\s]*[\[(]?)(\d{{1,4}}|[{SUP}]{{1,4}})([\])]?\.?)(?=[{IT}]*\s+\S|[{IT}]*[A-Z“‘\"]|"
                  r"(?!(?:st|nd|rd|th)\b)[a-z]{3})")
BACK = re.compile(r"^(?:end\s?notes?|notes?(?: (?:to|on) .{3,60})?|notes and references|references and notes|notas|anmerkungen)$", re.I)
BACK_END = re.compile(r"^(?:(?:select(?:ed)? )?bibliography|works cited|references|index|acknowledge?ments?|glossary|about the author.*|"
                      r"further reading|credits|appendix.*)$", re.I)


def number(t: str):
    """The number a note opens with, or None."""
    m = HEAD.match(t)
    return int(m.group(2).translate(DIGIT)) if m else None


def _split_merged(rows, wanted, have):
    """"103 https://... 104 Cf. Glossary." is two notes when 104 has a marker and no note of its own."""
    out = []
    for k, t in rows:
        while k == "fn" and isinstance(t, str) and (n := number(t)) is not None and n + 1 in wanted and n + 1 not in have:
            m = re.search(rf"(?<=[.)\]”’\"/\d{IT}])\s+(?={n + 1}[{IT}]*\s+[{IT}]*[^\W\d_a-z])", t[len(str(n)):])
            if not m:
                break
            cut = len(str(n)) + m.start()
            out.append((k, t[:cut]))
            have.add(n + 1)
            t = t[cut:].lstrip()
        out.append((k, t))
    return out


def _pair(notes, refs):
    """[(note, ref)] for one group: notes and refs are [(number, where)] in reading order."""
    by_n, by_r = defaultdict(list), defaultdict(list)
    for p, (n, _) in enumerate(notes):
        by_n[n].append(p)
    for p, (n, _) in enumerate(refs):
        by_r[n].append(p)
    got = {}
    for n, ps in by_n.items():
        # numbering that starts again on every page: the k-th "1" belongs to the k-th marker, when none is missing
        if len(ps) == len(by_r[n]):
            got.update(zip(ps, by_r[n]))
    # one note, several marks that read like it ("10²"): the one standing between its neighbours' markers
    for n, ps in by_n.items():
        if len(ps) == 1 and len(by_r[n]) > 1:
            lo = max((r for p, r in got.items() if p < ps[0]), default=-1)
            hi = min((r for p, r in got.items() if p > ps[0]), default=len(refs))
            fit = [r for r in by_r[n] if lo < r < hi]
            if len(fit) == 1:
                got[ps[0]] = fit[0]
    # notes run in the order of their markers; a pair that crosses its neighbours on both sides is a chance hit
    keep, order = [], sorted(got.items())
    for q, (p, r) in enumerate(order):
        before, after = [x for _, x in order[max(0, q - 2):q]], [x for _, x in order[q + 1:q + 3]]
        wrong = sum(x > r for x in before) + sum(x < r for x in after)
        if wrong < 2 or wrong * 2 < len(before) + len(after):
            keep.append((notes[p][1], refs[r][1]))
    return keep


def _title(t: str) -> str:
    """"5. Shackleton", "CHAPTER 5: SHACKLETON" -> "shackleton"."""
    t = re.sub(rf"^[{IT}\s]*(?:(?:chapter|part)\s+)?(?:\d{{1,3}}|[IVXL]{{1,6}})\s*[.:)\u2014\u2013-]+\s*(?=\S)", "", t, flags=re.I)
    return re.sub(r"[\W_]", "", t).lower()


def _back_groups(chapters, by_ch):
    """Endnotes that stand under their chapter's name in the back: [((first, last file), [(number, (chapter, row))])].

    (Snail 12-17, Falklands) "SHACKLETON" / "3 This led to ..." in the Notes is chapter "5. Shackleton". The name
    and the number together are certain, so a note missing in between costs only itself. A paragraph can hold a
    whole chapter's notes, its name too ("COMMUNICATIONS AND CONDOMINIUMS 1 Official Record ... 2 Official"):
    such a one is cut into its notes first."""
    start = next((i for i, ch in enumerate(chapters) if i > len(chapters) * 0.3 and ch and ch[0][0] in ("h1", "h2", "part")
                  and isinstance(ch[0][1], str) and BACK.match(ch[0][1].strip(" .:" + IT))), None)
    if start is None:
        return []
    heads = [(i, _title(ch[0][1])) for i, ch in enumerate(chapters[:start])
             if ch and ch[0][0] == "h1" and isinstance(ch[0][1], str)]
    span = {}
    for q, (i, name) in enumerate(heads):
        if len(name) >= 5:
            # two chapters of one name ("Italy" twice) can't be told apart by it
            span[name] = None if name in span else (i, heads[q + 1][0] - 1 if q + 1 < len(heads) else start - 1)
    groups, at = [], None
    for i in range(start, len(chapters)):
        rows = []
        for j, (k, t) in enumerate(chapters[i]):
            if not isinstance(t, str) or i == start and j == 0:
                rows.append((k, t))
                continue
            if k in ("h1", "h2", "part", "s2", "s3"):
                if BACK_END.match(t.strip(" .:" + IT)):
                    if rows or i > start:
                        chapters[i] = rows + chapters[i][j:] if rows else chapters[i]
                    return [g for g in groups if g[1]]
                at = span.get(_title(t))
                if at:
                    groups.append((at, []))
                rows.append((k, t))
                continue
            m = re.match(rf"([^\da-z]{{5,90}}?)\s+(?=1[{IT}]*\s)", t)  # the chapter's name run into its notes
            if m and span.get(_title(m.group(1))):
                at = span[_title(m.group(1))]
                groups.append((at, []))
                rows.append(("h2", m.group(1)))
                t = t[m.end():]
            if k != "p" or not at:
                rows.append((k, t))
                continue
            marks = {x for c in range(at[0], at[1] + 1) for x, _ in by_ch.get(c, ())}
            have = {x for x, _ in groups[-1][1]}
            for q, x in chapters[i][j + 1:]:  # the notes still to come, up to the next chapter's name
                if q != "p" or not isinstance(x, str) or number(x) is None:
                    break
                have.add(number(x))
            for _, piece in _split_merged([("fn", t)], marks, have):
                if (x := number(piece)) is not None:
                    groups[-1][1].append((x, (i, len(rows))))
                rows.append(("p", piece))
        chapters[i] = rows
    return [g for g in groups if g[1]]


def _back_runs(chapters):
    """Endnotes at the back of the book: [[(number, (chapter, row))]], one run per "1, 2, 3 ..."."""
    runs, inside = [], False
    for i, ch in enumerate(chapters):
        for j, (k, t) in enumerate(ch):
            if not isinstance(t, str):
                continue
            if k in ("h1", "h2", "part", "s2", "s3"):
                name = t.strip(" .:" + IT)
                if BACK.match(name):
                    inside = i > len(chapters) * 0.3
                elif BACK_END.match(name):
                    inside = False
            elif k == "p" and inside and (n := number(t)) is not None:
                if n == 1 or not runs:
                    runs.append([])
                if not runs[-1] or runs[-1][-1][0] < n <= runs[-1][-1][0] + 3:
                    runs[-1].append((n, (i, j)))
    return [r for r in runs if len(r) >= 3 and r[0][0] == 1]


def _pair_back(runs, refs):
    """Walk the runs and the markers side by side. A run is linked only when the markers it meets are its own:
    nearly all of them found, and the prose's numbering ends where the run ends."""
    # a chapter whose markers or notes are missing must not push its neighbour's notes onto it: unless both
    # sides count the same chapters, only a run of a length no other run has can be told apart
    prose = [p for p, (n, _) in enumerate(refs) if n == 1 and [m for m, _ in refs[p:p + 3]] == [1, 2, 3]]
    sizes = [run[-1][0] for run in runs]
    same = len(prose) == len(runs)
    out, at = [], 0
    for run in runs:
        if not same and sizes.count(run[-1][0]) > 1:
            continue
        start = at
        while True:
            first = next((p for p in range(start, len(refs)) if refs[p][0] == 1), None)
            if first is None:
                break
            pairs, p, last = [(run[0][1], refs[first][1])], first, first
            for n, where in run[1:]:
                q = p + 1
                while q < len(refs) and refs[q][0] != n and refs[q][0] != 1 and not n < refs[q][0] <= n + 5:
                    q += 1
                if q < len(refs) and refs[q][0] == n:
                    pairs.append((where, refs[q][1]))
                    p = last = q
            more = [n for n, _ in refs[last + 1:last + 4]]
            if len(pairs) >= 0.8 * len(run) and run[-1][0] + 1 not in more[:2]:
                out += pairs
                at = last + 1
                break
            start = first + 1
            if start - at > 400:  # this run's chapter lost its markers: leave it, go on with the next run
                break
    return out


def _marks(chapters):
    """{chapter: [(number, (chapter, row, k-th marker of that row))]}"""
    by_ch = defaultdict(list)
    for i, ch in enumerate(chapters):
        for j, (k, t) in enumerate(ch):
            if k not in ("p", "tcap") or not isinstance(t, str):  # (a table's caption carries notes too)
                continue
            for o, m in enumerate(MARK.finditer(t)):
                n = int(m.group().translate(DIGIT))
                if 0 < n < 2000 and not (n in (2, 3) and UNIT.search(t[max(0, m.start() - 6):m.start()])):
                    by_ch[i].append((n, (i, j, o)))
    return by_ch


def _tidy(chapters):
    """Notes that stand in the wrong place, put with the others: a note left in the middle of the prose (83 in
    the Black Death book, "13 Pollitzer 1954: 205-6." between two halves of a paragraph), and two on one line.

    A paragraph opening on a number may be a list, a table row or a heading, so it moves only when the notes
    around it skip exactly its number and its marker stands in the text just above."""
    by_ch = _marks(chapters)
    noted = {i: {number(t) for k, t in ch if k == "fn" and isinstance(t, str)} - {None} for i, ch in enumerate(chapters)}
    # numbering that starts again at 1 is another chapter's: its "note 5" says nothing about this one's
    # (the marker of note 1 may stand in the chapter's title, so a note 1 of its own opens one too)
    opens = {i for i, ms in by_ch.items() if ms and ms[0][0] == 1} | {i for i, ns in noted.items() if 1 in ns}

    def scope(i):
        lo = next((c for c in range(i, max(i - 5, -1), -1) if c in opens), max(i - 4, 0))
        return range(lo, i + 1 if i + 1 in opens else i + 2)

    def near(table, i):
        return [x for c in scope(i) for x in table.get(c, ())]
    for i, ch in enumerate(chapters):
        if not near(noted, i):
            continue
        rows, moved = [], []
        for j, (k, t) in enumerate(ch):
            n = number(t) if k == "p" and isinstance(t, str) else None
            if n and not re.match(rf"[{IT}\s]*\d+[\])]?\.", t):  # ("1. Introduction" is a list or a heading)
                have = set(near(noted, i)) | {number(x) for _, x in moved}
                above = any(m == n and (c < i or r[1] < j) for c in range(i - 1, i + 1) for m, r in by_ch.get(c, ()))
                if n not in have and above and (n - 1 in have or n - 2 in have or n == 1) and (n == 1 and 2 in have or n > 1):
                    moved.append(("fn", t))
                    continue
            rows.append((k, t))
        if moved:
            # into number order among this chapter's notes
            fns = [r for r in rows if r[0] == "fn"]
            rows = [r for r in rows if r[0] != "fn"]
            for r in moved:
                at = next((q for q, x in enumerate(fns) if (number(x[1]) or 0) > number(r[1])), len(fns))
                fns.insert(at, r)
            chapters[i] = rows + fns
            noted[i] = {number(t) for _, t in fns} - {None}
    for i, ch in enumerate(chapters):
        if noted.get(i):
            chapters[i] = _split_merged(ch, {n for n, _ in near(by_ch, i)}, set(near(noted, i)))
            noted[i] = {number(t) for k, t in chapters[i] if k == "fn"} - {None}
    return chapters


def link(chapters):
    """(chapters, refs, notes): refs[(chapter, row)] = {k-th marker: link number}, with notes merged on one
    line set apart; notes[(chapter, row)] = link number; plus where each link's two ends are."""
    # twice: "119" cut off the end of note 118 is what lets the stray "120" join the notes
    chapters = _tidy(_tidy([list(ch) for ch in chapters]))
    groups = _back_groups(chapters, _marks(chapters))
    by_ch = _marks(chapters)
    marks = [r for i in sorted(by_ch) for r in by_ch[i]]
    pairs, prev, left = [], -1, []
    for i, ch in enumerate(chapters):
        if not any(k == "fn" for k, _ in ch):
            continue
        window = [r for c in range(prev + 1, i + 1) for r in by_ch[c]]
        prev = i
        notes = [(n, (i, j)) for j, (k, t) in enumerate(ch)
                 if k == "fn" and isinstance(t, str) and (n := number(t)) is not None]
        got = _pair(notes, window)
        pairs += got
        done = {a for a, _ in got}
        left += [x for x in notes if x[1] not in done]
    # a section that starts mid-page: the notes at that page's foot went to the section after their marker
    used = {r for _, r in pairs}
    for n, at in left:
        near = [r for c in range(at[0] - 4, at[0] + 2) for m, r in by_ch[c] if m == n and r not in used]
        twins = [x for m, x in left if m == n and abs(x[0] - at[0]) <= 4]
        if len(near) == 1 and len(twins) == 1:
            pairs.append((at, near[0]))
            used.add(near[0])
    for (a, b), notes in groups:
        got = _pair(notes, [r for c in range(a, b + 1) for r in by_ch[c] if r[1] not in used])
        pairs += got
        used |= {r for _, r in got}
    free = [] if groups else [r for r in marks if r[1] not in used]
    if len(free) >= 3:
        pairs += _pair_back(_back_runs(chapters), free)
    refs, notes, ends = defaultdict(dict), {}, {}
    for k, (note, ref) in enumerate(sorted(pairs, key=lambda x: x[1]), 1):
        refs[ref[:2]][ref[2]] = k
        notes[note] = k
        ends[k] = (ref[0], note[0])  # the files the marker and the note stand in
    return chapters, dict(refs), notes, ends


def mark_html(text_html: str, links: dict, ends: dict) -> str:
    """The paragraph's markers as links to their notes; text_html is the escaped paragraph."""
    k = -1

    def one(m):
        nonlocal k
        k += 1
        x = links.get(k)
        return m.group() if x is None else (
            f'<a epub:type="noteref" role="doc-noteref" id="r{x}" href="ch{ends[x][1] + 1}.xhtml#n{x}" '
            f'style="text-decoration:none">{m.group()}</a>')
    return MARK.sub(one, text_html)


def note_html(text_html: str, x: int, ends: dict) -> str:
    """A note's own number as the way back to its marker."""
    return HEAD.sub(lambda m: f'{m.group(1)}<a role="doc-backlink" href="ch{ends[x][0] + 1}.xhtml#r{x}">'
                              f"{m.group(2)}{m.group(3)}</a>", text_html, count=1)
