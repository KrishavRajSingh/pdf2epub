"""An edited volume read by OCR: contents with titles over two lines and authors in capitals under them.

ponytail (Jon 12-11, Trap Door): every author line was a contents entry, so the author under each essay
title opened a chapter; "KNOWN UNKNOWNS:" lost its subtitle; the middle contents page (page numbers in a
column, no heading) and the essays' endnotes (1, 2, 3 ...) were read as contents; quoted titles in the
Publication History and index lines opened chapters again.
Run: python3 test_anthology_bylines.py
"""
import os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import app as pdf2epub

ESSAYS = [("Known Unknowns:", "An Introduction to the Book", "REINA GOSSETT, ERIC A. STANLEY,", "AND JOHANNA BURTON"),
          ("The Labor of Werqing It:", "The Performance of Sir Lady Java", "TREVA ELLISON", None),
          ("Cautious Living:", "Black Trans Women and Documentation", "MISS MAJOR AND CECE MCDONALD", "IN CONVERSATION WITH TOSHIO MERONEK"),
          ("Proximity:", "On the Work of Mark Aguhar", "ROY PEREZ", None),
          ("Spiderwomen", None, "EVA", "HAYWARD"),
          ("Dynamic Static", None, "NICOLE ARCHER", None)]
BODY = ("The piers were a nexus of the city's queer underground and the photographs kept what the "
        "newspapers would not print, year after year, in rooms nobody else would enter. ")


def para(*xs):
    return "\n\n".join(x for x in xs if x)


def pages():
    # like the book: a column of page numbers, then the entries; the second page has no heading
    out = [para("THE BOOK"), para("CONTENTS", "xi", "1", "9", "17", *[x for e in ESSAYS[:3] for x in e if x]),
           para("23", "31", "39", "47", "55", *[x for e in ESSAYS[3:] for x in e if x], "PUBLICATION HISTORY", "INDEX")]
    for t, sub, author, more in ESSAYS:
        name = (author + (" " + more if more and not more.startswith("IN ") else "")).title()
        out.append(para(t.upper(), sub.upper() if sub else None, name, BODY * 3))
        out.append(para(BODY * 4))
        out.append(para("NOTES", *[f"{n}. {name}, “{t} and other matters of the archive,” Journal of Trans Studies 4 "
                                   f"(2016): {n * 7}-{n * 7 + 5}." for n in range(1, 8)]))
    out.append(para("PUBLICATION HISTORY", "“The Labor of Werqing It: The Performance of Sir Lady Java,” 23-38",
                    "“Dynamic Static,” 293-319", BODY))
    out.append(para("INDEX", "Spiderwomen, 284", "Proximity: On the Work of Mark Aguhar, 281-291", "archives, 12, 40"))
    return out


def main():
    ch = pdf2epub.ocr_chapters(pages())
    heads = [t for c in ch for k, t in c if k == "h1"]
    want = ["Known Unknowns: An Introduction to the Book", "The Labor of Werqing It: The Performance of Sir Lady Java",
            "Cautious Living: Black Trans Women and Documentation", "Proximity: On the Work of Mark Aguhar",
            "Spiderwomen", "Dynamic Static", "PUBLICATION HISTORY", "INDEX"]
    got = [h for h in heads if h != "THE BOOK"]
    assert got == want, got
    print("ok anthology bylines:", len(got), "chapters")


def ai_layout():
    """The AI sets each contents entry as one paragraph of rows with its page number in front, the last
    page ends in "CONTENTS / vii", and the title page sets title and subtitle in one paragraph."""
    ps = pages()
    rows = lambda es, n0: "\n\n".join(f"{n0 + 8 * k} " + "\n".join(x for x in e if x) for k, e in enumerate(es))
    ps[1] = "CONTENTS\n\n" + rows(ESSAYS[:3], 1) + "\n\nv / CONTENTS"
    ps[2] = rows(ESSAYS[3:], 25) + "\n\n61 PUBLICATION HISTORY\n63 INDEX\n\nCONTENTS / vii"
    for n, p in enumerate(ps):
        for t, sub, *_ in ESSAYS:
            if sub and p.startswith(t.upper() + "\n\n" + sub.upper()):
                ps[n] = p.replace(t.upper() + "\n\n" + sub.upper(), t.upper() + "\n" + sub.upper(), 1)
    heads = [t for c in pdf2epub.ocr_chapters(ps) for k, t in c if k == "h1" and t != "THE BOOK"]
    assert heads[:6] == ["Known Unknowns: An Introduction to the Book",
                         "The Labor of Werqing It: The Performance of Sir Lady Java",
                         "Cautious Living: Black Trans Women and Documentation", "Proximity: On the Work of Mark Aguhar",
                         "Spiderwomen", "Dynamic Static"], heads
    print("ok anthology bylines, AI layout")
    # the same page read again: every row its own paragraph (12-13 live run)
    ps2 = list(ps)
    ps2[2] = ps2[2].replace("\n", "\n\n")
    heads2 = [t for c in pdf2epub.ocr_chapters(ps2) for k, t in c if k == "h1" and t != "THE BOOK"]
    assert heads2[:6] == heads[:6], heads2
    print("ok anthology bylines, rows apart")
    # a misread on the title page ("WERGING" for Werqing) still finds its entry, in the contents' spelling
    ps3 = [p.replace("THE LABOR OF WERQING IT:", "THE LABOR OF WERGING IT:") for p in ps]
    ps3[1] = ps[1]
    heads3 = [t for c in pdf2epub.ocr_chapters(ps3) for k, t in c if k == "h1" and t != "THE BOOK"]
    assert heads3[1] == "The Labor of Werqing It: The Performance of Sir Lady Java", heads3
    print("ok anthology bylines, misread title")
    # Drive OCR: the byline on the subtitle's row ("... of Sir Lady Java TREVA ELLISON"); without the split
    # the Werqing and Cautious Living entries ran together and both essays had no chapter (12-13)
    ps4 = list(ps)
    ps4[1] = ps4[1].replace("The Performance of Sir Lady Java\nTREVA ELLISON", "The Performance of Sir Lady Java TREVA ELLISON")
    assert ps4[1] != ps[1]
    heads4 = [t for c in pdf2epub.ocr_chapters(ps4) for k, t in c if k == "h1" and t != "THE BOOK"]
    assert heads4[:3] == heads[:3], heads4
    print("ok anthology bylines, byline on the subtitle row")


if __name__ == "__main__":
    main()
    ai_layout()
