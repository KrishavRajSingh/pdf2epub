"""List scan pages whose paragraph order differs from the scan's own text layer.

usage: python3 scripts/scan_order.py book.pdf pages.json

pages.json = the page texts the book was built from (layer_scan_pages output, one string per page).
The old layer has bad words but the printed order; a paragraph that sits before one the layer puts
ahead of it was moved by the page reader. Read each flagged page against the scan before handoff:
about half are real (a piece lifted out of its line), the rest are layer misreads.

ponytail (davehasl19 12-07, A Century of Creepy Stories p. 183): "She went to the dress" sat two
paragraphs late; every handoff check passed because each paragraph read fine on its own."""
import json
import re
import sys

import pymupdf


def _key(s: str) -> str:
    return re.sub(r"[\W_\d]+", "", s).lower()


def out_of_order(layer: str, text: str) -> list[str]:
    """Openings of the paragraphs of `text` that the layer puts before the paragraph above them."""
    lay, pos = _key(layer), []
    for p in text.split("\n\n"):
        k = _key(p)
        if len(k) < 12:
            continue  # too short to place: a page number, "Yes."
        for a in (k[:12], k[len(k) // 2:len(k) // 2 + 12], k[-12:]):  # first, middle, last letters
            if lay.count(a) == 1:
                pos.append((lay.find(a) - k.find(a), p))
                break
    return [p[:70] for (a, _), (b, p) in zip(pos, pos[1:]) if b < a - 12]


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    doc, pages = pymupdf.open(sys.argv[1]), json.load(open(sys.argv[2]))
    n = 0
    for i, t in enumerate(pages):
        t = t if isinstance(t, str) else t[0]
        if t and (bad := out_of_order(doc[i].get_text(), t)):
            n += 1
            print(f"p{i + 1}: {bad[:2]}")
    print(f"{n} of {len(pages)} pages out of layer order")
