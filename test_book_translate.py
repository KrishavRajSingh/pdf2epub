"""Translate this book: the EPUB comes back in another language, its markup, notes and pictures intact.

Esteban 12-16 (Holiday pass) asked for it; the model here is a stand-in, so the test spends nothing.
Run: python3 test_book_translate.py
"""
import io, json, os, re, sys, tempfile, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as pdf2epub
import book_translate as bt

WORDS = {"Chapter": "Capítulo", "The": "El", "sound": "sonido", "of": "del", "origin": "origen", "Notes": "Notas",
         "heard": "oyó", "it": "lo", "first": "primero", "See": "Véase", "page": "página", "A": "Un", "drawing": "dibujo"}


def fake_ask(prompt, lang):
    items = json.loads(prompt[prompt.index("["):])
    tr = lambda w: WORDS.get(w.rstrip(".,¹"), w.rstrip(".,¹")) + w[len(w.rstrip(".,¹")):]
    words = lambda s: " ".join(tr(w) for w in s.split(" "))
    return json.dumps(["".join(x if x[:1] == "<" else words(x) for x in re.split(r"(<[^>]+>)", s)) for s in items],
                      ensure_ascii=False)


def main():
    chapters = [[("h1", "Chapter One"), ("p", "The sound of origin."), ("p", "He heard it first.¹"),
                 ("img", (b"\x89PNG\r\n\x1a\n" + b"0" * 64, "A drawing")), ("fn", "1 See page 4.")]]
    epub = pdf2epub.build_epub(chapters, "The Sound", "Someone", "en")
    assert bt.book_words(epub) >= 10
    out = bt.translate_epub(epub, "es", ask=fake_ask)
    z = zipfile.ZipFile(io.BytesIO(out))
    assert z.namelist()[0] == "mimetype" and z.read("mimetype") == b"application/epub+zip"
    assert z.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
    text = "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))
    assert "Capítulo" in text and "El sonido del origen." in text, text[:2000]
    assert "lo primero" in text and "Véase página 4." in text  # body and the chapter's notes
    for n in z.namelist():  # (12-17: xml:lang stood twice in every page, so strict readers refused the book)
        if n.endswith((".xhtml", ".ncx", ".opf")):
            ET.fromstring(z.read(n))
    assert 'lang="es"' in text and 'xml:lang="es"' in text
    opf = next(z.read(n).decode() for n in z.namelist() if n.endswith(".opf"))
    assert "<dc:language>es</dc:language>" in opf and "(Spanish)" in opf
    imgs = [n for n in zipfile.ZipFile(io.BytesIO(epub)).namelist() if "fig" in n or n.endswith(".png")]
    assert all(z.read(n) == zipfile.ZipFile(io.BytesIO(epub)).read(n) for n in imgs)  # pictures untouched

    # a reply that breaks the markup is asked again as plain text; one that never comes keeps the original
    frag = ["He <i>heard</i> it first."]
    assert bt.translate_items(frag, "es", ask=lambda p, l: json.dumps(["Lo <b>oyó</b> primero."])) == ["Lo oyó primero."]
    assert bt.translate_items(frag, "es", ask=lambda p, l: None) == frag
    good = bt.translate_items(frag, "es", ask=lambda p, l: json.dumps(["Lo <i>oyó</i> primero."]))
    assert good == ["Lo <i>oyó</i> primero."], good
    routes(epub)
    failing(epub)
    print("ok test_book_translate")


