"""12-26 (a 418-page scan took 13 min): pages are prepared in helper processes, with the same result as without them."""
import os
import time

import pymupdf

import manypages

src = pymupdf.open()
for k in range(30):
    src.new_page().insert_text((72, 90), f"Page number {k}")
doc = pymupdf.open(stream=src.tobytes(), filetype="pdf")
me = os.getpid()


def look(i):
    return i, doc[i].get_text().strip(), len(doc[i].get_pixmap(dpi=40).tobytes("png")), pymupdf.Rect(i, 0, 9, 9)


plain = [look(i) for i in range(30)]
assert list(manypages.each(doc, look, 30, helpers=3)) == plain

# the work really happens in other processes
who = list(manypages.each(doc, lambda i: os.getpid(), 30, helpers=3))
assert len(set(who)) == 3 and me not in who, set(who)


def dies(i):  # a helper killed halfway (out of memory): its pages are done here
    if i == 7 and os.getpid() != me:
        os._exit(9)
    return i * 2


assert list(manypages.each(doc, dies, 30, helpers=3)) == [i * 2 for i in range(30)]


def fails(i):  # an error on one page is met here, by the job itself
    if i == 5:
        raise ValueError("page 5")
    return i


got, seen = manypages.each(doc, fails, 30, helpers=3), []
try:
    for x in got:
        seen.append(x)
    raise SystemExit("the error was lost")
except ValueError:
    assert seen == [0, 1, 2, 3, 4]

manypages.STUCK = 1  # a helper that hangs does not hang the book
t = time.time()
assert list(manypages.each(doc, lambda i: time.sleep(60) if i == 4 and os.getpid() != me else i, 9, helpers=3)) \
    == [0, 1, 2, 3, 4, 5, 6, 7, 8]
assert time.time() - t < 10

# a book opened from a path is never shared with a fork, and a stopped job leaves no helper behind
doc.save("/tmp/manypages.pdf")
pids = set(manypages.each(pymupdf.open("/tmp/manypages.pdf"), lambda i: os.getpid(), 30, helpers=3))
assert pids == {me}
it = manypages.each(doc, look, 30, helpers=3)
next(it)
it.close()
try:
    os.waitpid(-1, os.WNOHANG)
    raise SystemExit("a helper is still there")
except ChildProcessError:
    pass
os.unlink("/tmp/manypages.pdf")
print("ok: many pages")
