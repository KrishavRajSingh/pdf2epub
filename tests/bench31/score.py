"""Score EPUBs from different converters on WandPDF's defect list (our own heuristic check).

usage: python score.py pdf_dir out_dir [out_dir ...]   (EPUB name = PDF name)

Per book and converter it counts:
  split   paragraph ends mid-sentence and the next starts lowercase (2-20% of paragraphs)
  lines   same, over 20% of paragraphs, or <br> inside paragraphs: printed lines not joined
  pnum    paragraphs that are only a page number
  heads   paragraphs equal to a line printed at the top 16% or bottom 9% of 3+ pages (and 10% of them), found anywhere in the EPUB text (running heads / footers)
  lost    share of the PDF body words (4+ letters, NFKC, line-end hyphens joined, edge lines out) missing from the EPUB (defect at > 2%)
  hyph    "exam- ple" line-break hyphens left in the text
  garbage U+FFFD, private-use or control characters, "(cid:"
  headtx  headings longer than 120 characters (body text turned into a heading)
Columns read across and Arabic/CJK are not scored (none of these 10 books test them reliably).
"""
import re
import sys
import zipfile
from collections import Counter
from html import unescape
from pathlib import Path

import unicodedata

import pymupdf

BLOCK = re.compile(r"<(p|div|h[1-6]|li|td|blockquote)\b[^>]*>(.*?)</\1>", re.S | re.I)
TAG = re.compile(r"<[^>]+>")
END = re.compile(r"[.!?:;\"”’)\]…»*]\s*$")


def epub_blocks(path):
    z = zipfile.ZipFile(path)
    opf = next(n for n in z.namelist() if n.endswith(".opf"))
    base = opf.rsplit("/", 1)[0] + "/" if "/" in opf else ""
    o = z.read(opf).decode("utf8", "replace")
    items = dict(re.findall(r'<item[^>]*id="([^"]+)"[^>]*href="([^"]+)"', o))
    items.update({k: v for v, k in re.findall(r'<item[^>]*href="([^"]+)"[^>]*id="([^"]+)"', o)})
    spine = re.findall(r'<itemref[^>]*idref="([^"]+)"', o)
    out = []
    for sid in spine:
        href = items.get(sid)
        if not href:
            continue
        try:
            h = z.read(base + href).decode("utf8", "replace")
        except KeyError:
            continue
        h = re.sub(r"<(nav)\b.*?</\1>", "", h, flags=re.S | re.I)
        for tag, inner in BLOCK.findall(h):
            if re.search(r"<(p|div|h[1-6]|li|td|blockquote)\b", inner, re.I):
                continue  # container: its children are matched on their own... keep leaves only
            brs = len(re.findall(r"<br\b", inner, re.I))
            t = re.sub(r"\s+", " ", unescape(TAG.sub(" ", inner))).strip()
            if t:
                out.append((tag.lower(), t, brs))
    return out


def words(text):
    # 12-23: a soft hyphen (U+00AD) is invisible, so it never splits a word (303 Creative hyphenates with it)
    text = re.sub("\u00ad\\s*", "", text)
    return [w.lower() for w in re.findall(r"[^\W\d_]{4,}", unicodedata.normalize("NFKC", text))]


def pdf_lines(doc):
    """Printed lines with page edges marked: (text, at_edge). Line-end hyphens joined."""
    out = []
    for page in doc:
        h = page.rect.height
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                t = "".join(s["text"] for s in ln["spans"]).strip()
                if t:
                    y0, y1 = ln["bbox"][1], ln["bbox"][3]
                    out.append((t, y1 < h * 0.16 or y0 > h * 0.91))
    return out


def score(pdf, epub):
    doc = pymupdf.open(pdf)
    lines = pdf_lines(doc)
    edge = Counter(re.sub(r"\d+", "#", t) for t, e in lines if e)
    # 12-05: on 3+ pages AND a tenth of them. NIST's "This section is normative." opens 6 of 80 pages near the
    # top: a sentence, not a running head, and a converter that keeps it is right (same rule for every converter)
    edge = {t for t, c in edge.items() if c >= max(3, len(doc) * 0.1)}
    body = [t for t, _ in lines if re.sub(r"\d+", "#", t) not in edge]
    ptext = re.sub(r"(\w)-\n(\w)", r"\1\2", "\n".join(body))
    blocks = epub_blocks(epub)
    paras = [t for tag, t, _ in blocks if tag not in ("h1", "h2", "h3", "h4", "h5", "h6")]
    etext = " ".join(t for _, t, _ in blocks)
    r = {}
    n = max(len(paras), 1)
    mid = sum(1 for a, b in zip(paras, paras[1:]) if not END.search(a) and b[:1].islower())
    brs = sum(b for tag, _, b in blocks if tag == "p")
    share = mid / n
    r["lines"] = int(share > 0.20 or brs > n * 0.5)
    r["split"] = int(not r["lines"] and (share >= 0.02 or mid >= 10))
    # 12-23: a number in a table cell is data ("2" exemptions), not a printed page number
    r["pnum"] = sum(1 for tag, t, _ in blocks if tag not in ("td", "h1", "h2", "h3", "h4", "h5", "h6")
                    and re.fullmatch(r"(page\s*)?\d{1,4}", t, re.I))
    norm = re.sub(r"\d+", "#", etext)
    bnorm = re.sub(r"\d+", "#", " ".join(body))  # the same words in the body are not heads
    r["heads"] = sum(max(0, norm.count(t) - bnorm.count(t)) for t in edge if len(t) >= 12)
    pw, ew = Counter(words(ptext)), set(words(etext))
    tot = sum(pw.values()) or 1
    r["lost%"] = round(100 * sum(c for w, c in pw.items() if w not in ew) / tot, 1)
    r["hyph"] = len(re.findall(r"\b[a-z]{2,}- [a-z]{2,}\b", etext))
    r["garbage"] = len(re.findall(r"[�-\x00-\x08\x0b\x0c\x0e-\x1f]|\(cid:", etext))
    r["headtx"] = sum(1 for tag, t, _ in blocks if tag.startswith("h") and len(t) > 120)
    r["paras"] = n
    r["mid"] = mid
    flags = []
    if r["split"]: flags.append("split")
    if r["lines"]: flags.append("lines")
    if r["pnum"] >= 3: flags.append("pnum")
    if r["heads"] >= 3: flags.append("heads")
    if r["lost%"] > 2: flags.append("lost")
    if r["hyph"] >= 3: flags.append("hyph")
    if r["garbage"] >= 1: flags.append("garbage")
    if r["headtx"] >= 1: flags.append("headtx")
    r["flags"] = flags
    return r


if __name__ == "__main__":
    pdfs, outs = Path(sys.argv[1]), [Path(a) for a in sys.argv[2:]]
    clean = Counter()
    for pdf in sorted(pdfs.glob("*.pdf")):
        for o in outs:
            e = o / (pdf.stem + ".epub")
            if not e.exists():
                print(f"{pdf.stem:22} {o.name:8} MISSING")
                continue
            r = score(pdf, e)
            clean[o.name] += not r["flags"]
            print(f"{pdf.stem:22} {o.name:8} paras={r['paras']:5} mid={r['mid']:4} pnum={r['pnum']:3} "
                  f"heads={r['heads']:4} lost={r['lost%']:5}% hyph={r['hyph']:3} garb={r['garbage']:4} "
                  f"headtx={r['headtx']:3}  {','.join(r['flags']) or 'CLEAN'}")
    print("clean books:", dict(clean))
