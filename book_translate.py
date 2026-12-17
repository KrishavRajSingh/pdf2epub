"""Translate a converted book: the EPUB from a finished job comes back in another language.

A pass key gets its first translated book free; anyone else pays once (BOOK_PRODUCT, $5) per book.
The source EPUB is copied here when the reader asks, so it is still there after a trip to checkout.

ponytail (Esteban 12-16, Holiday pass, MX): after converting his scans he named translation the most
useful next thing (English to and from Spanish, German, Italian, French). The fake door had 11 clicks
and 2 waitlist emails; the ftak.net PDF translator (a page per page, free SEO page) sold nothing.
"""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import html
import json
import re
import secrets
import threading
import time
import xml.etree.ElementTree as ET
import zipfile

import pagelist

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

import translate

router = APIRouter()

LANGS = translate.LANGS
RTL = translate.RTL
KEEP_SECONDS = 24 * 3600
MAX_WORDS = 400_000  # ~1,500 pages; past it a book costs more than it sells for
BATCH_CHARS = 5000
BATCH_ITEMS = 40
THREADS = 6
# $5 per book ("ftak EPUB Translate one book"); the link's success page is epub.ftak.net/?trpaid={CHECKOUT_ID}
BOOK_URL = "https://buy.polar.sh/polar_cl_uxZyenUpwx7QxxbWV5MNno6hT3AKMcn8OaeeH3rfUVf"
BOOK_PRODUCT = "cd313408-f63f-4eca-97fd-240ce95f872f"
# (user 12-16: "some books have a lot of pages, some less") a short book, up to SHORT_WORDS (~50 pages), is $2:
# $5 for a 20-page paper would stop people; the AI cost is cents either way
SHORT_WORDS = 15_000
SHORT_URL = "https://buy.polar.sh/polar_cl_KETuwS0rSL11oEBGzpM461NZwlKaLDAeMtLe34CZ9qS"
SHORT_PRODUCT = "f95b4003-baac-477c-b576-d37793664f7a"


def price(words: int) -> int:
    return 2 if words <= SHORT_WORDS else 5

_POOL = ThreadPoolExecutor(max_workers=2)
# the text of a heading, paragraph, list item, caption, table cell, nav entry, NCX label or page title
BLOCK = re.compile(r"(<(h[1-6]|p|li|figcaption|td|th|text|title)\b[^>]*>)(.*?)(</\2>)", re.S)
TAG = re.compile(r"<[^>]+>")
PAGES = "<!--pages-->"
NOTE_A = re.compile(r'(<a\b[^>]*role="doc-(?:noteref|backlink)"[^>]*>)')
PROMPT = ("Translate each item of this JSON list into {lang}. The items are pieces of a book, in order. "
          "Some hold HTML tags (<i>, <b>, <sup>, <a href=...>, <span ...>): keep every tag exactly as it is, "
          "in the same order, and translate only the words around them. Keep names, numbers and note "
          "numbers. Do not summarize, skip, merge or add anything. Answer with a JSON list of strings only, "
          "the same length as the input.\n\n")


def _core():
    import app  # ponytail: lazy, app.py includes this router at its end
    return app


def _dir() -> Path:
    d = _core().JOB_DIR / "book-translate"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(tid: str, ext: str) -> Path:
    if not re.fullmatch(r"[0-9A-Za-z_-]{20,40}", tid or ""):
        raise HTTPException(404, "no such translation")
    return _dir() / f"{tid}.{ext}"


def _state(tid: str) -> dict:
    try:
        return json.loads(_path(tid, "json").read_text())
    except (OSError, ValueError):
        raise HTTPException(404, "no such translation, it may have expired (files are kept 24 hours)")


def _save(tid: str, st: dict):
    p = _path(tid, "json")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st))
    tmp.replace(p)


def _ok_fragment(s: str) -> bool:
    try:
        ET.fromstring("<x>" + s + "</x>")
        return True
    except ET.ParseError:
        return False


def _parse_list(text: str | None, n: int) -> list | None:
    if not text:
        return None
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        got = json.loads(t)
    except ValueError:
        return None
    return got if isinstance(got, list) and len(got) == n and all(isinstance(g, str) for g in got) else None


def _batches(items: list[str]) -> list[list[int]]:
    out, cur, size = [], [], 0
    for i, s in enumerate(items):
        if cur and (size + len(s) > BATCH_CHARS or len(cur) >= BATCH_ITEMS):
            out.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(s)
    return out + ([cur] if cur else [])


