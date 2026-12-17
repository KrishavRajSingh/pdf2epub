"""Footnote markers and their notes are tappable both ways (Snail 12-17); unclear ones stay plain text.
Run: python3 test_notelinks.py"""
import io
import re
import xml.etree.ElementTree as ET
import zipfile

import app
import book_translate
import notelinks

FILL = " The plague went on along the coast and the towns there lost a third of their people."


def pairs(chapters):
    """{(marker's words, note text)} of the linked ones."""
    ch, refs, notes, _ = notelinks.link(chapters)
    back = {x: at for at, x in notes.items()}
    out = []
    for (i, j), d in sorted(refs.items()):
        ms = list(notelinks.MARK.finditer(ch[i][j][1]))
        out += [(ch[i][j][1][:ms[o].start()].split()[-1], ch[back[x][0]][back[x][1]][1]) for o, x in sorted(d.items())]
    return out


def foot():
    # sections of one chapter are files of their own; the numbering runs on, "29. 30" share a line,
    # km² is an area, note 4 has no marker
    ch = [[("h1", "One"), ("p", "It came by ship.¹ It was 400 km² wide.²" + FILL), ("fn", "1 Smith 1914: 4."),
           ("fn", "2 Jones 1920: 455. 3 Cf. Glossary.")],
          [("h2", "Two"), ("p", "Rats died first.³ Then men." + FILL), ("p", "It ended.⁵"), ("fn", "4 Lost."), ("fn", "5 Hall 1999.")]]
    got = pairs(ch)
    assert got == [("ship.", "1 Smith 1914: 4."), ("wide.", "2 Jones 1920: 455."), ("first.", "3 Cf. Glossary."),
                   ("ended.", "5 Hall 1999.")], got


def glued():
    assert [notelinks.number(t) for t in ("1https://github.com/x", "2In addition", "¹²Smith", "1st of May", "1914", "* Star")] \
        == [1, 2, 12, None, None, None]


def per_page():
    # numbering starts again on every page: k-th "1" to k-th "1"; with one marker lost nothing is guessed
    ps = [("p", "Aa.¹ Bb.²"), ("p", "Cc.¹ Dd.²")]
    fn = [("fn", "1 A."), ("fn", "2 B."), ("fn", "1 C."), ("fn", "2 D.")]
    assert [n for _, n in pairs([ps + fn])] == ["1 A.", "2 B.", "1 C.", "2 D."]
    assert [n for _, n in pairs([[("p", "Aa. Bb.²"), ps[1]] + fn])] == ["2 B.", "2 D."]


def stray():
    ch = [[("p", "It came.¹ It went.² It stayed.³"), ("p", "2 Pollitzer 1954: 205."), ("p", "Prose goes on."),
           ("p", "4 men were lost."), ("fn", "1 Smith."), ("fn", "3 Hall.")]]
    out, _, notes, _ = notelinks.link(ch)
    assert [t for k, t in out[0] if k == "fn"] == ["1 Smith.", "2 Pollitzer 1954: 205.", "3 Hall."], out
    assert ("p", "4 men were lost.") in out[0] and len(notes) == 3


def endnotes():
    body = [[("h1", f"Chapter {c}")] + [("p", f"C{c}n{n} word.{str(n).translate(app.SUP)}" + FILL) for n in range(1, 6)]
            for c in (1, 2, 3)]
    back = [[("h1", "Notes"), *[r for c in (1, 2, 3) for r in
             [("h2", f"Chapter {c}")] + [("p", f"{n}. Source c{c}n{n}, 1990.") for n in range(1, 6)]]],
            [("h1", "Bibliography"), ("p", "1 Not a note.")]]
    got = pairs(body + back)
    assert len(got) == 15, got
    plain = notelinks.link(body + back)
    ch, refs, notes, _ = plain
    where = {x: at for at, x in notes.items()}
    for (i, j), d in refs.items():
        src = re.match(r"C(\d)n(\d)", ch[i][j][1]).group().lower()
        assert all(src in ch[where[x][0]][where[x][1]][1] for x in d.values()), (src, d)
    # chapter 2's markers are lost: its notes must not slide onto chapter 3's
    body[1] = [("h1", "Chapter 2"), ("p", FILL)]
    ch, refs, notes, _ = notelinks.link(body + back)
    where = {x: at for at, x in notes.items()}
    for (i, j), d in refs.items():
        src = re.match(r"C(\d)n(\d)", ch[i][j][1]).group().lower()
        assert all(src in ch[where[x][0]][where[x][1]][1] for x in d.values()), (src, ch[i][j][1])


