"""davehasl19 12-20 (Futures Unlimited): The Weigher of Souls (129k characters) is cut into several files; its title came
as a "part" row, which the cutter did not count as a title, so the second file got its own contents entry named by its
first words: "2. “How beautiful!” I said. “It is …" in the middle of the story. Any heading names the chapter.
Run: python3 test_split_named_1220.py
"""
import os, tempfile, io, zipfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import app

body = [("p", "“How beautiful!” I said. “It is like being present at the creation of matter.” " * 12) for _ in range(150)]
for head in ("part", "h1", "h2"):
    ch = [(head, "THE WEIGHER OF SOULS")] + body
    files = app._split_big([ch])
    assert len(files) > 1, len(files)
    assert [lab for _, lab in files][1:] == [None] * (len(files) - 1), (head, [lab for _, lab in files])
    data = app.build_epub([ch], "Futures Unlimited", "", "en", None)
    z = zipfile.ZipFile(io.BytesIO(data))
    nav = next(z.read(n).decode() for n in z.namelist() if n.endswith("nav.xhtml"))
    assert "How beautiful" not in nav and "THE WEIGHER OF SOULS" in nav, (head, nav[-600:])
# an untitled long chapter still gets one entry per file, so the contents move through the book
files = app._split_big([body])
assert files[1][1].startswith("2. "), files[1][1]
print("ok — a titled chapter cut into files has one contents entry")
