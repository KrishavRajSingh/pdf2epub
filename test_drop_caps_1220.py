"""Self-check: a chapter that opens with a drop cap in the PDF opens with one in the EPUB, and only there
(user 12-20, a bought Kindle novel's big "B" in "BACK HOME IN MY kitchen"). Run: python3 test_drop_caps_1220.py"""
import io
import re
import zipfile

import app
import test_regression as tr


def chapters_html(doc):
    app._dc_reset()
    path, chapters = tr.convert(doc)
    z = zipfile.ZipFile(io.BytesIO(app.build_epub(chapters, "Book", "", "en")))
    return path, z, "".join(z.read(n).decode("utf8") for n in sorted(z.namelist()) if re.search(r"ch\d+\.xhtml$", n))


# text PDF: the big "I" is its own 28pt block at each chapter start
path, z, h = chapters_html(tr.make_ebook_site())
assert path == "text"
assert h.count('<span class="dc">') == 2, re.findall(r"<p[^>]*>.{0,60}", h)[:6]
assert '<p class="dc"><span class="dc">I</span>t was a bright cold day' in h, h[:1500]
assert "span.dc" in z.read("EPUB/style.css").decode()

# scan with an OCR layer: the "C" is in the picture only, read back off it
path, z, h = chapters_html(tr.make_ia_layer_quirks())
assert '<span class="dc">C</span>an you imagine' in h, re.findall(r"<p[^>]*>.{0,60}", h)[:6]
assert h.count('<span class="dc">') == 1

# a PDF with no drop cap gets none, even right after a heading
path, z, h = chapters_html(tr.make_latex_book())
assert '<span class="dc">' not in h and 'class="dc"' not in h

# a noted opening that is not a chapter's first paragraph stays plain
app._dc_reset()
app._dc_note("Winston kept his back turned")
data = app.build_epub([[("h1", "One"), ("p", "It was cold."), ("p", "Winston kept his back turned.")]], "B", "")
html = zipfile.ZipFile(io.BytesIO(data)).read("EPUB/ch1.xhtml").decode()
assert 'class="dc"' not in html

# quotes and italics stay outside the tag soup: the letter and its opening quote are the cap
app._dc_reset()
app._dc_note("“Wolfie said so")
data = app.build_epub([[("h1", "One"), ("p", "“Wolfie said so,” she told me.")]], "B", "")
html = zipfile.ZipFile(io.BytesIO(data)).read("EPUB/ch1.xhtml").decode()
assert '<p class="dc"><span class="dc">“W</span>olfie said so' in html, html
app._dc_reset()
print("ok: drop caps")
