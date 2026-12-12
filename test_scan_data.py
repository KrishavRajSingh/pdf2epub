"""Scanned textbooks (K L, Essentials of Treasury Management, 758-page $1 layer scan, 12-12):
Drive read every number of a formula or table ("$8,000 $3,400", "= 2.35", "$ 9,200"), but
ocr_chapters dropped each paragraph with no letter in it, so formulas and tables lost all their
figures. And the page foot "(c)2016 ASSOCIATION FOR FINANCIAL PROFESSIONALS. ALL RIGHTS RESERVED."
(68 characters) stayed on 699 pages: running heads were only looked for up to 50 characters.

Run: python3 test_scan_data.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as pdf2epub

BODY = ("The quick ratio is a more stringent measure of liquidity than the current ratio, as it excludes "
        "inventory due to that current asset's lower liquidity. The quick ratio is calculated as follows:")
FOOT = "©2016 ASSOCIATION FOR FINANCIAL PROFESSIONALS. ALL RIGHTS RESERVED."
LEFT = "ESSENTIALS OF TREASURY MANAGEMENT, FIFTH EDITION"
RIGHT = "CHAPTER 9: FINANCIAL ANALYSIS"


def _page(n: int, extra: list[str]) -> str:
    head = LEFT if n % 2 == 0 else RIGHT
    foot = FOOT if n % 7 else FOOT[:-6]  # Drive sometimes cuts the foot short ("ALL RIGHTS RES")
    return "\n\n".join([head, BODY] + extra + [BODY, str(280 + n), foot])


def _book():
    pages = [_page(n, []) for n in range(30)]
    pages[6] = _page(6, ["Current Ratio", "=", "Total Current Assets", "Total Current Liabilities",
                         "$8,000 $3,400", "= 2.35"])
    pages[9] = _page(9, ["Annual Revenues", "$15,000", "Annual Cost of Goods Sold", "$ 9,200",
                         "Ending Accounts Payable", "$ 1,600", "(1,500)", "75%"])
    return pages


def _text(chapters) -> list[str]:
    return [t for ch in chapters for k, t in ch if k != "img"]


def numbers_kept():
    out = _text(pdf2epub.ocr_chapters(_book()))
    flat = "\n".join(out)
    for want in ("$8,000 $3,400", "= 2.35", "$15,000", "$ 9,200", "$ 1,600", "(1,500)", "75%"):
        assert want in flat, f"FAIL number dropped: {want!r}"
    for n in range(30):
        assert str(280 + n) not in out, f"FAIL page number {280 + n} kept as a paragraph"
    print("ok numbers in formulas and tables are kept, page numbers are not")


def long_foot_dropped():
    out = _text(pdf2epub.ocr_chapters(_book()))
    feet = [t for t in out if "ASSOCIATION FOR FINANCIAL" in t]
    assert not feet, f"FAIL page foot kept {len(feet)} times"
    heads = [t for t in out if "ESSENTIALS OF TREASURY" in t]
    assert not heads, f"FAIL running head kept {len(heads)} times"
    assert sum(t == BODY for t in out) >= 55, "FAIL body text lost with the running heads"
    print("ok a 68-character page foot repeated on every page is dropped")


if __name__ == "__main__":
    numbers_kept()
    long_foot_dropped()