def failing(epub):
    """The AI out of credits: an error, not a book in two languages, and the pass's free book stays free."""
    from fastapi.testclient import TestClient
    try:
        bt.translate_epub(epub, "es", ask=lambda p, l: None)
        raise AssertionError("a book with nothing translated was delivered")
    except bt.Incomplete:
        pass
    bt.translate._ask = lambda p, l: None
    c = TestClient(pdf2epub.app)
    pdf2epub.SHELF_KEYS.write_text("co_test2 KEYFAIL12345 until=2099-01-01\n")
    r = c.post("/book-translate?k=KEYFAIL12345", data={"lang": "es"},
               files={"f": ("book.epub", epub, "application/epub+zip")})
    assert c.get("/book-translate/" + r.json()["tid"]).json()["status"] == "error"
    assert not bt._free_used("KEYFAIL12345")
    bt.translate._ask = fake_ask
    r = c.post("/book-translate?k=KEYFAIL12345", data={"lang": "es"},
               files={"f": ("book.epub", epub, "application/epub+zip")})
    assert r.status_code == 200 and c.get("/book-translate/" + r.json()["tid"]).json()["status"] == "done"


def routes(epub):
    """A pass key's first book is free, the next one asks for $5; a paid checkout starts it, once."""
    from fastapi.testclient import TestClient
    pdf2epub.OPENROUTER_KEY = "test"
    pdf2epub.JOB_DIR = Path(tempfile.mkdtemp())  # not the machine's job folder: a run must not see the last one
    bt.translate._ask = fake_ask
    bt._POOL.submit = lambda fn, *a: fn(*a)  # run the job here, not in a thread
    pdf2epub.SHELF_KEYS.write_text("co_test KEY12345678 until=2099-01-01\n")
    paid = {"cid_ok"}
    pdf2epub.paid_checkout = lambda cid, product: cid in paid and product == bt.BOOK_PRODUCT or cid == "cid_short" and product == bt.SHORT_PRODUCT
    c = TestClient(pdf2epub.app)
    up = lambda: {"f": ("book.epub", epub, "application/epub+zip")}
    r = c.post("/book-translate?k=KEY12345678", data={"lang": "es", "name": "The Sound.pdf"}, files=up())
    assert r.status_code == 200 and r.json()["status"] == "working", r.text
    st = c.get("/book-translate/" + r.json()["tid"]).json()
    assert st["status"] == "done", st
    got = c.get(st["epub"])
    assert got.status_code == 200 and "Spanish" in got.headers["content-disposition"]
    assert "El sonido del origen." in zipfile.ZipFile(io.BytesIO(got.content)).read("EPUB/ch1.xhtml").decode()
    r2 = c.post("/book-translate?k=KEY12345678", data={"lang": "de"}, files=up())
    assert r2.status_code == 402 and r2.json()["pay"].startswith("/go/booktranslateshort") and r2.json()["price"] == 2, r2.text
    assert bt.price(bt.SHORT_WORDS) == 2 and bt.price(bt.SHORT_WORDS + 1) == 5
    tid = r2.json()["tid"]
    assert c.post(f"/book-translate/{tid}/paid", data={"checkout": "cid_nope"}).status_code == 402
    ok = c.post(f"/book-translate/{tid}/paid", data={"checkout": "cid_ok"})
    assert ok.json().get("status") in ("working", "done"), ok.text
    r4 = c.post("/book-translate", data={"lang": "it"}, files=up())  # a short book: the $2 payment is enough
    assert c.post(f"/book-translate/{r4.json()['tid']}/paid", data={"checkout": "cid_short"}).status_code == 200
    bt.SHORT_WORDS, short = 3, bt.SHORT_WORDS  # the same book as a long one: $2 does not unlock it
    r5 = c.post("/book-translate", data={"lang": "nl"}, files=up())
    assert r5.json()["price"] == 5 and c.post(f"/book-translate/{r5.json()['tid']}/paid",
                                              data={"checkout": "cid_short"}).status_code == 402
    bt.SHORT_WORDS = short
    r3 = c.post("/book-translate", data={"lang": "fr"}, files=up())
    assert c.post(f"/book-translate/{r3.json()['tid']}/paid", data={"checkout": "cid_ok"}).status_code == 409
    assert c.post("/book-translate", data={"lang": "xx"}, files=up()).status_code == 400


if __name__ == "__main__":
    main()