class Incomplete(Exception):
    """Too many pieces came back untranslated (the AI is out of credits or down): no half-translated book."""


def translate_items(items: list[str], lang: str, ask=None, progress=None, failed: list | None = None) -> list[str]:
    """Each HTML fragment in another language, tags kept. A fragment the model breaks (tags changed, bad
    XHTML) is asked again as plain text; one it still can't return stays as it was (counted in failed)."""
    ask = ask or translate._ask
    prompt = PROMPT.format(lang=LANGS[lang])
    out = list(items)
    lock = threading.Lock()

    def one(idx: list[int]):
        src = [items[i] for i in idx]
        got = _parse_list(ask(prompt + json.dumps(src, ensure_ascii=False), lang), len(src))
        redo = []
        for k, i in enumerate(idx):
            g = got[k] if got else None
            if g is not None and TAG.findall(g) == TAG.findall(items[i]) and _ok_fragment(g):
                out[i] = g
            else:
                redo.append(i)
        if redo:  # plain text: the words matter more than an italic
            plain = [html.unescape(TAG.sub("", items[i])) for i in redo]
            again = _parse_list(ask(prompt + json.dumps(plain, ensure_ascii=False), lang), len(plain))
            for k, i in enumerate(redo):
                if again:
                    out[i] = html.escape(html.unescape(TAG.sub("", again[k])), quote=False)
                elif failed is not None:
                    with lock:
                        failed.append(i)
        if progress:
            with lock:
                progress(len(idx))

    with ThreadPoolExecutor(max_workers=THREADS) as ex:
        list(ex.map(one, _batches(items)))
    return out


def book_words(epub: bytes) -> int:
    z = zipfile.ZipFile(BytesIO(epub))
    return sum(len(TAG.sub(" ", m.group(3)).split()) for n in z.namelist() if n.endswith((".xhtml", ".html"))
               for m in BLOCK.finditer(z.read(n).decode("utf-8", "replace")))


