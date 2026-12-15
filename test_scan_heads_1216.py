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
                "2. Some Basics-Don't Leave Home Without Them 25\n\n3. Chips Off the Old Stock 53\n\n"
                "5. Blood in the Streets (Hopefully, Not Yours):\n\nBankruptcy and Restructuring 163\n\n"
                "6. \"Baby Needs New Shoes\" Meets \"Other People's Money\": Recapitalizations and Stub Stocks, LEAPS, Warrants,\n\n"
                "and Options 201\n\nAppendix: Gotham Capital 271")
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
    pages.append("Chapter 5\n\n(aka Chapter 11)\n\nBLOOD IN THE STREETS\n\n(HOPEFULLY, NOT YOURS)\n\nBANKRUPTCY AND RESTRUCTURING")
    pages.append(PROSE * 2 + "\n\nLEAPS (LONG-TERM EQUITY\n\nANTICIPATION SECURITIES)\n\n" + PROSE + "\n\n16")
    pages.append("Chapter 6\n\n\"BABY NEEDS New ShOES\"\n\nMEETS\n\n\"OTHER PEOPLE'S MONEY\"\n\n"
                 "RECAPITALIZATIONS AND STUB STOCKS, LEAPS, WARRANTS, AND OPTIONS")
    pages.append(PROSE * 3 + "\n\n18")
    pages.append("APPENDIX\n\nGOTHAM CAPITAL\n\nInvestment Returns")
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

    h1 = [t for k, t in rows if k == "h1"]
    assert "Chapter 5: (aka Chapter 11) BLOOD IN THE STREETS (HOPEFULLY, NOT YOURS) BANKRUPTCY AND RESTRUCTURING" in h1, h1
    assert any(t.startswith('Chapter 6: "BABY NEEDS New ShOES" MEETS') and t.endswith("AND OPTIONS") for t in h1), h1
    assert "APPENDIX: GOTHAM CAPITAL" in h1, h1
    assert ("h2", "LEAPS (LONG-TERM EQUITY ANTICIPATION SECURITIES)") in rows, [r for r in rows if r[0] != "p"]

    old = "the answer to this apparent paradox—why you\nB R I C K R O A D — \nT H E N"
    got = pdf2epub._layer_dashes("this apparent paradox-why you, the so-called\n\nBRICK ROAD-\n\nTHEN", old)
    assert got == "this apparent paradox—why you, the so-called\n\nBRICK ROAD—\n\nTHEN", repr(got)
    assert pdf2epub._layer_dashes("well-heeled", "well-heeled") == "well-heeled"
    print("ok: scan heads, split chapter titles, misread folio, section heads, layer dashes")


if __name__ == "__main__":
    main()