def endnotes_by_name():
    """(Falklands 12-17) notes under their chapter's name; a whole chapter's notes, name and all, in one paragraph."""
    body = [[("h1", "1. Origins of the Dispute"), ("p", "Aa.¹ Bb.² Cc.³")], [("h1", "2. Shackleton"), ("p", "Dd.¹ Ee.²")],
            [("h2", "A table"), ("p", "Ff.³")], [("h1", "3. Alarm Bells"), ("p", "Gg.¹ Hh.²")]]
    back = [[("h1", "NOTES"), ("s2", "ORIGINS OF THE DISPUTE"), ("p", "1 Hunt, p. 131."), ("p", "3 ‘In brief."),
             ("p", "SHACKLETON 1 Record, cols. 424–434. 2 Official Record. 3 Phipps 1977."),
             ("s2", "ALARM BELLS"), ("p", "1 Lewin 1983. 2 Letter 1984.")], [("h1", "Bibliography"), ("p", "1 Not a note.")]]
    assert pairs(body + back) == [("Aa.", "1 Hunt, p. 131."), ("Cc.", "3 ‘In brief."), ("Dd.", "1 Record, cols. 424–434."),
                                  ("Ee.", "2 Official Record."), ("Ff.", "3 Phipps 1977."), ("Gg.", "1 Lewin 1983."),
                                  ("Hh.", "2 Letter 1984.")], pairs(body + back)


def check_epub(data):
    """Every page parses and every link inside the book lands on something; returns the note links."""
    z = zipfile.ZipFile(io.BytesIO(data))
    ids, hrefs = set(), []
    for n in z.namelist():
        if n.endswith(".xhtml"):
            base = n.rsplit("/", 1)[0] + "/"
            for el in ET.fromstring(z.read(n)).iter():
                if el.get("id"):
                    assert (n, el.get("id")) not in ids, ("id twice", n, el.get("id"))
                    ids.add((n, el.get("id")))
                h = el.get("href") or ""
                if "#" in h and "://" not in h:
                    f, a = h.split("#")
                    hrefs.append((base + f if f else n, a))
    lost = [h for h in hrefs if h not in ids]
    assert not lost, lost[:5]
    return [a for _, a in hrefs if re.fullmatch(r"[nr]\d+", a)]


def epub_and_translation():
    ch = [[("h1", "One"), ("p", "It came by <ship>.¹ It & they left.²"), ("fn", "1 Smith 1914."), ("fn", "2 Jones & Co 1920.")]]
    data = app.build_epub(ch, "T", "A")
    assert sorted(check_epub(data)) == ["n1", "n2", "r1", "r2"]
    page = zipfile.ZipFile(io.BytesIO(data)).read("EPUB/ch1.xhtml").decode()
    assert 'epub:type="noteref"' in page and 'epub:type="footnote"' in page and "&lt;ship&gt;" in page, page
    import json
    seen = []

    def ask(prompt, lang):  # a model that keeps the tags
        items = json.loads(prompt.split("\n\n", 1)[1])
        seen.extend(items)
        return json.dumps([i.replace("came", "kam") for i in items])
    out = book_translate.translate_epub(data, "de", ask)
    assert sorted(check_epub(out)) == ["n1", "n2", "r1", "r2"]
    assert not any("noteref" in s for s in seen), seen  # long attributes cost tokens and get broken

    def bad(prompt, lang):  # a model that drops tags: plain text, the number stays, no dead link
        return json.dumps([re.sub(r"<[^>]+>", "", i).replace("&", "&amp;") for i in json.loads(prompt.split("\n\n", 1)[1])])
    out = book_translate.translate_epub(data, "de", bad)
    check_epub(out)
    assert "¹" in zipfile.ZipFile(io.BytesIO(out)).read("EPUB/ch1.xhtml").decode()


if __name__ == "__main__":
    foot(); glued(); per_page(); stray(); endnotes(); endnotes_by_name(); epub_and_translation()
    print("ok: notes link both ways, unclear ones stay text")
