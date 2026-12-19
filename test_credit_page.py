"""12-19: every EPUB ends with one small credit page (readers pass books on); never in the contents.
Run: python3 test_credit_page.py"""
import io, os, tempfile, zipfile
os.environ.setdefault("LOG_DIR", tempfile.mkdtemp()); os.environ.setdefault("JOB_DIR", tempfile.mkdtemp())
import app as a


def test_credit_page():
    z = zipfile.ZipFile(io.BytesIO(a.build_epub([[("h1", "Chapter 1"), ("p", "Hello world. " * 20)]], "T", "A")))
    page = z.read("EPUB/made-with.xhtml").decode()
    assert "https://epub.ftak.net/?s=book" in page and "ftak EPUB" in page
    opf = z.read([n for n in z.namelist() if n.endswith(".opf")][0]).decode()
    spine = opf[opf.find("<spine"):opf.find("</spine>")]
    assert spine.rstrip().endswith('/>') and spine.count("itemref") >= 3
    last = spine.strip().splitlines()[-1]
    ids = {l.split('id="')[1].split('"')[0]: l for l in opf.splitlines() if 'href="made-with.xhtml"' in l}
    assert any(i in last for i in ids), (last, ids)
    assert "ftak EPUB (epub.ftak.net)" in opf
    nav = z.read([n for n in z.namelist() if n.endswith("nav.xhtml")][0]).decode()
    assert "made-with" not in nav


def test_paid_book_clean():
    z = zipfile.ZipFile(io.BytesIO(a.build_epub([[("h1", "Chapter 1"), ("p", "Hello. " * 20)]], "T", "A", credit=False)))
    assert not any("made-with" in n for n in z.namelist())
    assert "ftak EPUB" not in z.read([n for n in z.namelist() if n.endswith(".opf")][0]).decode()


if __name__ == "__main__":
    test_credit_page()
    test_paid_book_clean()
    print("ok - credit page last, not in the contents")
