"""Self-check: the book's stylesheet (Mike Jackson 12-18, Manila Galleon: "the tool does not create a
stylesheet ... most modern ebooks use paragraph indents instead of spacing"; "the language isn't set" on
<package>). Long prose gets indented paragraphs with no gap; textbooks, magazines, joke books and short
blocks keep the gap. Run: python3 test_book_css.py"""
import io
import re
import zipfile

import app

SENT = ("The squadron's boats were called away at dawn to fetch the last of the land forces, and the men "
        "rowed hard against the tide while the officers watched from the quay. ")


def epub_files(chapters, lang="en"):
    z = zipfile.ZipFile(io.BytesIO(app.build_epub(chapters, "Book", "", lang)))
    return z, {n: z.read(n).decode("utf8") for n in z.namelist() if not n.endswith((".png", ".jpg", "mimetype"))}


novel = [[("h1", f"Chapter {c}")] + [("p", SENT + f"Paragraph {c}.{i} ends here.") for i in range(60)]
         for c in range(1, 4)]
# a textbook: short labels, figures, many headings, few full sentences
textbook = [[("h1", "Rhythm")] + sum(([("s2", f"Lead {i}"), ("p", f"–{i}0˚"), ("p", "Normal axis"),
                                      ("p", "See the trace below and compare it with the one before.")]
                                     for i in range(40)), [])]
jokes = [[("p", f"Why did the man {i} cross? To win.")] for i in range(150)]

assert app._is_prose(novel), "a novel is long prose"
assert not app._is_prose(textbook), "a textbook keeps the gap"
assert not app._is_prose(jokes), "short items keep the gap"
assert not app._is_prose([[("p", SENT)] * 40]), "too short a book to judge: keep the gap"

z, f = epub_files(novel)
css = f["EPUB/style.css"]
assert "text-indent: 1.2em" in css and "margin: 0" in css, css
assert "h1 + p" in css and ".notes p" in css, "no indent after a heading, never in notes"
ch = f["EPUB/ch1.xhtml"]
assert re.search(r'<link [^>]*href="style.css"', ch), ch[:400]
opf = f["EPUB/content.opf"]
assert re.search(r'<package [^>]*xml:lang="en"', opf), opf[:300]
assert 'href="style.css"' in opf and "text/css" in opf, "listed in the manifest"
assert z.namelist()[0] == "mimetype" and z.getinfo("mimetype").compress_type == zipfile.ZIP_STORED

_, f = epub_files(textbook)
assert "text-indent: 1.2em" not in f["EPUB/style.css"], "textbook: no indents"
assert "margin: 0" not in f["EPUB/style.css"], "textbook: the gap between paragraphs stays"
assert 'href="style.css"' in f["EPUB/ch1.xhtml"]

# notes and table captions carry their class, so the no-indent rule finds them
notes = [[("h1", "One"), ("p", "Text with a note.¹"), ("fn", "¹ The note.")] + [("p", SENT)] * 3]
_, f = epub_files(notes)
assert '<div class="notes"' in f["EPUB/ch1.xhtml"], f["EPUB/ch1.xhtml"][-500:]

# Arabic: the package language follows the book
_, f = epub_files([[("h1", "الفصل"), ("p", "يأمر ولا ينهى")]], "ar")
assert 'xml:lang="ar"' in f["EPUB/content.opf"].split(">", 2)[1]
print("ok: book stylesheet")
