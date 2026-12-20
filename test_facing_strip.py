"""marius 12-20 (Whyte, The Social Life of Small Urban Spaces): a scan made two pages at a time keeps a strip
of the facing page at one edge. Its old OCR layer leaves the strip out, but Drive read the strip's cut-off
line ends as ~300 junk lines. The strip is painted white before Drive / the AI see the page."""
import pymupdf
import app

LOREM = ("Some of the most felicitous spaces are leftovers niches odds and ends of space that by happy "
         "accident work very well for people ") * 4


def scan(strip_left=True, layer_to_edge=False, words=True, stray=False, title=False, numbers=False):
    """A one-page 'scan': the picture of the page carries print at an edge that its text layer does not have."""
    src = pymupdf.open()
    p = src.new_page(width=600, height=840)
    x0 = 10 if layer_to_edge else 90
    if words:
        p.insert_textbox(pymupdf.Rect(x0, 60, 520, 800), LOREM * 2, fontsize=10)
    if numbers:
        for k in range(30):
            p.insert_text((548, 72 + k * 24), str(546 + k * 7), fontsize=10)
    if title:  # a display-font chapter title the old layer skipped, starting left of the body
        p.insert_text((20, 40), "Food and more", fontsize=34)
    for k, frag in enumerate(["ness. Anomi", "ing for", "tervalo-", "clude lice", "nal back", "O n er, k,"] * 10):
        p.insert_text((4 if strip_left else 562, 70 + k * 12), frag, fontsize=10)
    img = p.get_pixmap(dpi=72).tobytes("jpg")
    doc = pymupdf.open()
    q = doc.new_page(width=600, height=840)
    q.insert_image(q.rect, stream=img)
    if words:  # the old layer: invisible text over the body only
        q.insert_textbox(pymupdf.Rect(x0, 60, 520, 800), LOREM * 2, fontsize=10, render_mode=3)
    if numbers:  # a contents page: page numbers in their own column near the right edge, in the layer too
        for k in range(30):
            q.insert_text((548, 72 + k * 24), str(546 + k * 7), fontsize=10, render_mode=3)
    if stray:  # the old layer read two of the strip's words too
        q.insert_text((4, 70), "ness. Anomi", fontsize=10, render_mode=3)
    return q, img


def ink(img, x0, x1):
    pm = pymupdf.Pixmap(img)
    pm = pymupdf.Pixmap(pymupdf.csGRAY, pm) if pm.n > 1 else pm
    s = pm.samples
    return sum(1 for y in range(0, pm.height, 3) for x in range(int(x0 * pm.width), int(x1 * pm.width))
               if s[y * pm.width + x] < 128)


page, img = scan()
out = app._blank_facing(page, img)
assert ink(img, 0, 0.08) > 50 and ink(out, 0, 0.08) == 0, "left strip of the facing page kept"
assert abs(ink(out, 0.2, 0.8) - ink(img, 0.2, 0.8)) < 20, "body text touched"

page, img = scan(strip_left=False)
out = app._blank_facing(page, img)
assert ink(img, 0.93, 1) > 50 and ink(out, 0.93, 1) == 0, "right strip of the facing page kept"
assert abs(ink(out, 0.2, 0.8) - ink(img, 0.2, 0.8)) < 20, "body text touched"

page, img = scan(stray=True)  # a few strip words in the layer do not set the page's edge
out = app._blank_facing(page, img)
assert ink(out, 0, 0.08) == 0, "strip kept because the layer held two of its words"

page, img = scan(strip_left=False, title=True)  # 12-20 first try cut the F of "Food"
out = app._blank_facing(page, img)
assert abs(ink(out, 0, 0.15) - ink(img, 0, 0.15)) < 20 and ink(img, 0, 0.15) > 50, "chapter title cut"
assert ink(out, 0.93, 1) == 0, "right strip kept on the title page"

page, img = scan(numbers=True)  # gsww4 contents: its page-number column was painted out
out = app._blank_facing(page, img)
assert abs(ink(out, 0.9, 0.97) - ink(img, 0.9, 0.97)) < 20 and ink(img, 0.9, 0.97) > 50, "page numbers cut"

page, img = scan(layer_to_edge=True)  # the layer reaches the edge: nothing to say the print is not this page's
assert abs(ink(app._blank_facing(page, img), 0, 0.08) - ink(img, 0, 0.08)) < 20 and ink(img, 0, 0.08) > 50, "print the layer covers was painted out"

page, img = scan(words=False)  # no layer: nothing to measure the page by, read whole as before
assert app._blank_facing(page, img) == img
# the after-conversion count that makes the next such book show up in lint.log
import zipfile
from io import BytesIO
buf = BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("EPUB/ch1.xhtml", "<p>Some of the most felicitous spaces are leftovers.</p><p>O n er, k,</p>"
               "<p>pei par arc mi</p><p>The Street</p><p>In twos</p>")
assert app._frag_count(buf.getvalue()) == (2, 5), app._frag_count(buf.getvalue())
# where no clean margin lets the strip be painted out, its lines are dropped from Drive's text; the layer's
# own strip words at the edge (ABBYY read them on photo pages) don't vouch for them
src = pymupdf.open()
pg = src.new_page(width=600, height=840)
pg.insert_textbox(pymupdf.Rect(90, 60, 520, 800), LOREM + " y en el de la casa", fontsize=10)
pg.insert_text((4, 70), ".n he CS ck", fontsize=10)
got = app._drop_strip_lines("Some of the most felicitous spaces are leftovers\n\nO n er, k,\n\npei par arc mi\n\n"
                            "y en el de la\n\nThe Street\n\n.n he\n\nCS ck\n\npei\n\narc\n\nmi", pg)
assert got == "Some of the most felicitous spaces are leftovers\n\ny en el de la\n\nThe Street", got
# a photo page with no layer: the strip comes back as a run of tiny bits; a caption and chart numbers stay
bare = pymupdf.open().new_page(width=600, height=840)
drive = "2\n\nan\n\nct\n\nnot 3.\n\nt\n\n.n he\n\n3,\n\n›ns\n\ny\n\non\n\ng's\n\nCS\n\nck\n\n101st Street, East Harlem.\n\n10\n\n20\n\n30\n\n40\n\n50"
got = app._drop_strip_lines(drive, bare)
assert ".n he" not in got and "CS" not in got and "101st Street, East Harlem." in got and got.endswith("10\n\n20\n\n30\n\n40\n\n50"), got
print("ok facing strip")
