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


if __name__ == "__main__":
    main()