def translate_epub(epub: bytes, lang: str, ask=None, progress=None) -> bytes:
    """The same EPUB with its text in another language: chapters, contents, notes and captions."""
    z = zipfile.ZipFile(BytesIO(epub))
    names = z.namelist()
    docs = {n: z.read(n).decode("utf-8") for n in names if n.endswith((".xhtml", ".html", ".ncx"))}
    # page marks and the page list hold no words to translate ("xii" would be sent as one)
    lists: dict[str, str] = {}
    for n, s in docs.items():
        if m := pagelist.LISTS.search(s):
            lists[n] = m.group()
            s = s[:m.start()] + PAGES + s[m.end():]
        docs[n] = pagelist.out_of_text(s)
    # ponytail (12-17): a tappable note's link has five attributes; the model sees <a n="12">, they come back after
    full: list[str] = []

    def short(m):
        full.append(m.group(1))
        return f'<a n="{len(full) - 1}">'
    spots, items = [], []  # (file, match start, match end, open tag, close tag)
    for n, s in docs.items():
        for m in BLOCK.finditer(s):
            if re.search(r"[^\W\d_]", TAG.sub("", m.group(3))):
                spots.append((n, m.start(), m.end(), m.group(1), m.group(4)))
                items.append(NOTE_A.sub(short, m.group(3)))
    failed = []
    done = translate_items(items, lang, ask, progress, failed)
    done = [re.sub(r'<a n="(\d+)">', lambda m: full[int(m.group(1))], t) for t in done]
    # (12-16, OpenRouter down to $2.92) a run out of credits returns pieces untranslated; past 2% the book would
    # read as two languages, so it fails and the buyer can run it again
    if len(failed) > max(2, 0.02 * len(items)):
        raise Incomplete(f"{len(failed)} of {len(items)} pieces untranslated")
    by_file: dict[str, list] = {}
    for (n, a, b, o, c), t in zip(spots, done):
        by_file.setdefault(n, []).append((a, b, o + t + c))
    code = "fil" if lang == "fil" else lang
    for n, subs in by_file.items():
        s = docs[n]
        for a, b, new in sorted(subs, reverse=True):
            s = s[:a] + new + s[b:]
        docs[n] = s
    # a piece that came back as plain text lost its note link: the link at the other end goes too, not dead
    ids = {i for s in docs.values() for i in re.findall(r'\bid="([nr]\d+)"', s)}
    for n in docs:
        docs[n] = re.sub(r'<a\b[^>]*role="doc-(?:noteref|backlink)"[^>]*href="[^"#]*#([^"]+)"[^>]*>(.*?)</a>',
                         lambda m: m.group() if m.group(1) in ids else m.group(2), docs[n])
    for n in list(docs):
        if n.endswith((".xhtml", ".html")):
            # (12-17: one sub from "<html" only ever took the first of lang / xml:lang, so every page carried
            # xml:lang twice, which is not XML: strict readers showed an error instead of the page)
            s = re.sub(r"<html\b[^>]*>", lambda m: re.sub(r'\s(?:xml:)?lang="[^"]*"', "", m.group()), docs[n], count=1)
            s = s.replace("<html", f'<html lang="{code}" xml:lang="{code}"' + (' dir="rtl"' if lang in RTL else ""), 1)
            docs[n] = s
    for n, s in lists.items():
        docs[n] = docs[n].replace(PAGES, s, 1)
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr(zipfile.ZipInfo("mimetype"), z.read("mimetype"), compress_type=zipfile.ZIP_STORED)
        for n in names:
            if n == "mimetype":
                continue
            if n in docs:
                data = docs[n].encode("utf-8")
            elif n.endswith(".opf"):
                o = z.read(n).decode("utf-8")
                o = re.sub(r"<dc:language>[^<]*</dc:language>", f"<dc:language>{code}</dc:language>", o)
                o = re.sub(r"(<dc:title[^>]*>)([^<]*)(</dc:title>)", lambda m: f"{m.group(1)}{m.group(2)} ({LANGS[lang]}){m.group(3)}", o, count=1)
                data = o.encode("utf-8")
            else:
                data = z.read(n)
            out.writestr(n, data, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def _source(jid: str) -> tuple[bytes, str] | None:
    core = _core()
    if not re.fullmatch(r"[\w-]{6,40}", jid or ""):
        return None
    for p, nm in ((core._job_path(jid, "epub"), core._job_path(jid, "name")),
                  (core.KEEP_DIR / f"{jid}.epub", core.KEEP_DIR / f"{jid}.name")):
        if p.exists():
            try:
                name = nm.read_text()
            except OSError:
                name = "book.pdf"
            return p.read_bytes(), name
    return None


FREE_LOG = "book-translate-free.txt"  # "key tid date": a pass key's one free book


def _free_log() -> Path:
    return Path(_core().SHELF_KEYS).parent / FREE_LOG


def _free_used(key: str) -> bool:
    p = _free_log()
    try:
        return any(ln.split()[:1] == [key] for ln in p.read_text().splitlines())
    except OSError:
        return False


def _use_free(key: str, tid: str):
    with _free_log().open("a") as fh:
        fh.write(f"{key} {tid} {time.strftime('%Y-%m-%d')}\n")


def _unuse_free(key: str, tid: str):
    p = _free_log()
    try:
        p.write_text("".join(ln + "\n" for ln in p.read_text().splitlines() if ln.split()[:2] != [key, tid]))
    except OSError:
        pass


def _cid_used(cid: str) -> bool:
    return any(json.loads(p.read_text()).get("cid") == cid for p in _dir().glob("*.json"))


def _run(tid: str):
    st = _state(tid)
    core = _core()
    try:
        src = _path(tid, "src.epub").read_bytes()

        def progress(k):
            st["done"] = st.get("done", 0) + k
            _save(tid, st)
        out = translate_epub(src, st["lang"], progress=progress)
        _path(tid, "out.epub").write_bytes(out)
        st.update(status="done", finished=time.time())
        _save(tid, st)
        core.event("book_translate_done", None, tid=tid, words=st["words"], lang=st["lang"], how=st.get("how"),
                   secs=int(time.time() - st["started"]))
    except Exception as e:
        st.update(status="error", error=type(e).__name__)
        if st.get("how") == "pass" and st.get("key"):
            _unuse_free(st["key"], tid)  # the pass's free book was not delivered: it stays free
        if st.get("cid"):
            st["cid_failed"] = st.pop("cid")  # the payment may start this book again
            st["status"] = "pay"
        _save(tid, st)
        core.event("book_translate_error", None, tid=tid, err=f"{type(e).__name__}: {str(e)[:80]}")


def _go(tid: str, st: dict, how: str):
    st.update(status="working", how=how, started=time.time(), done=0)
    _save(tid, st)
    _POOL.submit(_run, tid)


def _sweep():
    now = time.time()
    for p in _dir().glob("*.json"):
        try:
            if now - p.stat().st_mtime > KEEP_SECONDS:
                for q in _dir().glob(p.stem + ".*"):
                    q.unlink(missing_ok=True)
        except OSError:
            pass


def _public(tid: str, st: dict) -> dict:
    out = {k: st.get(k) for k in ("status", "lang", "words", "done", "items", "how", "error")}
    out["tid"] = tid
    if st.get("status") == "pay":
        short = st.get("words", 0) <= SHORT_WORDS
        out["price"] = price(st.get("words", 0))
        out["pay"] = "/go/booktranslate" + ("short" if short else "") + "?why=done"
    if st.get("status") == "done":
        out["epub"] = f"/book-translate/{tid}/epub"
    return out


@router.post("/book-translate")
async def book_translate_start(request: Request, lang: str = Form(...), f: UploadFile | None = File(None),
                               job: str = Form(""), name: str = Form("")):
    """Hold the book's EPUB for 24 h and start, or say what it costs. The page sends the EPUB it just made
    (small books never had a job on the server); a job id is the fallback."""
    core = _core()
    core.throttle(request, limit=10, day_limit=40)
    if lang not in LANGS:
        raise HTTPException(400, "pick a language from the list")
    if not core.OPENROUTER_KEY:
        raise HTTPException(503, "translation is offline right now, try again later")
    if f is not None:
        src = await f.read()
        name = name or "book.pdf"
        try:
            if zipfile.ZipFile(BytesIO(src)).read("mimetype") != b"application/epub+zip":
                raise ValueError
        except Exception:
            raise HTTPException(400, "that file is not an EPUB")
    else:
        got = _source(job)
        if not got:
            raise HTTPException(410, "this book's EPUB is gone; convert it again, then translate")
        src, name = got
    words = book_words(src)
    if words > MAX_WORDS:
        raise HTTPException(413, f"this book has {words:,} words; translation takes books up to {MAX_WORDS:,}")
    _sweep()
    tid = secrets.token_urlsafe(18)
    _path(tid, "src.epub").write_bytes(src)
    z = zipfile.ZipFile(BytesIO(src))
    items = sum(1 for n in z.namelist() if n.endswith((".xhtml", ".html", ".ncx"))
                for m in BLOCK.finditer(z.read(n).decode("utf-8", "replace")) if re.search(r"[^\W\d_]", TAG.sub("", m.group(3))))
    st = {"status": "pay", "lang": lang, "words": words, "items": items, "name": name, "job": job, "made": time.time()}
    key = core.shelf_key(request)
    if key and not _free_used(key):
        _use_free(key, tid)
        st["key"] = key
        _go(tid, st, "pass")
    else:
        _save(tid, st)
    core.event("book_translate_start", request, tid=tid, words=words, lang=lang, status=st["status"],
               key=bool(key))
    return JSONResponse(_public(tid, st), status_code=200 if st["status"] == "working" else 402)


@router.post("/book-translate/{tid}/paid")
def book_translate_paid(tid: str, request: Request, checkout: str = Form(...)):
    """Back from checkout: a paid, unused checkout for the translation product starts this book."""
    core = _core()
    st = _state(tid)
    if st.get("status") != "pay":
        return JSONResponse(_public(tid, st))
    cid = (checkout or "").strip()[:80]
    if not cid or not (core.paid_checkout(cid, BOOK_PRODUCT)
                       or st["words"] <= SHORT_WORDS and core.paid_checkout(cid, SHORT_PRODUCT)):
        raise HTTPException(402, "we could not find that payment yet; wait a minute and reload this page")
    if _cid_used(cid):
        raise HTTPException(409, "that payment already translated a book")
    st["cid"] = cid
    _go(tid, st, "paid")
    core.event("book_translate_paid", request, tid=tid, words=st["words"], lang=st["lang"])
    return JSONResponse(_public(tid, st))


@router.get("/book-translate/{tid}")
def book_translate_status(tid: str):
    st = _state(tid)
    return JSONResponse(_public(tid, st), headers={"Cache-Control": "no-store"})


@router.get("/book-translate/{tid}/epub")
def book_translate_file(tid: str):
    st = _state(tid)
    p = _path(tid, "out.epub")
    if not p.exists():
        raise HTTPException(404, "not ready yet")
    stem = re.sub(r"\.pdf$", "", st.get("name") or "book", flags=re.I)
    return FileResponse(p, media_type="application/epub+zip", filename=f"{stem} ({LANGS[st['lang']]}).epub")
