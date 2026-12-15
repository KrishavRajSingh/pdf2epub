"""anotherlevl 12-16 (r/ebooks, Greenblatt scan with an ABBYY layer, 20-page preview):
a left-page head seen on only two pages stayed in; "Chapter 1" / three CAPS title lines became a
stray "Chapter 1" paragraph plus a one-line heading; the folio "18" read as "IK" sat mid-text;
small-caps section heads read as text; Drive turned every em dash into a hyphen.

Run: python3 test_scan_heads_1216.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as pdf2epub

PROSE = ("The market rewards those who look where others do not, and the professionals rarely do look "
         "there because their size keeps them out of small situations that the rest of us can find. ")


def book():
    contents = ("CONTENTS\n\n1. Follow the Yellow Brick Road-Then Hang\n\na Right\n\n13\n\n"
                "2. Some Basics-Don't Leave Home Without Them 25\n\n3. Chips Off the Old Stock 53")
    pages = ["YOU CAN BE A STOCK MARKET\n\nGENIUS", "", contents, "",
             "Chapter 1\n\nFOLLOW THE YELLOW\n\nBRICK ROAD-\n\nTHEN HANG A RIGHT", ""]
    for n in range(7, 15):  # book pages 7..14
        head = "YOU CAN BE A STOCK MARKET GENIUS" if n % 2 == 0 else "JOEL GREENBLATT"
        body = PROSE * 3
        if n == 10:
            body = PROSE + "\n\nIK\n\nTHE PROFESSIONAL'S CHALLENGE\n\n" + PROSE
            pages.append(f"{head}\n\n{body}")  # its folio misread, so not at the foot
            continue
        pages.append(f"{head}\n\n{body}\n\n{n}")
    return pages


def main():
    chapters = pdf2epub.ocr_chapters(book())
    rows = [r for ch in chapters for r in ch]
    texts = [t for _, t in rows if isinstance(t, str)]
    assert ("h1", "Chapter 1: FOLLOW THE YELLOW BRICK ROAD-THEN HANG A RIGHT") in rows, [r for r in rows if r[0] != "p"]
    assert "Chapter 1" not in texts and "BRICK ROAD-" not in texts, texts[:12]
    assert not any("GENIUS" in t for _, t in rows[rows.index(("h1", "Chapter 1: FOLLOW THE YELLOW BRICK ROAD-THEN HANG A RIGHT")):]
                   if isinstance(t, str)), "left-page running head left in the text"
    assert "IK" not in texts, "misread folio kept"
    assert ("h2", "THE PROFESSIONAL'S CHALLENGE") in rows, [r for r in rows if r[0] != "p"]

    old = "the answer to this apparent paradox—why you\nB R I C K R O A D — \nT H E N"
    got = pdf2epub._layer_dashes("this apparent paradox-why you, the so-called\n\nBRICK ROAD-\n\nTHEN", old)
    assert got == "this apparent paradox—why you, the so-called\n\nBRICK ROAD—\n\nTHEN", repr(got)
    assert pdf2epub._layer_dashes("well-heeled", "well-heeled") == "well-heeled"
    print("ok: scan heads, split chapter titles, misread folio, section heads, layer dashes")


if __name__ == "__main__":
    main()
