"""_fig_bytes: a picture box that hangs off the page edge must not kill the book.

12-15 00:39 UTC, a 57 MB upload from r/ebooks: a figure box past the page edge rendered as a
0-pixel-wide pixmap, PNG encoding raised "Invalid bandwriter header dimensions", the fallback
re-encoded the same pixmap, and the whole book failed with a 500. Same day u/sandyzoro wrote
"Not working for scanned pdf" under the post.
"""
import pymupdf

from app import _fig_bytes

d = pymupdf.open()
p = d.new_page()
off = p.get_pixmap(dpi=150, clip=pymupdf.Rect(700, 700, 800, 800))  # starts past the right edge
assert off.width == 0 or off.height == 0, (off.width, off.height)
b = _fig_bytes(off)
assert b and pymupdf.Pixmap(b).width >= 1, "off-page crop must give a valid (tiny) picture"

ok = p.get_pixmap(dpi=150, clip=pymupdf.Rect(10, 10, 200, 200))
assert len(_fig_bytes(ok)) > 50
print("ok test_fig_bytes")
