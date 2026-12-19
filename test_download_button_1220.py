"""anotherlevl (paid, 12-20): the EPUB saved itself into Downloads ("raises security red flags").
A single book now waits behind a Download button; only the folder batch still saves on its own."""
import re
import app as A


def test_single_book_waits_for_a_click():
    js = A.TRACK_JS
    assert "async function dlReady(" in js
    src = open(A.__file__).read()
    body = src[src.index("async function convert(preview){"):]
    body = body[:re.search(r"\n(async )?function ", body[10:]).start() + 10]
    assert "a.click()" not in body, "single-book convert must not auto-save"
    assert "dlReady(" in body
    resume = src[src.index("const p=pendingJob();if(!p)return;"):src.index("function freePart(")]
    assert "a.click()" not in resume and "dlReady(" in resume
    one = src[src.index("<h1>One book.</h1>"):src.index('@app.post("/lead")')]
    assert "a.click()" not in one and "dlReady(" in one
    batch = src[src.index("async function convertMany(){"):src.index("let PN='__FREEOCR__';")]
    assert re.search(r"a\.click\(\)", batch), "batch of many books still saves each one"


if __name__ == "__main__":
    test_single_book_waits_for_a_click()
    print("ok")
