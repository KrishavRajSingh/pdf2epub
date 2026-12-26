"""PDF -> EPUB MVP. Free text-only. No auth, no DB, no storage."""
from collections import Counter
from difflib import SequenceMatcher
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import base64
import bisect
import csv
import difflib
import hashlib
import html
import json
import os
import random
import re
import zipfile
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
import unicodedata
import uuid
import contextvars
import math
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.parse
import urllib.request
import pymupdf
from ebooklib import epub
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
try:
    from guides import GUIDES, INDEX_BODY
except Exception:  # ponytail: a missing file must not take the site down
    GUIDES, INDEX_BODY = {}, "<p>Guides are unavailable right now.</p>"
FAQ = {"en": [
    ("Will it work on my Kindle?",
     "Yes. Send the EPUB to your Kindle with Amazon's Send to Kindle (by email, the app or the web page) and it "
     "lands in your library. Kobo, Apple Books and most phone readers open it as it is."),
    ("Is my file kept anywhere?",
     "No. We don't keep your PDF, and the finished EPUB is deleted ten minutes after you download it, so a second tap still works (or after an hour if you never do). A paid book's EPUB stays for 7 days so you can download it again. To read a scan, its pages are sent to Google's OCR, and hard pages can also go to an AI model. The same goes for a word that a PDF stores as a picture. There is no account."),
    ("My PDF is a scanned book. Does that work?",
     "Yes. Scanned pages are read with OCR (English, Portuguese, Spanish, Hindi, Telugu and Arabic), then split into chapters and paragraphs like any other PDF. "
     "Scans up to __FREEOCR__ pages are free. A longer scan is $1, $3 or $5 once for the whole book, full refund if you are not happy."),
    ("What happens to footnotes and maps?",
     "Footnotes move to the end of their chapter, under Notes. Maps, figures and pages that are mostly a picture "
     "come through as images."),
    ("Can it convert a book I bought from Kindle or Kobo?",
     "No. Store books are locked with DRM and are not PDFs. It converts PDFs you can open yourself."),
    ("Is there a page limit?",
     "Text PDFs convert free up to 2,000 pages, so almost any book goes through whole. Scans are free for the "
     "first __FREEOCR__ pages; the whole scan is $1, $3 or $5 once, up to 2,000 pages, with a full refund if you are not happy. "
     "Anything bigger: email us and we raise the limit for your book."),
    ("What if the paid conversion is not good enough?",
     "Email me within 30 days and I refund the full amount, no questions asked."),
    ("I already bought a pass. Where is my key?",
     "In the email with the subject \"Your ftak EPUB ... key\", sent right after you paid (check spam too). Open the link in it "
     "and the pass is on. Can't find it? At the bottom of this page, tap \"Mail me my key\" and type the email you paid with. "
     "The number on the receipt that starts with PDF2EPUB is the invoice, not the key."),
]}
try:
    from i18n import LANGS, FAQS
    FAQ.update(FAQS)
except Exception:  # ponytail: same rule, the english page must survive a missing translation file
    LANGS = {}
import time

app = FastAPI()
MAX_MB = 1000  # ponytail: launched at 50, then 200; 11-08 a 490MB upload was refused 3x, a 1GB test peaks ~5GB of the 8GB box
BIG_MB = 200  # ponytail: files over this convert one at a time across both workers, so two 1GB books cannot OOM the box together
BIG_LOCK = Path(os.environ.get("JOB_DIR", "/tmp/pdf2epub-jobs")).parent / "pdf2epub-big.lock"
MAX_PAGES = 2000  # ponytail (12-10, user yes): text free at any length. 13 paid orders: 7+ scans, 1 long text ($3); rival convert2epub is free on text and earns on scans. 150 (11-03) only walled readers Calibre serves free
OCR_MAX_PAGES = 200
# ponytail: OCR is the expensive work and the real pain, so that is where the wall sits. text PDFs
# stay free to 2,000 pages; a scan is free to 20 pages, then $5 unlocks the whole book right away
FREE_OCR_PAGES = 20
PAID_OCR_MAX_PAGES = 2000  # ponytail: 11-08 raised from 600 (user: run big paid scans as one long job, never refuse). ponytail: OCR runs as a background job now (the page polls), so railway's
# 5-minute idle cut no longer applies. 11-05: a 302-page scan in the request got a 502 and was thrown away
OCR_THREADS = 4  # ponytail: tesseract is a subprocess, so threads run it in parallel; hobby plan has 8 vCPU
FIG_MAX_PX = 2000  # ponytail: long side cap; 3x renders of a full page are ~1850x2400
JOB_DIR = Path(os.environ.get("JOB_DIR", "/tmp/pdf2epub-jobs"))  # ponytail: /tmp is shared by both uvicorn workers
JOB_TTL = 3600  # an unfetched epub is deleted after an hour
# ponytail (12-13, user "ok"): a paid book is kept 7 days on the data volume, so the mailed link still works the next
# morning and after a deploy (JOB_DIR is the container's /tmp); a 758-page scan takes an hour to make again
KEEP_DIR = Path(os.environ.get("LOG_DIR", ".")) / "books"
KEEP_DAYS = 7
JOB_MAX_RUN = 6 * 3600  # ponytail: the longest a job may run (2,000-page OCR); the page polls this long
GOT_GRACE = 600  # ponytail: a re-click or a phone download manager re-fetch within 10 min still gets the file (11-08: 200 then 404 x2)
RESEND_KEY = os.environ.get("RESEND_API_KEY", "")
# ponytail: epub.ftak.net was added in resend on 11-05 (dns on vercel); until resend verifies it, a send
# from it is refused, so fall back to opencorp.live (verified). no code change needed once it verifies
MAIL_FROMS = [x for x in [os.environ.get("MAIL_FROM", ""), "ftak EPUB <books@epub.ftak.net>",
                          "ftak EPUB <books@opencorp.live>"] if x]
MAIL_ATTACH_MAX = 15 * 1024 * 1024  # base64 adds a third and Gmail/Yahoo stop at 25 MB; a bigger book goes as a link
MAIL_AFTER = 90  # ponytail: mail the link only if the epub is still unfetched this long after it is done
# ponytail (12-12, user: "paid ones always on priority"): a priority queue instead of a plain pool. Paid books
# (a key or a one-book checkout) always start before free ones; among paid, a key with nothing running goes
# before a key that already has a book in, so one batch can't make another buyer wait (Syaqir 12-10 waited
# ~30 min behind a Batch key's scans). 2 runners per uvicorn worker, so 4 books at once on the box.
import itertools as _itertools
import queue as _queue
_JOB_Q = _queue.PriorityQueue()
_JOB_SEQ = _itertools.count()
_JOB_LIVE = Counter()  # owner (key or checkout) -> books queued or running in this process
_JOB_LIVE_LOCK = threading.Lock()


def _job_runner():
    while True:
        _, _, owner, fn, args = _JOB_Q.get()
        if fn is None:  # shutdown marker, queued after every real book
            _JOB_Q.task_done()
            return
        try:
            fn(*args)
        except Exception:
            traceback.print_exc()
        finally:
            if owner:
                with _JOB_LIVE_LOCK:
                    _JOB_LIVE[owner] -= 1
            _JOB_Q.task_done()


_JOB_RUNNERS = [threading.Thread(target=_job_runner, daemon=True, name=f"job-runner-{_i}") for _i in range(2)]
for _t in _JOB_RUNNERS:
    _t.start()


def _job_stop():
    """At exit, let queued and running books finish first (the old ThreadPoolExecutor did the same), so a
    runner is never killed in the middle of writing a log line (12-12: 'could not acquire lock for stdout')."""
    for _ in _JOB_RUNNERS:
        _JOB_Q.put(((9, 0), next(_JOB_SEQ), "", None, ()))
    for t in _JOB_RUNNERS:
        t.join(120)


threading._register_atexit(_job_stop)
OCR_MAX_PX = 3400  # long side; A4 at 200dpi is 2339
OCR_DPI = 200  # ponytail: 300 was 2x the cpu for no readable gain on print; trial credit is scarce
SCAN_FIG_DPI = 150  # ponytail: full-page scan at 200dpi is 4k pixels; 150 keeps maps readable and epub smaller
SCAN_MAX_PAGES = 60  # ponytail: 60 phone photos per batch keeps OCR under a couple of minutes  # ponytail: sync OCR ~2-5 req-min this size, queue (RQ) when bigger scans show up
SHELF_URL = "https://buy.polar.sh/polar_cl_1jZLYsY7lODWs2QOnhNALMww3O7if69LL4nRQ1JiNmJ"  # pdf2epub org, verified 200
ONETIME_URL = "https://buy.polar.sh/polar_cl_ORKV379p0AcaC2enSVTF9bL0IhujaIgYdrajV0D3mtc"  # $5 one book: unlocks the converter for one book up to 2,000 pages
SHELF_MAIL = "krishavrajsingh@gmail.com"
SHELF_PRODUCT = "8c3386ae-0aea-4dd2-87bc-7735b8af795a"
# ponytail: the first shelf buyer did ~20 books in one night and turned renewal off the same day.
# a shelf is a one-time job, so the same limits are sold once for 30 days too
BATCH_URL = "https://buy.polar.sh/polar_cl_DIV8bQHOvUqSGLvGPOceLOSWaSGxXDe0iQPm54gL2Cl"
BATCH_PRODUCT = "4c35ff8c-8fc9-451b-9861-815c5448e733"
BATCH_DAYS = 30
# ponytail (11-14): a reader with 1,000+ Telugu scans asked how to pay for the rest of his library.
# Tesseract misreads faded old print (bake-off 0.87); Gemini Flash-Lite reads it at 0.97 for ~$0.0015 a
# page, so the Library pass re-reads only the pages Tesseract was unsure of, up to a page budget per key
LIBRARY_URL = "https://buy.polar.sh/polar_cl_q3VCOcOJTr6AVmzofpCh8HNq5HTx2BM7a0nBU1y7hT8"  # $25 once, 90 days
LIBRARY_PRODUCT = "a90d0daf-0e76-4129-a94b-7f6eaa71a021"
LIBRARY_DAYS = 90
LIBRARY_SHARP = 8000  # pages; ~$12 of model spend at most on a $25 pass
SHARP_CONF = 90  # ponytail: same cut as scripts/manual_convert.py --gdrive: novels average 86-93, magazines 53-75
SHARP_MODEL = os.environ.get("SHARP_MODEL", "google/gemini-3.1-flash-lite")
SHARP_MAX_TOKENS = 2000  # output tokens per page read; a dense printed page is ~1,500
# (Linda 12-25: "heaps slow", 418 pages took 13 min) a page read is 4-9 s of waiting on Google or the AI while our
# own work is ~0.4 s a page. Drive read 18 at once as fast as 6 (0.23 s a page, not 0.64), so 18 wait together
SHARP_THREADS = 18
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "")
# Google Drive OCR, free: an OCR-only Google account's refresh token (drive.file scope) on a desktop OAuth client
DRIVE_CLIENT_ID = os.environ.get("DRIVE_CLIENT_ID", "")
DRIVE_CLIENT_SECRET = os.environ.get("DRIVE_CLIENT_SECRET", "")
DRIVE_REFRESH = os.environ.get("DRIVE_REFRESH_TOKEN", "")
DRIVE_THREADS = 18
ONEBOOK_PRODUCT = "c9dd91ab-92b9-4d82-a79d-191bd965cd86"
# ponytail: 11-10 price test. Half the books over the free cap are 165-412 pages and the rival's
# smallest pack is $3.75, so books up to 400 pages are offered at $3 instead of $5.
SHORT_URL = "https://buy.polar.sh/polar_cl_0xs3znrEUDiRWhJrHmHtJhaL6utEFjmHy1nDI2jpW3C"
SHORT_PRODUCT = "154810a2-37a4-4b8a-bc21-cb68fbd67ad8"
SHORT_MAX_PAGES = 400
# ponytail (11-25 test b): a scan that already has a text layer costs the rival 1 credit per 10 pages
# (~$0.35 a book, free on sign-up), so a reader (Spiritual-Willow2778) said ours at $5 costs far more.
# Those scans get a $1 whole-book offer; the checkout only converts an OCR-layer scan.
LAYER_URL = "https://buy.polar.sh/polar_cl_cPo8GrrTkP9sKqbuSKCT5Hme2E2M9e7fpsSVe3zDPhw"
LAYER_PRODUCT = "4ee7ace2-a936-49f9-85ec-270fa89b1a1f"
LAYER_PRICE = "$1"
# ponytail (11-25): credits, like the rival's packs but on a key (no account). Buying the pack mints a key
# holding PACK_CREDITS; each book spends by what it needed past the free part: text and OCR-layer scans
# 1 credit per 10 pages, OCR 1 per page, AI reading (opt-in) AI_CREDITS per page it re-reads.
PACK_URL = "https://buy.polar.sh/polar_cl_UHKrpBYADlITuHYEaSSjvvOcEypO7E0XxwOTS3laKCO"
PACK_PRODUCT = "17775bba-8902-4599-8e3b-5d1aaa6aa5a4"
PACK_CREDITS = 500
# ponytail (12-08): convert2epub runs a Christmas sale with a real "N left" price ladder. ours: 12 months
# of Shelf paid once, $9 for the first 30, $14 for the next 30, then $19, until 2 Jan. "left" is polar's
# real paid orders per step, never made up. the pass has no AI pages, so a heavy reader costs only cpu
HOLIDAY_TIERS = [  # (price, polar product, checkout link, seats or None for the last step)
    (9, "8cc26711-0827-4d3a-a2ad-d89cc7a2b9e1", "https://buy.polar.sh/polar_cl_69UFHzgv4n0MsAsflMYTSntJEafk53c8LNjAb28PUSI", 30),
    (14, "82d73c0b-b705-4349-8657-6df29568dda2", "https://buy.polar.sh/polar_cl_EXxaAckXXyz8KpIQfWBqICeMuz71tYwhYa5W817Trlw", 30),
    (19, "30f8aac5-9eaf-4e30-ae23-12d466fe7c13", "https://buy.polar.sh/polar_cl_72pFUJqLJSqZTtH4wJhH5DwPMO0Y5s7V3bQlN2BKnbQ", None),
]
HOLIDAY_PRODUCTS = tuple(t[1] for t in HOLIDAY_TIERS)
HOLIDAY_DAYS = 365
HOLIDAY_ENDS = datetime(2027, 1, 3, 8, 0, tzinfo=timezone.utc)  # 2 Jan is over in every timezone
_HOLIDAY_CACHE: list = [0.0, {}]
AI_CREDITS = 3
_AI_PAGES = contextvars.ContextVar("ai_pages", default=0)  # AI pages this run may use on a credit key
POLAR_TOKEN = os.environ.get("POLAR_TOKEN", "")  # ponytail: read-only OAT, only orders:read is needed
POLAR_ORDERS = "https://api.polar.sh/v1/orders/"
# ponytail: pin the API version; 2027-01 becomes polar's default in january 2027 and drops order fields
POLAR_VERSION = "2026-10"
# ponytail: a paying subscriber gets a key that lifts the per-file ceiling. no accounts, no db:
# the key is a secret string we mail them, they put it in the url as ?k=KEY
SHELF_KEYS = Path(os.environ.get("LOG_DIR", ".")) / "shelf-keys.txt"  # one key per line
PAID = Path(os.environ.get("LOG_DIR", ".")) / "paid-checkouts.txt"  # verified ids, so refresh is free
USED = Path(os.environ.get("LOG_DIR", ".")) / "used-checkouts.txt"  # one-book id + file hash, one book per payment
FREEBOOK = Path(os.environ.get("LOG_DIR", ".")) / "freebook.txt"  # token email ip date [digest], one free whole book per email
# ponytail (11-16): Cloudflare Web Analytics, same visitor counter as QRigin/DOMolition; the funnel stays on our log
CF_BEACON = '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon=\'{"token": "33b7cc180a8c4904b7cef84cbfbbc46b"}\'></script>'  # ggignore: public beacon id, served in every page's HTML, not a credential
FUNNEL_KEY = os.environ.get("FUNNEL_KEY", "")  # ponytail: /funnel shows money numbers, so it needs ?k=
SHELF_MAX_PAGES = 2000  # ponytail: same as the free text tier since 12-10; the paid part is whole scans
SHELF_MAX_MB = 1000
LOG = Path(os.environ.get("LOG_DIR", ".")) / "conversions.log"  # ponytail: on Railway set LOG_DIR=/data + volume, else dies with container
_HITS: dict[str, list[float]] = {}  # ponytail: in-mem throttle, redis when paid


def _epub_disp(fn: str) -> str:
    """Content-Disposition naming the EPUB after the uploaded PDF.

    ponytail: browsers let this header beat the page's a.download, so "book.epub" here renamed every
    folder conversion to the same name (ysvsr 11-14). filename* carries Telugu and other non-ASCII names.
    """
    base = re.sub(r"[\x00-\x1f\x7f/\\\"]", "", (fn or "").rsplit("/", 1)[-1])
    base = re.sub(r"\.pdf$", "", base, flags=re.I).strip()[:200] or "book"
    name = base + ".epub"
    ascii_ = re.sub(r"[^\x20-\x7e]", "_", name)
    return f"attachment; filename=\"{ascii_}\"; filename*=UTF-8''{urllib.parse.quote(name)}"


def shelf_key(request: Request) -> str:
    """Return the subscriber's key if the request carries a valid one.

    ponytail: the key rides in the url, so check the query string and the referer, because the
    form posts to /convert + location.search and some clients drop the query on the post.
    """
    k = (request.query_params.get("k") or request.headers.get("x-k") or "").strip()
    if not k:
        m = re.search(r"[?&]k=([0-9A-Za-z_-]{6,64})", (request.headers.get("referer") or "")[:120])
        k = m.group(1) if m else ""
    return _key_look(k)[0] if k else ""


def _key_look(k: str) -> tuple[str, str]:
    """(the stored key if it works now, else "", and its state: ok, ended or bad = never one of ours)."""
    try:
        lines = SHELF_KEYS.read_text().splitlines()
    except FileNotFoundError:
        return "", "bad"
    except OSError:
        return "", "unknown"  # a disk hiccup must not make the page forget a buyer's key
    today = datetime.now(timezone.utc).date().isoformat()
    want = _key_fold(k)
    for ln in lines:
        # ponytail: "CHECKOUT KEY" for shelf, "CHECKOUT KEY until=YYYY-MM-DD" for a batch pass
        parts = ln.split()
        if len(parts) >= 2 and _key_fold(parts[1]) == want:
            k = parts[1]  # ponytail: the stored spelling, so the Library budget is counted on one key
            if any(p.startswith("credits=") for p in parts[2:]):
                return (k if credits_left(k) > 0 else ""), "ok"  # an empty pack still shows its top-up link
            until = next((p[6:] for p in parts[2:] if p.startswith("until=")), "")
            if until:
                return (k, "ok") if today <= until else ("", "ended")
            return (k, "ok") if shelf_active(parts[0]) else ("", "ended")
    return "", "bad"


_KEY_FOLD = str.maketrans("1IO", "ll0")


def key_checkout(key: str) -> str:
    """The Polar checkout a key was minted for ("" for manual keys), so a paid book can be mailed to its buyer."""
    if not key:
        return ""
    try:
        for ln in SHELF_KEYS.read_text().splitlines():
            parts = ln.split()
            if len(parts) >= 2 and parts[1] == key:
                return parts[0] if re.fullmatch(r"[0-9a-f-]{36}", parts[0]) else ""
    except OSError:
        pass
    return ""


def _key_fold(k: str) -> str:
    """A key with its lookalike letters folded: 1/I/l all read as l, O as 0.

    ponytail: a Batch buyer typed his key into a second Mac twice (11-11, 11-19) with a 1 for
    the l, and every book there fell back to the free preview while the page said "Paid key active".
    keys are 20 random chars, so folding a few lookalikes cannot make two buyers' keys collide.
    """
    return k.translate(_KEY_FOLD)


SHELF_GRACE_DAYS = 34  # ponytail: a month plus 3 days, so a renewal that lands a day late never locks anyone out
_SHELF_CACHE: dict[str, tuple[float, bool]] = {}


def shelf_active(cid: str) -> bool:
    """A Shelf key works while the buyer's latest paid Shelf order is under 34 days old.

    ponytail: every monthly renewal is a new polar order, so the read-only orders token is enough
    (it cannot read /subscriptions). A cancel stops the renewals, so the key ends a month after the
    last payment. Fail open: a polar outage or a hand-made key ("manual ...") never locks a buyer out.
    """
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", cid) or not POLAR_TOKEN:
        return True
    hit = _SHELF_CACHE.get(cid)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    def get(q):
        req = urllib.request.Request(POLAR_ORDERS + q, headers={"Authorization": "Bearer " + POLAR_TOKEN,
                                                                "User-Agent": "pdf2epub/1.0", "Polar-Version": POLAR_VERSION})
        with urllib.request.urlopen(req, timeout=5) as r:
            return (json.load(r) or {}).get("items") or []
    try:
        first = get("?limit=1&checkout_id=" + cid)
        if not first:
            return True
        cust = first[0].get("customer_id") or ""
        orders = [o for o in get(f"?limit=10&customer_id={cust}&product_id={SHELF_PRODUCT}&sorting=-created_at")
                  if o.get("status") == "paid"]
        last = max(datetime.fromisoformat(o["created_at"].replace("Z", "+00:00")) for o in orders) if orders else None
    except Exception:
        return True
    ok = bool(last) and datetime.now(timezone.utc) - last < timedelta(days=SHELF_GRACE_DAYS)
    _SHELF_CACHE[cid] = (time.time(), ok)
    return ok


def paid_orders() -> int:
    try:  # ponytail: one line per Polar-verified checkout id; refunds still count, check Polar for those
        return len({ln.split()[0] for ln in PAID.read_text().splitlines() if ln.strip()})
    except OSError:
        return 0


def paid_checkout(cid: str, product_id: str) -> bool:
    """True only if Polar says this checkout succeeded for this product.

    ponytail: no db, so a verified id is appended to a file on the volume. Polar never un-pays a
    checkout, and the file is small (one line per sale). A missing token means no key, not a free one.
    """
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", cid or ""):
        return False
    try:
        for line in PAID.read_text().splitlines():
            if line.split()[:2] == [cid, product_id]:
                return True
    except OSError:
        pass
    if not POLAR_TOKEN:
        return False
    # ponytail: cloudflare bans python-urllib's default UA (error 1010), so name ourselves
    req = urllib.request.Request(POLAR_ORDERS + "?limit=1&checkout_id=" + cid,
                                 headers={"Authorization": "Bearer " + POLAR_TOKEN,
                                          "User-Agent": "pdf2epub/1.0", "Polar-Version": POLAR_VERSION})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            items = (json.load(r) or {}).get("items") or []
    except Exception:  # ponytail: a polar outage must not 500 the buyer's success page
        return False
    if not items or items[0].get("status") != "paid" or items[0].get("product_id") != product_id:
        return False
    try:
        with PAID.open("a") as fh:
            fh.write(f"{cid} {product_id}\n")
    except OSError:
        pass
    event("paid", None, checkout_id=cid, product=product_id, **_paid_source())  # ponytail: once per checkout, the file dedupes
    return True


def _paid_source(hours: float = 3) -> dict:
    """Which channel a sale came from: the last checkout click in the hours before it, plus that
    visitor's first tagged visit. Polar returns no visitor id, so the click is the join (12-13:
    18 sales had no source)."""
    try:
        lines = LOG.read_text().splitlines()[-20000:]
    except OSError:
        return {}
    now = datetime.now(timezone.utc)
    click = None
    for line in reversed(lines):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if (now - datetime.fromisoformat(r.get("t", ""))).total_seconds() > hours * 3600:
            break
        if r.get("ev") == "checkout_click":
            click = r
            break
    if not click:
        return {}
    v, first = click.get("v") or "", ""
    if v:
        for line in lines:
            if v in line:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("v") == v and r.get("ref"):
                    first = r["ref"].split("|")[0]
                    break
    return {"src": (click.get("ref") or "").split("|")[0][:60], "src_first": first[:60],
            "src_v": v, "src_cc": click.get("cc", ""), "src_offer": click.get("offer", "")}


def _holiday_paid(product: str) -> int:
    """Paid orders of one Holiday step: Polar's list (refunds drop out), else the local paid file."""
    n = 0
    try:
        n = sum(1 for ln in PAID.read_text().splitlines() if ln.split()[1:2] == [product])
    except OSError:
        pass
    if POLAR_TOKEN:
        req = urllib.request.Request(POLAR_ORDERS + "?limit=100&product_id=" + product,
                                     headers={"Authorization": "Bearer " + POLAR_TOKEN,
                                              "User-Agent": "pdf2epub/1.0", "Polar-Version": POLAR_VERSION})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                items = (json.load(r) or {}).get("items") or []
            n = sum(1 for o in items if o.get("status") == "paid")
        except Exception:
            pass  # ponytail: polar down = the local count, the banner never 500s the page
    return n


def holiday_state() -> dict:
    """The step on sale now: price, seats left at it (None on the last step), next price. 5 min cache."""
    if time.time() - _HOLIDAY_CACHE[0] > 300:
        _HOLIDAY_CACHE[:] = [time.time(), {p: _holiday_paid(p) for p in HOLIDAY_PRODUCTS}]
    sold = _HOLIDAY_CACHE[1]
    on = datetime.now(timezone.utc) < HOLIDAY_ENDS
    for i, (price, product, url, seats) in enumerate(HOLIDAY_TIERS):
        if seats is None or sold.get(product, 0) < seats:
            nxt = HOLIDAY_TIERS[i + 1][0] if i + 1 < len(HOLIDAY_TIERS) else None
            left = None if seats is None else seats - sold.get(product, 0)
            return {"on": on, "price": price, "left": left, "seats": seats, "next": nxt,
                    "url": url, "ends": HOLIDAY_ENDS.isoformat()}
    return {"on": False}


def onebook_pages(cid: str) -> int:
    """Page limit a paid one-book checkout buys: 2,000 for the $5 book, 400 for the $3 one, 0 unpaid."""
    if paid_checkout(cid, ONEBOOK_PRODUCT) or paid_checkout(cid, LAYER_PRODUCT):
        return SHELF_MAX_PAGES
    return SHORT_MAX_PAGES if paid_checkout(cid, SHORT_PRODUCT) else 0


def onebook_ok(cid: str, digest: str) -> int:
    """A paid one-book checkout converts one file (re-running that file stays free). Returns its
    page limit, 0 when the checkout is unpaid or already used on a different file."""
    try:
        for line in USED.read_text().splitlines():
            parts = line.split()
            if parts and parts[0] == cid and parts[1:2] != [digest]:
                return 0
    except OSError:
        pass
    return onebook_pages(cid)


def onebook_use(cid: str, digest: str):
    # ponytail: the file hash, never the file, so "nothing stored" stays true
    try:
        with USED.open("a") as fh:
            fh.write(f"{cid} {digest}\n")
    except OSError:
        pass


def _freebook_rows() -> list[list[str]]:
    try:
        return [l.split() for l in FREEBOOK.read_text().splitlines() if l.strip()]
    except OSError:
        return []


def freebook_ok(token: str, digest: str) -> bool:
    """A free-book token converts one whole book (re-running that same file stays free)."""
    rows = _freebook_rows()
    if not token or not any(r[0] == token for r in rows):
        return False
    used = [r for r in rows if r[0] == "used" and r[1:2] == [token]]
    return not used or any(r[2:3] == [digest] for r in used)


def freebook_use(token: str, digest: str):
    try:
        with FREEBOOK.open("a") as fh:
            fh.write(f"used {token} {digest}\n")
    except OSError:
        pass


def issue_key(checkout_id: str, days: int = 0, sharp: int = 0, credits: int = 0) -> str:
    """Mint a key for a paid checkout, once per checkout id.

    ponytail: no accounts, no db, no polar api call. the key is a random string in a file on the
    volume, and the checkout id is remembered so a refresh of the page does not mint a second one.
    """
    try:
        done = SHELF_KEYS.read_text()
    except OSError:
        done = ""
    m = re.search(rf"^{re.escape(checkout_id)}\s+(\S+)", done, re.M)
    if m:
        return m.group(1)
    key = secrets.token_urlsafe(15)
    try:
        with SHELF_KEYS.open("a") as fh:
            until = (datetime.now(timezone.utc) + timedelta(days=days)).date().isoformat() if days else ""
            fh.write(f"{checkout_id} {key}" + (f" until={until}" if until else "")
                     + (f" sharp={sharp}" if sharp else "") + (f" credits={credits}" if credits else "") + "\n")
    except OSError:
        pass
    print(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "key_issued": checkout_id,
                      "ua": ""}), flush=True)
    # ponytail: only a fresh key is mailed, so a refresh of /thanks never sends a second mail.
    # a thread, so a slow polar or resend never holds up the buyer's success page
    threading.Thread(target=_mail_key, args=(checkout_id, key, days, sharp, credits), daemon=True).start()
    return key


SHARP_USED = Path(os.environ.get("LOG_DIR", ".")) / "sharp-used.txt"  # "KEY PAGES" per book
_SHARP_LOCK = threading.Lock()


def sharp_left(key: str) -> int:
    """Pages of AI re-reading this key still has (0 for keys without the Library pass)."""
    if not key:
        return 0
    if key_credits(key) is not None:
        return _AI_PAGES.get()  # credit pack: only when the reader ticked AI reading, within the balance
    try:
        lines = SHELF_KEYS.read_text().splitlines()
    except OSError:
        return 0
    total = 0
    for ln in lines:
        parts = ln.split()
        if len(parts) >= 2 and parts[1] == key:
            total = next((int(p[6:]) for p in parts[2:] if re.fullmatch(r"sharp=\d+", p)), 0)
    if not total:
        return 0
    try:
        used = sum(int(b) for a, b in (ln.split() for ln in SHARP_USED.read_text().splitlines() if ln.strip())
                   if a == key)
    except (OSError, ValueError):
        used = 0
    return max(0, total - used)


CREDITS_USED = Path(os.environ.get("LOG_DIR", ".")) / "credits-used.txt"  # "KEY CREDITS" per book


def key_credits(key: str) -> int | None:
    """Credits a pack key was bought with; None for a key that is not a credit pack."""
    try:
        lines = SHELF_KEYS.read_text().splitlines()
    except OSError:
        return None
    for ln in lines:
        parts = ln.split()
        if len(parts) >= 2 and parts[1] == key:
            return next((int(p[8:]) for p in parts[2:] if re.fullmatch(r"credits=\d+", p)), None)
    return None


def _used(path: Path, key: str) -> int:
    try:
        return sum(int(b) for a, b in (ln.split() for ln in path.read_text().splitlines() if ln.strip()) if a == key)
    except (OSError, ValueError):
        return 0


def credits_left(key: str) -> int:
    """Credits left on a pack key: bought, minus books, minus AI_CREDITS per AI-read page."""
    total = key_credits(key) if key else None
    if total is None:
        return 0
    return max(0, total - _used(CREDITS_USED, key) - AI_CREDITS * _used(SHARP_USED, key))


def credit_cost(kind: str, pages: int) -> int:
    """Credits a book spends past the free part: kind is text, layer or ocr."""
    if kind == "ocr":
        return max(0, pages - FREE_OCR_PAGES)
    free = FREE_OCR_PAGES if kind == "layer" else MAX_PAGES
    return math.ceil(max(0, pages - free) / 10)


def credits_use(key: str, n: int):
    if n > 0:
        with _SHARP_LOCK, CREDITS_USED.open("a") as fh:
            fh.write(f"{key} {n}\n")


LANG_NAMES = {"te": "Telugu", "hi": "Hindi", "en": "English", "pt": "Portuguese", "es": "Spanish", "ar": "Arabic"}


# ponytail (davehasl19 12-01, A Century of Creepy Stories): on 17 portrait plates and blank leaves the
# model answered about the page instead of reading it ("This page contains no printed text.", "I cannot
# transcribe any text from this image because it is completely blank.") or made a page up ("The
# following is a list of the most common types of errors that occur in the transcription process")
AI_NO_TEXT = re.compile(r"^(?:(?:this|the) page (?:contains|has) no (?:printed |visible )?text|there is no "
                        r"(?:printed |visible )?text|i (?:cannot|can't|am unable to) transcribe|the following is "
                        r"a list of the most common types of)", re.I)
# ponytail: a picture page can also come back as a loop of unread marks ("of [?] [?] [?] ..."; 12-02)
AI_UNREAD = re.compile(r"\[\?\]")


def _made_up(text: str, layer: str) -> bool:
    """An AI page read that the scan's own OCR layer does not back up: invented, not read.

    ponytail: on blank leaves with show-through and on portrait plates the vision model writes a page
    of its own ("The following is a list of the principal officers of the United States...", 9 pages
    of Century of Creepy Stories, 12-05; each new wording slipped past AI_NO_TEXT). Real pages share
    94-99% of their 4+ letter words with even an old layer, the worst-scanned 24%; made-up pages 0%."""
    said = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", text)]
    seen = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", layer)}
    if len(said) < 5 or len(said) < 30 and len(seen) < 5:
        return False  # too little to judge (a title page whose layer is empty)
    return sum(w in seen for w in said) < 0.1 * len(said)


_AI_TLS = threading.local()  # the italic words of the page this thread's _sharp_page read last
AI_ITALIC = re.compile(r"(?<![\w*])\*(?=[^\s*])([^*\n]*?[^\s*])\*(?![\w*])")


def _ai_italics(text: str) -> tuple[str, list]:
    """The AI's page text with its *italic* marks taken out, and its words as (word, italic) for
    _mark_italics. ponytail (Mike 12-19, Manila Galleon): "your tool ignored italics ... the italicized
    names of all the ships": text PDFs kept italics from their fonts, AI-read scans had none. A lone
    asterisk (a footnote mark, "* * *") is no mark and stays."""
    flags, out, k = [], [], 0
    for m in AI_ITALIC.finditer(text):
        out.append(text[k:m.start()])
        flags += [False] * (m.start() - k)
        out.append(m.group(1))
        flags += [True] * len(m.group(1))
        k = m.end()
    out.append(text[k:])
    flags += [False] * (len(text) - k)
    plain = "".join(out)
    words = []
    for m in re.finditer(r"\S+", plain):
        lets = [flags[i] for i in range(m.start(), m.end()) if plain[i].isalnum()]
        if lets:
            words.append((m.group(), sum(lets) * 2 > len(lets)))
    return plain, words if any(it for _, it in words) else []


def _read_ital(read, img, lang):
    """read(img, lang) and the italic words it saw (from the same thread), as (text, words)."""
    _AI_TLS.italics = []
    t = read(img, lang)
    return t, getattr(_AI_TLS, "italics", [])


def scan_italics(doc, ai: dict | None, look: dict | None = None) -> list:
    """The book's italic words for build_epub: an AI-read page's own, else the lean of the printed words
    (pagelook), else the page's text layer's."""
    if look:
        ai = {**{i: k["ital"] for i, k in look.items()}, **(ai or {})}
    if not ai:
        return italic_runs(doc)
    out = []
    for i in range(len(doc)):
        out += ai[i] if i in ai else italic_runs([doc[i]])
    n = sum(it for _, it in out)
    return out if n and n * 2 <= len(out) else []


def _busy_wait(e, n: int):
    """A reader that says it has too many requests (429, Drive's 403, 503) gets a pause before the next try:
    asked again at once it refuses again, and the page falls to a worse reader."""
    if n < 2 and getattr(e, "code", None) in (403, 429, 503):
        time.sleep((3, 10)[n] * (1 + random.random()))


def _sharp_page(img: bytes, lang: str) -> str | None:
    """One page image read by the vision model; None on any failure (the Tesseract text stays)."""
    import base64
    prompt = (f"Transcribe every piece of text on this scanned page exactly as printed, mostly "
              f"{LANG_NAMES.get(lang, 'English')}. Follow reading order: columns left to right, each column "
              "top to bottom. Keep spelling exactly as printed; do not correct, modernize, translate, "
              "summarize or add anything. Write [?] for a word you cannot read. Ignore handwriting, pen marks, "
              "underlining and margin notes. Write each paragraph as one line, with a blank line between "
              "paragraphs. Italic type matters: look for slanted letters, often ship names, book titles, foreign "
              "words and stressed words, and wrap each italic word or phrase in asterisks, like *Centurion*'s. "
              "Where a printed row of stars or an ornament marks a scene break, write * * * on its own line. "
              "If the page has no printed text, output nothing. Output only the text.")
    # ponytail (Mike 12-19): "put an asterisk around italics" alone marked Wager in 1 of 2 runs; this wording 3 of 3
    # ponytail (12-12, user "8 usd used, how?"): no output cap; that day 1,980 page reads wrote 4.41M tokens
    # (2,227 a page, a printed page is 600-1,500) and cost $7.20, 3x the $0.0012 a page AI_LAYER_PAGES assumes.
    # A page that runs into the cap is a loop ("[?] [?]...", a dot leader): drop it, Drive's text stays
    body = {"model": SHARP_MODEL, "temperature": 0, "reasoning": {"enabled": False}, "max_tokens": SHARP_MAX_TOKENS,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(img).decode()}}]}]}
    if time.time() < _AI_BROKE["until"]:
        return None  # out of credits: Drive / Tesseract keep the page, no 2 wasted calls per page
    for n in range(3):
        try:
            r = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                       {"Authorization": "Bearer " + OPENROUTER_KEY, "Content-Type": "application/json"})
            with urllib.request.urlopen(r, timeout=180) as resp:
                j = json.load(resp)
            if j["choices"][0].get("finish_reason") == "length":
                return None  # ran into the cap: a loop, not a page; one call, no retry
            text = (j["choices"][0]["message"]["content"] or "").strip()
            unread = len(AI_UNREAD.findall(text))
            if text and (AI_NO_TEXT.search(text[:300]) or unread >= 20 and unread * 3 > len(text.split())):
                return ""  # the model says the page has no text (a portrait plate, a blank leaf): it has none
            if text:
                text, _AI_TLS.italics = _ai_italics(text)
                return text
        except Exception as e:
            print(f"sharp: {type(e).__name__}: {str(e)[:120]}", flush=True)
            # ponytail (12-10): a per-key spend cap answers 403 "Key limit exceeded", not 402; 1,300 pages
            # failed twice each for a day with no mail. Both mean no AI until someone adds money.
            if getattr(e, "code", None) in (402, 403):
                _ai_out_of_credits(e.code)
                return None
            _busy_wait(e, n)
    return None


_AI_BROKE = {"until": 0.0, "mailed": 0.0}
AI_PAUSE = 600  # seconds to skip AI reads after OpenRouter says 402


def _ai_out_of_credits(code: int = 402):
    """ponytail (12-05): OpenRouter ran dry 12-02 11:54 → 12-04 19:11 UTC; 12,180 page calls failed silently for
    55 h while paid scans fell back to Drive. Pause the AI for 10 min per 402 and mail the owner once per 6 h."""
    now = time.time()
    with _SHARP_LOCK:
        _AI_BROKE["until"] = now + AI_PAUSE
        mail = now - _AI_BROKE["mailed"] > 6 * 3600
        if mail:
            _AI_BROKE["mailed"] = now
    if mail:
        event("ai_out_of_credits", None)
        threading.Thread(target=_send_mail, daemon=True, args=(
            SHELF_MAIL, "pdf2epub: OpenRouter is out of credits",
            f"OpenRouter answered {code} ({'the API key hit its spend limit' if code == 403 else 'Payment Required'}). "
            "AI page reading is paused; scans fall back to Drive OCR until credits are added at "
            "https://openrouter.ai/settings/credits or the key's limit is raised at https://openrouter.ai/settings/keys")).start()


def sharp_pages(doc, layout: list, confs: dict, lang: str, key: str, read=None, img=None,
                italics: dict | None = None) -> int:
    """Swap Tesseract text for the vision model's on the pages Tesseract was unsure of, in place.

    ponytail: same page pick as scripts/manual_convert.py --gdrive, capped by the key's page budget.
    Returns the number of pages swapped (only those count against the budget)."""
    read = read or _sharp_page
    if not (OPENROUTER_KEY or read is not _sharp_page):
        return 0
    left = sharp_left(key)
    todo = [i for i, (t, _) in enumerate(layout) if confs.get(i, 100) < SHARP_CONF
            and (len(t.split()) >= 20 or confs.get(i) == 0)][:left]
    if not todo:
        return 0
    imgs = {}
    for i in todo:  # pymupdf is not thread-safe: render here, call the model in threads
        p = doc[i]
        dpi = min(200, int(2000 * 72 / max(p.rect.width, p.rect.height)))
        imgs[i] = img(i) if img else p.get_pixmap(dpi=dpi).tobytes("jpg", jpg_quality=88)
    with ThreadPoolExecutor(SHARP_THREADS) as ex:
        got = dict(zip(todo, ex.map(lambda i: _read_ital(read, imgs.pop(i), lang), todo)))
    ok = 0
    for i, (text, words) in got.items():
        n = len(layout[i][0].split())
        if text and len(text.split()) >= (0.5 * n if n >= 20 else 40):
            layout[i] = (text, layout[i][1])
            if italics is not None and words:
                italics[i] = words
            confs[i] = 100.0  # read again: not a page to check
            ok += 1
    if ok:
        with _SHARP_LOCK, SHARP_USED.open("a") as fh:
            fh.write(f"{key} {ok}\n")
    print(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "sharp": ok, "asked": len(todo),
                      "pages": len(layout)}), flush=True)
    return ok


_DRIVE_TOKEN = {"v": "", "exp": 0.0}
_DRIVE_LOCK = threading.Lock()


def _drive_token() -> str:
    with _DRIVE_LOCK:
        if time.time() < _DRIVE_TOKEN["exp"]:
            return _DRIVE_TOKEN["v"]
        body = urllib.parse.urlencode({"client_id": DRIVE_CLIENT_ID, "client_secret": DRIVE_CLIENT_SECRET,
                                       "refresh_token": DRIVE_REFRESH, "grant_type": "refresh_token"}).encode()
        with urllib.request.urlopen("https://oauth2.googleapis.com/token", body, timeout=30) as r:
            j = json.load(r)
        _DRIVE_TOKEN.update(v=j["access_token"], exp=time.time() + int(j.get("expires_in", 3600)) - 300)
        return _DRIVE_TOKEN["v"]


def _drive_clean(text: str) -> str:
    # ponytail: the export starts with a BOM and a "____" rule where the image sat; each line is a paragraph
    lines = [l.strip().lstrip("﻿") for l in text.splitlines()]
    return "\n\n".join(l for l in lines if l and not re.fullmatch(r"_+", l))


def _drive_page(img: bytes, lang: str) -> str | None:
    """One page image read by Google Drive's OCR (upload as a Google Doc, export text, delete);
    None on any failure. Same calls as scripts/gdrive_ocr.py, over plain HTTP."""
    api = "https://www.googleapis.com"
    for n in range(3):
        fid = None
        try:
            tok = _drive_token()
            b = "pdf2epub" + uuid.uuid4().hex
            meta = json.dumps({"name": "pdf2epub-ocr-" + b[-10:], "mimeType": "application/vnd.google-apps.document"})
            body = (f"--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
                    f"--{b}\r\nContent-Type: image/jpeg\r\n\r\n").encode() + img + f"\r\n--{b}--\r\n".encode()
            req = urllib.request.Request(f"{api}/upload/drive/v3/files?uploadType=multipart&fields=id&ocrLanguage={lang}",
                                         body, {"Authorization": "Bearer " + tok,
                                                "Content-Type": f"multipart/related; boundary={b}"})
            with urllib.request.urlopen(req, timeout=120) as r:
                fid = json.load(r)["id"]
            req = urllib.request.Request(f"{api}/drive/v3/files/{fid}/export?mimeType=text/plain",
                                         headers={"Authorization": "Bearer " + tok})
            with urllib.request.urlopen(req, timeout=120) as r:
                return _drive_clean(r.read().decode("utf-8", "replace"))
        except Exception as e:
            print(f"drive: {type(e).__name__}: {str(e)[:120]}", flush=True)
            _busy_wait(e, n)
        finally:
            if fid:
                try:
                    urllib.request.urlopen(urllib.request.Request(f"{api}/drive/v3/files/{fid}", method="DELETE",
                                           headers={"Authorization": "Bearer " + _drive_token()}), timeout=30)
                except Exception:
                    pass
    return None


def reread_pages(doc, layout: list, confs: dict, lang: str, key: str, drive=None, read=None,
                 every: bool = False, raw: dict | None = None, italics: dict | None = None,
                 look: dict | None = None) -> int:
    """Paid keys: unsure OCR pages go to Drive's free OCR first, then pages Drive missed go to the
    AI re-read while the key has Library pages left. In place; returns pages swapped.

    ponytail: ysvsr's 1,000 AI pages ran out after 8 books and the rest came out as raw Tesseract
    (11-18). Drive scored 0.95 vs Tesseract 0.87 on hard Telugu pages and costs nothing."""
    drive = drive or (_drive_page if DRIVE_REFRESH else None)
    done = 0
    look = look or {}
    first = {i: layout[i][0] for i in look if look[i]["figs"]}

    def shot(i):  # a page's lettering, handwriting and drawings stay pictures: painted out before it is read again
        p = doc[i]
        img = p.get_pixmap(dpi=min(200, int(2000 * 72 / max(p.rect.width, p.rect.height)))).tobytes("jpg", jpg_quality=88)
        return _blank_pics(p, img, look[i]["figs"]) if i in first else img
    if drive:
        # every=True (Arabic): Drive reads every page with words on it, sure or not
        todo = [i for i, (t, _) in enumerate(layout) if (every or confs.get(i, 100) < SHARP_CONF)
                and (len(t.split()) >= 20 or confs.get(i) == 0)]
        imgs = {}
        for i in todo:  # pymupdf is not thread-safe: render here, upload in threads
            imgs[i] = shot(i)
        with ThreadPoolExecutor(DRIVE_THREADS) as ex:
            got = dict(zip(todo, _parted(ex.map(lambda i: drive(imgs.pop(i), lang), todo), len(todo), 65, 82)))
        for i, text in got.items():  # confs updated in place: the caller lists what is still unsure
            n = len(layout[i][0].split())
            if text and len(text.split()) >= (0.5 * n if n >= 20 else 40):
                if raw is not None:
                    raw[i] = text  # Drive's own lines: arabic_chapters reads the page layout from them
                if lang in RTL_LANGS:
                    text = _merge_rtl(layout[i][0], text)  # Tesseract's word order, Drive's words
                layout[i] = (text, layout[i][1])
                confs[i] = 100.0  # read: the AI pass skips it
                done += 1
        print(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "drive": done, "asked": len(todo),
                          "pages": len(layout)}), flush=True)
    if sharp_left(key):
        done += sharp_pages(doc, layout, confs, lang, key, read, img=shot if look else None, italics=italics)
    for i, t in first.items():
        if layout[i][0] != t:
            layout[i] = (pagelook.put_figs(t, layout[i][0]), layout[i][1])
    return done


WEAK_CONF = 70  # ponytail (11-25, teardown play 2): clean novels score 86-93; under 70 a reader will notice garbled words


def weak_pages(layout: list, confs: dict) -> list[int]:
    """1-based PDF page numbers whose OCR stayed unsure after every re-read (text pages only, not pictures)."""
    return [i + 1 for i, (t, _) in enumerate(layout) if confs.get(i, 100) < WEAK_CONF and len(t.split()) >= 20]


def check_chapter(weak: list[int], total: int) -> list:
    """Last chapter of a scanned book: where the OCR may be wrong, so the reader knows where to look.

    ponytail: the only paid scan since the wall was refunded 11-23 for "many characters garbled";
    the reader found out by reading. Telling them first turns a surprise into a known limit."""
    if not weak:
        return []
    shown = ", ".join(map(str, weak[:60])) + (f" and {len(weak) - 60} more" if len(weak) > 60 else "")
    lead = (f"This book was scanned, so its text was read with OCR. On {len(weak)} of {total} pages the scan was hard "
            "to read and some words may be wrong. If a sentence looks odd, check the same page in your PDF:")
    return [("h1", "Pages to check"), ("p", lead), ("p", shown),
            ("p", "Send the PDF to " + SHELF_MAIL + " and we will read those pages again for you.")]


def _colour_share(page, dpi: int = 40) -> float:
    """Share of the page that is blue or red by _strip_pen's test, at low resolution."""
    from PIL import Image, ImageChops, ImageStat
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    r, g, b = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).split()
    blue = ImageChops.subtract(b, r).point(lambda v: 255 if v > 18 else 0)
    red = ImageChops.subtract(r, g).point(lambda v: 255 if v > 45 else 0)
    return ImageStat.Stat(ImageChops.lighter(blue, red)).mean[0] / 255


COLOUR_BOOK = 0.05  # median page share above which a book is printed in colour, not written on


def _colour_book(doc, sample: int = 24) -> bool:
    """A book printed in colour (picture books, comics): its coloured pixels are print, not pen.

    ponytail (Syaqir 12-12, Holiday pass, 365 Stories and Rhymes, Internet Archive scan, 392 p):
    every page has text set on purple, blue or pink pictures; _strip_pen painted the background
    and the coloured edges of black letters grey ("An  hat was  hen their"), 391/392 pages "inked",
    and the reader wrote that the EPUB lost words and mixed them up. Measured at 40-60 dpi: pen
    notes cover a median page 0-0.8% (Feasting Dead max 2.7%), this book 69% (lowest 10%: 17%)."""
    if not len(doc):
        return False
    idx = sorted({int(k * (len(doc) - 1) / max(1, sample - 1)) for k in range(min(sample, len(doc)))})
    shares = []
    for i in idx:
        try:
            shares.append(_colour_share(doc[i]))
        except Exception:
            pass
    return bool(shares) and sorted(shares)[len(shares) // 2] > COLOUR_BOOK


def _grey_page(page) -> bytes:
    """Grey JPEG of the page at _strip_pen's size, nothing painted out."""
    from PIL import Image
    dpi = min(220, int(2200 * 72 / max(page.rect.width, page.rect.height)))
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    buf = BytesIO()
    Image.frombytes("L", (pix.width, pix.height), pix.samples).save(buf, "JPEG", quality=88)
    return buf.getvalue()


def _strip_pen(page, colour: bool = False) -> tuple[bytes, bool]:
    """(grey JPEG of the page with blue and red pen ink painted over in the paper's tone, any ink found).
    A colour-printed book (`colour`, see _colour_book) keeps every pixel: its colour is print.

    ponytail: a library copy with blue-ink margin notes and underlining (davehasl19, The Feasting
    Dead, 11-21): every OCR read the handwriting as words ("strained O* on", "aXe") and the chapter
    numerals as junk. Only coloured pixels go, so black print under an underline stays readable."""
    if colour:
        return _grey_page(page), False
    from PIL import Image, ImageChops, ImageStat
    # ponytail: 2200px on the long side; at 2000 Drive dropped an underlined line and a drop cap (11-21).
    # Growing the ink mask by a pixel cost more print than the faint ink edges it caught.
    dpi = min(220, int(2200 * 72 / max(page.rect.width, page.rect.height)))
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    r, g, b = im.split()
    blue = ImageChops.subtract(b, r).point(lambda v: 255 if v > 18 else 0)
    red = ImageChops.subtract(r, g).point(lambda v: 255 if v > 45 else 0)
    mask = ImageChops.lighter(blue, red)
    grey = im.convert("L")
    inked = ImageStat.Stat(mask).mean[0] / 255 > 0.002
    if inked:
        grey.paste(int(ImageStat.Stat(grey).median[0]), mask=mask)
    buf = BytesIO()
    grey.save(buf, "JPEG", quality=88)
    return buf.getvalue(), inked


AI_LAYER_PAGES = 600  # ponytail (11-28): ~$0.0012 a page; a $1 layer book past ~600 pages would cost more than it nets
# ponytail (12-12, user): free previews only (~$2.40 a day), so a bot uploading scans can't run up the bill.
# Paid books skip it: a busy free day must not send a buyer's book to Drive; AI_KEY_PAGES and
# AI_LAYER_PAGES bound what one buyer can cost
# ponytail (12-12, user: "isnt drive ocr and tesseract enough, we will be in loss"): free readers get
# Tesseract and Drive only, no AI page reads; the budget stays for tests and a later change of mind
AI_DAY_PAGES = 0
_AI_DAY = {"d": "", "n": 0}
# ponytail (12-10): every layer scan got its first 600 pages read by the AI, whoever sent it; two $10 Batch
# passes then had ~16K AI pages read in a week (Lowe 9,779 = his whole $10) and the $15 key cap ran out.
# A key now gets AI_KEY_PAGES per AI_KEY_DAYS (~5 books, at most ~$1.80); past that Drive reads the pages.
AI_KEY_PAGES = 1500
AI_KEY_DAYS = 30
AI_KEY_USED = Path(os.environ.get("LOG_DIR", ".")) / "ai-key-pages.txt"  # "DATE KEY PAGES" per book


# ponytail (12-12, user "u decide"): a one-book purchase counts its AI pages under "co:<checkout>" for good:
# the $1 layer scan gets 300 (at ~$0.0015 a page it nets $0.81), the $5 book 600, and a re-run of the same
# purchase reads past them with Drive. K L's 758-page $1 scan ran twice on 12-12, up to 1,200 AI pages.
AI_LAYER_BUY_PAGES = 300


def _ai_limit(key: str) -> int:
    if key.startswith("co:"):
        return AI_LAYER_BUY_PAGES if paid_checkout(key[3:], LAYER_PRODUCT) else AI_LAYER_PAGES
    return AI_KEY_PAGES


def ai_key_left(key: str) -> int:
    """AI pages this key may still use in the rolling AI_KEY_DAYS window (a purchase: ever)."""
    since = "" if key.startswith("co:") else (datetime.now(timezone.utc) - timedelta(days=AI_KEY_DAYS)).date().isoformat()
    used = 0
    try:
        for ln in AI_KEY_USED.read_text().splitlines():
            d, k, n = (ln.split() + ["", "", "0"])[:3]
            if k == key and d >= since and n.isdigit():
                used += int(n)
    except OSError:
        pass
    return max(0, _ai_limit(key) - used)


def ai_key_use(key: str, n: int):
    if key and n > 0:
        with _SHARP_LOCK, AI_KEY_USED.open("a") as fh:
            fh.write(f"{datetime.now(timezone.utc).date().isoformat()} {key} {n}\n")


def _ai_reserve(n: int) -> int:
    """Pages the AI may read for this book: n, or what is left of today's budget."""
    with _SHARP_LOCK:
        today = datetime.now(timezone.utc).date().isoformat()
        if _AI_DAY["d"] != today:
            _AI_DAY.update(d=today, n=0)
        n = max(0, min(n, AI_DAY_PAGES - _AI_DAY["n"]))
        _AI_DAY["n"] += n
        return n


SCENE = "\ue014"  # a printed scene break (stars, an ornament) in a scan's page text: "* * *" in the EPUB
GAP = "\ue015"  # a wider blank gap between two paragraphs of a scan page: a blank line in the EPUB

# ponytail (user 12-20, a bought Kindle novel opening "B|ACK HOME IN MY kitchen" with a big B): a chapter that
# opens with a drop cap in the PDF opens with one in the EPUB, and only there. Each reader that puts a drop
# cap back on its word notes the paragraph's first words here (per job thread); build_epub sets that
# paragraph's first letter big when it opens a chapter or follows a heading.
_DROPS = threading.local()


def _dc_key(t: str) -> str:
    cores = [c for c in (re.sub(r"[\W_]", "", w.lower()) for w in re.sub("[\ue000-\uf8ff]", "", t or "").split()) if c]
    return " ".join(cores[:3]) if len(cores) >= 2 else ""


def _dc_note(t: str):
    k = _dc_key(t)
    if k:
        if not hasattr(_DROPS, "keys"):
            _DROPS.keys = set()
        _DROPS.keys.add(k)


def _dc_reset():
    _DROPS.keys = set()
SCENE_LINE = re.compile(r"(?:\*\s*){3}|⁂|[·•]\s*[·•]\s*[·•]")
GAP_LINE = "[[gap]]"
GAP_RATIO = 1.4  # Manila Galleon p329: scene break 2.0x the line pitch, the space round a letter 1.56-1.74x


def _page_gaps(img: bytes) -> list[str]:
    """The first line of text after each wider blank gap on a scan page, read by Tesseract (one line each).

    ponytail (Mike 12-19, Manila Galleon p329): "scene breaks / intentional spaces between paragraphs are not
    picked up ... it can be confusing for a scene to change with no visual indication". Asked to mark them, the
    AI model was right in 1 run of 2 and once marked a gap that is not there; the page picture is sure."""
    from PIL import Image
    im = Image.open(BytesIO(img)).convert("L")
    w, h = im.size
    small = im.resize((max(1, w // 4), max(1, h // 4)))
    sw, sh = small.size
    bg = sorted(small.getdata())[len(small.getdata()) // 2]
    box = small.crop((int(sw * .08), 0, int(sw * .92), sh))
    prof = list(box.point(lambda v: 255 if v < bg - 60 else 0).resize((1, sh), Image.BOX).getdata())
    # ponytail (davehasl19 12-20, Futures Unlimited, browned 1969 paperback): faint lines fell under the ink cut, so
    # the step across them read as a gap: 4-6 false gaps a page, each one a Tesseract call (~25 s under load), the
    # 244-page key run took over an hour. A real gap is blank paper even at a much lighter cut
    faint = list(box.point(lambda v: 255 if v < bg - 30 else 0).resize((1, sh), Image.BOX).getdata())
    rows = [v > 2 for v in prof]  # a row with a few dark pixels in 100
    lines, k = [], 0
    while k < sh:
        if rows[k]:
            a = k
            while k < sh and rows[k]:
                k += 1
            if k - a >= 2:
                lines.append((a, k))
        k += 1
    if len(lines) < 8:
        return []
    steps = sorted(b[0] - a[0] for a, b in zip(lines, lines[1:]))
    pitch = steps[len(steps) // 2]
    out = []
    # not after the first line (a running head) nor before the last (the page number)
    for n in range(1, len(lines) - 2):
        if lines[n + 1][0] - lines[n][0] >= GAP_RATIO * pitch and \
                not any(v > 2 for v in faint[lines[n][1] + 1:lines[n + 1][0] - 1]):
            a, b = lines[n + 1]
            crop = im.crop((0, max(0, a * 4 - 6), w, min(h, b * 4 + 6)))
            buf = BytesIO()
            crop.save(buf, "PNG")
            try:
                r = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "7"], input=buf.getvalue(),
                                   env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                                   capture_output=True, timeout=30)
                out.append(r.stdout.decode("utf-8", "replace").strip())
            except Exception:
                pass
    return [t for t in out if len(_head_key(t)) >= 4]


def _mark_gaps(text: str, firsts: list[str]) -> str:
    """Put a gap line before each AI paragraph that starts with one of those lines."""
    if not firsts:
        return text
    paras = re.split(r"\n\s*\n", text)
    keys = [_head_key(" ".join(p.split()[:6]))[:24] for p in paras]
    for f in firsts:
        fk = _head_key(" ".join(f.split()[:6]))[:24]
        best = max(range(1, len(paras)), key=lambda n: SequenceMatcher(None, fk, keys[n][:len(fk)]).ratio(), default=None)
        if best is not None and SequenceMatcher(None, fk, keys[best][:len(fk)]).ratio() >= .7:
            paras[best] = GAP_LINE + "\n\n" + paras[best] if not paras[best].startswith(GAP_LINE) else paras[best]
    return "\n\n".join(paras)


def _sharp_norm(text: str) -> str:
    """The AI's page text in Drive's shape, which the scan chapter finder reads: one paragraph per
    line, and a page number apart from its running head ("THE SPECTRE OF RISLIP ABBEY 179" ->
    two lines; the AI keeps them together, Drive splits them; together they became a heading)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out = []
    for k, ln in enumerate(lines):
        if k in (0, len(lines) - 1):
            # ponytail (Mike 12-19, Manila Galleon foreword): "[ix]" at a page foot was not taken for a page
            # number, so "after Anson had effected" and "his reforms" on the next page stayed two paragraphs;
            # "[375]" and a bare "ix" were dropped and joined. A bracketed folio goes bare here
            ln = re.sub(r"^[\[(]\s*(\d{1,4}|[ivxlcIVXLC]{1,7})\s*[\])]$", r"\1", ln)
        if ln == GAP_LINE:
            out.append(GAP)
            continue
        if SCENE_LINE.fullmatch(ln):
            # ponytail (Mike 12-19, Manila Galleon p329): "scene breaks ... are not picked up ... it can be confusing
            # for a scene to change with no visual indication". The AI marks the gap; the line had no letters
            # and was dropped as scan junk
            out.append(SCENE)
            continue
        if k in (0, len(lines) - 1) and len(ln) < 80 and not re.search(r"\.\s*\.", ln):
            # ponytail (12-06, Dream Boats foreword): front matter numbers its pages in roman ("viii A
            # FOREWORD"); "viii" tripped the no-lowercase check, so folio + head stayed one line and
            # were glued into the paragraph running over the page ("Grow-upvii viii A FOREWORD South")
            m = re.fullmatch(r"(\d{1,4}|[ivxlc]{1,7})\s+(.+)", ln) or re.fullmatch(r"(.+?)\s+(\d{1,4}|[ivxlc]{1,7})", ln)
            head = m and (m.group(2) if FOLIO.fullmatch(m.group(1)) else m.group(1))
            if m and not re.search(r"[a-z]{3}", head):
                out += [m.group(1), m.group(2)]
                continue
        out.append(ln)
    return "\n\n".join(out)


def _blank_page(page) -> bool:
    """No ink on the page and no words in its old layer: nothing to read.

    ponytail (davehasl19 12-01, A Century of Creepy Stories): the AI model, sent a blank leaf,
    wrote a made-up list ("The following is a list of the most common types of errors that occur
    in the transcription process") and it went into the book. A title page with one line still
    has ink (0.03% vs 0.00%)."""
    if len(page.get_text("words")) >= 3:
        return False
    pm = page.get_pixmap(dpi=40, colorspace=pymupdf.csGRAY)
    w, h, px = pm.width, pm.height, pm.samples
    vals = [px[y * w + x] for y in range(int(h * .1), int(h * .9)) for x in range(int(w * .1), int(w * .9))]
    if not vals:
        return False
    med = sorted(vals)[len(vals) // 2]
    return sum(v < med - 60 for v in vals) < 0.0001 * len(vals)


def _blank_facing(page, img: bytes) -> bytes:
    """The page image with a strip of the facing page at its left or right edge painted white, for the
    Drive / AI read.

    ponytail (marius 12-20, Whyte, The Social Life of Small Urban Spaces, ABBYY layer scan): the book was
    scanned two pages at a time and cut, so nearly every page carries a 5-12% wide strip of the facing
    page past the gutter. Drive read its cut-off line ends as ~150 junk paragraphs ("O n er, k,", "pei par
    arc mi"). The old layer leaves the strip out, so ink outside the layer's words is not this page's text,
    but only up to a column with no ink from top to bottom: a display-font chapter title the layer
    skipped ("Food", 12-20 first try cut its F) runs on into the body, so no clean column cuts through it.
    Only ink wholly past a margin outside the layer's text, within the outer 35%, goes: anything that
    touches the text area (a title, a photo) keeps every column it covers."""
    from PIL import Image
    allw = page.get_text("words")
    if sum(sum(c.isalpha() for c in w[4]) >= 2 for w in allw) < 3:
        # no layer. A photo page's caption is enough (15 of the 37 marius pages left with a strip had under 25
        # words): the cut still needs a clean margin and stays inside the outer 20%
        return img
    # page numbers count: a contents page's column of numbers (gsww4 p. viii) sits right of every word
    words = [w for w in allw if any(c.isalnum() for c in w[4])]
    r = page.rect
    x0s = [(w[0] - r.x0) / r.width for w in words]
    x1s = [(w[2] - r.x0) / r.width for w in words]
    # the layer itself sometimes holds a few of the strip's words (13 of 128 marius pages): a handful of
    # words wholly inside the outer 15%, with a gap before the body, does not set the page's edge
    few = max(3, len(words) // 25)
    edge_l = [e for e in x1s if e < 0.15]
    body_l = min((x for x, e in zip(x0s, x1s) if e >= 0.15), default=0)
    lo = body_l if edge_l and len(edge_l) <= few and max(edge_l) + 0.02 < body_l else min(x0s)
    edge_r = [x for x in x0s if x > 0.85]
    body_r = max((e for x, e in zip(x0s, x1s) if x <= 0.85), default=1)
    hi = body_r if edge_r and len(edge_r) <= few and min(edge_r) - 0.02 > body_r else max(x1s)
    im = Image.open(BytesIO(img)).convert("L")
    # dark pixels per column from the top to the page's last text line: under it marius pages carry a band of
    # the next page's patterned endpaper right across the width
    bottom = min(im.height, math.ceil((max(w[3] for w in words) - r.y0) / r.height * im.height) + 4)
    ink = list(im.crop((0, 0, im.width, bottom)).point(lambda v: 255 if v < 110 else 0)
               .resize((im.width, 1), Image.BOX).getdata())
    w, cut_l, cut_r = im.width, 0, im.width
    run = max(3, int(0.02 * w))
    wide = max(3, int(0.01 * w))  # print to paint out, not the scanner's 1-px border line  # a margin, not the gap between two letters of a big title (2% = ~12 pt)
    # under ~1% of the height dark in every column of a run this wide: margin, not print
    clean = lambda c: max(ink[max(0, c - run // 2):c + run // 2 + 1]) <= 2
    if 0.03 < lo <= 0.35:
        c = int((lo - 0.005) * w)
        while c > 0 and not clean(c):
            c -= 1
        if sum(v > 2 for v in ink[:c]) >= wide:
            cut_l = c
    if 0.65 <= hi < 0.97:
        c = math.ceil((hi + 0.005) * w)
        while c < w - 1 and not clean(c):
            c += 1
        if sum(v > 2 for v in ink[c:]) >= wide:
            cut_r = c
    if cut_l == 0 and cut_r == w:
        return img
    pm = pymupdf.Pixmap(img)
    if cut_l:
        pm.set_rect(pymupdf.IRect(0, 0, cut_l * pm.width // w, pm.height), (255,) * pm.n)
    if cut_r < w:
        pm.set_rect(pymupdf.IRect(cut_r * pm.width // w, 0, pm.width, pm.height), (255,) * pm.n)
    return pm.tobytes("jpg", jpg_quality=88)


def _facing_pen(page, colour: bool) -> bytes:
    img = _strip_pen(page, colour)[0]
    try:
        return _blank_facing(page, img)
    except Exception:
        return img


def _blank_pics(page, img: bytes, boxes) -> bytes:
    """The page image with its pictures painted white, for the AI / Drive read.

    ponytail (Esteban 12-16, El mundo en el oído): both readers transcribe the lettering inside an
    engraving (a plate's Latin labels "OSSICVLA ORGANI AVDITVS DIVERSORVM ANIMALIVM", "HOMINIS",
    "VITVLI"), and those caps lines opened a chapter of their own. The picture already goes into the
    book as a picture; its words must not come back as text."""
    r, pm, hit = page.rect, pymupdf.Pixmap(img), False
    for x0, y0, x1, y1 in boxes:
        if (x1 - x0) * (y1 - y0) >= 0.85:
            return img  # a whole-page picture: _scan_figures shows the page, its text is not body text
        if (x1 - x0) * (y1 - y0) > 0.5:
            # (anotherlevl 12-16, Greenblatt 299 p) a chapter opener's ornate title block came out as a
            # box over 69% of the page, title and first paragraphs in it: painted out, chapters 1-6 lost
            # their titles and ~200 words each. Engravings in a page of prose stay under half (Esteban's
            # biggest, 36%); a box this big is read as it was before 12-16
            continue
        clip = pymupdf.Rect(r.x0 + x0 * r.width, r.y0 + y0 * r.height, r.x0 + x1 * r.width, r.y0 + y1 * r.height)
        if not _inked(page.get_pixmap(dpi=SCAN_FIG_DPI, clip=clip)):
            continue  # _scan_figures drops it too (a gutter shadow over the running head)
        pm.set_rect(pymupdf.IRect(int(x0 * pm.width), int(y0 * pm.height), math.ceil(x1 * pm.width),
                                  math.ceil(y1 * pm.height)), (255,) * pm.n)
        hit = True
    return pm.tobytes("jpg", jpg_quality=88) if hit else img


def layer_scan_pages(doc, lang: str, key: str = "", drive=None, read=None, paid: bool = False,
                     thumbs: dict | None = None, pics: dict | None = None, italics: dict | None = None) -> list | None:
    """Pages of a scan that carries someone else's OCR layer, read again: pen ink removed, Google
    Drive's OCR first, then for paid keys the AI re-read on inked pages and failed reads.
    [(text, 1.0), ...], or None when Drive is not set up or failed on most pages (the caller then
    keeps the old text layer).

    ponytail: Internet Archive and similar scans come with an old OCR layer that the text path
    copied as-is; three books from one r/ebooks reader (11-18..11-21) all had misreads the printed
    page does not ("imtil", "PON SO LORN" for "A Story", handwriting as words). Drive read each one
    clean and costs nothing, so it runs for every reader; only the AI pass is paid.

    ponytail (11-28, davehasl19 Tales of Terror): the AI model now reads first, for free previews
    and paid books alike, up to AI_LAYER_PAGES per book and AI_DAY_PAGES a day; Drive reads the
    rest and any page the AI fails. Same 338 pages: lone words 12 -> 2, running heads 16 -> 0,
    ~100 more words right ("fled" not "fed"), 15/15 stories, ~$0.40. Drive's words were 99.9%
    right; its page order (a word lifted out of its line) was what readers wrote in about."""
    ai_used = set()
    layer_n = {}  # page -> 4+ letter words in its old layer, counted outside the reader threads
    # (Lowe 12-18) a scan with no text layer at all has nothing to judge an AI page by: all 38 AI pages of a
    # 50-shot scan were blanked against the empty layer
    has_layer = sum(len(doc[k].get_text().strip()) > 100 for k in range(0, len(doc), max(1, len(doc) // 20))) >= 2
    if drive is None:
        if not (OPENROUTER_KEY or DRIVE_REFRESH) or not len(doc):
            return None
        cap = min(len(doc), AI_LAYER_PAGES, ai_key_left(key) if key else AI_LAYER_PAGES)
        first = set(range((cap if key or paid else _ai_reserve(cap)) if OPENROUTER_KEY else 0))

        def read_page(i, img):
            if i in first:
                t, words = _read_ital(_sharp_page, img, lang)
                if t and words and italics is not None:
                    italics[i] = words
                if t:
                    try:
                        t = _mark_gaps(t, _page_gaps(img))
                    except Exception as e:
                        print(f"gaps: {type(e).__name__}: {str(e)[:80]}", flush=True)
                if t == "":
                    ai_used.add(i)
                    return ""  # nothing printed here; Drive would read the portrait as letters
                if t:
                    ai_used.add(i)
                    return _sharp_norm(t)
            return _drive_page(img, lang) if DRIVE_REFRESH else None
    else:
        read_page = lambda i, img: drive(img, lang)
    if not len(doc):
        return None
    pages, confs, inked, failed, drove, redo = [], {}, set(), 0, set(), []
    try:
        colour = _colour_book(doc)
    except Exception:
        colour = False

    def ready_page(i):
        """((page picture as the reader gets it, inked), small copy or None, nothing printed on it)"""
        try:
            img, ink = _strip_pen(doc[i], colour)
        except Exception:
            img, ink = doc[i].get_pixmap(dpi=150).tobytes("jpg", jpg_quality=88), False
        try:
            img = _blank_facing(doc[i], img)
        except Exception:
            pass  # the page is read whole, as before
        thumb = None
        if thumbs is not None:
            try:
                thumb = _exhibit_thumb(img, doc[i])
            except Exception:
                pass  # _exhibit_boxes renders the page itself
        if pics and i in pics:
            try:
                img = _blank_pics(doc[i], img, pics[i])
            except Exception:
                pass  # the page is read whole, as before
        return (img, ink), thumb, drive is None and _blank_page(doc[i])  # a given reader reads all

    ready = manypages.each(doc, ready_page, len(doc))
    step = 96  # ponytail: a 2,000-page paid book would hold ~400MB of page images at once
    for a in range(0, len(doc), step):
        part = list(range(a, min(a + step, len(doc))))
        win, got = {}, []
        ex = ThreadPoolExecutor(DRIVE_THREADS)
        for i in part:  # pymupdf is not thread-safe: render here, read in threads while the next page renders
            layer_n[i] = len(re.findall(r"[A-Za-z]{4,}", doc[i].get_text()))
            win[i], thumb, blank = next(ready)
            _job_part((a + i + 1) / (2 * len(doc)), 15, 88)  # pages made ready and pages read count half each
            if thumb is not None:
                thumbs[i] = thumb
            got.append(None if blank else ex.submit(read_page, i, win[i][0]))
        got = list(_parted(("" if f is None else f.result() for f in got), len(part),
                           15 + 73 * (a + part[-1] + 1) // (2 * len(doc)), 15 + 73 * (part[-1] + 1) // len(doc)))
        ex.shutdown()
        for i, text in zip(part, got):
            if IA_NOTICE.search(doc[i].get_text()):
                text = ""  # the archive's own "Digitized by" page, not the book
            elif i in ai_used and text and has_layer and _made_up(text, doc[i].get_text()):
                # ponytail (George 12-18): the AI's page shared under 10% of its words with a garbled old layer and
                # was blanked: 216 AI pages of 218, the paid book came out at 6.8k words of ~38k. A page the old
                # layer says has words is read by Drive instead; only a page with no layer words stays empty
                ai_used.discard(i)
                redo.append(i)
                text = (_drive_page(win[i][0], lang) if DRIVE_REFRESH else None) if layer_n.get(i, 0) >= 40 else ""
            if text:
                text = layerfill.glue_cap(text)  # before the lone "T" of "The" is dropped as scan junk
            if text and has_layer and i not in ai_used:
                try:
                    text = _drop_strip_lines(text, doc[i])
                except Exception:
                    pass  # the page keeps Drive's text as read
            if text is None:
                failed += 1
            elif text:
                drove.add(i)
            pages.append((doc[i].get_text() if text is None else text, 1.0))
            confs[i] = 0.0 if (text is None or (win[i][1] and i not in ai_used)) else 100.0
            if win[i][1]:
                inked.add(i)
    if key and drive is None:
        ai_key_use(key, len(ai_used))
    if failed > len(doc) / 2:
        return None
    todo = sorted(drove)  # pages Drive read; a failed page keeps the old layer's text as it is

    def cap_rows(k):
        try:
            return _cap_rows(doc[todo[k]])
        except Exception:
            return None

    for i, caps in zip(todo, _parted(manypages.each(doc, cap_rows, len(todo)), len(todo), 88, 97)):
            try:
                fixed = _fix_caps(_put_caps(pages[i][0], caps), _layer_caps(doc[i].get_text()))
                pages[i] = (_lone_words(doc[i], fixed), pages[i][1])
            except Exception:
                pass  # ponytail: a page whose layer can't be read keeps Drive's text as it is
    sharp = 0
    if key and sharp_left(key) and any(c < SHARP_CONF for c in confs.values()):
        sharp = sharp_pages(doc, pages, confs, lang, key, read, img=lambda i: _blank_pics(
            doc[i], _facing_pen(doc[i], colour), pics[i]) if pics and i in pics else _facing_pen(doc[i], colour),
            italics=italics)
    for i in sorted(drove):
        # (Linda 12-25) lines the reader skipped beside a big first letter, and breaks it ran together
        try:
            raw = pages[i][0]
            text, opening = layerfill.open_cap(doc[i], layerfill.repair(doc[i], raw), _drop_cap, raw)
            if opening:
                _dc_note(opening)
            pages[i] = (text, pages[i][1])
        except Exception as e:
            print(f"layerfill: {type(e).__name__}: {str(e)[:80]}", flush=True)
    for i in range(len(pages) - 1):
        try:
            pages[i] = (_page_end_hyphen(doc[i], pages[i][0], pages[i + 1][0]), pages[i][1])
        except Exception:
            pass  # ponytail: a page that can't be looked at keeps its text as read
    for i in range(len(pages)):
        try:
            pages[i] = (_layer_dashes(pages[i][0], doc[i].get_text()), pages[i][1])
        except Exception:
            pass
    try:
        _layer_titles(doc, pages, drove)
    except Exception:
        pass  # the pages keep Drive's text as read
    print(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "layer_scan": len(doc), "drive_failed": failed,
                      "inked": len(inked), "colour": colour, "sharp": sharp, "ai": len(ai_used),
                      "ai_doubted": len(redo)}), flush=True)
    return pages


def _layer_titles(doc, pages: list, drove) -> None:
    """In place: a chapter title from the printed contents that opens a page's old layer but that Drive did not
    read goes back at the top of the page's text.

    ponytail (marius 12-20, Whyte): Drive read "Concourses and Megastructures", set in a big display face over
    the chapter's first page, as "5082" and the chapter fell out of the contents. The ABBYY layer had it."""
    keys = _contents_keys([t for t, _ in pages])
    if not keys:
        return
    for i in sorted(drove):
        words = doc[i].get_text().split()[:12]
        text = pages[i][0]
        for n in range(min(8, len(words)), 0, -1):
            k = _squash(" ".join(words[:n]))
            if len(k) >= 4 and k in keys:
                if k not in _squash(text[:600]):
                    pages[i] = (" ".join(words[:n]) + "\n\n" + text, pages[i][1])
                break


def _layer_dashes(text: str, old: str) -> str:
    """Drive's "paradox-why" as "paradox—why" where the page's old OCR layer has a dash between the same words.

    ponytail (anotherlevl 12-16, Greenblatt, ABBYY FineReader layer): Drive reads every em dash as a
    hyphen, so "paradox—why", "Road—Then" lost their dashes; the old layer had them right. Only a
    word pair the old layer sets with a dash on that page changes, never a hyphen it doesn't."""
    if "—" not in old and "–" not in old:
        return text
    # a letter-spaced title ("B R I C K R O A D — T H E N") counts too: its letters run together
    old = re.sub(r"(?<![^\W\d_])([^\W\d_]) (?=[^\W\d_](?![^\W\d_]))", r"\1", old)
    dash = [(m.group(1).lower(), m.group(3).lower(), m.group(2))
            for m in re.finditer(r"([^\W\d_]+)\s*([—–])\s*([^\W\d_]+)", old)]

    def one(m):
        a, b = m.group(1).lower(), m.group(3).lower()
        d = next((d for l, r, d in dash if l == a and r == b or l.endswith(a) and r.startswith(b)
                  and len(a) >= 3 and len(b) >= 3), None)
        return m.group(1) + d + (m.group(2) if "\n" in m.group(2) else "") + m.group(3) if d else m.group(0)
    return re.sub(r"([^\W\d_]+)-(\s*)([^\W\d_]+)", one, text)


def _page_end_hyphen(page, text: str, nxt: str) -> str:
    """The page's text with a final "com." turned into "com-" when the picture shows a hyphen there.

    ponytail (davehasl19, Tales of Terror 11-26): the printed "Glasgow com-" at a page foot was a
    faint short dash; Drive read it as "com.", so the sentence ended there and "pany, and was..."
    on the next page became its own paragraph. Only the ink decides, never the word: the mark
    after the page's last word is found with the old layer's word box; a hyphen sits halfway up
    the letters, a full stop on the line they stand on. Measured on the whole book: hyphens
    0.35-0.52 of the letter height, full stops 0.07-0.21."""
    m = re.search(r"([A-Za-z]+)\.$", text.rstrip())
    first = next((ln for ln in nxt.splitlines() if re.search(r"[a-z]", ln)), "")
    if not m or not first.lstrip("\"'‘“ ")[:1].islower():
        return text
    word = m.group(1).lower()
    ws = [w for w in page.get_text("words") if w[4].strip("-.,;:'’‘\"­").lower().startswith(word)]
    if not ws:
        return text
    w = max(ws, key=lambda w: (w[3], w[2]))  # the lowest, rightmost one: the page's last line
    lh = w[3] - w[1]
    clip = pymupdf.Rect(w[0], w[1] - lh * 0.3, min(page.rect.x1, w[2] + lh * 1.5), w[3] + lh * 0.3)
    pix = page.get_pixmap(dpi=300, clip=clip, colorspace=pymupdf.csGRAY)
    W, H, s = pix.width, pix.height, pix.samples
    ink = [[s[y * W + x] < 128 for x in range(W)] for y in range(H)]
    rows = [sum(r) for r in ink]
    cols = [sum(ink[y][x] for y in range(H)) for x in range(W)]
    dense = [y for y in range(H) if rows[y] > max(rows) * 0.4]
    xs = [x for x in range(W) if cols[x]]
    if not dense or not xs:
        return text
    xtop, base = dense[0], dense[-1]
    xh = max(base - xtop, 1)
    x1 = x0 = xs[-1]
    while x0 > 0 and any(cols[x0 - k] for k in (1, 2, 3) if x0 - k >= 0):
        x0 -= 1
    by = [y for y in range(H) if any(ink[y][x0:x1 + 1])]
    bw, bh = x1 - x0 + 1, by[-1] - by[0] + 1
    rel = (base - (by[0] + by[-1]) / 2) / xh
    if bh <= xh * 0.5 and bh <= bw <= xh * 1.2 and 0.3 <= rel <= 0.8:
        return text.rstrip()[:-1] + "-"
    return text


def _lone_words(page, text: str) -> str:
    """Drive's page text with a word it cut loose put back where the old layer has it.

    ponytail (davehasl19, Tales of Terror 11-28): justified type leaves a wide gap after a full
    stop, and Drive made the word on the far side of it a block of its own, printed after the
    paragraph: "the whole busi- The woman ..." then "ness." alone; "true, weeks" then "Three"
    alone (~40 spots in that book). The layer's words are bad ("T he", "6pell") but in order, so
    the match is on letters only: 6 letters before + the lone word + 6 after must be in the
    layer, at exactly one gap of Drive's text that is not the word's own place. One neighbour
    word was not enough ("and | the" put "kept me going." in another sentence). A short line
    that really is a paragraph ("'Yes.'") matches only at its own place, so it stays; a gap only
    marks away from that place is the same place ("lady or gentleman | ?'" + "'A gentleman.'").

    ponytail (davehasl19, A Century of Creepy Stories 12-07): the cut-off bit can be a phrase,
    "'She went to the dress" (5 words) printed two paragraphs after "Simon's manner contracted.",
    so up to 8 words move; a longer piece is a paragraph the reader just ordered differently."""
    key = lambda w: re.sub(r"[\W_]+", "", w).lower()
    layer = key(page.get_text())
    paras = text.split("\n\n")
    k = 0
    while k < len(paras):
        lone = key(paras[k])
        if not 1 <= len(paras[k].split()) <= 8 or len(lone) < 2 or not re.search("[a-z]", paras[k]) or lone not in layer:
            k += 1
            continue
        toks = [(q, m.end(), key(m.group())) for q, p in enumerate(paras) if q != k for m in re.finditer(r"\S+", p)]
        keys = [t[2] for t in toks]
        at, own = [0], None  # letters before each gap; own = the word's own place
        for t in range(len(toks)):
            at.append(at[-1] + len(keys[t]))
            if t + 1 < len(toks) and toks[t][0] < k < toks[t + 1][0]:
                own = at[-1]
        if own is None:
            own = 0 if not toks or toks[0][0] > k else at[-1]
        spots, home = [], False
        for t in range(len(toks) - 1):
            before, after = "".join(keys[max(0, t - 5):t + 1])[-6:], "".join(keys[t + 1:t + 7])[:6]
            if len(before) == len(after) == 6 and before + lone + after in layer:
                if at[t + 1] == own:
                    home = True  # fits where it is ("his | son.'" and "Son! | Owen" both fit)
                else:
                    spots.append(toks[t][:2])
        if home or len(spots) != 1 or not re.search("[a-z]", paras[spots[0][0]]):
            k += 1  # ponytail: never onto a page number or running head ("523 She went away")
            continue
        q, end = spots[0]
        paras[q] = paras[q][:end] + " " + paras[k].strip() + paras[q][end:]
        del paras[k]
        k = 0  # indexes moved: look again from the top
    return "\n\n".join(paras)


def _put_caps(text: str, caps: list) -> str:
    """Drive's page text with the drop caps the picture shows put back. ponytail: Drive loses a
    two-line drop cap like the old layer does ("ere's a quick start", Ageless Spine 11-22). The
    layer says which line it starts; the same words starting a line in Drive's text, still
    lowercase, get the letter. Drive's line that already has it ("Here's") does not match."""
    flat = text.replace("\u2019", "'").replace("\u2018", "'")
    for _, row, cap in caps:
        words = row.replace("\u2019", "'").replace("\u2018", "'").split()[:4]
        if len(words) < 2:
            continue
        m = re.search(r"(?:^|\n)[ \t]*(" + r"\s+".join(map(re.escape, words)) + ")", flat)
        if m and flat[m.start(1)].islower():
            k = m.start(1)
            text, flat = text[:k] + cap + text[k:], flat[:k] + cap + flat[k:]
            _dc_note(cap + row)
    return text


def _layer_caps(layer: str) -> list:
    """[(printed first word, rest, next word)] for each drop cap the page's OCR layer kept as a line of its own.

    ponytail (davehasl19, A Century of Creepy Stories v2, 12-08): an ABBYY layer keeps a story's
    drop cap as a one-letter line ("T" then "HIS thing is so rare", "C" then "OLONEL CHARTRES",
    "M" then "R. BUNSTABLE'S"). The reader's text lost the letter or put it in the wrong place on
    ~15 stories ("HIS thing", "CNOLONEL", "'N 1779", "A S Foster"). "A" and "I" are words too
    ("A / MAN stepped", "I / SPENT my last"), so they join only a one-letter rest (IN, IT, AS, AT)."""
    lines = [ln.strip() for ln in layer.split("\n")]
    got = []
    for k, ln in enumerate(lines[:12]):
        if not re.fullmatch(r"[A-Z]", ln) or k + 1 >= len(lines):
            continue
        r = re.match(r"([A-Z]+\.?|[0-9]+),?\s+(\w+)", lines[k + 1])
        if not r or (ln in "AI" and len(r.group(1).rstrip(".")) > 1):
            continue  # the next line must go on with a word: "I" over a lone "W" is a numeral and a cap
        got.append((ln + r.group(1), r.group(1), r.group(2)))
    return got


def _fix_caps(text: str, caps: list) -> str:
    """The reader's page text with each lost or misplaced drop cap from _layer_caps put back, in
    the page's first 600 letters only, where a story's first line sits."""
    for word, rest, after in caps:
        head = text[:600].replace("\u2019", "'").replace("\u2018", "'")  # same length: offsets hold
        # ponytail: the word after it too, so a title starting "THE" doesn't read as "THE flat" done
        tail = r",?\s+" + re.escape(after)
        if re.search(r"(?:^|\n)[ \t]*[\"“‘']?" + re.escape(word) + tail, head):
            _dc_note(word + " " + after)
            continue  # already printed right
        cap = word[: len(word) - len(rest)]
        m = re.search(r"(^|\n)([ \t]*[\"“]?)(?:" + re.escape(cap) + r"\s+|[A-Z]{1,2}|['‘’])?"
                      + re.escape(rest) + r"(?=" + tail + ")", head)
        if m:
            text = text[:m.start()] + m.group(1) + m.group(2) + word + text[m.end():]
            _dc_note(word + " " + after)
    return text


def _order_email(checkout_id: str) -> str:
    """The email the buyer paid with, from the polar order (the checkout email is the identity)."""
    if not POLAR_TOKEN:
        return ""
    req = urllib.request.Request(POLAR_ORDERS + "?limit=1&checkout_id=" + checkout_id,
                                 headers={"Authorization": "Bearer " + POLAR_TOKEN,
                                          "User-Agent": "pdf2epub/1.0", "Polar-Version": POLAR_VERSION})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            items = (json.load(r) or {}).get("items") or []
    except Exception:
        return ""
    return ((items[0].get("customer") or {}).get("email") or "") if items else ""


def _mail_key(checkout_id: str, key: str, days: int = 0, sharp: int = 0, credits: int = 0):
    """Mail a fresh Shelf or Batch key to the buyer, so losing the tab or the browser never loses it."""
    to = _order_email(checkout_id)
    if not (RESEND_KEY and re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}", to)):
        event("key_mail_failed", None, checkout=checkout_id[:8], err="no resend key or no email")
        return
    name = "Credit pack" if credits else ("Library pass" if sharp else (
        "Holiday pass" if days == HOLIDAY_DAYS else "Batch pass" if days else "Shelf"))
    plan = (f"Credit pack ({credits} credits, they never expire)" if credits
            else f"{name} ({days} days, it does not renew)" if days else "Shelf")
    if credits:
        sharp = 0  # the AI line below is for the Library pass
    extra = (f"Scans get the sharper AI reading on the pages regular OCR finds hard to read, for up to "
             f"{sharp:,} pages.\n\n") if sharp else ""
    if credits:
        extra = ("A book spends credits only past the free part: a text PDF or a scan that already has text "
                 "1 credit per 10 pages, a scan that needs OCR 1 per page, AI reading 3 per page it re-reads. "
                 "The converter shows what is left.\n\n")
    body = (f"Thanks for buying ftak EPUB {plan}. Your key:\n\n{key}\n\n" + extra +
            f"Open this link to convert with the paid limits (books up to 2,000 pages, 1GB, scans included):\n\n"
            f"https://epub.ftak.net/?k={key}\n\n"
            "No account, no password. The browser you open it in remembers the key. "
            "Keep this email: on a new device, open the link again.\n\n"
            "A book that comes out wrong? Reply with the title and a screenshot of that page, and I will fix it and send you a new copy.\n\n"
            "Krishav, ftak EPUB")
    ok, err = _send_mail(to, f"Your ftak EPUB {name} key", body)
    if ok:
        event("key_mailed", None, checkout=checkout_id[:8], sender=ok)
    else:
        event("key_mail_failed", None, checkout=checkout_id[:8], err=err)


_KEYMAIL_HITS: dict[str, list[float]] = {}
_KEYMAIL_LOCK = threading.Lock()
_BUYER: dict[str, str] = {}  # checkout id -> the email it was paid with, asked from Polar once


def _keymail_ok(who: str, limit: int, window: int) -> bool:
    """True, and counted, if `who` asked fewer than `limit` times in the last `window` seconds."""
    now = time.time()
    with _KEYMAIL_LOCK:
        hits = [t for t in _KEYMAIL_HITS.get(who, []) if now - t < window]
        ok = len(hits) < limit
        _KEYMAIL_HITS[who] = hits + [now] if ok else hits
    return ok


def _resend_keys(email: str):
    """Mail a buyer the links of every pass they paid for that still works (12-26: a Holiday buyer came back
    after 10 days on a browser that had forgotten the key, and the site asked them to pay again)."""
    want, links = email.strip().lower(), []
    try:
        lines = SHELF_KEYS.read_text().splitlines()
    except OSError:
        lines = []
    for ln in reversed(lines):
        parts = ln.split()
        if len(parts) < 2 or not re.fullmatch(r"[0-9a-f-]{36}", parts[0]):
            continue
        if not _BUYER.get(parts[0]):
            _BUYER[parts[0]] = _order_email(parts[0]).strip().lower()
        if _BUYER[parts[0]] == want and _key_look(parts[1])[0]:
            links.append(f"https://epub.ftak.net/?k={parts[1]}")
    if not links:
        event("key_resent", None, found=0)
        return
    ok, err = _send_mail(want, "Your ftak EPUB pass key, again",
        "Here is your ftak EPUB pass again. Open this link and the paid limits are on:\n\n" + "\n\n".join(links)
        + "\n\nThe key is the part after k=. The browser you open it in remembers the key, but some browsers forget "
        "it after a while, so keep this email.\n\nTrouble getting in? Just reply.\n\nKrishav, ftak EPUB")
    event("key_resent" if ok else "key_mail_failed", None, found=len(links), err=err)


def _send_mail(to: str, subject: str, body: str, attach: tuple[str, bytes] | None = None) -> tuple[str, str]:
    """Send one plain-text mail through resend, with one (file name, bytes) attached if given.
    Returns (sender domain, "") or ("", error)."""
    err, extra = "", {}
    if attach:
        extra = {"attachments": [{"filename": attach[0], "content": base64.b64encode(attach[1]).decode(),
                                  "content_type": "application/epub+zip"}]}
    for sender in MAIL_FROMS:
        req = urllib.request.Request("https://api.resend.com/emails", method="POST",
            data=json.dumps({"from": sender, "to": [to], "reply_to": SHELF_MAIL,
                             "subject": subject[:120], "text": body, **extra}).encode(),
            headers={"Authorization": "Bearer " + RESEND_KEY, "Content-Type": "application/json",
                     "User-Agent": "pdf2epub/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=60 if attach else 10):
                return sender.split("@")[-1][:-1], ""
        except urllib.error.HTTPError as e:
            err = f"{e.code} {sender}"
            if e.code not in (403, 422):
                break  # ponytail: only an unverified sender is worth retrying with the next one
        except Exception as e:
            err = str(e)[:80]
            break
    return "", err

import contextvars  # noqa: E402
IS_HEAD = contextvars.ContextVar("is_head", default=False)  # set by HeadAsGet: a HEAD is no visit


def _write(line: str):
    if IS_HEAD.get() and '"visit": 1' in line:
        return  # a link checker's HEAD request is not a reader
    try:
        if LOG.exists() and LOG.stat().st_size > 20_000_000:
            # ponytail: keep one old file, the funnel needs more than a day of history
            LOG.replace(LOG.with_suffix(".log.1"))
        with LOG.open("a") as fh:
            fh.write(line + "\n")
    except OSError:
        pass  # ponytail: analytics never breaks conversion
    print(line, flush=True)  # ponytail: stdout copy so the counters survive a host move (no volume)


def vid_of(request: Request | None) -> str:
    # ponytail: a random id the page keeps in localStorage, no cookie, no account. it is what joins
    # a visit to its convert, its paywall and its payment, so the funnel counts people, not hits
    if request is None:
        return ""
    v = request.headers.get("x-v") or request.query_params.get("v") or ""
    return v if re.fullmatch(r"[0-9A-Za-z]{8,40}", v) else ""


GEO_DB = Path(os.environ.get("LOG_DIR", ".")) / "dbip-country.mmdb"  # DB-IP lite (CC BY 4.0), monthly file on the /data volume
_GEO = None


def cc_of(request: Request | None) -> str:
    """Two-letter country of the visitor, '' if unknown. Only the code is logged, never the IP."""
    # ponytail (11-25): user wanted to know where paywall hits and buy clicks come from (UPI/INR question)
    global _GEO
    if request is None:
        return ""
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "")
    if _GEO is None:
        try:
            import maxminddb
            _GEO = maxminddb.open_database(str(GEO_DB))
        except Exception:
            _GEO = False
    if not _GEO or not ip:
        return ""
    try:
        r = _GEO.get(ip) or {}
        return str((r.get("country") or {}).get("iso_code") or "")[:2]
    except Exception:
        return ""


def log(ok: bool, pages: int, kb_in: int, kb_out: int, err: str = "", ref: str = "", email: str = "",
        request: Request = None):
    _write(json.dumps({"t": datetime.now(timezone.utc).isoformat(),
        "ok": ok, "pages": pages, "in": kb_in, "out": kb_out, "err": err[:80],
        "ref": ref[:60], "email": email, "ua": ua_of(request)[:120] if request else "",
        "v": vid_of(request), "cc": cc_of(request)}))


def crash_reason(e: BaseException) -> str:
    """'crash KeyError in _structure:1234: 'x'' - type, the deepest app.py frame, the message."""
    where = ""
    for fr in traceback.extract_tb(e.__traceback__):
        if fr.filename.endswith("app.py"):
            where = f" in {fr.name}:{fr.lineno}"
    return f"crash {type(e).__name__}{where}: {str(e)[:40]}"[:80]


def event(name: str, request: Request | None = None, **fields):
    """One funnel step. `ev` lines are not visits or conversions, /stats skips them."""
    _write(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "ev": name[:40],
        "v": vid_of(request), "ref": ref_of(request)[:60] if request else "",
        "ua": ua_of(request)[:120] if request else "", "cc": cc_of(request), **fields}))

def ref_of(request: Request) -> str:
    # ponytail: reddit sends origin-only referer, ?s= tag distinguishes which post
    raw = request.headers.get("referer") or ""
    s = request.query_params.get("s", "") or request.query_params.get("utm_source", "")
    if not s:
        # ponytail: newsletter links carry utm_source, and the convert POST keeps the query
        m = re.search(r"[?&](?:s|utm_source)=([^&#]+)", raw)
        if m:
            s = m.group(1)
    r = raw[:80]
    return f"{s}|{r}" if s or r else ""

BOT_UA = re.compile(r"bot|crawl|spider|slurp|curl|wget|python-requests|python-urllib|"
                     r"httpclient|scrapy|headless|phantom|pingwatch|pingdom|uptimerobot|"
                     r"statuscake|betteruptime|facebookexternalhit|embedly|quora link preview|"
                     r"whatsapp|telegrambot|discordbot|twitterbot|linkedinbot|applebot|"
                     r"ahrefs|semrush|mj12|dotbot|petal|bytespider|gptbot|ccbot|perplexity", re.I)


def ua_of(request: Request) -> str:
    return request.headers.get("user-agent") or ""


def is_bot(ua: str) -> bool:
    if not ua:
        return True  # ponytail: no user agent = not a browser
    return bool(BOT_UA.search(ua))


def throttle(request: Request, limit: int = 30, window: int = 60, day_limit: int = 300):
    # ponytail: day cap so one script cannot burn the trial credit overnight
    # ponytail: behind railway request.client.host is the rotating proxy ip, so the day cap never fired
    # ponytail: the real shelf owner did 68 files in 32 min (9/min peak) from one ip, so a 10/min
    # and 30/day cap would have cut that revenue event in half. generous, the page cap is the real limit
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "?")
    now = time.time()
    hits = [t for t in _HITS.get(ip, []) if now - t < window]
    day = [t for t in _HITS.get(ip, []) if now - t < 86400]
    if len(hits) >= limit:
        raise HTTPException(429, "too many converts, wait a minute")
    if len(day) >= day_limit:
        raise HTTPException(429, "too many conversions a day from this connection, try later")
    hits.append(now)
    day.append(now)
    _HITS[ip] = day

def err_page(msg: str, code: int):
    # ponytail: the cap rejections are where the paid tier gets pitched, so keep the checkout links
    return HTMLResponse(f"<h1>{code}</h1><p>{html.escape(msg)}</p>"
        "<p>Too big for the free converter? <b>One book:</b> pay once, then come back and it converts "
        "on the spot: <a href='/go/short?why=errpage'>up to 400 pages - $3</a> or "
        "<a href='/go/onebook?why=errpage'>up to 2,000 pages - $5</a>. "
        "<b>A whole shelf:</b> <b>Shelf</b> is $10/month, no monthly limit, any number of books "
        "up to 2,000 pages each: <a href='/go/shelf?why=errpage'>subscribe</a>, or "
        "<a href='/go/batch?why=errpage'>$10 once for 30 days</a>. "
        "Not happy with the result? Full refund within 30 days.</p>"
        "<p><a href='/'>back</a></p>", status_code=code)

def calibre_convert(raw: bytes) -> bytes | None:
    # ponytail: shell to gold-standard engine when ours gives up, None if binary missing/fails
    if not shutil.which("ebook-convert"):
        return None
    try:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.pdf"
            out = Path(td) / "out.epub"
            src.write_bytes(raw)
            subprocess.run(["ebook-convert", str(src), str(out), "--enable-heuristics"],
                timeout=90, check=True, capture_output=True)
            return out.read_bytes() if out.exists() else None
    except Exception:
        return None

def _ocr_page(page):
    """Render one page and return (text, ink coverage) from Tesseract's TSV output."""
    try:
        pix = page.get_pixmap(dpi=_ocr_dpi(page))
    except Exception:
        return "", 0.0
    return _tess(pix.tobytes("png"), pix.width, pix.height)


# Tesseract script name (OSD) -> traineddata to OCR with, and the EPUB language code for it.
# ponytail: Telugu added 11-10 (reddit user, two Telugu novels came out as Latin junk), Hindi
# with it. Add a script here plus its tesseract-ocr-<lang> package in the Dockerfile when asked.
# Latin is split by latin_lang() into the languages the site has pages in (en, pt, es).
# ponytail: Tamil added 12-21 (r/xteinkHax 1ypv5uz: a Tamil PDF came out as "?" on an Xteink).
OCR_SCRIPTS = {"Telugu": ("tel", "te"), "Devanagari": ("hin", "hi"), "Tamil": ("tam", "ta"), "Arabic": ("ara", "ar")}
# ponytail (12-14, r/Onyx_Boox u/Needo76, a 641-page Arabic history scan): Arabic reads right to left.
# Tesseract's ara model keeps the line order but misreads commas as "»" and the digits; Google Drive
# read the same page with the right commas, digits and vowel marks, so every Arabic page goes to Drive
# (free) and Tesseract's reading stays only where Drive fails. The EPUB is marked rtl.
RTL_LANGS = {"ar"}
RTL_TESS = {"ara"}
LATIN_LANGS = {"en": "eng", "pt": "por", "es": "spa"}
# words only one of the three languages uses, accents stripped (English OCR drops them)
_STOP = {
    "en": set("the and of to was he that it with his is for you i".split()),
    "pt": set("nao com do da dos das ele ela voce em na um ao muito isso ja entao".split()),
    "es": set("el los las y del con pero muy es su lo ella esta eso ya entonces".split()),
}


def latin_lang(text: str) -> str:
    """"en", "pt" or "es" for Latin-script text, by words only that language uses; English if unsure."""
    plain = unicodedata.normalize("NFKD", text.lower())
    words = re.findall(r"[a-z]+", "".join(c for c in plain if not unicodedata.combining(c)))
    score = {k: sum(w in v for w in words) for k, v in _STOP.items()}
    best = max(score, key=score.get)
    rest = max(v for k, v in score.items() if k != best)
    return best if score[best] >= 5 and score[best] >= 1.5 * rest else "en"


def text_lang(text: str) -> str:
    """EPUB language of a text layer: the Indian script if most letters are one, else latin_lang."""
    counts = Counter("te" if "\u0c00" <= c <= "\u0c7f" else "hi" if "\u0900" <= c <= "\u097f"
                     else "ta" if "\u0b80" <= c <= "\u0bff"
                     else "ar" if "\u0600" <= c <= "\u06ff" or "\ufb50" <= c <= "\ufeff" else "latin"
                     for c in text if c.isalpha())
    top = counts.most_common(1)
    return top[0][0] if top and top[0][0] != "latin" and top[0][1] > 0.5 * sum(counts.values()) \
        else latin_lang(text)
_TESS_LANGS: set | None = None


def _tess_langs() -> set:
    global _TESS_LANGS
    if _TESS_LANGS is None:
        try:
            r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, timeout=20)
            _TESS_LANGS = set(r.stdout.decode().split()[1:]) if r.returncode == 0 else set()
        except Exception:
            _TESS_LANGS = set()
    return _TESS_LANGS


def ocr_lang(doc) -> tuple[str, str]:
    """(tesseract lang, epub lang) for this book: read one page with English and with each
    Indian-script model, keep the one Tesseract is most sure of.

    ponytail: every scan was read with "-l eng" until 11-10, so a Telugu book came out as
    "SAOES aP HISPen Brow...". Script detection (OSD) then called a Telugu scan Bengali,
    Devanagari or nothing (11-10 library sample); mean word confidence was 90 for tel vs 27 for eng."""
    if not len(doc) or not shutil.which("tesseract"):
        return "eng", "en"
    # ponytail: up to 3 pages that have words; one sample page in a magazine was a picture,
    # both models scored 0 and the Telugu magazine was read as English (Cinema Rangam, 11-10)
    n = len(doc)
    score, eng_text, used = Counter(), "", 0
    models = ["eng"] + [t for t, _ in OCR_SCRIPTS.values() if t in _tess_langs()]
    for i in sorted({n // 2, n // 3, (2 * n) // 3, n // 4, (3 * n) // 4, n // 5}, key=lambda k: abs(k - n // 2)):
        if used >= 3:
            break
        try:
            png = doc[i].get_pixmap(dpi=_ocr_dpi(doc[i])).tobytes("png")
        except Exception:
            continue
        runs = {m: _tess(png, 1, 1, m, conf=True) for m in models}
        if max(len(r[0].split()) for r in runs.values()) < 20:
            continue  # a picture or a blank page
        used += 1
        eng_text += runs["eng"][0] + "\n"
        for m, r in runs.items():
            score[m] += r[2]
    if not used:
        return "eng", "en"
    best, best_conf = "eng", score["eng"]
    for m in models[1:]:
        if score[m] > best_conf + 10 * used:
            best, best_conf = m, score[m]
    if best != "eng":
        return best, next(code for t, code in OCR_SCRIPTS.values() if t == best)
    # Latin: pick en/pt/es by its words. ponytail: English OCR on Portuguese drops every ã and ç
    code = latin_lang(eng_text)
    tess = LATIN_LANGS[code]
    return (tess, code) if tess in _tess_langs() else ("eng", "en")


def _tess(png: bytes, page_w: int, page_h: int, lang: str = "eng", conf: bool = False):
    """Tesseract on one rendered page. Thread-safe: no pymupdf objects in here.
    Returns (text, ink coverage); with conf=True (text, coverage, mean word confidence,
    picture boxes), the boxes as page fractions (x0, y0, x1, y1)."""
    fail = ("", 0.0, 0.0, []) if conf else ("", 0.0)
    # ponytail: one OpenMP thread per tesseract; pages already run OCR_THREADS at a time, and the
    # oversubscribed box hit the 60s timeout and dropped whole pages without a word (11-11, 38 Kathalu
    # lost 15k of 50k words). A timeout now gets one long retry instead of an empty page.
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    r = None
    for limit in (90, 300):
        try:
            r = subprocess.run(["tesseract", "stdin", "stdout", "-l", lang, "tsv"],
                input=png, capture_output=True, timeout=limit, env=env)
            break
        except subprocess.TimeoutExpired:
            print(f"ocr: tesseract timeout {limit}s ({lang})", flush=True)
        except Exception:
            return fail
    if r is None:
        return fail
    if r.returncode != 0:
        return fail
    lines = {}
    ink = 0
    confs = []
    blocks, worded, wboxes = {}, set(), []
    seen = []  # the words where they stand, for pagelook
    # ponytail: QUOTE_NONE. A word starting with " opened a csv quoted field and swallowed the next
    # rows, so "5 1 2 1 5 4 402 452 90 61 95.07" leaked into the book (Telugu novel, reddit 11-10)
    for row in csv.reader(r.stdout.decode("utf-8", "replace").splitlines(), delimiter="\t",
                          quoting=csv.QUOTE_NONE):
        if len(row) >= 10 and row[0] == "2":
            try:
                blocks[row[2]] = tuple(int(x) for x in row[6:10])
            except ValueError:
                pass
        if len(row) < 12 or row[0] != "5" or not row[11].strip():
            continue
        worded.add(row[2])
        try:
            left, top, width, height = int(row[6]), int(row[7]), int(row[8]), int(row[9])
        except ValueError:
            continue
        lines.setdefault((row[2], row[3], row[4]), []).append((left, row[11].strip()))
        wboxes.append((left, top, left + width, top + height))
        ink += width * height
        try:
            seen.append(((int(row[2]), int(row[3]), int(row[4])), left, top, width, height, float(row[10]), row[11].strip()))
            confs.append(float(row[10]))
        except ValueError:
            pass
    # ponytail: group printed lines into tesseract's paragraphs (block, par). Keyed by line, every
    # printed line became its own <p> from 10-23 to 11-05: the "one line per printed line" we sell against.
    paras = {}
    rtl = lang.split("+")[0] in RTL_TESS  # an Arabic line's first word is its rightmost one
    for k, v in sorted(lines.items(), key=lambda kv: tuple(int(x) for x in kv[0])):
        paras.setdefault(k[:2], []).append(" ".join(t for _, t in sorted(v, reverse=rtl)))
    cov = ink / (page_w * page_h) if page_w and page_h else 0.0
    text = "\n\n".join("\n".join(p) for p in paras.values())
    if conf:
        # ponytail: Tesseract's layout pass marks illustrations as blocks with no words in them.
        # Magazine pictures (Chandamama, 11-10) were dropped; these boxes get cropped as figures
        pics = []
        if page_w > 1 and page_h > 1:
            for b, (x, y, w, h) in blocks.items():
                if b not in worded and w * h >= 0.04 * page_w * page_h and w >= 0.15 * page_w and h >= 0.08 * page_h \
                        and not _covers_text(x, y, x + w, y + h, wboxes):
                    pics.append((x / page_w, y / page_h, (x + w) / page_w, (y + h) / page_h))
        _TESS_ROWS.__dict__.setdefault("reads", {})[text] = seen
        return text, cov, (sum(confs) / len(confs) if confs else 0.0), pics
    return text, cov


_TESS_ROWS = threading.local()


def _tess_strip(img, lang: str, psm: int = 7) -> list:
    """The words of a cut-out piece of a page, as rows for pagelook."""
    from PIL import ImageOps
    pad, buf = 20, BytesIO()
    ImageOps.expand(img, pad, 235).save(buf, "PNG")
    try:
        out = subprocess.run(["tesseract", "stdin", "stdout", "-l", lang, "--psm", str(psm), "tsv"], input=buf.getvalue(),
                             capture_output=True, timeout=60, env={**os.environ, "OMP_THREAD_LIMIT": "1"}).stdout
    except Exception:
        return []
    rows = [r for r in csv.reader(out.decode("utf-8", "replace").splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
            if len(r) >= 12 and r[0] == "5" and r[11].strip()]
    return [((int(r[2]), int(r[3]), int(r[4])), int(r[6]) - pad, int(r[7]) - pad, int(r[8]), int(r[9]), float(r[10]),
             r[11].strip()) for r in rows]


def _read_strip(img, lang: str) -> list:
    """A missed line's words; when unsure, read again at twice the size, and two reads alike are sure."""
    rows = _tess_strip(img, lang, 6)
    n = sum(len(r[6]) for r in rows)
    if not 4 <= n <= 90 or sum(r[5] * len(r[6]) for r in rows) >= pagelook.SURE * n:
        return rows
    two = [(k, x // 2, y // 2, w // 2, h // 2, c, t)
           for k, x, y, w, h, c, t in _tess_strip(img.resize((img.width * 2, img.height * 2)), lang, 6)]
    return pagelook.agree(rows, two)


CAP_MARK = "\ue017"  # a drop cap kept as a picture stands here, before the rest of its word


def _read_cap(m: dict, cap: tuple, flat, lang: str) -> None:
    """In place: the first word of a paragraph that opens on a decorated letter ("O" + "n", read as "\u00a9.").

    ponytail (Silver): 9 of 15 chapters opened on a wrong word ("Dau stood over", "Me uncains with snow"). The rest
    of the word is read without the letter. If the first read agrees with it ("Baby" / "aby") its letter is right;
    if not, the letter is not guessed: it stays as the printed picture, the rest as text."""
    (x0, y0, x1, y1), end, right, nxt, word, size = cap
    top = int(y1 - 1.35 * size)
    rest = _tess_strip(flat.crop((end, top, int(right) + 6, int(y1 + .3 * size))), lang)
    if len(rest) < 2 or rest[0][5] < 60 or not rest[0][6][:1].islower():
        return
    follow = [pagelook._core(t) for t in nxt]
    if pagelook._core(rest[1][6]) not in follow:
        return
    drop = follow.index(pagelook._core(rest[1][6]))  # pieces of the first word read as words of their own
    tail = rest[0][6]
    if word[1:] == tail and word[:1].isalpha():
        return
    buf = BytesIO()
    flat.crop((max(0, x0 - 2), max(0, y0 - 2), end, y1 + 2)).save(buf, "PNG")
    m["cap"] = buf.getvalue()
    for ln in m["lines"]:
        w = ln["words"][0]
        if w[:4] == (x0, y0, x1, y1):
            ln["words"][:1 + drop] = [(*w[:4], 90.0, CAP_MARK + tail, None)]


def _tess_look(png: bytes, page_w: int, page_h: int, lang: str = "eng"):
    """_tess_mixed plus how the page looks (pagelook.measure) as a fifth value, None when it can't be told.

    ponytail (anotherlevl 12-23, Silver, a 402-page photo scan): the spine's shadow made Tesseract drop words
    without a sign: 54 of the 65 on p. 80, every line of seven epigraph pages. When a page has ink that no line
    accounts for, it is read once more with the shadow taken out, and the read with more sure words stays."""
    from PIL import Image
    _TESS_ROWS.reads = {}
    r = _tess_mixed(png, page_w, page_h, lang)
    try:
        rows = _TESS_ROWS.reads.get(r[0])
        if rows is None:
            return (*r, None)  # the halves of a spread
        if lang.startswith("eng"):
            rows = pagelook.bars(rows)
        img = Image.open(BytesIO(png)).convert("L")
        m = pagelook.measure(rows, img)
        if pagelook.unread(m):
            flat, buf = pagelook.flatten(img), BytesIO()
            flat.save(buf, "PNG")
            t2, cov2, c2, pics2 = _tess(buf.getvalue(), page_w, page_h, lang, conf=True)
            rows2 = _TESS_ROWS.reads.get(t2, [])
            rows2 = pagelook.bars(rows2) if lang.startswith("eng") else rows2
            if pagelook.sure_words(rows2) > 1.02 * pagelook.sure_words(rows) + 1:
                r, m, rows = (t2, cov2, pics2, c2), pagelook.measure(rows2, img), rows2
            old = rows
            for box in pagelook.missed(m):  # a line passed over (Silver p. 334, 360), read on its own
                more = max(6, (box[3] - box[1]) // 3)
                strip = _read_strip(pagelook.strip_image(m, flat, box, more), lang)
                rows = pagelook.add_strip(m, rows, [(*r[:2], r[2] - more, *r[3:]) for r in strip], box)
            if rows is not old:
                m = pagelook.measure(rows, img)
        if not pagelook.sure_words(rows):
            r = (r[0], r[1], [], r[3])  # a blank leaf: Tesseract took its shaded paper for a picture
            if sum(b[4] for b in m["blobs"]) < 400 and len(r[0]) < 12:
                r, m["lines"] = ("", r[1], [], 100.0), []  # one grain of dust read as a word: still blank
        r = (r[0], r[1], [pagelook.trim(m, q) for q in r[2] if not pagelook.bare(m, q)], r[3])
        m["pics"] = r[2]
        cap = pagelook.tall_cap(m, img)
        if cap:
            _read_cap(m, cap, pagelook.flatten(img), lang)
        return (*r, m)
    except Exception as e:  # the plain read is still a page
        print(f"look: {type(e).__name__}: {str(e)[:120]}", flush=True)
        return (*r, None)

def _covers_text(x0, y0, x1, y1, wboxes) -> bool:
    """A word-free block that still has read words inside it is text, not a picture: the spine
    shadow of a book scanned open, two pages a shot, made Tesseract call the column next to it a
    picture, and the novel got 60 crops of its own text (Rudranetra, 38 Kathalu, 11-11)."""
    inside = ink = 0
    for a, b, c, d in wboxes:
        if a >= x0 - 2 and b >= y0 - 2 and c <= x1 + 2 and d <= y1 + 2:
            inside += 1
            ink += (c - a) * (d - b)
    return inside >= 8 or ink >= 0.05 * (x1 - x0) * (y1 - y0)


def _blurred(png: bytes):
    try:
        from PIL import Image, ImageFilter
        im = Image.open(BytesIO(png)).filter(ImageFilter.GaussianBlur(1.2))
        out = BytesIO()
        im.save(out, "PNG")
        return out.getvalue()
    except Exception:
        return None


def _english_paras(native: str, mixed: str) -> str:
    """Swap in the lang+eng reading of only the paragraphs that it reads as English.

    ponytail: a Telugu novel quoting a letter in English (AgniPravesam p.32, ysvsr 11-18) came out
    "0% (౧౭ ౧౭౫౧, 2౧ 260౮2006"; English read the whole page worse, so nothing was swapped. Same
    layout pass, so the paragraphs line up; if they don't, keep the native text."""
    a, b = native.split("\n\n"), mixed.split("\n\n")
    if len(a) != len(b):
        return native
    out = []
    for x, y in zip(a, b):
        letters = [ch for ch in y if ch.isalpha()]
        toks = re.findall(r"[a-z]+", y.lower())
        junk = len(re.findall("[०-९౦-౯௦-௯0-9]", x)) >= 3
        eng = (len(toks) >= 5 and sum(ch.isascii() for ch in letters) >= 0.8 * len(letters)
               and sum(t in _ANY_STOP for t in toks) >= 0.1 * len(toks))
        out.append(y if junk and eng else x)
    return "\n\n".join(out)


_TA_3 = re.compile("(?<=[\u0b82-\u0bd7])\u0be9|\u0be9(?=[\u0b82-\u0bd7])")
_TA_NGA = re.compile("\u0b99(?=[\u0bbe-\u0bcc])")


def _fix_tamil(text: str) -> str:
    """Tesseract's Tamil model slips, fixed by letter shape (no word list).

    ponytail (12-21, Project Madurai pm0300, 62-p TSCII book): every pulli came with an invisible
    U+200C (6,129 in one book; some readers draw it as a box); ந read as the digit ௩ inside words
    ("௩ல்கல்", 46x; books print 0-9, and a digit never touches letters); ந read as ங before a vowel
    sign ("ஙிழல்", 27x; ங only stands before க or with a pulli)."""
    return _TA_NGA.sub("\u0ba8", _TA_3.sub("\u0ba8", text.replace("\u200c", "")))


def _halves(png: bytes):
    """Left and right halves of a page image, as PNGs; None on any failure."""
    try:
        from PIL import Image
        im = Image.open(BytesIO(png))
        w, h = im.size
        out = []
        for box in ((0, 0, w // 2, h), (w // 2, 0, w, h)):
            b = BytesIO()
            im.crop(box).save(b, "PNG")
            out.append(b.getvalue())
        return out
    except Exception:
        return None


def _ocr_dpi(page):
    """OCR_DPI, lowered for pages printed huge: a 300dpi scan saved at 72dpi is a 33-inch page,
    and 200dpi of that is a 6700px image where Tesseract finds a sixth of the words (11-11)."""
    side = max(page.rect.width, page.rect.height) or 842
    return max(36, min(OCR_DPI, int(OCR_MAX_PX * 72 / side)))


_VATTU = re.compile(r"[(|]((?:[\u0c15-\u0c39]\u0c4d)*[\u0c15-\u0c39])")


def _fix_vattu(text: str) -> str:
    """Old Telugu typefaces print the ra-vattu (్ర) as a hook before the letter and Tesseract reads
    it as "(" or "|": "(పాణి" for ప్రాణి, "(ప్రజలు", "విశ్వామి(త్రుడు". 4,102 in one Ramayana (11-11).
    A bracket with a ")" close by is a real one and stays."""
    toks = text.split(" ")
    for k, t in enumerate(toks):
        if ("(" in t or "|" in t) and not any(")" in x for x in toks[k:k + 5]):
            toks[k] = _VATTU.sub(lambda m: m.group(1) if "\u0c4d\u0c30" in m.group(1) or
                                 t[m.end():m.end() + 2] == "\u0c4d\u0c30" else m.group(1) + "\u0c4d\u0c30", t)
    return " ".join(toks)


def _tess_mixed(png: bytes, page_w: int, page_h: int, lang: str = "eng"):
    """_tess, and for an Indian-language book a second pass with English on pages where the
    first came out as native digits: a cover or blurb page printed in English read with the
    Telugu model alone gives "111౮1 & 4018010" (11-10). Only those pages pay for the second pass;
    tel+eng on every page garbled some Telugu words."""
    text, cov, c, pics = _tess(png, page_w, page_h, lang, conf=True)
    if page_w > 1.1 * page_h and (not text.strip() or c < 70):
        # ponytail: a book scanned open, two pages a shot. Tesseract's layout pass said "Empty page!!"
        # on whole spreads and they were dropped (AgniPravesam: 4 of 133, ysvsr 11-18); each half reads
        halves = _halves(png)
        if halves:
            rs = [_tess_mixed(h, page_w // 2, page_h, lang) for h in halves]
            n = [len(r[0].split()) for r in rs]
            hc = sum(r[3] * k for r, k in zip(rs, n)) / sum(n) if sum(n) else 0.0
            if sum(n) and (not text.strip() or hc > c):
                hp = [(x0 / 2 + s, y0, x1 / 2 + s, y1) for r, s in zip(rs, (0.0, 0.5)) for x0, y0, x1, y1 in r[2]]
                return "\n\n".join(r[0] for r in rs if r[0].strip()), (rs[0][1] + rs[1][1]) / 2, hp, hc
    if any((x1 - x0) * (y1 - y0) >= 0.4 for x0, y0, x1, y1 in pics):
        # ponytail: paper texture and halftone on a tinted magazine page made Tesseract read three
        # text columns as one picture (Vijayachitra 1986: 64 words of 600, 11-11); a light blur gives 501
        soft = _blurred(png)
        if soft:
            t2, cov2, c2, pics2 = _tess(soft, page_w, page_h, lang, conf=True)
            if len(t2.split()) > len(text.split()):
                text, cov, c, pics = t2, cov2, c2, pics2
                png = soft
    if "eng" not in lang and len(re.findall("[\u0966-\u096f\u0c66-\u0c6f\u0be6-\u0bef]", text)) >= 3:
        # ponytail: only when English reads the page better. An old magazine typeface also makes
        # native-digit junk, and there lang+eng sprinkled "SHY", "OSH" through the Telugu (11-10)
        if _tess(png, page_w, page_h, "eng", conf=True)[2] > c:
            text, cov = _tess(png, page_w, page_h, lang + "+eng")
        else:
            text = _english_paras(text, _tess(png, page_w, page_h, lang + "+eng")[0])
    if "tel" in lang:
        text = "\n".join(_fix_vattu(l) for l in text.split("\n"))
    if "tam" in lang:
        text = _fix_tamil(text)
    return text, cov, pics, c


def _done(w):
    return w if isinstance(w, tuple) else (w.result() if w else ("", 0.0, [], 0.0))


def _clean_layer(page):
    """(text, 1.0) when a page in an OCR'd book is real text, not a picture, with a clean
    layer: a Telugu novel in an old font (11-10) still has its copyright page in plain English,
    which the Telugu model turned into "111౮1 & 4018010". None means OCR the page."""
    try:
        text = page.get_text().strip()
        if len(text) < 40 or _junk_share(text) >= 0.1:
            return None
        # ponytail: Latin-script pages only (the English copyright page). A Unicode Telugu layer
        # can be broken (vowel signs out of order), which is why the book is being OCR'd (11-10)
        letters = [c for c in text if c.isalpha()]
        if not letters or sum(c.isascii() for c in letters) < 0.9 * len(letters) or _mixed_share(text) > 0.15:
            return None
        toks = re.findall(r"[a-z]{2,}", text.lower())
        if len(toks) >= 30 and sum(t in _ANY_STOP for t in toks) < 0.03 * len(toks):
            return None  # Latin letters but no language: font codes
        area = abs(page.rect) or 1
        if sum(abs(pymupdf.Rect(im["bbox"]) & page.rect) for im in page.get_image_info()) / area > 0.5:
            return None
        if any(LEGACY_FONTS.search(f[3]) for f in page.get_fonts()):
            return None
        blocks = [b[4].strip() for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
        return "\n\n".join(blocks), 1.0
    except Exception:
        return None


def _apply_look(out: list, look: dict) -> None:
    """In place: each measured page of ocr_doc's results gets its set-off lines, pictures and gaps (pagelook.finish)."""
    measured = {i: r[4] for i, r in enumerate(out) if len(r) > 4 and r[4]}
    try:
        look.update(pagelook.finish(measured))
    except Exception as e:
        print(f"look: {type(e).__name__}: {str(e)[:120]}", flush=True)
        look.clear()
    for i, k in look.items():
        r = out[i]
        k["marked"] = len(k["figs"])
        out[i] = (k["text"], r[1], k["figs"] + ([] if k["whole"] else list(r[2])), k["conf"])
    if look:
        toc, own = pagelook.contents(measured, [r[0] for r in out])
        for i in own & look.keys():
            look[i]["contents"] = True
        for i, t in toc.items():
            if i in look:
                look[i]["chapter"] = t


def ocr_doc(doc, layout: bool = False, lang: str | None = None, pics: dict | None = None,
            confs: dict | None = None, look: dict | None = None) -> list | None:
    """look: filled with {page: how it looks} (pagelook.finish) for books in Latin letters; those pages' text then
    carries picture marks, and set-off lines stand as paragraphs of their own."""
    # ponytail: 200dpi render + tesseract CLI, same subprocess pattern as calibre; swap engine if quality complaints
    if not shutil.which("tesseract"):
        return None
    lang = lang or ocr_lang(doc)[0]
    # ponytail: pymupdf is not thread-safe, so pages render one by one here and only tesseract runs
    # in parallel. a small window keeps at most a few rendered pages in memory at once
    out, window = [], []
    read = _tess_look if look is not None and lang in LATIN_LANGS.values() else _tess_mixed
    with ThreadPoolExecutor(OCR_THREADS) as ex:
        for page in doc:
            layer = _clean_layer(page)
            if layer:
                window.append(layer)
                continue
            try:
                pix = page.get_pixmap(dpi=_ocr_dpi(page))
                window.append(ex.submit(read, pix.tobytes("png"), pix.width, pix.height, lang))
            except Exception:
                window.append(None)
            if len(window) >= OCR_THREADS * 2:
                out.extend(_done(w) for w in window)
                window = []
                _job_part(len(out) / len(doc), 1, 65)
        out.extend(_done(w) for w in window)
    if look is not None:
        _apply_look(out, look)
    if pics is not None:  # {page index: [picture boxes as page fractions]}
        pics.update({i: r[2] for i, r in enumerate(out) if len(r) > 2 and r[2]})
    if confs is not None:  # {page index: mean word confidence}; a clean text layer counts as 100
        confs.update({i: (r[3] if len(r) > 3 else 100.0) for i, r in enumerate(out)})
    out = [(r[0], r[1]) for r in out]
    return out if layout else [t for t, _ in out]

def _fig_bytes(pm) -> bytes:
    """A figure as JPEG or PNG, whichever is clearly smaller.

    ponytail: photos come out ~7x smaller as JPEG (a 113MB photo book made a 486MB epub as PNG);
    maps and line art stay PNG, where it is smaller and the labels stay sharp. No classifier.
    """
    if pm.width < 1 or pm.height < 1:
        # a crop box past the page edge renders 0 px wide; PNG can't encode that and the whole
        # book died with a 500 (12-15, r/ebooks). One white pixel instead.
        pm = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1, 1), 0)
        pm.clear_with(255)
    try:
        if pm.alpha:
            pm = pymupdf.Pixmap(pm, 0)
        side = max(pm.width, pm.height)
        if side > FIG_MAX_PX:
            k = FIG_MAX_PX / side
            pm = pymupdf.Pixmap(pm, int(pm.width * k), int(pm.height * k), None)
        png = pm.tobytes("png")
        if pm.n not in (1, 3):
            return png
        jpg = pm.tobytes("jpg", jpg_quality=82)
        return jpg if len(jpg) < len(png) * 0.7 else png
    except Exception:
        return pm.tobytes("png")


def _inked(pm) -> bool:
    """A crop with something on it, not a blank margin or a faint stain."""
    try:
        g = pymupdf.Pixmap(pymupdf.csGRAY, pm) if pm.n > 1 else pm
        s = g.samples
        return sum(1 for b in s[::7] if b < 200) > 0.08 * (len(s) / 7)
    except Exception:
        return False


def _scan_figures(doc, pages, pics: dict | None = None, look: dict | None = None):
    """Pictures from scan pages: low-ink pages (maps, plates, tables) whole, so OCR does not turn
    them into prose, and illustration boxes Tesseract found on text pages, cropped (magazines).
    Values are bytes for one picture or a list for several."""
    figs = {}
    for i, boxes in (pics or {}).items():
        if i >= len(doc):
            continue
        r, crops = doc[i].rect, []
        marked = (look or {}).get(i, {}).get("marked", 0)  # these have a mark in the text: none may drop out
        for n, (x0, y0, x1, y1) in enumerate(boxes):
            if (x1 - x0) * (y1 - y0) >= 0.85:  # the whole page is a picture
                crops = [doc[i].get_pixmap(dpi=SCAN_FIG_DPI)]
                break
            clip = pymupdf.Rect(r.x0 + x0 * r.width, r.y0 + y0 * r.height, r.x0 + x1 * r.width, r.y0 + y1 * r.height)
            pm = doc[i].get_pixmap(dpi=SCAN_FIG_DPI, clip=clip)
            if n < marked or _inked(pm):
                crops.append(pm)
            elif i in (look or {}):
                crops.append(None)  # its place is kept: the marks in the text count on it
        if any(crops):
            figs[i] = [pm and _fig_bytes(pm) for pm in crops]
    for i, (text, cov) in enumerate(pages):
        if i in figs or look and i in look and look[i]["conf"] >= pagelook.SURE:
            continue  # (Silver) a dedication, an epigraph, a chapter's last lines: read well, so text
        clean = re.sub(r"\s+", " ", text).strip()
        if len(clean) < 3 or cov >= 0.12:
            continue
        if re.match(r"^(chapter|part|prologue|epilogue|book)\b", clean, re.I):
            continue  # keep sparse chapter openers as text so the TOC still gets them
        # A map can OCR into one huge garbage line; very low ink still means picture.
        if len(clean) >= 1800 and cov >= 0.03:
            continue
        if _wordy(text) and len(clean.split()) >= 30:
            continue  # ponytail: a short chapter-end or poem page is text; whole-page copies filled
            # Telugu memoirs with pictures of their own pages (Brahmanandam 87 of 195, 11-11)
        figs[i] = _fig_bytes(doc[i].get_pixmap(dpi=SCAN_FIG_DPI))
    return figs

def _region_spread(page, rect) -> float:
    """Grey-level spread of a page region at 50 dpi (paper alone is low, a photo high)."""
    from PIL import Image, ImageStat
    try:
        pm = page.get_pixmap(dpi=50, clip=rect)
        return ImageStat.Stat(Image.frombytes("RGB", (pm.width, pm.height), pm.samples).convert("L")).stddev[0]
    except Exception:
        return 99.0


def _flat_region(page, rect, sd: float | None = None) -> bool:
    """A 'picture' that is only paper: a stain, yellowed shading or a scrap of print by the edge.

    ponytail: old library scans tint the paper unevenly, so _scan_photos found 462 pictures in a
    1,182-page anthology with none (Century of Creepy Stories, 12-05: empty brown boxes and cut
    "in the room" scraps in the text). Real photos and framed boxes (Ageless Spine, 191) have a
    grey-level spread of 16.8+; these 1.8-17.7, the high ones all at the page edge."""
    sd = _region_spread(page, rect) if sd is None else sd
    r = page.rect
    edge = rect.x0 < r.x0 + r.width * 0.02 or rect.x1 > r.x1 - r.width * 0.02 \
        or rect.y0 < r.y0 + r.height * 0.02 or rect.y1 > r.y1 - r.height * 0.02
    return sd < 16 or edge and sd < 18


FIG_MARK = re.compile(r"⟦fig (\d+)⟧")  # a picture's place in a page's text, for ocr_chapters


def _layer_lines(page) -> list[dict]:
    out = {}
    for w in page.get_text("words"):
        out.setdefault((w[5], w[6]), []).append(w)
    return sorted(({"x0": min(w[0] for w in ws), "y0": min(w[1] for w in ws), "x1": max(w[2] for w in ws),
                    "y1": max(w[3] for w in ws), "words": ws} for ws in out.values()), key=lambda l: (l["y0"], l["x0"]))


# ponytail (12-13): a JPEG 2000 scan page takes 0.3 s to render at 100 dpi (758 pages: ~10 min on the server),
# so the layer scan keeps a grey copy of the page it already rendered for Drive. At 50 dpi half the bars vanish
EXHIBIT_DPI = 100


def _exhibit_thumb(jpg: bytes, page) -> bytes:
    """The page picture read for Drive, as a small grey JPEG at EXHIBIT_DPI for _exhibit_boxes."""
    from PIL import Image
    im = Image.open(BytesIO(jpg)).convert("L")
    im = im.resize((max(1, round(page.rect.width * EXHIBIT_DPI / 72)), max(1, round(page.rect.height * EXHIBIT_DPI / 72))),
                   Image.Resampling.LANCZOS)
    # shrinking greys a hairline fraction bar ("Cash Turnover = 365 / ...", 3 of 147 formulas lost): a shade darker
    # keeps them all and found 3 more (K L book, pages 250-450, 0-60, 600-700)
    im = im.point(lambda v: int(v * 0.9))
    buf = BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _opener_lines(inside: list) -> bool:
    """A chapter's number and title set between two rules: "Chapter 2" / "James (32 Years): The Nightmare Back".

    ponytail (Nardeen 12-22, Somatics): each of its 14 chapters opened on a picture of its own title."""
    rows = [" ".join(w[4] for w in l["words"]) for l in inside]
    return 1 < len(rows) <= 5 and bool(re.fullmatch(r"(chapter|part|lesson)\s*[\divxl]{1,5}\W*", rows[0].strip(), re.I))


def _text_column(inside: list, lh: float) -> bool:
    """One narrow column of running text fills the box: exercise steps beside their photos, no table.

    ponytail (Nardeen 12-22, Somatics): each exercise is ruled off from the next, photos on the left and the
    steps on the right. The rules and the photos' sides made "tables" of them: ~4,000 words of instructions
    went into 60 pictures cut mid-sentence. A table has a second column of cells beside the first; a formula
    has an equals sign."""
    if any("=" in w[4] for l in inside for w in l["words"]):
        return False
    total = sum(len(l["words"]) for l in inside)
    runs = []
    for l in inside:  # by y0; a line of the run starts where the one above it does
        for run in runs:
            p = run[-1]
            if abs(p["x0"] - l["x0"]) <= lh * 0.8 and -lh * 0.5 <= l["y0"] - p["y1"] <= lh * 2.5:
                run.append(l)
                break
        else:
            runs.append([l])
    col = [l for run in runs if len(run) >= 2 and sum(len(l["words"]) for l in run) >= 2.5 * len(run) for l in run]
    if not col:
        return False
    # words of the column, not figures; and nothing but a step's letter ("A.") beside it on the same height
    ws = [w[4].strip(".,;:()'\"\u2018\u2019\u201c\u201d\u2014-") for l in col for w in l["words"]]
    if sum(w.replace("-", "").replace("\u2014", "").isalpha() for w in ws) < 0.85 * len(ws) or len(ws) < 0.6 * total:
        return False
    x0, x1 = min(l["x0"] for l in col), max(l["x1"] for l in col)
    if any(a["x0"] > b["x1"] or b["x0"] > a["x1"] for a in col for b in col if abs(a["y0"] - b["y0"]) < lh * 0.5):
        return False  # two columns of text side by side: cells
    beside = [l for l in inside if (l["x1"] < x0 + lh or l["x0"] > x1 - lh) and sum(len(w[4]) for w in l["words"]) > 3]
    return len(beside) <= 1


def _exhibit_boxes(page, img: bytes | None = None) -> list:
    """Formulas, tables, charts and diagrams on a scan page with an OCR layer, as page rects.

    ponytail (K L 12-12, Essentials of Treasury Management, 758-page layer scan): OCR turns a fraction
    "Total Current Assets / Total Current Liabilities = $8,000 / $3,400 = 2.35" into loose lines and a
    bank diagram into "BAM / BAM / APPLICATION"; the reader asked to have them "moved from the pdf".
    What they share is ink that letters never make: an unbroken dark run (a fraction bar, a table rule,
    a box's frame or side). The box takes in the short lines next to those runs and stops at prose.
    On that book: 154 boxes on 130 pages, every one a formula, table, chart or diagram; 0 on prose."""
    r = page.rect
    ls = _layer_lines(page)
    wide = [l for l in ls if len(l["words"]) >= 8]
    if len(wide) < 3:
        # (K L 12-13) a "Key Equations" page is formulas only: no prose line to measure the column by, so all
        # lines away from the page's head and foot measure it
        wide = [l for l in ls if page.rect.height * 0.09 < l["y0"] and l["y1"] < page.rect.height * 0.91] \
            if sum(w[4].count("=") for l in ls for w in l["words"]) >= 2 else []  # not a cover or a title page
    if len(wide) < 3 or page.rotation:
        return []
    med = lambda v: sorted(v)[len(v) // 2]
    cx0, cx1 = med([l["x0"] for l in wide]), med([l["x1"] for l in wide])
    cw, lh = cx1 - cx0, med([l["y1"] - l["y0"] for l in wide])

    def prose(l):
        ws = l["words"]
        return l["x1"] - l["x0"] >= 0.6 * cw and len(ws) >= 7 and \
            sum(len(w[4]) >= 3 and w[4].strip(".,;:()'\"").isalpha() for w in ws) >= 0.6 * len(ws)

    def tail(l):  # a paragraph's short last line: prose right above, starts at the column's left
        return abs(l["x0"] - cx0) < 0.04 * cw and any(prose(q) and 0 <= l["y0"] - q["y1"] <= lh * 0.8 for q in ls)

    from PIL import Image
    s = EXHIBIT_DPI / 72
    if img:
        im = Image.open(BytesIO(img)).convert("L")
    else:
        pm = page.get_pixmap(dpi=EXHIBIT_DPI, colorspace=pymupdf.csGRAY, alpha=False)
        im = Image.frombytes("L", (pm.width, pm.height), pm.samples)
    W, H = im.size
    px = im.tobytes()
    # (davehasl19 12-19, Futures Unlimited) a browned paperback scan's paper is grey 140, as dark as the
    # old fixed cut (0x8c): blank paper made "rules" and the contents page, the acknowledgments and a page of
    # prose went into pictures, so the stories lost their contents entries. Ink is dark next to its own paper
    hist = im.histogram()
    paper, seen = 255, 0
    for v in range(256):
        seen += hist[v]
        if seen >= 0.75 * W * H:
            paper = v
            break
    dark = rb"[\x00-%s]{%%d,}" % re.escape(bytes([max(0x30, min(0x8c, paper - 45))]))
    segs = []  # (y0, y1, x0, x1) in points
    hrun = re.compile(dark % max(40, int(0.12 * cw * s)))
    for y in range(H):
        for m in hrun.finditer(px, y * W, (y + 1) * W):
            segs.append((y / s, (y + 1) / s, (m.start() - y * W) / s, (m.end() - y * W) / s))
    t = im.transpose(Image.Transpose.ROTATE_90)  # row k = column W-1-k, read top to bottom
    tw, tp = t.width, t.tobytes()
    vrun = re.compile(dark % max(20, int(lh * 3 * s)))
    for k in range(t.height):
        x = (W - 1 - k) / s
        # (Esteban 12-16, El mundo en el oído) the binding's shadow in the margin made vertical runs beside
        # the prose, and 17 of 41 pages of prose were boxed as 'tables' (their text went into pictures).
        # A table's or a frame's side stands in the text column, not out in the margin
        if r.width * 0.04 < x < r.width * 0.96 and cx0 - 0.04 * cw <= x <= cx1 + 0.04 * cw:
            for m in vrun.finditer(tp, k * tw, (k + 1) * tw):
                segs.append(((m.start() - k * tw) / s, (m.end() - k * tw) / s, x, x + 1 / s))
    segs = sorted(g for g in segs if r.height * 0.09 < g[0] and g[1] < r.height * 0.91)  # not the head/foot rules
    bands = []
    for g in segs:
        if bands and g[0] <= bands[-1][1] + 3:
            b = bands[-1]
            b[1], b[2], b[3] = max(b[1], g[1]), min(b[2], g[2]), max(b[3], g[3])
        else:
            bands.append(list(g))
    merged = []  # a table's rules, a box's frame, a formula's bars: no prose line between them
    for b in bands:
        if merged and not any(prose(l) and l["y0"] >= merged[-1][1] - 1 and l["y1"] <= b[0] + 1 for l in ls):
            m = merged[-1]
            m[1], m[2], m[3] = max(m[1], b[1]), min(m[2], b[2]), max(m[3], b[3])
        else:
            merged.append(b)
    out = []
    for y0, y1, x0, x1 in merged:
        rule = y1 - y0 <= 3 and x1 - x0 >= 0.85 * cw  # one thin rule the width of the column
        ry0, ry1 = y0, y1  # the runs themselves, before the box takes in the lines around them
        grew = True
        while grew:  # the formula's or table's own lines above and below the runs
            grew = False
            for l in ls:
                if prose(l) or tail(l) or l["y0"] >= y0 - 0.5 and l["y1"] <= y1 + 0.5:
                    continue
                if l["y1"] >= y0 - lh * 1.4 and l["y0"] <= y1 + lh * 1.4 \
                        and r.height * 0.07 < l["y0"] and l["y1"] < r.height * 0.945:
                    y0, y1, grew = min(y0, l["y0"]), max(y1, l["y1"]), True
        inside = [l for l in ls if l["y0"] >= y0 - 1 and l["y1"] <= y1 + 1]
        if sum(map(prose, inside)) * 3 > len(inside) or y1 - y0 < lh * 1.5:
            continue  # a rule between paragraphs, or a box around prose (reads fine as text)
        said = [l for l in inside if len("".join(w[4] for w in l["words"])) > 2]  # not a speck read as "%"
        if rule and len(said) <= 4 and not any(re.search(r"[\d=$%+/<>]", w[4]) for l in said for w in l["words"]):
            # (davehasl19 12-19, Futures Unlimited) a story's title ruled off from its byline: "THREE LINES OF /
            # OLD FRENCH / by A. MERRITT" went into a picture and the story lost its title and contents entry.
            # A fraction or a table under one rule has figures or signs; a heading has words only
            continue
        above = [l for l in inside if l["y1"] <= ry0 + 1]  # the number "2" is too short for said
        below = [l for l in said if l["y0"] >= ry1 - 1]
        if ry1 - ry0 <= lh and above and len(above) <= 6 and not any(ry0 < (l["y0"] + l["y1"]) / 2 < ry1 for l in said) \
                and all(len(" ".join(w[4] for w in l["words"])) <= 40 for l in above) \
                and not any(re.search(r"[=$%+/<>]", w[4]) for l in inside for w in l["words"]) \
                and all(len(l["words"]) >= 4 and sum(w[4].strip(".,;:()'\"\u2018\u2019\u201c\u201d\u2014-").isalpha()
                                                     for w in l["words"]) >= 0.6 * len(l["words"]) for l in below):
            # (anotherlevl 12-19, Time Tunnel, a browned 1964 paperback) each chapter opens on a big "2" over a
            # double rule half the column wide, then the chapter's first lines. The box took in the number, the
            # rules and three lines of prose: a picture mid-chapter and those lines twice. A table or a fraction
            # has figures or signs, or short cells under its rule; a chapter opener has prose there
            continue
        if _opener_lines(inside) or _text_column(inside, lh):
            continue
        if sum(not re.match(r"exhibit\b", " ".join(w[4] for w in l["words"]), re.I) for l in inside) < 2:
            continue  # an exhibit's title bar alone: its table is text, or it goes on over the page
        x0 = min([x0, cx0] + [l["x0"] for l in inside])
        x1 = max([x1, cx1] + [l["x1"] for l in inside])
        if out and y0 <= out[-1][1] + 2:
            o = out[-1]
            o[1], o[2], o[3] = max(o[1], y1), min(o[2], x0), max(o[3], x1)
        else:
            out.append([y0, y1, x0, x1])
    return [pymupdf.Rect(max(0, x0 - 6), max(0, y0 - 4), min(r.width, x1 + 6), min(r.height, y1 + 4))
            for y0, y1, x0, x1 in out]


def _tok(text: str) -> list[str]:
    return [k for t in text.split() if (k := re.sub(r"[\W_]+", "", t).lower())]


def _place_pics(doc, texts: list[str], figs: dict, pics: dict | None) -> list[str]:
    """Page texts with a ⟦fig N⟧ mark where each photo stands on the page: after the paragraph whose
    words reach as far down the page as the photo's top. Without it ocr_chapters put every photo at
    the top of its page, inside the paragraph carried over from the page before.

    ponytail (anotherlevl 12-16, Greenblatt p. 257): the free-cash-flow sum sits under "The calculation
    looks like this:"; read as a picture (_blank_pics) it landed a page up, between "depreci-" and
    "ation", and the reader saw the sum gone."""
    out = list(texts)
    for i, boxes in (pics or {}).items():
        lst = figs.get(i)
        if i >= len(out) or not isinstance(lst, list) or len(lst) != len(boxes) or FIG_MARK.search(out[i]):
            continue  # a whole-page picture, an exhibit already placed, or crops that don't match the boxes
        paras = _page_paras(out[i])
        words = [len(q.split()) for q in paras]
        total = sum(words)
        if total < 40:
            continue
        r = doc[i].rect
        ws = [w for w in doc[i].get_text("words") if w[4].strip()]
        marks = {}
        for n, (x0, y0, x1, y1) in sorted(enumerate(boxes), key=lambda e: e[1][1]):
            if (x1 - x0) * (y1 - y0) >= 0.85 or lst[n] is None:
                continue
            # how much of the page's text stands above the photo, by the old layer's word positions (a table
            # or picture takes height but no words, so its height alone would put it a paragraph early)
            box = pymupdf.Rect(r.x0 + x0 * r.width, r.y0 + y0 * r.height, r.x0 + x1 * r.width, r.y0 + y1 * r.height)
            out_ws = [w for w in ws if not box.contains((pymupdf.Rect(w[:4]).tl + pymupdf.Rect(w[:4]).br) / 2)]
            if len(out_ws) < 20:
                continue
            frac = sum((w[1] + w[3]) / 2 < box.y0 for w in out_ws) / len(out_ws)
            seen, k = 0, 0
            while k < len(paras) and (seen + words[k]) / total <= frac + 0.03:
                seen += words[k]
                k += 1
            if k == 0:
                continue  # at the page's top, where ocr_chapters puts it anyway
            marks.setdefault(k, []).append(n)
        if marks:
            out[i] = "\n\n".join(q for k, para in enumerate(paras + [""])
                                  for q in [f"⟦fig {n}⟧" for n in marks.get(k, [])] + ([para] if para else []))
    return out


def _exhibits(doc, texts: list[str], figs: dict, pics: dict | None = None, thumbs: dict | None = None) -> list[str]:
    """Page texts with each formula, table or diagram (_exhibit_boxes) as a picture in place: the
    paragraphs read from inside its box go, a ⟦fig N⟧ mark stands where the first of them was and
    figs[page] gets the crop as entry N. A box _scan_figures already cut as a photo keeps that
    picture; only the words read off it go. Pages kept whole as a picture are left alone."""
    out = list(texts)
    ckeys = _contents_keys(texts)
    for i, txt in enumerate(texts):
        if i >= len(doc) or i in figs and not _wordy(txt):
            continue
        try:
            boxes = _exhibit_boxes(doc[i], (thumbs or {}).get(i))
        except Exception:
            continue  # ponytail: a page that can't be looked at keeps its text as read
        if not boxes:
            continue
        page, r = doc[i], doc[i].rect
        photos = [pymupdf.Rect(r.x0 + a * r.width, r.y0 + b * r.height, r.x0 + c * r.width, r.y0 + d * r.height)
                  for a, b, c, d in (pics or {}).get(i, [])]
        # (Nardeen 12-22) the sides of three stacked photos made a box from the middle of one to the middle of the
        # next, the steps beside them in it: a table never cuts a photo in two
        boxes = [b for b in boxes if not any(0.05 * ph.get_area() < (b & ph).get_area() < 0.6 * ph.get_area()
                                             and (ph.y0 < b.y0 - 4 or ph.y1 > b.y1 + 4) for ph in photos)]
        # (Esteban 12-16) an engraving's dark hatching made a box that took in the prose beside it, and that
        # box replaced the engraving's own crop: paragraphs became pictures. A box around a photo is that
        # photo only if the photos fill most of it (Exhibit 15.3's halves); otherwise the photo stands alone
        boxes = [b for b in boxes if not (ins := [ph for ph in photos if (b & ph).get_area() >= 0.6 * ph.get_area()])
                 or sum((b & ph).get_area() for ph in ins) >= 0.5 * b.get_area()]
        if not boxes:
            continue
        words = page.get_text("words")
        paras = _page_paras(txt)
        owner = [None] * len(paras)
        keys = []
        for k, box in enumerate(boxes):
            keys.append(Counter(t for w in words if pymupdf.Rect(w[:4]).intersects(box)
                                and (w[1] + w[3]) / 2 >= box.y0 and (w[1] + w[3]) / 2 <= box.y1 for t in _tok(w[4])))
        for j, para in enumerate(paras):
            toks = _tok(para)
            if not toks or len(toks) > 60 or re.match(r"exhibit\b", para, re.I):
                continue  # the exhibit's title stays as its caption
            if ckeys and _squash(re.sub(r"\s+\d{1,3}$", "", para)) in ckeys:
                continue  # (marius 12-20) a chapter title over its opening photo is the chapter's, not the photo's
            best = max(range(len(boxes)), key=lambda k: sum(t in keys[k] for t in toks))
            if sum(t in keys[best] for t in toks) >= 0.8 * len(toks):
                owner[j] = best
        for k in range(len(boxes)):  # cells the old layer misread or missed ("COST OF GOODS SOLD", "95%")
            got = [j for j, o in enumerate(owner) if o == k]  # sit between the box's first and last rows
            for j in range(got[0] + 1, got[-1]) if got else ():
                if owner[j] is None and len(_tok(paras[j])) <= 12 and not re.match(r"exhibit\b", paras[j], re.I):
                    owner[j] = k
        for j in range(1, len(paras)):  # the table's last figures ("50%", "$ 180") after its last named row
            if owner[j] is None and owner[j - 1] is not None and NUM_DATA.search(paras[j]) \
                    and not any(c.isalpha() for c in paras[j]):
                owner[j] = owner[j - 1]
        if not any(o is not None for o in owner):
            continue  # Drive read nothing off them: a picture with no text to swap
        lst = figs.get(i, [])
        lst = list(lst) if isinstance(lst, list) else [lst]
        same = len(lst) == len(photos)  # _scan_figures kept every photo box, in order
        mark = {}
        for k, box in enumerate(boxes):
            if k not in owner:
                continue
            ph = next((n for n, ph in enumerate(photos) if (box & ph).get_area() >= 0.6 * box.get_area()), None)
            if ph is not None:
                # already cut as a photo: that picture goes here, else it stays at the page's top
                mark[k] = ph if same and ph not in mark.values() else None
                continue
            parts = [n for n, ph in enumerate(photos) if (box & ph).get_area() >= 0.6 * ph.get_area()
                     and n not in mark.values()]
            if parts and same:
                # pieces of the diagram cut as photos (Exhibit 15.3's halves): the whole box replaces them
                lst[parts[0]] = _fig_bytes(page.get_pixmap(dpi=SCAN_FIG_DPI, clip=box))
                for n in parts[1:]:
                    lst[n] = None
                mark[k] = parts[0]
                continue
            lst.append(_fig_bytes(page.get_pixmap(dpi=SCAN_FIG_DPI, clip=box)))
            mark[k] = len(lst) - 1
        if lst:
            figs[i] = lst
        keep, done = [], set()
        for j, para in enumerate(paras):
            k = owner[j]
            if k is None:
                keep.append(para)
            elif k not in done:
                done.add(k)
                if mark.get(k) is not None:
                    keep.append(f"⟦fig {mark[k]}⟧")
        out[i] = "\n\n".join(keep)
    return out


def _art_box(b, words: list, grid: int = 40):
    """The part of image box b that holds no text-layer word: the biggest word-free rectangle in it,
    or None when that is under a third of the box (the box is mostly text).

    ponytail (Esteban 12-16, El mundo en el oído, 576-p scan): its PDF keeps each page as image bands
    (compressed scans split text and pictures into layers), and the 12-10 rule took every band for a
    picture: 110 'pictures', half of them body text, notes or bibliography, each read twice (once as
    the picture, once as text), and real engravings came with the header and caption around them."""
    inside = [w for w in words if b.contains((w.tl + w.br) / 2)]
    if not inside:
        return b
    cw, ch = b.width / grid, b.height / grid
    full = [[False] * grid for _ in range(grid)]
    for w in inside:
        for r in range(max(0, int((w.y0 - b.y0) / ch)), min(grid, int((w.y1 - b.y0) / ch) + 1)):
            for c in range(max(0, int((w.x0 - b.x0) / cw)), min(grid, int((w.x1 - b.x0) / cw) + 1)):
                full[r][c] = True
    best, hts = (0, None), [0] * grid
    for r in range(grid):  # largest empty rectangle: a histogram of empty runs per row
        hts = [0 if full[r][c] else hts[c] + 1 for c in range(grid)]
        stack = []
        for c in range(grid + 1):
            h = hts[c] if c < grid else 0
            start = c
            while stack and stack[-1][1] >= h:
                start, sh = stack.pop()
                if sh * (c - start) > best[0]:
                    best = (sh * (c - start), (start, r - sh + 1, c, r + 1))
            stack.append((start, h))
    if not best[1] or best[0] < grid * grid / 3:
        return None
    c0, r0, c1, r1 = best[1]
    return pymupdf.Rect(b.x0 + c0 * cw, b.y0 + r0 * ch, b.x0 + c1 * cw, b.y0 + r1 * ch)


def layer_pics(doc) -> dict:
    """Photo boxes (page fractions) on a scan that carries an OCR layer, for _scan_figures.

    ponytail: the Drive re-read (11-21) passed no picture boxes, so layer scans lost every photo
    the text path had found: Ageless Spine 206 pictures -> 0 (Spiritual-Willow2778, 11-25)."""
    known = Counter(w.lower() for pg in doc for w in WORD3.findall(pg.get_text("text")))
    found, flat = {}, 0

    def photos(i):
        try:
            return None if doc[i].rotation else _scan_photos(doc[i], doc[i].get_text("dict")["blocks"], known)
        except Exception:
            return None

    for i, rs in enumerate(_parted(manypages.each(doc, photos, len(doc)), len(doc), 1, 15)):
        page = doc[i]
        if rs is None:
            continue
        # ponytail (davehasl19 12-10, The Haunted Omnibus): Internet Archive PDFs lay each illustration
        # over the page scan as an image of its own (a story's woodcut, a plate); the ink finder above
        # missed all 62 in that book, so its pictures never reached the EPUB. Those boxes are the pictures.
        A = page.rect.width * page.rect.height
        words = [pymupdf.Rect(w[:4]) for w in page.get_text("words") if w[4].strip()]
        # (Esteban 12-16) the ink finder's box took the running head over an engraving and its caption
        # beside it; a box that is mostly free of words keeps only that part (labels inside a diagram stay)
        imgs = [pymupdf.Rect(info["bbox"]) & page.rect for info in page.get_image_info()]
        for k, q in enumerate(rs):
            t = _art_box(q, words)
            if t is not None and t.get_area() >= 0.6 * q.get_area():
                rs[k] = t
            else:
                # (Esteban 12-16, p. 32 Kircher plate) an ink box that is mostly text (the plate, its
                # caption and half a page of prose): the embedded picture inside it is the picture
                inner = [b for b in imgs if 0.04 <= b.get_area() / A <= 0.85 and (b & q).get_area() > 0.8 * b.get_area()]
                if inner:
                    rs[k] = max(inner, key=lambda b: b.get_area())
        for q in rs:
            # (Nardeen 12-22) the box's edge ran over the step's number in the next column ("2."), and painting the
            # photo out took it off the page: the edge stops short of a word that stands mostly outside the box
            for w in words:
                if (w & q).get_area() > 0 and w.x0 > q.x0 + 0.85 * q.width and w.x1 > q.x1 - 2:
                    q.x1 = min(q.x1, w.x0 - 1)
        for info in page.get_image_info():
            b = pymupdf.Rect(info["bbox"]) & page.rect
            if 0.04 <= b.width * b.height / A <= 0.85 and b.width >= 0.15 * page.rect.width \
                    and b.height >= 0.15 * page.rect.height and sum((b & q).get_area() for q in rs) <= 0.5 * b.get_area():
                b = _art_box(b, words)
                if b is not None and 0.04 <= b.width * b.height / A and b.width >= 0.15 * page.rect.width \
                        and b.height >= 0.15 * page.rect.height:
                    rs.append(b)
        found[i] = [(p, _region_spread(page, p)) for p in rs]
        flat += sum(_flat_region(page, p, sd) for p, sd in found[i])
    # ponytail: when nearly every 'picture' in a book is bare paper, the finder is reading the paper's
    # tint, and the few left over are print scraps too (Century of Creepy Stories: 457 of 462, the
    # other 5 spread 17-19); a real photo there still stands out (25+).
    stained = flat >= 20 and flat >= 0.8 * sum(len(v) for v in found.values())
    out = {}
    for i, got in found.items():
        page, r = doc[i], doc[i].rect
        rs = [p for p, sd in got if not _flat_region(page, p, sd) and not (stained and sd < 25)]
        if rs:
            out[i] = [((p.x0 - r.x0) / r.width, (p.y0 - r.y0) / r.height,
                       (p.x1 - r.x0) / r.width, (p.y1 - r.y0) / r.height) for p in rs]
    return out


def scan_cover(doc, texts: list, figs: dict | None = None) -> bytes | None:
    """The first page of a scan as the EPUB cover, its OCR text dropped (texts/figs edited in place).

    ponytail: a cover is lettering over a picture; OCR read the picture as words, so the book opened
    on "Unpayable dence, the the once deve political me ral" (Jon, 11-21). Kept as text when the
    page holds real prose (a scan that starts mid-book)."""
    if not texts or len(doc) < 20 or any(len(p.split()) >= 40 for p in _page_paras(texts[0])):
        return None  # ponytail: a one-page form or a short scan is all content, no cover
    texts[0] = ""
    if figs is not None:
        figs.pop(0, None)
    try:
        return _jpeg(doc[0].get_pixmap(dpi=SCAN_FIG_DPI))
    except Exception:
        return None


def scan_title_pages(doc, texts: list, figs: dict, title: str) -> None:
    """Front pages that only set the book's title (title page, half-title) as pictures of the page, their
    words dropped (texts/figs edited in place).

    ponytail (anotherlevl 12-19, Time Tunnel): the title page is lettering and a rule with the publisher's
    mark; read as text it was three loose lines ("TIME TUNNEL", "MURRAY LEINSTER", "PYRAMID BOOKS") and the
    reader saw the title page gone. A page with prose or a list on it stays text."""
    key = _squash(title)
    if len(key) < 4 or len(doc) < 20:
        return
    for i in range(1, min(len(texts), 12)):
        paras = _page_paras(texts[i])
        if not paras or i in figs or sum(len(q.split()) for q in paras) > 30 or any(len(q) > 40 for q in paras):
            continue
        if key not in _squash(" ".join(paras)):
            continue
        try:
            figs[i] = [_fig_bytes(doc[i].get_pixmap(dpi=SCAN_FIG_DPI))]
        except Exception:
            continue
        texts[i] = ""


def text_cover(doc) -> bytes | None:
    """The first page of a text PDF as the EPUB cover when it looks like one: a big picture or few words.

    ponytail: text PDFs went out with no cover, so the Kindle shelf showed a blank tile (reader
    Spiritual-Willow2778, 11-25: "could they have the cover that the PDF has"). Page 1 stays in the
    book as before; this only fills the shelf tile. Papers and mid-book PDFs open on prose: no cover."""
    if len(doc) < 20:
        return None
    try:
        p = doc[0]
        area = abs(p.rect) or 1
        pic = max((abs(r & p.rect) for i in p.get_images() for r in p.get_image_rects(i[0])), default=0)
        if pic < 0.4 * area and len(p.get_text("words")) >= 60:
            return None
        # ponytail: a half-title in body type ("A John Hope Franklin Center Book", Jon 11-26) went out as
        # a white tile; with no picture, only display type (a typeset cover) makes it a cover
        # a cover cut into tiles (te-loya: 10 strips) is a picture page too: their areas add up
        tiles = sum(abs(r & p.rect) for i in p.get_images() for r in p.get_image_rects(i[0]))
        if pic < 0.4 * area and tiles < 0.4 * area:
            big = max((s["size"] for b in p.get_text("dict")["blocks"] for ln in b.get("lines", [])
                       for s in ln["spans"] if s["text"].strip()), default=0)
            if big < 1.6 * (_body_size(doc) or 10.5):
                return None
        return _jpeg(p.get_pixmap(dpi=SCAN_FIG_DPI))
    except Exception:
        return None


def _jpeg(pm) -> bytes:
    if pm.n - pm.alpha != 3:
        pm = pymupdf.Pixmap(pymupdf.csRGB, pm)
    return pm.tobytes("jpg", jpg_quality=85)


def _wordy(text: str) -> bool:
    """OCR text that reads as words, not map-label junk. A low-ink page (a one-page form, a short
    last page) is kept as a picture and its text too; reddit 11-06 got a picture and no words."""
    toks = text.split()
    # any script, CAPS too; vowel signs (Telugu, Hindi) are marks, not letters, and ZWNJ joins them
    words = [t for t in toks if len(w := t.strip("()[].,:;!?\"'/-")) >= 2
             and all(c.isalpha() or unicodedata.category(c) in ("Mn", "Mc") or c == "\u200c" for c in w)]
    return len(words) >= 5 and len(words) >= 0.6 * len(toks)


HEAD_WORD = re.compile(r"^(chapter|part|prologue|epilogue|book)\b", re.I)


def _page_paras(txt: str) -> list[str]:
    return [" ".join(l.strip() for l in para.splitlines() if l.strip())
            for para in re.split(r"\n\s*\n", txt) if para.strip()]


FOLIO = re.compile(r"[\dIVXLCivxlc]{1,4}")
# ponytail (K L 12-12, Essentials of Treasury Management): a formula or table row Drive read as figures only
# ("$8,000 $3,400", "= 2.35", "$ 9,200", "(1,500)", "75%"); a bare page number ("286") is none of these
NUM_DATA = re.compile(r"[$€£¥]\s?\d|=\s*[$€£¥(]?\d|\d\s?%|\d{1,3}(?:,\d{3})+|\d\.\d")
# ponytail (K L 12-12): "©2016 ASSOCIATION FOR FINANCIAL PROFESSIONALS. ALL RIGHTS RESERVED." is 68 characters
# and stayed on 699 pages while running heads were looked for up to 50
HEAD_MAX = 80


def _head_len_ok(q: str) -> bool:
    """Short enough to be a running head or page foot. Past 50 characters only a CAPS or © line
    (a Telugu body line of 72 repeated on every page of a test book is text)."""
    if len(q) <= 50:
        return True
    letters = [c for c in q if c.isalpha()]
    return len(q) <= HEAD_MAX and ("©" in q or bool(letters) and all(c.isascii() for c in letters)
                                   and sum(c.isupper() for c in letters) >= 0.8 * len(letters))


def _edges(paras: list[str]) -> list[int]:
    """Indexes of the paragraphs a running head can be: first and last, and the one past a bare
    page number. ponytail: Drive OCR gives "8" and "JOHN METCALFE" as two paragraphs (11-21), so
    the head sat second and became a chapter on every left page."""
    if not paras:
        return []
    k = {0, len(paras) - 1}
    if len(paras) > 2 and (FOLIO.fullmatch(paras[0]) or FOLIO.fullmatch(paras[1])):
        k.add(1)
    if len(paras) > 2 and (FOLIO.fullmatch(paras[-1]) or FOLIO.fullmatch(paras[-2])):
        k.add(len(paras) - 2)
    return sorted(k)


def _under_folio(paras: list[str], keys: set) -> int:
    """Index of a "CHAPTER 1" running head under the page number at the top of the page, else -1."""
    for j in (1, 2):
        if j < len(paras) and all(FOLIO.fullmatch(p) for p in paras[:j]) and len(paras[j]) <= 50 \
                and (m := HEAD_WORD.match(paras[j])) and m.group(1).lower() in keys:
            return j
    return -1


def _chapter_heads(pages: list[str]) -> set:
    """Head words ("chapter") whose line sits right under the page number on 3+ pages: there a
    "CHAPTER 2" under a page number is the running head, whatever its number.

    ponytail: _running_heads skips lines that start with "chapter" so real openers stay, but a
    book whose left-page head is "22 / CHAPTER 1" then began a chapter on every left page, ~150
    "CHAPTER 1" entries (Jon, Unpayable Debt, 11-21). A real opener has no page number above it."""
    seen = Counter()
    for txt in pages:
        paras = _drop_caps(_page_paras(txt))[:3]
        for j in (1, 2):
            if j < len(paras) and all(FOLIO.fullmatch(p) for p in paras[:j]) \
                    and HEAD_WORD.match(paras[j]) and len(paras[j]) <= 50:
                seen[HEAD_WORD.match(paras[j]).group(1).lower()] += 1
                break
    return {k for k, c in seen.items() if c >= 3}


def _same_title(para: str, title: str) -> bool:
    """A top line that repeats the chapter already open ("CHAPTER 1" under 'CHAPTER 1 "Not even by
    the law here"', "BIBLIOGRAPHY" on every page of the bibliography) is its running head.

    ponytail: back matter runs 3-10 pages, too few for _running_heads' 1-in-10 count, so every page
    of an index became an INDEX chapter (Jon, Unpayable Debt, 11-21). One stray leading letter is
    allowed: Drive read a mark beside the head as "GCHAPTER 1". Two chapters in a row never share
    a title, so the check needs no count."""
    # ponytail: an anthology's running head carries the page number ("THE SPECTRE OF RISLIP ABBEY 169",
    # "4 RED LILY'"), Tales of Terror 11-24; the number is not part of the title
    if not HEAD_WORD.match(para.strip()):  # "CHAPTER 2" keeps its number
        para = re.sub(r"^\s*[\dIVXL]{1,4}\s+|\s+[\dIVXL]{1,4}\s*$", "", para)  # "... 'OILY EYES' II" (= 11)
        para = re.sub(r"^\d+|\d+$", "", para.strip())
        # (davehasl19 12-19, Futures Unlimited) "Three Lines of Old French e 11": the dot before the page
        # number read as a letter; that letter stuck to the title and each such page opened the story again
        para = re.sub(r"\s+[a-z\W]\s*$", "", para.strip())
    a, b = _squash(para), _squash(title)
    if len(a) < 5 or not b:
        return False
    # ponytail (Snail 12-18, Germany and the Second World War IV): "1. Land Warfare" heads every right page of
    # section 1. The page line lost its "1" above, the open title kept it ("1landwarfare"), so each page opened
    # the section again: 46 "1. Land Warfare" and 115 "1. The Army and Navy" chapters, 1,684 contents entries
    sec = r"^\s*[\dIVXL]{1,4}[.)]\s+"
    if re.match(sec, title) and not HEAD_WORD.match(title.strip()):
        b = _squash(re.sub(sec, "", title))
        a = _squash(re.sub(sec, "", para)) or a  # "III. Published Sources" over each bibliography page
    # one letter misread in a long head ("Three Lines of Ola French") is still that head
    return b.startswith(a) or b.startswith(a[1:]) and len(a) > 6 \
        or len(a) >= 12 and len(a) == len(b) and sum(x != y for x, y in zip(a, b)) <= 1


IMPRINT = re.compile(r"\bISBN\b|\b10 9 8 7 6 5 4 3 2 1\b|\b1 2 3 4 5 6 7 8 9 10\b")
ALSO_BY = re.compile(r"(other \w+ )?(books|novels|titles|works) by\b|also by\b", re.I)  # "Other Avon Books by ..."
# ponytail: Telugu/Hindi books head it "కథా సూచిక", "విషయ సూచిక", "विषय सूची", "अनुक्रम"; Humourology's
# English-only check missed it and its 23 entries became empty chapters over one 480k-char book (ysvsr, 11-25)
CONTENTS_HEAD = re.compile(r"(table of )?contents|(కథా\s*|విషయ\s*)?సూచిక|(विषय[\s-]*)?(सूची|अनुक्रम(णिका)?)|"
                           r"(విషయ|కథా)\s*క్రమం|ఇందులో\s*\.*", re.I)


def _numbered_run(paras: list[str]) -> bool:
    """A page that lists entries 1, 2, 3 ... in order ("1." on a line, the title on the next) is a
    contents page whatever its heading says. ponytail: Humourology-3 heads it "ఇందులో ..." ("in
    this book"), 11-25. Six in a row is no numbered list in prose: those sit inside one paragraph."""
    want = 1
    for p in paras:
        m = re.match(r"^(\d{1,3})[.)](?:\s|$)", p.strip())
        if m and int(m.group(1)) == want:
            want += 1
    return want > 6


def _front(pages: list) -> int:
    """How many opening pages can hold the printed contents page. ponytail: 1/5 of the book alone
    was 4 pages of a 20-page free preview, and Unpayable Debt's contents sit on page 7 (11-22)."""
    return max(15, len(pages) // 5)


LEADER = re.compile(r"\s*\.{2,}.*$")  # "Chapter Two - Design for Life............ 15"
# ponytail (davehasl19 12-01, A Century of Creepy Stories): leaders printed as spaced dots
# "THE SNOW . . . . . . . . 15" kept their dots and a 4-digit page ("1061") stayed in the title
SPACED_LEADER = re.compile(r"(?:\s*\.){3,}\s*(?:\d{0,4}|[ivxlc]{1,7})\s*$")  # "Foreword . . . vii" (12-06)
# "viii CONTENTS PAGE", "CONTENTS ix": a contents page after the first carries the folio and column head
CONTENTS_FOLIO = re.compile(r"^\s*(?:[ivxlc]{1,6}|\d{1,3})\s+|\s+(?:[ivxlc]{1,6}|\d{1,3})\s*$|\s+page\s*$", re.I)


def _contents_head(para: str) -> bool:
    p = re.sub(r"\s*/\s*", " ", para.strip())  # "CONTENTS / vii", "vi / CONTENTS" (Jon 12-11, Trap Door)
    if re.fullmatch(r"(?:\w ){3,}\w", p):
        p = p.replace(" ", "")  # ponytail (12-06, Dream Boats): a head set letter-spaced, "C O N T E N T S"
    for _ in range(3):
        if CONTENTS_HEAD.fullmatch(p):
            return True
        p = CONTENTS_FOLIO.sub("", p).strip()
    return bool(CONTENTS_HEAD.fullmatch(p))


def _leader_strip(p: str) -> str:
    return LEADER.sub("", SPACED_LEADER.sub("", p))


# "current ratio, 285-286", "high-yield (junk) bonds, 133, 554, 554n9"; a table's "$ 1,600" is no page reference
INDEX_ROW = re.compile(r"[A-Za-z)\]],\s*\d{1,4}[A-Za-z]?(\s*[-–]\s*\d{1,4})?(n\d+)?"
                       r"(,\s*\d{1,4}[A-Za-z]?(\s*[-–]\s*\d{1,4})?(n\d+)?)*\.?$|\. See (also )?[A-Za-z]")


def _index_pages(pages: list[str]) -> set:
    """Pages of a back-of-book index: most lines are "term, 285-286" or "term. See other term"."""
    def hit(txt):
        paras = _page_paras(txt)
        return len(paras) >= 10 and sum(bool(INDEX_ROW.search(q)) and len(q) <= 160 for q in paras) >= 0.4 * len(paras)
    # the index is one run of pages at the book's end; blank or short pages (an ad, a back cover) may close it
    end = len(pages)
    while end > 0 and len(_page_paras(pages[end - 1])) < 10 and end > len(pages) - 8:
        end -= 1
    start, miss = end, 0
    while start > len(pages) // 2:
        if hit(pages[start - 1]):
            start, miss = start - 1, 0
        elif miss < 1 and start - 2 >= 0 and hit(pages[start - 2]):
            start, miss = start - 2, 1  # one weak page ("small-value transfer systems" sub-entries) inside it
        else:
            break
    return set(range(start, end)) if end - start >= 3 else set()


SECTION_ROW = re.compile(r"([IVXL]{1,5}|[A-Z]|\d{1,2})\.\s+\S")  # "II. PURPOSE OF ...", "A. Simplicity", "1. ..."


def _chapter_openers(pages: list[str]) -> tuple[dict, set]:
    """({page: "CHAPTER 14 Cash Flow Forecasting"}, pages that only carry on the opener's list of sections).
    An opener: "CHAPTER 14" + title (one paragraph or two) on top of a list of the chapter's sections, little prose.
    A printed contents line ("CHAPTER 19: LONG-TERM INVESTMENTS..") ends in dots and does not match."""
    openers, more = {}, set()
    for i, txt in enumerate(pages):
        paras = _page_paras(txt)
        if len(paras) < 4:
            continue
        m = re.fullmatch(r"(chapter\s+(?:\d{1,3}|[IVXLC]{1,6}))(?:[:.]?\s+(.{3,80}))?", paras[0].strip(), re.I)
        if not m:
            continue
        title, rest = m.group(2), paras[1:]
        if not title:
            title, rest = paras[1].strip(), paras[2:]
        if not 3 <= len(title) <= 80 or re.search(r"(\.{2,}|\d)\s*$", title) or SECTION_ROW.match(title):
            continue
        rows = [q for q in rest if not _head_key(q).startswith("chapter")]
        listed = sum(bool(SECTION_ROW.match(q)) and len(q.split()) <= 20 for q in rows)
        if rows and listed >= 3 and listed >= 0.6 * len(rows):
            openers[i] = f"{m.group(1).upper().replace('  ', ' ')} {title}"
            k = i + 1  # the list runs over: a page of section rows (under its running head) is still the list
            while k < len(pages):
                ps = [q for q in _page_paras(pages[k]) if len(q.split()) > 0]
                body = [q for q in ps[1:] if not (FOLIO.fullmatch(q) or "©" in q)] if ps else []
                row = lambda q: (bool(SECTION_ROW.match(q)) or q[:9].upper() == "APPENDIX ") and len(q.split()) <= 20
                if len(body) >= 3 and sum(map(row, body)) >= 0.7 * len(body):
                    more.add(k)
                    k += 1
                else:
                    break
    for i, txt in enumerate(pages):  # a part's divider page: "PART IV" + title over "CHAPTER 10" / title rows
        paras = _page_paras(txt)
        m = paras and re.fullmatch(r"(part\s+(?:\d{1,2}|[IVX]{1,5}))(?:[:.]?\s+(.{3,80}))?", paras[0].strip(), re.I)
        if not m or i in openers:
            continue
        title, rest = (m.group(2), paras[1:]) if m.group(2) else ((paras[1].strip(), paras[2:]) if len(paras) > 1 else ("", []))
        chap = sum(bool(re.match(r"chapter\s+(\d{1,3}|[IVXLC]{1,6})\b", q, re.I)) for q in rest)
        if title and chap >= 1 and all(len(q.split()) <= 14 or FOLIO.fullmatch(q) for q in rest):
            openers[i] = f"{m.group(1).upper()} {title}"
    return openers, more


def _contents_pages(pages: list[str]) -> set:
    """Indexes of the printed contents pages in the front of the book. ponytail: Drive OCR put
    "CONTENTS" fifth on Ageless Spine's page, under four dotted entries, and its second page has no
    heading at all, so every dotted entry became a chapter (11-22). A page with the heading anywhere
    near the top counts; the page after one counts when its lines are mostly dot-leader entries."""
    got, last = set(), 0
    for i, txt in enumerate(pages[: _front(pages) + 3]):
        # ponytail (12-06, Dream Boats): its 2nd contents page was page 16 of a 20-page preview, past
        # the front; a page past it counts only as the next page of a contents page already found
        if i >= _front(pages) and i - 1 not in got:
            break
        paras = _page_paras(txt)
        nums = [int(m.group(1)) for p in paras if (m := re.match(r"^(\d{1,3})[.):]\s+\S", p.strip()))]
        # (Jon 12-11, Trap Door) an essay's endnotes run 1, 2, 3 ... too: their lines are citations, a
        # contents page's are titles. Numbered lines mostly over 70 letters are notes
        numd = [q for q in paras if re.match(r"^\d{1,3}[.)]\s", q.strip())]
        notes = len(numd) >= 3 and sorted(len(q) for q in numd)[len(numd) // 2] > 70
        if any(_contents_head(p) for p in paras[:8]) or _numbered_run(paras) and not notes:
            got.add(i)
        elif i - 1 in got and paras:
            dotted = sum(bool(LEADER.search(p)) and len(p) <= 120 for p in paras)
            # ponytail (anotherlevl 12-12, Thinking, Fast and Slow): an ebook-made contents has no page
            # numbers or leaders; its next pages ("15. Linda: Less is More" ... "38.") went in as text
            # and only 14 of 50 entries were read. A page whose numbering goes on from the last is one
            # (Jon 12-11, Trap Door) the next page lists its page numbers apart, as a column of bare numbers
            folios = sum(bool(re.fullmatch(r"\d{1,3}", q.strip())) for q in paras)
            # or the AI's "135 One from the Vaults:" ... "339 All Terror, All Beauty": page numbers going up
            pnums = [int(m.group(1)) for q in paras if (m := re.match(r"(\d{1,3})\s+[A-Z]", q.strip()))]
            if len(pnums) >= 5 and pnums == sorted(pnums) and len(pnums) * 4 >= len(paras):  # rows apart too
                folios = max(folios, len(paras))
            if dotted >= 4 and dotted * 3 >= len(paras) or last and len(nums) >= 3 and nums[0] == last + 1 \
                    and nums == sorted(nums) or folios >= 5 and folios * 4 >= len(paras):
                got.add(i)
        if i in got and nums:
            last = nums[-1]
    # (Jon 12-15, Manning) a contents set across a spread: the left page has no heading, only the chapter
    # numbers 1-8 and "Acknowledgments  ix", "prelude—Fugitively, Approximately  1"; the right page
    # says "Contents". The left page counts when it is all bare numbers and rows ending on a page number
    for i in sorted(got):
        if i - 1 >= 0 and i - 1 not in got:
            paras = [q.strip() for q in _page_paras(pages[i - 1]) if q.strip()]
            bare = sum(bool(re.fullmatch(r"\d{1,3}", q)) for q in paras)
            rows = sum(bool(re.search(r"[A-Za-z]{3}.*(?:[\u2002\u2003]|\s{2})\s*(?:[ivxlc]{1,7}|\d{1,3})(?:\s+\d{1,2})?$", q))
                       for q in paras)
            if rows >= 1 and bare >= 3 and (bare + rows) * 4 >= len(paras) * 3:
                got.add(i - 1)
    return got


def _contents_entries(pages: list[str], bylines: list | None = None) -> list:
    """Entries of the printed contents page in printed order, as (squashed key, title) pairs:
    ("Future Perfect", 'CHAPTER 1 "Not even..."', "INDEX"). Empty when the book has none or it
    lists under 3 entries."""
    got, lines = [], []
    for i in sorted(_contents_pages(pages)):
        # the AI writes a leader as hundreds of dots: the length test is on the entry without them
        lines += [_leader_strip(p).strip() for p in _page_paras(pages[i]) if len(_leader_strip(p)) <= 120
                  and not _contents_head(p) and p.strip().lower() != "page"]
    # ponytail: "III. THE CORPSE LIGHT  51": the story's own page says "III" and "THE CORPSE LIGHT" on
    # two lines, so the number is dropped from the key. When most entries are numbered, only numbered
    # lines (or the line after a bare "V.") are entries: Drive split "THE WOMAN WITH THE / 'OILY EYES'"
    # and "BEING THE SEQUEL TO" off into lines of their own, and "OILY EYES" became a chapter (11-24)
    # ponytail (anotherlevl 12-12, Thinking, Fast and Slow): "Appendix / A: / Judgment / Under / Uncertainty",
    # one word a line; joined, it is the title the appendix's own page prints
    k = 0
    while k < len(lines):
        if re.match(r"appendix\b", lines[k], re.I):  # (or "Appendix A: Judgment Under" / "Uncertainty")
            j = k + 1
            while j < len(lines) and j - k <= 5 and len(lines[j]) <= 15 and not ENTRY_NUM.match(lines[j]) \
                    and not BOOK_PART.match(lines[j]):
                j += 1
            lines[k:j] = [" ".join(lines[k:j])]
        k += 1
    # (Jon 12-11) the AI sets a contents entry as one paragraph of rows ("ix SERIES PREFACE\nJOHANNA BURTON"),
    # which _page_paras joins into one line: the rows are read raw to find the bylines
    rows = [r.strip() for i in sorted(_contents_pages(pages)) for r in pages[i].split("\n")
            if r.strip() and len(r) <= 120 and not _contents_head(r)]
    titled = _byline_titles(rows)
    if titled is not rows:
        lines = titled
        if bylines is not None:
            bylines.append(True)  # an edited volume: titles with their authors under them
    # (Jon 12-15, Manning) "Experimenting Immediation: Collaboration" / "and the Politics of Fabulation 115":
    # a title set over two rows, the page number on the second. A row that opens on a small lowercase
    # word, under a row with no page number, goes on that row's title (it was two entries on one page)
    k = 1
    while k < len(lines):
        if re.match(r"(?:and|or|of|the|in|on|for|to|with|from|a|an|at|by)\s", lines[k]) \
                and len(lines[k - 1]) >= 20 and any(c.isalpha() for c in lines[k - 1]) \
                and not re.search(r"(?:\d{1,4}|\b[ivxlc]{1,7})\s*$", lines[k - 1]) and not ENTRY_NUM.match(lines[k]):
            lines[k - 1:k + 1] = [lines[k - 1].rstrip() + " " + lines[k]]
        else:
            k += 1
    num = [bool(ENTRY_NUM.match(t)) for t in lines]
    named = [t for t in lines if any(c.isalpha() for c in ENTRY_NUM.sub("", t))]
    numbered = sum(num) >= 5 and sum(num) * 2 >= len(named)
    for j, t in enumerate(lines):
        # a page number has 1-3 digits; "బంద్ - 1999" keeps its year (ysvsr 11-25)
        body = re.sub(r"\s+[-\u2013]?\d{1,3}$", "", ENTRY_NUM.sub("", t)).strip()
        # "Toward a Leaky Sense of Self * 1", "interlude || What Else?\u2002*\u200291": a mark between title and page
        body = re.sub(r"[\s\u2002\u2003]*[*\u2022\u00b7|]+(?:[\s\u2002\u2003]*(?:[ivxlc]{1,7}|\d{1,4}))?$", "", body, flags=re.I).strip()
        if not any(c.isalpha() for c in body):
            continue
        # the title under a bare "V." / "7." is an entry; under a bare page number "232" it is the facing
        # page's text (Humourology-3's contents sit on a spread beside the first story, 11-25)
        # ("Part I. Two Systems", "Introduction", "Conclusions", "Notes", "Index" carry no number and are
        # entries all the same: they were all dropped from the numbered Thinking, Fast and Slow, 12-12)
        if numbered and not (num[j] or j and num[j - 1] and re.search(r"[.)]\s*$", lines[j - 1])
                             and not any(c.isalpha() for c in ENTRY_NUM.sub("", lines[j - 1]))) \
                and not (len(t) <= 60 and BOOK_PART.match(t)):
            continue
        # ponytail (davehasl19 12-10, The Haunted Omnibus): an anthology's entry is "AUGUST HEAT, W. F. Harvey";
        # the story's page says only "AUGUST HEAT", under the 12-letter prefix rule of _in_contents, so the
        # story opened no chapter. A CAPS title before a mixed-case author is the entry
        m = re.fullmatch(r"(.+?),\s+([^,]*[a-z][^,]*)", body)
        if m and m.group(1).upper() == m.group(1) and any(c.isalpha() for c in m.group(1)):
            body = m.group(1).strip()
        # (davehasl19 12-19, Futures Unlimited) "THE CALLISTAN MENACE by Isaac Asimov": the byline under the
        # title was joined onto it (Drive also put two bylines after one title), and the stories whose opener
        # sets the title over two lines opened no chapter. A CAPS title before a mixed-case "by" is the entry
        m = re.fullmatch(r"(.+?)\s+by\s+(.*[a-z].*)", body)
        if m and m.group(1).upper() == m.group(1) and sum(c.isalpha() for c in m.group(1)) >= 3:
            body = m.group(1).strip()
        if len(_squash(body)) >= 3 and all(_squash(body) != k for k, _ in got):
            got.append((_squash(body), body))
    # (Nardeen 12-22) "Chapter 2" alone on its line lost its 2 as if it were a page: the entry "Chapter" names
    # nothing, and "Chapter 7" over the notes came out as "Chapter"
    got = [e for e in got if e[0] not in ("chapter", "part")]
    return got if len(got) >= 3 else []


TITLE_WORDS = {"THE", "OF", "TO", "A", "AN", "FOR", "ON", "AT", "FROM", "BY", "IS", "NOT", "OR", "IN", "INTO", "AS"}
FRONT_BACK = re.compile(r"(?:SERIES\s+)?(?:PREFACE|FOREWORD|INTRODUCTION|ACKNOWLEDG\w*|CONTRIBUTORS|INDEX|NOTES|"
                        r"BIBLIOGRAPHY|REFERENCES|AFTERWORD|EPILOGUE|PROLOGUE|APPENDIX|GLOSSARY|"
                        r"PUBLICATION\s+HISTORY|DIRECTOR'?S\s+FOREWORD|EDITOR'?S\s+NOTE)\b")


def _byline(t: str) -> bool:
    """A contents line that names the authors: "TREVA ELLISON", "REINA GOSSETT, ERIC A. STANLEY,",
    "CHE GOSSETT AND JULIANA HUXTABLE IN CONVERSATION", "ROUNDTABLE PARTICIPANTS: LEXI ADSIT,"."""
    letters = [c for c in t if c.isalpha()]
    if not letters or any(c.islower() for c in letters) or FRONT_BACK.match(t.strip()):
        return False
    if re.search(r"\bIN CONVERSATION\b|PARTICIPANTS:|MODERATOR:", t):
        return True
    words = re.findall(r"[A-Z][A-Z'.\u2019-]*", t)
    return 1 <= len(words) <= 8 and not any(w in TITLE_WORDS for w in words)


def _byline_titles(lines: list[str]) -> list[str]:
    """An edited volume's contents: each title (often "Title:" + subtitle line, or over two lines) with
    its authors in capitals under it. Returns the titles only, subtitles joined; other contents as is.

    ponytail (Jon 12-11, Trap Door): every author line was an entry too, so the author under each essay's
    title opened a chapter of its own, and "KNOWN UNKNOWNS:" lost its subtitle. Used only when 5+
    titles in a row-pattern carry a byline, so plain contents pages (title per line) are untouched."""
    kinds, out = [], []
    # the AI writes an entry as one paragraph: "ix SERIES PREFACE\nJOHANNA BURTON", "135 One from the Vaults:\n..."
    split = [re.sub(r"^(?:[ivxlcIVXLC]{1,7}|\d{1,3})\s+(?=\S)", "", x.strip()) for t in lines for x in t.split("\n")]
    # Drive OCR sets the byline on the subtitle's row: "... of Sir Lady Java TREVA ELLISON" (Trap Door 12-13)
    rows = []
    for t in split:
        w = t.split()
        n = 0
        while n < len(w) and w[-1 - n].upper() == w[-1 - n] and any(c.isalpha() for c in w[-1 - n]):
            n += 1
        head = " ".join(w[:len(w) - n])
        if n >= 2 and any(c.islower() for c in head) and _byline(" ".join(w[len(w) - n:])):
            rows += [head, " ".join(w[len(w) - n:])]
        else:
            rows.append(t)
    split = rows
    for t in split:
        if _contents_head(t):
            continue
        if not any(c.isalpha() for c in t) or re.fullmatch(r"[ivxlcdmIVXLCDM]{1,7}|/?\s*[ivxlc]{1,7}", t.strip()) \
                or re.fullmatch(r"[a-z]{1,6}", t.strip()):
            continue  # page numbers; a scrap of the facing page ("ving")
        prev = kinds[-1] if kinds else ""
        if prev == "T" and out[-1].rstrip().endswith(":"):
            out[-1] = out[-1].rstrip() + " " + t.strip()  # "KNOWN UNKNOWNS:" / "AN INTRODUCTION TO TRAP DOOR"
            continue
        if prev == "A" and t.upper() == t and (out[-1].rstrip().endswith((",", ";"))
                                                or re.match(r"(?:AND|WITH|IN CONVERSATION|MODERATOR)\b", t.strip())
                                                or len(t.split()) == 1 and not FRONT_BACK.match(t.strip())):
            out[-1] = out[-1].rstrip() + " " + t.strip()  # the byline goes on ("GRACE" / "DUNHAM")
            continue
        kinds.append("A" if prev == "T" and _byline(t) else "T")
        out.append(t.strip())
    if kinds.count("A") < 5 or kinds.count("A") * 3 < kinds.count("T"):
        return lines
    titles, k = [], 0
    while k < len(out):
        if kinds[k] == "A":
            k += 1
            continue
        t = out[k]
        # a title over two lines: two title lines in a row where only the second has its byline
        while k + 2 < len(out) and kinds[k + 1] == "T" and kinds[k + 2] == "A" and t.upper() != t \
                and out[k + 1].upper() != out[k + 1] and not t.endswith((".", "?", "!")):
            t, k = t + " " + out[k + 1], k + 1
        titles.append(t)
        k += 1
    return titles


def _entry_title(text: str, entries: list) -> str:
    """The contents entry this page title is, in the contents' own words; "" when none or unsure."""
    k = _squash(text)
    for key, title in entries or []:
        if key == k or len(k) >= 5 and key.startswith(k) and (text.rstrip().endswith(":") or len(k) >= 12):
            return title
    # a misread on the title page: "TRANSCENDER", "1949-2016", "POOR SENOS", "WERGING ITE" (Trap Door 12-13)
    if len(k) >= 10:
        best = max(((max(SequenceMatcher(None, key[:len(k)], k).ratio(), SequenceMatcher(None, key, k).ratio()), title)
                    for key, title in entries or []), default=(0, ""))
        if best[0] >= 0.85:
            return best[1]
    return ""


def _join_title_lines(paras: list[str], entries: list) -> list[str]:
    """A contents title set over several short lines at the top of a page, read as one line each
    ("THE HALF" / "PINT FLASK", "T H E" / "T R E A S U R E" / "O F A B B O T" / "T H O M A S"),
    joined into one, in the contents' spelling.

    ponytail (davehasl19 12-10, The Haunted Omnibus): each line alone matched no entry, so the first
    became the chapter ("THE HALF") or none did, and the rest stayed in the story as paragraphs."""
    if not entries:
        return paras
    # only titles the contents prints in capitals like the page: Dream Boats lists "The Sunlit Sea—a
    # Foreword" and the page sets "A FOREWORD" under "THE SUNLIT SEA" as a subtitle, not one title
    titles = {k: t for k, t in entries if t.upper() == t}
    caps = lambda q: len(q) <= 40 and q.upper() == q and any(c.isalpha() for c in q)
    loose = {k for k, _ in entries if len(k) >= 12}
    label = re.compile(r"(chapter|part)\s+[\dIVXLC]+\.?|appendix(\s+[A-Z\d]{1,3})?\.?", re.I)
    # a title line in mixed case from OCR ('"BABY NEEDS New ShOES"'), up to a long subtitle line
    capsish = lambda q: len(q) <= 80 and sum(c.isupper() for c in q) >= 0.7 * max(1, sum(c.isalpha() for c in q))
    aside = lambda q: bool(re.fullmatch(r"\([^()]{1,40}\)", q)) and q != q.upper()  # "(aka Chapter 11)"
    glue = lambda qs: re.sub(r"(?<=\w)([-—]) ", r"\1", " ".join(qs))
    out, j = [], 0
    while j < len(paras):
        best = None
        if j <= 3 and label.fullmatch(paras[j]) and j + 1 < len(paras) and (capsish(paras[j + 1]) or aside(paras[j + 1])):
            # ponytail (anotherlevl 12-16, Greenblatt): "Chapter 1" / "FOLLOW THE YELLOW" / "BRICK ROAD-" /
            # "THEN HANG A RIGHT" under a title-case contents line cut at its wrap ("...Road-Then Hang" /
            # "a Right"): the label opened no chapter and stayed in the last one, and only "FOLLOW THE YELLOW"
            # became the heading. After a chapter label, caps lines that spell a whole entry are one title
            for k in range(j + 1, min(j + 8, len(paras))):
                if not (capsish(paras[k]) or aside(paras[k])):
                    break
                body = [q for q in paras[j + 1:k + 1] if not aside(q)]
                for key in {_squash(" ".join(body)), _squash(" ".join([paras[j]] + body))}:
                    if body and any(key == c or key.startswith(c) and len(key) - len(c) <= 30 for c in loose):
                        best = k
            if best is not None:
                out.append(paras[j].rstrip(".") + ": " + glue(paras[j + 1:best + 1]))
                j = best + 1
                continue
        if j <= 3 and caps(paras[j]):
            for k in range(j + 1, min(j + 7, len(paras))):
                if not caps(paras[k]):
                    break
                if _squash(" ".join(paras[j:k + 1])) in titles:
                    best = k
        if best is None:
            out.append(paras[j])
            j += 1
        else:
            out.append(titles[_squash(" ".join(paras[j:best + 1]))])
            j = best + 1
    return out


def _contents_keys(pages: list[str]) -> set:
    """Squashed entries of the printed contents page; empty when the book has none."""
    return {k for k, _ in _contents_entries(pages)}


def _group_lead(text: str, groups: set, used: list):
    """(author, rest) when the line opens with a contents group not used yet, in CAPS."""
    words = text.split()
    for n in range(1, min(6, len(words))):
        lead = " ".join(words[:n])
        if lead.upper() == lead and _squash(lead) in groups and _squash(lead) not in {_squash(t) for t in used}:
            return lead, " ".join(words[n:])
    return None


def _strip_used_head(text: str, used: list) -> str | None:
    """text without a leading running head of a title in `used` (CAPS, a near spelling, maybe its
    page number): "" when the line is only that head, None when it does not start with one."""
    words = text.split()
    if len(words) > 1 and len(words[0]) <= 4 and any(c.isdigit() for c in words[0]):
        words = words[1:]  # ponytail: a page number misread with a letter in it: "9c L. P. HARTLEY" (590, 12-05)
    for t in used:
        n = len(t.split())
        if not n:
            continue
        for m in {n, n - 1, n + 1} - {0}:
            lead = " ".join(words[:m])
            if not lead or lead.upper() != lead or not any(c.isalpha() for c in lead):
                continue
            k, c = _squash(lead), _squash(t)
            if len(k) < 4 or not (k == c or len(k) >= 6 and SequenceMatcher(None, k, c).ratio() >= 0.8):
                continue
            rest = words[m:]
            if rest and re.fullmatch(r"[\dIVXLivxl]{1,5}", rest[0]):
                rest = rest[1:]
            if rest and rest[0][:1].isupper() and rest[0].upper() == rest[0] and len(rest[0]) > 1:
                continue  # the title goes on in CAPS: a longer title, not this head
            return " ".join(rest)
    return None


def _contents_groups(pages: list[str]) -> set:
    """Squashed contents lines that head a group of entries: an anthology's author over the page-
    numbered stories ("HUGH WALPOLE" / "THE SNOW . . . 15" / "THE TARN . . . 25"). Empty unless
    3+ such lines sit between numbered ones.

    ponytail (davehasl19 12-01, A Century of Creepy Stories): 45 authors, each on a page of its own
    that lists its stories in Title Case; those list lines opened chapters and used up the titles,
    so the story pages themselves opened none and the contents stopped a fifth into the book."""
    raw = [p.strip() for i in sorted(_contents_pages(pages)) for p in _page_paras(pages[i])
           if len(p) <= 120 and not _contents_head(p) and p.strip().lower() != "page"]
    numbered = [bool(re.search(r"\d\s*$", p)) and any(c.isalpha() for c in p) for p in raw]
    got = {_squash(p) for j, p in enumerate(raw[:-1]) if not numbered[j] and numbered[j + 1]
           and any(c.isalpha() for c in p) and not p.startswith("*") and len(_squash(p)) >= 3}
    if len(got) >= 3 and sum(numbered) >= len(got):
        return got
    # ponytail: Drive reads the contents in columns (titles, then a block of page numbers), so the
    # numbers say nothing there. The author's own page does: its name, then its stories' titles
    # ("HUGH WALPOLE" / "The Snow" / "The Tarn" / bio), where a story page goes on in prose
    keys, cpages = _contents_keys(pages), _contents_pages(pages)
    got = set()
    for i, txt in enumerate(pages):
        if i in cpages or not keys:
            continue
        paras = [q.strip() for q in _page_paras(txt) if any(c.isalpha() for c in q)]
        if len(paras) >= 3 and _squash(paras[0]) in keys and paras[0].upper() == paras[0] \
                and all(len(q) <= 80 and _in_contents(q, keys) and q.upper() != q for q in paras[1:2]):
            got.add(_squash(paras[0]))
        elif len(paras) >= 2 and len(paras[0]) <= 80:  # "J. M. BARRIE Shall we Join the Ladies?" on one line
            w = paras[0].split()
            for n in range(1, min(6, len(w))):
                lead, rest = " ".join(w[:n]), " ".join(w[n:])
                if lead.upper() == lead and _squash(lead) in keys and rest.upper() != rest and _in_contents(rest, keys):
                    got.add(_squash(lead))
                    break
    return got if len(got) >= 3 else set()


# the parts of a book its contents lists without a number
BOOK_PART = re.compile(r"(?:part|book|introduction|prologue|preface|foreword|epilogue|afterword|conclusions?|appendix"
                       r"|appendices|acknowledge?ments|notes|index|bibliography|references|glossary)\b", re.I)
ENTRY_NUM = re.compile(r"^(?:[IVXL]{1,6}|[0-9]{1,3}|[1Il])[.)]?(?:\s+|$)")


def _squash(t: str) -> str:
    return re.sub(r"[\W_]", "", t.lower())


def _in_contents(para: str, keys: set) -> bool:
    """The line is a contents entry, or its "CHAPTER 1" start (the title sits on the next line)."""
    k = _squash(para)
    m = re.match(r"(chapter|part)\s+[\dIVXLC]+: (.{12,})$|appendix(?:\s+[A-Z\d]{1,3})?: (.{6,})$", para, re.I)
    if m and (_in_contents(re.sub(r"\([^()]*[a-z][^()]*\)\s*", "", m.group(2) or m.group(3)), keys) or k in keys or any(len(c) >= 12 and k.startswith(c) for c in keys)):
        return True  # "Chapter 1: FOLLOW THE YELLOW BRICK ROAD-THEN HANG A RIGHT", joined by _join_title_lines
    if len(k) < 3:
        return False
    if k in keys or bool(HEAD_WORD.match(para)) and any(c.startswith(k) for c in keys):
        return True
    # ponytail: a two-line entry read as one ("THE STORY OF ANNETTE THE WOMAN WITH THE") or a page
    # title longer than its entry ("THE WOMAN WITH THE 'OILY EYES'" for "THE WOMAN WITH THE"), 11-24
    if len(k) >= 12 and any(len(c) >= 12 and (c.startswith(k) or k.startswith(c)) for c in keys):
        return True
    # (Jon 12-11, Trap Door) "PROXIMITY:" over "ON THE WORK OF MARK AGUHAR": a title line ending in a colon
    # is the first half of its entry, however short
    if para.rstrip().endswith(":") and len(k) >= 5 and any(c.startswith(k) for c in keys):
        return True
    # (Trap Door 12-13) "THE LABOR OF WERGING IT:" for "The Labor of Werqing It: ...": a misread letter
    if para.rstrip().endswith(":") and len(k) >= 10 and any(
            SequenceMatcher(None, c[:len(k)], k).ratio() >= 0.88 for c in keys):
        return True
    # ponytail: Ageless Spine's contents page spells "Acknowlegements" and "Forward" while the
    # pages say ACKNOWLEDGMENTS and FOREWORD (11-22); a near spelling of a whole entry counts
    return len(k) >= 6 and any(abs(len(c) - len(k)) <= 3 and SequenceMatcher(None, c, k).ratio() >= 0.8
                               for c in keys)


def _drop_opening_title(paras: list[str], title: str) -> list[str]:
    """A chapter page's paragraphs without its own printed title, when a bookmark already set that title:
    "Chapter 5" / "Alexander (81 Years):" / "Los Viejitos" under the bookmark "05: Alexander (81 Years): Los Viejitos".

    ponytail (Nardeen 12-22, Somatics): six chapters opened twice, an empty one and one with the text."""
    bare = lambda t: _squash(re.sub(r"^\s*(?:(?:chapter|part)\s+)?[\divxl]{1,5}\b[\s:.\-\u2013\u2014]*", "", t, flags=re.I))
    want = bare(title)
    k = 0
    while k < min(2, len(paras)) and FOLIO.fullmatch(paras[k]):
        k += 1
    for n in range(1, 6):
        lead = " ".join(paras[k:k + n])
        if k + n > len(paras) or len(lead) > len(title) + 40:
            break
        # a note's number may hang on the printed title: "The Somatic Exercises1"
        if len(want) >= 5 and want in (bare(lead), bare(re.sub(r"(?<=[^\W\d])[\d\u00b9\u00b2\u00b3]{1,2}$", "", lead))):
            return paras[:k] + paras[k + n:]
    return paras


def _split_labels(pages: list[str]) -> list[str]:
    """A step's label read onto the end of the step before ("... to the pelvis. C. MOVEMENT") on a line of its own,
    when the book sets the same label word on its own line many times (Nardeen 12-22, Somatics: 10 of 90)."""
    own = Counter(m.group(1) for txt in pages for q in _page_paras(txt) if (m := re.fullmatch(r"[A-Z\d]\d?\. ([A-Z]{4,})", q)))
    words = [w for w, c in own.items() if c >= 5]
    if not words:
        return pages
    pat = re.compile(r"(?<=[.!?)])\s+([A-Z\d]\d?\.\s+(?:%s))(?=\s*(?:\n\s*\n|$))" % "|".join(words))
    return [pat.sub(r"\n\n\1", txt) for txt in pages]


def _cut_open_title(txt: str, title: str) -> str:
    """A page inside a chapter without the chapter's own title at its top: a head that only one page carries
    ("The Muscular Reflexes of Stress", Somatics p. 47) has no second page to prove it, the bookmark does."""
    want = _squash(re.sub(r"^\s*(?:(?:chapter|part)\s+)?[\divxl]{1,5}\s*[:.]\s*", "", title, flags=re.I))
    m = re.match(r"\s*(?:\d{1,4}\s+)?", txt)
    if len(want) < 10 or len(title.split()) < 3:
        return txt
    for w in re.finditer(r"\S+", txt[m.end():m.end() + len(title) + 40]):
        end = m.end() + w.end()
        got = _squash(txt[m.end():end])
        if got == want:
            num = re.match(r"\s+\d{1,4}(?=\s|$)", txt[end:])
            return txt[:m.end()] + txt[end + (num.end() if num else 0):].lstrip()
        if len(got) > len(want):
            break
    return txt


def _drop_page_heads(pages: list[str]) -> list[str]:
    """Pages without a running head that only a few of them carry, also when it is glued to the sentence below:
    "Trauma: The Role of Injury 81 shoulder", "Barney (42 Years): The Tower of Pisa that is uninjured".

    ponytail (Nardeen 12-22, Somatics, 14 chapters of 6-14 pages): each chapter's title heads its right-hand
    pages, 2-5 of them, too few for _running_heads, and 62 stayed mid-sentence. The same three words or more
    open pages a few apart; a page number beside them, or a third such page, tells a head from chance. The
    page that prints it first may be the chapter's own opening, so it keeps it unless its number is there."""
    word = lambda w: re.sub(r"[\W_]+", "", w).lower()
    tops = []  # per page: (start of the head in the text, its words with their ends, number before it)
    for txt in pages:
        m = re.match(r"\s*(?:(\d{1,4})\s+(?:\1\s+)?)?", txt)
        tops.append((m.end(), [(word(w.group()), m.end() + w.end()) for w in re.finditer(r"\S+", txt[m.end():m.end() + 160])
                               if word(w.group())], bool(m.group(1))))

    def shared(a, b):
        n = 0
        for (x, _), (y, _) in zip(tops[a][1], tops[b][1]):
            if x != y:
                break
            n += 1
        while n and tops[a][1][n - 1][0].isdigit():
            n -= 1  # "Chapter 14 12": the number is not the head
        return n if n >= 3 and sum(len(w) for w, _ in tops[a][1][:n]) >= 10 else 0

    number = re.compile(r"\s+(\d{1,4})(?=\s|$)")
    out = list(pages)
    for i, txt in enumerate(pages):
        if i < 4 or max((len(q.split()) for q in _page_paras(txt)), default=0) < 25 or i < 15 and IMPRINT.search(txt):
            continue  # a title page, a copyright page, a list: they print the title as a title
        near = {j: n for j in range(max(0, i - 4), min(len(pages), i + 5)) if j != i and (n := shared(i, j))}
        if not near:
            continue
        n = min(near.values())
        end = tops[i][1][n - 1][1]
        brk = txt.rfind("\n\n", tops[i][0], end)
        if brk > 0 and not re.match(r"[^\w\n]*(\n\s*\n|$)", txt[end:]) and not number.match(txt, end):
            end = brk  # "PRIVATE GASPARD" / "A rumor was ...", "A well known ...": the A is the text's
        after = number.match(txt, end)
        mine = tops[i][2] or bool(after)
        proof = mine or any(tops[j][2] or number.match(pages[j], tops[j][1][n - 1][1]) for j in near)
        if not (proof or len(near) >= 2) or not mine and not any(j < i for j in near):
            continue
        rest = txt[after.end() if after else end:].lstrip()
        out[i] = txt[:tops[i][0]] + ("\n\n" if tops[i][2] and rest else "") + rest
    return out


def _running_heads(pages: list[str]) -> set:
    """Keys of short first/last paragraphs that repeat across pages: "మాయ 77", "24 AUTHOR NAME".

    ponytail: the text path drops running headers by position; OCR text had none of that, so a
    Telugu novel (11-10) kept "title + page number" as a paragraph on every page. Digits are
    stripped before comparing, so the page number does not make each one unique."""
    seen = Counter()
    tops = {}  # CAPS first paragraph -> pages it opens
    edge_at = {}  # any short page-edge line -> the pages it sits on
    for i, txt in enumerate(pages):
        paras = _page_paras(txt)
        for para in {paras[j] for j in _edges(paras)}:
            if _head_len_ok(para) and not HEAD_WORD.match(para):
                for k in {_head_key(para), _head_first(para)}:
                    if len(k) >= 3:
                        seen[k] += 1
                edge_at.setdefault(_head_key(para), []).append(i)
        if paras and len(paras[0]) <= 60 and paras[0].upper() == paras[0] and sum(c.isalpha() for c in paras[0]) >= 8:
            tops.setdefault(_head_key(paras[0]), []).append(i)
    # ponytail (anotherlevl 12-16, Greenblatt): a 20-page preview holds only 2 left-page heads ("YOU CAN BE A
    # STOCK MARKET GENIUS" on 16 and 18), under the 3 needed, so one stayed in, glued to a paragraph.
    # The same CAPS line opening two pages two apart is a left- or right-page head
    two = {k for k, ps in tops.items() if len(k) >= 8 and any(b - a == 2 for a, b in zip(ps, ps[1:]))}
    # ponytail (Snail 12-18, Germany and the Second World War IV, 1,379 p): each section has its own right-page head in
    # plain case ("4. The Food-supply Issue" on 1141, 1143, 1145 ...), on 10-60 pages, never the tenth of the book the
    # count above needs, so 231 were glued into sentences. Back at a page edge every other page, 3 times: a head
    alt = {k for k, ps in edge_at.items() if len(k) >= 8 and sum(b - a == 2 for a, b in zip(ps, ps[1:])) >= 3}
    # ponytail (ysvsr 11-25, Villain): on a two-page spread the right page's head ("విలన్") sits mid-text,
    # never first or last. A bare short line (no quote, no sentence end) on a quarter of all pages is one
    mid = Counter()
    for txt in pages:
        mid.update({_head_key(p) for p in _page_paras(txt) if len(p) <= 30 and not SENT_END.search(p)
                    and not re.search(r"[\"“”‘’']", p) and not HEAD_WORD.match(p)})
    return {k for k, c in seen.items() if c >= max(3, len(pages) // 10)} | two | alt | \
        {k for k, c in mid.items() if len(k) >= 3 and c >= max(5, len(pages) // 4)}


def _words(para: str) -> list:
    return [k for t in para.split() if len(k := _head_key(t)) >= 3]


def _head_words(pages: list[str]) -> set:
    """Words that keep coming back in short first/last paragraphs: the title and author in a
    running head, however OCR mangled the page number and brackets around them ("[38 కాలిబర్‌ C48)")."""
    seen = Counter()
    for txt in pages:
        paras = _page_paras(txt)
        for para in {paras[j] for j in _edges(paras)}:
            if _head_len_ok(para) and not HEAD_WORD.match(para):
                seen.update(set(_words(para)))
    return {w for w, c in seen.items() if c >= max(3, len(pages) // 10)}


def _mostly_head_words(para: str, head_words: set) -> bool:
    w = _words(para)
    return bool(w) and sum(x in head_words for x in w) * 2 >= len(w)


def _head_first(para: str) -> str:
    """Title word of a short "title + page number" line: OCR misreads the number as letters
    ("మాయ డే", "మాయ ర్‌1"), so the whole line no longer repeats but its first word does."""
    toks = para.split()
    return "#" + _head_key(toks[0]) if 2 <= len(toks) <= 3 and len(para) <= 25 and len(toks[-1]) <= 4 else ""


def _head_key(text: str) -> str:
    # letters and vowel signs only: \W would strip Telugu/Hindi vowel signs and shrink the key
    return "".join(c for c in text if c.isalpha() or unicodedata.category(c) in ("Mn", "Mc")).lower()


def _ornament(text: str) -> bool:
    """A dingbat scene break OCR'd as letters: "రె రె ర రె ర", "ష్‌ ష్‌ ష్‌"."""
    toks = text.split()  # ponytail: no Latin letters, so "No, no, no." dialogue never matches
    return (len(toks) >= 4 and all(len(t) <= 3 for t in toks) and len(set(toks)) <= 3
            and not any(c.isascii() and c.isalpha() for c in text))


NUMBERED = re.compile(r"^([0-9]{1,3})[.)]\s+\S.{0,38}(?<![0-9])$")  # "23. ఆ కిటికీ"; "01. గతం 18" is a contents line


def _caps_head(text: str) -> bool:
    """ALL CAPS short line = heading, but only for Latin text: Telugu has no case, so one stray
    Latin capital in it made the whole line "upper" and a heading (11-10)."""
    letters = [c for c in text if c.isalpha()]
    latin = [c for c in letters if c.isascii()]
    # ponytail: one letter is a drop cap ("T" of "THEY") or a stray quote ("I'"), not a heading,
    # unless it is the chapter numeral itself (11-21). Two-letter caps words were never headings either
    if len(letters) < 3 and not re.fullmatch(r"[IVXLC]{1,4}\.?", text):
        return False  # also "TA", "TH": faint pen-ink edges left after the ink is painted out
    return bool(letters) and len(latin) >= 0.8 * len(letters) and text.isupper() and len(text) <= 60


def _drop_caps(paras: list[str], running=lambda q: False) -> list[str]:
    """Glue a drop cap OCR'd as its own paragraph back onto its word: "T" + "HEY were" -> "THEY were".

    ponytail: Drive OCR puts the big first letter of a chapter on its own line, before or after the
    chapter numeral ("Q", "III", "UESTION and answer", 11-21). A lone I, V or X at the top of the page
    followed by a word is the numeral, not a drop cap ("I", "UR boy")."""
    out, i = [], 0
    while i < len(paras):
        p = paras[i]
        # ponytail: "95" / "TALES OF TERROR" over "V" is still the top of the page: "V" + "AT the time"
        # came out "VAT the time" and "I" + "ALTHOUGH" "IALTHOUGH" (Tales of Terror, 11-24)
        # ponytail: the story's title (and a "(To June)" dedication) above the numeral is still the top:
        # "A LITTLE GHOST" / "I" / "GHOSTS? I looked" came out "IGHOSTS?" (Century of Creepy Stories, 12-02)
        # A page that opens with a title line is a story's first page, so a quote under the title
        # ("THE DUENNA" / "Que vous me coutez cher..." / "I" / "LAURA DELACOURT") keeps it the top too.
        caps = lambda q: len(q) <= 60 and any(c.isalpha() for c in q) and not any(c.islower() for c in q)
        lead = [q for q in out if not (FOLIO.fullmatch(q) or running(q))]
        top = all(FOLIO.fullmatch(q) or running(q) or re.fullmatch(r"\(.{1,40}\)", q) or caps(q) for q in out) \
            or bool(lead) and caps(lead[0])
        if re.fullmatch(r"[A-Z]", p) and not (p in "IVX" and top and i + 1 < len(paras)
                                               and re.match(r"[A-Z]{2,}\b", paras[i + 1])):
            # (a lone I/V/X first on the page before a CAPS word: the numeral)
            # ponytail: the letter's word starts lowercase ("he hum") or in small caps ("HEY were");
            # a line all in capitals is the chapter title. Signal to Noise (11-23): "T", "2",
            # "JACKKNIFED", "he hum of the taxi" came out "TJACKKNIFED" and "he hum".
            titled = False  # an all-caps title line sits between the letter and its word
            for j in (i + 1, i + 2, i + 3):
                q = paras[j] if j < len(paras) else ""
                opener = re.match(r"[A-Z]{2,}\b", q) and any(c.islower() for c in q) \
                    or titled and q[:1].islower()
                if q and (opener or running(q) and re.match(r"[A-Z]{2,}\b", q)) and not FOLIO.fullmatch(q):
                    # (a stray letter beside a running head goes with it, as before: Jon's "G" + "CHAPTER 1")
                    paras = paras[:j] + [p + paras[j]] + paras[j + 1:]
                    _dc_note(paras[j])
                    p = None
                    break
                if FOLIO.fullmatch(q) or re.fullmatch(r"[IVXLC]+|\d{1,3}", q):
                    continue  # the chapter number
                if len(q) <= 60 and any(c.isalpha() for c in q) and not any(c.islower() for c in q) \
                        and not running(q):  # a running head ("PRIVATE GASPARD") is no chapter title
                    titled = True
                    continue
                break  # anything else: the letter is not this chapter's drop cap
            if p is None:
                i += 1
                continue
        out.append(p)
        i += 1
    return out


def _story_numbers(pages: list[str]) -> bool:
    """A story collection: 3+ short paragraphs like "23. ఆ కిటికీ" with different numbers."""
    nums = {m.group(1) for txt in pages for para in _page_paras(txt) if (m := NUMBERED.match(para))}
    return len(nums) >= 3


SIGNATURE = re.compile(r"[A-Z]\d?\*?")


def _drop_signatures(pages: list[str]) -> list[str]:
    """Pages without the printer's sheet letter at their foot ("B", "B*", "C 2").

    ponytail: old books letter the first page of each sheet; the scan read keeps it as the page's
    last line, so it stood alone in the text ("D*") or, once the paragraph went on across the page,
    glued to it: "B the collar of his coat" (Century of Creepy Stories, 36 marks, 12-05). A bare
    I, V or X can be a section number that starts the next page's story, so it only goes when the
    next page carries on mid-sentence."""
    out = list(pages)
    for i, txt in enumerate(pages):
        paras = _page_paras(txt)
        if len(paras) < 2 or not SIGNATURE.fullmatch(paras[-1]) or len(txt.split()) < 80 and "*" not in paras[-1]:
            continue  # a starred letter ("D*") is a sheet mark even under a short author's note
        if paras[-1] in "IVX":
            nxt = next((q for q in _page_paras(pages[i + 1]) if not FOLIO.fullmatch(q) and len(q) > 50), "") \
                if i + 1 < len(pages) else ""
            if not nxt[:1].islower():
                continue
        cut = txt.rstrip()
        cut = cut[: len(cut) - len(paras[-1])].rstrip()
        if re.fullmatch(r"\d{1,4}", paras[-2]):  # the page number printed beside it ("137", "2")
            cut = cut[: len(cut) - len(paras[-2])].rstrip()
        out[i] = cut
    return out


# ---- Arabic books (r/Onyx_Boox u/Needo76, 12-14, a 641-page Ottoman history) ----------------------------
# ponytail: Drive reads Arabic letters, digits and commas right but lifts words out of justified lines
# ("مجموعةً الأسباب" + a lone "من" further down: 1,092 such pieces on 469 of 641 pages). Tesseract keeps
# every word in its line but misreads letters ("»" for "،", "475ه" for "٤٦٥هـ"). Both read the page
# picture; _merge_rtl keeps Tesseract's order and paragraphs and Drive's words. No dictionary.
_AR_MARKS = re.compile(r"[ً-ٰٟـ‎‏‌‍]")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_AR_LETTER = re.compile(r"[ء-ي]")
_AR_JUNK = re.compile(r"[6*·|•©]+")  # Drive's reading of ornaments and rules


def _ar_norm(t: str) -> str:
    t = _AR_MARKS.sub("", t).translate(_AR_DIGITS)
    t = re.sub("[أإآٱ]", "ا", t)
    return t.replace("ى", "ي").replace("ة", "ه").replace("ک", "ك").replace("ی", "ي")


def _merge_rtl(tess: str, drive: str) -> str:
    """One page: Tesseract's word order and paragraphs, spelled with Drive's words."""
    T, breaks = [], set()
    for p in re.split(r"\n\s*\n", tess or ""):
        if p.split():
            if T:
                breaks.add(len(T))
            T += p.split()
    D = (drive or "").split()
    if not T or not D:
        return drive or tess
    tn, dn = [_ar_norm(x) for x in T], [_ar_norm(x) for x in D]
    pair = {}  # Tesseract word -> Drive word
    for op, i1, i2, j1, j2 in SequenceMatcher(None, tn, dn, autojunk=False).get_opcodes():
        if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
            pair.update({i1 + k: j1 + k for k in range(i2 - i1)})
        elif op == "replace" and abs((i2 - i1) - (j2 - j1)) <= 1:
            for k in range(i2 - i1):  # one word split or joined: pair the close ones
                j = j1 + min(k, j2 - j1 - 1)
                if SequenceMatcher(None, tn[i1 + k], dn[j]).ratio() >= 0.5:
                    pair[i1 + k] = j
    used = set(pair.values())
    for i in range(len(T)):  # a word Drive lifted out of its line: found anywhere on the page
        if i in pair or not _AR_LETTER.search(tn[i]):
            continue
        best, bj = 0.0, None
        for j in range(len(D)):
            if j not in used and _AR_LETTER.search(dn[j]):
                r = SequenceMatcher(None, tn[i], dn[j]).ratio()
                if r > best:
                    best, bj = r, j
        if bj is not None and best >= 0.75:
            pair[i] = bj
            used.add(bj)
    for i in range(len(T)):  # short words left over ("مں" for "من"): one letter off is a match
        if i in pair or not _AR_LETTER.search(tn[i]) or len(tn[i]) > 3:
            continue
        bj = next((j for j in range(len(D)) if j not in used and len(dn[j]) <= 3 and _AR_LETTER.search(dn[j])
                   and SequenceMatcher(None, tn[i], dn[j]).ratio() >= 0.5), None)
        if bj is not None:
            pair[i] = bj
            used.add(bj)
    for i in range(len(T)):  # Tesseract's "»" takes Drive's mark between the same two words
        if i in pair or _AR_LETTER.search(tn[i]):
            continue
        lo = next((pair[k] for k in range(i - 1, -1, -1) if k in pair), -1)
        hi = next((pair[k] for k in range(i + 1, len(T)) if k in pair), len(D))
        cand = [j for j in range(lo + 1, hi) if j not in used and not _AR_LETTER.search(dn[j])]
        if cand:
            pair[i] = cand[0]
            used.add(cand[0])
    # a Tesseract word with no Drive partner is a misread ("م م", "570ه", "©") unless a whole stretch is
    # unpaired: there Drive skipped a block and Tesseract's reading is all there is
    keep, run = set(), []
    for i in range(len(T) + 1):
        if i < len(T) and i not in pair:
            run.append(i)
            continue
        if sum(bool(_AR_LETTER.search(tn[k])) for k in run) >= 6:
            keep.update(run)
        run = []
    def word(i):
        if i not in pair:
            return T[i]
        d = D[pair[i]]
        # Drive reads the Arabic comma "،" as "6" now and then; Tesseract saw a mark there ("»", "،")
        return "،" if d == "6" and not re.search(r"[\w]", T[i]) else d
    out = [(i, 0, word(i)) for i in range(len(T)) if i in pair or i in keep]
    tseen, t_of = set(tn), {j: i for i, j in pair.items()}
    for j in range(len(D)):
        if j in used or _AR_JUNK.fullmatch(D[j]) or re.fullmatch(r"[(\[]?[0-9]{1,2}[)\]]?\.?", D[j]):
            continue
        # a word only Drive read: before the next word Drive read beside it, else after the one before
        nxt = next((t_of[k] for k in range(j + 1, min(j + 3, len(D))) if k in t_of), None)
        if nxt is not None:
            out.append((nxt, -1 + j * 1e-6, D[j]))
        else:
            out.append((next((t_of[k] for k in range(j - 1, -1, -1) if k in t_of), -1), 1 + j * 1e-6, D[j]))
    out.sort(key=lambda x: (x[0], x[1]))
    paras, cur, last = [], [], -1
    for pos, _, tok in out:
        if cur and any(last < b <= pos for b in breaks):
            paras.append(" ".join(cur))
            cur = []
        cur.append(tok)
        last = pos
    if cur:
        paras.append(" ".join(cur))
    return "\n\n".join(paras)


_AR_ORDINAL_HEAD = re.compile(
    r"((?:أولاً|أولا|ثانياً|ثانيا|ثالثاً|ثالثا|رابعاً|رابعا|خامساً|خامسا|سادساً|سادسا|سابعاً|سابعا|ثامناً|ثامنا|تاسعاً|تاسعا"
    r"|عاشراً|عاشرا|(?:ال)?حادي عشر|(?:ال)?ثاني عشر|(?:ال)?ثالث عشر|(?:ال)?رابع عشر|(?:ال)?خامس عشر)\s*[:：]\s*"
    r"[^:：]{3,80}?\s*[:：])(\s*\S.*)?$")
_AR_FOLIO = re.compile(r"[\d٠-٩۰-۹]{1,4}")
_AR_NOTE = re.compile(r"^[(（]\s*[\d٠-٩۰-۹]{1,3}\s*[)）]")
_AR_NOTE_START = re.compile(r"^[\s(0)،,.\-]*[(（]\s*[\d٠-٩۰-۹]{1,3}\s*[)）]\s*\S")
_AR_SECTION = re.compile(r"^المبحث\s+\S+$")
_AR_END = re.compile(r"[.!؟?:»\")\]]\s*$")


def _ar_paras(t: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", t or "") if p.strip()]


def _ar_drop_tokens(text: str, words: list[str]) -> str:
    """text without its first run of these words (a heading or running head at the page top)."""
    want = [_ar_norm(w) for w in words if _AR_LETTER.search(w)]
    toks = text.split()
    k, n = 0, 0
    while k < len(toks) and n < len(want) and k < len(want) + 4:
        if _ar_norm(toks[k]) == want[n]:
            n += 1
        elif n or _AR_LETTER.search(toks[k]):
            if n == 0 and k >= 2:
                break
        k += 1
    if n < max(1, len(want) - 1):
        return text
    rest = " ".join(toks[k:])
    return re.sub(r"^[\s\d٠-٩۰-۹:،,.]+(?=\S)", "", rest) if rest else ""


def _ar_split_notes(text: str) -> list[str]:
    """"(۱) انظر ... (۲) انظر ..." -> one note each, cut where the next number follows the last."""
    parts = re.split(r"(?=[(（]\s*[\d٠-٩۰-۹]{1,3}\s*[)）])", text)
    out, last = [], 0
    for p in parts:
        m = _AR_NOTE.match(p.strip())
        n = int(re.sub(r"\D", "", m.group(0).translate(_AR_DIGITS))) if m else None
        if out and (n is None or n != last + 1):
            out[-1] += p  # the text's own spacing: "ص(١٠٦)" stays as printed
        elif p.strip():
            out.append(p)
        if n is not None and (not out or out[-1].startswith(p.strip())):
            last = n
    return [o.strip() for o in out if _AR_LETTER.search(o)]


_AR_INDEX = "\0index"


def _ar_head_key(t: str) -> str:
    return _ar_norm(re.sub(r"[\d٠-٩۰-۹\s:،,.]+", "", t))


def _same_ar_head(a: str, b: str) -> bool:
    ch = re.compile(r"^(الفصل|الباب)(\S{3,7}?)(?=[^\s])")
    ma, mb = re.match(r"^(الفصل|الباب)(الاول|الثاني|الثالث|الرابع|الخامس|السادس|السابع|الثامن|التاسع|العاشر)", a), \
        re.match(r"^(الفصل|الباب)(الاول|الثاني|الثالث|الرابع|الخامس|السادس|السابع|الثامن|التاسع|العاشر)", b)
    if ma or mb:
        return bool(ma and mb) and ma.group(0) == mb.group(0)
    return SequenceMatcher(None, a, b).ratio() >= 0.8


def _ar_cut_sections(body: list, heads: list, top_ok=lambda h: False) -> list:
    """Paragraphs with each section heading ("المبحث الثاني" + its title) cut out as ("s2", label),
    found across paragraph breaks; Tesseract often glues the heading to the line before or after."""
    toks = []  # (paragraph no, word)
    for k, p in enumerate(body):
        toks += [(k, w) for w in p.split()]
    cuts = []  # (start, end, label)
    for h, t, *kind in heads:
        kind = kind[0] if kind else "s2"
        label = (f"{h}: {t}" if t else h) if kind == "s2" else re.sub(r"\s*[:：]\s*$", "", h)
        hk, tk = [_ar_norm(w) for w in h.split()], [_ar_norm(w) for w in t.split()]
        nt = [_ar_norm(w) for _, w in toks]
        at = next((s for s in range(len(nt)) if nt[s:s + len(hk)] == hk
                   and not any(a <= s < b for a, b, _ in cuts)), None)
        if at is None:
            if not top_ok(h):
                continue
            at = 0  # Tesseract missed the heading; Drive has it at the page top
            end = 0
            while end < len(nt) and end < len(tk) and SequenceMatcher(None, nt[end], tk[end]).ratio() >= 0.6:
                end += 1
            cuts.append((at, end, (kind, label)))
            continue
        end = at + len(hk)
        m = 0
        while m < len(tk) and end < len(nt) and SequenceMatcher(None, nt[end], tk[m]).ratio() >= 0.6:
            end, m = end + 1, m + 1
        cuts.append((at, end, (kind, label)))
    if not cuts:
        return body
    out, cur, last_k = [], [], None
    pos = 0
    cuts.sort()
    for s, e, label in cuts + [(len(toks), len(toks), None)]:
        for k, w in toks[pos:s]:
            if cur and k != last_k:
                out.append(" ".join(cur))
                cur = []
            cur.append(w)
            last_k = k
        if cur:
            out.append(" ".join(cur))
            cur = []
        if label:
            out.append(label)
        pos, last_k = e, None
    return out


def _ar_strip_run(body: list, words: list[str], within: int = 40) -> list:
    """Paragraphs without the first run of these words in their first `within` words (a running head,
    an opener's title), found loosely and across paragraph breaks, with a page number beside it."""
    want = [_ar_norm(w) for w in words if _AR_LETTER.search(w)]
    toks = [(k, w) for k, p in enumerate(body) if isinstance(p, str) for w in p.split()]
    if not want or not toks:
        return body
    nt = [_ar_norm(w) for _, w in toks]
    best = None
    for s0 in range(min(within, len(nt))):
        i, j, skips = s0, 0, 0
        while j < len(want) and i < len(nt):
            if SequenceMatcher(None, nt[i], want[j]).ratio() >= 0.8:
                i, j = i + 1, j + 1
            elif i > s0 and not _AR_LETTER.search(nt[i]):
                i += 1  # a page number or mark inside the run
            elif i > s0 and skips == 0 and len(want) >= 4:
                j, skips = j + 1, 1  # one word of a long run misread
            else:
                break
        if j == len(want) and i > s0:
            best = (s0, i, j)
            break
    if not best:
        return body
    a, b, _ = best
    if a and _AR_FOLIO.fullmatch(toks[a - 1][1]):
        a -= 1
    if b < len(toks) and _AR_FOLIO.fullmatch(toks[b][1]):
        b += 1
    keep = toks[:a] + toks[b:]
    out = [p for p in body if not isinstance(p, str)]
    if out:
        return body  # headings already placed: leave it (only called before sections are cut)
    paras = {}
    for k, w in keep:
        paras.setdefault(k, []).append(w)
    return [" ".join(paras[k]) for k in sorted(paras)]


def arabic_chapters(pages: list[str], drive: dict | None = None, figures: dict | None = None) -> list:
    """Merged Arabic page texts -> (kind, text) chapters. drive: {page: Drive's own text}, whose lines
    keep the page layout: the running head first, the page number, then the body.

    ponytail (Needo76 12-14): the odd-page running head names the chapter ("الفصل الأوّل: جذور الأتراك
    وأصولهم", "المدخل", "نتائج البحث"), the even one the book. A chapter opens on the page before its head
    first shows (the opener page has none) and takes the head as its title; "المبحث الأول" + the line
    under it is a section in the contents; "(۱) انظر ..." paragraphs at the page foot are its notes."""
    drive = drive or {}
    n = len(pages)
    lines = {i: _ar_paras(drive[i]) for i in drive if drive[i]}
    raw, folio = {}, set()  # page -> its top line, page number taken off; pages whose head sits by a number
    for i, ls in lines.items():
        top = ls[1:2] if ls and _AR_FOLIO.fullmatch(ls[0]) else ls[:1]  # even pages: the number first
        if top and len(top[0]) <= 70 and len(_AR_LETTER.findall(top[0])) >= 4 \
                and not re.fullmatch(r"(الفصل|الباب)\s+\S+", top[0].strip()):  # an opener's "الفصل الخامس"
            raw[i] = re.sub(r"^\s*[\d٠-٩۰-۹]+\s*|\s*[\d٠-٩۰-۹]+\s*$", "", top[0]).strip()
            if raw[i] != top[0].strip() or any(_AR_FOLIO.fullmatch(l) for l in ls[:3]):
                folio.add(i)
    first = Counter(_ar_head_key(t) for t in raw.values())
    # one running head read several ways ("الفصل الثالث : ..." / "الفصل الثالث: ... وفتح") is one head
    rep = {}
    for k, _ in first.most_common():
        rep[k] = next((r for r in set(rep.values()) if _same_ar_head(k, r)), k)
    count = Counter()
    for k, c in first.items():
        count[rep[k]] += c
    heads = {k for k, c in count.items() if c >= 3}
    # the book's title heads the most pages; a "الفصل ..." head never is it (ties fell to set order)
    book_head = max(sorted(heads), key=lambda k: (count[k], not re.match(r"(الفصل|الباب)", k))) if heads else ""
    page_head = {i: rep[_ar_head_key(t)] for i, t in raw.items() if rep[_ar_head_key(t)] in heads}
    spell = {}
    for k in heads:  # the head's most common reading is its title
        spell[k] = Counter(raw[i] for i in raw if page_head.get(i) == k).most_common(1)[0][0]
    head_words = [spell[k].split() for k in heads]  # every running head, as printed
    starts = {}  # page -> chapter title
    # a chapter's opener page says "الفصل الثالث" over its title, near the top, with no running head
    for i, ls in lines.items():
        if i in page_head:
            continue
        for k, l in enumerate(ls[:3]):
            if re.match(r"فهرس", l.strip()) and len(l) <= 30 and i >= 0.9 * n:
                starts[i] = _AR_INDEX  # the printed contents at the back, page numbers and all
                break
            if re.fullmatch(r"(الفصل|الباب)\s+\S+", l.strip()):
                t = ls[k + 1].strip() if k + 1 < len(ls) and len(ls[k + 1]) <= 70 else ""
                starts[i] = f"{l.strip()}: {t}" if t else l.strip()
                break
    seen = set()
    for i in range(n):
        k = page_head.get(i)
        if not k or k == book_head or k in seen:
            continue
        seen.add(k)
        s = i
        for p in range(i - 1, max(-1, i - 4) if i in folio else i, -1):  # back to the opener, which has no head
            if page_head.get(p, book_head) != book_head:
                break
            if p not in page_head or p in starts:
                s = p
                break
        near = [p for p in range(s - 3, s + 1) if p in starts]
        if near:
            op = starts[near[0]]
            if op != _AR_INDEX and len(_ar_head_key(spell[k])) > len(_ar_head_key(op)):
                starts[near[0]] = spell[k]  # the opener's title ran onto a second line; the head has it all
        else:
            starts[s] = spell[k]
    chapters, cur, notes = [], [], []

    def flush():
        if cur or notes:
            chapters.append(cur + [("note", t) for t in notes])
        cur.clear()
        notes.clear()

    for i in range(n):
        if starts.get(i) == _AR_INDEX:
            break  # the EPUB has its own contents; the printed one is page numbers
        if i in starts:
            flush()
            cur.append(("h1", starts[i]))
        for fig in (figures[i] if isinstance(figures[i], list) else [figures[i]]) if figures and i in figures else []:
            if fig:
                cur.append(("img", (fig, "")))
        paras = _ar_paras(FIG_MARK.sub("", pages[i]))
        ls = lines.get(i, [])
        # headings: Drive's short lines at the opener's top, and "المبحث الأول" + its title line
        heads_here = []
        for k, l in enumerate(ls):
            if _AR_SECTION.match(l) and len(l) <= 30:
                nxt = ls[k + 1] if k + 1 < len(ls) and len(ls[k + 1]) <= 70 and not _AR_SECTION.match(ls[k + 1]) else ""
                heads_here.append((l, nxt))
            # ponytail (Needo76 12-15): "ثانياً : نظام الملك :" subheads, by ordinal word not number; on
            # their own line, or run in with the text ("رابعاً : عزل قائد الأسطول : بعد هذه المعركة ...")
            m = _AR_ORDINAL_HEAD.match(l.strip())
            if m and (len(l.strip()) <= 90 or m.group(2)):
                heads_here.append((m.group(1) if m.group(2) else l.strip(), "", "s3"))
        if i in starts:  # the opener's own title ("الفصل الأول" / "جذور الأتراك وأصولهم"), on one line or more
            full = starts[i].replace(":", " ").split()
            m = re.match(r"((?:الفصل|الباب)\s+\S+)\s*:?\s*(.*)", starts[i])
            runs = [(full, 12)] + ([(m.group(1).split(), 6), (m.group(2).split(), 6)] if m and m.group(2) else [])
            for words, within in runs:
                cut = [p for p in _ar_strip_run(paras, words, within) if p]
                if cut != paras:
                    paras = cut
                    if words is full:
                        break
        for hw in head_words:  # the running head and its page number, wherever the readers put it
            paras = _ar_strip_run(paras, hw, 12)
        paras = [p for p in paras if p and not _AR_FOLIO.fullmatch(p)]
        # the page's notes: from the foot up, paragraphs that open on a note number or are made of the
        # words Drive read under the rule ("(۱) انظر ..." to the page end)
        dl = ls[next((k for k in range(len(ls)) if _AR_NOTE.match(ls[k]) and k > 1), len(ls)):]
        note_words = Counter(_ar_norm(w) for l in dl for w in l.split())
        body, foot = paras, []
        while len(body) > 1:
            w = [_ar_norm(x) for x in body[-1].split()]
            if len(w) > 45:
                break  # a note is a line or two; a page of text after a stray "(1)" is the body
            if _AR_NOTE_START.match(body[-1]) or (w and sum(note_words[x] > 0 for x in w) >= 0.6 * len(w)):
                foot.insert(0, body.pop())
            else:
                break
        body = _ar_cut_sections(body, heads_here, lambda h: h in [l.strip() for l in ls[:4]])
        for k, p in enumerate(body):
            if isinstance(p, tuple):
                cur.extend(("note", t) for t in notes)
                notes.clear()
                cur.append(p)
                continue
            if k == 0 and cur and cur[-1][0] == "p" and not _AR_END.search(cur[-1][1]):
                cur[-1] = ("p", cur[-1][1] + " " + p)  # a paragraph carried over the page
            else:
                cur.extend(("note", t) for t in notes)  # the last page's notes, once its paragraph ends
                notes.clear()
                cur.append(("p", p))
        for f in foot:
            notes.extend(_ar_split_notes(f))
    flush()
    return [c for c in chapters if any(k in ("p", "s2", "note") for k, _ in c)] or [[("p", "")]]


_SUP = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_NOTE_START = re.compile(r"([0-9⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})\s+(?=\S)")


_FIG_CAPTION = re.compile(r"(?:fig(?:ure|\.)?\s*)?\d{1,3}\.\s+\S.*[a-záéíóúñàèòüç].*")


def _drop_pic_labels(paras: list[str]) -> list[str]:
    """A picture page's paragraphs without the lettering inside the picture: short caps lines right
    over its caption ("AVDITYS" / "TRYXAPERAVDIT V" / "3. Georg Pencz, Los cinco sentidos").

    ponytail (Esteban 12-16, El mundo en el oído): the page image is read with its pictures painted
    out (_blank_pics), but a label strip just outside the picture's box was still read, and a caps
    line opened a chapter ("LIBER.X. TRAGIL DE POTENTIS"). The page's first line is never taken."""
    label = lambda q: len(q) <= 50 and len(q.split()) <= 6 and not re.search(r"[a-záéíóúñàèòüç]", q) \
        and len(re.findall(r"[A-ZÁÉÍÓÚÑ]", q)) >= 2 and not FOLIO.fullmatch(q)
    drop = set()
    for j, q in enumerate(paras):
        if _FIG_CAPTION.fullmatch(q) and len(q) <= 200:
            k = j - 1
            while k >= 1 and label(paras[k]):
                drop.add(k)
                k -= 1
    return [q for j, q in enumerate(paras) if j not in drop]


def _page_notes(paras: list[str], last: int = 0) -> tuple[list[str], list[str]]:
    """(body, notes) of one scan page: the paragraphs at its foot that open on a note number whose
    marker sits glued to a word above ("diligencia».7", "Apolodoro8", "ātman.⁹"). Markers of the notes
    taken are raised in the body; the notes read "7 Iconologia ...".

    ponytail (Esteban 12-16, El mundo en el oído): the text path moved footnotes to the chapter's end,
    scans kept them where Drive read them, so every page's notes stood in the prose between two halves
    of a sentence. The FAQ promised "Footnotes move to the end of their chapter" for every book."""
    end = len(paras)
    while end and FOLIO.fullmatch(paras[end - 1]):
        end -= 1
    k, nums = end, []
    # (Esteban 12-16) Drive drops the raised markers from the prose ("«nosotros».", no 2), so no marker
    # vouches for "2 Aurora IV, 250." / "3 El origen musical ...". Notes numbered on from the book's
    # last note (13 on one page, 14 the next) are notes all the same; a list ("1 cup flour", "2 eggs")
    # in a book with no note yet is not.
    run = end
    while run > 1 and _NOTE_START.match(paras[run - 1]):
        run -= 1
    seq = [int(_NOTE_START.match(q).group(1).translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")))
           for q in paras[run:end]]
    # (Snail 12-18) Drive dropped a digit of one note number ("26" for 268 after 266, 267): a number the next one in the
    # run starts with is that number, so the page's notes are not all left in the prose for it
    for x in range(1, len(seq)):
        # ... or a number between N and N+2 ("33", "14", "35": 34), or its last digit lost at the foot ("47", "4": 48)
        mid = x + 1 < len(seq) and seq[x + 1] == seq[x - 1] + 2
        if seq[x] != seq[x - 1] + 1 and (mid or str(seq[x - 1] + 1).startswith(str(seq[x])) and seq[x - 1] >= 9):
            seq[x] = seq[x - 1] + 1
            paras = paras[:run + x] + [f"{seq[x]} " + paras[run + x][_NOTE_START.match(paras[run + x]).end():]] + paras[run + x + 1:]
    above_all = " ".join(paras[:run])
    marked = sum(bool(re.search(r"(?<=[^\s\d⁰¹²³⁴⁵⁶⁷⁸⁹])(?:%d|%s)(?![0-9⁰¹²³⁴⁵⁶⁷⁸⁹])" % (n, str(n).translate(_SUP)), above_all))
                 for n in seq)
    if last and seq and seq[0] in (last + 1, last + 2, last + 3) and all(b == a + 1 for a, b in zip(seq, seq[1:])):
        k, nums = run, [str(n) for n in reversed(seq)]
    elif len(seq) >= 2 and all(0 < b - a <= 2 for a, b in zip(seq, seq[1:])) and 2 * marked >= len(seq):
        # (Snail 12-18) a run of notes numbered on (one number misread or glued into the note above), half or more
        # of their markers found in the text: the page's notes, even where Drive lost one marker
        k, nums = run, [str(n) for n in reversed(seq)]
    else:
        while k > 1:
            m = _NOTE_START.match(paras[k - 1])
            if not m:
                break
            n = m.group(1).translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789"))
            above = " ".join(paras[:k - 1])
            if not re.search(r"(?<=[^\s\d⁰¹²³⁴⁵⁶⁷⁸⁹])(?:%s|%s)(?![0-9⁰¹²³⁴⁵⁶⁷⁸⁹])" % (n, n.translate(_SUP)), above) \
                    and not (nums and int(n) == int(nums[-1]) - 1 and k - 2 >= 0 and _NOTE_START.match(paras[k - 2])):
                # (Snail 12-18) one marker Drive dropped, between notes whose markers it read: still a note
                break
            nums.append(n)
            k -= 1
    body = paras[:k]
    # (Snail 12-18) a page of notes only, numbered on from the last page's: notes, though no text sits above them
    numbered_on = bool(last) and k == run and bool(seq) and seq[0] in (last + 1, last + 2, last + 3)
    if k == end or len(" ".join(body).split()) < 20 and not numbered_on:
        return paras, []
    notes = [p[_NOTE_START.match(p).end():] for p in paras[k:end]]
    notes = [f"{n} {t}" for n, t in zip(reversed(nums), notes)]
    for n in nums:
        body = [re.sub(r"(?<=[^\s\d⁰¹²³⁴⁵⁶⁷⁸⁹])%s(?![0-9⁰¹²³⁴⁵⁶⁷⁸⁹])" % n, n.translate(_SUP), q) for q in body]
    return body + paras[end:], notes


NUM_HEAD = re.compile(r"(\d{1,4})\s+(\D{3,60}?)|(\D{3,60}?)\s+(\d{1,4})")


def _spread_heads(pages: list[str]):
    """Keys (and printed words) of numbered running heads that head many pages: "6 Palaephatus, Peri Apiston"."""
    seen, shape = Counter(), {}
    for txt in pages:
        for q in set(_page_paras(txt)):
            m = NUM_HEAD.fullmatch(q)
            if m:
                k = _head_key(m.group(2) or m.group(3))
                if len(k) >= 6:
                    seen[k] += 1
                    shape[k] = (m.group(2) or m.group(3)).strip()
    return {k for k, c in seen.items() if c >= max(5, len(pages) // 5)}, shape


def _split_spreads(pages: list[str]):
    """A book scanned open, read as one text per shot: (page texts, index of the shot each came from).

    ponytail (Lowe 12-18, Stern's Palaephatus): each 2-page shot read as the left page, then the right one whose
    running head ("Introduction 11") sat mid-text. The left page's notes were mid-text too, so 3 of ~200 notes
    linked. Where a numbered running head that heads many shots opens a later paragraph, the right page starts"""
    keys, shape = _spread_heads(pages)
    if not keys:
        return pages, list(range(len(pages)))
    lead = re.compile(r"(?:\d{1,4}\s+)?(" + "|".join(re.escape(shape[k]) for k in keys) + r")(?:\s+\d{1,4})?\s+(?=\S)")
    out, owner, cut = [], [], 0
    for i, txt in enumerate(pages):
        paras = []
        for q in _page_paras(txt):
            m = lead.match(q)  # "52 Palaephatus, Peri Apiston 21: Daedalus": the head, then a title
            paras += [q[:m.end()].strip(), q[m.end():].strip()] if m and len(q) - m.end() >= 3 else [q]
        js = [j for j, q in enumerate(paras) if 2 <= j <= len(paras) - 2 and (m := NUM_HEAD.fullmatch(q))
              and _head_key(m.group(2) or m.group(3)) in keys]
        if len(js) == 1:
            cut += 1
            out += ["\n\n".join(paras[:js[0]]), "\n\n".join(paras[js[0]:])]
            owner += [i, i]
        else:
            out.append("\n\n".join(paras))
            owner.append(i)
    return (out, owner) if cut >= max(3, len(pages) // 3) else (pages, list(range(len(pages))))


def _numeral_chapters(pages: list[str]) -> dict:
    """{page: chapter number} for a book whose chapters open on their number alone ("2" over the prose).

    ponytail (anotherlevl 12-19, Time Tunnel, 1964 paperback): no chapter has a title, only a big "2" over a
    rule. A lone number is dropped as a page number, so the book had no chapters and the novel ran on under
    the title page and the copyright lines. A page number sits over a running head or counts up page by page;
    chapter numbers go 2, 3, 4 a few pages apart, with prose right under them. The reader missed the "1" on
    the first opener: when the run starts at 2, the last page before it that starts on prose with no head
    while the pages after it carry heads is chapter 1."""
    cands = []
    for i, txt in enumerate(pages):
        paras = _page_paras(txt)
        if not paras or not re.fullmatch(r"\d{1,2}", paras[0]):
            continue
        rest = [q for q in paras[1:] if len(q) > 2]  # a speck read as "1"
        if rest and len(rest[0].split()) >= 8:
            cands.append((i, int(paras[0])))
    best = []
    for s in range(len(cands)):
        run = [cands[s]]
        for c in cands[s + 1:]:
            if c[1] == run[-1][1] + 1 and c[0] - run[-1][0] >= 3:
                run.append(c)
        if len(run) > len(best):
            best = run
    if len(best) < 3 or best[0][1] > 2:
        return {}
    out = dict(best)
    if best[0][1] == 2:
        first = best[0][0]
        starts = [_page_paras(t)[:1] for t in pages]
        prose = lambda k: bool(starts[k]) and len(starts[k][0].split()) >= 8 and starts[k][0][:1].isupper()
        for k in range(first - 1, max(-1, first - 60), -1):
            if prose(k):
                between = range(k + 1, first)
                if len(between) >= 2 and sum(bool(starts[m]) and len(starts[m][0]) <= 40 for m in between) >= 0.6 * len(between):
                    out[k] = 1
                break
    return out


def _settle_feet(ch: list) -> list:
    """A chapter's rows with each page's footnotes ("foot", from under a printed rule) set after the paragraph that
    runs over the page, not inside it; a note running over the page goes on in one piece."""
    if not any(k == "foot" for k, _ in ch):
        return ch
    out, held, open_ = [], [], False
    ended = lambda t: bool(SENT_END.search(t.rstrip("*\u2020 ")))

    def drop():
        out.extend(("foot", t) for t in held)
        held.clear()
    for k, t in ch:
        if k == "foot":
            if held and not ended(held[-1]) and not re.match(r"[*\u2020\u2021]", t):
                held[-1] = _hy_glue(held[-1] + " " + t)
            else:
                held.append(t)
            open_ = bool(out) and out[-1][0] == "p" and not ended(out[-1][1])
            continue
        if held and k == "brk" and not (out and out[-1][0] == "p" and ended(out[-1][1])):
            continue
        if held and open_ and k == "p" and out and out[-1][0] == "p":
            out[-1] = ("p", _hy_glue(out[-1][1] + " " + t))
        else:
            if held and ended(held[-1]):
                drop()
            out.append((k, t))
        open_ = False
        if held and ended(held[-1]) and out[-1][0] == "p" and ended(out[-1][1]):
            drop()
    drop()
    return out


def ocr_chapters(pages: list[str], figures: dict | None = None, toc: dict | None = None, subs: dict | None = None,
                 look: dict | None = None):
    """Tesseract text -> same (kind, text) rows the text path emits. toc: {page index: title}
    from the PDF's own bookmarks, used as chapter breaks when present; subs: {page index: [title]} its
    second level, the sections inside them."""
    subs = {i: [[t, _bm_norm(t), False] for t in ts] for i, ts in (subs or {}).items()}
    look = look or {}
    printed = {i: k["chapter"] for i, k in look.items() if k.get("chapter")} if not toc else {}
    toc = toc or printed  # the printed contents, by its page numbers
    _DROPS.caps = [k["cap"] for _, k in sorted(look.items()) if k.get("cap")]

    fold = str.maketrans("\u0391\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7\u03bf\u03b9\u03bd",
                         "ABEZHIKMNOPTYXoiv")  # (Lowe 12-18) the bookmark "42: \u0399\u03bf" is Greek; the page reads "Io"

    def sub_title(i, para):
        """(title, text before it, text after it) for the second-level bookmark this line prints, used once.
        The page reader may glue the title to the running head ("64 Palaephatus, Peri Apiston 32: The Amazons"),
        to a note above it, or to the text it opens ("A. Primary Works: For classical authors ...")."""
        if len(para) > 600:
            return None
        bare = re.sub(r"[\u00b9\u00b2\u00b3\u2070-\u2079]", "", para).translate(fold)
        n = _bm_norm(bare)
        if len(n) < 2:
            return None
        # (Snail 12-18) the page prints "2. THE RED ARMY UNTIL ...", the outline "1.2.2 The Red Army Until ..." (its
        # number dropped in pdf_subs): the section's own number on the page is no part of the title
        num = re.match(r"\s*(?:[\dIVXl]{1,4}|\([a-z]{1,4}\))[.)]?\s+(?=\S)", bare)
        n2 = _bm_norm(bare[num.end():]) if num else n
        for k in (i, i - 1, i + 1):
            for e in subs.get(k, []):
                if e[2]:
                    continue
                key = _bm_norm(e[0].translate(fold))
                if num and len(key) >= 8 and (n2 == key or len(para) <= 140 and SequenceMatcher(None, n2, key).ratio() >= 0.88):
                    e[2] = True
                    return e[0], "", ""
                if num and len(key) >= 15 and len(n2) > len(key) \
                        and SequenceMatcher(None, n2[:len(key)], key).ratio() >= 0.9:
                    # the heading glued to the words it opens: "9. THE REPULSE OF ... ON Moscow Since the ...";
                    # it ends at the word boundary whose text reads most like the bookmark (its typos too)
                    rest = bare[num.end():]
                    cuts = [m.start() for m in re.finditer(r"\s", rest)] + [len(rest)]
                    best = max(cuts, key=lambda c: SequenceMatcher(None, _bm_norm(rest[:c]), key).ratio())
                    if SequenceMatcher(None, _bm_norm(rest[:best]), key).ratio() >= 0.9:
                        e[2] = True
                        return e[0], "", rest[best:].strip()
                if n == key or len(n) >= 6 and len(para) <= 140 and SequenceMatcher(None, n, key).ratio() >= 0.88:
                    e[2] = True
                    return e[0].translate(fold) if e[0] != e[0].translate(fold) and n == key else e[0], "", ""
                if len(key) < 6:
                    continue
                # letter by letter, anything else between: "The Horn ofAmalthea" is "The Horn of Amalthea" on the page
                gap = r"[\W_\u00b9\u00b2\u00b3\u2070-\u2079]*"
                pat = gap.join(map(re.escape, key))
                src = para.translate(fold)  # (same length as para: the note marks above the title stay on its note)
                m = re.search(rf"(?:^|(?<=\s)){pat}{gap}$", src, re.I) or re.match(rf"{pat}\s*[:.]\s+(?=\S)", src, re.I)
                if m and (m.start() == 0 or m.start() >= 3):
                    e[2] = True
                    return e[0].translate(fold), para[:m.start()].strip(), para[m.end():].strip()
        return None
    spread_heads = _spread_heads(pages)[0]
    pages, owner = _split_spreads(pages)
    if len(owner) != len(set(owner)):  # page indices are now halves: the shot's toc, sections and pictures go on its first
        look = {}
        first = {}
        for k, o in enumerate(owner):
            first.setdefault(o, k)
        toc = {first[o]: t for o, t in (toc or {}).items() if o in first}
        subs = {first[o]: t for o, t in subs.items() if o in first}
        figures = {first[o]: f for o, f in (figures or {}).items() if o in first} or figures and {}
    # (Lowe 12-18) "21: Daedalus", "Pseudo-Palaephatus 46: Hyacinthus": numbered tales inside a chapter. With no
    # bookmarks to name them, three or more such lines with different numbers are the book's sections
    TALE = re.compile(r"(?:[A-Z][\w-]{2,20} )?(\d{1,3}): [A-Z\u0391-\u03a9][^.!?]{1,58}[.]?")
    tales = Counter(m.group(1) for txt in pages for q in _page_paras(txt) if (m := TALE.fullmatch(q)))
    tales = len(tales) >= 3 and not subs
    # ponytail: paragraphs = tesseract blank-line blocks, headings by keyword/CAPS — no layout model needed for prose
    chapters, cur = [], []
    _HY.seen = Counter()
    pages = _drop_signatures(pages)
    heads = _running_heads(pages)
    numchaps = _numeral_chapters(pages) if not toc else {}
    front_end = min(numchaps, default=-1)  # pages before chapter 1: cover lines, blurbs, title and copyright
    folios = {i: int(q) for i, txt in enumerate(pages) for q in _page_paras(txt)[-1:] if re.fullmatch(r"\d{1,4}", q)}
    chapter_heads = _chapter_heads(pages)
    contents = _contents_keys(pages)
    contents_pages = _contents_pages(pages)
    # (K L 12-13) a contents page with no dotted rows ("VI. Summary.", "Appendix 18.1: ...") between two that have
    # them is the contents too; its rows were the book's first chapters
    contents_pages |= {k for a in contents_pages for b in contents_pages if 1 < b - a <= 5
                       and all(k not in contents_pages for k in range(a + 1, b)) for k in range(a + 1, b)}
    groups = _contents_groups(pages)
    head_words = _head_words(pages)
    stories = _story_numbers(pages)
    letters = [c for c in "".join(pages[:: max(1, len(pages) // 40)]) if c.isalpha()]
    # ponytail: in a Telugu magazine the CAPS lines are English ads ("MITSUBISHI PAPER MILLS LTD.", 11-11)
    latin = not letters or sum(c.isascii() for c in letters) >= 0.5 * len(letters)
    # ponytail (ysvsr 11-25, Humourology 1/3): a Telugu story book printed as two-page spreads opens
    # each story mid-page, under the last story's long paragraphs, and every page foot says "story
    # title  page". There the contents entries are taken in printed order: the first line naming the
    # next entry opens it wherever it sits, and a short line naming the open entry is its page foot.
    # Latin books keep the rules above (regression suite); their spreads are split before OCR.
    entries = _contents_entries(pages) if not latin else []
    byl = []
    joins = _contents_entries(pages, byl) if latin and contents else []
    # (Jon 12-11) an edited volume's contents name each essay in full: those words title the chapter, and an
    # entry far out of the contents' order is not it. Other books keep the page's own words (Dream Boats)
    byline_book = bool(byl)
    nxt = 0

    page_notes = []  # this chapter's footnotes so far, set at its end under Notes
    note_last = 0  # the last footnote number taken, so notes that lost their markers still count on

    def flush():
        if cur:
            cur.extend(("fn", t) for t in page_notes)
            page_notes.clear()
            chapters.append(cur.copy())
            cur.clear()

    head_page, title_done, open_title, titles = -1, False, "", []
    index_pages, index_open = _index_pages(pages) if latin else set(), False
    openers, mini_contents = _chapter_openers(pages) if latin else ({}, set())
    chapter_head = None  # the open chapter's running head, "CHAPTER 4: PAYMENT SYSTEMS"
    last_pos = [-1]  # the last contents entry (by its place in the contents) that opened a chapter
    # cut last: everything above reads the heads off the pages as printed
    cut = _split_labels(_drop_page_heads(pages)) if latin else pages
    for i, txt in enumerate(pages):
        if i not in contents_pages and i not in index_pages:
            txt = cut[i]
            if toc and i not in toc and open_title:
                txt = _cut_open_title(txt, open_title)
        if toc and i in toc:
            flush()
            cur.append(("h1", toc[i]))
            open_title = toc[i]
        page_figs = (figures[i] if isinstance(figures[i], list) else [figures[i]]) if figures and i in figures else []
        placed_figs = {int(n) for n in FIG_MARK.findall(txt)}
        if page_figs:
            for n, fig in enumerate(page_figs):
                if n not in placed_figs and fig:
                    cur.append(("img", (fig, "")))
            if not _wordy(FIG_MARK.sub("", txt)) and not (
                    i in look and (look[i]["figs"] or look[i]["styles"]) and look[i]["conf"] >= pagelook.SURE):
                continue  # ponytail: a map or plate OCRs to junk, the picture alone carries it
        # a "CHAPTER 1" running head under the page number is no chapter title either (Jon, 11-23)
        paras = _drop_caps(_page_paras(txt), lambda q: _head_key(q) in heads or _head_first(q) in heads
                           or bool(chapter_heads) and bool(HEAD_WORD.match(q)))
        if toc and i in toc:
            paras = _drop_opening_title(paras, toc[i])
        if subs:
            # (Snail 12-18) "2. ECONOMIC PREPARATIONS FOR THE WAR" / "AGAINST THE SOVIET UNION": a section title set
            # over two lines is one bookmark; join the lines so sub_title sees it whole
            keys = [_bm_norm(e[0]) for k in (i - 1, i, i + 1) for e in subs.get(k, []) if not e[2]]
            j = 0
            while keys and j < len(paras) - 1:
                a, b = paras[j], paras[j + 1]
                if len(a) <= 70 and len(b) <= 90 and a.upper() == a:
                    head = _bm_norm(re.sub(r"^\s*(?:[\dIVXl]{1,4}|\([a-z]{1,4}\))[.)]?\s+", "", a))
                    both = _bm_norm(re.sub(r"^\s*(?:[\dIVXl]{1,4}|\([a-z]{1,4}\))[.)]?\s+", "", a + " " + b))
                    if len(head) >= 6 and any(k.startswith(head) and k != head and both.startswith(k[:len(k) - 2]) for k in keys):
                        paras[j:j + 2] = [a + " " + b]
                j += 1
        if i in numchaps:
            flush()
            cur.append(("h1", str(numchaps[i])))
            head_page, open_title = i, str(numchaps[i])
            titles.append(open_title)
            if paras and paras[0] == str(numchaps[i]):
                paras = paras[1:]
        if i in openers and not isinstance(toc, DeepToc):  # (Snail 12-18) not "PART I was translated by ..."
            # (K L 12-13, Essentials of Treasury Management) each chapter opens on "CHAPTER 14" / "Cash Flow
            # Forecasting" over its own list of sections, which made a chapter of every section line while the
            # 21 chapters never opened. The chapter is a contents entry, its sections nest under it
            flush()
            cur.append(("part", openers[i]))
            head_page, open_title = i, openers[i]
            cw = re.findall(r"[^\W_]+", openers[i])
            chapter_head = re.compile(r"\W*".join(map(re.escape, cw)) + r"\b\W*", re.I) if len(cw) >= 3 else None
            titles.append(openers[i])
            continue
        if i in mini_contents:
            continue  # the opener's list of sections, run over onto the next page
        if i in contents_pages or look.get(i, {}).get("contents"):
            continue  # ponytail: the printed contents page; its "CHAPTER 1 ..." lines became chapters (11-21)
        if i in index_pages:
            # (K L 12-13) "current ratio, 285-286" lines matched contents words and made 17 chapters of the index
            if not index_open and [t for _, t in cur] == ["Index"]:
                index_open = True  # a bookmark on this page has just opened it
            if not index_open:
                flush()
                cur.append(("part", "Index"))
                index_open = True
            for para in paras:
                if not (FOLIO.fullmatch(para) or _head_key(para) in heads or _head_key(para) == "index"):
                    cur.append(("p", para))  # "treasury management. See also ..." is an entry, not the running head
            continue
        paras = _join_title_lines(paras, joins)
        if placed_figs:  # a picture's mark stands alone, whatever was joined to it
            paras = [q for para in paras for q in (x.strip() for x in re.split(r"(⟦fig \d+⟧)", para)) if q]
        if page_figs and latin:
            paras = _drop_pic_labels(paras)
        if latin:
            # (Lowe 12-18) the page reader wrote some markers as plain digits ("excess rain.30 Like"): note 30 at
            # the foot stayed unlinked text. A numbered line in the page's foot whose number is found once, plain,
            # right after a word or stop above it, gets its marker raised first
            # (Snail 12-18) Drive set two notes as one paragraph: "15 KTB OKW i. 423 (...). 16 Halder, Diaries, 987-8"
            split = []
            for q in paras:
                m = re.match(r"(\d{1,3})\s+\S", q)
                while m:
                    nxt = re.search(r"(?<=[.)\]])\s+(%d)\s+(?=[A-Z\u00c0-\u00de])" % (int(m.group(1)) + 1), q)
                    if not nxt or nxt.start() < 8:
                        break
                    split.append(q[:nxt.start()])
                    q = q[nxt.start():].strip()
                    m = re.match(r"(\d{1,3})\s+\S", q)
                split.append(q)
            paras = split
            tail = []
            for q in reversed(paras):
                m = re.match(r"(\d{1,3})\s+\S", q)
                if not m or len(tail) >= 12:
                    break
                tail.append(m.group(1))
            body_n = len(paras) - len(tail)
            for n in tail:
                if any(n.translate(SUP) in q for q in paras[:body_n]):
                    continue
                # (Snail 12-18) also a marker set off by a space ("encirclement. 14 As Halder", "Hitler. 16" at the end)
                # and a raised 1 read as a quote ("possible.'5" for 15)
                odd = rf"|(?<=[^\W\d_][.,;:)])['\u2019]{n[1:]}(?=[\s\u2014]|$)" if len(n) == 2 and n[0] == "1" else ""
                # quote marks too: "Bolshevism'117", "propaganda'. 120"
                before = r"(?<=[^\W\d_][.,;:)\u201d\u2019'\"])|(?<=[.,;:][\u201d\u2019'\"])|(?<=[\u201d\u2019'\"][.,;:])"
                pat = re.compile(rf"(?:{before}|(?<=[^\W\d_]{{2}})){n}(?=[\s\u2014]|$)"
                                 rf"|(?:{before}) {n}(?=\s+[A-Z\u201c\u2018(]|\s*$)" + odd)
                hits = [(k, m) for k, q in enumerate(paras[:body_n]) for m in pat.finditer(q)]
                if len(hits) == 1:
                    k, m = hits[0]
                    paras[k] = paras[k][:m.start()] + n.translate(SUP) + paras[k][m.end():]
            paras, foot = _page_notes(paras, note_last)
            if foot and page_notes:
                # (Snail 12-18) the last page's last note runs on above this page's notes: "factors played a role, ...
                # (Tagebuch (1, 7 July 1941), BA-MA N 22/9); Halder, Diaries, 983" sat in the prose. Lowercase start,
                # right over the notes, citations in it: that note's end
                k = len(paras)
                while k and FOLIO.fullmatch(paras[k - 1]):
                    k -= 1
                q = paras[k - 1] if k > 1 else ""
                cites = len(re.findall(r"\bibid\b|\bBA-MA\b|\bDiar(?:y|ies)\b|\bpp?\. \d|\bn\. \d|\(\d{1,2} \w+\.? \d{4}\)|\bKTB\b"
                                       r"|\b(?:RH|RW|RM|RL) \d", q, re.I))
                if q[:1].islower() and cites >= 2:
                    page_notes[-1] = page_notes[-1] + " " + q
                    paras = paras[:k - 1] + paras[k:]
            page_notes.extend(foot)
            if foot:
                note_last = int(foot[-1].split()[0])
        # ponytail: a title page is short lines only and its title is the running head's words, so
        # "THE FEASTING" was dropped as a head and "DEAD" stood alone (11-21). Heads sit over text.
        edges = _edges(paras) if any(len(p.split()) >= 8 for p in paras) else []
        placed = 0  # text paragraphs already taken from this page
        styles, styled = look.get(i, {}).get("styles", []), set()
        is_head = lambda q: _head_len_ok(q) and (_head_key(q) in heads or _head_first(q) in heads
                                              or _mostly_head_words(q, head_words))
        top = _under_folio(paras, chapter_heads)
        imprint = i < _front(pages) and (any(IMPRINT.search(q) for q in paras)
                                         or bool(paras) and bool(ALSO_BY.match(paras[0])))
        if look and not printed and latin:  # "I" set over "THE WOMAN WITH THE 'OILY EYES'": one title (Tales of Terror)
            for j in range(min(3, len(paras) - 1)):
                nxt_ = j + 2 if paras[j + 1] == GAP and j + 2 < len(paras) else j + 1
                if re.fullmatch(r"[IVXLC]{1,5}\.?|\d{1,2}\.?", paras[j]) and _caps_head(paras[nxt_]):
                    paras[j:nxt_ + 1] = [paras[j] + " " + paras[nxt_]]
                    break
        for j, para in enumerate(paras):
            if chapter_head and HEAD_WORD.match(para):
                # (K L 12-13) "CHAPTER 4: PAYMENT SYSTEMS" over every page of chapter 4 (84 such lines in the book),
                # sometimes glued to the line under it ("CHAPTER 2: LEGAL ... ENVIRONMENT b. Depository ...")
                hm = chapter_head.match(para)
                if hm:
                    para = para[hm.end():].strip()
                    if not para:
                        continue
            fm = FIG_MARK.fullmatch(para)
            if fm:
                if int(fm.group(1)) < len(page_figs) and page_figs[int(fm.group(1))]:
                    cur.append(("img", (page_figs[int(fm.group(1))], "")))  # a formula, table or diagram in place
                continue
            if j <= top:
                continue  # page number(s) + a "CHAPTER 1" running head
            if (head_page == i and len(cur) == 1 and cur[0][0] == "h1" and len(para) <= 80
                    and re.fullmatch(r"(chapter|part|book)\s+[\w.]{1,8}", cur[0][1], re.I)
                    and any(c.isalpha() for c in para) and not HEAD_WORD.match(para)):
                # ponytail: "CHAPTER 1" + its title below: one contents entry. Before the running-head
                # drops: the title is also the right-page head and was dropped here (11-21)
                cur[0] = ("h1", cur[0][1] + " " + para)
                open_title = cur[0][1]
                continue
            # (Lowe 12-18, Stern's Palaephatus) "6 Palaephatus, Peri Apiston" heads every left page, and the words are in
            # the contents too ("D. Palaephatus' Peri Apiston"), so each page's head was a chapter: 40 of 52. With a
            # page number at one end, words that head many pages or name the open chapter are the running head
            numbered = re.fullmatch(r"(\d{1,4})\s+(\D{3,60})|(\D{3,60}?)\s+(\d{1,4})", para) if latin and (
                j in edges or len(para) <= 40) else None  # (Lowe 12-18) "Bibliography 165" mid-spread
            if numbered:
                bare = (numbered.group(2) or numbered.group(3)).strip()
                if not HEAD_WORD.match(numbered.group(0)) or not re.match(r"(chapter|part|book|appendix)\b", bare, re.I):
                    if _head_key(bare) in heads or open_title and _squash(bare) == _squash(open_title) \
                            or any(_squash(bare) == _squash(t) for t in titles):
                        continue
            if tales and latin and TALE.fullmatch(para) and not re.search(r"\d\s*[-\u2013,]\s*\d", para):
                cur.append(("s2", para.rstrip(".")))
                placed += 1
                continue
            if subs and (st := sub_title(i, para)):
                title, before, after = st
                if before and not re.fullmatch(r"\d{1,4}\s+\D{3,60}|\D{3,60}?\s+\d{1,4}", before):
                    cur.append(("p", before))  # a note or sentence above the title (a running head goes)
                cur.append(("s2", title))
                if after:
                    cur.append(("p", after))
                placed += 1
                continue
            # a contents entry that opens a new section is never its own running head
            entry = bool(contents) and (len(para) <= 120 or re.match(r"(chapter|part|appendix)\b.{0,8}: ", para, re.I)) and _in_contents(para, contents) \
                and not _same_title(para, open_title) and all(len(q) <= 50 for q in paras[:j])
            if j in edges and FOLIO.fullmatch(para) and any(
                    0 <= k < len(paras) and is_head(paras[k]) for k in (j - 1, j + 1)):
                continue  # the page number beside the running head; "11" reads as "II" and was a chapter
            if j == 0 and len(paras) > 2 and len(para) <= 50 and not entry and _caps_head(para) \
                    and FOLIO.fullmatch(paras[1]) and not HEAD_WORD.match(para):
                # head first, number after: a chapter opener is the other way round ("2" / "JACKKNIFED")
                # ponytail (davehasl19 12-10, The Haunted Omnibus): "THE HAUNTED OMNIBUS" / "9" heads the
                # pages where a story ends; too few in a book for _running_heads, and a chapter here
                continue
            if j == len(paras) - 1 > 1 and re.fullmatch(r"[IVX]{1,4}", para):
                continue  # the folio "11" read as "II" at the foot of a story's first page
            if re.fullmatch(r"[A-Z0-9|!]{2,4}", para) and i not in folios and i - 1 in folios \
                    and folios.get(i + 1) == folios[i - 1] + 2 and len(str(folios[i - 1] + 1)) == len(para):
                # ponytail (anotherlevl 12-16, Greenblatt p18): the folio "18" read as "IK", set mid-text by the
                # reader; the pages either side say 17 and 19, so this page's number is the misread one
                continue
            if edges and (re.fullmatch(r"[ivxlc]{1,7}", para) and j in (0, len(paras) - 1)
                          or re.fullmatch(r"\d{1,4}", para) and j == len(paras) - 1 > 0):
                # ponytail (12-06, Dream Boats foreword): a roman page number ("vii") at either edge, or a
                # number at the foot, is the folio; it went on the sentence open over the page ("Grow-upvii").
                # Chapter numbers sit at the top in capitals or digits, so those keep the rules above
                continue
            if 0 < j and j in edges and len(para) <= 50 and all(FOLIO.fullmatch(q) for q in paras[:j]) \
                    and any(k in ("p", "h1") and _same_title(para, t) for k, t in cur):
                continue  # "A FOREWORD" under "viii": the section's head on its next page, not a new chapter
            if (j in edges and _head_len_ok(para) and not entry
                    and (_head_key(para) in heads or _head_first(para) in heads
                         or _mostly_head_words(para, head_words))) or _ornament(para):
                continue
            if len(para) <= 30 and _head_key(para) in heads and not entry:
                continue  # ponytail: Drive OCR puts the footer between the columns ("చందమామ", "జూలై 2004", 11-11)
            if para == GAP and look and (not placed or cur and cur[-1][0] == "h1"):
                continue  # the space under the running head, or under the chapter's title
            if para in (SCENE, GAP):
                if cur and cur[-1][0] == "p":  # never twice, never first in a chapter or under a heading
                    cur.append(("brk", para))
                elif cur and cur[-1] == ("brk", GAP) and para == SCENE:
                    cur[-1] = ("brk", SCENE)  # printed stars over a gap: the stars
                continue
            if not any(c.isalpha() for c in para) and not NUM_DATA.search(para):
                continue  # ponytail: "|" and "( |" from column rules and picture borders (11-10)
            if latin and len(para) <= 3 and not any(c.isascii() and c.isalpha() for c in para) \
                    and not NUM_DATA.search(para):
                continue  # ponytail: a cover's ornament read as "盛" in an English book (11-24)
            if byline_book and i == head_page and j <= 4 and len(para) <= 90 and para.upper() == para and len(_squash(para)) >= 6 \
                    and _squash(para) in _squash(open_title) and _squash(para) != _squash(open_title):
                continue  # "BLACK TRANS WOMEN AND THE POLITICS" / "OF DOCUMENTATION": the subtitle, already in it
            if len(para) <= 50 and i != head_page and all(len(q) <= 50 for q in paras[:j]) \
                    and _same_title(para, open_title):
                continue  # under the page number and a figure's labels ("Economic", "(moral)")
            nd = len(re.findall("[\u0966-\u096f\u0c66-\u0c6f\u0be6-\u0bef]", para))
            if nd >= 3 and nd >= 0.1 * len(para.replace(" ", "")):
                continue  # ponytail: books print 0-9; native digits in bulk = a picture or cover OCR'd as text
            st = pagelook.style_of(para, styles, styled) if styles and not (HEAD_WORD.match(para) and not printed) \
                and not (contents and not printed and _in_contents(para, contents)) else None
            if st and not printed and st[0] in ("head", "center") and (latin and _caps_head(_hy_glue(para)) or stories and NUMBERED.match(para)):
                st = None  # no printed contents to go by: "PREFACE." or "1 A PAIR OF JACKS" may open a chapter, decided below
            if st:
                # (anotherlevl 12-23, Silver) "large fonts that are set off from the rest of the text should be treated
                # as a header"; centred lines stay centred, a limerick keeps its lines and their indents
                kind, t = st
                if kind == "note":
                    cur.append(("foot", _hy_glue(t)))
                elif kind == "head" and printed and i < min(printed):
                    cur.append(("pc", _hy_glue(t)))  # before the first chapter: a dedication, a half-title
                elif kind == "head":
                    if printed.get(i) and _same_title(para, printed[i]):
                        continue
                    cur.append(("s2", _hy_glue(t.replace(VERSE_BREAK, " "))))
                else:
                    cur.append(({"center": "pc", "verse": "pv", "quote": "pq"}[kind], _hy_glue(t)))
                placed += 1
                continue
            text = _hy_glue(para)  # "horse- shoe" -> "horseshoe"
            # Indian scripts: a word broken at the line end reads "చుట్టు -కున్న" (a real dash has spaces both sides)
            text = re.sub(r"(?<=[\u0900-\u0dff]) -(?=[\u0900-\u0dff])", "", text)
            if entries and len(text) <= 120:
                if nxt and _in_contents(text, {entries[nxt - 1][0]}):
                    continue  # the open story's page foot: "కరాటే చదువులు 50"
                hit = next((n for n in range(nxt, min(nxt + 4, len(entries)))
                            if _in_contents(text, {entries[n][0]})), None)
                if hit is not None:
                    flush()
                    cur.append(("h1", entries[hit][1]))  # the contents page's spelling, no page number
                    head_page, open_title, nxt = i, entries[hit][1], hit + 1
                    titles.append(open_title)
                    placed += 1
                    continue
            # ponytail: a one-word CAPS line mid-page is not a heading: on a scan with pen notes it was a
            # ghost of the handwriting ("HOW", The Feasting Dead p17, 11-21). "THE LONG WINTER" still is
            head = HEAD_WORD.match(text) or (latin and _caps_head(text) and (not placed or cur and cur[-1][0] == "h1"
                                                     or len(text.split()) >= 2)) \
                or (stories and NUMBERED.match(text))
            if contents and byline_book and not _in_contents(text, contents) and len(text) <= 120 \
                    and text.upper() == text and all(len(q) <= 50 for q in paras[:j]) and _entry_title(text, joins):
                contents = contents | {_squash(text)}  # "THE LABOR OF WERGING ITE": a misread title, its entry is near
            if printed:
                head = False  # the chapters are known; "WE ARE WHITE AND WE ARE BLACK." is none
            elif contents:
                # ponytail: the book's own contents page says what the chapters are. Without it an
                # intro "Future Perfect" (not CAPS) was no chapter, while a frontispiece caption and
                # the back-cover series ads were (Jon, Unpayable Debt, 11-21)
                # ponytail: a sequel's pages carry the first story's title as running head ("THE WOMAN
                # WITH THE 'OILY EYES' 43" over "THE STORY OF ANNETTE"); a book never repeats a chapter
                caps_entry = text.upper() == text and len(_squash(text)) >= 8 and i > min(contents_pages, default=len(pages)) and (
                    _squash(text) in contents or any(c.startswith(_squash(text)) for c in contents))
                head = (_in_contents(text, contents) or caps_entry) and (all(len(q) <= 50 for q in paras[:j]) or caps_entry) \
                    and not any(_same_title(text, t) for t in titles + [open_title])
                head = head and not entries  # those open by the entry order above
                # (Lowe 12-18) a page shot open on two pages put "GREEK TEXT" mid-text: an entry set in capitals,
                # the contents' own words, opens wherever it sits. "A. Palaephatus" .. "E. Heraclitus" are the
                # sections of the chapter above them, anywhere on the page
                if latin and re.match(r"[A-H]\.\s+\S", text) and len(text) <= 80 and _in_contents(text, contents) \
                        and cur and any(k == "h1" for k, _ in cur):
                    cur.append(("s2", text))
                    placed += 1
                    continue
                if head and _head_key(text) in spread_heads and not HEAD_WORD.match(text) and not caps_entry:
                    head = False  # "Palaephatus, Peri Apiston": the running head's words alone
            if groups and not head and cur and cur[-1][0] == "p" or groups and head:
                # ponytail (davehasl19 12-01): OCR misreads a running head ("B. F. BENSON", "LAWRENCE",
                # "MAT SINCLAIR") or glues it to the text ("'GOD GRANTE ...' 467 have often told you");
                # a near spelling of a title already used is that head, never a new story
                # an author not used yet is the author ("EDGAR ALLAN POE" after "EDGAR WALLACE")
                fresh = _group_lead(text, groups, titles) or _squash(text) in groups \
                    and _squash(text) not in {_squash(t) for t in titles}
                rest = None if fresh else _strip_used_head(text, titles + [open_title])
                if rest is not None:
                    if not rest:
                        continue
                    text, head = rest, False
            if head and groups and cur and cur[0][0] == "part" and head_page == i:
                head = False  # the author's page lists its stories ("The Snow", "The Tarn"): text, not chapters
            lead = _group_lead(text, groups, titles) if groups and not head and all(len(q) <= 50 for q in paras[:j]) else None
            if lead and not isinstance(toc, DeepToc):
                # "J. M. BARRIE Shall we Join the Ladies?": the author's page read as one line
                flush()
                cur += [("part", lead[0]), ("p", lead[1])]
                head_page, open_title = i, lead[0]
                titles = [t for t in titles if _squash(t) in groups] + [lead[0]]
                placed += 1
                continue
            if head and groups and _in_contents(text, groups) and not isinstance(toc, DeepToc):
                # an anthology author: a part of its own, its stories nest under it. Each author's
                # stories are new titles: Bierce's and Blackwood's "THE STRANGER" are two stories
                flush()
                cur.append(("part", text))
                head_page, open_title = i, text
                titles = [t for t in titles if _squash(t) in groups] + [text]
                placed += 1
                continue
            if head and re.match(r"(exhibit|figure|fig\.|table|chart)\s*[\dIVX]", text, re.I):
                head = False  # (K L 12-13) "EXHIBIT 14.3 FORECASTING USING THE DISTRIBUTION METHOD": a caption
            if head and HEAD_WORD.match(text) and re.search(r"\d", text) and len(text) <= 80 \
                    and any(_squash(text) == _squash(t) for t in titles):
                # (K L 12-13) "CHAPTER 14: CASH FLOW FORECASTING" over every right page: the running head,
                # 14 chapters in a 21-page sample; the chapter already opened with it
                continue
            if head and byline_book and titles and _squash(titles[-1]) == "index":
                head = False  # (Jon 12-11) "Guild of the Brave Poor Things, UK, 250": an index line
            if head and (imprint or text[:1] in "\"\u201c\u2018'" and (not contents or byline_book)):
                # (Jon 12-11, Trap Door: '"The Labor of Werqing It: ...," 23-38' in Publication History)
                # ponytail: Signal to Noise (11-23): the cover's and copyright page's "ISBN 0-380-...",
                # "AVON BOOKS, INC.", "WCD 10 9 8 7 6 5 4 3 2 1" and the back-cover review quote
                # '"A BRAVE NEW VISION..."' were chapters. A page with an ISBN or the printer's line
                # starts none, nor does an "Other books by" page ("DRY WATER"), and a heading never
                # opens with a quote mark.
                head = False
            if head and i < front_end:
                head = False  # a numbered book's front pages ("THE SCIENTIST", "PYRAMID BOOKS") open no chapter
            placed += 1
            if head and (len(text) < 120 or re.match(r"(chapter|part|appendix)\b.{0,8}: ", text, re.I) and len(text) < 200) and not (toc and cur and cur[-1] == ("h1", toc.get(i))):
                if cur and head_page == i and all(k == "h1" for k, _ in cur):
                    if len(cur[-1][1].split()) <= 2 and len(text.split()) <= 2 and len(cur) == 1 and not title_done:
                        cur[-1] = ("h1", cur[-1][1] + " " + text)  # "THE FEASTING" / "DEAD": one title, one entry
                        open_title = cur[-1][1]
                        title_done = True
                    else:
                        cur.append(("p", text))  # the rest of a title page: author, publisher
                    continue
                # (Jon 12-11, Trap Door) the contents' spelling, subtitle included: "CAUTIOUS LIVING:" on the
                # page is "Cautious Living: Black Trans Women and the Politics of Documentation"
                text = (_entry_title(text, joins) if byline_book else "") or text
                if byline_book and any(_same_title(text, t) for t in titles):
                    continue  # the title again as a later page's running head
                pos = None if not byline_book else next((n for n, (_, t) in enumerate(joins or []) if t == text and n > last_pos[0]),
                           next((n for n, (_, t) in enumerate(joins or []) if t == text), None))
                if pos is not None and pos > last_pos[0] + 4:
                    cur.append(("p", text))  # "BOARD OF TRUSTEES" mid-book, 20 entries early: not that entry
                    continue
                if pos is not None:
                    last_pos[0] = pos
                if isinstance(toc, DeepToc):
                    # (Snail 12-18) the outline names the chapters. A heading-like line at the top of a page is that
                    # page's running head ("1. Land Warfare", 524 glued into sentences when kept); elsewhere text
                    if not (len(text) <= 90 and all(len(q) <= 90 for q in paras[:j]) and j <= 3):
                        cur.append(("p", text))
                    continue
                flush()
                cur.append(("h1", text))
                head_page, open_title = i, text
                titles.append(text)
            elif cur and cur[-1][0] == "p" and any(c.isalpha() for c in cur[-1][1]) \
                    and ((text[:1].islower() or not latin and _caseless(text[:1]))
                                                 and not SENT_END.search(cur[-1][1])
                                                 or re.search(r"[a-z]-$", cur[-1][1]) and text[:1].islower()
                                                 or re.search(r"[A-Za-z]-[a-z]+-$", cur[-1][1]) and text[:1].isupper() and not head
                                                 and placed == 1
                                                 # (Mike 12-19, Manila Galleon p125) "for these" / "Chasms are nearly
                                                 # perpendicular": an old text capitalises its nouns, so a sentence
                                                 # cut by the page end went on with a capital (11 more in the book:
                                                 # "the" / "Tower", "laughed" / "Ramster"). Verse lines and map
                                                 # labels are short, a heading is a head
                                                 or j <= 2 and latin and text[:1].isupper() and not head
                                                 and len(cur[-1][1]) >= 60 and len(text) >= 40
                                                 and re.search(r"[A-Za-z]$", cur[-1][1])):
                # ponytail (ysvsr 11-25, Villain): Telugu has no lowercase, so a sentence cut by the line or
                # page end ("చెప్పింది దేవిక జాకెట్టు" / "వేసుకుంటూ.") never joined: 1 paragraph in 8 was a
                # fragment. A letter with no case and no sentence end before it goes on the same way
                # ponytail: a paragraph cut by the page end or by an OCR line break goes on, not a new <p>
                prev = cur[-1][1]
                # "Grow-up-" / "South by": a hyphen before a capital is the compound's own ("anti-American")
                # ponytail (davehasl19 12-07): only a compound already hyphenated; "unto-" / "Her words were
                # drowned" is speech cut off by a dash, 71 such paragraph ends in A Century of Creepy Stories; and only
                # across a page ("fire-somewhere-" / "He was almost certain" sat on one page)
                if prev.endswith("-") and not text[:1].isupper():
                    _hy_note(prev[:-1], text)
                cur[-1] = ("p", (prev if text[:1].isupper() else prev[:-1]) + text if prev.endswith("-") else prev + " " + text)
            elif not (cur and cur[-1] == ("p", text) and len(text) <= 40):
                # ponytail: an imprint page's own layer said "Edition :" 8 times in a row (Narudu, ysvsr 11-25)
                sub = latin and contents and cur and cur[0][0] == "h1" and len(text) <= 60 and text.upper() == text \
                    and 2 <= len(text.split()) <= 10 and sum(c.isalpha() for c in text) >= 8 \
                    and not re.search(r"[.,;!]$", text) \
                    and (cur[-1][0] == "p" and bool(SENT_END.search(cur[-1][1])) or cur[-1][0] == "h2")
                # (Dream Boats) not a subtitle under the title ("THE SUNLIT SEA" / "A FOREWORD"), not mid-sentence
                # (anotherlevl 12-16, Greenblatt) "THE PROFESSIONAL'S CHALLENGE", set in small caps inside a
                # chapter: with a contents page only its entries became headings, so section heads read as text
                if sub and cur[-1][0] == "h2" and (cur[-1][1].count("(") > cur[-1][1].count(")") or re.search(
                        r"[—-]$|\b(AND|OR|THE|OF|A|AN|TO|FOR|IN|ON|WITH|BY|THESE|WHAT|SOME|ANY)$", cur[-1][1])):
                    # "LEAPS (LONG-TERM EQUITY" / "ANTICIPATION SECURITIES)": one head set over two lines
                    cur[-1] = ("h2", re.sub(r"(?<=[—-]) ", "", cur[-1][1] + " " + text))
                    continue
                cur.append(("h2" if sub else "p", text))
    flush()
    if look:
        chapters = [_settle_feet(ch) for ch in chapters]
    # (Snail 12-18) Drive joins a line that ends in a compound's hyphen with a space: "Major- General", "BA- MA",
    # "German- Soviet" (360 in one book). A capital after it is the compound's next half, never a cut word
    # "1941- 1945", "83- 124" (a range split at the line end) and "U- boats", "à- vis" go the same way
    cap = re.compile(r"(?<=[^\W\d_]-) (?=[A-ZÀ-Þ][^\W\d_])|(?<=\d-) (?=\d)|(?<=\b[A-Z]-) (?=[a-z]{3,}\b)"
                     r"|(?<=\bà-) (?=vis\b)|(?<=\bvis-) (?=à\b)")
    chapters = [[(k, cap.sub("", t) if isinstance(t, str) and k in ("p", "fn") else t) for k, t in ch] for ch in chapters]
    # (Snail 12-18) and a word cut at a line end that the page joins missed, "conse- quence" (150 in one book, notes
    # and page breaks): glued, and _rehyphen puts the hyphen back where this book writes the word hyphenated
    chapters = [[(k, _hy_glue(t) if isinstance(t, str) and k in ("p", "fn") else t) for k, t in ch] for ch in chapters]
    if contents:
        # (marius 12-20) "Effective Capacity 7": the chapter's number set beside its title is read onto it. The
        # contents has the title without it
        def unnum(t):
            m = re.fullmatch(r"(.+?)\s+(?:\d{1,3}|[IVXL]{1,5})", t)
            return m.group(1) if m and _squash(m.group(1)) in contents else t
        chapters = [[(k, unnum(t) if k == "h1" and isinstance(t, str) else t) for k, t in ch] for ch in chapters]
    return _rehyphen(chapters)

def _toc_depth(doc) -> int:
    """How many bookmark levels are chapters: 1, unless the top levels hold too few entries for the book.

    ponytail (Snail 12-18, Germany and the Second World War IV, 1,379 p): level 1 is "Front Cover" .. "Contents",
    level 2 the parts under "Contents", level 3 the 17 chapters, level 4 their sections. Level 1 alone gave 6
    chapters for the whole book, so the page text made up its own (49, half of them map labels and heads)."""
    toc = doc.get_toc()
    need = max(8, len(doc) // 60)
    for depth in (1, 2, 3):
        at = [p for lvl, _, p, *_ in toc if lvl <= depth]
        spans = bool(at) and max(at) >= len(doc) / 2
        if depth == 1 and spans or spans and len(at) >= need:
            return depth  # level 1 that reaches the back half is the book's own chapters (Lowe's 4 + 52 tales)
    return 1


class DeepToc(dict):
    """pdf_toc's answer when chapters sit under wrapper bookmarks (_toc_depth > 1): a hand-made outline
    that names every chapter, so the page text opens none of its own."""


def pdf_toc(doc) -> dict:
    """Top-level PDF bookmarks as {page index: title}; empty when the PDF has none."""
    try:
        depth = _toc_depth(doc)
        # "38CaliberStoriesPart2.pdf": merged PDFs keep the file name as the bookmark
        toc = {}
        for lvl, t, p, *_ in doc.get_toc():
            if lvl <= depth and p >= 1 and t.strip():
                if depth > 1:  # the outline maker's "1.1 " numbers, not the book's
                    t = re.sub(r"^\d+(?:\.\d+)+[a-z]?(?:\([ivx]+\))?\s+", "", _clean(t).strip())
                toc.setdefault(p - 1, re.sub(r"\.pdf$", "", _clean(t).strip(), flags=re.I)[:120])
        # a bookmark on nearly every page ("Cinema Rangam_1958_02_001", "1", "2") is a page list, not chapters
        if len(toc) > max(30, len(doc) // 3):
            return {}
        # PDFsam's "Page 4", "Page 5" (u/Needo76 12-14): page numbers, not chapters, at any length
        if toc and all(re.fullmatch(r"(?:page|p\.?)\s*\d+", t, re.I) for t in toc.values()):
            return {}
        return DeepToc(toc) if depth > 1 else toc
    except Exception:
        return {}


def pdf_subs(doc) -> dict:
    """Second-level PDF bookmarks as {page index: [titles]}: a scan's sections, when its level 1 is used."""
    if not pdf_toc(doc):
        return {}
    out = {}
    try:
        depth = _toc_depth(doc)
        for lvl, t, p, *_ in doc.get_toc():
            if lvl == depth + 1 and p >= 1 and len(t := " ".join(_clean(t).split())) >= 3:
                if depth > 1:  # "1.4.1 Land Warfare": the outline's own numbers; the page prints "1. LAND WARFARE"
                    t = re.sub(r"^\d+(?:\.\d+)+[a-z]?(?:\([ivx]+\))?\s+", "", t)
                out.setdefault(p - 1, []).append(t[:140])
    except Exception:
        return {}
    return out if 3 <= sum(map(len, out.values())) <= 4 * len(doc) else {}


def _clean(t: str) -> str:
    # ponytail: PDF text can carry control chars, lxml refuses them in XML -> 500 on a good file
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ue010-\ue013\ue016\ue017]", "", t or "")


IT_ON, IT_OFF = "\ue010", "\ue011"  # italic marks inside a paragraph's text, <i></i> in the EPUB
BO_ON, BO_OFF = "\ue012", "\ue013"  # bold marks, <b></b>


def _ital(t: str) -> str:
    """A paragraph's text as XHTML: escaped, its italic marks as <i></i>."""
    t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t or "")
    t = html.escape(t)
    if BO_ON not in t:
        return t.replace(IT_ON, "<i>").replace(IT_OFF, "</i>")
    # bold and italic runs may cross ("<b>a <i>b</b> c</i>" is no XML): close and reopen at every change
    out, b, i = [], False, False
    for part in re.split("([\ue010-\ue013])", t):
        if part and part in IT_ON + IT_OFF + BO_ON + BO_OFF:
            nb, ni = (part == BO_ON if part in BO_ON + BO_OFF else b), (part == IT_ON if part in IT_ON + IT_OFF else i)
            out.append(("</i>" if i else "") + ("</b>" if b else "") + ("<b>" if nb else "") + ("<i>" if ni else ""))
            b, i = nb, ni
        else:
            out.append(part)
    out.append(("</i>" if i else "") + ("</b>" if b else ""))
    return re.sub(r"<b></b>|<i></i>", "", "".join(out))


def _it_core(w: str) -> str:
    return re.sub(r"\W", "", w.lower().replace("\u2019", "'").replace("\u2018", "'"))


def bold_runs(doc) -> list:
    """The bold words of a born-digital PDF, for _mark_italics (Ali 12-18: "his stuff lost": a textbook's
    bold terms and labels came out plain)."""
    return italic_runs(doc, lambda sp: bool(sp.get("flags", 0) & 16) or bool(
        re.search(r"Bold|Black|Heavy|Semibold|Demi", sp.get("font", ""))))


def _contrast(rgb: int, other: float) -> float:
    c = [((rgb >> k & 255) / 255) for k in (16, 8, 0)]
    c = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c]
    lum = .2126 * c[0] + .7152 * c[1] + .0722 * c[2]
    return (max(lum, other) + .05) / (min(lum, other) + .05)


def head_colours(doc) -> dict:
    """{normalised line: "#ed1849"} for lines printed in a real colour that reads on white and on black
    (a reader's dark mode); headings look themselves up here. Greys and dark blues stay as they were."""
    out, uses = {}, Counter()
    for page in doc:
        for b in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT).get("blocks", []):
            rows = []
            for ln in b.get("lines", []):
                sps = [sp for sp in ln.get("spans", []) if sp.get("text", "").strip()]
                if not sps:
                    continue
                col = max(sps, key=lambda sp: len(sp["text"])).get("color", 0)
                rgb = [(col >> k) & 255 for k in (16, 8, 0)]
                good = max(rgb) - min(rgb) >= 70 and _contrast(col, 1.0) >= 3 and _contrast(col, 0.0) >= 3
                rows.append(("".join(sp["text"] for sp in sps), col if good else None))
            if not rows or len(rows) > 4:
                continue
            for text, col in rows + [(" ".join(r[0] for r in rows), rows[0][1])]:
                k = _bm_norm(text)
                if col is not None and 3 <= len(k) <= 160:
                    out[k] = f"#{col:06x}"
                    uses[out[k]] += 1
    return {k: c for k, c in out.items() if uses[c] >= 5}  # a colour the book uses, not one splash


def italic_runs(doc, styled=None) -> list:
    """The italic words of the PDF's own text, page by page: a list of (word, italic) in reading order.

    ponytail (anotherlevl 12-16): "typography not reproduced": the EPUB had no italics at all. A text
    PDF names its fonts (Times-Italic), and so does an old scan's OCR layer (ABBYY marks "Value Line",
    "Wall Street Journal"), so the words come from there and are found again in the finished text
    by _mark_italics. Words that never match (a layer's junk from pictures) change nothing."""
    out = []
    for page in doc:
        try:
            d = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)  # no pictures: 1.5 s, not 38 s, for 299 scans
        except Exception:
            continue
        for b in d.get("blocks", []):
            for ln in b.get("lines", []):
                chars, flags = [], []
                for sp in ln.get("spans", []):
                    it = styled(sp) if styled else \
                        bool(sp.get("flags", 0) & 2) or bool(re.search(r"Italic|Oblique", sp.get("font", "")))
                    chars.append(sp.get("text", ""))
                    flags += [it] * len(sp.get("text", ""))
                text = "".join(chars)
                for m in re.finditer(r"\S+", text):
                    w = m.group()
                    lets = [flags[i] for i in range(m.start(), m.end()) if text[i].isalnum()]
                    if not lets:
                        continue
                    it = sum(lets) * 2 > len(lets)
                    if out and out[-1][0][-1:] in ("-", "\xad") and out[-1][2] and w[:1].islower():
                        prev = out.pop()  # "Jour-" + "nal" at a line end: one word
                        w, it = prev[0][:-1] + w, prev[1] or it
                    out.append((w, it, False))
                if out:
                    out[-1] = out[-1][:2] + (True,)  # last word of a line
    words = [(w, it) for w, it, _ in out]
    n = sum(it for _, it in words)
    if not n or n * 2 > len(words):
        return []  # no italics, or a font named Italic for the whole book: nothing to tell apart
    return words


def _mark_italics(chapters, words, on=IT_ON, off=IT_OFF) -> list:
    """Put the italic marks into the paragraphs: each italic run of the PDF is found in the text by its
    words and the words just before and after it (one context word may be missing at the ends)."""
    if not words:
        return chapters
    rows = [(ci, ri) for ci, ch in enumerate(chapters) for ri, (k, t) in enumerate(ch)
            if k in ("p", "fn", "pc", "pv", "pq", "foot") and isinstance(t, str)]
    stream, where = [], []  # every word of the book's paragraphs: core, (row, start, end)
    for n, (ci, ri) in enumerate(rows):
        for m in re.finditer(r"\S+", chapters[ci][ri][1]):
            c = _it_core(m.group())
            if c:
                stream.append(c)
                where.append((n, m.start(), m.end()))
    pos = {}
    for i, c in enumerate(stream):
        pos.setdefault(c, []).append(i)
    src = [(c, it) for w, it in words if (c := _it_core(w))]
    hit, cur, i = set(), 0, 0
    while i < len(src):
        if not src[i][1]:
            i += 1
            continue
        j = i
        while j < len(src) and src[j][1]:
            j += 1
        run = [c for c, _ in src[i:j]]
        before = src[i - 1][0] if i else None
        after = src[j][0] if j < len(src) else None
        i = j
        if sum(len(c) for c in run) < 3 or len(run) > 400:
            continue

        # both neighbours first; one is enough near where the last run was found (the other can be a
        # page number or running head the book dropped), never for a short common word
        found = None
        tries = [(before, after, True)] + [(x, y, False) for x, y in ((before, None), (None, after))
                                            if (x or y) and (len(run) > 1 or len(run[0]) >= 6)]
        for x, y, whole in tries:
            if not (x or y) or (whole and not (x and y)):
                continue
            seq = ([x] if x else []) + run + ([y] if y else [])
            # anchor on the rarest word of the run, so "the" never means 5,000 tries
            o = min(range(len(seq)), key=lambda n: len(pos.get(seq[n], ())))
            ks = pos.get(seq[o], [])
            lo = bisect.bisect_left(ks, cur + o)
            near = [k - o for k in ks[lo:bisect.bisect_left(ks, cur + o + 4000)]
                    if stream[k - o:k - o + len(seq)] == seq][:1]
            cand = [] if near or not whole or len(ks) > 50 else \
                [k - o for k in ks if k >= o and stream[k - o:k - o + len(seq)] == seq]
            pick = near or (cand if len(cand) == 1 else [])
            if pick:
                found = pick[0] + (1 if x else 0)
                break
        size = len(run)
        if found is None and before and after and len(before) >= 2 and len(after) >= 2:
            # the old layer misread the italic words themselves ("Gilligaris Island"): both neighbours
            # read alike and the words between them look like the run. The text stays as read; only
            # which of its words are italic comes from the layer.
            ks = pos.get(before, [])
            text = " ".join(run)
            for k in ks[bisect.bisect_left(ks, cur):bisect.bisect_left(ks, cur + 4000)]:
                for g in range(max(1, size - 1), size + 2):
                    if k + 1 + g < len(stream) and stream[k + 1 + g] == after and \
                            difflib.SequenceMatcher(None, text, " ".join(stream[k + 1:k + 1 + g])).ratio() >= .75:
                        found, size = k + 1, g
                        break
                if found is not None:
                    break
        if found is None:
            continue
        end = found + size - 1
        hit.update(range(found, end + 1))
        cur = end
    if not hit:
        return chapters
    out = [list(ch) for ch in chapters]
    marks = {}
    for k in sorted(hit):
        n, a, b = where[k]
        marks.setdefault(n, []).append((a, b))
    for n, spans in marks.items():
        ci, ri = rows[n]
        k, t = out[ci][ri]
        merged = []
        for a, b in spans:  # neighbours with no word between them: one <i>
            if merged and not re.search(r"\w", t[merged[-1][1]:a]):  # "Simon & Schuster" too
                merged[-1][1] = b
            else:
                merged.append([a, b])
        for a, b in reversed(merged):
            w = t[a:b]
            lead = len(w) - len(w.lstrip("\"'\u201c\u2018(["))
            trail = len(w) - len(w.rstrip("\"'\u201d\u2019)].,;:!?"))
            a, b = a + lead, b - trail
            if a < b:
                t = t[:a] + on + t[a:b] + off + t[b:]
        out[ci][ri] = (k, t)
    return out


LINT_LOG = Path(os.environ.get("LOG_DIR", ".")) / "lint.log"


def _lint_later(pdf: bytes, epub_bytes: bytes, ref: str, pages: int):
    """Check the finished book against its PDF in the background (scripts/epub_lint.py, rules only).

    ponytail: layout defects (lost pictures, glued lists, split headings) were found only by a human
    paging through the book (Paramattha 11-21). Now every born-digital conversion leaves one line
    in lint.log: which rules fired, never the text. Files live in a temp dir and are deleted after.
    """
    if pages > 600:
        return  # a big book's check costs more than it tells; the next small one says the same

    def run():
        try:
            from scripts.epub_lint import lint
            # ignore_cleanup_errors: a test exits while this daemon thread still writes; its cleanup traceback
            # failed test_job_priority and blocked deploys (12-12, 12-13)
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
                pp, ep = Path(d) / "in.pdf", Path(d) / "out.epub"
                pp.write_bytes(pdf)
                ep.write_bytes(epub_bytes)
                flags = lint(str(pp), str(ep))
            kinds = Counter(f.split()[0] for f in flags)
            line = json.dumps({"t": datetime.now(timezone.utc).isoformat(), "ref": ref, "pages": pages,
                               "flags": dict(kinds), "where": [f.split(":")[0][:40] for f in flags[:8]]})
            with LINT_LOG.open("a") as fh:
                fh.write(line + "\n")
        except Exception as e:  # a checker bug never touches the reader's download
            print("lint failed:", repr(e)[:200])

    threading.Thread(target=run, daemon=True).start()


_FRAG_STOP = set("a an the of in on to and or is it as at by be we he she i you me my so no do if up us for are was "
                 "but not all can had has her him his its may our out see who why how one two new now off old own say "
                 "too use way get got let put set did end few far yet".split())


def _is_frag(t: str) -> bool:
    """A line of chopped word ends ("O n er, k,", "pei par arc mi"): the cut edge of a facing page."""
    ws = re.findall(r"[A-Za-z]+", t)
    return 2 <= len(ws) <= 12 and not re.search(r"[.?!][\"”’)]?$", t) and \
        sum(len(w) <= 3 and w.lower() not in _FRAG_STOP for w in ws) / len(ws) >= 0.5


def _drop_strip_lines(text: str, page) -> str:
    """Drive's page text without fragment lines whose words the page's old layer does not have.

    ponytail (marius 12-20): where a dark gutter shadow leaves no clean margin, _blank_facing keeps the
    facing page's strip and Drive reads its cut line ends. A real line shares its words with the layer
    (Spanish "y en el de la" too); a strip line does not. The layer's own words wholly inside the outer 15%
    don't count: on a photo page ABBYY read the strip too (".n he", "CS ck" on p. 11)."""
    r = page.rect
    inner = " ".join(w[4] for w in page.get_text("words")
                     if (w[2] - r.x0) / r.width >= 0.15 and (w[0] - r.x0) / r.width <= 0.85)
    # "ter- ed" across a line break are one word: the halves would vouch for strip bits "ter", "ed"
    have = set(re.findall(r"[a-z]{2,}", re.sub(r"(\w)[-\u00ad]\s+(\w)", r"\1\2", inner).lower()))
    if len(have) < 20:
        # a photo page with no layer of its own (marius p. 11): Drive gives the strip as one cut line end per
        # line, "t", ".n he", "›ns", "CS", "ck". A run of 5+ such bits goes; numbers (chart labels) stay
        paras = text.split("\n\n")
        letters = [sum(c.isalpha() for c in q) for q in paras]
        drop, k = set(), 0
        while k < len(paras):
            j = k
            while j < len(paras) and letters[j] <= 6:  # number-only lines ride along, never dropped
                j += 1
            bits = [m for m in range(k, j) if letters[m]]
            if len(bits) >= 5:
                drop.update(bits)
            k = max(j, k + 1)
        return "\n\n".join(q for m, q in enumerate(paras) if m not in drop)
    # signs are checked against the whole layer: a contents page's "PAGE" sits at the right edge (ia-poison)
    near = {h for h in re.findall(r"[a-z]{3,}", re.sub(r"(\w)[-\u00ad]\s+(\w)", r"\1\2", page.get_text()).lower())}
    keep = []
    for para in text.split("\n\n"):
        long = [w for w in re.findall(r"[a-z]{2,}", para.lower()) if w not in _FRAG_STOP]
        ws = re.findall(r"[A-Za-z]+", para)
        # one Drive line per printed line: the strip's lines are often one cut word each ("pei", "arc")
        cut = ws and len(ws) <= 12 and not re.search(r"[.?!][\"”’)]?$", para.strip()) and \
            sum(len(w) <= 3 and w.lower() not in _FRAG_STOP for w in ws) / len(ws) >= 0.5
        # (marius 12-20) lettering in a photo, "TOMERS FLOWERS", "BRUNSWICK BUILDING", came out as headings: a CAPS
        # line the layer does not have is a sign in a picture (the layer's own CAPS heads are in it)
        sign = ws and len(ws) <= 8 and para.upper() == para and sum(len(w) >= 3 for w in ws) >= 1
        if cut and sum(w in have for w in long) * 2 < max(1, len(long)):
            continue
        # an old archive.org layer is garbled ("ITH CHOR" for "DUET WITH CHORUS", ia-poison): for a sign, a
        # piece of the word in the layer is enough to keep the line
        if sign and not any(w in near or len(w) >= 4 and any(h in w or w in h or h[:4] == w[:4] for h in near) for w in long):
            continue
        keep.append(para)
    return "\n\n".join(keep)


def _frag_count(epub_bytes: bytes) -> tuple[int, int]:
    """(paragraphs that are chopped word ends like "O n er, k,", all paragraphs) of a finished EPUB."""
    n = bad = 0
    with zipfile.ZipFile(BytesIO(epub_bytes)) as z:
        for name in z.namelist():
            if not name.endswith(".xhtml") or "nav" in name:
                continue
            for p in re.findall(r"<p[^>]*>(.*?)</p>", z.read(name).decode("utf-8", "replace"), re.S):
                t = html.unescape(re.sub(r"<[^>]+>", "", p)).strip()
                if not t:
                    continue
                n += 1
                if _is_frag(t):
                    bad += 1
    return bad, n


def _frag_later(epub_bytes: bytes, ref: str, pages: int, kind: str):
    """One lint.log line per scan book: how many paragraphs are chopped word ends.

    ponytail (marius 12-20): a scan with a strip of the facing page on every page came out with ~150 such
    lines, and only a hand check found it. Scans skip _lint_later, so nothing counted them; this does,
    and the daily check reads lint.log for "frag" lines (over ~20 per 1,000 paragraphs = look at it)."""
    def run():
        try:
            bad, n = _frag_count(epub_bytes)
            with LINT_LOG.open("a") as fh:
                fh.write(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "ref": ref, "pages": pages,
                                     "kind": kind, "frag": bad, "paras": n}) + "\n")
        except Exception as e:  # a checker bug never touches the reader's download
            print("frag check failed:", repr(e)[:200])

    threading.Thread(target=run, daemon=True).start()


_JUNK_TITLE = re.compile(r"^(isbn[_ -]?\d|\d[\d -]{6,}$|microsoft word|untitled|document\d*$|irfanview\b|camscanner\b|adobe scan\b"
                         r"|(?:scan|scanned (?:document|image)s?|image|img)[ _-]*\d*$)", re.I)
_NOT_TITLE = re.compile(r"^(chapter|part|book|section|contents|table of contents|introduction|prologue|preface|foreword|"
                        r"acknowledg|dedication|copyright|index|appendix|[ivxlc]+\.?$|\d)", re.I)
_NAME_WORD = re.compile(r"^(?:[A-Z][\w'’.-]*|[A-Z]\.)$")


def cover_title_author(doc) -> tuple[str, str]:
    """Title and author from the biggest type on the first two pages, for PDFs with no usable metadata.

    ponytail (11-24 store check): Little Brother's PDF has no /Title, so the EPUB was named "littlebro" with no
    author, and stores read those fields. Born-digital only: an OCR layer's big text is noise ("ewffi").
    """
    lines = []
    for i in range(min(2, len(doc))):
        try:
            pg = doc[i]
            area = abs(pg.rect) or 1
            if any(abs(r) > 0.8 * area for im in pg.get_images(full=True) for r in pg.get_image_rects(im[0])):
                continue  # a page that is one big picture is a scan: its text layer is OCR noise
            blocks = pg.get_text("dict")["blocks"]
        except Exception:
            continue
        for b in blocks:
            for ln in b.get("lines", []):
                sp = [x for x in ln.get("spans", []) if x.get("text", "").strip()]
                if not sp:
                    continue
                if any("glyphless" in (x.get("font") or "").lower() for x in sp):
                    return "", ""  # someone's OCR layer: no guessing from it
                t = " ".join(" ".join(x["text"] for x in sp).split())
                lines.append((round(max(x["size"] for x in sp), 1), i, ln["bbox"][1], t))
    ok = lambda t: (3 <= len(t) <= 80 and "@" not in t and not _NOT_TITLE.match(t) and "http" not in t.lower() and "www." not in t.lower()
                    and sum(c.isalpha() for c in t) >= 0.7 * len(t.replace(" ", "")) and len(t.replace(" ", "")) >= 3)
    if not lines:
        return "", ""
    top = max(sz for sz, *_ in lines)
    if top < 1.03 * (_body_size(doc) or 0):
        # ponytail (Jon 11-26, Dark Continents): pages 1-2 are a half-title and a series page in body type,
        # so "A John Hope Franklin Center Book" became the book's name on his shelf. A title is display type.
        return "", ""
    head = [l for l in lines if l[0] == top]
    page = head[0][1]
    title = " ".join(l[3] for l in sorted(head, key=lambda l: l[2]) if l[1] == page)
    if not ok(title) or len(title) > 120:
        return "", ""
    rest = sorted({l[0] for l in lines if l[0] < top}, reverse=True)
    author = ""
    for sz in rest[:2]:
        for l in (l for l in lines if l[0] == sz and l[1] == page):
            w = re.sub(r"^by\s+", "", l[3], flags=re.I).split()
            if 2 <= len(w) <= 4 and all(_NAME_WORD.match(x) for x in w) and not any(c.isdigit() for c in l[3]):
                author = " ".join(w)
                break
        if author:
            break
    return title, author


def running_author(look: dict, title: str) -> str:
    """The author from the running heads: the title over one page, the name over the other ("Silver" / "Matthew Remski")."""
    n = Counter(h for k in look.values() for h in k.get("heads", []))
    top = [h for h, c in n.most_common(4) if c >= max(5, .15 * len(look))]
    own = lambda h: _bm_norm(h) == _bm_norm(re.split(r"[(:]", title)[0])
    names = [h for h in top if not own(h) and 2 <= len(h.split()) <= 4 and all(_NAME_WORD.match(w) for w in h.split())]
    return names[0] if len(names) == 1 and any(own(h) for h in top) else ""


FILE_CHARS = 60_000  # ponytail: ~180 KB of Telugu UTF-8 per xhtml file


def _caseless(c: str) -> bool:
    """A letter of a script with no upper/lower case (Telugu, Hindi, Tamil...)."""
    return c.isalpha() and c.lower() == c.upper()


def _split_big(chapters) -> list:
    """Cut chapters over FILE_CHARS of text into several files at paragraph ends. Returns
    (rows, toc) pairs: toc "" = the chapter's own entry, None = a piece the contents skips,
    other text = a contents label for a piece of an untitled chapter.

    ponytail (ysvsr 11-25): Telugu scans with no chapter titles came out as ONE xhtml file of
    480-830k characters (Narudu 538 p, Colonel Ekalingam 345 p); his reader showed "2 blank pages",
    and Kindle wants files under ~300 KB. An untitled chapter gets one contents entry per file,
    named by its first words, so the contents page still moves through the book."""
    out = []
    for ch in chapters:
        size = sum(len(t) for k, t in ch if isinstance(t, str))
        if size <= FILE_CHARS * 1.3 or any(k in ("s2", "s3", "fn") for k, _ in ch):
            out.append((ch, ""))  # sections and notes are anchored to their file: left whole
            continue
        # (davehasl19 12-20, Futures Unlimited) a story opened by an anthology "part" row (or a PDF outline section)
        # is named too: The Weigher of Souls, 129k characters, got a second contents entry
        # "2. “How beautiful!” I said. “It is …" in the middle of the story
        named = any(k in ("h1", "h2", "part", "s2", "s3") for k, _ in ch)
        pieces, piece, n = [], [], 0
        for row in ch:
            piece.append(row)
            n += len(row[1]) if isinstance(row[1], str) else 0
            if n >= FILE_CHARS and row[0] == "p":
                pieces.append(piece)
                piece, n = [], 0
        if piece:
            if pieces and sum(len(t) for k, t in piece if isinstance(t, str)) < FILE_CHARS // 4:
                pieces[-1] += piece  # a short tail stays with the piece before it
            else:
                pieces.append(piece)
        for j, pc in enumerate(pieces):
            if j == 0:
                out.append((pc, ""))
            elif named:
                out.append((pc, None))
            else:
                words = next((t for k, t in pc if k == "p" and t.strip()), "").split()
                out.append((pc, f"{j + 1}. " + " ".join(words[:6]) + (" …" if len(words) > 6 else "")))
    return out


# ponytail (Mike Jackson 12-18): a stylesheet, so a book reads like a bought one and is easy to edit in Calibre.
# Indented paragraphs with no gap only for long prose (novels); textbooks, magazines, joke books and
# note-heavy books keep the gap between paragraphs, which reads better for short blocks (sampled 12-19).
DROP_CSS = """span.dc { float: left; font-size: 3.1em; line-height: .9; margin: .04em .08em 0 0; }
p.dc { text-indent: 0; }
"""
BOOK_CSS = """/* ftak EPUB */
.notes p, p.note, p.tcap { text-indent: 0; }
""" + DROP_CSS
PROSE_CSS = """/* ftak EPUB: long prose, indented paragraphs */
p { margin: 0; line-height: 1.3; }
p + p, p + span + p { text-indent: 1.2em; }
h1 + p, h2 + p, h3 + p, figure + p, div + p, p.brk + p { text-indent: 0; }
.notes p, p.note, p.tcap { text-indent: 0; }
.notes p { margin: .3em 0; }
""" + DROP_CSS
_PLAIN = re.compile("[\ue010-\ue013\u2028]")
DROP_LEAD = re.compile(r"((?:<[^>]+>)*)((?:[“\"‘']|&quot;|&#x27;)?[A-Z])(?=[A-Za-z’' ])")  # the letter a drop cap sets big


def _is_prose(chapters) -> bool:
    """Long running prose: most paragraphs are full sentences of some length, with few pictures and headings."""
    ps = [_PLAIN.sub("", t).strip() for ch in chapters for k, t in ch if k == "p" and isinstance(t, str)]
    ps = [t for t in ps if t]
    if len(ps) < 100:
        return False
    figs = sum(1 for ch in chapters for k, _ in ch if k == "img")
    heads = sum(1 for ch in chapters for k, _ in ch if k in ("h1", "h2", "part", "s2", "s3"))
    lens = sorted(len(t) for t in ps)
    ends = sum(1 for t in ps if re.search("[.?!:;\"'\u201d\u2019)\u0964\u0965]$", t)) / len(ps)
    return (lens[len(lens) // 2] >= 90 and ends >= 0.75
            and figs * 100 < 3 * len(ps) and heads * 100 < 5 * len(ps))


def _opf_lang(data: bytes, lang: str) -> bytes:
    """xml:lang on the <package> tag too (ebooklib sets dc:language only); Calibre's checks ask for it."""
    src, buf = zipfile.ZipFile(BytesIO(data)), BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for it in src.infolist():
            d = src.read(it)
            if it.filename.endswith(".opf") and b"xml:lang" not in d.split(b">", 2)[1]:
                d = d.replace(b"<package ", f'<package xml:lang="{html.escape(lang)}" '.encode(), 1)
            z.writestr(it, d, compress_type=it.compress_type)
    return buf.getvalue()


def build_epub(chapters, title: str, author: str, lang: str = "en", cover: bytes | None = None,
               italics: list | None = None, buy: tuple | None = None,
               bold: list | None = None, colours: dict | None = None,
               pages: list | None = None, credit: bool = True, cover_page: bool = False) -> bytes:
    book = epub.EpubBook()
    book.set_title(_clean(title)[:120])
    if cover:
        # the library and Kindle home show it. (anotherlevl 12-19, Time Tunnel) a scan's cover is a page of the book
        # too: with the picture only on the shelf, the book opened on the blurb and the reader saw the cover gone
        book.set_cover("cover.jpg", cover, create_page=cover_page)
        if cover_page:
            book.get_item_with_id("cover").is_linear = True  # ebooklib marks it skippable; readers then hide it
    if author:
        book.add_author(_clean(author)[:120])
    book.set_language(lang)  # ponytail: a Kindle picks the font and hyphenation by this
    rtl = lang in RTL_LANGS
    if rtl:
        book.set_direction("rtl")  # pages turn right to left, the text runs right to left
    items, toc, fig_no = [], [], 0
    # ponytail (davehasl19 12-01): an anthology's author ("part" row) is a contents entry of its own
    # with its stories under it, as the printed contents shows them; 45 authors + 78 stories flat
    # in one list read as 123 chapters
    top, group = toc, None
    chapters = _rehyphen(chapters)  # text path: hyphens dropped at line ends (the scan path did its own)
    chapters = _mark_italics(_mark_italics(chapters, bold, BO_ON, BO_OFF), italics)
    tint = lambda t: f' style="color:{colours[k]}"' if colours and (k := _bm_norm(t)) in colours else ""
    files = _split_big(chapters or [[("p", "empty")]])
    css = epub.EpubItem(uid="style", file_name="style.css", media_type="text/css",
                        content=(PROSE_CSS if _is_prose(chapters) else BOOK_CSS).encode())
    book.add_item(css)
    try:
        linked, refs, backs, ends = notelinks.link([ch for ch, _ in files])
        files = [(ch, label) for ch, (_, label) in zip(linked, files)]
    except Exception as e:  # a book without tappable notes beats no book
        print(f"notelinks: {type(e).__name__}: {str(e)[:120]}", flush=True)
        refs, backs, ends = {}, {}, {}
    # ponytail (AClockworkLobster 12-17): the printed page numbers, for the reader's "go to page"
    starts, page_marks = {}, []
    caps, cap_files = getattr(_DROPS, "caps", []), []
    try:
        starts = pagelist.find([ch for ch, _ in files], pages) if pages else {}
    except Exception as e:  # a book without page numbers beats no book
        print(f"pagelist: {type(e).__name__}: {str(e)[:120]}", flush=True)

    def page_tag(i, label):
        page_marks.append((f"ch{i+1}.xhtml#pg{len(page_marks) + 1}", label))
        return pagelist.tag(len(page_marks), label)

    def prose(i, j, t):
        inside = [x for x in starts.get((i, j), ()) if x[0]] if (i, j) not in backs else []
        for off, _ in reversed(inside):
            t = t[:off] + pagelist.MARK + t[off:]
        h = _ital(t)
        for _, lab in inside:
            h = h.replace(pagelist.MARK, page_tag(i, lab), 1)
        while CAP_MARK in h:  # a decorated first letter, as printed
            n = len(cap_files)
            if n >= len(caps):
                h = h.replace(CAP_MARK, "")
                break
            cap_files.append(f"cap{n + 1}.png")
            book.add_item(epub.EpubItem(uid=f"cap{n + 1}", file_name=cap_files[-1], media_type="image/png", content=caps[n]))
            h = h.replace(CAP_MARK, f'<img src="{cap_files[-1]}" style="height:1.9em;vertical-align:baseline" alt=""/>', 1)
        if (i, j) in refs:
            h = notelinks.mark_html(h, refs[i, j], ends)
        if (i, j) in backs:
            h = notelinks.note_html(h, backs[i, j], ends)
        return h

    drops = set(getattr(_DROPS, "keys", ()))  # first words of each paragraph the PDF opens with a drop cap

    def note_attrs(i, j):
        # not <aside>: Apple Books hides those from the page, and the Notes list is wanted there too
        return f' epub:type="footnote" role="doc-footnote" id="n{backs[i, j]}"' if (i, j) in backs else ""
    for i, (ch, label) in enumerate(files):
        if ch and ch[0][0] == "part" and label == "":
            group = []
            toc = group
        # ponytail: TOC label = the chapter's own heading, else the Kindle menu shows "ch1", "ch2"
        # an untitled opening part (cover, title page, dedication) is named after the book (11-21: "ch1")
        name = label or next((t for k, t in ch if k in ("part", "h1", "h2", "s2", "s3")),
                             title if i == 0 and title.strip() else f"Part {i+1}")
        c = epub.EpubHtml(title=_clean(name)[:160], file_name=f"ch{i+1}.xhtml", lang=lang,
                          direction="rtl" if rtl else None)
        c.add_link(href="style.css", rel="stylesheet", type="text/css")
        parts, sections = [], []
        for j, (k, t) in enumerate(ch):
            if k == "fn":
                continue
            for off, lab in starts.get((i, j), ()):
                if not off or k != "p" or (i, j) in backs:  # before the block: a heading, a note, a paragraph's start
                    parts.append(page_tag(i, lab))
            if k == "img":
                png, cap, em = (t + (0,))[:3] if isinstance(t, tuple) else (t, "", 0)
                if png[:6] == b"<table":  # (tables.py)
                    parts.append(png.decode())
                    continue
                fig_no += 1
                jpeg = png[:2] == b"\xff\xd8"
                fn = f"fig{fig_no}.{'jpg' if jpeg else 'png'}"
                book.add_item(epub.EpubItem(uid=f"fig{fig_no}", file_name=fn,
                                            media_type="image/jpeg" if jpeg else "image/png", content=png))
                cap_html = (f'<figcaption style="font-size:.9em;margin-top:.4em">'
                            f'{html.escape(_clean(cap))}</figcaption>') if cap else ""
                if em:  # a display equation: text-sized, not stretched to the screen
                    parts.append(f'<div style="text-align:center;margin:.6em 0">'
                                 f'<img src="{fn}" style="width:{em}em;max-width:100%;height:auto" '
                                 f'alt="Equation"/></div>')
                else:
                    parts.append(f'<figure style="text-align:center;margin:1.2em 0">'
                                 f'<img src="{fn}" style="max-width:100%;height:auto" '
                                 f'alt="Figure from the book"/>{cap_html}</figure>')
            elif k == "note":  # a page's footnote, set under its text as in print (Arabic books)
                rule = "" if parts and parts[-1].startswith('<p class="note"') else "border-top:1px solid #999;padding-top:.3em;"
                parts.append(f'<p class="note" style="font-size:.8em;margin:.15em 0;{rule}">{html.escape(_clean(t))}</p>')
            elif k in ("h1", "part"):
                parts.append(f"<h1{tint(t)}>{html.escape(_clean(t))}</h1>")
            elif k == "h2":
                parts.append(f"<h2{tint(t)}>{html.escape(_clean(t))}</h2>")
            elif k in ("s2", "s3"):  # a section from the PDF's own outline: anchored, listed in the contents
                sid = f"s{len(sections) + 1}"
                parts.append(f'<h{k[1]} id="{sid}"{tint(t)}>{html.escape(_clean(t))}</h{k[1]}>')
                sections.append((int(k[1]), _clean(t)[:120], sid))
            elif k == "brk":
                nk = next((kk for kk, _ in ch[j + 1:] if kk not in ("fn", "note")), None)
                nk = "p" if nk in ("pc", "pv", "pq") else nk
                if nk == "p" and t == GAP:  # the printed page's blank line, kept by readers that drop empty margins
                    parts.append('<p class="brk" style="text-indent:0;margin:0">&#160;</p>')
                elif nk == "p":  # a break before a heading or at the chapter end shows nothing
                    parts.append('<p class="brk" style="text-align:center;text-indent:0;margin:.8em 0">* * *</p>')
            elif k == "tcap":
                parts.append(f'<p class="tcap" style="text-align:center;font-size:.9em;margin:1.2em 0 .2em"><b>{prose(i, j, t)}</b></p>')
            elif k == "foot":  # a page's footnote (pagelook), after the paragraph it belongs to
                parts.append('<p class="note" style="font-size:.85em;margin:.8em 0 .8em 1.5em;border-left:2px solid #999;'
                             f'padding-left:.6em;text-indent:0">{prose(i, j, t)}</p>')
            elif k in ("pc", "pv", "pq"):  # set off in print (pagelook): centred, verse, an indented quotation
                css_ = {"pc": "text-align:center;margin:1em 0", "pv": "text-align:left;margin:1em 0 1em 2em",
                        "pq": "margin:1em 2em"}[k]
                parts.append(f'<p style="text-indent:0;{css_}">' + prose(i, j, t).replace(VERSE_BREAK, "<br/>") + "</p>")
            else:
                h = prose(i, j, t).replace(VERSE_BREAK, '<br/>')
                opens = all(kk in ("h1", "h2", "part", "s2", "s3", "img") for kk, _ in ch[:j]) \
                    or ch[j - 1][0] in ("h1", "h2", "part", "s2", "s3")
                if opens and drops and isinstance(t, str) and (dk := _dc_key(t)) in drops and (i, j) not in backs:
                    dm = DROP_LEAD.match(h)
                    if dm:
                        h = dm.group(1) + f'<span class="dc">{dm.group(2)}</span>' + h[dm.end():]
                        parts.append(f'<p class="dc">{h}</p>')
                        continue
                # a stanza: its lines as printed, set apart from the next one
                vs = ' style="text-indent:0;text-align:left;margin:.9em 0"' if isinstance(t, str) and VERSE_BREAK in t else ""
                parts.append(f"<p{note_attrs(i, j)}{vs}>{h}</p>")
        notes = [(j, t) for j, (k, t) in enumerate(ch) if k == "fn"]
        if notes:
            # ponytail: notes stay out of the prose and keep their page order, tappable both ways (12-17)
            parts.append('<div class="notes" style="margin-top:2.5em;border-top:1px solid #999;padding-top:.5em;font-size:.85em">'
                         '<p style="font-weight:700">Notes</p>'
                         + "".join(f"<p{note_attrs(i, j)}>{prose(i, j, t)}</p>" for j, t in notes) + "</div>")
        if buy and i == len(files) - 1:  # the free part's last page: a link to the whole book
            parts.append(f'<p><a href="{html.escape(buy[0])}">{html.escape(buy[1])}</a></p>')
        c.content = "".join(parts)
        book.add_item(c)
        items.append(c)
        if sections:
            kids = []
            for lvl, t, sid in sections:
                link = epub.Link(f"ch{i+1}.xhtml#{sid}", t, f"ch{i+1}-{sid}")
                if lvl == 3 and kids:
                    head, sub = kids[-1] if isinstance(kids[-1], tuple) else (kids[-1], [])
                    kids[-1] = (head if isinstance(head, epub.Section) else
                                epub.Section(head.title, href=head.href), sub + [link])
                else:
                    kids.append(link)
            toc.append((epub.Section(_clean(name)[:120], href=f"ch{i+1}.xhtml"), kids))
        elif label is not None:
            toc.append(c)
        if group is not None and toc is group and ch and ch[0][0] == "part" and label == "":
            group[:] = [x for x in group if x is not c]
            top.append((epub.Section(_clean(name)[:120], href=f"ch{i+1}.xhtml"), group))
    book.toc = tuple(top)
    # 12-19 (distribution research): readers pass EPUBs on; 2,800+ books carried no trace of where they came
    # from. One small page after the last chapter (never on the book's pages), not in the contents.
    credit_page = epub.EpubHtml(title="About this EPUB", file_name="made-with.xhtml", lang=lang or "en")
    credit_page.content = ('<div style="margin-top:30%;text-align:center;font-size:.85em;color:#555">'
                      '<p>This EPUB was made from a PDF with ftak EPUB.</p>'
                      '<p><a href="https://epub.ftak.net/?s=book">epub.ftak.net</a>: PDFs up to 2,000 pages free. '
                      'Scanned books work too.</p></div>')
    if credit:  # paid books (key or one-book purchase) stay clean: the reader paid, no ad in it (user 12-19)
        book.add_item(credit_page)
        book.add_metadata("DC", "contributor", "ftak EPUB (epub.ftak.net)")
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = (["cover"] if cover and cover_page else []) + ["nav"] + items + ([credit_page] if credit else [])
    buf = BytesIO()
    # epub3_pages: ebooklib takes every element with epub:type and an id for a printed page ("page ¹" per note)
    epub.write_epub(buf, book, {"epub3_pages": False})
    return _opf_lang(pagelist.add_list(buf.getvalue(), page_marks), lang)

HEAD_B = 'PDF a mess on your Kindle or Kobo? Get it as a <span class="em">real book</span>.'

TRACK_JS = r"""// ponytail: a random id in localStorage joins this visit to its convert, paywall and payment in
// /funnel. no cookie, no account, never sent anywhere but this site
let V='',SRC='direct';
try{V=localStorage.getItem('v')||'';if(!V){V=Math.random().toString(36).slice(2)+Date.now().toString(36);localStorage.setItem('v',V)}}
 catch(e){V=Math.random().toString(36).slice(2)+Date.now().toString(36)}
try{const q=new URLSearchParams(location.search),rf=document.referrer?new URL(document.referrer).hostname:'';
 const now=q.get('s')||q.get('utm_source')||(rf&&rf!==location.hostname?rf.replace(/^www\./,''):'');
 SRC=localStorage.getItem('src')||now||'direct';if(!localStorage.getItem('src'))localStorage.setItem('src',SRC)}catch(e){}
// ponytail: a shelf key seen once (?k= or the thanks page) is kept here and sent as X-K, so
// losing the link does not drop a subscriber back to the free tier. the server still checks it
let K='';try{const k=new URLSearchParams(location.search).get('k'),o=localStorage.getItem('k');
 if(k){if(o&&o!==k)localStorage.setItem('k0',o);localStorage.setItem('k',k)}K=localStorage.getItem('k')||''}catch(e){}
// ponytail: big books run as a job and the page polls, so no request hits railway's 5-minute cut.
// resolves to a url to download from; errors carry .status like a plain fetch would
// 12-24: "not a comic" / "is a comic" is remembered per file (by size, never its name), so the paid run after it does the same
function lookSet(f,v){try{localStorage.setItem('look',JSON.stringify({s:f.size,v:v,t:Date.now()}))}catch(e){}}
// ?comic=1 on any link (a pass link too) keeps the pages as pictures without guessing; the reader's own tap still wins
function lookOf(f){try{const l=JSON.parse(localStorage.getItem('look')||'null');return l&&f&&l.s===f.size&&Date.now()-l.t<12096e5?l.v:/[?&]comic=1/.test(location.search)?'pages':''}catch(e){return ''}}
async function runJob(url,fd,hdr,tick){
 const fail=(st,t)=>{const er=new Error(st+': '+t);er.status=st;return er};
 // ponytail: in-app browsers (Reddit, Instagram on Android) hand over a file they later can't read, and the
 // upload dies in under a second before reaching us. copy it into memory first, so a bad pick fails here, clearly
 const f0=fd.get('f'),lk=lookOf(f0);if(lk)fd.set('look',lk);
 // ponytail (12-14, r/Onyx_Boox u/Needo76): a 250MB book on an Android phone failed this copy (out of memory),
 // not the pick. big files go up as picked
 if(f0&&f0.arrayBuffer&&!(f0.size>60*1024*1024)){let b;try{b=await f0.arrayBuffer()}catch(e){b=null}
  if(!b||!b.byteLength){const er=new Error('This browser could not read the file. Open epub.ftak.net in Chrome or Safari (not inside the Reddit or Instagram app), or save the PDF to your device first, then pick it again.');er.status='read';throw er}
  fd.set('f',new File([b],f0.name||'book.pdf',{type:'application/pdf'}))}
 let r;try{r=await fetch(url,{method:'POST',body:fd,headers:Object.assign({'X-Job':'1'},hdr||{})})}
 catch(e){const er=new Error('The upload did not reach the server. Check your connection and try again. If you opened this inside the Reddit or Instagram app, open epub.ftak.net in Chrome or Safari instead.');er.status='net';throw er}
 if(r.status!==202){if(!r.ok)throw fail(r.status,(await r.text()).slice(0,160));window.lastCap=r.headers.get('X-Cap')||'';return URL.createObjectURL(await r.blob())}
 const j=(await r.json()).job;window.curJob=j;
 try{localStorage.setItem('job',JSON.stringify({j:j,t:Date.now(),name:(fd.get('f')&&fd.get('f').name)||'book.pdf'}))}catch(e){}
 // ponytail (12-12): a worker that dies mid-book loses it (503 "restarted"); the tab still has the file, so it
 // sends it again once, by itself, instead of telling the reader to start over
 try{return await pollJob(j,tick)}
 catch(e){if(e.status===503&&/restarted/.test(e.message)&&!(hdr&&hdr['X-Retry-Of'])){ev('job_resend');
  return runJob(url,fd,Object.assign({},hdr||{},{'X-Retry-Of':j}),tick)}throw e}}
// ponytail (12-20, anotherlevl, paid): the finished EPUB used to save itself into Downloads, which "raises
// security red flags". now it waits in the tab as a blob and a Download button saves it. batch keeps auto-save
async function dlReady(u,name,anchor){let h=u;
 if(!/^blob:/.test(u)){try{const r=await fetch(u);if(r.ok)h=URL.createObjectURL(await r.blob())}catch(e){}}
 let a=document.getElementById('dlbtn');if(a)a.remove();
 a=document.createElement('a');a.id='dlbtn';a.href=h;a.download=name;a.textContent='Download '+name;
 a.style.cssText='display:inline-block;margin:12px 8px 0 0;background:#6b4ce6;color:#fff;border:0;border-radius:4px;'
  +'padding:12px 18px;font:inherit;font-weight:650;cursor:pointer;text-decoration:none;word-break:break-word';
 a.onclick=()=>{ev('dl_click',{why:name==='sample.epub'?'sample':window.previewDone?window.capKind:'full'});
  if(name!=='sample.epub'){const m=document.getElementById('msg');foundAsk(m&&m.contains(a)?m:a,K||location.pathname==='/onebook'?'paid':'free');savedNote(m&&m.contains(a)?m:a)}};(anchor||document.getElementById('msg')).after(a);
 try{a.scrollIntoView({behavior:'smooth',block:'center'})}catch(e){}return h}
// 12-24: "how did you find us?" Links miss most of it ("direct" is the 2nd source and pays), so ask once a book
// is really saved, or a pass is paid. Asked on at most two downloads, never again after an answer; order is
// shuffled so the first button does not win by its place. Readout per source in /funnel
const FOUND_A=['reddit','google','ai','youtube','friend'],FOUND_T={
 en:['How did you find us?','Reddit','Google','ChatGPT or another AI','YouTube','A friend','Somewhere else','Thanks, that helps.'],
 pt:['Como você nos encontrou?','Reddit','Google','ChatGPT ou outra IA','YouTube','Um amigo','Outro lugar','Obrigado, isso ajuda.'],
 es:['¿Cómo nos encontraste?','Reddit','Google','ChatGPT u otra IA','YouTube','Un amigo','Otro sitio','Gracias, eso ayuda.'],
 fr:['Comment nous avez-vous trouvés ?','Reddit','Google','ChatGPT ou une autre IA','YouTube','Un ami','Ailleurs','Merci, cela nous aide.'],
 de:['Wie hast du uns gefunden?','Reddit','Google','ChatGPT oder eine andere KI','YouTube','Freunde','Woanders','Danke, das hilft.'],
 it:['Come ci hai trovato?','Reddit','Google','ChatGPT o un’altra IA','YouTube','Un amico','Altrove','Grazie, ci aiuta.'],
 nl:['Hoe heb je ons gevonden?','Reddit','Google','ChatGPT of een andere AI','YouTube','Een vriend','Ergens anders','Bedankt, dat helpt.']};
// 12-25 (a buyer, iPhone): they tapped Download and could not find the book. Say where the phone puts it
const SAVED_T={
 en:['Saved. On an iPhone or iPad it is in the Files app, in Downloads. Tap it there to open it in Books.','Saved. It is in your Downloads folder.'],
 pt:['Salvo. No iPhone ou iPad ele fica no app Arquivos, em Downloads. Toque nele ali para abrir no app Livros.','Salvo. Está na sua pasta Downloads.'],
 es:['Guardado. En un iPhone o iPad está en la app Archivos, en Descargas. Tócalo ahí para abrirlo en Libros.','Guardado. Está en tu carpeta Descargas.'],
 fr:["Enregistré. Sur iPhone ou iPad, il est dans l'app Fichiers, dans Téléchargements. Touchez-le pour l'ouvrir dans Livres.",'Enregistré. Il est dans votre dossier Téléchargements.'],
 de:['Gespeichert. Auf iPhone oder iPad liegt es in der App Dateien unter Downloads. Tippe es dort an, um es in Bücher zu öffnen.','Gespeichert. Es liegt in deinem Downloads-Ordner.'],
 it:["Salvato. Su iPhone o iPad si trova nell'app File, in Download. Toccalo lì per aprirlo in Libri.",'Salvato. Si trova nella cartella Download.'],
 nl:['Opgeslagen. Op een iPhone of iPad staat het in de app Bestanden, bij Downloads. Tik er daar op om het in Boeken te openen.','Opgeslagen. Het staat in je map Downloads.']};
function savedNote(at){let p=document.getElementById('savednote');if(p)p.remove();
 const T=SAVED_T[(document.documentElement.lang||'en').slice(0,2)]||SAVED_T.en,
  ios=/iPhone|iPad|iPod/.test(navigator.userAgent)||(/Macintosh/.test(navigator.userAgent)&&navigator.maxTouchPoints>1);
 p=document.createElement('p');p.id='savednote';p.setAttribute('role','status');p.style.cssText='margin:12px 0 0;font-size:14px;color:#1b1916';
 p.textContent=T[ios?0:1];at.after(p)}
function foundAsk(at,st){if(!at||document.getElementById('foundq'))return;
 try{const n=+(localStorage.getItem('foundn')||0);if(localStorage.getItem('found')||n>=2)return;localStorage.setItem('foundn',n+1)}catch(e){return}
 const T=FOUND_T[(document.documentElement.lang||'en').slice(0,2)]||FOUND_T.en,d=document.createElement('div'),q=document.createElement('p');
 d.id='foundq';d.style.cssText='margin-top:16px;font-size:14px';q.id='foundl';q.style.cssText='margin:0 0 8px';q.textContent=T[0];d.append(q);
 d.setAttribute('role','group');d.setAttribute('aria-labelledby','foundl');
 FOUND_A.map((a,i)=>[a,T[i+1],Math.random()]).sort((x,y)=>x[2]-y[2]).concat([['other',T[6]]]).forEach(([a,t])=>{
  const b=document.createElement('button');b.type='button';b.dataset.found=a;b.textContent=t;
  b.style.cssText='margin:0 6px 6px 0;background:#fffdf8;color:#5b564d;border:1px solid #d3ccbe;border-radius:6px;padding:10px 14px;font:inherit;font-size:13px;cursor:pointer';
  b.onclick=()=>{ev('found_via',{why:a,status:st});try{localStorage.setItem('found',a)}catch(e){}
   q.style.margin='0';q.setAttribute('role','status');d.replaceChildren(q);q.textContent=T[7]};d.append(b)});
 at.after(d);ev('found_show',{status:st})}
// ponytail (12-12, user: "say it's running in the background and mail the book"): a free book still
// converting after a minute offers to mail it; a paid one is mailed to the buyer anyway
function mailAsk(show){let d=document.getElementById('mailask');
 if(!show){if(d)d.remove();return}
 if(d||document.getElementById('email').value)return;
 d=document.createElement('div');d.id='mailask';d.style.cssText='margin-top:10px;font-size:14px';
 d.innerHTML='Taking a while? Leave your email and we will send you the book when it is ready, so you can close this tab.<br>'
  +'<input id="mailaskin" type="email" placeholder="your email" style="max-width:260px;margin-top:6px;background:#f4f0e7;border:1px solid #e4ded2;border-radius:4px;padding:9px 11px;font:inherit;font-size:14px"> '
  +'<button id="mailaskbtn" style="'+BTN+'">Email it to me</button>';
 msg.after(d);
 document.getElementById('mailaskbtn').onclick=async()=>{const v=document.getElementById('mailaskin').value.trim();
  if(!/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(v)){document.getElementById('mailaskin').focus();return}
  try{const q=await fetch('/job/'+window.curJob+'/email',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({email:v})});
   if(!q.ok)throw 0;d.textContent='Thanks. We will email the book to '+v+' as soon as it is ready. You can close this tab.';ev('mail_ask')}
  catch(e){d.textContent='That did not work. Keep this tab open, the book still downloads here.'}}}
// ponytail: the job id sits in localStorage, so closing the tab and opening the site again within the
// hour picks the book back up. no email provider needed
function pendingJob(){try{const p=JSON.parse(localStorage.getItem('job')||'null');
 if(p&&Date.now()-p.t<21600000)return p;localStorage.removeItem('job')}catch(e){}return null}
// 12-26 (a buyer): the clock moved only when a status answer came, so one hung request on a phone froze it, and they
// restarted a book that was still running. It ticks by itself now, a hung request is dropped, the screen stays on
async function pollJob(j,tick){
 let last,wl;const t1=Date.now(),timer=setInterval(()=>{if(last&&tick)tick(Math.round((Date.now()-t1)/1000),last)},1000);PCT=0;
 try{navigator.wakeLock.request('screen').then(w=>{if(wl===0)w.release();else wl=w}).catch(()=>{})}catch(e){}
 try{return await pollJob_(j,s=>{last=s;if(s.pct>PCT)PCT=s.pct})}
 finally{clearInterval(timer);PCT=0;if(wl)wl.release().catch(()=>{});wl=0}}
async function pollJob_(j,got){
 const fail=(st,t)=>{const er=new Error(st+': '+t);er.status=st;return er},t0=Date.now();
 const end=()=>{try{localStorage.removeItem('job')}catch(e){}};
 for(;;){
  await new Promise(z=>setTimeout(z,2500));
  const secs=Math.round((Date.now()-t0)/1000);if(secs>21600)throw fail(504,'took too long');
  let s;const ab=new AbortController(),late=setTimeout(()=>ab.abort(),15000);
  try{const q=await fetch('/job/'+j,{cache:'no-store',signal:ab.signal});if(q.status===404){end();throw fail(502,'job lost')}s=await q.json()}
  catch(e){if(e.status)throw e;continue}finally{clearTimeout(late)}
  got(s);
  if(s.state==='done'){end();window.lastCap=s.cap||'';return '/job/'+j+'/epub'}
  if(s.state==='taken'&&location.pathname==='/onebook'){end();return '/job/'+j+'/epub'}  // a paid copy is kept 7 days
  if(s.state==='taken'){end();throw fail('taken','This book is done and was already downloaded, from the email link or another tab. Check your Downloads folder.')}
  if(s.state==='error'){end();throw fail(s.status,JSON.stringify({detail:s.detail}).slice(0,200))}
 }}
// ponytail: any failure ends with "email it to us", so a broken book becomes a fixed one (and a test case)
function failHtml(e){if(e&&e.status==='taken')return 'This book is done and was already downloaded, from the email link or another tab. Check your Downloads folder.';
 const t=String(e&&e.message||e||'Something went wrong.'),x=t.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);
 if(e&&e.status===429||/__SUPPORT__/.test(t))return x;
 return x+'<br><br>Email the PDF to <a href="mailto:__SUPPORT__?subject='+encodeURIComponent('PDF that failed on epub.ftak.net')+'">__SUPPORT__</a> so we can fix the converter for files like it. We rerun it once the fix is in and send you the download link.'}
let PCT=0;function clock(n){return Math.floor(n/60)+':'+String(n%60).padStart(2,'0')+(PCT?', '+PCT+'%':'')}
function ev(n,x){try{navigator.sendBeacon('/e',JSON.stringify(Object.assign({n:n,v:V,src:SRC},x||{})))}catch(e){}}
// ponytail (12-05, P-gift-kindle): headline test on the English landing. B names the pain and who
// it is for (gabrielbuzziv's rule: pain + who + promise). half the visitors, kept per browser, ?h=a|b
// forces one. the view beacon carries h; checkouts join it by v. readout 12-19
let H='';try{if(location.pathname==='/'&&document.documentElement.lang==='en'){const f=new URLSearchParams(location.search).get('h');
 H=(f==='a'||f==='b')?f:(localStorage.getItem('h')||(Math.random()<.5?'a':'b'));localStorage.setItem('h',H);
 const h1=document.querySelector('.hero h1');if(H==='b'&&h1)h1.innerHTML=HEAD_B}}catch(e){}
ev('view',Object.assign({path:location.pathname},H?{h:H}:{}));
""".replace("__SUPPORT__", SHELF_MAIL).replace("HEAD_B", json.dumps(HEAD_B))

PAGE_CSS = """
.hol{background:#1f3d2b;color:#f3efe4;font-size:15px;line-height:1.45;position:relative;padding:10px 46px;text-align:center}
.hol p{margin:0}.hol a{color:#ffd98a;font-weight:600}
.holtag{display:inline-block;background:#b8322a;color:#fff;border-radius:99px;padding:1px 9px;font-size:11px;letter-spacing:.08em;text-transform:uppercase;margin-right:6px;vertical-align:2px}
.hol #holx{position:absolute;right:8px;top:50%;transform:translateY(-50%);background:none;border:0;color:#f3efe4;font-size:22px;line-height:1;cursor:pointer;padding:6px}
.psheet{position:fixed;inset:0;z-index:60;background:rgba(27,25,22,.45);display:flex;align-items:flex-end}
.psheet>div{background:#fffdf8;color:#1b1916;width:100%;border-radius:14px 14px 0 0;padding:20px 20px calc(20px + env(safe-area-inset-bottom));box-shadow:0 -6px 24px rgba(0,0,0,.18)}
.psheet h3{margin:0 0 6px;font-size:19px;line-height:1.3}.psheet p{margin:0 0 14px;font-size:15px;color:#5b564d}
.psheet .pspay{display:block;text-align:center;background:#6b4ce6;color:#fff;border-radius:6px;padding:14px;font-weight:650;font-size:17px;text-decoration:none}
.psheet .psx{display:block;margin:4px auto 0;background:none;border:0;color:#5b564d;font:inherit;font-size:14px;padding:8px;cursor:pointer}
.snow{position:fixed;inset:0;pointer-events:none;z-index:50;overflow:hidden}
.snow i{position:absolute;top:-12px;border-radius:50%;background:#c9d3df;opacity:.85;animation:fall linear infinite}
@keyframes fall{to{transform:translate3d(var(--dx),105vh,0)}}
@media (prefers-reduced-motion:reduce){.snow{display:none}}
:root{--bg:#faf7f0;--panel:#fffdf8;--well:#f4f0e7;--line:#e4ded2;--line2:#d3ccbe;
--txt:#1b1916;--dim:#5b564d;--faint:#6f685b;--acc:#6b4ce6;--acc2:#553bc4;--ok:#1f7a4d;
--serif:"Newsreader",Georgia,"Times New Roman",serif;
--sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
--mono:"JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,monospace}
*{box-sizing:border-box}
body{margin:0;color:var(--txt);font-family:var(--sans);-webkit-font-smoothing:antialiased;
background:linear-gradient(var(--line),var(--line)) calc(50% - 490px) 0/1px 100% no-repeat,
linear-gradient(var(--line),var(--line)) calc(50% + 490px) 0/1px 100% no-repeat,var(--bg)}
html{scroll-behavior:smooth;scroll-padding-top:84px}
::selection{background:#e4dcff;color:var(--txt)}
code,.mono{font-family:var(--mono)}
.wrap{max-width:940px;margin:0 auto;padding:0 20px 72px}
a{color:var(--acc2)}
header.top{position:sticky;top:12px;z-index:20;display:flex;align-items:center;gap:6px;
max-width:640px;margin:14px auto 0;padding:7px 7px 7px 18px;border:1px solid var(--line);border-radius:99px;
background:rgba(255,253,248,.84);-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);
box-shadow:0 10px 30px -18px rgba(40,30,90,.35)}
.navl{display:flex;gap:2px;margin-left:auto}
.navl a{white-space:nowrap;color:var(--dim);text-decoration:none;font-size:13.5px;padding:7px 10px;border-radius:99px}
.navl a:hover{color:var(--txt);background:var(--well)}
.navgo{background:var(--txt);color:var(--panel);text-decoration:none;font-size:13.5px;font-weight:600;
padding:9px 16px;border-radius:99px;white-space:nowrap}
.navgo:hover{background:var(--acc2)}
.navl a:focus-visible,.navgo:focus-visible,.mark:focus-visible{outline:2px solid var(--acc2);outline-offset:2px}
.mark{color:var(--txt);text-decoration:none;display:flex;align-items:baseline;gap:9px;font-family:var(--serif);font-weight:500;
letter-spacing:-.2px;font-size:19px}
.mark .dot{width:8px;height:8px;border-radius:50%;background:var(--acc);align-self:center}
.mark .to{color:var(--faint);font-weight:400;font-size:13px;letter-spacing:0}
.pill{font-family:var(--mono);font-size:11.5px;color:var(--dim);border:1px solid var(--line);
border-radius:99px;padding:5px 11px}
.pill b{color:var(--ok);font-weight:500}
.hero{text-align:center;padding:44px 0 0}
h1{font-family:var(--serif);font-size:clamp(40px,7vw,66px);line-height:1.04;
letter-spacing:-.035em;margin:0 auto;font-weight:400;text-wrap:balance}
h1 .em{color:var(--acc)}
.lede{color:var(--dim);font-size:clamp(15.5px,1.9vw,18px);line-height:1.6;margin:16px auto 0;max-width:46ch}
.facts{display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin:20px 0 0}
.fact{font-family:var(--mono);font-size:12px;color:var(--dim);border:1px solid var(--line);
border-radius:4px;padding:6px 10px}
.fact b{color:var(--txt);font-weight:500}
.stage{margin-top:30px;padding:20px;border-radius:20px;border:1px solid var(--line);
background:radial-gradient(70% 90% at 0% 0%,#ddd2ff 0%,rgba(221,210,255,0) 70%),
radial-gradient(60% 80% at 100% 100%,#f7d6bd 0%,rgba(247,214,189,0) 70%),
linear-gradient(160deg,#ece5fa,#f5ede4)}
.stage .card{border-color:rgba(27,25,22,.08);border-radius:10px;
box-shadow:0 1px 2px rgba(27,25,22,.05),0 24px 48px -28px rgba(50,30,130,.45)}
.reads{text-align:center;font-size:12px;color:var(--faint);margin:18px 0 0;letter-spacing:.02em}
.reads i{display:inline-block;width:3px;height:3px;border-radius:50%;background:var(--line2);vertical-align:middle;margin:0 10px}
.grid2{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,.95fr);gap:16px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:20px}
.card.convert{display:flex;flex-direction:column}
.card h2{font-family:var(--serif);font-size:14.5px;font-weight:500;margin:0 0 14px;letter-spacing:0}
.drop{border:1.5px dashed var(--line2);border-radius:6px;padding:26px 16px;text-align:center;
cursor:pointer;transition:border-color .15s;background:var(--well)}
.card.convert .drop{flex:1;display:flex;flex-direction:column;justify-content:center}
.drop:hover,.drop.over{border-color:var(--acc)}
.drop b{display:block;font-size:15px;font-weight:600;margin-bottom:4px}
.drop span{color:var(--faint);font-size:12.5px}
.row{display:flex;gap:9px;margin-top:12px}
.row input{flex:1;min-width:0;background:var(--well);border:1px solid var(--line);color:var(--txt);
border-radius:4px;padding:10px 11px;font:inherit;font-size:13px;transition:border-color .15s}
.row input::placeholder{color:var(--faint)}
.row input:hover{border-color:var(--line2)}
.row input:focus-visible{outline:none;border-color:var(--acc)}
.go{width:100%;margin-top:12px;background:var(--acc);color:#fff;border:0;border-radius:6px;
padding:13px 20px;font:inherit;font-size:14.5px;font-weight:700;cursor:pointer;
transition:background .15s}
.go:hover{background:var(--acc2)}
.go:focus-visible{outline:2px solid var(--acc2);outline-offset:2px}
.go:disabled{opacity:.55;cursor:wait}
.ghost-btn{width:100%;margin-top:9px;background:transparent;border:1px solid var(--line2);
color:var(--dim);border-radius:6px;padding:10px 16px;font:inherit;font-size:13px;cursor:pointer;
transition:border-color .15s,color .15s}
.ghost-btn:hover{color:var(--txt);border-color:#bdb4a4}
#msg{margin-top:11px;font-size:13.5px;min-height:20px;color:var(--dim)}
#msg.err{color:#a3301f}#msg.ok{color:var(--ok)}
#next{margin-top:14px;padding-top:12px;border-top:1px dashed var(--line2)}
#next .next-q{font-size:13.5px;color:var(--dim);margin:0 0 4px}
#next .ghost-btn.on{color:var(--txt);border-color:var(--txt)}
#wantf{margin-top:10px}
.proof .rows{margin:0;padding:0;list-style:none;border-top:1px solid var(--line)}
.proof .rows li{display:flex;gap:12px;justify-content:space-between;align-items:baseline;
padding:9px 0;border-bottom:1px solid var(--line);font-size:13px}
.proof .rows .k{color:var(--faint)}
.proof .rows .v{color:var(--txt);font-family:var(--mono);font-size:12px;text-align:right}
h2{font-family:var(--serif);font-size:19px;font-weight:500;letter-spacing:-.2px;margin:42px 0 14px}
.fixes{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.fix{background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.fx{padding:14px 16px 16px}
.fix b{display:block;font-family:var(--serif);font-size:17px;line-height:1.25;font-weight:500}
.fix p{margin:6px 0 0;font-size:13.5px;line-height:1.55;color:var(--dim)}
.viz{height:118px;display:flex;align-items:center;justify-content:center;gap:14px;border-bottom:1px solid var(--line)}
.v-para{background:linear-gradient(160deg,#e6defd,#f3eefc)}
.v-toc{background:linear-gradient(160deg,#f8e2d1,#fbf0e6)}
.v-scan{background:linear-gradient(160deg,#dcebe2,#eef5f0)}
.viz .pg{width:58px;height:78px;background:var(--panel);border-radius:3px;padding:10px 8px;display:flex;flex-direction:column;gap:5px;
box-shadow:0 1px 2px rgba(27,25,22,.08),0 10px 20px -12px rgba(27,25,22,.35)}
.viz .pg i{display:block;height:3px;border-radius:2px;background:#d3ccbe}
.v-para .pg:first-child i:nth-child(odd){width:62%}.v-para .pg:first-child i:nth-child(even){width:80%}
.v-para .book1 i{background:var(--acc);opacity:.55}.v-para .book1 i:first-child{margin-left:9px}
.v-toc .pg{width:70px}.v-toc .pg i{position:relative;margin-left:9px;width:calc(100% - 9px)}
.v-toc .pg i::before{content:"";position:absolute;left:-9px;top:-1px;width:5px;height:5px;border-radius:50%;background:#d98a52}
.v-toc .pg i:nth-child(2){width:60%}.v-toc .pg i:nth-child(4){width:72%}
.v-scan .scan{transform:rotate(-4deg);background:repeating-linear-gradient(180deg,#b9b4a8 0 2px,transparent 2px 7px),
linear-gradient(135deg,#e9e4d8,#cfc9bb);filter:blur(.4px)}
.v-scan .pg:last-child i{background:#1f7a4d;opacity:.5}
.fix .tag{display:block;font-family:var(--mono);font-size:11px;letter-spacing:.06em;
text-transform:uppercase;color:var(--acc);margin-bottom:6px}
.links{display:flex;flex-wrap:wrap;gap:9px;margin-top:34px}
.links a{font-size:13px;text-decoration:none;border:1px solid var(--line2);border-radius:4px;
padding:9px 12px;color:var(--dim);background:var(--panel);transition:border-color .15s,color .15s}
.links a:hover{color:var(--txt);border-color:#bdb4a4}
footer{margin-top:34px;padding-top:16px;border-top:1px solid var(--line);color:var(--faint);
font-size:12.5px;display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center}
footer .mono{font-size:11.5px}
#demo{display:block;width:100%;max-width:340px;height:auto;aspect-ratio:9/13;margin:4px auto 0}
.democap{margin:10px 0 0;font-size:13px;line-height:1.55;color:#5b564d}
.lines{margin-top:14px;border-top:1px solid var(--line);padding-top:12px}.lines summary{cursor:pointer;font-size:13px;color:var(--txt)}.lines[open] summary{margin-bottom:12px}
.pane-t{display:flex;justify-content:space-between;gap:10px;font-size:12px;color:var(--faint);margin:0 0 7px}
.pane-t .v{font-family:var(--mono);font-size:11.5px}
.pdfpage{background:var(--well);border:1px solid var(--line);border-radius:4px;padding:10px 14px 9px;font-family:var(--serif)}
.pdfpage .cut{display:flex;justify-content:space-between;gap:10px;font-size:10.5px;color:var(--faint)}
.pdfpage .cut em{font-style:normal;font-family:var(--sans);font-size:11px}
.pdfpage h3,.book h3{font-family:var(--serif);font-size:14px;font-weight:600;margin:8px 0 3px}
.ln{display:flex;gap:8px;font-size:12px;line-height:1.6;color:var(--dim)}
.ln span{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ln i{font-style:normal;color:var(--faint);font-family:var(--sans)}
.ln:last-of-type{margin-bottom:6px}
.book{background:var(--panel);border:1px solid var(--line2);border-radius:4px;padding:11px 14px 13px}
.book h3{margin-top:0}
.book p{font-family:var(--serif);font-size:13.5px;line-height:1.6;margin:0;text-indent:1.3em;color:var(--txt)}
.book h3+p{text-indent:0}
.said{display:flex;gap:10px;overflow-x:auto;scrollbar-width:none;-webkit-overflow-scrolling:touch}
.said::-webkit-scrollbar{display:none}
.said:focus-visible{outline:2px solid var(--acc);outline-offset:3px}
.said figure{flex:0 0 min(300px,80vw);margin:0;background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:18px 18px 16px;display:flex;flex-direction:column}
.said blockquote{margin:0;font-family:var(--serif);font-size:18px;line-height:1.4;letter-spacing:-.005em}
.said figcaption{margin-top:auto;padding-top:12px;font-size:13px;line-height:1.5;color:var(--faint)}
.said b,.feat b{color:var(--txt);font-weight:600}
.said figcaption a{color:inherit}.said figcaption a:hover{color:var(--txt)}
.feat{margin:14px 0 0;font-size:14px;line-height:1.6;color:var(--dim)}
.prices{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.price{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:16px;display:flex;flex-direction:column}
.price h3{font-family:var(--serif);font-size:15px;font-weight:600;margin:0}
.price .amt{font-family:var(--mono);font-size:12.5px;color:var(--txt);margin:3px 0 10px}
.price p{margin:0 0 14px;font-size:13px;line-height:1.55;color:var(--dim);flex:1}
.price a{display:block;text-align:center;text-decoration:none;border:1px solid var(--line2);border-radius:6px;
padding:10px 14px;font-size:13px;color:var(--txt);transition:border-color .15s}
.price a:hover{border-color:var(--acc)}
.price .here{font-size:13px;color:var(--faint);padding:10px 0;border-top:1px solid var(--line)}
.faq{border-top:1px solid var(--line);max-width:70ch}
.faq details{border-bottom:1px solid var(--line)}
.faq summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;gap:16px;
padding:13px 0;font-size:15px;font-weight:600}
.faq summary::-webkit-details-marker{display:none}
.faq summary::after{content:"+";color:var(--faint);font-weight:400}
.faq details[open] summary::after{content:"\\2212"}
.faq summary:focus-visible{outline:2px solid var(--acc2);outline-offset:2px}
.faq p{margin:0 0 14px;font-size:14px;line-height:1.6;color:var(--dim)}
.end{margin-top:44px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:14px 24px;
background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:20px}
.end p{margin:0;font-family:var(--serif);font-size:22px;letter-spacing:-.01em}
.end .go{width:auto;margin:0;padding:13px 28px}
@media(max-width:720px){.grid2{grid-template-columns:minmax(0,1fr)}.fixes{grid-template-columns:1fr}
.prices{grid-template-columns:1fr}
h1{letter-spacing:-.015em}}
@media(max-width:1020px){body{background:var(--bg)}}
@media(max-width:560px){header.top{padding:6px 6px 6px 14px;margin-top:10px}.navl{display:none}.navgo{margin-left:auto}
.hero{padding-top:30px}.facts .fact:first-child,.facts .fact:nth-child(4){display:none}.stage{padding:10px;border-radius:14px;margin-top:32px}.pill{display:none}.card{padding:16px}}
"""

PAGE_HEAD = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/fonts.css">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/icon.png" sizes="192x192"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>PDF to EPUB - real chapters, real paragraphs, free</title>
<meta name="description" content="Free PDF to EPUB with real chapters, a clickable table of contents, scanned books read with OCR. No signup, no watermark, nothing stored.">
<meta property="og:title" content="PDF to EPUB - real chapters, real paragraphs, free">
<meta property="og:description" content="No signup, no watermark, nothing stored. Scans read with OCR.">
<meta property="og:site_name" content="ftak EPUB">
<meta property="og:image" content="https://epub.ftak.net/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="A PDF page with tiny text and split words on an e-reader, next to the same page as a clean EPUB chapter">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="https://epub.ftak.net/og.png">
__ALT__
<script type="application/ld+json">__FAQLD__</script>
<script type="application/ld+json">__APPLD__</script>
<style>__CSS__</style>__CFB__</head><body>
<aside class="hol" id="hol" hidden><p><span class="holtag">Christmas</span> <span id="holmsg">12 months of Shelf, paid once.</span> <a href="/go/holiday?why=banner">Get the pass</a></p><button type="button" id="holx" aria-label="Close">&times;</button></aside>
<div class="wrap">
<header class="top">
  <a class="mark" href="#top"><span class="dot"></span>ftak EPUB</a>
  <nav class="navl"><a href="#prices">Prices</a><a href="#faq">Questions</a><a href="/guides">Guides</a></nav>
  <a class="navgo" href="#drop" id="navgo">Convert a PDF</a>
</header>

<section class="hero" id="top">
<h1>Your PDF, as a <span class="em">real book</span>.</h1>
<p class="lede">Real chapters, real paragraphs. Free, no signup, nothing kept.</p>
<div class="facts mono">
  <span class="fact">PDF not kept &middot; <b>no account</b></span>
  <span class="fact"><b>1GB</b> / 2,000 pages</span>
  <span class="fact">Scans: OCR free for <b>__FREEOCR__ pages</b></span>
  <span class="fact">EPUB3, Kindle, Kobo, Apple Books</span>
  <span class="fact" id="st" hidden></span>
</div>

</section>

<div class="stage"><div class="grid2">
  <div class="card convert">
    <h2>Convert a PDF</h2>
    <div id="drop" class="drop"><b>Drop a PDF here</b><span>or click to choose one</span></div>
    <input id="file" type="file" accept=".pdf,.djvu,.djv" hidden>
    <div class="row">
      <input id="title" placeholder="Title (optional)" maxlength="120">
      <input id="author" placeholder="Author (optional)" maxlength="120">
    </div>
    <div class="row"><input id="email" placeholder="Email (optional) - for big files and the paid tier"></div>
    <button class="go" id="go">Convert to EPUB</button>
    <button class="ghost-btn" id="sample">Try it with a sample PDF</button>
    <div id="msg"></div>
    <div id="next" hidden>
      <p class="next-q">Six things I might build next. Want one?</p>
      <button class="ghost-btn" data-want="kindle">Send it to my Kindle by email, no cable</button>
      <button class="ghost-btn" data-want="translate">Translate this book into another language</button>
      <button class="ghost-btn" data-want="articles">Web articles and newsletters: the ones you save, as one EPUB every week</button>
      <button class="ghost-btn" data-want="desktop">Mac app: converts offline, no page limit</button>
      <button class="ghost-btn" data-want="audio">Listen to this book: audiobook with a voice per character</button>
      <button class="ghost-btn" data-want="telegram">Telegram bot: send it a PDF, get the EPUB back in the chat</button>
      <div id="deskq" hidden><p class="next-q">It is not built yet. Would you pay $9 once for it?</p>
        <button type="button" class="ghost-btn" data-desk="yes">Yes, $9 once is fine</button>
        <button type="button" class="ghost-btn" data-desk="no">No, not for me</button></div>
      <p class="next-q" id="deskno" hidden>Thanks, that helps me decide.</p>
      <form id="wantf" hidden>
        <p class="next-q">Not built yet. Leave your email and you will hear first if it ships.</p>
        <div class="row"><input id="wante" type="email" required placeholder="Your email" maxlength="120"></div>
        <button class="go" type="submit">Notify me</button>
      </form>
      <p class="next-q" id="wantok" hidden>Thanks. You are on the list.</p>
      <div id="trp" hidden>
        <p class="next-q">Translate this book: the same EPUB, every chapter, note and caption in another language. $2 up to about 50 pages, $5 for a longer book; with a pass, your first one is free.</p>
        <div class="row"><select id="trl" aria-label="Language" style="padding:9px 11px;font:inherit;border-radius:4px"></select></div>
        <button class="go" id="trgo">Translate this book</button>
        <p class="next-q" id="trmsg" aria-live="polite"></p>
      </div>
    </div>
  </div>

  <div class="card proof">
    <h2>The actual output</h2>
    <video id="demo" width="720" height="1040" muted loop playsinline preload="none" poster="/demo.jpg" src="/demo.mp4" aria-label="__DEMOCAP__"></video>
    <p class="democap">__DEMOCAP__</p>
    <details class="lines"><summary>__DEMOSUM__</summary>
    <div class="pane-t"><span>The sample PDF, page 1</span><span class="v">__PARAS__ printed lines</span></div>
    <div class="pdfpage">
      <div class="cut"><s>__RUNHEAD__</s><em>removed</em></div>
      <h3>__HEAD1__</h3>
      __PDFLINES__
      <div class="cut"><s>__PAGENO__</s><em>removed</em></div>
    </div>
    <div class="pane-t" style="margin-top:12px"><span>The same page in the EPUB</span><span class="v">__EPARAS__ paragraphs, __TOCN__ chapters</span></div>
    <div class="book"><h3>__HEAD1__</h3>__BOOKPARAS__</div>
    </details>
  </div>
</div></div>
<p class="reads mono" aria-label="Opens on">Kindle <i></i> Kobo <i></i> Apple Books <i></i> Boox <i></i> KOReader</p>

<h2>What it repairs</h2>
<div class="fixes">
  <div class="fix"><div class="viz v-para" aria-hidden="true"><div class="pg"><i></i><i></i><i></i><i></i></div><div class="pg book1"><i></i><i></i><i></i></div></div>
    <div class="fx"><span class="tag">paragraphs</span><b>One paragraph per paragraph</b>
    <p>Lines the PDF broke at the page edge join back into whole paragraphs.</p></div></div>
  <div class="fix"><div class="viz v-toc" aria-hidden="true"><div class="pg"><i></i><i></i><i></i><i></i><i></i></div></div>
    <div class="fx"><span class="tag">chapters</span><b>Headings become chapters</b>
    <p>Your reader gets a table of contents you can tap to jump between chapters.</p></div></div>
  <div class="fix"><div class="viz v-scan" aria-hidden="true"><div class="pg scan"></div><div class="pg"><i></i><i></i><i></i><i></i></div></div>
    <div class="fx"><span class="tag">scans</span><b>Scans get OCR</b>
    <p>Photographed pages are read into real text you can search and resize.</p></div></div>
</div>

<h2>From readers</h2>
<div class="said" tabindex="0" role="region" aria-label="Reader quotes">
  <figure><blockquote>&ldquo;Much better than the native Calibre conversion, and better than any other PDF to EPUB converter websites I&rsquo;ve seen.&rdquo;</blockquote>
    <figcaption><b>u/Unidentified_Snail</b> on Reddit, after a 1,058-page history book with 2,800 notes</figcaption></figure>
  <figure><blockquote>&ldquo;I have tried other &lsquo;free converters&rsquo;, but they fail miserably. &hellip; it&rsquo;s exactly like a normal ePub book.&rdquo;</blockquote>
    <figcaption><b>u/Sad_Yam1176</b> on <a href="https://www.reddit.com/r/eink/comments/1yt7jtm/_/19uoilcfd6fs1/" rel="nofollow noopener" target="_blank">Reddit</a>, a buyer, after two scanned novels</figcaption></figure>
  <figure><blockquote>&ldquo;This is a truly excellent conversion! &hellip; The OCR / logic is top notch.&rdquo;</blockquote>
    <figcaption><b>Mike, US</b>, a Holiday pass buyer, after a 520-page scanned novel</figcaption></figure>
  <figure><blockquote>&ldquo;So far I&rsquo;ve been really impressed. I have a huge collection of old PDFs that are clamouring to make the transition to the age of the tiny e-reader.&rdquo;</blockquote>
    <figcaption><b>Nick, UK</b>, a Batch pass buyer, after 4 scanned books of 700 to 1,500 pages</figcaption></figure>
  <figure><blockquote>&ldquo;You took a poor-quality PDF and made a high-quality epub.&rdquo;</blockquote>
    <figcaption><b>anotherlevl</b></figcaption></figure>
  <figure><blockquote>&ldquo;I tried others before but yours work better in converting PDF to a good EPUB format.&rdquo;</blockquote>
    <figcaption><b>Anugrah, Indonesia</b></figcaption></figure>
  <figure><blockquote>&ldquo;Using eg Calibre &hellip; with mostly pretty horrific results. Your service was pretty good compared with previous options!!&rdquo;</blockquote>
    <figcaption><b>A reader in Sweden</b>, after a 440-page scanned novel long out of print</figcaption></figure>
  <figure><blockquote>&ldquo;My 320-page book with 150+ pictures came out at 23&nbsp;MB with no embedded fonts and went straight into Draft2Digital.&rdquo;</blockquote>
    <figcaption><b>A self-published author</b>, whose own Pages export was over 100&nbsp;MB</figcaption></figure>
  <figure><blockquote>&ldquo;It was perfect. the text is readable and each chapter is correctly linked to the right page.&rdquo;</blockquote>
    <figcaption><b>A reader</b>, after a 492-page scanned book</figcaption></figure>
  <figure><blockquote>&ldquo;It looks great on my device, no issues with the pages so far.&rdquo;</blockquote>
    <figcaption><b>A buyer</b>, after a 368-page scanned book</figcaption></figure>
  <figure><blockquote>&ldquo;The first file I processed was a short book, and the conversion was great.&rdquo;</blockquote>
    <figcaption><b>A Holiday pass buyer</b></figcaption></figure>
  <figure><blockquote>&ldquo;in total is very good&rdquo;</blockquote>
    <figcaption><b>IulianXD</b> on <a href="https://www.reddit.com/r/ebooks/comments/1ykes5d/_/19u9vkah0b5sw/" rel="nofollow noopener" target="_blank">Reddit</a>, after a book in Romanian</figcaption></figure>
</div>
<script>
// 12-24: the quotes drift sideways, slowly, in a loop. Hover, focus or touch stops them; a swipe moves them.
// Reduced motion, or no script: a plain row to swipe.
(function(){const r=document.querySelector('.said');
if(!r||matchMedia('(prefers-reduced-motion:reduce)').matches)return;
[...r.querySelectorAll('figure')].forEach(f=>{const c=f.cloneNode(true);c.setAttribute('aria-hidden','true');
 c.querySelectorAll('a').forEach(a=>a.tabIndex=-1);r.appendChild(c)});
let x=0,last=0,hold=0,over=false,seen=false,on=false;
const figs=r.querySelectorAll('figure'),loop=()=>figs[figs.length/2].offsetLeft-figs[0].offsetLeft;
function step(t){if(!seen){on=false;return}
 const dt=Math.min(t-last,50);last=t;
 if(over||t<hold||r.matches(':focus-visible,:has(:focus-visible)'))x=r.scrollLeft;
 else{if(Math.abs(r.scrollLeft-x)>2)x=r.scrollLeft;x+=dt*.025;const w=loop();if(x>=w)x-=w;r.scrollLeft=x}
 requestAnimationFrame(step)}
r.addEventListener('pointerenter',e=>{if(e.pointerType==='mouse')over=true});
r.addEventListener('pointerleave',()=>{over=false});
const rest=()=>{hold=performance.now()+4000};
['touchstart','touchmove','touchend','wheel'].forEach(n=>r.addEventListener(n,rest,{passive:true}));
new IntersectionObserver(e=>{seen=e[e.length-1].isIntersecting;
 if(seen&&!on){on=true;last=performance.now();requestAnimationFrame(step)}}).observe(r)})();
</script>
<p class="feat">Featured in the <b>deepculture</b> newsletter, issue #243. One of its readers converted 68 books in 32 minutes.</p>

<h2 id="prices">Prices</h2>
<div class="prices">
  <div class="price"><h3>Free</h3><div class="amt">$0</div>
    <p>One PDF at a time, up to 2,000 pages and 1GB. Scans up to __FREEOCR__ pages.</p>
    <span class="here">It is the converter above</span></div>
  <div class="price"><h3>One book</h3><div class="amt">$3 or $5 once</div>
    <p>$3 up to 400 pages, $5 up to 2,000 pages, scans included. Pay, come back to an upload box, convert on the spot.</p>
    <a href="/go/short?why=landing" data-go style="margin-bottom:8px">One book up to 400 pages - $3</a>
    <a href="/go/onebook?why=landing" data-go>One book up to 2,000 pages - $5</a></div>
  <div class="price"><h3>Shelf</h3><div class="amt">$10 a month</div>
    <p>No monthly limit. Any number of books, each up to 2,000 pages, scans included.</p>
    <p>Or $10 once for 30 days, no renewal.</p>
    <p id="holline" hidden><b>Christmas:</b> <span id="holline2">12 months, paid once.</span> <a href="/go/holiday?why=prices">Get the pass</a></p>
    <a href="/shelf">See Shelf</a></div>
</div>
<p class="refund" style="font-size:14px;color:#5b564d;margin-top:10px">Not happy with the book? Full refund within 30 days, no questions asked.</p>

<h2 id="faq">Questions</h2>
<div class="faq">__FAQ__</div>

<div class="end">
  <p>Drop a PDF, get a book back.</p>
  <button class="go" id="again">Convert a PDF</button>
</div>

<div class="links">
  <a href="/scan">Scan a physical book with your phone</a>
  <a href="https://ftak.net/translate-pdf">Translate a PDF into another language</a>
  <a href="/shelf">Shelf: $10/mo, no monthly limit</a>
  <a href="/guides/scanned-pdf-to-epub">Scanned PDF to EPUB</a>
  <a href="/guides/send-pdf-to-kindle">PDF to Kindle, Kobo, Boox</a>
  <a href="/guides/pdf-to-epub-vs-calibre">vs Calibre</a>
  <a href="/guides">Guides</a>
  <a href="/privacy">Privacy</a>
  <a href="/" hreflang="en" lang="en">English</a>
  <a href="/pt/" hreflang="pt" lang="pt-BR">Português</a>
  <a href="/es/" hreflang="es" lang="es">Español</a>
  <a href="/fr/" hreflang="fr" lang="fr">Français</a>
  <a href="/de/" hreflang="de" lang="de">Deutsch</a>
  <a href="/it/" hreflang="it" lang="it">Italiano</a>
  <a href="/nl/" hreflang="nl" lang="nl">Nederlands</a>
</div>

<footer>
  <span>No account &middot; no watermark &middot; PDF not kept after converting</span>
  <form id="keyform" action="/" method="get" style="margin-top:10px;font-size:14px">
    <label for="kin">Paid on another device? Paste your key:</label>
    <input id="kin" name="k" pattern="[0-9A-Za-z_-]{6,64}" required autocomplete="off" style="font:inherit;padding:4px 6px;width:15em">
    <button type="submit" style="font:inherit">Use key</button>
    <button type="button" data-mykey="foot" style="font:inherit;background:none;border:0;padding:4px;color:inherit;text-decoration:underline;cursor:pointer">Mail me my key</button>
  </form>
  <!-- ponytail: Fazier free launch requires this badge on the homepage (12-13); removing it can delist us -->
  <p style="margin-top:10px"><a href="https://fazier.com" target="_blank" rel="noopener"><img src="https://fazier.com/api/v1//public/badges/launch_badges.svg?badge_type=launched&theme=light" width="120" alt="Fazier badge" loading="lazy"></a>
  <a href="https://launchorbit.co" target="_blank" rel="noopener noreferrer"><img src="https://launchorbit.co/api/badge?theme=dark&v=10" alt="Featured on Launch Orbit" width="120" height="32" loading="lazy"></a>
  <a href="https://startupfa.me/s/ftak-epub?utm_source=epub.ftak.net" target="_blank" rel="noopener"><img src="https://startupfa.me/badges/featured-badge-small.webp" alt="ftak EPUB - Featured on Startup Fame" width="140" height="22" loading="lazy"></a></p>
</footer>
</div><script>
__TRACK__const drop=document.getElementById('drop'),fi=document.getElementById('file'),
 msg=document.getElementById('msg'),go=document.getElementById('go'),smp=document.getElementById('sample');
const BTN='display:inline-block;margin:8px 8px 0 0;background:#6b4ce6;color:#fff;border:0;border-radius:4px;'
 +'padding:10px 16px;font:inherit;font-weight:650;cursor:pointer;text-decoration:none';
const GHOST='display:inline-block;margin:8px 8px 0 0;background:transparent;color:#5b564d;border:1px solid #d3ccbe;'
 +'border-radius:4px;padding:9px 14px;font:inherit;cursor:pointer;text-decoration:none';
// ponytail: no accounts, so the browser remembers the paid checkout and the landing points back to it
try{const ob=localStorage.getItem('onebook');if(ob){msg.className='ok';msg.innerHTML='You have a paid book waiting. '
 +'<a href="/onebook?checkout_id='+encodeURIComponent(ob)+'">Convert it here</a>'}}catch(e){}
function buy(why){return '/go/onebook?why='+why+'&v='+V}
// ponytail (11-10 test): a book up to 400 pages gets the $3 offer instead of $5; 'short' clicks in /funnel
function short(n){return n&&+n<=400}
function buy3(why){return '/go/short?why='+why+'&v='+V}
// ponytail: the free converter refuses big files, so the refusal is where the paid tier gets pitched
// ponytail (11-07): over the limit we convert the free part first, so the $5 ask comes after they've seen their own book
// ponytail (11-12): first whole book free for an email, once per browser.
// ponytail (11-14): moved under the paid button: the $5 at the wall is the one sale that came on its own
// (11-03), and with the free box on top 17 wall hits in 2.5 days left 1 email, 0 sales
function fbUsed(){try{return !!localStorage.getItem('fb_used')}catch(e){return false}}
function freeOffer(n){return fbUsed()?'':'<div style="margin:12px 0 6px;padding:10px 14px;background:#efeafd;border-radius:6px;font-size:14px">'
 +'<b>New here? Your first whole book is free.</b> Leave your email and all '+(n||'')+' pages convert now. '
 +'We may write once to ask how it came out.<br>'
 +'<input id="fbmail" type="email" placeholder="your email" '
 +'style="max-width:300px;margin-top:8px;background:#fff;border:1px solid #d3ccbe;color:#1b1916;'
 +'border-radius:4px;padding:10px 12px;font:inherit;font-size:14px"> '
 +'<button id="fbbtn" style="'+GHOST+'">Convert it free</button></div>'}
// ponytail (11-16): a reader who hits the wall with a 2nd book in one visit is a multi-book reader (the only
// buyers who come back: Shelf, Batch). 11-15 two of them left with no email (3 books in 4 min, 1,070 + 568 p).
// From the 2nd walled file on, the free-book email box and the $10/30-day pass go on top of the pitch.
// 12-24 (P-wall-repeat): the list lives 14 days in this browser, so a reader who comes back tomorrow still counts.
// Only a short hash of the file name is kept, never the name
function wallFiles(){const t=Date.now()-12096e5;
 try{return JSON.parse(localStorage.getItem('walls')||'[]').filter(x=>x&&x.t>t)}catch(e){return window._walls||[]}}
function wallId(t){let h=5381;for(let i=0;i<t.length;i++)h=(h*33^t.charCodeAt(i))>>>0;return h.toString(36)}
function multi(){const w=wallFiles(),id=wallId(window.capName||'book');
 if(!w.some(x=>x.f===id)){w.push({f:id,t:Date.now()});window._walls=w;try{localStorage.setItem('walls',JSON.stringify(w))}catch(e){}
  if(w.length>=2)ev('multi_wall',{why:String(w.length)})}
 return w.length>=2?w.length:0}
// 12-10 wall walk (P-wall-12-10): the wall offered "$10/month" while the banner sold 12 months for $9;
// a phone reader has scrolled past the banner. While the offer is on, the wall shows the pass.
function shelfBtn(){const h=window.HOL;
 return h?'<a style="'+GHOST+'" href="/go/holiday?why=pages&v='+V+'">12 months, unlimited - $'+h.price+(h.left==null?'':' ('+h.left+' left)')+'</a>'
  :'<a style="'+GHOST+'" href="/go/shelf?why=pages&v='+V+'">A whole shelf? $10/month</a>'}
// 11-25 credits: what this book costs from a $5 pack of 500 (past the free part), and the pack button
function cost(kind,n){n=+n||0;return kind==='ocr'?Math.max(1,n-__FREEOCR__):Math.max(1,Math.ceil((n-(kind==='layer'?__FREEOCR__:2000))/10))}
function packBtn(kind,n){const c=cost(kind,n),b=Math.floor(500/c);
 return '<a style="'+BTN+'" href="/go/pack?why='+kind+(window.previewDone?'-seen':'')+'&v='+V+'">500 credits - $5</a>'
 +'<span style="font-size:14px;color:#5b564d">This book: '+c+' credits'+(b>1?', so the pack covers about '+b+' like it':'')+'. Credits never expire, no account.</span><br>'}
// ponytail (11-22): over the limit there is no free part any more. Both wall sales (11-03 $5, 11-04 Shelf)
// came from the hard wall (2 of 18 wall readers); since the free 150-page preview (11-07) 0 of 136 paid.
function comicNote(){return '<div style="margin:6px 0">This looks like a comic, so every page is kept as drawn.</div>'}
function lookBtn(){return '<div style="margin-top:14px;font-size:13px"><button type="button" data-look="'+(window.isComic?'text':'pages')+'" style="background:none;border:0;padding:8px 0;font:inherit;color:#5b564d;text-decoration:underline;cursor:pointer">'
 +(window.isComic?'Not a comic? Get the text instead':'Is this a comic? Keep every page as drawn')+'</button></div>'}
function seen(){return window.previewDone?(window.isComic?'Your first '+PN+' pages are ready.'+comicNote():'Your first '+PN+' pages are ready. Open them and check the paragraphs and chapters.<br>')+'<div id="dlslot" style="margin-bottom:16px"></div>':''}
// 12-23: nothing downloads by itself since 12-20, and the button sat under the whole offer in the buy colour.
// Now it moves into the offer, above the price, outlined so the buy button stays the main one
function freeBtn(){const a=document.getElementById('dlbtn'),d=document.getElementById('dlslot');if(!a||!d)return;
 a.textContent='Download your free '+PN+' pages';a.style.cssText=GHOST+';padding:12px 18px;font-weight:650;color:#6b4ce6;border:2px solid #6b4ce6';d.appendChild(a)}
// 11-24: 62 readers saw this pitch in a week, 4 clicked. One tap says why the rest left.
// 11-28: the old "free part" reason got 3 of 4 taps, but over the limit there is no free part since 11-22,
// so the answer said nothing. Now: just looking, and can't pay online (most wall readers are outside the US).
function nobuy(){const r=[['price','Too expensive'],['later','Just looking for now'],['card','I can’t pay online'],['calibre','I use Calibre or another tool'],['unsure','Not sure the full book comes out right']];
 return '<details id="nobuy" style="margin-top:14px;font-size:13px;color:#5b564d"><summary style="cursor:pointer">Not buying? Tell me why</summary>'
 +r.map(x=>'<button data-nobuy="'+x[0]+'" style="'+GHOST+'font-size:13px;padding:4px 10px">'+x[1]+'</button>').join('')+'</details>'}
// ponytail (12-09, user picked "option 4, shortest"): the wall had 3 prices, credits maths, a bold refund
// headline, a 2,000-page email box and 5 buttons (~120 words). Now: one line, one big button with this
// book's price, the Christmas year (or Shelf) as the only second choice, a small refund line, why-not folded.
const BIG=BTN+';font-size:17px;padding:14px 22px';
function holLine(why){const h=window._hol;return h&&h.on
 ?'<a style="display:inline-block;margin-top:12px;font-size:15px" href="/go/holiday?why='+why+'&v='+V+'">or every book for a year - $'+h.price+' (Christmas)</a>'
 :'<a style="display:inline-block;margin-top:12px;font-size:15px" href="/go/shelf?why='+why+'&v='+V+'">or every book - $10/month</a>'}
const PHONE=/iPhone|iPod|Android.*Mobile|Mobile.*Android/i.test(navigator.userAgent)&&!K;
// 12-19 (P-phone-checkout-12-20): phones paid 1 of 25 checkout clicks, computers 9 of 37. On a phone Polar folds
// what you buy behind "Order summary", so the first screen is just a card form. Say it on our page first.
const SHEET={holiday:'Every book for 12 months, scans included. Paid once, the key comes by email.',
 shelf:'Any number of books, scans included. Monthly, cancel any time.',
 onebook:'Your whole book as an EPUB, up to 2,000 pages, scans included. Paid once.',
 short:'Your whole book as an EPUB, up to 400 pages, scans included. Paid once.',
 layer:'Your whole scanned book as an EPUB. Paid once.'};
document.addEventListener('click',e=>{if(!PHONE||e.defaultPrevented||e.button)return;
 const a=e.target.closest&&e.target.closest('a[href*="/go/"]');if(!a||a.closest('.psheet'))return;
 const m=a.getAttribute('href').match(/\/go\/([a-z]+)/),o=m&&m[1];if(!SHEET[o])return;
 e.preventDefault();const pr=(a.textContent.match(/\$\d+(\.\d\d)?/)||[o==='holiday'&&window.HOL?'$'+HOL.price:''])[0],x=document.createElement('div');
 x.className='psheet';x.setAttribute('role','dialog');x.setAttribute('aria-modal','true');
 x.innerHTML='<div><h3>'+SHEET[o]+'</h3><p>'+(pr?pr+'. ':'')+'You pay by card on Polar, our checkout. It takes about a minute.</p>'
  +'<a class="pspay" href="'+a.href.replace(/"/g,'&quot;')+'">Pay now</a>'
  +'<button type="button" class="psx">Not now</button></div>';
 document.body.appendChild(x);ev('phonesheet_show',{why:o});
 x.addEventListener('click',f=>{if(f.target===x||f.target.classList.contains('psx')){x.remove();ev('phonesheet_close',{why:o})}
  else if(f.target.classList.contains('pspay'))ev('phonesheet_pay',{why:o})})});
function refundNote(x){return '<div style="margin-top:8px;font-size:13px;color:#5b564d">Refund if it’s not right.'+(x||'')+'</div>'
 +(K?'':'<button type="button" data-mykey="wall" style="font:inherit;font-size:13px;background:none;border:0;padding:8px 0;color:#5b564d;text-decoration:underline;cursor:pointer">Already bought a pass? Get back in</button>')}
function wallHead(t){return '<div style="font-size:15px;color:#5b564d;margin-bottom:4px">'+t+'</div>'}
function pitchPages(n){multi();const s=short(n),w=window.previewDone?'pages-seen':'pages';
 return seen()+wallHead((n||'Over 2,000')+' pages · the free converter stops at 2,000')
 +'<a style="'+BIG+'" href="'+(s?buy3(w):buy(w))+'">Get the full book - $'+(s?3:5)+'</a><br>'
 +holLine('pages')+refundNote()+nobuy()}
// 12-24 (P-wall-repeat): 11 readers hit the limit on 2+ books in 14 days, 3 paid, and both who paid after a 2nd
// book took the pass. From the 2nd scan on, while the pass is on sale, it is the big button and this book the small link
function passFirst(k,n,one,price){const h=window._hol;if(k<2||!h||!h.on||n>2000)return '';
 return '<div style="margin-bottom:12px">'+'That is '+k+' books over the free limit. One pass covers them all, and every other book for a year.'+'</div>'
 +'<a style="'+BIG+'" href="/go/holiday?why=multi&v='+V+'">Every book for a year - $'+h.price+'</a><br>'
 +'<a style="display:inline-block;margin-top:12px;font-size:15px" href="'+one+'">or just this book - $'+price+'</a>'}
// 11-25 test b: a scan that already has a text layer gets the whole book for $1 (rival ~$0.35)
function pitchLayer(n){const k=multi();
 return seen()+wallHead('Scanned book, '+(n||'many')+' pages · free reads the first __FREEOCR__')
 +(passFirst(k,n,'/go/layer?why=multi-one&v='+V,1)
 ||'<a style="'+BIG+'" href="/go/layer?why='+(window.previewDone?'layer-seen':'layer')+'&v='+V+'">Get the full book - $1</a><br>'
 +holLine('layer'))+refundNote()+nobuy()}
function pitchOcr(n){const k=multi(),s=short(n),w=window.previewDone?'ocr-seen':'ocr';
 return seen()+wallHead('Scanned book, '+(n||'many')+(window.isComic?' pages · free reads the first __FREEOCR__':' pages · free OCR covers __FREEOCR__'))
 +(passFirst(k,n,s?buy3('multi-one'):buy('multi-one'),s?3:5)
 ||'<a style="'+BIG+'" href="'+(s?buy3(w):buy(w))+'">Get the full book - $'+(s?3:5)+'</a><br>'
 +holLine('ocr'))+refundNote(window.isComic?'':' Hard-to-read pages are listed at the end of your book.')+nobuy()}
document.addEventListener('click',async(e)=>{
 if(e.target.dataset&&e.target.dataset.look){const f=fi.files[0];ev('look_switch',{why:e.target.dataset.look});
  if(f)lookSet(f,e.target.dataset.look);convert(false);return}
 if(e.target.dataset&&e.target.dataset.nobuy){ev('nobuy',{why:e.target.dataset.nobuy});
  const b=document.getElementById('nobuy');if(b)b.textContent='Thanks, that helps.';return}
 if(e.target.id==='preview'){PN=e.target.dataset.n;convert(true);return}
 if(e.target.id==='fbbtn'){const em=document.getElementById('fbmail');
  if(!em||!em.value){em&&em.focus();return}
  e.target.disabled=true;ev('freebook_ask');
  const fd=new FormData();fd.append('email',em.value);if(window.capPages)fd.append('pages',window.capPages);
  const r=await fetch('/freebook',{method:'POST',body:fd});const j=await r.json().catch(()=>({}));
  if(r.ok&&j.token){window.FREE=j.token;try{localStorage.setItem('fb_used','1')}catch(x){}
   if(!document.getElementById('email').value)document.getElementById('email').value=em.value;
   ev('freebook');window.previewDone=false;window.capKind='';return convert(false)}
  e.target.disabled=false;
  em.insertAdjacentHTML('afterend',j.why==='email'?'<br><span style="color:#a33">That email does not look right.</span>'
   :'<br><span style="color:#a33">That email already had its free book. The next one is $5, or $10 for 30 days of unlimited books.</span>');
  return}
 if(e.target.id!=='leadbtn')return;
 const em=document.getElementById('leadmail');
 if(!em||!em.value)return;
 e.target.disabled=true;ev('lead');
 const fd=new FormData();fd.append('email',em.value);fd.append('reason','cap');
 if(window.capPages)fd.append('pages',window.capPages);
 const r=await fetch('/lead',{method:'POST',body:fd});
 msg.className='ok';msg.innerHTML=r.ok
  ?'Got it. Email the PDF to <a href="mailto:__MAIL__?subject='+encodeURIComponent('PDF to EPUB - '+(window.capName||'book'))+'">__MAIL__</a> with the page count and we will raise the limit for your book, same $5.'
  :'Put an email in the box first.';
 e.target.disabled=false;});
drop.onclick=()=>fi.click();
['dragover','dragenter'].forEach(e=>drop.addEventListener(e,x=>{x.preventDefault();drop.classList.add('over')}));
['dragleave','drop'].forEach(e=>drop.addEventListener(e,x=>{x.preventDefault();drop.classList.remove('over')}));
drop.addEventListener('drop',x=>{fi.files=x.dataTransfer.files;if(fi.files[0]){ev('pick');djvuDoor()}});
fi.addEventListener('change',()=>{if(fi.files[0]){ev('pick');drop.querySelector('b').textContent=fi.files[0].name;djvuDoor()}});
// ponytail (11-16): djvu fake door. google trends has "djvu to epub" +350% (scanned books, same readers as our OCR
// payers). nothing is uploaded: a djvu pick asks for an email, and 5+ picks/emails in 14 days decide if it gets built
const isDjvu=f=>!!f&&/\.djvu?$/i.test(f.name||'');
function djvuDoor(){const f=fi.files[0];if(!isDjvu(f))return false;
 ev('djvu_pick');msg.className='';
 msg.innerHTML='<b>'+esc(f.name)+'</b> is a DjVu file. We don\\'t convert DjVu yet, and we\\'re deciding whether to build it now.'
  +'<br>Leave your email and we convert this book to EPUB for free when DjVu is ready.'
  +'<form id="djf" style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap"><input id="dje" type="email" required placeholder="you@email.com" style="flex:1;min-width:180px">'
  +'<button type="submit">Notify me</button></form>';
 document.getElementById('djf').onsubmit=async e=>{e.preventDefault();const fd=new FormData();
  fd.append('email',document.getElementById('dje').value);fd.append('reason','want:djvu');
  try{await fetch('/lead'+location.search,{method:'POST',body:fd})}catch(x){}
  ev('want_email',{why:'djvu'});msg.className='ok';msg.textContent='Thanks. We\\'ll email you when DjVu works, and this book converts free.'};
 return true}
// ponytail (11-10): a Shelf reader with 1,000 Telugu novels asked for this. With a Shelf key, pick many
// PDFs or a whole folder: they convert one by one on the normal job path and each EPUB downloads as it finishes
let BATCH=[];
const esc=t=>String(t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);
function pickMany(list){BATCH=list.filter(f=>/\.pdf$/i.test(f.name||''));
 if(BATCH.length>1){drop.querySelector('b').textContent=BATCH.length+' PDFs picked';ev('pick',{why:'batch'})}}
// ponytail (11-14): the key lives in one browser's storage; a buyer who paid on an iPad got the free tier on
// their Mac (ysvsr). the footer box puts the key on this browser too; with a key, it says so instead
// 12-26: a Holiday buyer came back after 10 days, the browser had forgotten the key, the invoice number went in as
// the key, and six tries only showed the price again. Name the wrong key and offer to mail the right one
function keyHelp(t,why){let b=document.getElementById('keyhelp');if(!b){b=document.createElement('div');b.id='keyhelp';
  b.style.cssText='margin:14px 0;padding:14px 16px;border:1px solid var(--line);border-radius:6px;font-size:15px;text-align:left';msg.before(b)}
 b.innerHTML='<b id="keyhelpt" tabindex="-1"></b><div style="margin:6px 0 10px">Your key came by email right after you paid. Search your mail, and spam, for "Your ftak EPUB".</div>'
  +'<form id="keymail"><label for="kmail">Can’t find it? Type the email you paid with:</label>'
  +'<div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:6px"><input id="kmail" type="email" required autocomplete="email" style="font:inherit;font-size:16px;padding:10px 12px;flex:1 1 200px;min-width:0;background:#f4efe6;border:1px solid var(--line);border-radius:4px;color:inherit">'
  +'<button type="submit" style="font:inherit;font-weight:600;padding:10px 16px;background:#1b1916;color:#fffdf8;border:0;border-radius:4px;cursor:pointer">Mail me my key</button></div></form><div id="kmsg" role="status" style="margin-top:8px"></div>';
 const h=document.getElementById('keyhelpt');h.textContent=t;ev('key_help',{why:why});
 document.getElementById('keymail').onsubmit=async e=>{e.preventDefault();const o=document.getElementById('kmsg'),s=e.target.querySelector('button');
  s.disabled=true;o.textContent='Sending...';const fd=new FormData();fd.append('email',document.getElementById('kmail').value);
  let c=0;try{c=(await fetch('/keymail',{method:'POST',body:fd})).status}catch(x){}
  o.textContent=c===200?'If a pass was bought with that email, the key is on its way. Give it a few minutes and check spam too.'
   :c===429?'Too many tries. Wait an hour, or email __SHELFMAIL__.':'That did not work. Check the address, or email __SHELFMAIL__.';s.disabled=false};
 return b}
document.addEventListener('click',e=>{const m=e.target.closest&&e.target.closest('[data-mykey]');if(!m)return;
 const b=keyHelp('Get back into your pass',m.dataset.mykey);b.scrollIntoView({block:'center'});document.getElementById('kmail').focus({preventScroll:true})});
// a key that was never ours is dropped (and the good one it replaced comes back); one that ended stays, a renewal revives it
const KFORM=(document.getElementById('keyform')||{}).innerHTML;
async function keyCheck(){let st='';try{const r=await fetch('/key?k='+encodeURIComponent(K));if(r.ok)st=(await r.json()).state}catch(e){}
 const kf=document.getElementById('keyform');
 if(st==='ended'){if(kf)kf.innerHTML=KFORM;keyHelp('This pass has ended.','ended');return}
 if(st!=='bad')return;
 const inv=/^PDF2EPUB-/i.test(K);let old='';
 try{old=localStorage.getItem('k0')||'';localStorage.removeItem('k0');if(old)localStorage.setItem('k',old);else localStorage.removeItem('k')}catch(e){}
 // the link's ?k= goes to the server with every upload and wins over the saved key, so it has to leave the address too
 const u=new URL(location.href);u.searchParams.delete('k');history.replaceState(null,'',u);
 if(old&&old!==K){K=old;return keyCheck()}
 K='';fi.multiple=false;const fb=document.getElementById('folder');if(fb)fb.remove();if(kf)kf.innerHTML=KFORM;
 keyHelp(inv?'That is your invoice number, not your pass key.':'This is not a pass key we know.',inv?'invoice':'bad')}
if(K)keyCheck();
if(K){const kf=document.getElementById('keyform');if(kf)kf.innerHTML='Paid key active in this browser.';
 // 11-25: a credit-pack key shows its balance and offers AI reading on scans (3 credits a page it re-reads)
 fetch('/credits?k='+encodeURIComponent(K)).then(r=>r.ok?r.json():null).then(j=>{if(!j||!kf)return;
  kf.innerHTML='Credit key active: <b>'+j.left+'</b> credits left. <a href="/go/pack?why=topup&v='+V+'">500 more - $5</a>';
  const lab=document.createElement('label');lab.style.cssText='display:block;margin-top:10px;font-size:14px';
  lab.innerHTML='<input type="checkbox" id="aibox"> AI reading for scans: re-reads the pages OCR is unsure of (3 credits a page)';
  go.parentNode.insertBefore(lab,go);document.getElementById('aibox').onchange=e=>{window.AI=e.target.checked;ev('ai_toggle',{why:e.target.checked?'on':'off'})}
 }).catch(()=>{})}
if(K){fi.multiple=true;
 const fb=document.createElement('input');fb.type='file';fb.webkitdirectory=true;fb.multiple=true;fb.hidden=true;
 const bb=document.createElement('button');bb.className='ghost-btn';bb.id='folder';bb.type='button';
 bb.textContent='Choose a whole folder';go.after(bb);bb.after(fb);
 bb.onclick=()=>fb.click();fb.onchange=()=>pickMany([...fb.files]);
 fi.addEventListener('change',()=>pickMany([...fi.files]));
 drop.addEventListener('drop',x=>pickMany([...x.dataTransfer.files]))}
async function convertMany(){
 go.disabled=true;const ok=[],bad=[],n=BATCH.length;ev('submit',{why:'batch'});
 const failed=()=>bad.map(b=>esc(b[0])+' - '+esc(b[1])).join('<br>');
 const show=(i,name)=>{msg.className='';msg.innerHTML='Book '+(i+1)+' of '+n+': '+esc(name)+'<br>'+ok.length+' done'
  +(bad.length?', '+bad.length+' failed':'')+'. Keep this tab open. If the browser asks to allow multiple downloads, allow it.'
  +(bad.length?'<br><br>Failed so far:<br>'+failed():'')};
 for(let i=0;i<n;i++){const f=BATCH[i];show(i,f.name);
  const fd=new FormData();fd.append('f',f);fd.append('title','');fd.append('author','');
  fd.append('email',document.getElementById('email').value);if(window.AI)fd.append('ai','1');
  try{const job=()=>runJob('/convert'+location.search,fd,{'X-V':V,'X-K':K},s=>show(i,f.name+' ('+clock(s)+')'));
   let u;try{u=await job()}catch(e1){if(e1&&e1.status==='taken'){ok.push(f.name);ev('done',{why:'batch-taken'});continue}
    const st=+(e1&&e1.status)||0;if(e1&&e1.status==='read'||st&&![502,503].includes(st))throw e1;
    show(i,f.name+' (server restarted, trying this book again in 30 s)');ev('fail',{status:String(st||'net'),why:'batch-retry'});
    await new Promise(z=>setTimeout(z,30000));u=await job()}  // ponytail (P-deploy 11-25): a restart used to skip the book for good
   const a=document.createElement('a');a.href=u;a.download=f.name.replace(/\.pdf$/i,'')+'.epub';
   document.body.appendChild(a);a.click();a.remove();ok.push(f.name);ev('done',{why:'batch'})}
  catch(e){const m=String(e&&e.message||e);bad.push([f.name,((m.match(/"detail":"([^"]+)"/)||[])[1]||m).slice(0,140)]);ev('fail',{status:String(e&&e.status||'net'),why:'batch'})}
  await new Promise(z=>setTimeout(z,800))}
 msg.className=bad.length?'err':'ok';
 msg.innerHTML='All done: '+ok.length+' of '+n+' converted.'+(bad.length?'<br><br>These did not convert. Email them to '
  +'<a href="mailto:__MAIL__">__MAIL__</a> and we fix the converter for them:<br>'+failed():'');
 go.disabled=false}
let PN='__FREEOCR__';
(async()=>{const p=pendingJob();if(!p)return;
 msg.className='';msg.textContent='Picking up '+p.name+' where you left it...';go.disabled=true;
 try{const u=await pollJob(p.j,n=>{msg.textContent='Still converting '+p.name+' ('+clock(n)+')...'});
  await dlReady(u,p.name.replace(/\.pdf$/i,'')+'.epub');ev('done',{why:'resume'});
  // 12-24: a reload during the wait came back to "Done", with no word that it is only the free pages and no offer
  const lc=(window.lastCap||'').split(':');window.isComic=lc[2]==='comic';
  if(lc[0]==='pages'||lc[0]==='ocr'||lc[0]==='layer'){window.capKind=lc[0];window.capPages=+lc[1]||0;window.capName=p.name;
   PN=lc[0]==='pages'?'2,000':'__FREEOCR__';window.previewDone=true;msg.className='';
   msg.innerHTML=lc[0]==='layer'?pitchLayer(window.capPages):lc[0]==='ocr'?pitchOcr(window.capPages):pitchPages(window.capPages);
   freeBtn();ev('pitch',{why:lc[0]+'-seen'})}
  else{msg.className='ok';msg.textContent='Done. '+p.name.replace(/\.pdf$/i,'')+'.epub is ready.'}}
 catch(e){msg.className='err';if(e.status===502)msg.textContent='That conversion is gone (over an hour old). Upload it again.';else msg.innerHTML=failHtml(e)}
 go.disabled=false})();
function freePart(kind,n,f){window.capKind=kind;window.capPages=n;window.capName=(f&&f.name)||'book';
 PN='__FREEOCR__';ev('preview_auto',{why:kind});go.disabled=false;return convert(true)}
async function convert(preview){
 const f=fi.files[0];
 if(!f){msg.className='err';msg.textContent='Choose a PDF first.';return}
 if(djvuDoor())return;
 msg.className='';msg.textContent=preview?'Reading the first '+PN+' pages...':'Converting...';go.disabled=true;{const d=document.getElementById('dlbtn');if(d)d.remove()}window.previewDone=false;
 ev('submit',preview?{why:'preview'}:{});
 const fd=new FormData();fd.append('f',f);
 fd.append('title',document.getElementById('title').value);
 fd.append('author',document.getElementById('author').value);
 fd.append('email',document.getElementById('email').value);
 // ponytail: always ask for the free part, so an over-limit book uploads once (not refused, then re-sent)
 // 12-17: a long scan used to be refused and sent again; now the first upload comes back with the free pages
 if(preview)fd.append('preview','1');else if(!K&&!window.FREE)fd.append('scan_free','1');window.lastCap='';if(window.AI)fd.append('ai','1');
 if(window.FREE)fd.append('free',window.FREE);
 try{
  const u=await runJob('/convert'+location.search,fd,{'X-V':V,'X-K':K},(n,s)=>{
   if(s&&s.scan&&!preview)msg.textContent='This is a scanned book. Reading your free __FREEOCR__ pages ('+clock(n)+')...';else
   if(K&&n>=5){msg.textContent='Converting your book ('+clock(n)+'). Big books take a few minutes. You can close this tab: open this page again within 6 hours and it picks up here. If you bought your key, we also email the book to the address you paid with.';return}
   else if(n>=20)msg.textContent='Still converting ('+clock(n)
   +'). Big books and scans take a few minutes. If you close this tab, open epub.ftak.net again within the hour and it picks up'
   +(document.getElementById('email').value?', or use the link I email you.':'.');
   if(n>=60&&!K)mailAsk(true)});
  mailAsk(false);
  window.lastName=(f.name||'book.pdf');
  window.lastEpub=await dlReady(u,(f.name||'book').replace(/\.pdf$/i,'')+'.epub');ev('done');showNext();
  msg.className='ok';msg.textContent=preview?'Done. The preview EPUB has the first '+PN+' pages.':'Done. Your EPUB is ready.'
  if(window.FREE&&!preview){window.FREE='';msg.innerHTML='Done. The whole book is ready, that one was on us.<br>'
   +'<span style="font-size:14px">More books coming? <a href="/go/batch?why=freebook-done&v='+V+'">$10 for 30 days, unlimited books</a>'
   +' or <a href="/go/onebook?why=freebook-done&v='+V+'">$5 for the next one</a>.</span>';ev('free_done')}
  const lc=(window.lastCap||'').split(':');window.isComic=lc[2]==='comic';
  if(!lc[0]&&(window.isComic||lookOf(f)))msg.insertAdjacentHTML('beforeend',(window.isComic?comicNote():'')+lookBtn());
  if(!preview&&(lc[0]==='pages'||lc[0]==='ocr'||lc[0]==='layer')){window.capKind=lc[0];window.capPages=+lc[1]||0;window.capName=(f&&f.name)||'book';
   PN=lc[0]==='pages'?'2,000':'__FREEOCR__';ev('preview_auto',{why:lc[0]});preview=true}
  if(preview&&window.capKind){window.previewDone=true;msg.className='';
   msg.innerHTML=window.capKind==='layer'?pitchLayer(window.capPages):window.capKind==='ocr'?pitchOcr(window.capPages):pitchPages(window.capPages);freeBtn();if(window.capKind!=='pages'||window.isComic)msg.insertAdjacentHTML('beforeend',lookBtn());ev('pitch',{why:window.capKind+'-seen'})}
  if(window.previewDone)try{msg.scrollIntoView({block:'center',behavior:'smooth'})}catch(x){}}
 catch(e){mailAsk(false);msg.className='err';msg.innerHTML=failHtml(e);ev('fail',{status:String(e.status||'net')});
  const n=+(e.message.match(/\((\d+) here\)/)||[])[1]||0;
  // 12-12 (P-scan-free20, r/ebooks u/Ahura_Maxda: "How can I see these 20 free page?"): the scan wall says the
  // first __FREEOCR__ pages are free, but a full run only got the 402 and the buy buttons. Now a walled scan
  // converts its free part straight away and the pitch comes under the downloaded preview. Text over 2,000 stays hard.
  const sk=e.status===402&&/text layer \(/.test(e.message)?'layer':(e.status===402&&/scanned PDF \(/.test(e.message)?'ocr':'');
  if(sk&&!preview&&!window.FREE&&!K)return freePart(sk,n,f);
  const cap=e.status===413&&!K?'pages':(e.status===402&&/scanned/.test(e.message)?'ocr':'');
  // over the limit on a full run: convert the free part straight away instead of asking first
  if(!preview){window.capPages=n;window.capName=(f&&f.name)||'book'}
  if(e.status===413&&!K){msg.className='';msg.innerHTML=pitchPages(n);ev('pitch',{why:'pages'})}
  else if(e.status===502||e.status===503||e.status===504){msg.innerHTML='This file was too heavy for the instant converter. That is on our side, not your file.'
   +'<br><br>Email the PDF to <a href="mailto:__MAIL__">__MAIL__</a> so we can rerun it on the big-file converter and send you the download link.'}
  if(e.status===402&&/text layer \(/.test(e.message)){msg.className='';msg.innerHTML=pitchLayer(n);ev('pitch',{why:'layer'})}
  else if(e.status===402&&/scanned/.test(e.message)){msg.className='';msg.innerHTML=pitchOcr(n);ev('pitch',{why:'ocr'})}}
 go.disabled=false}
go.onclick=()=>BATCH.length>1?convertMany():convert(false);
smp.onclick=async()=>{
 msg.className='';msg.textContent='Converting the sample...';smp.disabled=true;go.disabled=true;ev('sample');
 try{
  const b=await (await fetch('/sample.pdf')).blob();
  const fd=new FormData();fd.append('f',new File([b],'sample.pdf',{type:'application/pdf'}));
  fd.append('title','Sample Book');fd.append('email',document.getElementById('email').value);
  const r=await fetch('/convert'+location.search,{method:'POST',body:fd,headers:{'X-V':V,'X-K':K}});
  if(!r.ok){const t=await r.text();throw new Error(r.status+': '+t.slice(0,140))}
  await dlReady(URL.createObjectURL(await r.blob()),'sample.epub');
  msg.className='ok';msg.textContent='Done. Download sample.epub, open it and check the chapter list.'}
 catch(e){msg.className='err';msg.innerHTML=failHtml(e)}
 smp.disabled=false;go.disabled=false};
fetch('/stats').then(r=>r.json()).then(s=>{const el=document.getElementById('st');
 if(s.conversions_ok>=50){el.textContent=s.conversions_ok+' books converted';el.hidden=false}}).catch(()=>{});
document.querySelectorAll('[data-go]').forEach(a=>a.href+='&v='+V);
// 12-24: a real 1913 scan, PDF then our EPUB. Fetched only when it scrolls into view; one event per visit after 3 s of play
{const d=document.getElementById('demo');let said=0;
 if(d){d.addEventListener('timeupdate',()=>{if(!said&&d.currentTime>3){said=1;ev('hero_video_play')}});
  if(matchMedia('(prefers-reduced-motion:reduce)').matches||!window.IntersectionObserver)d.controls=true;
  else new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting)d.play().catch(()=>{d.controls=true});else d.pause()}),{threshold:.4}).observe(d)}}
// ponytail: which objection people open is the cheapest research we get
document.querySelectorAll('.faq details').forEach((d,i)=>d.addEventListener('toggle',()=>{if(d.open)ev('faq',{why:'q'+(i+1)})}));
// fake doors (11-07, audio 11-08): translation, a Mac app and audiobooks are not built; clicks + emails decide if they get built
let WANT='';const nx=document.getElementById('next'),wf=document.getElementById('wantf');
function showNext(){if(nx&&nx.hidden){nx.hidden=false;ev('want_view')}}
nx&&nx.querySelectorAll('[data-want]').forEach(b=>b.onclick=()=>{
 WANT=b.dataset.want;nx.querySelectorAll('[data-want]').forEach(x=>x.classList.toggle('on',x===b));
 ev(WANT+'_click');const dq=document.getElementById('deskq');dq.hidden=true;document.getElementById('deskno').hidden=true;document.getElementById('wantok').hidden=true;
 if(WANT==='translate'){wf.hidden=true;trShow();return}
 document.getElementById('trp').hidden=true;
 // 12-18: clicks and emails are interest, not money. Ask for the $9 first; a buyer with a key is not asked
 if(WANT==='desktop'&&!K){wf.hidden=true;dq.hidden=false;return}
 wf.hidden=false;document.getElementById('wante').focus()});
nx&&nx.querySelectorAll('[data-desk]').forEach(b=>b.onclick=()=>{const y=b.dataset.desk==='yes';
 ev('desktop_'+b.dataset.desk);document.getElementById('deskq').hidden=true;
 if(y){wf.hidden=false;document.getElementById('wante').focus()}else document.getElementById('deskno').hidden=false});
// 12-16 (Esteban, Holiday pass): translation is built. The page sends the EPUB it just made; $5 a book,
// a pass key's first book free. Back from checkout (?trpaid=) the held book starts by itself
const TRL=[['en','English'],['es','Spanish'],['de','German'],['fr','French'],['it','Italian'],['pt','Portuguese'],['nl','Dutch'],
 ['pl','Polish'],['ru','Russian'],['uk','Ukrainian'],['tr','Turkish'],['ar','Arabic'],['fa','Persian'],['hi','Hindi'],['bn','Bengali'],
 ['ur','Urdu'],['te','Telugu'],['ta','Tamil'],['mr','Marathi'],['id','Indonesian'],['vi','Vietnamese'],['th','Thai'],['fil','Filipino'],
 ['zh','Chinese (Simplified)'],['ja','Japanese'],['ko','Korean']];
function trShow(){const s=document.getElementById('trl');if(!s.options.length){const nl=(navigator.language||'en').slice(0,2);
 TRL.forEach(([c,n])=>{const o=new Option(n,c);if(c===nl&&nl!=='en')o.selected=true;s.add(o)})}
 document.getElementById('trp').hidden=false}
async function trPoll(tid){const m=document.getElementById('trmsg');
 for(;;){let r=null;try{r=await (await fetch('/book-translate/'+tid,{cache:'no-store'})).json()}catch(e){}
  if(r&&r.status==='done'){m.innerHTML='Done. <a href="'+r.epub+'">Download the translated EPUB</a>';ev('book_translate_got');return}
  if(r&&r.status==='error'||r&&r.status==='pay'&&r.error){m.innerHTML='We could not finish this translation, so you get no half-translated book and nothing is used up: '
   +'your free book stays free, and a payment can start it again from the same link. Try again in a little while, or email <a href="mailto:__MAIL__">__MAIL__</a> and we will send the book.';return}
  if(r)m.textContent='Translating... '+Math.min(99,Math.round(100*(r.done||0)/(r.items||1)))+'%. A long book takes a few minutes; keep this tab open.';
  await new Promise(z=>setTimeout(z,4000))}}
document.getElementById('trgo').onclick=async()=>{const m=document.getElementById('trmsg');
 if(!window.lastEpub){m.textContent='Convert a book first, then translate it here.';return}
 if(window.previewDone){m.textContent='This is the free preview. Translation works on the whole book.';return}
 m.textContent='Starting...';const fd=new FormData();
 try{fd.append('f',await (await fetch(window.lastEpub)).blob(),'book.epub')}catch(e){m.textContent='This browser lost the book. Convert it again, then translate.';return}
 fd.append('lang',document.getElementById('trl').value);fd.append('name',window.lastName||'book.pdf');
 let r,d;try{r=await fetch('/book-translate'+location.search,{method:'POST',body:fd,headers:{'X-K':K}});d=await r.json()}
 catch(e){m.textContent='Could not reach the server. Try again.';return}
 if(r.status===402&&d.pay){try{localStorage.setItem('tr',JSON.stringify({tid:d.tid,t:Date.now()}))}catch(e){}
  ev('book_translate_price',{why:'p'+d.price});
  m.innerHTML='This book has '+Number(d.words).toLocaleString()+' words. Translating it costs <b>$'+d.price+'</b>, once. '
   +'<a href="'+d.pay+'&v='+V+'" id="trpay">Pay $'+d.price+' and translate</a>';
  document.getElementById('trpay').onclick=()=>ev('book_translate_pay',{why:'p'+d.price});return}
 if(!r.ok){m.textContent=d.detail||'That did not work. Try again.';return}
 ev('book_translate_go');trPoll(d.tid)};
(function(){const cid=new URLSearchParams(location.search).get('trpaid');if(!cid)return;
 let t={};try{t=JSON.parse(localStorage.getItem('tr')||'{}')}catch(e){}
 if(!t.tid)return;showNext();trShow();nx.scrollIntoView({block:'center'});
 const m=document.getElementById('trmsg');m.textContent='Checking your payment...';
 (async function go(n){const fd=new FormData();fd.append('checkout',cid);let r,d;
  try{r=await fetch('/book-translate/'+t.tid+'/paid',{method:'POST',body:fd});d=await r.json()}catch(e){r={status:0};d={}}
  if(r.ok){ev('book_translate_paid');trPoll(t.tid);return}
  if((r.status===402||r.status===0)&&n<12){m.textContent='Waiting for the payment to come through...';setTimeout(()=>go(n+1),10000);return}
  m.textContent=(d&&d.detail)||'That did not work.'})(0)})();
wf&&(wf.onsubmit=async e=>{e.preventDefault();const fd=new FormData();
 fd.append('email',document.getElementById('wante').value);fd.append('reason','want:'+WANT);
 try{await fetch('/lead'+location.search,{method:'POST',body:fd})}catch(x){}
 ev('want_email',{why:WANT});wf.hidden=true;document.getElementById('wantok').hidden=false});
document.getElementById('navgo').onclick=x=>{x.preventDefault();ev('nav_cta');drop.scrollIntoView({behavior:'smooth',block:'center'});fi.click()};
document.getElementById('again').onclick=()=>{ev('again');drop.scrollIntoView({behavior:'smooth',block:'center'});fi.click()};
// ponytail (12-08): christmas offer. "left" comes from /api/holiday (polar's paid orders); banner,
// price line and snow show only while the offer is on. closing the banner stops the snow for good
(function(){function snow(){const s=document.createElement('div');s.className='snow';s.setAttribute('aria-hidden','true');
 for(let i=0;i<28;i++){const f=document.createElement('i'),z=(2+Math.random()*5).toFixed(1);
  f.style.cssText='left:'+(Math.random()*100).toFixed(1)+'%;width:'+z+'px;height:'+z+'px;animation-duration:'+(9+Math.random()*10).toFixed(1)+'s;animation-delay:-'+(Math.random()*18).toFixed(1)+'s;--dx:'+Math.round(Math.random()*80-40)+'px';s.appendChild(f)}
 document.body.appendChild(s)}
 fetch('/api/holiday').then(r=>r.ok?r.json():null).then(h=>{window._hol=h;if(!h||!h.on)return;window.HOL=h;
  const step=h.left==null?'':(' Only <b>'+h.left+'</b> of '+h.seats+' left at $'+h.price+', then $'+h.next+'.');
  document.getElementById('holmsg').innerHTML='12 months of Shelf for <b>$'+h.price+'</b>, paid once (Shelf is $10 a month).'+step+' Until 2 January.';
  document.getElementById('holline2').innerHTML='12 months for $'+h.price+' once.'+(h.left==null?'':' '+h.left+' left at this price, then $'+h.next+'.');
  document.querySelectorAll('a[href^="/go/holiday"]').forEach(a=>a.href+='&v='+V);
  const l=document.getElementById('holline'),b=document.getElementById('hol');if(l){l.hidden=false}
  let closed=false;try{closed=localStorage.getItem('holx')==='1'}catch(e){}
  if(!b||closed)return;b.hidden=false;ev('holiday_view');snow();
  document.getElementById('holx').onclick=()=>{b.hidden=true;const s=document.querySelector('.snow');if(s)s.remove();
   try{localStorage.setItem('holx','1')}catch(e){};ev('holiday_close')}}).catch(()=>{})})();
</script></body></html>"""
PAGE_HEAD = PAGE_HEAD.replace("__CFB__", CF_BEACON)


def _proof() -> dict:
    """Real output for the sample file, computed here, so the page cannot lie."""
    raw = _sample_pdf()
    doc = pymupdf.open(stream=raw, filetype="pdf")
    blocks = list(_blocks(doc))
    # ponytail: count printed lines, not blocks; "8 lines" from 2 pages reads as a toy
    printed = sum(len(b.get("lines", [])) for pg in doc
                  for b in pg.get_text("dict")["blocks"] if b.get("type") == 0)
    lines = ["".join(s["text"] for s in ln["spans"]).strip() for b in doc[0].get_text("dict")["blocks"]
             if b.get("type") == 0 for ln in b.get("lines", [])]
    chapters = _structure(blocks, doc)
    doc.close()
    paras = [t for ch in chapters for k, t in ch if k == "p"]
    heads = [t for ch in chapters for k, t in ch if k in ("h1", "h2")]
    # ponytail: the before/after shows page 1 twice, so the printed lines are the ones the
    # first two EPUB paragraphs were rebuilt from, and the header/page number are what got cut
    book = paras[:2]
    joined = " ".join(book)
    body = [ln for ln in lines if ln and ln not in heads and ln in joined]
    cut = [ln for ln in lines if ln and ln not in heads and ln not in joined and ln not in " ".join(paras)]
    return {
        "paras": printed,
        "eparas": len(paras),
        "toc": heads,
        "pdflines": body,
        "book": book,
        "runhead": cut[0] if cut else "",
        "pageno": cut[-1] if len(cut) > 1 else "",
    }


def _alternates(lang: str) -> str:
    # ponytail: hreflang tells google the three pages are one page in three languages, not duplicates
    path = {"en": "/"} | {k: f"/{k}/" for k in LANGS}
    links = [f'<link rel="canonical" href="https://epub.ftak.net{path[lang]}">']
    links += [f'<link rel="alternate" hreflang="{LANGS[k]["hreflang"] if k in LANGS else "en"}" '
              f'href="https://epub.ftak.net{u}">' for k, u in path.items()]
    links.append('<link rel="alternate" hreflang="x-default" href="https://epub.ftak.net/">')
    return "\n".join(links)


# the demo video's caption and the fold under it. The video itself only says PDF and EPUB, so one file serves all languages
DEMO_TXT = {
    "en": ("A scan of The Poison Belt from 1913 on a small e-reader screen, drawn in a browser. First the PDF, then the same page from our EPUB, unedited.", "See the sample PDF line by line"),
    "pt": ("Um livro escaneado de 1913, The Poison Belt, numa tela pequena de e-reader, simulada no navegador. Primeiro o PDF, depois a mesma página no nosso EPUB, sem retoques.", "Ver o PDF de exemplo linha por linha"),
    "es": ("Un libro escaneado de 1913, The Poison Belt, en una pantalla pequeña de e-reader, simulada en el navegador. Primero el PDF, después la misma página en nuestro EPUB, sin retoques.", "Ver el PDF de ejemplo línea por línea"),
    "fr": ("Un livre scanné de 1913, The Poison Belt, sur un petit écran de liseuse, simulé dans un navigateur. D’abord le PDF, puis la même page dans notre EPUB, sans retouche.", "Voir le PDF d’exemple ligne par ligne"),
    "de": ("Ein gescanntes Buch von 1913, The Poison Belt, auf einem kleinen E-Reader-Bildschirm, im Browser nachgestellt. Erst das PDF, dann dieselbe Seite aus unserem EPUB, unbearbeitet.", "Das Beispiel-PDF Zeile für Zeile ansehen"),
    "it": ("Un libro scansionato del 1913, The Poison Belt, su un piccolo schermo di e-reader, simulato nel browser. Prima il PDF, poi la stessa pagina nel nostro EPUB, senza ritocchi.", "Vedi il PDF di esempio riga per riga"),
    "nl": ("Een gescand boek uit 1913, The Poison Belt, op een klein e-readerscherm, nagebootst in de browser. Eerst de pdf, dan dezelfde pagina uit onze EPUB, niet bijgewerkt.", "Bekijk de voorbeeld-pdf regel voor regel"),
}


def _page(lang: str = "en") -> str:
    pr = _proof()
    pdflines = "".join(f'<div class="ln"><span>{html.escape(t)}</span><i aria-label="line break">&crarr;</i></div>'
                       for t in pr["pdflines"])
    bookparas = "".join(f"<p>{html.escape(t)}</p>" for t in pr["book"])
    faq = [(q.replace("__FREEOCR__", str(FREE_OCR_PAGES)), a.replace("__FREEOCR__", str(FREE_OCR_PAGES)))
           for q, a in FAQ.get(lang, FAQ["en"])]
    faq_html = "".join(f"<details><summary>{html.escape(q)}</summary><p>{html.escape(a)}</p></details>"
                       for q, a in faq)
    faq_ld = json.dumps({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]},
        ensure_ascii=False).replace("</", "<\\/")
    app_ld = json.dumps({"@context": "https://schema.org", "@type": "WebApplication", "name": "ftak EPUB",
                         "alternateName": "pdf2epub", "url": "https://epub.ftak.net/",
                         "applicationCategory": "UtilitiesApplication", "operatingSystem": "Any (web browser)",
                         "description": "Converts PDF books and scans to EPUB with chapters, whole paragraphs and a table of contents.",
                         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD",
                                    "description": f"Text PDFs up to 2,000 pages; first {FREE_OCR_PAGES} pages of a scan"}})
    tpl = PAGE_HEAD
    for en, tr in (LANGS[lang]["pairs"] if lang in LANGS else []):
        assert en in tpl, f"{lang}: English text changed, update i18n.py: {en[:60]}"
        tpl = tpl.replace(en, tr)
    return (tpl
            .replace("__ALT__", _alternates(lang))
            .replace("__APPLD__", app_ld)
            .replace("__CSS__", PAGE_CSS)
            .replace("__DEMOCAP__", html.escape(DEMO_TXT[lang][0]))
            .replace("__DEMOSUM__", html.escape(DEMO_TXT[lang][1]))
            .replace("__PARAS__", str(pr["paras"]))
            .replace("__EPARAS__", str(pr["eparas"]))
            .replace("__TOCN__", str(len(pr["toc"])))
            .replace("__HEAD1__", html.escape(pr["toc"][0] if pr["toc"] else ""))
            .replace("__RUNHEAD__", html.escape(pr["runhead"]))
            .replace("__PAGENO__", html.escape(pr["pageno"]))
            .replace("__PDFLINES__", pdflines)
            .replace("__BOOKPARAS__", bookparas)
            .replace("__FAQLD__", faq_ld)
            .replace("__FAQ__", faq_html)
            .replace("__MAIL__", SHELF_MAIL)
            .replace("__TRACK__", TRACK_JS)
            .replace("__SHELFMAIL__", SHELF_MAIL)
            .replace("__FREEOCR__", str(FREE_OCR_PAGES)))


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    line = json.dumps({"t": datetime.now(timezone.utc).isoformat(), "visit": 1,
                       "ref": ref_of(request), "ua": ua_of(request)[:120]})
    _write(line)
    return _page()


@app.get("/pt/", response_class=HTMLResponse)
@app.get("/es/", response_class=HTMLResponse)
@app.get("/fr/", response_class=HTMLResponse)
@app.get("/de/", response_class=HTMLResponse)
@app.get("/it/", response_class=HTMLResponse)
@app.get("/nl/", response_class=HTMLResponse)
def index_lang(request: Request):
    lang = request.url.path.strip("/")
    _write(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "visit": 1,
                       "ref": ref_of(request) or lang, "ua": ua_of(request)[:120]}))
    return _page(lang)

SCAN_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/fonts.css">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/icon.png" sizes="192x192"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>Scan a book to EPUB - free</title>
<meta name="description" content="Photograph the pages of a book and get an EPUB with chapters and a table of contents. OCR runs on the pages, nothing is stored.">
<style>
:root{--bg:#faf7f0;--card:#fffdf8;--line:#e4ded2;--txt:#1b1916;--mut:#5b564d;--acc:#6b4ce6;--serif:"Newsreader",Georgia,serif;--mono:"JetBrains Mono",ui-monospace,Menlo,monospace}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:620px;margin:0 auto;padding:32px 18px 64px}
h1{font-family:var(--serif);font-weight:500;font-size:28px;margin:0 0 8px}p.lead{color:var(--mut);margin:0 0 20px;font-size:15px}
.card{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:22px}
button{background:var(--acc);color:#fff;border:0;border-radius:4px;padding:14px 20px;font-size:16px;font-weight:700;width:100%;margin-top:14px;cursor:pointer}
button:disabled{opacity:.5;cursor:wait}
input[type=text]{width:100%;background:#f4f0e7;border:1px solid var(--line);color:var(--txt);border-radius:4px;padding:12px;margin-top:10px}
.pick{display:block;border:1.5px dashed #d3ccbe;border-radius:6px;background:#f4f0e7;padding:26px 16px;text-align:center;cursor:pointer;transition:border-color .15s}
.pick:hover{border-color:var(--acc)}.pick b{display:block;font-size:15px;margin-bottom:4px}.pick span{color:var(--mut);font-size:12.5px}
#msg{margin-top:12px;font-size:14px;min-height:20px;color:var(--mut)}#msg.err{color:#a3301f}#msg.ok{color:#1f7a4d}
.note{color:var(--mut);font-size:13px;margin-top:18px}a{color:#553bc4}
</style>__CFB__</head><body><div class="wrap">
<h1>Scan a book to EPUB</h1>
<p class="lead">Photograph the pages of a physical book. The text gets read with OCR, map and
figure pages stay as images, and you get an EPUB for a Kindle, Kobo or phone. Nothing is stored.</p>
<div class="card">
<input id="file" type="file" accept="image/*" capture="environment" multiple hidden>
<label class="pick" for="file" id="pick"><b>Choose page photos</b><span>or take them with the camera</span></label>
<input id="title" type="text" placeholder="Title (optional)">
<button id="go">Convert pages to EPUB</button>
<div id="msg">Up to 60 pages per batch. Clear photos, one page per shot.</div>
</div>
<p class="note">Prefer a PDF you already have? <a href="/">Convert a PDF</a>. Scans are read with OCR,
so expect a few typos in the text, same as any OCR.</p>
<p class="note">Free, no signup, no watermark. The file is deleted after the download.</p>
</div><script>
const fi=document.getElementById('file'),go=document.getElementById('go'),msg=document.getElementById('msg');
fi.onchange=()=>{const n=[...fi.files].filter(f=>f.type.startsWith('image/')).length;
 if(n)document.getElementById('pick').innerHTML='<b>'+n+' page'+(n>1?'s':'')+' chosen</b><span>tap to change</span>'};
go.onclick=async()=>{
 const files=[...fi.files].filter(f=>f.type.startsWith('image/'));
 if(!files.length){msg.className='err';msg.textContent='Pick at least one page photo.';return}
 msg.className='';msg.textContent='Reading '+files.length+' page(s), this takes a minute…';go.disabled=true;
 try{
  const fd=new FormData();files.forEach(f=>fd.append('files',f,f.name));
  fd.append('title',document.getElementById('title').value);
  const r=await fetch('/scan'+location.search,{method:'POST',body:fd});
  if(!r.ok){const t=await r.text();throw new Error(r.status+': '+t.slice(0,140))}
  const b=await r.blob(),a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='book.epub';a.click();
  msg.className='ok';msg.textContent='Done. Open the EPUB and check the chapter list.'}
 catch(e){msg.className='err';msg.innerHTML=failHtml(e);
  if(/^413/.test(e.message))msg.innerHTML=PITCH}
 go.disabled=false};
</script></body></html>"""
SCAN_PAGE = SCAN_PAGE.replace("__CFB__", CF_BEACON)


@app.get("/scan", response_class=HTMLResponse)
def scan_page():
    # ponytail: pitches link here, so it reports a view like the landing page does
    return SCAN_PAGE.replace("</body>", f"<script>{TRACK_JS}</script></body>", 1)


@app.post("/scan")
async def scan(request: Request, files: list[UploadFile] = File(...), title: str = Form("")):
    # ponytail: phone scan -> OCR -> epub. reuses ocr_doc/ocr_chapters/build_epub, nothing stored.
    throttle(request, limit=6, window=300)
    ref = ref_of(request)
    if len(files) > SCAN_MAX_PAGES:
        raise HTTPException(413, f"max {SCAN_MAX_PAGES} pages per batch")
    doc = pymupdf.open()
    kb_in = 0
    for f in files:
        raw = await f.read()
        kb_in += len(raw) // 1024
        if not raw:
            continue
        try:
            page = doc.new_page(width=1240, height=1754)  # a4 at 150dpi, matches what most phones shoot
            page.insert_image(page.rect, stream=raw)
        except Exception:
            continue
    if doc.page_count == 0:
        doc.close()
        log(False, 0, kb_in, 0, "no images", ref, request=request)
        raise HTTPException(400, "could not read those images")
    npages = doc.page_count
    tlang, elang = ocr_lang(doc)
    pics = {}
    _dc_reset()
    pages = ocr_doc(doc, layout=True, lang=tlang, pics=pics) or []
    texts = [t for t, _ in pages]
    if not any(len(t) for t in texts):
        doc.close()
        log(False, npages, kb_in, 0, "scan-no-text", ref, request=request)
        raise HTTPException(422, "no readable text found, try a clearer photo of the page")
    figs = _scan_figures(doc, pages, pics)
    doc.close()
    data = build_epub(ocr_chapters(texts, figs), (title or "Scanned book")[:120], "", elang)
    log(True, npages, kb_in, len(data) // 1024, "scan+fig" if figs else "scan", ref, request=request)
    return StreamingResponse(BytesIO(data), media_type="application/epub+zip",
        headers={"Content-Disposition": "attachment; filename=book.epub"})


@app.get("/guides", response_class=HTMLResponse)
def guides_index():
    return guide_page("Guides", "Practical guides for converting PDFs to EPUB, scanning books and getting them onto a reader.", INDEX_BODY, "/guides")


@app.get("/guides/{slug}", response_class=HTMLResponse)
def guide(slug: str):
    g = GUIDES.get(slug)
    if not g:
        raise HTTPException(404, "no such guide")
    title, desc, body, *rest = g
    return guide_page(title, desc, body, "/guides/" + slug, faq=rest[0] if rest else None,
                      h1=rest[1] if len(rest) > 1 else None)


# ponytail: IndexNow key is public by design, the file only proves we own the host
INDEXNOW_KEY = "ad136bf29681a09265f8e9bd56452473"


def site_urls() -> list[str]:
    return ["/", "/pt/", "/es/", "/fr/", "/de/", "/it/", "/nl/", "/scan", "/shelf", "/guides"] + ["/guides/" + s for s in GUIDES]


@app.get(f"/{INDEXNOW_KEY}.txt")
def indexnow_key():
    return Response(INDEXNOW_KEY, media_type="text/plain")


# Bing Webmaster Tools ownership file for epub.ftak.net
@app.get("/BingSiteAuth.xml")
def bing_site_auth():
    return Response('<?xml version="1.0"?>\n<users>\n\t<user>D3BEB7C7751AD491B57DB5CD64488E7A</user>\n</users>',
                    media_type="application/xml")


@app.get("/sitemap.xml")
def sitemap():
    urls = site_urls()
    body = "".join(f"<url><loc>https://epub.ftak.net{u}</loc></url>" for u in urls)
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>',
                    media_type="application/xml")


def guide_page(title: str, desc: str, body: str, canonical: str, faq=None, h1=None) -> HTMLResponse:
    # ponytail: one template for every guide, no framework. faq = [(q, a)] -> visible list + FAQPage JSON-LD
    faq_html = faq_ld = ""
    if faq:
        faq_html = "<h2>FAQ</h2>" + "".join(f"<p><b>{html.escape(q)}</b><br>{html.escape(a)}</p>" for q, a in faq)
        faq_ld = '<script type="application/ld+json">' + json.dumps({"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}) + "</script>"
    # ponytail: AI crawlers follow links, not the sitemap, so every guide links to every other one
    more = "" if canonical == "/guides" else "<h2>More guides</h2><ul>" + "".join(
        f'<li><a href="/guides/{s}">{html.escape(g[0])}</a></li>'
        for s, g in GUIDES.items() if canonical != "/guides/" + s) + "</ul>"
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/fonts.css">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/icon.png" sizes="192x192"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(desc)}">
<link rel="canonical" href="https://epub.ftak.net{canonical}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="ftak EPUB">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{html.escape(desc)}">
<meta property="og:url" content="https://epub.ftak.net{canonical}">
<meta property="og:image" content="https://epub.ftak.net/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="A PDF page with tiny text and split words on an e-reader, next to the same page as a clean EPUB chapter">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="https://epub.ftak.net/og.png">
<meta name="twitter:title" content="{html.escape(title)}">
<meta name="twitter:description" content="{html.escape(desc)}">
{faq_ld}
<style>
:root{{--bg:#faf7f0;--card:#fffdf8;--line:#e4ded2;--txt:#1b1916;--mut:#5b564d;--acc:#6b4ce6;--serif:"Newsreader",Georgia,serif;--mono:"JetBrains Mono",ui-monospace,Menlo,monospace}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--txt);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.6}}
.wrap{{max-width:720px;margin:0 auto;padding:36px 20px 72px}}
h1{{font-family:var(--serif);font-weight:500;font-size:30px;margin:0 0 18px;letter-spacing:-.02em}}h2{{font-family:var(--serif);font-weight:500;font-size:20px;margin:30px 0 8px}}p,li{{color:#5b564d;max-width:68ch}}
code{{background:#f4f0e7;border:1px solid var(--line);border-radius:6px;padding:1px 5px;font-size:14px}}
a{{color:#553bc4}}.cta{{display:inline-block;background:var(--acc);color:#fff;border-radius:4px;padding:13px 20px;font-weight:700;text-decoration:none;margin-top:10px}}
.box{{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:20px;margin-top:26px}}
.foot{{color:var(--mut);font-size:13px;margin-top:34px}}
.mark{{display:inline-block;font-family:var(--serif);font-weight:500;font-size:19px;text-decoration:none;color:var(--txt);margin-bottom:26px}}.mark .dot{{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--acc);margin-right:9px}}
</style>{CF_BEACON}</head><body><div class="wrap">
<a class="mark" href="/"><span class="dot"></span>ftak EPUB</a>
<h1>{html.escape(h1 or title)}</h1>
{body}
{faq_html}
<div class="box"><b>Convert a PDF to EPUB</b><br>Free, no signup, real chapters and a table of contents.
<a class="cta" href="/">Open the converter</a></div>
{more}
<div class="foot">Other guides: <a href="/guides">all guides</a> · <a href="/scan">scan a physical book</a></div>
</div></body></html>""")


def _sample_pdf() -> bytes:
    # ponytail: generated on the fly, no binary in repo. Shows the three things we claim:
    # wrapped lines joined into one paragraph, running header + page number dropped, chapters detected.
    doc = pymupdf.open()
    chapters = [
        ("Chapter One", [
            "Every book begins with a page that says nothing about the book. The title sits high on the sheet, the author sits under it, and the rest of the page is white space doing quiet work.",
            "This sample file is generated for you, not pulled from a shelf. Convert it and open the result in your reader. If the sentences below arrive as whole paragraphs instead of one line per printed line, the converter did its job.",
            "The running header at the top of this page and the page number at the bottom are the two things a print PDF carries that a reader should never see. Neither one is in the EPUB you get back.",
        ]),
        ("Chapter Two", [
            "A page is a container, not a thought. Words wrap at the margin because paper has an edge, and a converter that treats every wrap as a paragraph break hands you a book that reads like a shopping list.",
            "What a reader wants is the shape the author wrote: paragraphs, headings, chapters. That shape is recoverable. Text blocks in the PDF carry it, and blocks are what this converter reads.",
            "So the second chapter exists to prove the table of contents. Two entries in the file, two entries in the menu of your reader, each one a tap away from where it belongs.",
        ]),
        ("Chapter Three", [
            "Scanned books take a different road. There are no text blocks to read, only pixels, so the pages go through OCR first and the same structure pass runs on the result.",
            "The first twenty pages of a scan are free. It is slower, because a machine is reading photographs of paper, but the output is the same EPUB with the same chapters and the same paragraphs.",
            "We don't keep your PDF. A free EPUB is deleted after you download it, a paid one after 7 days. Scanned pages are sent to Google's OCR to be read, and hard ones can go to an AI model. No account, and nothing is sold.",
        ]),
    ]
    for i, (head, paras) in enumerate(chapters):
        page = doc.new_page()
        page.insert_text((72, 60), "Sample Book - a running header", fontsize=9, color=(0.45, 0.45, 0.45))
        page.insert_text((72, 120), head, fontsize=22)
        y = 158
        for text in paras:
            rect = pymupdf.Rect(72, y, 520, 760)
            # ponytail: no lineheight arg, it makes pymupdf emit one block per line
            left = page.insert_textbox(rect, text, fontsize=11)
            if left < 0:
                break
            y = rect.y1 - left + 14
        page.insert_text((300, 780), str(i + 1), fontsize=9)
    data = doc.tobytes()
    doc.close()
    return data


@app.get("/thanks", response_class=HTMLResponse)
def thanks(request: Request):
    # ponytail: polar success url lands here; log the checkout id so we know which link converted
    cid = re.sub(r"[^0-9A-Za-z_-]", "", request.query_params.get("checkout_id") or "")[:80]
    line = json.dumps({"t": datetime.now(timezone.utc).isoformat(), "visit": 1,
                       "ref": "thanks", "checkout_id": cid, "ua": ua_of(request)[:120]})
    _write(line)
    # ponytail: hand the subscriber their key here. polar sends the checkout id, so a junk request
    # gets no key. the key is what lifts the per-file ceiling, no account needed.
    key, batch, hol = "", False, False
    if paid_checkout(cid, SHELF_PRODUCT):
        key = issue_key(cid)
    elif paid_checkout(cid, BATCH_PRODUCT):
        key, batch = issue_key(cid, BATCH_DAYS), True
    elif any(paid_checkout(cid, p) for p in HOLIDAY_PRODUCTS):
        key, batch, hol = issue_key(cid, HOLIDAY_DAYS), True, True
    elif LIBRARY_PRODUCT and paid_checkout(cid, LIBRARY_PRODUCT):
        key, batch = issue_key(cid, LIBRARY_DAYS, LIBRARY_SHARP), True
    elif paid_checkout(cid, PACK_PRODUCT):
        key = issue_key(cid, credits=PACK_CREDITS)
    pack = bool(key) and key_credits(key) is not None
    lib = bool(key) and not pack and sharp_left(key) > 0
    days = LIBRARY_DAYS if lib else (HOLIDAY_DAYS if hol else BATCH_DAYS)
    pname = "Credit pack" if pack else ("Library pass" if lib else ("Holiday pass" if hol else ("Batch pass" if batch else "Shelf")))
    next_step = ("Your key is saved in this browser. Go to the <a href=\"/\">converter</a> and upload: "
                 + ("the page shows your credits left, and a book only spends credits past the free part. "
                    "Tick AI reading for faded scans." if pack else
                    "no monthly limit, any number of books up to 2,000 pages each, scans get OCR (expect the usual OCR typos)."))
    if pack:
        intro = (f"The Credit pack is {PACK_CREDITS} credits that never expire. A book spends credits only past "
                 "the free part: a text PDF or a scan that already has text 1 credit per 10 pages, a scan that "
                 "needs OCR 1 per page, AI reading 3 per page it re-reads. Books up to 2,000 pages, scans included.")
    else:
        lead = (f"The Library pass is {LIBRARY_DAYS} days of Shelf plus the sharper AI reading for faded scans, paid once"
                if lib else ("The Holiday pass is 12 months of Shelf, paid once" if hol
                             else "The Batch pass is 30 days of Shelf, paid once" if batch else "Shelf is $10 a month"))
        intro = lead + ": no monthly limit, any number of books, each up to 2,000 pages, scans included."
    key_html = ""
    if key:
        key_html = (f'<div class="card"><p><b>Your {pname} key</b></p>'
            f'<p>Put this on the end of the converter link and your uploads get the paid limits '
            f'(2,000 pages per file, 1GB){f" for the next {days} days. It does not renew" if batch else ""}. '
            f'This browser remembers it too:</p>'
            f'<p><code>https://epub.ftak.net/?k={key}</code></p>'
            f'<p>No account, no password. I also emailed it to the address you paid with, so it is '
            f'in your inbox for a new device. Not there in a few minutes? Check spam, or email '
            f'<code>{SHELF_MAIL}</code> and I will send it again.</p></div>')
    elif cid:
        key_html = ('<div class="card"><p><b>Payment not confirmed yet</b></p>'
            '<p>Polar has not shown me a completed payment for this checkout. If you were just '
            f'charged, reply to the Polar receipt and I will send your key.</p></div>')
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/fonts.css">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/icon.png" sizes="192x192"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>Thanks - ftak EPUB {pname}</title>
<style>:root{{--bg:#faf7f0;--card:#fffdf8;--line:#e4ded2;--txt:#1b1916;--dim:#5b564d;--acc:#6b4ce6;--serif:"Newsreader",Georgia,serif;--mono:"JetBrains Mono",ui-monospace,Menlo,monospace}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--txt);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.6}}
.wrap{{max-width:620px;margin:0 auto;padding:56px 20px}}
h1{{font-family:var(--serif);font-weight:500;font-size:28px;letter-spacing:-.02em;margin:0 0 12px}}p{{color:var(--dim);margin:0 0 14px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:20px;margin-top:22px}}
b{{color:var(--txt)}}a{{color:var(--acc)}}code{{font-family:ui-monospace,Menlo,monospace;font-size:14px;word-break:break-all}}.mark{{display:inline-block;font-family:var(--serif);font-weight:500;font-size:17px;text-decoration:none;color:var(--txt);margin-bottom:22px}}.mark .dot{{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--acc);margin-right:8px}}</style></head>
<body><div class="wrap">
<a class="mark" href="/"><span class="dot"></span>ftak EPUB</a>
<h1>You're in.</h1>
<p>{intro}</p>
{key_html}
<div class="card">
<p><b>What happens next</b></p>
<p>{next_step}</p>
<p>A file the converter chokes on? Email it to <code>{SHELF_MAIL}</code> with the book title in the subject line
and we will rerun it on the big-file converter.</p>
<p>We don't keep your PDF. A free EPUB is deleted after the download, a paid one after 7 days. <a href="/privacy">How files are handled</a>.</p>
</div>
<p>Questions about the plan, or a file that is over 1GB? Same address.</p>
</div><script>{TRACK_JS}
ev('return',{{cid:{json.dumps(cid)}}});
if({json.dumps(key)}){{try{{localStorage.setItem('k',{json.dumps(key)})}}catch(e){{}}
 foundAsk(document.querySelector('.card'),'paid')}}</script></body></html>""")


@app.get("/publish", response_class=HTMLResponse)
def publish_page(request: Request):
    # 11-24 test: "Author edition" $29 a book fake door for authors with only a print PDF. Readout 12-08 FAIL:
    # 50 visits, 0 author leads, 0 inquiries (bar was 2+ paid or 5+). User 12-09: take it down. The URL stays,
    # noindex, so old links land on the converter instead of a 404.
    event("view", request, path="/publish")
    return HTMLResponse("""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<link rel="stylesheet" href="/fonts.css">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/icon.png" sizes="192x192"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>Author edition: not offered right now | ftak EPUB</title>
<style>body{margin:0;background:#faf7f0;color:#1b1916;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.6}
.wrap{max-width:560px;margin:0 auto;padding:72px 20px}h1{font-family:"Newsreader",Georgia,serif;font-weight:500;font-size:30px;margin:0 0 12px}
p{color:#5b564d}a{color:#6b4ce6}</style></head><body><div class="wrap">
<h1>The author edition is not offered right now.</h1>
<p>You can still turn your book's PDF into an EPUB yourself: the <a href="/?s=publish">converter</a> does text PDFs free
up to 2,000 pages; a scanned book is free for the first 20 pages, and the whole scan is $5.</p>
</div></body></html>""")


@app.get("/onebook", response_class=HTMLResponse)
def onebook(request: Request):
    # ponytail: separate polar success page for the $5 one-book unlock, so it never mints a Shelf key
    cid = re.sub(r"[^0-9A-Za-z_-]", "", request.query_params.get("checkout_id") or "")[:80]
    line = json.dumps({"t": datetime.now(timezone.utc).isoformat(), "visit": 1,
                       "ref": "onebook", "checkout_id": cid, "ua": ua_of(request)[:120]})
    _write(line)
    limit = onebook_pages(cid)
    paid = bool(limit)
    # ponytail: paid means the upload box right here, converted on the spot. email stays the fallback
    prev = onebook_job(cid) if paid else {}
    if paid:
        box = """<input id="file" type="file" accept=".pdf">
<button class="btn" id="go">Convert my book</button>"""
        top = (f"""<p><b>Payment confirmed.</b> Choose the PDF and it converts now, up to {limit:,} pages, scans included.</p>
{box}
<p id="msg"></p>""" if not prev else
               f"""<p><b>{"Your book is ready." if prev["done"] else "Your book is converting."}</b> {html.escape(re.sub(r"[.]pdf$", "", prev["name"], flags=re.I))}</p>
<p id="msg"></p>
<details style="margin:18px 0 14px"><summary style="cursor:pointer;font-size:14px">Convert the same PDF again</summary>
<div style="margin-top:10px">{box}</div></details>""")
        main = f"""<div class="card">
{top}
<p style="font-size:13px">A long scan takes a few minutes. You can close this page: we also email the finished book to the
address you paid with, and this page shows it when you come back. Bookmark it, there is no account.
One book per payment. Converting the same file again is free if you need to.</p>
</div>
<p>Something wrong with the result? Email <code>{SHELF_MAIL}</code> with the checkout ID
<code>{html.escape(cid)}</code> and we will rerun it or refund you.</p>"""
    else:
        cid_html = (f"<p>Checkout ID: <code>{html.escape(cid)}</code></p>" if cid else
                    "<p>If you just paid and there is no checkout ID in the address, reply to the Polar receipt.</p>")
        main = f"""<div class="card">
<p><b>Payment not confirmed yet.</b> Polar can take a few seconds, so
<a href="">reload this page</a> first.</p>
<p>Still not confirmed? Reply to the Polar receipt or email <code>{SHELF_MAIL}</code> from the email you paid with,
and we will confirm the payment so this page unlocks the converter.</p>
{cid_html}
</div>"""
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/fonts.css">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/icon.png" sizes="192x192"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>One book - ftak EPUB</title>
<style>:root{{--bg:#faf7f0;--card:#fffdf8;--line:#e4ded2;--txt:#1b1916;--dim:#5b564d;--acc:#6b4ce6;--serif:"Newsreader",Georgia,serif;--mono:"JetBrains Mono",ui-monospace,Menlo,monospace}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--txt);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.6}}
.wrap{{max-width:620px;margin:0 auto;padding:56px 20px}}
h1{{font-family:var(--serif);font-weight:500;font-size:28px;letter-spacing:-.02em;margin:0 0 12px}}p{{color:var(--dim);margin:0 0 14px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:20px;margin-top:22px}}
.btn{{display:block;width:100%;margin:12px 0;background:var(--acc);color:#fff;border:0;border-radius:6px;padding:13px 20px;font:inherit;font-weight:700;cursor:pointer}}.btn:disabled{{opacity:.55;cursor:wait}}
input[type=file]{{width:100%;font:inherit}}#msg.err{{color:#a3301f}}#msg.ok{{color:#1f7a4d}}
b{{color:var(--txt)}}a{{color:#553bc4}}code{{font-family:ui-monospace,Menlo,monospace;font-size:14px;word-break:break-all}}.mark{{display:inline-block;font-family:var(--serif);font-weight:500;font-size:17px;text-decoration:none;color:var(--txt);margin-bottom:22px}}.mark .dot{{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--acc);margin-right:8px}}</style></head>
<body><div class="wrap">
<a class="mark" href="/"><span class="dot"></span>ftak EPUB</a>
<h1>One book.</h1>
<p>Paid once. We don't keep your PDF; the EPUB stays for 7 days so you can download it again.</p>
{main}
<p><a href="/">Back to the free converter</a></p>
</div><script>{TRACK_JS}
ev('return',{{cid:{json.dumps(cid)}}});
if({json.dumps(paid)})try{{localStorage.setItem('onebook',{json.dumps(cid)})}}catch(e){{}}
const go=document.getElementById('go'),fi=document.getElementById('file'),msg=document.getElementById('msg');
if(go)go.onclick=async()=>{{
 const f=fi.files[0];if(!f){{msg.className='err';msg.textContent='Choose a PDF first.';return}}
 go.disabled=true;msg.className='';msg.textContent='Converting... a long scan takes a few minutes.';
 const fd=new FormData();fd.append('f',f);
 try{{const u=await runJob('/convert?paid='+encodeURIComponent({json.dumps(cid)}),fd,{{'X-V':V}},
   n=>{{if(n>=5)msg.textContent='Converting your book ('+clock(n)+'). Big books take a few minutes. You can close this page: we also email the book to the address you paid with, and this page shows it when you come back.'}});
  await dlReady(u,(f.name||'book').replace(/\.pdf$/i,'')+'.epub');
  msg.className='ok';msg.textContent='Done. Your EPUB is ready.';try{{localStorage.removeItem('onebook')}}catch(e){{}}}}
 catch(e){{msg.className='err';msg.innerHTML=failHtml(e)}}
 go.disabled=false}};
const PREV={json.dumps(prev).replace("<", chr(92) + "u003c")};
if(PREV.job)(async()=>{{const nm=PREV.name.replace(/\.pdf$/i,'')+'.epub';ev('book_back',{{why:PREV.done?'done':'running'}});
 try{{let u='/job/'+PREV.job+'/epub';
  if(!PREV.done){{go.disabled=true;msg.textContent='Picking it up where you left it...';
   u=await pollJob(PREV.job,n=>{{msg.textContent='Still converting ('+clock(n)+' since you opened this page). You can close it: we also email the book to the address you paid with.'}})}}
  document.querySelector('.card b').textContent='Your book is ready.';await dlReady(u,nm);msg.className='ok';msg.textContent='Done. Your EPUB is ready.'}}
 catch(e){{msg.className='err';msg.innerHTML=failHtml(e)}}
 go.disabled=false}})();
</script></body></html>""")


@app.post("/lead")
async def lead(request: Request, email: str = Form(""), pages: int = Form(0), reason: str = Form("")):
    # ponytail: the cap rejection is the moment of intent, so take the email right there
    e = email.strip()[:120]
    if not e:
        return JSONResponse({"ok": False}, status_code=400)
    line = json.dumps({"t": datetime.now(timezone.utc).isoformat(), "ok": False, "pages": pages,
                       "in": 0, "out": 0, "err": "lead:" + reason[:60], "ref": ref_of(request),
                       "email": e, "ua": ua_of(request)[:120]})
    _write(line)
    return {"ok": True}


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")



@app.post("/freebook")
async def freebook(request: Request, email: str = Form(""), pages: int = Form(0)):
    # ponytail (11-12): sales came from talking to readers, and 102 cap hits left 6 emails. so the first whole
    # book is free for an email: they see the full book work, and we can write to them about the next one
    e = email.strip().lower()[:120]
    if not EMAIL_RE.match(e):
        return JSONResponse({"ok": False, "why": "email"}, status_code=400)
    rows = _freebook_rows()
    if any(len(r) > 1 and r[1] == e for r in rows if r[0] != "used"):
        return JSONResponse({"ok": False, "why": "used"}, status_code=409)
    ip = (request.client.host if request.client else "") or "-"
    today = datetime.now(timezone.utc).date().isoformat()
    if sum(1 for r in rows if r[0] != "used" and r[2:4] == [ip, today]) >= 2:
        return JSONResponse({"ok": False, "why": "used"}, status_code=429)
    token = secrets.token_urlsafe(12)
    try:
        with FREEBOOK.open("a") as fh:
            fh.write(f"{token} {e} {ip} {today}\n")
    except OSError:
        return JSONResponse({"ok": False}, status_code=500)
    _write(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "ok": False, "pages": pages, "in": 0,
                       "out": 0, "err": "lead:freebook", "ref": ref_of(request), "email": e,
                       "ua": ua_of(request)[:120]}))
    return {"ok": True, "token": token}


LIBRARY_CARD = f"""<div class="card">
<p><b>A library of old scans? Library pass, $25 once</b></p>
<ul>
<li><b>{LIBRARY_DAYS} days</b> of the Shelf limits: any number of books, up to 2,000 pages each.</li>
<li><b>Sharper reading for faded print.</b> Regular OCR misreads old, faded or unusual type. Pages it is unsure of get a second reading by an AI vision model, up to {LIBRARY_SHARP:,} pages. On our test of faded Telugu pages, that took accuracy from 87% to 97%.</li>
<li>Telugu, Hindi, English, Portuguese and Spanish scans. No renewal.</li>
</ul>
<blockquote style="margin:14px 0 4px;padding:2px 0 2px 14px;border-left:3px solid var(--acc);color:var(--txt);font-family:var(--serif);font-size:17px;line-height:1.5">
"They look awesome. I never expected these weird formatted books could be converted to EPUB. Now I can read them on my phone and Kindle with font adjustments."</blockquote>
<p style="margin:0 0 6px;font-size:14px">A reader with a library of old Telugu books</p>
<a class="btn" href="/go/library?why=shelfpage" data-go>Library pass - $25 once</a>
</div>"""


@app.get("/shelf", response_class=HTMLResponse)
def shelf(request: Request):
    # ponytail: the paid tier needs a linkable page, otherwise only the founder can point people at it
    ref = ref_of(request)
    line = json.dumps({"t": datetime.now(timezone.utc).isoformat(), "visit": 1,
                       "ref": "shelf" + ("|" + ref if ref else ""), "ua": ua_of(request)[:120]})
    _write(line)
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/fonts.css">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/icon.png" sizes="192x192"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>Shelf - ftak EPUB</title>
<meta name="description" content="Shelf: $10/month, no monthly limit. Any number of books, each up to 2,000 pages, scans included.">
<link rel="canonical" href="https://epub.ftak.net/shelf">
<style>:root{{--bg:#faf7f0;--card:#fffdf8;--line:#e4ded2;--txt:#1b1916;--dim:#5b564d;--acc:#6b4ce6;--ok:#1f7a4d;--serif:"Newsreader",Georgia,serif;--mono:"JetBrains Mono",ui-monospace,Menlo,monospace}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--txt);
font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.6}}
.wrap{{max-width:640px;margin:0 auto;padding:56px 20px}}
h1{{font-family:var(--serif);font-weight:500;font-size:30px;letter-spacing:-.02em;margin:0 0 10px}}p{{color:var(--dim);margin:0 0 14px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:20px;margin-top:22px}}
b{{color:var(--txt)}}a{{color:#553bc4}}code{{font-family:ui-monospace,Menlo,monospace;font-size:14px}}
.btn{{display:inline-block;background:var(--acc);color:#fff;text-decoration:none;border-radius:6px;
padding:13px 20px;font-weight:650;margin-top:8px}}
ul{{color:var(--dim);padding-left:20px}}li{{margin:0 0 6px}}.mark{{display:inline-block;font-family:var(--serif);font-weight:500;font-size:17px;text-decoration:none;color:var(--txt);margin-bottom:22px}}.mark .dot{{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--acc);margin-right:8px}}</style></head>
<body><div class="wrap">
<a class="mark" href="/"><span class="dot"></span>ftak EPUB</a>
<h1>Shelf</h1>
<p>The free converter stays free. Shelf is for the people who have a shelf.</p>
<p>One reader put 68 books through the free converter in 32 minutes. Seven of the uploads
hit the free page cap. Shelf is for that reader.</p>
<div class="card">
<p><b>$10 a month, included</b></p>
<ul>
<li><b>No monthly limit.</b> Convert as many books as you like.</li>
<li><b>Whole scans go through.</b> The free converter reads the first {FREE_OCR_PAGES} pages of a scan. Shelf reads whole scans, up to 2,000 pages per file.</li>
<li>Repair: re-run and fix a conversion as many times as you want.</li>
<li>We don't keep your PDF. A paid EPUB stays for 7 days so you can download it again.</li>
</ul>
<blockquote style="margin:14px 0 4px;padding:2px 0 2px 14px;border-left:3px solid var(--acc);color:var(--txt);font-family:var(--serif);font-size:17px;line-height:1.5">
"So far I've been really impressed. I have a huge collection of old PDFs that are clamouring to make the transition to the age of the tiny e-reader."</blockquote>
<p style="margin:0 0 6px;font-size:14px">Nick, UK, after 4 scanned books of 700 to 1,500 pages</p>
<a class="btn" href="/go/shelf?why=shelfpage" data-go>Subscribe - $10/month</a>
<a class="btn" style="background:transparent;color:var(--txt);border:1px solid var(--line)" href="/go/batch?why=shelfpage" data-go>Or $10 once - 30 days, no renewal</a>
<p style="margin:12px 0 0;font-size:14px">One shelf to convert, not a habit? The one-time pass gives the same limits for 30 days and then simply ends. Not happy? Email me within 30 days of a payment and I refund it in full. Cancel any time.</p>
</div>
{LIBRARY_CARD if LIBRARY_URL and OPENROUTER_KEY else ""}
<p><b>What you get when you subscribe:</b> a private key. Put it on the end of
the converter link, like <code>epub.ftak.net/?k=YOURKEY</code>, and your uploads go to the paid
limits. No account, no password, nothing to set up.</p>
<div class="card">
<p><b>One big book, not a shelf?</b></p>
<p>Pay once. You come straight back to an upload box and the book converts on the spot. Scans get OCR.</p>
<a class="btn" href="/go/short?why=shelfpage" data-go>Up to 400 pages - $3</a>
<a class="btn" href="/go/onebook?why=shelfpage" data-go>Up to 2,000 pages - $5</a>
<p style="margin:12px 0 0;font-size:14px">Not happy with the book? Full refund within 30 days, no questions asked.</p>
</div>
<p>Over 2,000 pages?
<a href="mailto:{SHELF_MAIL}?subject=Over%202000%20pages">Email us the page count</a>
and we raise the limit for your book.</p>
<p>The <a href="/">free converter</a> handles one PDF up to 1GB and 2,000 pages, and scans up to
{FREE_OCR_PAGES} pages, with no signup.</p>
</div><script>{TRACK_JS}
document.querySelectorAll('[data-go]').forEach(a=>a.href+='&v='+V);</script></body></html>""")


@app.get("/sample.pdf")
def sample_pdf():
    return Response(_sample_pdf(), media_type="application/pdf",
                    headers={"Content-Disposition": "inline; filename=sample.pdf"})

ROBOTS_TXT = """User-agent: *
Allow: /

# AI search, answer and training bots, named so AI answers can read and cite the site.
User-agent: GPTBot
User-agent: OAI-SearchBot
User-agent: ChatGPT-User
User-agent: ClaudeBot
User-agent: Claude-SearchBot
User-agent: Claude-User
User-agent: Google-Extended
User-agent: Google-CloudVertexBot
User-agent: Google-Agent
User-agent: GoogleOther
User-agent: Applebot
User-agent: Applebot-Extended
User-agent: bingbot
User-agent: PerplexityBot
User-agent: Perplexity-User
User-agent: meta-externalagent
User-agent: meta-externalfetcher
User-agent: meta-webindexer
User-agent: Amazonbot
User-agent: Amzn-SearchBot
User-agent: Amzn-User
User-agent: MistralAI-Index
User-agent: MistralAI-User
User-agent: MistralAI-Training
User-agent: GrokAgent
User-agent: DuckAssistBot
User-agent: Bravebot
User-agent: YouBot
User-agent: cohere-ai
User-agent: cohere-training-data-crawler
User-agent: CCBot
User-agent: Bytespider
User-agent: KimiBot
User-agent: PetalBot
User-agent: Diffbot
User-agent: LinerBot
User-agent: Cloudflare-AI-Search-External
Allow: /

Sitemap: https://epub.ftak.net/sitemap.xml
"""


@app.get("/robots.txt")
def robots():
    # ponytail: fastapi does not serve static files, so the rule lives here
    return Response(ROBOTS_TXT, media_type="text/plain")


@app.get("/llms.txt")
def llms_txt():
    # ponytail: AI assistants already send converters (chatgpt.com in /stats); give them the facts in one file
    guides = "\n".join(f"- [{v[0]}](https://epub.ftak.net/guides/{k})" for k, v in GUIDES.items())
    faq = "\n".join(f"- {q} {a}".replace("__FREEOCR__", str(FREE_OCR_PAGES)) for q, a in FAQ["en"])
    body = f"""# ftak EPUB (epub.ftak.net)

> ftak EPUB (earlier called pdf2epub; not related to pdf2epub.ai) is a free PDF to EPUB converter at https://epub.ftak.net. It rebuilds real paragraphs (not one line per printed line), turns headings into chapters with a clickable table of contents, drops running headers and page numbers, moves footnotes to the end of each chapter, and reads scanned books with OCR. Output is EPUB3 for Kindle (via Send to Kindle), Kobo, Apple Books and phone readers. No account, no watermark; PDFs are not kept; a free EPUB is deleted after the download, a paid one after 7 days. A whole scanned book costs $1 (scan with a text layer), $3 (up to 400 pages) or $5 (up to 2,000), paid once; the first 20 pages are free.

## Pricing

- Free: one PDF at a time, any length up to 2,000 pages and 1GB. Scanned books: the first {FREE_OCR_PAGES} pages get OCR free.
- Scanned book languages: English, Portuguese, Spanish, Hindi, Telugu and Arabic (right to left). Text PDFs work in any language.
- One book, scans included: $3 once up to 400 pages, $5 once up to 2,000 pages; $1 for a scan that already has a text layer: https://epub.ftak.net/shelf
- Shelf: $10 a month, no monthly limit, any number of books up to 2,000 pages each, scans included: https://epub.ftak.net/shelf
- Batch pass: $10 once, the Shelf limits for 30 days, no renewal: https://epub.ftak.net/shelf

## Pages

- Converter (English): https://epub.ftak.net/
- Portuguese: https://epub.ftak.net/pt/
- Spanish: https://epub.ftak.net/es/
- French: https://epub.ftak.net/fr/
- German: https://epub.ftak.net/de/
- Italian: https://epub.ftak.net/it/
- Dutch: https://epub.ftak.net/nl/
- Scan a physical book with your phone: https://epub.ftak.net/scan
- All guides: https://epub.ftak.net/guides

## Guides

{guides}

## FAQ

{faq}
"""
    return Response(body, media_type="text/plain; charset=utf-8")


FONT_DIR = Path(__file__).parent / "fonts"
FONT_CSS = """@font-face{font-family:Newsreader;src:url(/fonts/newsreader-latin.woff2) format("woff2");
font-weight:400 500;font-style:normal;font-display:swap}
@font-face{font-family:"JetBrains Mono";src:url(/fonts/jetbrainsmono-latin.woff2) format("woff2");
font-weight:400 500;font-style:normal;font-display:swap}
"""


@app.get("/fonts.css")
def fonts_css():
    # ponytail: no static mount, one cached sheet beats repeating @font-face in six templates
    return Response(FONT_CSS, media_type="text/css",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/fonts/{name}")
def font_file(name: str):
    f = FONT_DIR / name
    if f.suffix != ".woff2" or not f.is_file():
        raise HTTPException(404)
    return Response(f.read_bytes(), media_type="font/woff2",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/demo.mp4")
@app.get("/demo.jpg")
def demo_file(request: Request):
    # FileResponse answers Range requests; iPhone Safari plays no video without them
    name = request.url.path.lstrip("/")
    return FileResponse(BRAND_DIR / name, media_type="video/mp4" if name.endswith("4") else "image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


STUDY_PRODUCT = "b2614c76-25ce-4d9d-9cae-846bb42a2043"  # ftak.net/study pass, same polar account
STUDY_DAYS = 123  # 4 months, like the emailed key


@app.get("/api/study-order")
def study_order(checkout_id: str = ""):
    """ftak.net asks here whether a study pass was paid for: this server holds the polar token.

    Says only paid + until, never who. 503 when polar is silent, so a buyer is never told "not paid".
    """
    head = {"Cache-Control": "no-store"}
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", checkout_id):
        return JSONResponse({"paid": False}, headers=head)
    if not POLAR_TOKEN:
        return JSONResponse({"error": "no answer"}, status_code=503, headers=head)
    req = urllib.request.Request(POLAR_ORDERS + "?limit=1&checkout_id=" + checkout_id,
                                 headers={"Authorization": "Bearer " + POLAR_TOKEN,
                                          "User-Agent": "pdf2epub/1.0", "Polar-Version": POLAR_VERSION})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            items = json.load(r)["items"]
        o = items[0] if items else {}
        # a refunded order has status "refunded", so its pass ends
        if o.get("status") != "paid" or o.get("product_id") != STUDY_PRODUCT:
            return JSONResponse({"paid": False}, headers=head)
        until = datetime.fromisoformat(o["created_at"].replace("Z", "+00:00")) + timedelta(days=STUDY_DAYS)
    except Exception:
        return JSONResponse({"error": "no answer"}, status_code=503, headers=head)
    return JSONResponse({"paid": until > datetime.now(timezone.utc), "until": until.isoformat()}, headers=head)


@app.get("/healthz")
@app.get("/health")
def healthz():
    return {"ok": True}

BRAND_DIR = Path(__file__).parent / "brand"
_BRAND = {"favicon.ico": "image/x-icon", "icon.png": "image/png", "apple-touch-icon.png": "image/png", "og.png": "image/png"}


@app.get("/favicon.ico")
@app.get("/icon.png")
@app.get("/apple-touch-icon.png")
@app.get("/og.png")
def brand_file(request: Request):
    # icon + share card: Google shows the favicon next to the result, Reddit/X/WhatsApp show og.png
    name = request.url.path.lstrip("/")
    return Response((BRAND_DIR / name).read_bytes(), media_type=_BRAND[name],
                    headers={"Cache-Control": "public, max-age=86400"})

@app.get("/privacy", response_class=HTMLResponse)
def privacy():
    return ("<h1>Privacy</h1><p>We don't keep your PDF. A free EPUB is deleted after you download it, or after an hour. A paid one stays for 7 days so you can download it again.</p><p>To read a scan, its pages are sent to Google's OCR (Google Drive) and the copy there is deleted once the text is read. Pages that are hard to read, and words that a PDF stores as a picture, can also go to an AI model through OpenRouter.</p><p>Counts (pages, bytes) and your country (looked up from your IP address, which is not stored; IP geolocation by DB-IP.com) logged to conversions.log. "
            "If you type an email we keep it in the same log, used only to contact you about the paid tier, to send you a link you asked for, and to email you a file "
            "if a conversion needs a queue. The page keeps a random id in your browser's localStorage so we can count "
            "how many people get from upload to download; it is not a cookie and is never linked to your name. "
            "If you answer \"How did you find us?\", your answer is counted with that id. "
            "Page visits are also counted by Cloudflare Web Analytics, which uses no cookies and does not track you across sites. No accounts, no ad trackers, nothing resold.</p><p><a href='/'>back</a></p>")

BEACONS = {"look_switch", "found_show", "found_via", "view", "multi_wall", "pick", "submit", "done", "fail", "pitch", "return", "sample", "lead", "faq", "again",
           "want_view", "translate_click", "desktop_click", "audio_click", "want_email", "djvu_pick", "kindle_click", "nobuy", "bilingual_click", "articles_click", "koreader_click", "telegram_click", "phoneapp_click", "author_lead", "nav_cta", "holiday_view", "holiday_close", "preview_auto", "desktop_yes", "desktop_no", "phonesheet_show", "phonesheet_pay", "phonesheet_close", "dl_click", "book_back", "hero_video_play", "key_help"}  # ponytail: want_* = fake doors; kindle (11-16): DropKind sells send-to-Kindle, new-Kindle wave from 11-28


@app.get("/api/holiday")
def api_holiday():
    st = {k: v for k, v in holiday_state().items() if k != "url"}
    return JSONResponse(st, headers={"Cache-Control": "no-store"})


@app.post("/e")
async def beacon(request: Request):
    # ponytail: the page reports its own funnel steps; bots rarely run js, so a view here is a person
    body = (await request.body())[:1024]
    try:
        d = json.loads(body or b"{}")
    except ValueError:
        return Response(status_code=204)
    n = str(d.get("n") or "")
    v = str(d.get("v") or "")
    if n not in BEACONS or not re.fullmatch(r"[0-9A-Za-z]{8,40}", v) or is_bot(ua_of(request)):
        return Response(status_code=204)
    extra = {k: str(d[k])[:80] for k in ("src", "why", "status", "cid", "path", "h") if d.get(k)}
    _write(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "ev": n, "v": v,
                       "ua": ua_of(request)[:120], "cc": cc_of(request), **extra}))
    return Response(status_code=204)


@app.get("/key")
def key_view(request: Request):
    """Is this one of our keys? The page asks once per load, so a wrong one is named instead of priced."""
    k = (request.query_params.get("k") or "").strip()[:64]
    state = _key_look(k)[1] if k else "bad"
    if state == "bad" and not is_bot(ua_of(request)):
        event("key_bad", request, why="invoice" if k.upper().startswith("PDF2EPUB-") else "other")
    return JSONResponse({"state": state}, headers={"Cache-Control": "no-store"})


@app.post("/keymail")
def keymail(request: Request, email: str = Form("")):
    """Mail a lost pass link again. The answer never says whether the address is a buyer's."""
    e = email.strip().lower()[:120]
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}", e):
        return JSONResponse({"ok": False}, status_code=400)
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "?")
    if not _keymail_ok("ip:" + ip, 6, 3600) or not _keymail_ok("all", 60, 3600):
        return JSONResponse({"ok": False}, status_code=429)
    if _keymail_ok("to:" + e, 3, 86400):
        threading.Thread(target=_resend_keys, args=(e,), daemon=True).start()
    return {"ok": True}


@app.get("/credits")
def credits_view(request: Request):
    """Balance of a credit-pack key, for the converter page."""
    k = (request.query_params.get("k") or "").strip()[:64]
    if not k or key_credits(k) is None:
        raise HTTPException(404, "not a credit key")
    return JSONResponse({"left": credits_left(k)})


@app.get("/go/{offer}")
def go_checkout(offer: str, request: Request):
    # ponytail: every checkout link goes through here, so a click is counted before polar takes over
    url = {"onebook": ONETIME_URL, "short": SHORT_URL, "layer": LAYER_URL, "pack": PACK_URL, "shelf": SHELF_URL, "batch": BATCH_URL,
           "library": LIBRARY_URL if OPENROUTER_KEY else "",
           "holiday": holiday_state().get("url", "") if holiday_state()["on"] else "",
           "translate": translate.TRANSLATE_URL, "booktranslate": book_translate.BOOK_URL,
           "booktranslateshort": book_translate.SHORT_URL}.get(offer)  # no model key = no AI reading to sell
    if not url and offer == "holiday":
        return RedirectResponse("/shelf", status_code=302)  # ponytail: sold out or over, an old link still lands
    if not url:
        raise HTTPException(404, "no such offer")
    if not is_bot(ua_of(request)):
        event("checkout_click", request, offer=offer, why=(request.query_params.get("why") or "")[:20])
    return RedirectResponse(url, status_code=302)


STEPS = [("view", "Visited (js)"), ("pick", "Picked a file"), ("submit", "Pressed convert"),
         ("converted", "Got an EPUB"), ("wall", "Hit a paywall"), ("pitch", "Saw the offer"),
         ("click", "Clicked checkout"), ("paid", "Paid"), ("paid_convert", "Paid book converted")]
FOUND_VIA = ("reddit", "google", "ai", "youtube", "friend", "other")
WALLS = ("too many pages", "too big", "ocr-wall")
# a wall is a branch off "pressed convert", not a step after "got an epub"
PARENT = {"pick": "view", "submit": "pick", "converted": "submit", "wall": "submit", "pitch": "wall",
          "click": "pitch", "paid": "click", "paid_convert": "paid"}


def funnel_data(lines, days: int = 7, week: str = "") -> dict:
    """People per funnel step, by first-touch source. Joined on the page's random id `v`.

    ponytail (11-16): week=YYYY-MM-DD (a Monday, IST) gives that one week, for week-vs-week funnels."""
    since = datetime.now(timezone.utc).timestamp() - days * 86400
    until = float("inf")
    if week:
        start = datetime.fromisoformat(week + "T00:00:00+05:30")
        since, until = start.timestamp(), (start + timedelta(days=7)).timestamp()
    src: dict[str, str] = {}
    steps: dict[str, set] = {}
    paid_cids, returns = set(), {}
    errs: Counter = Counter()
    server = Counter()
    asked, answers, found_paid = set(), {}, set()  # 12-24: "how did you find us?", the reader's last answer
    for line in lines:
        try:
            r = json.loads(line)
            t = datetime.fromisoformat(r["t"]).timestamp()
        except (ValueError, KeyError, TypeError):
            continue
        if t < since or t >= until:
            continue
        v, ev, err = r.get("v") or "", r.get("ev"), r.get("err") or ""
        human = not is_bot(r.get("ua") or "")
        if ev == "paid":
            paid_cids.add(r.get("checkout_id"))
            server["paid"] += 1
            continue
        if ev == "checkout_click" and human:
            server["click"] += 1
        if ev == "paid_convert":
            server["paid_convert"] += 1
        if r.get("visit") and human and not r.get("checkout_id"):
            server["visit"] += 1
        if "ok" in r and not ev and human:
            if r.get("ok"):
                server["converted"] += 1
            else:
                errs[err.split(":")[0] or "?"] += 1
                if err in WALLS:
                    server["wall"] += 1
        if not v:
            continue
        if ev == "found_show" and human:
            asked.add(v)
        if ev == "found_via" and human and r.get("why") in FOUND_VIA:
            answers[v] = r["why"]
            src.setdefault(v, (r.get("src") or "direct")[:40])
            if r.get("status") == "paid":
                found_paid.add(v)
        if ev == "view":
            src.setdefault(v, (r.get("src") or "direct")[:40])
        step = {"view": "view", "pick": "pick", "submit": "submit", "pitch": "pitch",
                "checkout_click": "click", "paid_convert": "paid_convert"}.get(ev)
        if not ev and "ok" in r:
            step = "converted" if r.get("ok") else ("wall" if err in WALLS else None)
        if ev == "return" and r.get("cid"):
            returns[v] = r["cid"]
        if step:
            steps.setdefault(step, set()).add(v)
    steps["paid"] = {v for v, c in returns.items() if c in paid_cids} | steps.get("paid_convert", set())
    buyers = steps["paid"] | found_paid
    found: dict[str, dict] = {}
    for v, a in answers.items():
        f = found.setdefault(a, {"people": 0, "paid": 0, "by_src": {}})
        f["people"] += 1
        f["paid"] += v in buyers
        f["by_src"][src[v]] = f["by_src"].get(src[v], 0) + 1
    sources = Counter(src.values())
    rows = []
    for name in ["all"] + [k for k, _ in sources.most_common(12)]:
        who = set(src) if name == "all" else {v for v, sv in src.items() if sv == name}
        rows.append({"source": name, **{k: len(steps.get(k, set()) & who) for k, _ in STEPS}})
    return {"days": days, "week": week or None, "rows": rows, "errors": dict(errs.most_common(12)),
            "found_asked": len(asked), "found": found,
            "server": {k: server[k] for k in ("visit", "converted", "wall", "click", "paid", "paid_convert")}}


@app.get("/funnel")
def funnel(request: Request):
    if not FUNNEL_KEY or request.query_params.get("k") != FUNNEL_KEY:
        raise HTTPException(404, "Not Found")
    try:
        days = max(1, min(90, int(request.query_params.get("days") or 7)))
    except ValueError:
        days = 7
    week = request.query_params.get("week") or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", week):
        week = ""
    lines = []
    for f in (LOG.with_suffix(".log.1"), LOG):
        try:
            lines += f.read_text().splitlines()
        except OSError:
            pass
    d = funnel_data(lines, days, week)
    if request.query_params.get("format") == "json":
        return d
    head = "".join(f"<th>{html.escape(lbl)}</th>" for _, lbl in STEPS)
    body = ""
    for r in d["rows"]:
        cells = ""
        for k, _ in STEPS:
            n, up = r[k], r.get(PARENT.get(k, ""), 0)
            # ponytail: the % is against the step it came from, so the worst drop is the smallest number
            pct = f" <i>{round(100 * n / up)}%</i>" if up else ""
            cells += f"<td>{n}{pct}</td>"
        body += f"<tr><th>{html.escape(r['source'])}</th>{cells}</tr>"
    srv = "".join(f"<li>{k}: <b>{v}</b></li>" for k, v in d["server"].items())
    errs = "".join(f"<li>{html.escape(k)}: <b>{v}</b></li>" for k, v in d["errors"].items()) or "<li>none</li>"
    fnd = "".join(f"<li>{a}: <b>{f['people']}</b> ({f['paid']} paid) from links: "
                  + html.escape(", ".join(f"{s} {n}" for s, n in sorted(f["by_src"].items(), key=lambda x: -x[1]))) + "</li>"
                  for a, f in sorted(d["found"].items(), key=lambda x: -x[1]["people"])) or "<li>none yet</li>"
    k = html.escape(FUNNEL_KEY)
    nav = " ".join(f'<a href="/funnel?k={k}&days={n}">{n}d</a>' for n in (1, 7, 30, 90))
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>Funnel - pdf2epub</title>
<style>body{{margin:0;background:#faf7f0;color:#1b1916;font-family:system-ui,sans-serif;line-height:1.5}}
.wrap{{max-width:1100px;margin:0 auto;padding:32px 16px}}h1{{font-size:22px;margin:0 0 6px}}
p,li{{color:#5b564d;font-size:14px}}.scroll{{overflow-x:auto}}table{{border-collapse:collapse;font-size:13px;margin:16px 0}}
th,td{{border:1px solid #e4ded2;padding:6px 9px;text-align:right;white-space:nowrap}}
thead th{{background:#f4f0e7;text-align:center}}tbody th{{text-align:left}}
td i{{color:#a3301f;font-style:normal;font-size:11px}}a{{color:#553bc4;margin-right:6px}}</style></head>
<body><div class="wrap"><h1>Funnel, last {d['days']} days</h1><p>{nav}</p>
<p>People, not hits: each column counts distinct browsers (the page's random id). The red % is the share
that made it from the step before. The smallest red number is where you lose people.</p>
<div class="scroll"><table><thead><tr><th>Source</th>{head}</tr></thead><tbody>{body}</tbody></table></div>
<p><b>Server-side counts</b> (humans by user agent, works without js):</p><ul>{srv}</ul>
<p><b>How did you find us?</b> (asked {d['found_asked']} people):</p><ul>{fnd}</ul>
<p><b>Failures by reason</b>:</p><ul>{errs}</ul>
<p><a href="/funnel?k={k}&days={d['days']}&format=json">json</a></p></div></body></html>""")


@app.get("/stats")
def stats(response: Response):
    # ponytail: totals from log file, no DB/dashboard lib. noindex: GSC listed /stats as a crawled page (11-10)
    response.headers["X-Robots-Tag"] = "noindex"
    ok = fail = pages = visits = ocr = scan_fail = emails = 0
    emailset = set()
    leads = cap_rejects = checkouts = 0
    pickers: set[str] = set()
    clickers: set[str] = set()
    refs: dict[str, int] = {}
    ok_by_ref: dict[str, int] = {}
    uas: dict[str, int] = {}
    visits_bot = visits_human = visits_unknown = 0
    conv_bot = conv_human = 0
    fail_by_err: dict[str, int] = {}
    recent_fails: list[dict] = []
    starts = 0
    weekly: dict[str, dict[str, int]] = {}  # ponytail (11-16): user wanted week-vs-week, not all-time totals

    def wk(r) -> dict[str, int]:
        # Monday-start week in IST (the user's clock); bad or missing t lands in "?"
        try:
            d = (datetime.fromisoformat(r.get("t", "")) + timedelta(hours=5, minutes=30)).date()
            k = (d - timedelta(days=d.weekday())).isoformat()
        except (ValueError, TypeError):
            k = "?"
        return weekly.setdefault(k, {"visits_human": 0, "conversions_human": 0, "cap_rejects": 0,
                                     "checkouts": 0, "leads": 0})
    by_cc: dict[str, dict[str, int]] = {}  # ponytail (11-25): country of paywall hits, pitches, buy clicks, nobuy taps

    def cc_add(kind: str, r) -> None:
        if r.get("cc"):
            d = by_cc.setdefault(kind, {})
            d[r["cc"]] = d.get(r["cc"], 0) + 1
    suspect = {}  # books whose structure looks broken (_suspect), by reason
    wants = {"want_view": 0, "translate_click": 0, "desktop_click": 0, "audio_click": 0, "want_email": 0, "djvu_pick": 0, "kindle_click": 0, "bilingual_click": 0, "articles_click": 0, "koreader_click": 0, "telegram_click": 0, "phoneapp_click": 0}
    try:
        for line in LOG.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("ev"):
                starts += r["ev"] == "start"
                # ponytail: bot bursts click every offer in one ms, some with a fresh v each; a reader picked a file first
                if r.get("v") and not is_bot(r.get("ua") or ""):
                    if r["ev"] in ("pick", "submit"):
                        pickers.add(r["v"])
                    elif r["ev"] == "checkout_click":
                        clickers.add(r["v"])
                if r["ev"] in ("view", "pitch", "checkout_click", "nobuy") and not is_bot(r.get("ua") or ""):
                    cc_add(r["ev"] + (":" + r["why"] if r["ev"] == "nobuy" and r.get("why") else ""), r)
                if r["ev"] == "suspect" and not is_bot(r.get("ua") or ""):
                    suspect[r.get("why") or "?"] = suspect.get(r.get("why") or "?", 0) + 1
                if r["ev"] in wants and not is_bot(r.get("ua") or ""):
                    wants[r["ev"]] += 1  # ponytail: starts minus outcomes = workers killed mid-book
                continue  # ponytail: funnel steps live in /funnel, they are not visits or conversions
            ua = r.get("ua") or ""
            if r.get("visit"):
                visits += 1
                checkouts += 1 if r.get("checkout_id") else 0  # ponytail: polar lands on /thanks with the id
                key = r.get("ref") or "direct"
                refs[key] = refs.get(key, 0) + 1
                if not ua:
                    visits_unknown += 1  # ponytail: older log lines have no ua, do not call them bots
                elif is_bot(ua):
                    visits_bot += 1
                else:
                    visits_human += 1
                    wk(r)["visits_human"] += 1
                if r.get("checkout_id"):
                    wk(r)["checkouts"] += 1
                short = ua.split(")")[-1].strip()[:48] if ua else "(no user agent)"
                uas[short] = uas.get(short, 0) + 1
                continue
            ok += bool(r.get("ok"))
            fail += not r.get("ok")
            pages += int(r.get("pages", 0))
            c = r.get("err", "")
            ocr += bool(r.get("ok")) and c == "ocr"
            scan_fail += (not r.get("ok")) and c.startswith("scan")
            if r.get("email"):  # ponytail: one person can leave the same email on several lines
                emailset.add(r["email"].strip().lower())
            if not r.get("ok") and ua and not is_bot(ua) and not c.startswith("lead"):
                kind = c.split(":")[0] if c.startswith("crash") else (c or "?")
                fail_by_err[kind] = fail_by_err.get(kind, 0) + 1
                recent_fails.append({"t": r.get("t", "")[:16], "err": c, "pages": r.get("pages", 0),
                                     "kb": r.get("in", 0), "src": (r.get("ref") or "direct").split("|")[0] or "direct"})
            leads += 1 if c.startswith("lead") else 0
            cap_rejects += 1 if c in ("too many pages", "too big") else 0
            if c.startswith("lead"):
                wk(r)["leads"] += 1
            if c in ("too many pages", "too big", "ocr-wall") and not is_bot(ua):
                cc_add("cap", r)
            if c in ("too many pages", "too big") and not is_bot(ua):
                wk(r)["cap_rejects"] += 1
            if r.get("ok"):  # ponytail: per-launch-post measurement, ref tag before the pipe
                key = (r.get("ref") or "direct").split("|")[0] or "direct"
                ok_by_ref[key] = ok_by_ref.get(key, 0) + 1
                if is_bot(ua):
                    conv_bot += 1
                else:
                    conv_human += 1
                    wk(r)["conversions_human"] += 1
    except OSError:
        pass
    top = dict(sorted(refs.items(), key=lambda kv: -kv[1])[:10])
    top_ok = dict(sorted(ok_by_ref.items(), key=lambda kv: -kv[1])[:10])
    return {"visits": visits, "refs": top, "conversions_ok": ok, "ocr_ok": ocr,
            "failed": fail, "scan_fail": scan_fail, "pages": pages, "ok_by_ref": top_ok,
            "emails_captured": len(emailset), "leads": leads, "cap_rejects": cap_rejects,
            "checkouts": checkouts,  # ponytail: /thanks landings incl. our tests and refreshes, not sales
            "clicks_real": len(clickers & pickers), "paid_orders": paid_orders(),
            "visits_human": visits_human, "visits_bot": visits_bot,
            "visits_unknown": visits_unknown,
            "conversions_human": conv_human, "conversions_bot": conv_bot,
            "starts": starts, "wants": wants,
            "by_cc": {k: dict(sorted(d.items(), key=lambda kv: -kv[1])[:12]) for k, d in sorted(by_cc.items())}, "suspect": suspect, "fail_by_err": dict(sorted(fail_by_err.items(), key=lambda kv: -kv[1])),
            "recent_fails": recent_fails[-15:],
            "user_agents": dict(sorted(uas.items(), key=lambda kv: -kv[1])[:8]),
            "weekly": dict(sorted(kv for kv in weekly.items() if kv[0] != "?")[-12:])}

_HY = threading.local()  # hyphens dropped at a line break in this conversion: Counter of "bargain-priced"


def _hy_note(left: str, right: str):
    """Remember a word glued over a line-end hyphen, so _rehyphen can put the hyphen back."""
    a, b = re.search(r"[^\W\d_]+$", left), re.match(r"[^\W\d_]+", right)
    if a and b:
        if not hasattr(_HY, "seen"):
            _HY.seen = Counter()
        _HY.seen[a.group() + "-" + b.group()] += 1
        # "fly-as-" / "species": the line ends inside a hyphenated chain, so this hyphen is the chain's
        if re.search(r"[^\W\d_]-[^\W\d_]+$", left):
            if not hasattr(_HY, "chain"):
                _HY.chain = set()
            _HY.chain.add(a.group() + "-" + b.group())


def _hy_glue(text: str) -> str:
    """ "horse- shoe" -> "horseshoe" (a line-end hyphen in OCR text), noting each glued word."""
    def one(m):
        _hy_note(m.group(1), m.group(2))
        return m.group(1) + m.group(2)
    # (Snail 12-18) "Wehr- und Rassenpolitik", "pro- and anti-British": the hyphen stands for a word, the gap stays
    return re.sub(r"([^\W\d_]*[a-z])- (?=[a-z])(?!(?:und|oder|bzw|and|or|to|nor)\b)([^\W\d_]+)", one, text)


def _rehyphen(chapters):
    """Put back the hyphen of a compound split at a line end ("bargain-" / "priced").

    ponytail (anotherlevl 12-15, r/ebooks): every line-end hyphen was dropped, so "bargain-priced" and
    "single-minded" came out "bargainpriced", "singleminded". The print looks the same for both kinds,
    and no word list decides it; this book's own text does: the word as it is written elsewhere in the
    book wins (hyphenated or joined). Seen nowhere else: kept hyphenated only when the book writes one
    of its halves in other compounds ("bargain-basement", "open-minded"); "dis-count" stays joined. A looser
    rule (both halves are words) gave "notice-able", "under-stood" across the corpus (12-15)."""
    seen = getattr(_HY, "seen", None)
    chain = getattr(_HY, "chain", set())
    _HY.seen, _HY.chain = Counter(), set()
    if not seen or not chapters:
        return chapters
    if chain:
        # ponytail (Snail 12-17, Black Death): one "south-east-" / "ern" turned every "-eastern" in the book
        # into "-east-ern" (230), "-infected" into "-in-fected". A piece the book also writes joined
        # ("eastern", "infected") is a word cut at the line end, not a link of the chain
        flat = "\n".join(t for ch in chapters for _, t in ch if isinstance(t, str))
        whole = Counter(w.lower() for w in re.findall(r"[^\W\d_]+", flat))
        links = Counter(m.group(1).lower() for m in re.finditer(r"(?=(?<![^\W\d_])([^\W\d_]+-[^\W\d_]+)(?![^\W\d_]))", flat))
        cut = Counter()
        for h, n in seen.items():
            cut[h.replace("-", "").lower()] += n
        chain = {h for h in chain
                 if whole[h.replace("-", "").lower()] - cut[h.replace("-", "").lower()] <= links[h.lower()]}
    if chain:
        # (Jon 12-15, Always More Than One) "fly-asspecies", "still-inmovement", "ten-yearold": a chain of
        # compounds broken at a line end keeps the hyphen there too
        cfix = {h.replace("-", ""): h for h in chain}
        crx = re.compile(r"(?<=[^\W\d_]-)(" + "|".join(map(re.escape, sorted(cfix, key=len, reverse=True))) + r")(?![\w])")
        chapters = [[(k, crx.sub(lambda m: cfix[m.group(1)], t) if isinstance(t, str) else t) for k, t in ch]
                    for ch in chapters]
    text = "\n".join(t for ch in chapters for _, t in ch if isinstance(t, str))
    words = Counter(w.lower() for w in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", text))
    # halves this book already uses in compounds written inside a line: "high-" (high-tech), "-based"
    # (web-based); "-able", "under-" never are, so "notice-able", "under-stood" stay joined
    seen_lower = {h.lower() for h in seen}
    heads, tails = Counter(), Counter()
    for w, n in words.items():
        if "-" in w and w not in seen_lower:
            heads[w.split("-")[0]] += n
            tails[w.split("-")[-1]] += n
    fix = {}
    for hy, n in seen.items():
        a, b = hy.split("-")
        joined, key = a + b, hy.lower()
        hyph, plain = words[key], max(0, words[joined.lower()] - n)
        # 4+ / 5+ letters: "black-ness", "window-less", "one-self", "non-sense", "think-ing" came out in the
        # corpus with any length; real compounds ("drug-dealer", "well-known") keep their hyphen
        if hyph > plain or hyph == plain == 0 and len(a) >= 4 and len(b) >= 5 \
                and (heads[a.lower()] or tails[b.lower()]):
            fix[joined] = hy
    if not fix:
        return chapters
    rx = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, sorted(fix, key=len, reverse=True))) + r")(?![\w-])")
    return [[(k, rx.sub(lambda m: fix[m.group(1)], t) if isinstance(t, str) else t) for k, t in ch] for ch in chapters]


def _join(lines):
    """Join the wrapped lines of one paragraph; drop the hyphen at a line break."""
    if len(lines) == 1 and VERSE_BREAK in lines[0]:
        return VERSE_BREAK.join(" ".join(x.split()) for x in lines[0].split(VERSE_BREAK))
    out = ""
    for ln in lines:
        if not out:
            out = ln
        elif out.endswith("​"):  # publishers break long URLs at a zero-width space
            out = out[:-1] + ln
        elif out.endswith(("-", "\xad", "\u2010")):
            # ponytail (Moby-Dick, Planet eBook 12-14): InDesign prints its line-end hyphen as a soft
            # hyphen (U+00AD), and 2,834 words came out split ("up per", "substi tute"); a browser's
            # "Save as PDF" with auto hyphens uses U+2010 (The Secret Garden: 315, "bro‐ ken")
            if out.endswith("-"):
                _hy_note(out[:-1], ln)
            out = out[:-1] + ln
        else:
            out += " " + ln
    out = re.sub(r"\s+", " ", out.replace("​", "")).strip()
    # a soft hyphen still at the end is a word cut by the page: a plain one, so the page-end join glues it
    return out[:-1] + "-" if out.endswith(("\xad", "\u2010")) else out


SUP = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")

LIGS = ("ffi", "ffl", "ff", "fi", "fl")
LIG_SAFE = set("'’‘-‐‑–—./&@_:")  # legit inside a word ("don't", "and/or", "e.g.")


def _lig_keys():
    # "<2 before>|lig|<2 after>" windows from dictionary words with fi/ff/fl; ^ $ mark word edges.
    # 2 letters of context, not the whole word, so "offered" matches via "offer".
    keys = set()
    try:
        words = (Path(__file__).parent / "ligwords.txt").read_text().split()
    except OSError:
        return keys
    for w in words:
        for lig in LIGS:
            for m in re.finditer(f"(?={lig})", w):
                i, j = m.start(), m.start() + len(lig)
                keys.add(("^" if i < 2 else "") + w[max(0, i - 2):i] + "|" + lig + "|"
                         + w[j:j + 2] + ("$" if j + 2 > len(w) else ""))
    return keys


LIG_KEYS = _lig_keys()
try:
    LIG_WORDS = set((Path(__file__).parent / "ligwords.txt").read_text().split())
except OSError:
    LIG_WORDS = set()


def _lig_map(doc):
    """{font: {bad_char: ligature}} for fonts whose ToUnicode map sends ligature glyphs to junk.

    ponytail: the first paying buyer's book read "fi" as "Dž" and "ff" as "!" ("stu!.",
    "Džnger"). The glyph is right, so the PDF looks fine; only its text layer is wrong. Each
    suspect char in each font votes: a ligature wins when the letters around it spell dictionary
    words. A real "Wow!" never spells one, so it stays.
    """
    votes, seen = {}, Counter()
    for page in doc:
        for b in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
            for line in b.get("lines", []):
                # context comes from the whole line: Kindle exports put the ligature glyph in a
                # span of its own ("di" | "ǃerent"), so per span every hit looks like a word start.
                t = "".join(sp["text"] for sp in line["spans"])
                fonts = [sp["font"] for sp in line["spans"] for _ in sp["text"]]
                for k, ch in enumerate(t):
                    if ch.isspace() or ch in LIG_SAFE or (ch.isascii() and ch.isalnum()):
                        continue
                    if ch.isalpha() and not 0x180 <= ord(ch) <= 0x24F and ord(ch) < 0xE000:
                        continue  # real accented letters stay; Latin Extended-B (Dž, ǃ, Ǐ) and private use are suspects
                    l = re.search(r"[A-Za-z]{0,2}$", t[:k]).group().lower()
                    r = re.match(r"[A-Za-z]{0,2}", t[k + 1:]).group().lower()
                    if not l and not r:
                        continue
                    if not (l and r) and not ch.isalpha():
                        continue  # punctuation votes mid-word only: "(th" spells "fifth", "o!ce" can't be a real "!"
                    f = fonts[k]
                    seen[f, ch] += 1
                    for lig in LIGS:
                        key = (("^" if len(l) < 2 else "") + l + "|" + lig + "|" + r
                               + ("$" if len(r) < 2 else ""))
                        if key in LIG_KEYS:
                            votes.setdefault((f, ch), Counter())[lig] += 1
    out = {}
    for (f, ch), c in votes.items():
        lig, n = c.most_common(1)[0]
        if n >= 3 and n >= seen[f, ch] * 0.6:
            out.setdefault(f, {})[ch] = lig
    # a stray letter with too few hits in its own font ("scotthunteroǏcial" in bold) borrows
    # the ligature that letter means in a sibling font of the same family (Bookerly-Regular)
    for f, ch in seen:
        if ch.isalpha() and ch not in out.get(f, {}):
            fam = f.split("-")[0]
            sib = Counter(m[ch] for g, m in out.items() if g.split("-")[0] == fam and ch in m)
            if sib:
                out.setdefault(f, {})[ch] = sib.most_common(1)[0][0]
    return out


def _lig_ok(t, k, lig):
    # a stray letter (Dž, private use) is always the ligature. Punctuation like "!" can be both
    # the broken ff and a real "Wow!" in the same font, so swap it only between letters or where
    # the letters around it spell a word ("stu!." -> "stuff.").
    ch = t[k]
    if ch.isalpha():
        return True
    l = re.search(r"[A-Za-z]{0,2}$", t[:k]).group().lower()
    r = re.match(r"[A-Za-z]{0,2}", t[k + 1:]).group().lower()
    if l and r:
        return True
    if not r:  # word end: "stu!" -> "stuff" is a word, "Wow!" -> "wowff" is not
        return re.search(r"[A-Za-z]*$", t[:k]).group().lower() + lig in LIG_WORDS
    return (("^" if len(l) < 2 else "") + l + "|" + lig + "|" + r + ("$" if len(r) < 2 else "")) in LIG_KEYS


PRESENTATION_LIGS = str.maketrans({"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"})


# ponytail (Jon 11-26, The Political Clinic, Warnock Pro): Adobe Pro fonts set capitals' punctuation and
# figures from private-use codes, the glyph raised to cap height; the text layer keeps the code, so the
# EPUB showed boxes: "UNFREE", "EVERYWHERENOW", "2. BEYOND REPAIR". Checked against the embedded
# font: same width and outline as the plain glyph. Only codes seen in a real book are mapped.
ADOBE_CASE = str.maketrans({0xF6AE: "(", 0xF6AF: ")", 0xF6BA: "-", 0xF6BC: "\u2014", 0xF650: "#",
                            0xF6DC: "1", 0xF63A: "2", 0xF63B: "3", 0xF63C: "4", 0xF63D: "5", 0xF63E: "6"})
ADOBE_PRO = re.compile(r"Pro-|Pro$|Pro[A-Z]")  # WarnockPro-Regular, MinionPro-It, ArnoPro

# ponytail (bench31 11-28: NIST SP 800-63B, a Supreme Court opinion): Word lists set their bullets in
# Symbol or Wingdings, and the text layer keeps the font's private-use code, so Kindle showed a box
# before every list item (102 in NIST). Only these fonts, only the bullet shapes seen in real files.
SYMBOL_BULLETS = str.maketrans({0xF0B7: "\u2022", 0xF06C: "\u25cf", 0xF06E: "\u25aa", 0xF071: "\u25aa",
                                0xF075: "\u25c6", 0xF076: "\u25c6", 0xF077: "\u25c6", 0xF0A7: "\u25aa",
                                0xF0D8: "\u27a2", 0xF0FC: "\u2713", 0xF0E0: "\u2192"})
SYMBOL_FONT = re.compile(r"Symbol|Wingdings", re.I)


def _fix_line(line, ligmap):
    sps = [sp for sp in line["spans"] if sp["text"].strip()]
    if len(sps) > 1 and sps[0]["text"].strip() == "\u2211" and re.search(r"MT-?Symbol|SymbolMT", sps[0].get("font", "")):
        sps[0]["text"] = "\u2022 "  # (Ali 12-18) the bullet of MT-Symbol reads as a sum sign, 537 times a book
    for sp in sps:
        if re.search(r"Dingbat|Wingding|Bullet", sp.get("font", "")) and len(sp["text"].strip()) == 1 \
                and sp["text"].strip() in ("l", "n", "u"):  # ZapfDingbats' dot, square, diamond (others are art)
            # (Ali 12-18) a 23pt "Rich's-Bullets" ornament after a heading read "WHAT TO DO l"; one beside
            # text is that text's bullet
            sp["text"] = "" if len(sps) == 1 and sp.get("size", 0) >= 16 else "\u2022 "
    # real ligature chars (U+FB01 "ﬁ") break search and fonts without the glyph: plain letters
    for sp in line["spans"]:
        sp["text"] = sp["text"].translate(PRESENTATION_LIGS)
        if ADOBE_PRO.search(sp["font"]):  # (an icon font uses the same codes for pictures)
            sp["text"] = sp["text"].translate(ADOBE_CASE)
        elif SYMBOL_FONT.search(sp["font"]):
            sp["text"] = sp["text"].translate(SYMBOL_BULLETS)
    if not ligmap or not any(sp["font"] in ligmap for sp in line["spans"]):
        return
    t = "".join(sp["text"] for sp in line["spans"])
    k = 0
    for sp in line["spans"]:
        m, old = ligmap.get(sp["font"]), sp["text"]
        if m:
            sp["text"] = "".join(m[ch] if ch in m and _lig_ok(t, k + j, m[ch]) else ch
                                 for j, ch in enumerate(old))
        k += len(old)


SPACED_LINE = re.compile(r"(?:\b\w ){4,}\w\b")


def _unspace(page, line):
    """Letter-spaced type ("T h e  C h a i n", Paramattha captions 11-21) comes out with a space between
    every letter. Re-read the line's characters: a space under 0.2 em wide is tracking, a real word
    space is wider (0.21-0.3 em), so dropping the narrow ones gives the words back."""
    t = "".join(sp["text"] for sp in line["spans"])
    if not SPACED_LINE.search(t) or len(re.findall(r"\b\w\b", t)) < 0.4 * len(t.split()):
        return
    out = []
    for b in page.get_text("rawdict", clip=pymupdf.Rect(line["bbox"]) + (-1, -1, 1, 1))["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                for c in sp["chars"]:
                    if c["c"] == " " and c["bbox"][2] - c["bbox"][0] < 0.2 * sp["size"]:
                        continue
                    out.append(c["c"])
            out.append(" ")
    fixed = re.sub(r"\s+", " ", "".join(out)).strip()
    if fixed and len(fixed) < len(t.strip()):
        line["spans"][0]["text"] = fixed
        for sp in line["spans"][1:]:
            sp["text"] = ""


HY_SPACE = re.compile(r"[-\u2010] (?=[^\W\d_])")


def _hyphen_zero_space(page, line, cache: dict):
    """ "getting- out- of- chairs" -> "getting-out-of-chairs" when the space after the hyphen takes no room.

    ponytail (Jon 12-15, Always More Than One, Duke): the PDF puts a space glyph after every compound
    hyphen that starts where the next letter starts (zero advance): the page prints "fly-as-species", the
    text layer says "fly- as- species", and the EPUB showed the spaces, and glued "fly- asspecies" where
    the compound broke at a line end (32 words). A real word space moves the next letter on; this one
    is overlapped by it, so it goes. Characters are re-read only for lines that have "- " before a letter."""
    if not any(HY_SPACE.search(sp["text"]) for sp in line["spans"]):
        return
    if "lines" not in cache:
        cache["lines"] = {}
        for b in page.get_text("rawdict")["blocks"]:
            for ln in b.get("lines", []):
                cache["lines"][tuple(round(v, 1) for v in ln["bbox"])] = ln
    raw = cache["lines"].get(tuple(round(v, 1) for v in line["bbox"]))
    if not raw or len(raw["spans"]) != len(line["spans"]):
        return
    chars = [c for sp in raw["spans"] for c in sp["chars"]]
    drop = set()
    for k in range(1, len(chars) - 1):
        c, prev, nxt = chars[k], chars[k - 1], chars[k + 1]
        w = c["bbox"][2] - c["bbox"][0]
        if c["c"] == " " and prev["c"] in "-\u2010" and nxt["c"].isalpha() and w > 0 \
                and nxt["bbox"][0] < c["bbox"][0] + 0.3 * w:
            drop.add(id(c))
    if not drop:
        return
    for sp, rsp in zip(line["spans"], raw["spans"]):
        t = "".join(c["c"] for c in rsp["chars"] if id(c) not in drop)
        if t.replace(" ", "") == sp["text"].replace(" ", ""):  # the same span: only the spaces differ
            sp["text"] = t


def _span_text(s):
    # ponytail: flattening spans loses the superscript flag, so a footnote marker reads as a
    # normal digit glued to the sentence ("argument.12"). unicode keeps it visibly raised.
    t = s["text"]
    # in a math font a raised or lowered digit is an index (b44, P3,1), not a note marker
    if s["flags"] & 1 and t.strip().isdigit() and len(t.strip()) <= 3 and not MATH_FONT.search(s.get("font", "")):
        return t.translate(SUP)
    return t


# Math in papers. ponytail (11-19 lead, two papers "did not convert well"): a display equation
# is a 2D layout (fractions, sums, sub- and superscripts) that text can't hold, and old journal
# PDFs draw their symbols with private "Pi" fonts whose letters mean other glyphs.
MATH_FONT = re.compile(r"Math|Pi\b|Pi-|Sym|CMMI|CMSY|CMEX|MSAM|MSBM|MTMI|MTSY|MTEX|Euclid|rsfs", re.I)
# 1990s Elsevier (Acrobat Distiller) Pi fonts: Times letters stand for the math glyphs.
# Read off a 1999 Wear paper: "zs0" is z=0, "Ž i, j ." is (i, j), "´" is epsilon.
PI_MAPS = {
    "SizedSym": str.maketrans({"Ž": "(", ".": ")", "ž": "(", "/": ")", "Ý": "Σ", "Ł": "Π", "H": "∫"}),
    "ScienceTypeCustomPi-No5T": str.maketrans({"y": "−", "s": "=", "w": "[", "x": "]", "q": "+",
                                               "r": "/", "g": "∈", "f": "∉", "F": "≤", "G": "≥"}),
    "ScienceTypeCustomPi-No4T": str.maketrans({")": "*", "f": "∉"}),
    "ScienceTypeCustomPi-No3T": str.maketrans({"=": "×", "<": "|", "X": "′", "-": "<", ")": ">",
                                               "/": "≠", ";": "≈", "'": "≡"}),
    "ScienceTypeCustomPi-No2T": str.maketrans({"§": "←"}),
    "MathematicalPi-One": str.maketrans({"´": "ε", "a": "α", "b": "β", "d": "δ", "m": "μ", "n": "ν",
                                         "p": "π", "s": "σ", "t": "τ", ";": "∀"}),
    "ElsevierSpecialPi": str.maketrans({"Õ": "v"}),
    "Universal-NewswithCommPi": str.maketrans({"q": "©", "B": "∅"}),
}
# LaTeX papers built with a wrong input encoding: UTF-8 quote bytes read as another code page
MOJIBAKE = (("âĂŹ", "’"), ("âĂĲ", "“"), ("âĂİ", "”"), ("âĂŞ", "–"), ("âĂŤ", "—"), ("âĂŸ", "‘"))


def _math_char(ch: str) -> str:
    # ponytail: STIX/Cambria math italics live at U+1D4xx; some PDF text layers drop the top bit,
    # so "x" came out as Korean "푥" (U+D465). Put the bit back and take the plain letter.
    o = ord(ch)
    if 0xD400 <= o <= 0xD7FF:
        return unicodedata.normalize("NFKC", chr(o + 0x10000))
    return unicodedata.normalize("NFKC", ch) if 0x1D400 <= o <= 0x1D7FF else ch


def _fix_math_span(sp):
    f = sp["font"]
    pi = next((m for k, m in PI_MAPS.items() if f.split("+")[-1].startswith(k)), None)
    if pi:
        sp["text"] = sp["text"].translate(pi)
    elif MATH_FONT.search(f):
        sp["text"] = "".join(_math_char(c) for c in sp["text"])
    if "âĂ" in sp["text"]:
        for a, b in MOJIBAKE:
            sp["text"] = sp["text"].replace(a, b)


def _merge_bands(b):
    """Lines of one visual line, rebuilt in x order, for blocks that hold math.

    ponytail: a Distiller paper put each big parenthesis and each subscript on a PDF line of its
    own, so "(i, j)" came out as "Ž / . / i, j" with the brackets a line above the words.
    """
    lines = b.get("lines", [])
    if len(lines) < 2 or not any(MATH_FONT.search(s["font"]) for ln in lines for s in ln["spans"]):
        return
    bands = []
    for ln in sorted(lines, key=lambda l: l["bbox"][1]):
        x0, y0, x1, y1 = ln["bbox"]
        h, cy = max(y1 - y0, 0.1), (y0 + y1) / 2
        for bd in bands:
            by0, by1 = bd["bbox"][1], bd["bbox"][3]
            bh = max(by1 - by0, 0.1)
            if by0 <= cy <= by1 and max(h, bh) / min(h, bh) <= 2.2:
                bd["parts"].append(ln)
                bd["bbox"] = [min(bd["bbox"][0], x0), min(by0, y0), max(bd["bbox"][2], x1), max(by1, y1)]
                break
        else:
            bands.append({"parts": [ln], "bbox": [x0, y0, x1, y1]})
    out = []
    for bd in bands:
        spans = sorted((s for ln in bd["parts"] for s in ln["spans"]), key=lambda s: s["bbox"][0])
        merged, last_x1 = [], None
        for s in spans:
            if last_x1 is not None and s["bbox"][0] - last_x1 > s["size"] * 0.2 \
                    and merged and not merged[-1]["text"].endswith((" ", "(", "[", "{")) \
                    and not s["text"].startswith((" ", ")", "]", "}", ",", ".", ";", ":")):
                merged.append({**s, "text": " "})
            merged.append(s)
            last_x1 = max(last_x1 or s["bbox"][2], s["bbox"][2])
        out.append({**bd["parts"][0], "spans": merged, "bbox": tuple(bd["bbox"])})
    b["lines"] = out


def _line_size(line):
    # a big bracket or sum sign drawn in a math font is not a heading-sized line
    sizes = [s["size"] for s in line["spans"] if s["text"].strip() and not MATH_FONT.search(s["font"])]
    return max(sizes or [s["size"] for s in line["spans"]])


def _eq_image(page, r, body):
    """(picture, "", width in em): sized in the book to match the text around it."""
    clip = (r + (-2, -2, 2, 2)) & page.rect
    pm = page.get_pixmap(matrix=pymupdf.Matrix(EQ_SCALE, EQ_SCALE), clip=clip)
    return _fig_bytes(pm), "", round(clip.width / max(body, 1), 1)


EQ_NO = re.compile(r"^\(\d{1,3}[a-z]?\)$")
PROSE_WORD = re.compile(r"[A-Za-z]{3,}")
MATH_NAMES = {"sin", "cos", "tan", "exp", "log", "sinh", "cosh", "tanh", "max", "min", "lim", "det", "arg"}
MATH_SYM = set("=≤≥<>∑∫Σ∏√∂∇±×≈+−←∈∉≠≡")
EQ_SCALE = 3


def _equations(raw, page_h):
    """Display equations on a page: [(rect, {block index, ...}), ...].

    A block is an equation when its text is mostly not words and it draws math (a math font or
    an "="); touching blocks join it (LaTeX writes one equation as a dozen small blocks), so do
    a short leftover like a subscript and the "(12)" number at the right margin. A math block
    that sits on a prose line is inline math and stays text.
    """
    info = {}
    for k, b in enumerate(raw):
        if b.get("type") != 0 or b["bbox"][1] < 50 or b["bbox"][3] > page_h - 50:
            continue
        spans = [s for ln in b.get("lines", []) for s in ln["spans"]]
        chars = sum(len(s["text"].replace(" ", "")) for s in spans)
        if not chars:
            continue
        prose = sum(len(w) for s in spans if not MATH_FONT.search(s["font"])
                    for w in PROSE_WORD.findall(s["text"]) if w.lower() not in MATH_NAMES)
        mathy = sum(len(s["text"].strip()) for s in spans if MATH_FONT.search(s["font"]))
        text = "".join(s["text"] for s in spans).strip()
        info[k] = (prose, chars, mathy, text)
    # a prose line with a bracket in a Pi font ("was made in Ref. [3]") is not an equation: it
    # needs a relation or an operator, or nothing but math type
    seeds = {k for k, (prose, chars, mathy, text) in info.items()
             if prose < chars * 0.25 and prose < 12 and not EQ_NO.match(text)
             and (MATH_SYM & set(text) or (mathy >= 2 and prose == 0))}
    prose_rects = [pymupdf.Rect(raw[k]["bbox"]) for k, (prose, *_) in info.items() if k not in seeds and prose >= 12]

    def inline(r):
        return any(min(r.y1, p.y1) - max(r.y0, p.y0) > 0.3 * min(r.height, p.height)
                   and min(r.x1, p.x1) - max(r.x0, p.x0) > -6 for p in prose_rects)

    clusters = []
    for k in sorted(seeds, key=lambda k: raw[k]["bbox"][1]):
        r = pymupdf.Rect(raw[k]["bbox"])
        for c in clusters:
            if (c[0] + (-4, -4, 4, 4)).intersects(r):
                c[0] |= r
                c[1].add(k)
                break
        else:
            clusters.append([r, {k}])
    _merge_touching(clusters)
    out = []
    for r, ks in clusters:
        if inline(r):
            continue
        grew = True
        while grew:  # subscripts, limits and the equation number
            grew = False
            for k, (prose, chars, mathy, text) in info.items():
                if k in ks or k in seeds:
                    continue
                kr = pymupdf.Rect(raw[k]["bbox"])
                small = prose == 0 and chars <= 12
                number = EQ_NO.match(text) and min(kr.y1, r.y1) - max(kr.y0, r.y0) > 0
                if (small and (r + (-4, -4, 4, 4)).intersects(kr)) or number:
                    r |= kr
                    ks.add(k)
                    grew = True
        out.append([r, ks])
    _merge_touching(out)  # a piece grown into one cluster can touch another
    return [(r, ks) for r, ks in out]


def _merge_touching(clusters):
    """Join [rect, keys] clusters that touch, in place: one equation drawn as side-by-side parts."""
    merged = True
    while merged:
        merged = False
        for a in range(len(clusters)):
            for b in range(a + 1, len(clusters)):
                if (clusters[a][0] + (-4, -4, 4, 4)).intersects(clusters[b][0]):
                    clusters[a][0] |= clusters[b][0]
                    clusters[a][1] |= clusters[b][1]
                    del clusters[b]
                    merged = True
                    break
            if merged:
                break


FIG_SCALE = 3  # 3x keeps 4pt map labels readable; this book's 23 figures add ~6MB
CAPTION_RE = re.compile(r"^(map|figure|fig\.?|table|plate|chart|diagram)\b", re.I)


def _body_size(doc):
    """Dominant font size of long lines, estimated once for the whole document."""
    sizes = []
    for page in doc:
        for b in page.get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for line in b.get("lines", []):
                txt = "".join(s["text"] for s in line["spans"]).strip()
                if len(txt) >= 40:
                    sizes.append(max(s["size"] for s in line["spans"]))
    return Counter(sizes).most_common(1)[0][0] if sizes else 0


def _page_rect(page, rect):
    """Map a text/drawing rect to the page's rendered orientation."""
    return rect * page.rotation_matrix if page.rotation else rect


def _art(page, items: bool = False) -> list:
    """Rects of the page's drawings that belong to its content ((rect, segments) with items=True).

    ponytail: a print-ready InDesign PDF (Schizoanalytic Cartographies, Jon 11-23) draws crop marks
    outside the trim and a bleed box round the whole sheet on every page: 47 drawings that made every
    page "one full-page figure", so all 63 diagrams were dropped and their labels leaked as text.
    """
    pr = pymupdf.Rect(0, 0, page.cropbox.width, page.cropbox.height)  # drawings are unrotated
    out = []
    for d in page.get_drawings():
        r = d["rect"]
        if r.x0 < pr.x0 - 2 or r.y0 < pr.y0 - 2 or r.x1 > pr.x1 + 2 or r.y1 > pr.y1 + 2:
            continue
        if r.width * r.height > 0.8 * pr.width * pr.height:
            continue  # a page-size background or frame
        out.append((r, len(d.get("items", ()))) if items else r)
    return out


def _fig_captions(blocks) -> list:
    return [pymupdf.Rect(b["bbox"]) for b in blocks if b.get("type") == 0 and b.get("lines")
            and CAPTION_RE.match("".join(sp["text"] for sp in b["lines"][0]["spans"]).strip())]


def _caption_inside(g, blocks) -> bool:
    """A figure caption sits within the box, above its bottom edge: the box spans two figures."""
    return any(g.y0 + 2 < c.y0 and c.y1 < g.y1 - 8 and g.contains(pymupdf.Point((c.x0 + c.x1) / 2, (c.y0 + c.y1) / 2))
               for c in _fig_captions(blocks) if c.width > c.height)


def _grow_fig(page, g, blocks, body):
    """(rect, labels taken in, has a caption) for a born-digital figure grown to its own small type.

    ponytail: Figure 4.2's labels sit 40-70pt off its box, Figure 3.7's legend sits between the
    diagram and its caption (Schizoanalytic Cartographies, Jon 11-23): the caption was out of reach
    and glued into the prose. Small type near a diagram is part of it; body text never is, nor
    anything past a caption. A caption turned sideways beside it (a landscape table, Figure 8.9) is
    baked into the picture.
    """
    caps = _fig_captions(blocks)
    small = []
    # (Ali 12-20) a list in a tinted box of its own just above an X-ray is the page's text, not the X-ray's labels
    boxes = [a for a in _art(page) if a.width > 20 and a.height > 20 and not a.intersects(g)]
    for b in blocks:
        if b.get("type") != 0 or not b.get("lines"):
            continue
        sz = max(sp["size"] for ln in b["lines"] for sp in ln["spans"])
        r = pymupdf.Rect(b["bbox"])
        if sz < body * 0.95 and not any(c.intersects(r) for c in caps) and r.y1 < page.cropbox.height - 40 \
                and not any(a.contains(r) for a in boxes):
            small.append(r)
    g, k = pymupdf.Rect(g), 0
    grown = True
    while grown:
        grown = False
        for r in small:
            if not g.contains(r) and (g + (-40, -40, 40, 40)).intersects(r) \
                    and not any(c.y0 >= g.y1 - 2 and c.y1 <= r.y0 + 2 for c in caps) \
                    and not any(c.y1 <= g.y0 + 2 and c.y0 >= r.y1 - 2 for c in caps):
                g |= r
                k += 1
                grown = True
    under = any(0 <= c.y0 - g.y1 <= 25 and min(c.x1, g.x1) > max(c.x0, g.x0) for c in caps)
    for b in blocks:
        if b.get("type") != 0 or not b.get("lines") or abs(b["lines"][0].get("dir", (1, 0))[1]) < 0.5:
            continue
        if CAPTION_RE.match("".join(sp["text"] for sp in b["lines"][0]["spans"]).strip()):
            r = pymupdf.Rect(b["bbox"])
            if (g + (-30, 0, 30, 0)).intersects(r):
                g |= r
                under = True
    return g, k, under


def _art_groups(page, blocks, body) -> list:
    """Separate diagrams on one page: drawings and their short labels that touch (12pt slack).

    ponytail: Guattari's pages hold two diagrams with prose between (Jon 11-23); the one-box test
    held the prose, failed, and both were lost. Arrows there are apart and joined only by their
    labels ("abstract machinic Phyla"), so labels join a group; a line of 40+ characters is prose and
    never does. Rules under a heading or a fraction bar have no height and stay out.
    """
    art = _art(page, items=True)
    # (Ali 12-20, Chest X-ray Made Easy) the red running-head strip at the page top joined the tinted box under it
    # ("Causes of hilar lymphadenopathy" and its list) and both went out as one picture of 7pt words. A strip
    # across the page edge is the page's dress, and a tinted box that holds only lines of words is text
    ph, pw = page.rect.height, page.rect.width
    lines = [(pymupdf.Rect(ln["bbox"]), "".join(sp["text"] for sp in ln["spans"]).strip())
             for b in blocks if b.get("type") == 0 for ln in b.get("lines", [])]
    imgs = _image_boxes(page)

    def panel(r):
        words = [x for x, t in lines if r.contains(x.tl + (1, 1)) and r.contains(x.br - (1, 1)) and WORD3.search(t)]
        return len(words) >= 2 and r.width > 2 and r.height > 2 and not any(
            o is not r and r.contains(o) and o.get_area() < 0.5 * r.get_area() for o, _ in art) \
            and not any(r.intersects(i) for i in imgs)
    art = [(r, n) for r, n in art if not (r.height < 20 and r.width > 0.6 * pw and (r.y1 < ph * 0.12 or r.y0 > ph * 0.88))
           and not panel(r)]
    if not art:
        return []
    labels = []
    for b in blocks:
        if b.get("type") != 0:
            continue
        ls = ["".join(s["text"] for s in ln["spans"]).strip() for ln in b.get("lines", [])]
        if ls and all(len(x) < 40 for x in ls) and not CAPTION_RE.match(" ".join(ls)):
            labels.append(pymupdf.Rect(b["bbox"]))
    caps = _fig_captions(blocks)
    groups = []  # [rect, segments, labels]
    for r, n, k in [(r, n, 0) for r, n in art] + [(r, 0, 1) for r in labels]:
        g = [pymupdf.Rect(r), n, k]
        merged = True
        while merged:
            merged = False
            for o in groups:
                near = (g[0] + (-12, -12, 12, 12)).intersects(o[0])
                if not near and g[1] and o[1] and min(g[0].x1, o[0].x1) > max(g[0].x0, o[0].x0):
                    # a diagram and its key stacked 12-25pt apart (Figure 2.4) are one figure,
                    # unless a caption sits between them: then they are two figures
                    gap = pymupdf.Rect(min(g[0].x0, o[0].x0), min(g[0].y1, o[0].y1),
                                       max(g[0].x1, o[0].x1), max(g[0].y0, o[0].y0))
                    near = 0 < gap.height <= 25 and not any(gap.intersects(c) for c in caps)
                if near and _caption_inside(g[0] | o[0], blocks):
                    near = False  # a caption between them: two figures
                if near:
                    g = [g[0] | o[0], g[1] + o[1], g[2] + o[2]]
                    groups.remove(o)
                    merged = True
                    break
        groups.append(g)
    area = page.rect.width * page.rect.height
    out = []
    for g, n, k in groups:
        if not n:
            continue
        g = _drop_title_band(page, g, art, blocks, body)
        if g is None:
            continue
        inside = [r for r, _ in art if g.contains(r)]
        frame = len(inside) <= 2 and any(r.get_area() >= 0.8 * g.get_area() for r in inside)
        g0 = g
        g, k2, under = _grow_fig(page, g, blocks, body)
        if _drop_title_band(page, g, art, blocks, body) is not g:
            g, k2, under = g0, 0, False  # (Ali 12-20) grown over the running head, it reached the title under it
        k += k2
        # ponytail: a shaded box round short lines is a code listing or a sidebar (Pro Git lost
        # 10k words of commands to pictures, corpus 11-24); with a caption under it, it is a figure
        if frame and not under:
            continue
        # two lines and their labels make an axis chart (Figure 8.3); a heading rule is one line
        if not (under and g.height >= 10) and (n < 2 or n + k < 4 or g.height < 30 or g.width < 30
                                                or g.width * g.height / area < 0.02):
            continue
        g1 = _with_labels(g, blocks) & page.mediabox
        g = g1 if _drop_title_band(page, g1, art, blocks, body) is g1 else g & page.mediabox
        if _body_chars_in(g, blocks, body) >= 80:
            continue
        if _caption_inside(g, blocks):
            continue
        for o in [o for o in out if o.intersects(g) and not _caption_inside(o | g, blocks)]:
            out.remove(o)  # grown into one another: one diagram
            g |= o
        out.append(g)
    return sorted(out, key=lambda r: (r.y0, r.x0))


def _drop_title_band(page, g, art, blocks, body):
    """g, or the biggest drawing in it when g holds a title line in text type that no drawing holds.

    ponytail (Ali 12-20, Chest X-ray Made Easy): the red running-head bar, the rules round "1.2 Technical
    quality" and the small lung sketch beside it touch, so the three made one picture with the section title
    inside it: 40 sections were missing from the contents. A line of words at text size between drawings is the
    page's own; the sketch alone is the picture."""
    real = [r for r, _ in art if g.contains(r) and r.width > 2 and r.height > 2
            and not (r.height < 20 and r.width > 0.6 * page.rect.width)]
    # a tinted bar behind a title ("4.4 Pneumocystis carinii (jiroveci)" / "pneumonia (PCP)") is its background
    lines = [pymupdf.Rect(ln["bbox"]) for b in blocks if b.get("type") == 0 for ln in b.get("lines", [])]
    real = [r for r in real if not any(r.contains(x.tl + (1, 1)) and r.contains(x.br - (1, 1)) and r.height <= 3.5 * x.height
                                       for x in lines)]
    heads = []
    for b in blocks:
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            if not ln["spans"] or abs(ln.get("dir", (1, 0))[1]) > 0.5:
                continue
            r = pymupdf.Rect(ln["bbox"])
            t = "".join(sp["text"] for sp in ln["spans"]).strip()
            if g.contains(r.tl + (1, 1)) and max(sp["size"] for sp in ln["spans"]) >= body * 0.95 and len(t) >= 8 \
                    and WORD3.search(t) and not any(x.intersects(r) for x in real):
                heads.append(r)
    if not heads:
        return g
    comps = []
    for r in real:
        c = pymupdf.Rect(r)
        for o in [o for o in comps if (c + (-12, -12, 12, 12)).intersects(o)]:
            comps.remove(o)
            c |= o
        comps.append(c)
    comps = [c for c in comps if not any(c.intersects(h) for h in heads)]
    return max(comps, key=lambda c: c.get_area()) if comps else None


def _image_boxes(page) -> list:
    """Where the page's pictures show: each placed picture cut to the clip it is drawn through.

    ponytail (Ali 12-20, Pre-Rotation Book): Canva crops a photo by a clip; the ECG strip's picture is placed
    from above the page top down to its foot (y -36 to 471) and shows only y 329-471. Its full box held the
    chapter tab, the section title and a line of text, and all three went out as one picture."""
    infos = [pymupdf.Rect(x["bbox"]) for x in page.get_image_info()]
    if not infos:
        return []
    try:
        clips = [pymupdf.Rect(x["scissor"]) for x in page.get_drawings(extended=True) if x.get("type") == "clip"]
    except Exception:
        clips = []
    pa = page.rect.get_area()
    clips = [c for c in clips if c.get_area() < 0.9 * pa]
    pairs = []
    for i, r in enumerate(infos):
        if any((c & r).get_area() >= 0.95 * r.get_area() for c in clips):
            continue  # a clip round the whole picture (Chest X-ray Made Easy): it shows whole
        for j, c in enumerate(clips):
            hit = r & c
            if not hit.is_empty and c.get_area() < 0.97 * r.get_area() and hit.get_area() >= 0.8 * c.get_area():
                pairs.append((hit.get_area() / r.get_area(), i, j))
    out, used_i, used_j = list(infos), set(), set()
    for _, i, j in sorted(pairs, reverse=True):
        if i not in used_i and j not in used_j:
            out[i] = infos[i] & clips[j]
            used_i.add(i)
            used_j.add(j)
    return out


def _figure_rect(page, blocks, body):
    """Clip rect for a page that is mostly a figure, else None.

    Maps in this book are vector drawings with the labels as tiny text blocks. The EPUB had no
    images at all, so the map vanished and its labels leaked into the prose. Rendering the
    region keeps the map and the labels in one picture.
    """
    area = page.rect.width * page.rect.height
    rects = []
    for r in _image_boxes(page):
        if (r.width * r.height) / area > 0.03:
            rects.append(r)
    # (Ali 12-20) the red running-head strip across the page top is the page's dress, not part of the X-ray under it
    drawings = [r for r in _art(page) if not (r.height < 20 and r.width > 0.6 * page.rect.width
                                              and (r.y1 < page.rect.height * 0.12 or r.y0 > page.rect.height * 0.88))]
    if len(drawings) >= 15:
        rs = drawings
        u = pymupdf.Rect(min(r.x0 for r in rs), min(r.y0 for r in rs),
                         max(r.x1 for r in rs), max(r.y1 for r in rs))
        if (u.width * u.height) / area > 0.10:
            rects.append(u)
    if not rects:
        return None
    u = rects[0]
    for r in rects[1:]:
        u |= r
    # ponytail: a full-page scan (cover, index) already has a text layer; rasterising it would
    # hide the text, so leave those alone.
    if (u.width * u.height) / area > 0.8:
        return None
    # A page of prose with an equation or a rule through it is not a figure. If body-size text
    # sits inside the box, keep the text and skip the picture (math books hit this hard). Short
    # map labels do not count; a paragraph does. The 9pt floor catches 9.5pt exercise text in
    # books whose main body size is 10.5pt.
    if _body_chars_in(u, blocks, body) >= 80:
        return None
    return _with_labels(u, blocks) & page.mediabox


def _with_labels(u, blocks):
    # ponytail: sub-captions ("(a) Analytical and numerical ...") are centred under each panel
    # and run wider than the plot, so the clip cut their first letters off (11-19 lead's paper)
    for b in blocks:
        if b.get("type") != 0:
            continue
        r = pymupdf.Rect(b["bbox"])
        if u.contains(pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)):
            u = u | r
    return u


def _first_pages(doc, n):
    """doc cut to its first n pages. 12-26: a page list that points at a missing object makes select()
    raise "not a dict (null)", and a reader's 64-page scan failed 3 times. Copying the pages still works."""
    try:
        doc.select(range(n))
        return doc
    except Exception:
        out = pymupdf.open()
        out.insert_pdf(doc, from_page=0, to_page=n - 1)
        out.set_metadata(doc.metadata or {})
        doc.close()
        return out


def _prose_chars_in(u, blocks) -> int:
    """Characters of full printed lines of words (any type size) inside u: a sentence, not a label."""
    n = 0
    for b in blocks:
        if b.get("type") != 0 or abs((b.get("lines") or [{}])[0].get("dir", (1, 0))[1]) > 0.5:
            continue
        r = pymupdf.Rect(b["bbox"])
        if not u.contains(pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)):
            continue
        for line in b.get("lines", []):
            t = "".join(s["text"] for s in line["spans"]).strip()
            if len(t) >= 40 and len(t.split()) >= 6 and sum(c.isalpha() for c in t) >= 0.7 * len(t.replace(" ", "")):
                n += len(t)
    return n


def _body_chars_in(u, blocks, body, any_size: bool = False) -> int:
    min_body = 0 if any_size else min(body * 0.95, 9.0) if body else 9.0
    body_chars = 0
    for b in blocks:
        if b.get("type") != 0:
            continue
        r = pymupdf.Rect(b["bbox"])
        if not u.contains(pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)):
            continue
        for line in b.get("lines", []):
            spans = line["spans"]
            text = "".join(s["text"] for s in spans).strip()
            if len(text) >= 10 and max(s["size"] for s in spans) >= min_body:
                body_chars += len(text)
    return body_chars


FIG_LABEL = re.compile(r"(?:fig(?:ure)?|diagram|map|plate|chart)\.?\s*[A-Z]?\d{1,3}(?:[.\u2013-]\d{1,3})*[a-z]?\.?", re.I)


# (Ali 12-18) the book's ten self-test tracings are labelled "ECG 1".."ECG 10" on the box edge, not "Fig.":
# all ten were missing. Any short "Word 12" label on a frame's top edge, but a table or chapter is no picture
BOX_LABEL = re.compile(r"[A-Z][A-Za-z]{1,9}\.?\s?\d{1,3}(?:\.\d{1,3})?[a-z]?")
NOT_PIC_LABEL = re.compile(r"(?:table|tab|chapter|part|section|page|step|unit|lesson|day|week|level|book|vol)\b", re.I)


def _boxed_figs(page, blocks, body) -> list:
    """Figures set in a drawn box with their label ("Fig. 1.1") on the box's top edge.

    ponytail (Ali 12-18, The ECG Made Easy): a label inside a box reads as "two figures in one box" to
    _caption_inside, so 40+ of its 115 diagrams were dropped and their labels ("Bundle of His") ran into
    the text. A frame that starts at such a label is the figure, whatever is drawn in it. A box of
    running text (a case study) is not a picture."""
    labels = [pymupdf.Rect(b["lines"][0]["bbox"]) for b in blocks if b.get("type") == 0 and b.get("lines")
              and ((lt := "".join(sp["text"] for sp in b["lines"][0]["spans"]).strip()) and FIG_LABEL.fullmatch(lt)
                   or BOX_LABEL.fullmatch(lt) and not NOT_PIC_LABEL.match(lt))]
    if not labels:
        return []
    area, out = page.rect.width * page.rect.height, []
    frames = [r for r in _art(page) if r.width >= 90 and r.height >= 40]
    for c in labels:
        near = [r for r in frames if r.y0 - 16 <= c.y0 and c.y1 <= r.y0 + 24 and r.x0 - 12 <= c.x0 and c.x1 <= r.x1 + 12]
        if not near:
            continue
        r = pymupdf.Rect(max(near, key=lambda r: r.get_area()))
        # "Note: Sinus rhythm, rate 75/min ..." under the trace stays text: a picture of words can't be resized
        notes = [b for b in blocks if b.get("type") == 0 and r.contains(pymupdf.Rect(b["bbox"]).tl + (2, 2))
                 and b["bbox"][1] >= r.y0 + 45  # (the figure's own title, or a note beside the trace, stays in it)
                 and sum(len(t) for ln in b.get("lines", [])
                         if len(t := "".join(sp["text"] for sp in ln["spans"]).strip()) >= 25) >= 50]
        cut = min((b["bbox"][1] for b in notes), default=r.y1 + 2) - 2
        if cut < r.y1 and not any(r.contains(x) and x.height < 0.9 * r.height and x.y1 > cut + 6 for x in _art(page)):
            r.y1 = cut  # (a note beside the drawing, not under it, stays in the picture: Fig. 1.12)
        if r.height < 40 or not any(x.height < r.height and r.contains(x) for x in _art(page)) \
                and not any(r.contains(pymupdf.Rect(n["bbox"])) for n in page.get_image_info()):
            continue
        if r.get_area() / area < 0.8 and not any(o.intersects(r) and (o & r).get_area() > 0.3 * r.get_area() for o in out):
            out.append((r | c) + (-2, -2, 2, 2) & page.mediabox)
    return out


def _box_notes(page, raw, figs) -> dict:
    """{block index: figure} for the notes printed inside a boxed figure, beside or under the drawing.

    ponytail (Ali 12-18): "Note: Sinus rhythm, rate 75/min" set beside a trace went out inside the picture,
    unreadable on a 6-inch screen and not searchable. The picture keeps them (the layout is the book's);
    the words follow it as text too."""
    out = {}
    for f in figs:
        r = f["page"]
        if not getattr(f, "get", None) or not f.get("boxed"):
            continue
        for bi, b in enumerate(raw):
            if b.get("type") != 0 or not r.contains(pymupdf.Rect(b["bbox"]).tl + (2, 2)) or b["bbox"][1] < r.y0 + 30:
                continue
            lines = ["".join(sp["text"] for sp in ln["spans"]).strip() for ln in b.get("lines", [])]
            lines = [t for t in lines if t]
            if not lines or FIG_LABEL.fullmatch(lines[0]) or BOX_LABEL.fullmatch(lines[0]):
                continue
            words = sum(len(t.split()) for t in lines)
            if lines[0][:1] in "\u2211\u2022" or lines[0] == "Note" or words >= 8 and words >= 3 * len(lines) \
                    and sum(c.isalpha() for c in "".join(lines)) >= 40:
                out[bi] = f
    return out


def _figure_rects(page, blocks, body, small: bool = False) -> list:
    """The page's figures, top first: boxed and labelled ones, then whatever else is drawn or placed."""
    boxed = _boxed_figs(page, blocks, body) if not page.rotation else []  # (also on a page that is only figures)
    if not boxed:
        return _loose_figs(page, blocks, body, small)
    rest = [r for r in _loose_figs(page, blocks, body, small) if not any(r.intersects(b) for b in boxed)]
    # pictures beside the boxes: the one-box test above may have returned the union of everything
    for r in _image_boxes(page):
        r = r & page.mediabox
        if r.width >= 20 and r.height >= 20 and not any(r.intersects(b) for b in boxed + rest) \
                and r.get_area() < 0.8 * page.rect.get_area() and _body_chars_in(r, blocks, body) < 80:
            rest.append(r)
    return sorted(boxed + rest, key=lambda r: (r.y0, r.x0))


def _loose_figs(page, blocks, body, small: bool = False) -> list:
    """Clip rects of the figures on a page, top first.

    ponytail: a journal page with two figures and prose between them (1999 paper, figs 2-5)
    failed the one-box test, since the union held the prose, and both figures were dropped.
    Then each embedded picture is its own figure.
    """
    u = _figure_rect(page, blocks, body)
    if u and small and _body_chars_in(u, blocks, body, any_size=True) >= 1000:
        # (Ali 12-18) an index or copyright page in 8pt type under a drawn frame was one picture: 300 words
        # no reader could search or enlarge. A diagram never holds 1,000 characters of lines
        u = None
    if u and small and _prose_chars_in(u, blocks) >= 150:
        # (Ali 12-20, Chest X-ray Made Easy) the X-ray, a small sketch, the section's red title bar and the
        # 7.5pt paragraph in a frame under the X-ray made one box: the whole page went out as one picture, its
        # section title and text inside it. Sentences are no part of a picture: each picture goes on its own
        u = None
    split = False
    if u:
        # (Ali 12-20) "1.3 Scanning the PA film" in body type on a red bar over the X-ray: a line of words at text
        # size outside every photo in the box is the page's own text, not the photo's
        imgs = [r & u for r in _image_boxes(page)]
        imgs = [r for r in imgs if not r.is_empty]
        if imgs and sum(r.get_area() for r in imgs) >= 0.3 * u.get_area() and any(
                (u & (lr := pymupdf.Rect(ln["bbox"]))).height >= 0.3 * lr.height and not (u & lr).is_empty
                and not any(r.contains(pymupdf.Point((lr.x0 + lr.x1) / 2, (lr.y0 + lr.y1) / 2)) for r in imgs) and abs(ln.get("dir", (1, 0))[1]) < 0.5
                and max(sp["size"] for sp in ln["spans"]) >= body * 0.95
                and len(lt := "".join(sp["text"] for sp in ln["spans"]).strip()) >= 8 and WORD3.search(lt)
                for b in blocks if b.get("type") == 0 for ln in b.get("lines", []) if ln["spans"]):
            u, split = None, True  # (a page of little text too: one X-ray under its title is still a picture)
    if u and small:
        u = _grow_fig(page, u, blocks, body)[0] & page.mediabox
        # ponytail: two diagrams on a page (Figures 4.5 and 4.6, Jon 11-23) made one box with the
        # first one's caption baked in the middle; a caption inside the box means separate figures
        if _caption_inside(u, blocks):
            u = None
    if u:
        return [u]
    area = page.rect.width * page.rect.height
    out = []
    # ponytail: born-digital books place small pictures on purpose: Paramattha's 51pt section icons
    # (11-21) were under the 3%-of-page floor and 73 of 155 pictures went missing. Scans keep the floor,
    # their small "pictures" are specks and stamps.
    big_enough = (lambda r: r.width >= 20 and r.height >= 20) if small else \
        (lambda r: (r.width * r.height) / area > 0.03)
    for r in _image_boxes(page):
        r = r & page.mediabox
        if not big_enough(r) or (r.width * r.height) / area > 0.8 or _body_chars_in(r, blocks, body) >= 80:
            continue
        if any(o.contains(r) for o in out):
            continue
        # a picture stacked on another (a tint or frame over a photo) is one figure, rendered together
        over = [o for o in out if not (o & r).is_empty and (o & r).get_area() > 0.5 * min(o.get_area(), r.get_area())]
        for o in over:
            r = r | o
        out = [o for o in out if o not in over and not r.contains(o)] + [_with_labels(r, blocks) & page.mediabox]
    if small:
        for g in _art_groups(page, blocks, body):
            # (Ali 12-18) a few rules between an index's columns grouped with its 8pt entries: a whole index page
            if not any(o.intersects(g) for o in out) and _body_chars_in(g, blocks, body, any_size=True) < 1000:
                out.append(g)
        return sorted(out, key=lambda r: (r.y0, r.x0))
    return sorted(out, key=lambda r: (r.y0, r.x0)) if len(out) > 1 or split else []


def _table_rects(page, raw, body, eqs=()) -> list:
    """Areas of a born-digital page laid out as a table: rows of two or more short cells side by side.

    ponytail: Paramattha's emotion tables and 12-links chart (11-21) came out as one cell per line
    ("Mental Life / Agitation / Unpleasant Feeling") with the rows' order lost. Text can't keep a
    table's grid, a picture of that area can. Two-column prose (papers) has long lines, so the
    short-cell test leaves it alone; a numbered list that continues in the second column is a list.
    """
    lines = []
    for b in raw:
        for ln in b.get("lines", []):
            t = "".join(sp["text"] for sp in ln["spans"]).strip()
            if t:
                lines.append((pymupdf.Rect(ln["bbox"]), t, max(sp["size"] for sp in ln["spans"])))
    rows = []
    for r, t, sz in sorted(lines, key=lambda x: (x[0].y0, x[0].x0)):
        if rows and abs(rows[-1][0][0].y0 - r.y0) < 3:
            rows[-1].append((r, t, sz))
        else:
            rows.append([(r, t, sz)])
    paired = []
    for row in rows:
        row.sort(key=lambda x: x[0].x0)
        if any(b[0].x0 - a[0].x1 > 25 for a, b in zip(row, row[1:])):
            paired.append(row)
    out, band = [], []
    for row in paired + [None]:
        if row and (not band or row[0][0].y0 - band[-1][0][0].y1 < 40):
            band.append(row)
            continue
        if len(band) >= 4:
            cells = [c for rw in band for c in rw]
            u = pymupdf.Rect(cells[0][0])
            for c in cells[1:]:
                u |= c[0]
            # wrapped single-cell lines between the paired rows belong to the table too
            for r, t, sz in lines:
                if u.y0 - 2 <= r.y0 <= u.y1 + 2 and r.x0 >= u.x0 - 5:
                    u |= r
            lens = sorted(len(c[1]) for c in cells)
            col_med = lambda side: sorted(len(rw[side][1]) for rw in band)[len(band) // 2]
            # an equation and its "(3)" number sit side by side too; papers' abstract boxes pair a short
            # "ARTICLE INFO" column with long abstract lines (cas-sc-template, 11-21): neither is a table
            eq_nums = sum(bool(re.fullmatch(r"\(\s*\d{1,3}[a-z]?\s*\)", rw[-1][1])) for rw in band)
            if eq_nums >= len(band) * 0.3 or col_med(0) >= 40 or col_med(-1) >= 40 \
                    or any(not (u & e).is_empty for e in eqs) \
                    or any(MATH_FONT.search(sp.get("font", "")) for b in raw for ln in b.get("lines", [])
                           for sp in ln["spans"] if u.contains(pymupdf.Rect(ln["bbox"]))):
                band = [row] if row else []
                continue
            nums = lambda side: [int(m.group(1)) for rw in band for m in [re.match(r"\(?(\d{1,3})[).]", rw[side][1])] if m]
            left, right = nums(0), nums(-1)
            seq_list = left and right and min(right) > max(left)
            # ponytail: a two-column index ("Kafka, Franz 192–3" | "labour 12, 15, 189") pairs short
            # lines side by side too; 2 of Schizoanalytic Cartographies' index pages became pictures
            if sum(bool(re.search(r"[A-Za-z].*\d[\d–-]*,?$", c[1])) for c in cells) >= len(cells) * 0.5:
                band = [row] if row else []
                continue
            # ponytail: a magazine's three narrow prose columns pair short lines side by side too;
            # Full Circle #200 lost 12 of 67 pages to whole-page pictures (bench31, 12-07). Prose
            # columns are running sentences (3+ lowercase words a line); table cells are numbers and labels.
            if sum(len(re.findall(r"\b[a-z]{2,}\b", c[1])) >= 3 for c in cells) >= len(cells) * 0.7:
                band = [row] if row else []
                continue
            # (Ali 12-20, Chest X-ray Made Easy) "Causes include:" set as two columns of phrases ("Lung trauma" |
            # "Drowning") is a list, not a table: as a picture its 7.5pt words could not be enlarged
            if all(len(rw) == 2 for rw in band) and sum(bool(re.search(r"\d", c[1])) for c in cells) <= len(cells) * 0.1 \
                    and sum(bool(re.search(r"[a-z]{3}", c[1])) for c in cells) >= len(cells) * 0.9:
                band = [row] if row else []
                continue
            small = sum(c[2] < body * 1.05 for c in cells) >= len(cells) * 0.6
            if lens[len(lens) // 2] < 40 and u.height < page.rect.height * 0.7 and not seq_list and small:
                for info in page.get_image_info():
                    ir = pymupdf.Rect(info["bbox"])
                    if ir.y1 > u.y0 and ir.y0 < u.y1:
                        u |= ir
                out.append((u + (-4, -4, 4, 4)) & page.mediabox)
        band = [row] if row else []
    return out


def _fig_caption(page, raw, fig_page):
    """(caption, its rect on the page) under a figure, or ("", None).

    Put a "Map 4.1 ..." caption under its picture. PDF block order is not y-sorted,
    so without this the caption can land a paragraph after the map. Captions on
    landscape pages sit beside the figure in PDF space, so compare on the page.
    """
    cap, cap_page = "", None
    for cb in raw:
        if cb.get("type") != 0:
            continue
        cr = pymupdf.Rect(cb["bbox"])
        cr_page = _page_rect(page, cr)
        if not (fig_page.y1 - 2 <= cr_page.y0 <= fig_page.y1 + 35):
            continue
        lines = ["".join(_span_text(s) for s in line["spans"]).strip()
                 for line in cb.get("lines", [])]
        txt = _join([x for x in lines if x])
        if CAPTION_RE.match(txt):
            cap, cap_page = txt, cr_page
            # ponytail: a journal caption runs on in blocks of its own under the first
            # line; they were glued into the body paragraph before the figure (1999 paper)
            csize = max((sp["size"] for ln in cb.get("lines", []) for sp in ln["spans"]), default=0)
            more = True
            while more:
                more = False
                for nb in raw:
                    if nb.get("type") != 0 or nb is cb:
                        continue
                    nr = _page_rect(page, pymupdf.Rect(nb["bbox"]))
                    nsize = max((sp["size"] for ln in nb.get("lines", []) for sp in ln["spans"]), default=99)
                    ntxt = _join(["".join(_span_text(sp) for sp in ln["spans"]).strip()
                                  for ln in nb.get("lines", [])])
                    if (cap_page.y1 - 2 <= nr.y0 <= cap_page.y1 + csize * 0.8 and nsize <= csize + 0.3
                            and min(nr.x1, cap_page.x1) - max(nr.x0, cap_page.x0) > 0
                            and ntxt and not CAPTION_RE.match(ntxt)):
                        cap, cap_page = _join([cap, ntxt]), cap_page | nr
                        more = True
                        break
            break
    return cap, cap_page


PHOTO_CELL = 4  # px at 36 dpi, about one printed line tall


def _wordy_line(t: str, known: Counter) -> bool:
    ws = WORD3.findall(t)
    return bool(ws) and sum(known[w.lower()] >= 3 for w in ws) >= 0.6 * len(ws)


def _text_cover(raw, r) -> float:
    """Share of a region covered by OCR line boxes (any text, junk included)."""
    area = r.width * r.height or 1
    return sum((pymupdf.Rect(ln["bbox"]) & r).get_area() for b in raw for ln in b.get("lines", [])
               if "".join(s["text"] for s in ln["spans"]).strip()) / area


def _lined(g, dark: int, f: float = 1.0) -> bool:
    """Printed lines leave blank pixel rows between them; a picture has almost none.

    f: pixels per point. (Nardeen 12-22, Somatics) three photos stacked with white between them, or one with
    a white margin in its box, have blank rows too; but a photo is one unbroken band of ink 30pt tall or more,
    and a line of print never is."""
    w, px = g.width, g.tobytes()
    blank = [sum(v < dark for v in px[y * w:(y + 1) * w]) < 0.01 * w for y in range(g.height)]
    bands = [len(b) for b in "".join("01"[b] for b in blank).split("1") if b]  # runs of rows with ink
    # blurred print joins two or three lines into one such band, the rest of its lines stay apart
    return sum(blank) >= 0.2 * g.height and sum(b for b in bands if b >= 30 * f) < 0.7 * sum(bands)


def _pctl(hist, q):
    total, acc = sum(hist), 0
    for v, n in enumerate(hist):
        acc += n
        if acc >= q * total:
            return v
    return 255


def _scan_background(page):
    """The picture layer of a two-layer page scan, as a PIL RGB image, else None.

    Internet Archive and LuraDocument scans store a page as a low-res background (paper, photos,
    drawings, tints) under a masked high-res layer that carries only the letters. Pictures found
    on the background alone are not confused with print, and it decodes 5x faster than the page.
    """
    from PIL import Image
    area = page.rect.get_area()
    full = []  # (xref, smask) of images covering the page; get_image_info would decode them all
    for it in page.get_images(full=True):
        try:
            if (page.get_image_bbox(it) & page.rect).get_area() >= 0.95 * area:
                full.append((it[0], it[1]))
        except Exception:
            continue
    bg = [x for x, m in full if not m]
    if len(full) < 2 or len(bg) != 1 or not any(m for _, m in full):
        return None
    try:
        pix = pymupdf.Pixmap(page.parent, bg[0])
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)
        if pix.n != 3:
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    except Exception:
        return None


def _scan_photos(page, raw, known: Counter) -> list:
    """Picture regions on a page scan that carries an OCR layer, as page rects.

    ponytail: an OCR-layer page is one page-sized image, so _figure_rect skips it and every picture
    in the book was dropped: a 260-page posture book came out with 15, the cover and junk pages
    (reddit 11-18, Spiritual-Willow2778; convert2epub drops them too). Mark what is not paper (dark,
    or more colourful than the paper), white out the lines OCR read as real words, join what is
    left into regions; a region mostly covered by OCR lines is print, the rest are pictures. Colour
    matters: thin light anatomy drawings and people cut out on white have little dark ink.
    """
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat
    rgb = _scan_background(page)
    layered = rgb is not None
    if rgb is None:
        pm = page.get_pixmap(matrix=pymupdf.Matrix(1, 1), colorspace=pymupdf.csRGB, alpha=False)
        rgb = Image.frombytes("RGB", (pm.width, pm.height), pm.samples)
    f = rgb.width / page.rect.width  # image pixels per point
    lum, sat = rgb.convert("L"), rgb.convert("HSV").split()[1]
    paper, paper_sat = _pctl(lum.histogram(), 0.9), _pctl(sat.histogram(), 0.5)
    lum_cut, sat_cut = int(paper * 0.88), min(250, paper_sat + 35)
    mask = ImageChops.lighter(lum.point(lambda v: 255 if v < lum_cut else 0),
                              sat.point(lambda v: 255 if v > sat_cut else 0))
    dr = ImageDraw.Draw(mask)
    for b in raw:
        for ln in b.get("lines", []):
            if _wordy_line("".join(s["text"] for s in ln["spans"]), known):
                x0, y0, x1, y1 = ln["bbox"]
                dr.rectangle([x0 * f - 2, y0 * f - 2, x1 * f + 2, y1 * f + 2], fill=0)
    # (Nardeen 12-22, Somatics, 162-p scan) a thin rule across the page between two exercises joined the photo
    # on its left to the text on its right: one box, and the steps in it were painted out before the read
    mb, mw, off = mask.tobytes(), mask.width, max(3, round(3 * f))
    for m in re.finditer(rb"\xff{%d,}" % max(40, int(mw * 0.12)), mb):
        y, a, z = m.start() // mw, m.start() % mw, m.end() - m.start() // mw * mw
        if z > mw:
            continue  # ran over the end of the row: a dark page edge, not a rule
        at = range(a, z, max(1, (z - a) // 40))
        if all(sum(mb[yy * mw + x] > 0 for x in at) <= 0.2 * len(at) for yy in (y - off, y + off) if 0 <= yy < mask.height):
            dr.rectangle([a, y, z, y], fill=0)
    C = max(4, round(8 * f))  # about 8pt
    W, H = mask.width // C, mask.height // C
    if not W or not H:
        return []
    # share of marked pixels per cell, then grow so a figure's parts join up
    cells = mask.crop((0, 0, W * C, H * C)).resize((W, H), Image.BOX).point(lambda v: 255 if v >= 255 * 0.04 else 0)
    px = cells.tobytes()

    def comps(grow, inside=None):
        gx = cells.filter(ImageFilter.MaxFilter(grow)).tobytes() if grow > 1 else px
        seen = bytearray(W * H)
        for start in (inside if inside is not None else range(W * H)):
            if not gx[start] or seen[start]:
                continue
            stack, comp = [start], []
            seen[start] = 1
            while stack:
                k = stack.pop()
                comp.append(k)
                y, x = divmod(k, W)
                for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                    n = ny * W + nx
                    if 0 <= ny < H and 0 <= nx < W and gx[n] and not seen[n] and (inside is None or n in inside):
                        seen[n] = 1
                        stack.append(n)
            core = [k for k in comp if px[k]]  # bbox from the real marks, not the growth
            if core:
                yield comp, core

    out = []
    todo = [(comp, core, 5, 0.3) for comp, core in comps(5)]
    while todo:
        comp, core, grow, most = todo.pop()  # most: the share of OCR lines a picture may hold
        ys, xs = [k // W for k in core], [k % W for k in core]
        bw, bh = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        # tiny marks; a tall narrow figure (a skeleton side view) still counts
        # and a low wide photo (a figure lying down, 45pt high) that fills its box
        low = bw >= W * 0.25 and bh >= H * 0.06 and len(core) >= 0.6 * bw * bh
        if bh < H * 0.08 and not low or bw < W * (0.05 if bh >= H * 0.25 else 0.12) or len(core) < 0.15 * bw * bh:
            continue
        if (min(xs) <= 1 or max(xs) >= W - 2) and bw < W * 0.25:
            continue  # a gutter shadow or the page edge of the scan
        if (min(ys) <= 1 or max(ys) >= H - 2) and bh >= H * 0.8:
            continue  # light falling across an old page, top to bottom; printed pictures sit in the margins
        r = pymupdf.Rect(min(xs) * C / f, min(ys) * C / f, (max(xs) + 1) * C / f, (max(ys) + 1) * C / f) & page.rect
        cover = _text_cover(raw, r)
        if cover >= min(most, 0.1 if bw * bh > 0.7 * W * H else 0.3):
            if grow > 1 and bw * bh > 0.12 * W * H:  # pictures joined to a text panel: split with less growth
                # a piece of a smaller blob must be clear of text: blurred print on brown paper splits into
                # pieces too (A Century of Creepy Stories, p. 712)
                todo += [(c, k, grow - 2, most if bw * bh > 0.3 * W * H else 0.02) for c, k in comps(grow - 2, set(comp))]
            continue  # print: a page of text (dark scan) or a tinted box of it
        # a tinted panel behind text is one flat tone filling its box; a picture spreads from
        # light to dark, and a line drawing in one ink colour leaves most of its box empty
        box = (int(r.x0 * f), int(r.y0 * f), int(r.x1 * f), int(r.y1 * f))
        if ImageStat.Stat(lum.crop(box), mask.crop(box)).stddev[0] < 12 \
                and ImageStat.Stat(mask.crop(box)).mean[0] > 255 * 0.5:
            continue
        if not layered and _lined(lum.crop(box), lum_cut, f):
            continue  # printed lines the OCR layer does not sit on: blank rows between them
        out.append(r)
    return sorted(out, key=lambda r: (r.y0, r.x0))


SENT_END = re.compile(r"[.!?:…।॥][\"”’')\]]*$")  # ponytail: । ends a Hindi sentence (11-25)
PAGE_NO = re.compile(r"[\[(]?[\d\s.\-–—]+[\])]?")
DROP_CAP = re.compile(r"[“\"‘']?[A-Z]|[“\"‘']")


def _letters(t: str) -> str:
    return re.sub(r"[^a-z]", "", (t or "").lower())


def _near_head(t: str, heads: set) -> bool:
    """A top line that is one of the book's running heads with a few letters misread by OCR."""
    from difflib import SequenceMatcher
    k = _letters(re.sub(r"\d", "", t))
    return len(k) >= 8 and any(abs(len(k) - len(h)) <= 4 and SequenceMatcher(None, k, h).ratio() >= 0.8
                               for h in heads)


def _furn_key(t) -> str:
    """A page head/foot line with its page number gone: digits, symbol-font glyphs (private use
    area) and control codes dropped, lowercased. "" when nothing but those was on the line."""
    if not isinstance(t, str):
        return ""
    t = re.sub(r"[\d-\x00-\x1f\x7f]", " ", t)
    return re.sub(r"\s+", " ", t).strip(" .-–—|").lower()
# a line set big by a noisy OCR layer is not a heading if it stops mid-phrase
OPEN_END = re.compile(r"(?:[,;\-–—]|\b(?:and|or|but|the|a|an|of|to|in|with|that|for))$", re.I)


def _ocr_layer(doc) -> bool:
    """True when the text is an invisible OCR layer over page scans (Internet Archive, ABBYY,
    ocrmypdf). Its blocks and font sizes are noisy, so paragraphs need looser rules."""
    n = len(doc)
    spans = invisible = 0
    for i in sorted({int(k * n / 10) for k in range(10)}) if n else []:
        page = doc[i]
        trace = page.get_texttrace()
        spans += len(trace)
        invisible += sum(sp["type"] == 3 for sp in trace)
        if trace and not any(sp["type"] == 3 for sp in trace):
            invisible += _under_image(page, len(trace))
    return spans > 0 and invisible > spans * 0.5


def _under_image(page, nspans: int) -> int:
    """nspans when the page's text is drawn first and a page-sized picture is painted over it.

    ponytail: ABBYY's "text under the page image" PDFs draw the OCR text in a plain visible font,
    then the scan on top, so readers only see the picture. The text path took that junk layer as
    the book ("T H E CO R PSE", 75 running-head chapters, Tales of Terror 11-24)."""
    area = abs(page.rect) or 1
    log = page.get_bboxlog()
    last_pic = max((k for k, (kind, box) in enumerate(log) if kind in ("fill-image", "fill-imgmask")
                    and abs(pymupdf.Rect(box) & page.rect) >= 0.8 * area), default=-1)
    if last_pic < 0:
        return 0
    texts = [kind for kind, _ in log if kind.endswith("-text")]
    under = sum(kind.endswith("-text") for kind, _ in log[:last_pic])
    return nspans if texts and under >= 0.9 * len(texts) else 0


OUTLINED_PATHS = 400  # a page of prose turned into outlines; a chart or map page with no text is far fewer


def _mostly_scanned(doc) -> bool:
    """True when most pages are a page-sized image with next to no real text over it.

    ponytail: OCR used to run only when the PDF had no text at all, so one "Downloaded from"
    footer, a library stamp or a filled form field skipped OCR and the EPUB came out empty
    (reddit 11-05: a scanned form gave only the field's value). Invisible OCR layers have
    plenty of text, so they stay on the text path. Samples up to 20 pages.
    """
    n = len(doc)
    if not n:
        return False
    idx = sorted({int(k * n / 20) for k in range(20)})
    scans = 0
    for i in idx:
        page = doc[i]
        area = abs(page.rect) or 1
        img = sum(abs(pymupdf.Rect(im["bbox"]) & page.rect) for im in page.get_image_info())
        # ponytail: 0.6, was 0.8. Scans pasted into Word keep page margins and cover 74-77% (11-10)
        if len(page.get_text().strip()) >= 120:
            continue
        # ponytail (12-14, u/Needo76's Arabic book): every letter saved as a drawn shape, no image and
        # no text; ~1,150-2,000 paths a page. The text path made a book of page pictures from it
        if img / area >= 0.6 or len(page.get_cdrawings()) >= OUTLINED_PATHS:
            scans += 1
    return scans * 2 > len(idx)


def ocr_ok(texts) -> bool:
    """Enough OCR text to build a text EPUB instead of the image-only calibre fallback.

    ponytail: the bar scales with pages. A flat 200 chars sent every one-page scanned form
    (~130 chars) to calibre, reddit 11-06. 60 a page still drops photo books with stray OCR."""
    return bool(texts) and sum(len(t) for t in texts) > min(200, 60 * len(texts))


def _text_blocks(doc) -> list:
    """The text-path blocks, or [] when the PDF should go to OCR. One place, so /convert,
    manual_convert.py and test_regression.py all pick the same path."""
    return [] if _mostly_scanned(doc) or _garbled(doc) else list(_blocks(doc))


def _junk_share(text: str) -> float:
    """Share of non-space characters that are symbols, odd punctuation or private-use glyphs:
    non-ASCII ones (≤ ∞ ¨ ° «) plus the ASCII ones prose barely uses (~ ^ = ` < > # | \\).

    ponytail: letters never count, so Unicode Telugu, Hindi, Russian or Vietnamese stay text
    (0.05-0.09 measured 11-10); a dense English line of curly quotes and ligatures is 0.15."""
    s = [c for c in text if not c.isspace()]
    if not s:
        return 0.0
    # ponytail: ASCII control codes count too. A PDF24 OCR layer extracted as "\x02\x05\x01˖": 38%
    # control codes, 0.12 without them, and the text path made an EPUB of junk (The Stranger, 11-16)
    junk = sum(1 for c in s if (ord(c) > 0x7F and unicodedata.category(c)[0] in "SPC") or c in "~^=`<>#|\\"
               or ord(c) < 0x20 or c == "\x7f")
    return junk / len(s)


# Old non-Unicode Indian fonts. Kruti Dev and friends (Hindi) map glyphs onto plain ASCII
# ("dk;Z dj jgs gSa"), so the symbol share misses them; the font name does not.
LEGACY_FONTS = re.compile(r"kruti|devlys|chanakya|shusha|walkman|shree.?dev|aps.?dv|priyaanka|pallavi|"
                          r"natyamayuri|pragathi|anupama|tl-tt|hemalatha|"
                          # Tamil (12-21): Bamini, TSCII, TAM-/TAB- and Vanavil fonts put Tamil glyphs on ASCII codes
                          r"bamini|tsc_|tscu_|tscii|tam-|tab-|vanavil|saiindira|kalaham|elango", re.I)
# common short words of Latin-script languages: real prose hits them every few words, font codes never
_ANY_STOP = set("the and of to in is was he that it a an de la el en y que los las le les et des du un une "
                "il est der die das und ist nicht ein eine den von zu mit het een van dat il di che non per "
                "o os as do da em um não com para por se".split())


def _legacy_font_share(doc, idx) -> float:
    """Share of the sampled text drawn in a known old non-Unicode Indian font."""
    old = total = 0
    for i in idx:
        for b in doc[i].get_text("dict").get("blocks", []):
            for line in b.get("lines", []):
                for sp in line["spans"]:
                    n = len(sp["text"].strip())
                    total += n
                    if LEGACY_FONTS.search(sp["font"]):
                        old += n
    return old / total if total else 0.0


def _garbled(doc) -> bool:
    """True when the text layer is font codes, not words: Indian-language books typeset in old
    non-Unicode fonts (Priyaanka, Anu) extract as "ã¨∂~°º^Õ=~°". Those pages go to OCR.

    ponytail: two Telugu novels (reddit 11-10) measured 0.26-0.43 on every page. Samples up to 12 pages."""
    n = len(doc)
    if not n:
        return False
    idx = sorted({int(k * n / 12) for k in range(12)})
    text = "".join(doc[i].get_text() for i in idx)
    if len(text) < 300:
        return False
    # ponytail: a font with no Unicode map extracts as spaces with a stray letter: Loya Nunchi
    # Sikharaniki (Gautami via iText, 11-18) is 2% non-space; real text is ~80%
    if sum(not c.isspace() for c in text) < 0.2 * len(text):
        return True
    return (_junk_share(text) > 0.2 or _legacy_font_share(doc, idx) > 0.5 or _no_language(text)
            or _broken_indic(doc, text))


def _no_language(text: str) -> bool:
    """Latin letters that are not any Latin-script language: old Indian fonts mapped onto ASCII
    and Latin-1 ("ÌÁÕ³ÁLiÂ¿Á[µj¶ NSµR¶V", TL-TTHemalatha, 11-10) came out as "Spanish"."""
    if _mixed_share(text) > 0.25:
        return True
    toks = [t for t in re.findall(r"[^\W\d_]+", text.lower()) if len(t) >= 2]
    latin = [t for t in toks if all(c.isascii() or "\u00c0" <= c <= "\u024f" for c in t)]
    if len(latin) < 150 or len(latin) < 0.7 * len(toks):
        return False
    return sum(t in _ANY_STOP for t in latin) < 0.03 * len(latin)


def _mixed_share(text: str) -> float:
    """Share of words that mix letters with digits or symbols ("6l$ssa", "6;aqg6c{F%a6€e5"): a
    junk text layer from an old Indian font or a bad Latin OCR over a Telugu scan (Ramayana, 11-10)."""
    toks = [t.strip(".,;:!?\"'()[]“”‘’-") for t in text.split()]
    toks = [t for t in toks if len(t) >= 3]
    if len(toks) < 50:
        return 0.0
    mixed = sum(1 for t in toks if any(c.isalpha() for c in t) and any(not c.isalpha() and not c in "-'’." for c in t))
    return mixed / len(toks)


def _word_set(text: str) -> set:
    # split on spaces: \w breaks Telugu words at every vowel sign
    return {w for t in text.split() if len(w := t.strip(".,;:!?\"'()[]“”‘’-—|")) >= 3}


def _broken_indic(doc, text: str) -> bool:
    """A Unicode Telugu/Hindi text layer whose vowel signs come out in the wrong order (made in
    Word with Mandali: "చేస్ానానడు" for "చేస్తానన్నాడు", 11-10). It reads as Telugu but not as words,
    so one page is OCR'd and compared; under 60% of its words found means OCR the book."""
    code = text_lang(text)
    tess = next((t for t, c in OCR_SCRIPTS.values() if c == code), None)
    if not tess or tess not in _tess_langs():
        return False
    i = max(range(len(doc)), key=lambda k: len(doc[k].get_text()) if abs(k - len(doc) // 2) < 6 else -1)
    words = _word_set(doc[i].get_text())
    if len(words) < 12:
        return False
    try:
        ocr = _word_set(_tess(doc[i].get_pixmap(dpi=_ocr_dpi(doc[i])).tobytes("png"), 1, 1, tess)[0])
    except Exception:
        return False
    return len(words & ocr) < 0.6 * len(words)


def doc_lang(doc) -> str:
    """EPUB language for a text-path book, from a sample of its pages."""
    n = len(doc)
    return text_lang("".join(doc[i].get_text() for i in sorted({int(k * n / 12) for k in range(12)})) if n else "")


NOTE_MARK_ONLY = re.compile(r"[*†‡§¶#⁰¹²³⁴⁵⁶⁷⁸⁹]{1,6}")


CODE_LINE = re.compile(r"^\s*(?:\$|>>>|#|//)\s|[{}=<>|\\_]|\w\(|\.\w+\(|--\w")
VERSE_BREAK = "\u2028"  # a line break kept inside one paragraph (verse); <br/> in the EPUB


def _head_cut(rows, bbox) -> int:
    """How many lines at the top of a block are a heading set over its paragraph, 0 when none.

    ponytail (Snail 12-17, Black Death): "3. Contemporary notions of contagion and epidemic causation" at 12pt
    and the 10.5pt paragraph under it are one PDF block, so the heading opened the paragraph and the contents
    jumped from section 2 to 5 (some 90 of them in the book)."""
    small = min(r[1] for r in rows)
    k = 0
    while k < len(rows) and 1.1 * small <= rows[k][1] <= 2.2 * small:
        k += 1
    if not 0 < k <= 4 or k == len(rows) or any(r[1] >= 1.1 * small for r in rows[k:]):
        return 0
    head, under = " ".join(r[0].strip() for r in rows[:k]), " ".join(r[0] for r in rows[k:])
    short = bbox[2] - rows[k - 1][2][2] > 0.08 * max(bbox[2] - bbox[0], 1)
    # (a first line set larger than the rest, or one holding a drop cap, runs to the edge and on into the next)
    return k if len(head) <= 200 and len(under) >= 60 and re.search(r"[^\W\d_]{3}", head) \
        and (short or re.match(r"\d{1,2}(?:\.\d{1,2})*[.)]?\s", head)) and not re.search(r"[-,;]$", head) \
        and not re.match(r"\s*[a-z]", under) else 0


def _paragraphs(rows, bbox, ocr=False):
    """Split one PDF block's lines into paragraphs: [(y0, size, [line, ...]), ...].

    ponytail: OCR text layers (Internet Archive scans) group lines into blocks that ignore
    paragraphs, so one block can hold the end of one paragraph and the start of the next.
    An indented line after a finished sentence starts a new paragraph, and a short centered
    first line ("Author's Note" over the prose) is its own heading block.
    """
    # ponytail (Jon 11-26, Dark Continents): endnotes set the number and its note as two lines on one
    # baseline ("21" | "Mannoni, Prospero and Caliban, 32-33."); the number read as a page number below
    # and the Notes lost every number. A bare number with words beside it is the note's label.
    if not ocr:
        k, merged = 0, []
        while k < len(rows):
            r = rows[k]
            if k + 1 < len(rows) and re.fullmatch(r"\d{1,3}", r[0].strip()):
                q = rows[k + 1]
                if abs(q[2][1] - r[2][1]) < 2 and 0 <= q[2][0] - r[2][2] < 30 and re.match(r"[^\W\d_]|[‘“\"'(\[]", q[0]):
                    merged.append((f"{r[0].strip()} {q[0]}", max(r[1], q[1]), (r[2][0], r[2][1], q[2][2], q[2][3])))
                    k += 2
                    continue
            merged.append(r)
            k += 1
        rows = merged
    # a page number the OCR layer put in the same block as the last paragraph line
    rows = [r for r in rows if not PAGE_NO.fullmatch(r[0])] or rows
    if not rows:
        return []
    if not ocr and (k := _head_cut(rows, bbox)):
        return _paragraphs(rows[:k], bbox) + _paragraphs(rows[k:], bbox)
    bx0, bx1 = bbox[0], bbox[2]
    bw = max(bx1 - bx0, 1)
    # ponytail (Jon 11-26, Dark Continents): a quoted poem is one block whose lines mostly stop short
    # of its edge; verse lines start lowercase ("vibrate / vibrate you very essence of the dark"), so
    # the carry-on rule below glued 17 lines into one. Such a block is verse: one paragraph, each
    # printed line kept (VERSE_BREAK renders as a line break). Prose lines run to the edge.
    # (only when 2+ short lines go on in lowercase, which wrapped prose never does: its lines fill the
    # measure, and capitalised lines are split apart already. Each line on its own
    # baseline: LaTeX writes a word per line object, "If / you / have". Code listings stay as they were)
    if not ocr and len(rows) >= 4 and not any(r[0].rstrip().endswith("-") for r in rows[:-1]) \
            and all(b[2][1] - a[2][1] > 0.6 * a[1] for a, b in zip(rows, rows[1:])) \
            and not any(CODE_LINE.search(r[0]) for r in rows) \
            and sum(bx1 - a[2][2] > bw * 0.2 and b[0][:1].islower() for a, b in zip(rows, rows[1:])) >= 2 \
            and sum(bx1 - r[2][2] > bw * 0.2 for r in rows[:-1]) >= 0.5 * (len(rows) - 1):
        return [(rows[0][2][1], max(r[1] for r in rows), [VERSE_BREAK.join(r[0].strip() for r in rows)])]
    left = min(r[2][0] for r in rows)
    groups = []
    for k, (txt, size, lb) in enumerate(rows):
        if groups and NOTE_MARK_ONLY.fullmatch(txt.strip()):
            groups[-1][2][-1] = groups[-1][2][-1].rstrip() + txt.strip()  # a raised "†" set as its own line
            continue
        lead, trail = lb[0] - bx0, bx1 - lb[2]
        centered = (k == 0 and len(rows) > 1 and len(txt) < 60 and lead > bw * 0.15
                    and trail > bw * 0.15 and abs(lead - trail) < bw * 0.12
                    and not SENT_END.search(txt))
        new_para = ocr and k > 0 and lb[0] - left > max(8, bw * 0.03) and SENT_END.search(rows[k - 1][0])
        # ponytail: a list or verse set one item per line in one block ("Sadness / Weakness / Confusion",
        # Paramattha 11-21) ran together as one paragraph. In a born-digital block a line that stops well
        # short of the block's edge ended its line on purpose; the next one starts a new paragraph unless
        # it carries on a word or a sentence in lowercase.
        if not ocr and k > 0 and not new_para:
            prev = rows[k - 1]
            new_para = bx1 - prev[2][2] > bw * 0.2 and not prev[0].endswith(("-", "\xad", "\u2010")) and not txt[:1].islower()
        if not groups or new_para or (k == 1 and groups[-1][3]):
            groups.append([lb[1], size, [txt], centered])
        else:
            groups[-1][1] = max(groups[-1][1], size)
            groups[-1][2].append(txt)
    return [(y0, size, lines) for y0, size, lines, _ in groups]


def _heading_first(raw, body):
    """Move a heading the PDF wrote last back to the top of its page.

    ponytail: AO3/Kindle exports store a chapter's first paragraphs before the "Chapter 2"
    block that sits above them, so the opening landed at the end of the previous chapter (the
    first buyer's "formatting at the beginning of the chapters"). Only a trailing run that lies
    wholly above everything before it and holds a heading-size block moves; sorting the whole
    page by y reshuffled footnotes and tables in nonfiction.
    """
    def page_no(b):
        return PAGE_NO.fullmatch("".join(s["text"] for ln in b["lines"] for s in ln["spans"]).strip())
    text = [i for i, b in enumerate(raw) if b.get("type") == 0 and b.get("lines") and not page_no(b)]
    for cut in range(1, len(text)):
        head, tail = text[:cut], text[cut:]
        if max(raw[i]["bbox"][3] for i in tail) > min(raw[i]["bbox"][1] for i in head) + 2:
            continue
        if any(s["size"] >= body * 1.25 for i in tail for ln in raw[i]["lines"] for s in ln["spans"]):
            move = set(tail)
            return [raw[i] for i in tail] + [b for i, b in enumerate(raw) if i not in move]
        return raw
    return raw


def _place_fields(page, raw, body):
    """Filled form fields come last in PDF order and in an auto-sized font, so "Jane Doe" ended
    the page as a heading (reddit 11-05). Move each field block under the line it sits beside
    and set it in body type."""
    rects = [w.rect for w in page.widgets()] if page.first_widget else []
    if not rects:
        return raw

    def in_field(b):
        r = pymupdf.Rect(b["bbox"])
        return b.get("type") == 0 and any(abs(r & w) >= 0.5 * abs(r) for w in rects if abs(r))
    fields = [b for b in raw if in_field(b)]
    out = [b for b in raw if not in_field(b)]
    for f in sorted(fields, key=lambda b: b["bbox"][1]):
        for line in f.get("lines", []):
            for sp in line["spans"]:
                sp["size"] = body
        k = max((j + 1 for j, b in enumerate(out) if b["bbox"][1] <= (f["bbox"][1] + f["bbox"][3]) / 2), default=0)
        out.insert(k, f)
    return out


WORD3 = re.compile(r"[^\W\d_]{3,}")


def _junk_pages(doc) -> set:
    """Pages of an OCR layer whose words mostly appear nowhere else in the book.

    ponytail: Internet Archive scans of handwritten letters, faxes and photos OCR to
    "Gue Sf and ~-hewW muck gar". Real words recur across a book, OCR junk mostly doesn't,
    so the book is its own dictionary and no word list ships (Marcela, Divine Challenge 11-14).
    Those pages go in as pictures, which a reader can still read.
    """
    if len(doc) < 30:
        return set()
    words = {i: [w.lower() for w in WORD3.findall(pg.get_text("text"))] for i, pg in enumerate(doc)}
    df = Counter(w for ws in words.values() for w in set(ws))
    return {i for i, ws in words.items()
            if len(ws) >= 3 and sum(df[w] >= 3 for w in ws) < 0.6 * len(ws)}


IA_NOTICE = re.compile(r"digitized by the internet archive", re.I)
OFFPRINT = re.compile(r"e-?\s*offprint is for personal use only", re.I)
REFS_HEAD = re.compile(r"(references|bibliography|works cited|literature cited|sources)", re.I)


_GRAY = {}


def _page_gray(page):
    """One 72 dpi grayscale render per page, shared by every drop-cap ink test on it."""
    key = (id(page.parent), page.number)
    if key not in _GRAY:
        if len(_GRAY) > 4:
            _GRAY.clear()
        _GRAY[key] = page.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY)
    return _GRAY[key]


def _drop_cap(page, bbox) -> str:
    """The big first letter an OCR text layer left out, read off the page image, or "".

    ponytail: a scanned book with an OCR layer (Ageless Spine, 11-22 corpus) sets each chapter's first
    letter as a two-line drop cap. The layer has no text for it, and Google Drive's OCR loses it too,
    so chapters began "o say that", "ere's a quick start", "an you imagine". The letter sits left of
    the first line. Nothing here checks words: a book may spell anything on purpose (user, 11-23).
    What the picture shows decides: one tall letter shape (a sidebar's frame line is thin, the second
    line beside the same letter sees it cut off at the top), read alone by tesseract from three crops
    in black and white (gray paper made it read nothing), and at least two reads must agree."""
    x0, y0, x1, y1 = bbox
    h = max(6.0, y1 - y0)
    clip = pymupdf.Rect(max(0.0, x0 - 3.2 * h), y0 - 0.4 * h, x0 - 1, y0 + 2.8 * h) & page.rect
    if clip.is_empty or clip.width < h:
        return ""
    try:
        low = _page_gray(page)  # the ink test runs on one cached low-res render of the page
        z = low.width / page.rect.width
        ir = pymupdf.IRect(int(clip.x0 * z), int(clip.y0 * z), int(clip.x1 * z) + 1, int(clip.y1 * z) + 1)
        vals = [low.pixel(x, y)[0] for y in range(max(0, ir.y0), min(low.height, ir.y1))
                for x in range(max(0, ir.x0), min(low.width, ir.x1))]
        dark = sum(1 for v in vals if v < 110)
        if not vals or not 0.03 * len(vals) <= dark <= 0.35 * len(vals):
            return ""  # no ink (the line just starts lowercase) or a photo beside it, not a letter
        pm = page.get_pixmap(dpi=300, clip=clip, colorspace=pymupdf.csGRAY)
        w, ht, px = pm.width, pm.height, pm.samples
        ys = [y for y in range(ht) if any(px[y * w + x] < 128 for x in range(w))]
        xs = [x for x in range(w) if any(px[y * w + x] < 128 for y in range(ht))]
        hp = h * 300 / 72
        if not ys or ys[0] == 0 or ys[-1] - ys[0] < 1.5 * hp or xs[-1] - xs[0] < 0.5 * hp:
            return ""  # not one tall letter: a frame line, a bullet, or the lower half of a letter above
        reads = []
        for bottom in (2.8, 2.2, 1.9):
            c = pymupdf.Rect(clip.x0, clip.y0, clip.x1, y0 + bottom * h) & page.rect
            pm = page.get_pixmap(dpi=300, clip=c, colorspace=pymupdf.csGRAY)
            bw = pymupdf.Pixmap(pymupdf.csGRAY, pm.width, pm.height,
                                bytes(0 if v < 128 else 255 for v in pm.samples), False)
            pad = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, bw.width + 80, bw.height + 80), False)
            pad.clear_with(255)
            bw.set_origin(40, 40)
            pad.copy(bw, bw.irect)
            r = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "10", "-c",
                                "tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ"],
                               input=pad.tobytes("png"), capture_output=True, timeout=20)
            reads.append(r.stdout.decode("utf-8", "ignore").strip())
        best = max(set(reads), key=reads.count)
        return best if re.fullmatch(r"[A-Z]", best) and reads.count(best) >= 2 else ""
    except Exception:
        return ""


def _cap_rows(page, raw=None, xs=None) -> list:
    """[(row index in raw, first row text, letter)] for each block of the page's OCR layer whose
    first line lost its drop cap. ponytail: only a first line that starts lowercase and sits pushed
    in from the page's left edge is worth a look (an archive.org layer starts ~3,000 lines a book
    lowercase, 200 s of renders if all were checked); measured 11-22: drop-cap lines sit 1.7-2.5
    line heights in, 4+ is a caption or a centered line."""
    if page.rotation:
        return []
    raw = raw if raw is not None else page.get_text("dict")["blocks"]
    xs = xs if xs is not None else [ln["bbox"][0] for b in raw if b.get("type") == 0 for ln in b.get("lines", [])]
    margin = sorted(xs)[len(xs) // 4] if xs else 0
    got = []
    for bi, b in enumerate(raw):
        if b.get("type") != 0:
            continue
        rows = _ocr_rows(b)
        if rows and rows[0][0][:1].islower() \
                and 1.4 <= (rows[0][2][0] - margin) / max(6.0, rows[0][2][3] - rows[0][2][1]) <= 3.5:
            cap = _drop_cap(page, rows[0][2])
            if cap:
                got.append((bi, rows[0][0], cap))
    return got


def _ocr_rows(b):
    """An OCR block's lines as visual rows: [(text, size, bbox), ...].

    ponytail: an Internet Archive (LuraDocument) layer stores a justified line as one "line"
    per word or two, and guesses a size per word (4.2 to 11.4pt on one page of body text).
    Read as-is, every word was its own line and any line holding one 11pt word became a
    heading: 954 chapters for a novel (reddit 11-18). Words on the same baseline are one row
    again, sized by the size most of its letters have.
    """
    rows = []  # [x1, y0, y1, [spans], bbox]
    for line in b.get("lines", []):
        spans = [s for s in line["spans"] if s["text"]]
        if not "".join(s["text"] for s in spans).strip():
            continue
        x0, y0, x1, y1 = line["bbox"]
        r = rows[-1] if rows else None
        if r and r[1] <= (y0 + y1) / 2 <= r[2] and x0 >= r[0] - 2:
            if not r[3][-1]["text"].endswith(" ") and not spans[0]["text"].startswith(" "):
                r[3].append({"text": " ", "size": spans[0]["size"], "flags": 0})
            r[3].extend(spans)
            r[0] = max(r[0], x1)
            r[4] = (min(r[4][0], x0), min(r[4][1], y0), max(r[4][2], x1), max(r[4][3], y1))
        else:
            rows.append([x1, y0, y1, list(spans), tuple(line["bbox"])])
    out = []
    for _, _, _, spans, bbox in rows:
        txt = re.sub(r"\s{2,}", " ", "".join(_span_text(s) for s in spans)).strip()
        weights = sorted((s["size"], len(s["text"].strip())) for s in spans if s["text"].strip())
        if not txt or not weights:
            continue
        half, acc, size = sum(w for _, w in weights) / 2, 0, weights[-1][0]
        for sz, w in weights:
            acc += w
            if acc >= half:
                size = sz
                break
        out.append((txt, size, bbox))
    return out


TOC_LINE = re.compile(r"^.*[A-Za-z].*?[\u2002\u2003\u2009 .…]\s*(?:[0-9]{1,3}|[ivxlc]{1,6})[ \t]*$", re.M)


INLINE_PIC_MAX = 400  # AI reads per book; a Greek-heavy classic has ~80 (Adorno, Negative Dialectics)


def _band(a, b) -> bool:
    """Two rects on one printed line."""
    return min(a.y1, b.y1) - max(a.y0, b.y0) > 0.5 * min(a.height, b.height)


def _inline_pics(raw, body) -> list:
    """[(block index, rect)] of pictures set inside a text line: a word in a script the typesetter
    had no font for (Greek in an English book), placed as a tiny image between two text pieces."""
    lines = [pymupdf.Rect(ln["bbox"]) for b in raw if b.get("type") == 0 for ln in b.get("lines", [])
             if "".join(s["text"] for s in ln["spans"]).strip()]
    out = []
    for k, b in enumerate(raw):
        if b.get("type") != 1:
            continue
        r = pymupdf.Rect(b["bbox"])
        if r.is_empty or r.height > body * 1.6 or r.width > body * 15:
            continue
        if any(_band(r, ln) and (abs(ln.x1 - r.x0) < 6 or abs(ln.x0 - r.x1) < 6) for ln in lines):
            out.append((k, r))
    return out


def _read_word_pic(img: bytes) -> str | None:
    """A word set as a picture, read by the vision model in its own script; None on failure."""
    import base64
    prompt = ("This small image is one word or a short phrase printed inside a line of a book, often Greek, "
              "Hebrew or another script. Transcribe it exactly as printed, in its own script with every accent "
              "and breathing mark. Do not translate, transliterate or correct. Output only the text.")
    body = {"model": SHARP_MODEL, "temperature": 0, "reasoning": {"enabled": False}, "max_tokens": 60,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(img).decode()}}]}]}
    try:
        r = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                   {"Authorization": "Bearer " + OPENROUTER_KEY, "Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=60) as resp:
            text = (json.load(resp)["choices"][0]["message"]["content"] or "").strip()
        text = " ".join(text.split())
        return text if 0 < len(text) <= 60 and not AI_NO_TEXT.search(text) else None
    except Exception as e:
        print(f"word pic: {type(e).__name__}: {str(e)[:120]}", flush=True)
        return None


def _word_pic_texts(doc, body) -> dict:
    """{(page, x0, y0): text} for every inline word picture in a born-digital book."""
    todo = []
    for i, page in enumerate(doc):
        if not page.get_images():
            continue
        raw = page.get_text("dict")["blocks"]
        for _, r in _inline_pics(raw, body):
            todo.append((i, r))
    read = _read_word_pic  # (test_regression.py swaps in a fake reader; no key needed then)
    if not todo or not (OPENROUTER_KEY or read.__name__ != "_read_word_pic"):
        return {}
    todo = todo[:INLINE_PIC_MAX]
    shots = [(i, r, doc[i].get_pixmap(dpi=300, clip=r + (0, -1, 0, 1)).tobytes("png")) for i, r in todo]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(SHARP_THREADS) as ex:
        reads = list(ex.map(lambda t: read(t[2]), shots))
    return {(i, round(r.x0), round(r.y0)): t for (i, r, _), t in zip(shots, reads) if t}


def _join_word_pics(i, raw, body, texts: dict) -> list:
    """Put inline word pictures back into their line as text and rejoin the text blocks they cut.

    ponytail (Jon 12-01, Adorno, Negative Dialectics): the Routledge e-book sets each Greek word as
    a tiny picture; PyMuPDF cut the paragraph into a new block at every one, so "Ratio is not merely
    [συναγωγή], an ascent ..." came out as two paragraphs with the word gone ("text shifted around").
    """
    pics = _inline_pics(raw, body)
    if not pics:
        return raw
    parent = list(range(len(raw)))

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    for k, r in pics:
        for j, b in enumerate(raw):
            if b.get("type") == 0 and any(_band(r, pymupdf.Rect(ln["bbox"])) for ln in b.get("lines", [])):
                parent[find(j)] = find(k)
    groups = {}
    for k in range(len(raw)):
        groups.setdefault(find(k), []).append(k)
    picset = {k for k, _ in pics}
    out, done = [], set()
    for k, b in enumerate(raw):
        if k in done:
            continue
        g = groups[find(k)]
        if len(g) == 1 and k not in picset:
            out.append(b)
            continue
        done.update(g)
        lines = [ln for j in g if raw[j].get("type") == 0 for ln in raw[j].get("lines", [])]
        if not lines:
            continue  # a lone picture with no text block: leave it to the figure code (dropped as tiny)
        tmpl = lines[0]["spans"][0]
        for j in g:
            if j in picset:
                r = pymupdf.Rect(raw[j]["bbox"])
                word = texts.get((i, round(r.x0), round(r.y0)), "")
                sp = dict(tmpl, text=word, bbox=tuple(r), origin=(r.x0, r.y1))
                lines.append({"bbox": tuple(r), "spans": [sp], "wmode": 0, "dir": (1.0, 0.0)})
        bands = []
        for ln in sorted(lines, key=lambda ln: ln["bbox"][1]):
            lr = pymupdf.Rect(ln["bbox"])
            for bd in bands:
                if _band(bd[0], lr):
                    bd[0] |= lr
                    bd[1].append(ln)
                    break
            else:
                bands.append([lr, [ln]])
        merged = []
        for r, lns in bands:
            spans = sorted((s for ln in lns for s in ln["spans"]), key=lambda s: s["bbox"][0])
            spans = [s for s in spans if s["text"]]
            for j in range(1, len(spans)):  # "BEING" + picture "θέσει": a gap on the line is a space
                a, b = spans[j - 1], spans[j]
                if b["bbox"][0] - a["bbox"][2] > 2 and not a["text"][-1:].isspace() \
                        and not b["text"][:1].isspace() and b["text"][:1] not in ",.;:)]—’”":
                    spans[j] = dict(b, text=" " + b["text"])
            if spans:
                merged.append({"bbox": tuple(r), "spans": spans, "wmode": 0, "dir": (1.0, 0.0)})
        bb = pymupdf.Rect(merged[0]["bbox"])
        for ln in merged[1:]:
            bb |= pymupdf.Rect(ln["bbox"])
        out.append({"type": 0, "number": raw[g[0]].get("number", k), "bbox": tuple(bb), "lines": merged})
    return out


def _toc_like(text: str) -> bool:
    """A printed contents (or tab-set copyright) page: most of its lines end in a page number or hold a tab.

    ponytail: 5 such lines alone dropped whole prose pages ("under 65 $15,750" in a tax table,
    5 tabs on a report page): IRS Pub 501 p2 and Fed FSR p5/p10 vanished (bench31, 12-07).
    Real contents pages run 58-83% such lines, the prose pages 2-13%.
    """
    lines = [l for l in text.splitlines() if l.strip()]
    hits = max(len(TOC_LINE.findall(text)), sum("\t" in l for l in lines))
    return hits >= 5 and hits >= 0.3 * len(lines)


def _blocks(doc):
    """Yield (page_no, y0, size, text) per text block, lines joined into one paragraph.

    ponytail: a visual line is not a paragraph. One wrapped paragraph came out as one
    <p> per line, which is exactly the "break paragraphs weird" complaint. PDF blocks
    are the paragraph unit, so join inside the block. Figure pages yield one extra block
    with size -1 and a (PNG bytes, caption) tuple as text.
    """
    body = _body_size(doc)
    ocr = _ocr_layer(doc)
    ligmap = _lig_map(doc)
    junk = _junk_pages(doc) if ocr else set()
    known = Counter(w.lower() for pg in doc for w in WORD3.findall(pg.get_text("text"))) if ocr else None
    # ponytail: a publisher's e-offprint (Springer) opens with a cover and a copyright notice
    # page before the article repeats its own title; they came out as two junk chapters.
    skip = max((k for k in range(min(3, len(doc))) if OFFPRINT.search(doc[k].get_text("text"))), default=-1)
    in_refs, ref = False, None  # inside a reference list: [page, y, size, lines] of the open entry
    one_line = set()  # (page, y) of paragraphs that are a single printed line (Jon 12-11: line-per-block PDFs)
    try:
        doc._one_line = one_line
    except AttributeError:
        pass
    # ponytail (12-12, Thinking, Fast and Slow + Pro Git): a line at the top of the next page (inside the 60 pt
    # head band) came out before the entry still open from the page above, so "Pull Request #3 and Issue
    # #3..." landed after the next page's first line and "and endless patience." moved into Notes. Such
    # lines wait here until the open entry is out
    after_ref = []
    open_table = None  # a table that reaches the foot of the page may go on at the top of the next
    # ponytail: a printed contents page ("THE BODY<tab>19") points at page numbers an e-book does not
    # have; with a bookmark outline the EPUB's own contents replaces it (Paramattha 11-21, 4 pages)
    # ponytail: Bloomsbury sets "Filters\u2002 108" with an en space, not a tab: 3 tabs a page, the
    # contents came out as chapters and the copyright page (8 tabs) was the only page dropped (11-24)
    toc_pages = {k for k in range(min(15, len(doc))) if _toc_like(doc[k].get_text("text"))} \
        if not ocr and _bookmarks(doc) else set()
    if not ocr and toc_pages is not None:
        toc_pages |= getattr(doc, "_printed_contents", set())  # its entries are now the EPUB's contents
    # cached on the doc: a credit key runs _text_blocks once to price the book and once to convert it
    # (Ali 12-18) a margin logo ("ECG" / "IP" on 22 pages) and the 9pt labels of a trace no box holds
    # ("V1", "II", "R") came out as one-word paragraphs. A block of a few capitals is a label when it is
    # smaller than the text or the book prints it alone on 8+ pages
    lone = Counter() if ocr else Counter(
        t for pg in doc for b in pg.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]
        if 0 < len(t := " ".join("".join(sp["text"] for sp in ln["spans"]).strip() for ln in b.get("lines", [])).strip()) <= 4)
    word_pics = {} if ocr else getattr(doc, "_word_pics", None)
    if word_pics is None:
        word_pics = _word_pic_texts(doc, body)
        try:
            doc._word_pics = word_pics
        except AttributeError:
            pass
    poems = {} if ocr else verse_.plan(doc, body)
    try:
        doc._verse_top = poems.get("top", 0)
    except AttributeError:
        pass
    for i, page in enumerate(doc):
        if i <= skip or i in toc_pages:
            continue
        if ocr and (i in junk or (i == 0 and len(page.get_text("text").split()) < 40)):
            if IA_NOTICE.search(page.get_text("text")):
                continue  # the archive's own "Digitized by" page, not the book
            # cover and handwritten/fax pages: the picture, not their OCR junk
            pm = page.get_pixmap(matrix=pymupdf.Matrix(2, 2))
            yield i, 0.0, -1.0, (_fig_bytes(pm), "")
            continue
        raw = page.get_text("dict")["blocks"]
        zcache = {}
        if not ocr:
            raw = _join_word_pics(i, raw, body, word_pics)
        raw = _place_fields(page, raw, body)
        if not page.rotation:
            raw = _heading_first(raw, body)
        for b in raw:
            for line in b.get("lines", []):
                _fix_line(line, ligmap)
                if not ocr:
                    _unspace(page, line)
                    _hyphen_zero_space(page, line, zcache)
                if not ocr:
                    for sp in line["spans"]:
                        _fix_math_span(sp)
            if not ocr:
                _merge_bands(b)
        figs = []
        texty = not ocr and len(page.get_text("text").strip()) > 200  # a real text layer, not a bare scan
        # ponytail (Snail 12-17): a captioned table goes out as a table (tables.py), its lines out of the prose
        grids = []
        if texty and not page.rotation:
            try:
                grids = tables_.find(page, body, open_table, MATH_FONT)
            except Exception as e:  # a table bug never costs the reader the page
                print(f"tables: {type(e).__name__}: {str(e)[:120]}", flush=True)
        open_table = next((t for t in grids[::-1] if t.last), None)
        if grids:
            raw = tables_.take_lines(raw, grids)
        if i in poems.get("pages", ()):
            raw = verse_.merge(raw, body, poems)
        eq_rects = [] if not texty or page.rotation else [e[0] for e in _equations(raw, page.rect.height)]
        tables = _table_rects(page, raw, body, eq_rects) if texty and not page.rotation else []
        frs = [fr for fr in _figure_rects(page, raw, body, small=texty) if not any(t.contains(fr) for t in tables)]
        boxed = _boxed_figs(page, raw, body) if texty and not page.rotation else []
        taken = [t.box for t in grids]  # the same area as a picture would show the table twice
        for fr in sorted([x for x in frs + tables if not any((x & t).get_area() > 0.3 * min(x.get_area(), t.get_area()) for t in taken)]
                         + taken, key=lambda r: (r.y0, r.x0)):
            fp = _page_rect(page, fr)
            grid = next((t for t in grids if t.box is fr), None)
            cap, cap_page = (grid.caption, None) if grid else _fig_caption(page, raw, fp)
            figs.append({"r": fr, "page": fp, "cap": cap, "cap_page": cap_page, "done": False, "html": grid.html if grid else "",
                         "boxed": any(fr == b for b in boxed)})
        fig = figs[0]["r"] if figs else None
        xs = [ln["bbox"][0] for b in raw if b.get("type") == 0 for ln in b.get("lines", [])]
        caps = {bi: c for bi, _, c in _cap_rows(page, raw, xs)} if ocr else {}
        photos = _scan_photos(page, raw, known) if ocr and not fig and not page.rotation else []
        photo_rects = list(photos)
        eqs = [] if ocr or page.rotation else _equations(raw, page.rect.height)
        eqs = [e for e in eqs if not any(e[0].intersects(f["r"]) for f in figs)]  # labels stay in the figure
        eq_blocks = {k for _, ks in eqs for k in ks}
        eq_todo = sorted(eqs, key=lambda e: (e[0].y0, e[0].x0))
        notes_in = _box_notes(page, raw, figs) if boxed else {}
        for bi, b in enumerate(raw):
            while photos and photos[0].y0 <= b["bbox"][1]:
                ph = photos.pop(0)
                yield i, ph.y0, -1.0, (_fig_bytes(page.get_pixmap(dpi=SCAN_FIG_DPI, clip=ph)), "")
            if bi in eq_blocks:
                hit = next((e for e in eq_todo if bi in e[1]), None)
                if hit:  # the equation goes out where its first block was
                    eq_todo.remove(hit)
                    yield i, hit[0].y0, -1.0, _eq_image(page, hit[0], body)
                continue
            if photo_rects and b.get("type") == 0 and any(
                    p.contains(pymupdf.Point((b["bbox"][0] + b["bbox"][2]) / 2, (b["bbox"][1] + b["bbox"][3]) / 2))
                    for p in photo_rects) and not _wordy_line(
                    " ".join(s["text"] for ln in b.get("lines", []) for s in ln["spans"]), known):
                continue  # OCR read the photo itself as letters
            for f in figs:
                if not f["done"] and b["bbox"][1] > f["r"].y1:
                    yield i, f["r"].y0, -1.0, (f["html"].encode() or _fig_bytes(page.get_pixmap(
                        matrix=pymupdf.Matrix(FIG_SCALE, FIG_SCALE), clip=f["page"])), f["cap"])
                    f["done"] = True
            f = notes_in.get(bi)
            if f is not None and not f["done"]:  # the picture first, then its notes as text
                yield i, f["r"].y0, -1.0, (_fig_bytes(page.get_pixmap(
                    matrix=pymupdf.Matrix(FIG_SCALE, FIG_SCALE), clip=f["page"])), f["cap"])
                f["done"] = True
            if figs and f is None:
                r = pymupdf.Rect(b["bbox"])
                center = pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)
                center = center * page.rotation_matrix if page.rotation else center
                if any(f["page"].contains(center) or (f["cap_page"] and f["cap_page"].contains(center))
                       for f in figs):
                    continue  # labels and caption are baked into the figure or its figcaption
            if b.get("type") != 0:
                continue
            if "verse" in b:
                yield i, b["bbox"][1], round(b["size"], 1), b["verse"]
                continue
            rows = _ocr_rows(b) if ocr else []
            cap = caps.get(bi, "") if ocr and rows else ""
            if cap:
                rows[0] = (cap + rows[0][0], rows[0][1], rows[0][2])
                _dc_note(rows[0][0])
            for line in [] if ocr else b.get("lines", []):
                txt = "".join(_span_text(s) for s in line["spans"]).strip()
                if txt:
                    rows.append((txt, _line_size(line), line["bbox"]))
            if not rows:
                continue
            label = " ".join(r[0] for r in rows).strip()
            if not ocr and len(rows) <= 2 and 0 < len(label) <= 4 and not re.search(r"[a-z]", label) \
                    and not label.isdigit() and re.search(r"[A-Z]", label) \
                    and (max(r[1] for r in rows) < body * 0.95 or lone[label] >= 8):
                continue
            edge = b["bbox"][3] < 60 or b["bbox"][1] > page.rect.height - 60  # running head/foot
            if in_refs and not ocr and not edge:
                if max(r[1] for r in rows) >= body * 1.12:
                    in_refs = False  # the next section's heading ends the list
                elif not re.match(r"\d{1,3}\s", rows[0][0]):  # "12 A note" is a footnote, not an entry
                    # ponytail: a reference list's PDF blocks cut entries anywhere (reddit 11-16,
                    # Springer paper): one block ended mid-entry, the next held two. Entries hang:
                    # first line at the column edge, the rest indented. Split on that instead.
                    for txt, size, lb in rows:
                        left = min((x for x in xs if lb[0] - 30 <= x <= lb[0]), default=lb[0])
                        if ref is None or lb[0] - left < 4:
                            if ref:
                                yield ref[0], ref[1], round(ref[2], 1), _join(ref[3])
                                yield from after_ref
                                after_ref = []
                            ref = [i, lb[1], size, [txt]]
                        else:
                            ref[2] = max(ref[2], size)
                            ref[3].append(txt)
                    continue
            if ref and not edge:
                yield ref[0], ref[1], round(ref[2], 1), _join(ref[3])
                yield from after_ref
                ref, after_ref = None, []
            for y0, size, lines in _paragraphs(rows, b["bbox"], ocr):
                if len(lines) == 1:
                    one_line.add((i, round(y0, 1)))
                if ref and edge:
                    after_ref.append((i, y0, round(size, 1), _join(lines)))
                else:
                    yield i, y0, round(size, 1), _join(lines)
            if REFS_HEAD.fullmatch(" ".join(r[0] for r in rows)):
                in_refs = True
            # ponytail (Jon 11-26): a back-of-book index hangs like a reference list (a wrapped entry
            # goes on indented) and its lines fill a narrow column, so whole columns ran together
            elif re.fullmatch(r"index", " ".join(r[0] for r in rows).strip(), re.I) and i >= len(doc) * 0.6:
                in_refs = True
        for f in figs:
            if not f["done"]:
                yield i, f["r"].y0, -1.0, (f["html"].encode() or _fig_bytes(page.get_pixmap(
                    matrix=pymupdf.Matrix(FIG_SCALE, FIG_SCALE), clip=f["page"])), f["cap"])
        for ph in photos:
            yield i, ph.y0, -1.0, (_fig_bytes(page.get_pixmap(dpi=SCAN_FIG_DPI, clip=ph)), "")
    if ref:
        yield ref[0], ref[1], round(ref[2], 1), _join(ref[3])
    yield from after_ref

def _suspect(chapters, pages: int) -> str:
    """Why this book's structure looks broken, or "" when it looks fine.

    ponytail: two r/ebooks readers (11-14 memoir, 207 chapters; 11-18 novel, 954 chapters)
    reported books that a glance would call broken. Most readers never write, so log the
    obvious cases and count them on /stats; if many come from real readers, an AI pass for
    those books only is worth paying for. A log line only, nothing changes for the reader.
    """
    n = len(chapters)
    if n > max(40, pages / 4):
        return "chapters"
    words = sum(len(t.split()) for ch in chapters for k, t in ch if k == "p" and isinstance(t, str))
    if n > 20 and words / n < 150:
        return "tiny-chapters"
    return ""


def suspect_rebuild(doc, read=None, key: str = ""):
    """Chapters for a broken-looking text book, rebuilt from the page pictures by the AI reader
    (the same pass a scan with an old text layer gets), or None when the read fails.

    ponytail (P-suspect-ai-pass, user yes 12-09): 21 readers in 14 days got a `suspect` book
    (hundreds of chapters, chapters of a sentence), 0 complained, 0 paid. Buyers are the ones who
    would write in, so paid books only; ~$0.0015 a page, inside the AI_DAY_PAGES budget."""
    lang = doc_lang(doc)
    # ponytail (12-12): the key goes along so the rebuild counts against its AI_KEY_PAGES; without it a
    # $9 Holiday pass had an 865-page book re-read in full (12-11) outside the cap. Past the cap Drive reads
    thumbs = {}
    pics = layer_pics(doc)
    pages = layer_scan_pages(doc, lang, drive=read, thumbs=thumbs, pics=pics) if read else \
        layer_scan_pages(doc, lang, key, paid=True, thumbs=thumbs, pics=pics)
    texts = [t for t, _ in pages or []]
    if not texts or not ocr_ok(texts):
        return None
    figs = _scan_figures(doc, pages, pics)
    return ocr_chapters(_place_pics(doc, _exhibits(doc, texts, figs, pics, thumbs), figs, pics), figs, pdf_toc(doc),
                        pdf_subs(doc))


def _bm_norm(t: str) -> str:
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFC", t or "").lower())


def _rows(page, cols: bool = False) -> list[str]:
    """The page's printed lines, one string per baseline: a LaTeX contents row is 4 lines in the PDF
    ("1.5" | "Values and types" | ". . . ." | "4"), and reading them as one row makes it an entry.

    cols: a page set in two columns gives the left column's rows, then the right one's.
    (Ali 12-20, Pre-Rotation Book) chapters 1-9 left and 10-13 right, read across: "Chapter 10" came
    second, the page numbers went back down and the contents was thrown away."""
    rows = {}
    try:
        blocks = page.get_text("dict")["blocks"]
    except Exception:
        return []
    mid = page.rect.width / 2
    lines = [(ln["bbox"], "".join(sp["text"] for sp in ln["spans"]).strip()) for b in blocks for ln in b.get("lines", [])]
    lines = [(bb, t) for bb, t in lines if t]
    left = [x for x in lines if x[0][0] < mid and x[0][2] <= mid + 40]
    right = [x for x in lines if x[0][0] >= mid - 10]
    if cols and len(left) >= 3 and len(right) >= 3 and len(left) + len(right) == len(lines):
        return _rows_of(left) + _rows_of(right)
    return _rows_of(lines)


def _rows_of(lines) -> list[str]:
    rows = {}
    for bb, t in lines:
        rows.setdefault(round(bb[3] / 3), []).append((bb[0], t))
    return [" ".join(t for _, t in sorted(v)) for _, v in sorted(rows.items())]


def _roman(r: str) -> int:
    """"IV" -> 4."""
    v = {"i": 1, "v": 5, "x": 10, "l": 50}
    r = r.lower()
    return sum(-v[a] if i + 1 < len(r) and v[a] < v[r[i + 1]] else v[a] for i, a in enumerate(r))


# "onE Toward a Leaky Sense of Self", "two Always More Than One", "1 For a Pragmatics": the chapter's number
# set before its title on the chapter's own page (squashed)
NUM_WORD = re.compile(r"(?:chapter|part)?(?:\d{1,2}|[ivxl]{1,6}|one|two|three|four|five|six|seven|eight|nine|ten|"
                      r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)")


ROW_PAGE = re.compile(r"^(.*?[^\s.\u00b7\u2026])[\s.\u00b7\u2026\u2002\u2003]+(\d{1,4}|[ivxlc]{1,7})$")
ROW_NUM = re.compile(r"^(\d{1,3})[.)]?\s+(?=\S*[^\W\d_])")
ROW_PART = re.compile(r"^(part|book|section)\s+([ivxl]{1,6}|\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\b[.:]?\s*(.*)$", re.I)
ROW_LIST = re.compile(r"^(?:(?:list\s+of\s+)?(?:maps|figures|tables|plates|illustrations)(?:[\s,]+(?:and\s+)?)?)+$", re.I)


def _paged_outline(doc, cpages: set, cols: bool = False) -> list:
    """[(1, title, page index)] from a printed contents page by its page numbers.

    ponytail (Snail 12-17, The Complete History of the Black Death, 1,058 pages): looking each title up in
    order found nothing, so 397 headings lay flat in the contents. Two chapters are both called "Italy",
    the lists of maps and tables that follow looked like 24 chapters more, and long titles go on in the row
    under their page number. The numbers say it all: printed page + a constant = PDF page. The constant is
    the one most titles agree on, each read at the top of its own page."""
    rows = [r for i in sorted(cpages) for r in _rows(doc[i], cols)]
    items, last = [], 0  # [number, title, folio, rows after it, part label]
    for r in rows:
        r = re.sub(r"\s+", " ", r).strip()
        if _contents_head(r) or re.fullmatch(r"\d{1,4}|[ivxlc]{1,7}", r) or not any(c.isalpha() for c in r):
            continue
        if ROW_LIST.match(r) and items:
            break  # the lists of maps, figures, tables after the chapters
        m, part = ROW_PAGE.match(r), ROW_PART.match(r)
        body, folio = (m.group(1), m.group(2)) if m else (r, "")
        if folio.isdigit():
            if int(folio) < last:
                break  # the numbering starts again: another list
            last = int(folio)
        n = ROW_NUM.match(body)
        if part:
            items.append(["", ROW_PART.match(body).group(3), folio, [], f"{part.group(1).capitalize()} {part.group(2)}"])
        elif folio:
            items.append([n.group(1) if n else "", body[n.end():] if n else body, folio, [], ""])
        elif items:
            items[-1][3].append(r)
    paged = [x for x in items if x[2].isdigit()]
    if len(paged) < 5:
        return []
    n, tops = len(doc), {}

    def top(q):
        if q not in tops:
            tops[q] = _squash(" ".join(_rows(doc[q])[:9])) if 0 <= q < n else ""
        return tops[q]

    after = max(cpages) + 1
    long = [(int(x[2]), _squash(x[1])) for x in paged if len(_squash(x[1])) >= 8]
    votes = Counter(q - f for f, key in long for q in range(max(after, f - 5), min(n, f + 80)) if key in top(q))
    if not votes:
        return []
    off, hits = votes.most_common(1)[0]
    if hits < 4 or hits < 0.6 * len(long):
        return []
    out, floor = [], after
    first = next(int(x[2]) for x in paged) + off
    # (Ali 12-20, Pre-Rotation Book) every title is followed by its authors' names: a page that prints the
    # title alone says so, and when most do, the rows under a title are bylines in the others too
    alone = sum(1 for x in paged if x[3] and len(_squash(x[1])) >= 8 and _squash(x[1]) in top(int(x[2]) + off)
                and _squash(" ".join([x[1]] + x[3])) not in top(int(x[2]) + off))
    bylines = alone >= 3 and alone >= 0.5 * sum(1 for x in paged if x[3])
    for k, (num, title, folio, tail, part) in enumerate(items):
        if tail and not part:  # the rows under it finish its title, or open the next one's
            whole = " ".join([title] + tail)
            nxt = items[k + 1] if k + 1 < len(items) else None
            q = int(folio) + off if folio.isdigit() else -1
            # (Ali 12-20, Pre-Rotation Book) each chapter's authors are listed under it, and the next title's
            # first line ("Chapter 13: Hospital Administration,") sits under the last author: the title's start
            # goes to the next entry, the bylines go
            cut = next((j for j in range(len(tail)) if nxt and nxt[2].isdigit()
                        and _squash(" ".join(tail[j:] + [nxt[1]])) in top(int(nxt[2]) + off)), None)
            if _squash(whole) in top(q):
                title = whole
            elif cut is not None:
                nxt[1] = " ".join(tail[cut:] + [nxt[1]])
                if cut and _squash(" ".join([title] + tail[:cut])) in top(q):
                    title = " ".join([title] + tail[:cut])
            elif not (bylines or len(_squash(title)) >= 8 and _squash(title) in top(q)):
                title = whole
        title = re.sub(r"(\w)- (?=[a-z])", r"\1", title).strip()
        m = None if num or part else ROW_NUM.match(title)
        if m:
            num, title = m.group(1), title[m.end():]
        if folio.isdigit():
            q = int(folio) + off
            # (Ali 12-20) "IV Fluids....189" while its opening page is printed 188: the page before has the title
            bare = _squash(re.sub(r"^(?:chapter|part)\s+\w+[:.]?\s*", "", title, flags=re.I))
            if len(bare) >= 6 and floor < q - 1 and 0 < q < n and bare in top(q - 1) \
                    and (bare not in top(q) or re.match(r"(?:chapter|part)\d", top(q - 1)) and not re.match(r"(?:chapter|part)\d", top(q))):
                q -= 1
        elif part:
            title = " ".join([title] + tail).strip()
            nxt = next((int(x[2]) + off for x in items[k + 1:] if x[2].isdigit()), n)
            label = _squash(part)
            q = next((p for p in range(min(nxt, n - 1), floor - 1, -1) if label in {_squash(x) for x in _rows(doc[p])[:3]}), None)
        else:
            q = next((p for p in range(floor, max(floor, first)) if _squash(title) in
                      {_squash(" ".join(_rows(doc[p])[:c])) for c in (1, 2, 3)}), None)
        if q is None or not floor <= q < n:
            continue
        name = f"{part}. {title}" if part and title else part or (f"{num}. {title}" if num else title)
        out.append((1, name, q))
        floor = q
    # (Ali 12-20, Chest X-ray Made Easy) "1.1 Basic interpretation is easy" sits under "1. How to look at a
    # chest X-ray"; an unnumbered row right after a numbered chapter ("The widened mediastinum") is its section
    if sum(bool(re.match(r"\d{1,3}\.\d{1,3}\s", t)) for _, t, _ in out) >= 5:
        lv = []
        for k, (_, t, q) in enumerate(out):
            sub = bool(re.match(r"\d{1,3}\.\d{1,3}\s", t)) or (
                k and not re.match(r"\d", t) and re.match(r"\d{1,3}\.\s", out[k - 1][1]) is not None
                and k + 1 < len(out) and not re.match(r"\d{1,3}\.\d", out[k + 1][1]) and t.lower() != "index")
            lv.append((2 if sub else 1, t, q))
        out = lv
    return out if len(out) >= 5 and len(out) >= 0.7 * len(items) else []


def _printed_outline(doc) -> list:
    """[(1, title, page index)] read off the book's printed contents page, for a PDF with no outline.

    ponytail (r/ebooks 12-12, anotherlevl): with no bookmarks the chapters were guessed from type
    size, the contents list matched nothing the book printed, the printed contents stayed in as dead
    text, and a chapter title alone at the top of its page was dropped as a running head. The book's
    own contents page says what the chapters are: each entry is found, in order, as a line near the
    top of a page after the contents, and that line becomes the chapter (like a bookmark)."""
    cached = getattr(doc, "_printed_toc", None)
    if cached is not None:
        return cached
    out, cpages = [], set()
    n = len(doc)
    try:
        front = min(n, _front(range(n)) + 3)
        pages = ["\n\n".join(_rows(doc[i])) for i in range(front)]
        entries = _contents_entries(pages)
        cpages = _contents_pages(pages) if entries else set()
    except Exception:
        entries = []
    if entries and cpages:
        tops, firsts = {}, {}

        def top(q):
            if q not in tops:
                r = [_squash(x) for x in _rows(doc[q])[:8]]
                # a title over two lines, or three ("Me Lo Dijo un Pajarito:" / "Neurodiversity, Black Life, and" / ...)
                tops[q] = set(r) | {a + b for a, b in zip(r, r[1:])} | {a + b + c for a, b, c in zip(r, r[1:], r[2:])}
            return tops[q]

        def first(q):
            if q not in firsts:
                firsts[q] = {_squash(x) for x in _rows(doc[q])[:3]}
            return firsts[q]

        start = max(cpages) + 1
        skip, skip_ok = set(), set()
        for key, title in entries:
            # "Preface v", "List of Figures page viii", "Acknowledgements\u2002 ix": the folio stays on a text-layer row
            title = re.sub(r"[\s\u2002\u2003]+(?:page\s+)?(?:[ivxlcdm]{1,7}|\d{1,4})$", "", title, flags=re.I).strip()
            # (Jon 12-15, Always More Than One) "interlude || When Movement Dances": the bars are the book's dash
            title = re.sub(r"\s*\|\|\s*", "\u2014", title)
            key = _squash(title)
            if len(key) < 4:
                continue
            # "PrEluDE By Brian MassuMi": its page prints the byline and "Prelude" on rows of their own
            by = re.match(r"(.{4,}?)\s+[Bb]y\s+(?!The\b|A\b|An\b)[A-Z][\w.]*\s+[A-Z]\w*$", title)
            key = _squash(by.group(1)) if by else key
            byname = _squash(re.sub(r"^\s+[Bb]y\s+", "", title[by.end(1):])) if by else ""
            lvl = 2 if re.match(r"\d{1,3}\.\d{1,3}\b", title) else 1  # "1.1 What is a program?" sits under chapter 1
            # ponytail (anotherlevl 12-12): contents "Part I. Two Systems", its page "Part 1" (title on the next page)
            m = re.match(r"part\s+([ivxl]{1,6}|\d{1,2})\b", title, re.I)
            alt = m and "part" + str(_roman(m.group(1)) if not m.group(1).isdigit() else int(m.group(1)))
            for q in range(start, n):
                if q in skip or q not in skip_ok and _toc_like(doc[q].get_text("text")):
                    skip.add(q)  # a contents page past the ones found ("Index" there opened a chapter, Think Stats)
                    continue
                skip_ok.add(q)
                # a short title ("Index", "Notes") counts only as one of the first rows: "...Well-Being Index)."
                # ended a note line 8 rows down and opened the index 27 pages early (anotherlevl 12-12)
                if byname and (byname + key in first(q) or key + byname in first(q)):  # "Brian MassuMi Prelude", one row
                    out.append((lvl, title, q))
                    start = q
                    break
                if len(key) <= 8 and key not in first(q):
                    pass
                elif key in top(q) or alt and alt in top(q) or any(len(key) >= 10 and t.startswith(key) and len(t) <= len(key) + 12
                                        for t in top(q)) \
                        or any(len(key) >= 8 and t.endswith(key) and NUM_WORD.fullmatch(t[:-len(key)]) for t in top(q)):
                    start = q
                    # "Part 5" alone, its title "Two Selves" alone on the next page, and chapter 35 "Two Selves"
                    # on the page after: the part sits on the title's page, the chapters start after it
                    rest = alt and _squash(re.sub(r"^part\s+\w+[.:]?\s*", "", title, flags=re.I))
                    if rest and q + 1 < n and _rows(doc[q + 1])[:1] and _squash(_rows(doc[q + 1])[0]) == rest:
                        q, start = q + 1, q + 2
                    out.append((lvl, re.sub(r"^\d{1,3}\.\d{1,3}\.?\s*", "", title) if lvl == 2 else title, q))
                    break
        # (Jon 12-15) a small-caps font gives "acknowlEDgMEnts", "BiBliograPhy", "notEs": when several titles
        # have a capital inside a lowercase word, those words are set right ("Acknowledgments")
        flip = re.compile(r"\b\w*[a-z][A-Z]\w*\b")
        if sum(bool(flip.search(t)) for _, t, _ in out) >= 3:
            out = [(lv, flip.sub(lambda m: m.group(0).capitalize(), t), q) for lv, t, q in out]
        # half the entries found, in order, or it is not this book's contents (an index, a list of plates)
        if len(out) < 3 or len(out) * 2 < len(entries):
            out = []
    if cpages:
        # (Ali 12-20, Chest X-ray Made Easy) each chapter opens with its own short contents ("1.2 Technical
        # quality . . . 4"), so the titles were found there, on the chapter's first page, and chapter 4 not at
        # all. When the printed page numbers place the entries somewhere else, the page numbers win
        try:
            paged = _paged_outline(doc, cpages) or _paged_outline(doc, cpages, cols=True)
        except Exception as e:
            print(f"_paged_outline: {type(e).__name__}: {str(e)[:120]}", flush=True)
            paged = []
        if paged and (not out or len({q for _, _, q in out} & {q for _, _, q in paged}) < 0.8 * len({q for _, _, q in paged})):
            out = paged
    try:
        doc._printed_toc = out
        doc._printed_contents = cpages if out else set()
    except AttributeError:
        pass
    return out


def _bookmarks(doc) -> dict:
    """All PDF bookmark levels as {page index: [[level, title, norm, used], ...]}; {} when none.

    ponytail: Pages, Word and InDesign exports carry the author's own outline. Paramattha (11-21)
    set its 86 sub-headings at 13pt on 12pt body, under the size cut, so they came out as plain
    paragraphs and the contents listed 12 of 110 entries. The outline says which lines are headings.
    """
    try:
        toc = [(lvl, " ".join(_clean(t).split()), p - 1) for lvl, t, p, *_ in doc.get_toc() if t.strip() and p >= 1]
    except Exception:
        toc = []
    # ponytail (Jon 12-11, In the Break): the index's letters "A" ... "W" are 23 of 43 bookmarks, and the rule
    # below threw the whole outline away (7 sections lost, the rest guessed). A letter alone is index navigation
    toc = [x for x in toc if not re.fullmatch(r"[A-Z](?:\s*[-\u2013]\s*[A-Z])?", x[1])] or toc
    pages = Counter(p for _, _, p in toc)
    # a bookmark per page ("1", "2", scan page lists) is navigation, not a heading outline
    if not toc or len(pages) > max(30, len(doc) * 0.8) or sum(len(_bm_norm(t)) <= 3 for _, t, _ in toc) > len(toc) / 2:
        toc = _printed_outline(doc)
        if not toc:
            return {}
    out = {}
    for lvl, t, p in toc:
        out.setdefault(p, []).append([min(lvl, 3), t, _bm_norm(t), False, _bm_head(t)])
    return out


BLANK_PAGE = re.compile(r"(?:this\s+page\s+(?:is\s+|has\s+been\s+)?(?:intentionally|deliberately)\s+(?:left\s+)?blank"
                        r"|\[?\s*intentionally\s+(?:left\s+)?blank\s*\]?)\.?", re.I)
BM_FRONT = re.compile(r"(?:book)?cover|(?:half)?title(?:page)?|(?:tableof)?contents|copyright")
BM_LABEL = re.compile(r"^(?:(?:part|chapter|book)\s+[\w]+[.:]?\s+|\d{1,3}[.)]\s+)", re.I)


def _bm_head(title: str) -> str:
    """The title a page prints big, from a bookmark that also holds the label and subtitle:
    "1. On Good Authority: Anna Freud, ..." -> "ongoodauthority", "Part I. Democracy's Children"
    -> "democracyschildren". ponytail (Jon 11-26, The Political Clinic): the page sets the title, the
    subtitle and "CHAPTER ONE" as separate blocks, none of them the whole bookmark, so 10 of 16
    bookmarks never matched and the contents read "On Good Authority", "Politics of Authority"."""
    # ponytail (Jon 12-11, This Is Not An Atlas): "Mapping Safe Passages. Real-Time Interventions at ...",
    # "A View from Above – Balloon Mapping ...": the page prints the title, the subtitle under it; 36 of 58
    # bookmarks never matched. Cut at ". " or a spaced dash too, when the part before is a real title
    t = BM_LABEL.sub("", title)
    head = re.split(r":|\.\s|\s[\u2013\u2014-]\s", t, maxsplit=1)[0]
    return _bm_norm(head if len(_bm_norm(head)) >= 8 else t.split(":")[0])


def _bm_match(bms: dict, page: int, t: str):
    """The unused bookmark on this page (or the next/previous) that this block's text is, else None."""
    n = _bm_norm(t)
    if len(n) < 3:
        return None
    # the printed title of an entry on this very page beats the same words on the next one (anotherlevl
    # 12-12: Part V's "Two Selves" took chapter 35 "Two Selves", one page on)
    for e in bms.get(page, []):
        if not e[3] and len(n) >= 6 and n == e[4] and n != e[2]:
            return e
    for p in (page, page + 1, page - 1):
        for e in bms.get(p, []):
            if e[3]:
                continue
            if n == e[2] or (e[2].startswith(n) and len(n) >= 0.6 * len(e[2])) \
                    or (n.startswith(e[2]) and len(e[2]) >= 6 and len(n) <= len(e[2]) + 12):
                return e
    for p in (page, page + 1, page - 1):
        for e in bms.get(p, []):
            if not e[3] and len(n) >= 6 and n == e[4]:
                return e  # the printed title of a bookmark that adds a label or subtitle
    # ponytail: a typed outline has typos ("The Cycle of Asemblages", Schizoanalytic
    # Cartographies 11-23) while the page spells it right; the chapter came out as "Assemblages (First
    # Global Approach)" with its "3 The Cycle of" lost. A long title one or two letters off is the same.
    if len(n) >= 15:
        for p in (page, page + 1, page - 1):
            for e in bms.get(p, []):
                if not e[3] and abs(len(e[2]) - len(n)) <= 3 \
                        and SequenceMatcher(None, n, e[2]).ratio() >= 0.94:
                    return e
    return None


def _bm_join(blocks, bms: dict):
    """Join a heading printed on two lines that PDF split into two blocks ("PART I: THE ES-" + "SENCE OF
    EXISTENCE", "DREAMS, ... BELOW THE" + "THRESHOLD OF CONSCIOUSNESS") when together they are one bookmark."""
    out = []
    for b in blocks:
        # ponytail (Jon 12-11, In the Break): "Sound in Florescence (Cecil Taylor Floating Garden)" sits mid-page
        # in body type, in one block with the paragraph under it; the bookmark never matched. A block that
        # opens with an unused bookmark title of its page is split into the title and the rest
        if b[2] > 0 and isinstance(b[3], str):
            n = _bm_norm(b[3])
            for e in bms.get(b[0], []):
                if not e[3] and len(e[2]) >= 8 and n.startswith(e[2]) and len(n) > len(e[2]) + 20:
                    cut = next((k for k in range(len(e[2]), len(b[3]) + 1)
                                if _bm_norm(b[3][:k]) == e[2] and (k == len(b[3]) or b[3][k] in " \t")), None)
                    if cut and not b[3][:cut].rstrip().endswith("."):  # "Who Must File. If you..." is a run-in head
                        out.append((b[0], b[1], b[2], b[3][:cut].strip()))
                        b = (b[0], b[1] + 0.1, b[2], b[3][cut:].strip())
                    break
        # (Ali 12-20, Chest X-ray Made Easy) the folio at the page foot ("2") and the running head at its top
        # ("Basic interpretation is easy") came one after the other and, glued, were near enough the section
        # "1.1 Basic interpretation is easy" to take its place: only lines that stand together are one title
        if out and b[2] > 0 and out[-1][2] > 0 and b[0] == out[-1][0] and isinstance(b[3], str) \
                and isinstance(out[-1][3], str) and len(out[-1][3]) < 120 and len(b[3]) < 120 \
                and -2 <= b[1] - out[-1][1] <= 4 * max(b[2], out[-1][2]):
            a = out[-1][3]
            glued = a[:-1] + b[3] if re.search(r"[A-Za-z]-$", a) else a + " " + b[3]
            alone, both = _bm_match(bms, b[0], a), _bm_match(bms, b[0], glued)
            if both and (not alone or len(_bm_norm(glued)) <= len(both[2]) + 2 and _bm_norm(a) != alone[2]):
                out[-1] = (out[-1][0], out[-1][1], max(out[-1][2], b[2]), glued)
                continue
        out.append(b)
    return out


HEAD_LABEL = re.compile(r"(?:(?:part|book|chapter)\s+)?(?:one|two|three|four|five|six|seven|eight|nine|ten|"
                        r"eleven|twelve|\d{1,3}|[ivxlc]{1,6})\.?", re.I)


def _tidy_heads(chapters, blocks):
    """Chapters that are a heading and nothing else, as a part-title page makes them.

    ponytail (Jon 12-01, Adorno): the contents read "PART ONE", "RELATION TO ONTOLOGY", "ONE",
    "THE ONTOLOGICAL NEED", "INTRODUCTION" twice and the book title three times. A bare label
    ("PART ONE", "ONE") goes in front of the next title; a heading-only chapter named like the
    next one, or like the book's first heading (a half-title page), goes.
    """
    def bare(ch):
        return ch and all(k in ("h1", "h2") and isinstance(t, str) for k, t in ch)
    first, first_k = next(((_bm_norm(t), j) for j, ch in enumerate(chapters) for k, t in ch
                           if k == "h1" and isinstance(t, str)), ("", 0))
    k = 0
    while k < len(chapters):
        ch = chapters[k]
        nxt = chapters[k + 1] if k + 1 < len(chapters) else None
        if bare(ch) and nxt and nxt[0][0] in ("h1", "h2") and isinstance(nxt[0][1], str):
            t, nt = " ".join(t for _, t in ch).strip(), nxt[0][1]
            if _bm_norm(t) == _bm_norm(nt):
                del chapters[k]
                continue
            if HEAD_LABEL.fullmatch(t):
                nxt[0] = (nxt[0][0], f"{t.rstrip('.')}. {nt}")
                del chapters[k]
                continue
        if bare(ch) and k > first_k and first and _bm_norm(" ".join(t for _, t in ch)).startswith(first):
            del chapters[k]  # the half-title again, before a part
            continue
        k += 1


def _printed_heads(blocks, bms: dict, doc) -> list:
    """Each chapter found from the printed contents opens its page with its title, as one block.

    ponytail (Jon 12-15, Manning, For a Pragmatics of the Useless): a designed book's chapter page sets
    "4", "Experimenting Immediation: Collaboration" and "and the Politics of Fabulation" as blocks that
    come after the page's body text in the PDF, "prelude" at the top and "Fugitively, Approximately"
    last, or the title as a picture: the contents page was found (19 of 19) but 11 chapters never
    opened. The title pieces near the top (and a bare chapter number) go; the contents title leads."""
    def label(b):
        t = b[3].strip()
        return re.fullmatch(r"\d{1,2}", t) or NUM_WORD.fullmatch(_bm_norm(t)) \
            or re.fullmatch(r"(?:part|chapter|book)\s+[\w-]+\.?", t, re.I)
    fine = set()  # pages whose first text already is the title: the usual matching handles them
    for p in {p for p, es in bms.items() if any(e[0] == 1 for e in es)}:
        first = next((b for b in blocks if b[0] == p and b[2] > 0 and isinstance(b[3], str) and not label(b)), None)
        # (a "Part I. Two Shores" page printing "Two Shores" alone is fine too: its label sits on the page before)
        if first and any(_bm_norm(first[3]) == e[2] or _bm_norm(first[3]) == e[4] and BM_LABEL.match(e[1])
                         for e in bms[p]):
            fine.add(p)
    out, seen = [], set(fine)
    for b in blocks:
        p = b[0]
        es = [e for e in bms.get(p, []) if e[0] == 1] if p not in fine else []
        if es and p not in seen:
            seen.add(p)
            out.extend((p, 0.0, 99.0, e[1]) for e in es)
        if es and b[2] > 0 and isinstance(b[3], str) and len(b[3]) <= 120 \
                and b[1] < doc[p].rect.height * 0.35:
            n = _bm_norm(b[3])
            if label(b) and b[1] < doc[p].rect.height * 0.2 \
                    or len(n) >= 3 and any(n in e[2] for e in es):
                continue
        out.append(b)
    return out


def _structure(blocks, doc):
    """blocks -> chapters: [[(kind, text), ...], ...]. shared by /convert and the landing proof.

    Footnote blocks (smaller type at the bottom of a page, starting with a marker) are moved
    to the end of the chapter they belong to, under a "Notes" block. Kept as ("fn", text).
    """
    # ponytail: weigh sizes by characters, not blocks. A paper's reference list and footnotes
    # are many short small-type blocks; counted per block they outvote the body, the body
    # size became 8.5 and every short 10pt quote line turned into a heading (reddit 11-16).
    long = Counter()
    for _, _, sz, t in blocks:
        if sz > 0 and len(t) > 40:
            long[sz] += len(t)
    body = long.most_common(1)[0][0] if long else Counter(sz for _, _, sz, _ in blocks).most_common(1)[0][0]
    h1_cut = body * 1.3
    h2_cut = body * 1.12
    # ponytail: small-font blocks at page bottom that open with a note marker. captions and
    # tables rarely start with "12 ", so the false-positive cost is a moved paragraph, not loss.
    fn_cut = body * 0.95
    fn_mark = re.compile(r"^(?:\d{1,3}(?!\d)[.)]?|[a-zA-Z][.)]|\*|∗|†|‡|§|¶)\s*[A-Za-z\"“‘(]")
    # ponytail: a page of nothing but small type is a TOC or an index, not a page with notes
    body_pages = Counter(p for p, _, sz, _ in blocks if sz >= fn_cut)
    # headings set in the body font ("CHAPTER 1" alone on its page) would otherwise split nothing
    head_word = re.compile(r"^(chapter|part|book|prologue|epilogue|introduction|conclusion|"
                           r"bibliography|references|appendix|index|foreword|preface|afterword|"
                           r"acknowledge?ments?|dedication|author[’']s note)\b[\s\dIVXLC.:-]*$", re.I)
    # ponytail: publisher page furniture changes per page (DOI, download date), so the repeated
    # header/footer counter never catches it; "Downloaded from <url>" is the common watermark.
    # Cambridge puts the "terms of use" line first in the same block, so match it anywhere.
    boiler = re.compile(r"downloaded from\s+https?:/{1,2}|^https?://doi\.org/|^Vol\.:\(0123456789\)$|"
                        r"^Publisher[’']s Note Springer Nature remains neutral|"
                        r"^jurisdictional claims in published maps and institutional affiliations", re.I)
    fn_more = re.compile(r"^Footnote (\d{1,3}) \(continued\)\s*")
    body_low = {}  # page -> top of its lowest body-size paragraph
    for p, y, sz, t in blocks:
        if sz >= fn_cut and isinstance(t, str) and len(t) >= 80:
            body_low[p] = max(body_low.get(p, 0), y)
    last_fn_page, open_note = -1, None  # open_note: (list, index) of the note the next small block extends

    def _note_text(loc):
        notes, k = loc
        return notes[k][1] if isinstance(notes[k], tuple) else notes[k]

    def _note_add(loc, text):
        notes, k = loc
        if isinstance(notes[k], tuple):
            notes[k] = ("fn", notes[k][1] + " " + text)
        else:
            notes[k] += " " + text

    # strip repeated header/footer: same text on >50% pages at top/bottom edge
    ph = doc[0].rect.height
    tops = Counter(t for p, y, sz, t in blocks if y < 60)
    # ponytail: a running head sits above the text block. A fixed 60pt cut also took the first
    # line of a page set in small type: a reference at y=55 vanished (reddit 11-18 proofread,
    # the text starts at 54 there). Cut just above where body text starts on most pages.
    page_top = {}
    for p, y, sz, t in blocks:
        if sz > 0 and abs(sz - body) < 0.3 and len(t) > 40:
            page_top[p] = min(y, page_top.get(p, y))
    head_cut = min(60, sorted(page_top.values())[(len(page_top) - 1) // 2] - 6) if page_top else 60
    bots = Counter(t for p, y, sz, t in blocks if y > ph - 60)
    n = len(doc)
    # ponytail: c >= 2, or a one-page PDF loses its title as a 'repeated' header (reddit 11-06)
    banned = {t for t, c in list(tops.items()) + list(bots.items()) if c >= 2 and c > n * 0.5}
    # ponytail: "Preprint submitted to Elsevier Page 2 of 16" differs on every page by its
    # numbers, so the exact count missed it and it was glued into a paragraph running across
    # the page break (11-19 lead). Same line once the numbers go = the page footer.
    digits = lambda t: re.sub(r"\d+", "#", t)
    foot_keys = Counter(digits(t) for p, y, sz, t in blocks if y > ph - 60 and sz > 0 and len(t) < 160)
    banned |= {t for p, y, sz, t in blocks if y > ph - 60 and sz > 0 and re.search(r"\d", t)
               and re.search(r"[A-Za-z]{3}", t) and foot_keys[digits(t)] >= 3 and foot_keys[digits(t)] > n * 0.5}
    # ponytail: most books alternate running heads, the book title on left pages and the chapter
    # title on right ones, so neither is on half the pages; an OCR scan kept "SLOWLY BECOMING" /
    # "OF WATER AND THE SPIRIT" as headings on every page (reddit 11-18). A short line at the top
    # edge on 3+ pages is a running head there; the chapter's own title sits lower and stays.
    top_heads = {t for t, c in tops.items() if c >= 3 and len(t) < 80}
    # ponytail: an OCR layer misreads the page number in a running head ("60 Treasures of the
    # Kingdom", "go Treasures...", "The Trumpet Sounds ap"), so no two match; the ones set big
    # by OCR noise became headings (reddit 11-19). Same words once the short end tokens go.
    def top_key(t):
        ws = t.split()
        junk = lambda w: bool(re.search(r"\d", w)) or len(w) <= 2 or not re.search(r"[A-Za-z]{2}", w)
        while ws and junk(ws[0]) and len(ws) > 1:
            ws.pop(0)
        while ws and junk(ws[-1]):
            ws.pop()
        return " ".join(ws).lower()
    top_keys = Counter(top_key(t) for p, y, sz, t in blocks if y < 60 and sz > 0 and len(t) < 80)
    # ponytail: an archive.org scan (Reminiscences, 11-22 corpus) OCRs its running head differently on
    # many pages ("LAST SIXTY-FIVE YEARS. 13", "I;AST SIXTY-FIVE YEARS. 27", "C6 REMINISCENCES OFT HE"),
    # set larger than the text, so the misread ones became headings that cut paragraphs in two. Only a
    # line carrying its page number counts: a title page "THE FEASTING: DEAD" is not the running head.
    run_heads = {_letters(k) for k, c in top_keys.items() if c >= 3 and len(_letters(k)) >= 8}
    # ponytail: ebook-site PDFs (Planet eBook: 1984, Moby-Dick, The Prince, 11-22 QA) print the page
    # number in a symbol font (" Free eBooks at Planet eBook.com", "Moby Dick "), so every
    # page's footer differs and each is on every other page only, under the 50% cut. They stayed in the
    # text 13-22 times a book, spliced mid-word ("a list of fig Free eBooks... ures"), and the bare
    # glyph blocks between pages stopped the page-break join, so paragraphs split at every page end.
    blocks = list(blocks)
    foot_y = min(ph - 60, ph * 0.84)  # a 484pt ebook page has its footer at y=411, above ph - 60
    edge_keys = Counter(_furn_key(t) for p, y, sz, t in blocks
                        if sz > 0 and isinstance(t, str) and len(t) < 80 and (y < 60 or y > foot_y))
    furniture = {k for k, c in edge_keys.items() if k and c >= 3 and c > n * 0.2 and re.search(r"[a-z]{3}", k)}
    # ponytail: LaTeX books (Think Python/Stats, 11-22 QA) set the running head at y=61 on a letter page,
    # just under the 60pt cut, and it changes with the section ("2.4. Script mode", "Chapter 2. ..."),
    # so no text repeats enough. The place repeats: a short body-size line at one height above where
    # the text starts, on a third of the pages, is the running head. It split paragraphs at page ends.
    body_top = sorted(page_top.values())[(len(page_top) - 1) // 2] if page_top else 0
    if vt := getattr(doc, "_verse_top", 0):  # (12-25) verse has few lines of 40 letters: a poem's last line, alone
        body_top = min(body_top, vt)          # at the top of the next page, passed for a running head
    head_rows = {}
    for p, y, sz, t in blocks:
        if sz > 0 and isinstance(t, str) and y < min(ph * 0.12, body_top - 4) and len(t) < 90 and sz < h2_cut:
            head_rows.setdefault(round(y / 2), set()).add(p)
    run_rows = {r for r, ps in head_rows.items() if len(ps) >= max(3, n * 0.3)}
    # ponytail (Ali 12-18, The ECG Made Easy): running heads set bigger than the section titles (13pt on a
    # 10.5pt body, y=52 on every page, the section's name on right-hand pages) were 40 chapters. One height
    # above the text on half the pages, with the book's own outline to say what the titles are: a running head
    big_rows = {}
    for p, y, sz, t in blocks:
        if sz >= h2_cut and isinstance(t, str) and y < min(ph * 0.12, body_top - 4) and len(t) < 90:
            big_rows.setdefault(round(y / 2), set()).add(p)
    big_rows = {r for r, ps in big_rows.items() if len(ps) >= max(8, n * 0.5)}
    # ponytail (bench31 11-28, Supreme Court slip opinion): the running heads sit lower, "Cite as: 600 U. S.
    # ____ (2023)" at 14% of the page and "Opinion of the Court" / "SOTOMAYOR, J., dissenting" at 17%, and
    # were glued into paragraphs 34 times. Below the 12% band a place alone is not enough (a section
    # heading at the top of each page sits there too, routledge case), so the same words, numbers aside,
    # must stand above that page's own text on 3+ pages. Only pages with prose count: an index page's
    # entries ("assemblage 3, 40") repeat the same way.
    text_top = {}  # where prose of any size starts on the page (a syllabus is set smaller than the opinion)
    for p, y, sz, t in blocks:
        if sz > 0 and isinstance(t, str) and len(t) > 40:
            text_top[p] = min(y, text_top.get(p, y))
    mid_pages = {}
    for p, y, sz, t in blocks:
        if sz > 0 and isinstance(t, str) and p in text_top and ph * 0.12 <= y < min(ph * 0.2, text_top[p] - 4) \
                and len(t) < 90 and sz < h2_cut and re.search(r"[A-Za-z]{3}", t):
            mid_pages.setdefault(digits(t).strip(), set()).add(p)
    mid_heads = {k for k, ps in mid_pages.items() if len(ps) >= max(3, n * 0.1)}
    # ponytail: an essay collection (Schizoanalytic Cartographies, Jon 11-23) foots each essay with its
    # own title and the page number ("The Refrains of Being and Sense 193", "xvi Translator's
    # Introduction"), so each one is on 6-10 pages, under the 20% cut, and they were glued into the
    # prose or read as footnotes ("192 The ..." starts like a note). Small type at the page foot, the
    # number at one end only, the same words on 3+ pages: a running foot. A note "12 Ibid., p. 4"
    # has numbers at both ends and stays.
    def foot_key(t):
        m = re.fullmatch(r"(?:\d{1,3}|[ivxlc]{1,7})\s+(\D*[A-Za-z]{3}\D*?)|(\D*[A-Za-z]{3}\D*?)\s+(?:\d{1,3}|[ivxlc]{1,7})",
                         t.strip())
        return (m.group(1) or m.group(2)).strip().lower() if m else ""
    run_foots = Counter(foot_key(t) for p, y, sz, t in blocks
                        if sz > 0 and isinstance(t, str) and y > foot_y and sz < fn_cut and len(t) < 80)
    # one word ("Index 289") counts when the outline has it as a title; a note "3 Ibid." never is
    outline = {e[1].lower() for es in _bookmarks(doc).values() for e in es} if run_foots else set()
    run_foots = {k for k, c in run_foots.items() if k and c >= 3
                 and (len(re.findall(r"[a-z]{3,}", k)) >= 2 or k in outline)}

    # ponytail (Jon 11-26, The Political Clinic, Dark Continents): university presses foot each page
    # with the chapter title and folio, "Introduction 11" (one word, so run_foots skipped it and it
    # passed as a chapter heading on every page) or "6" and "Introduction" as two blocks (a chapter per
    # page; "Worlding Psychoanalysis" stayed in the prose). Small type at one height at the foot,
    # the same words on 3+ pages. A note ("Ibid.", "See note 4.") has a full stop and moves about.
    def foot_word(t):  # "Preface xi" and "Preface" are one foot: the roman folio goes too
        return re.sub(r"^[ivxlc]{1,7}\s+|\s+[ivxlc]{1,7}$", "", _furn_key(t))

    foot_rows = {}
    for p, y, sz, t in blocks:
        if sz > 0 and isinstance(t, str) and y > foot_y and sz < fn_cut and len(t) < 80:
            k = foot_word(t)
            if k and "." not in k and re.search(r"[a-z]{3}", k):
                foot_rows.setdefault((k, round(y)), set()).add(p)
    run_feet = {k for (k, _), ps in foot_rows.items() if len(ps) >= 3}
    # ponytail (IulianXD 12-18): a book page set on a bigger sheet has its foot far above foot_y, so the series
    # name beside the folio ("12 fiction connection") stood between two paragraphs on every left page. There the
    # place is told by the page itself: small type under all of its text, the same words at one height on a
    # tenth of the pages.
    page_low = {}
    for p, y, sz, t in blocks:
        if sz >= fn_cut and isinstance(t, str) and not PAGE_NO.fullmatch(t):
            page_low[p] = max(y, page_low.get(p, 0))
    low_rows = {}
    for p, y, sz, t in blocks:
        if 0 < sz < fn_cut and isinstance(t, str) and len(t) < 80 and ph * 0.6 < y <= foot_y and y > page_low.get(p, ph):
            k = foot_word(t)
            if k and "." not in k and re.search(r"[^\W\d_]{3}", k):
                low_rows.setdefault((k, round(y / 2)), set()).add((p, y))
    low_feet = {at + (k,) for (k, _), ats in low_rows.items() if len(ats) >= max(4, n * 0.1) for at in ats}

    # (Ali 12-20, Pre-Rotation Book) a chapter tab at the page top ("1" / "Chapter" / "ECG Approach") on every
    # page of the chapter, at another place for each chapter: 377 contents entries, one "Chapter" per page.
    # The same words at the same place and size on two pages running is the page's furniture
    tab_at = {}
    if not _ocr_layer(doc):
        for p, y, sz, t in blocks:
            if sz > 0 and isinstance(t, str) and y < ph * 0.12 and len(t) < 90:
                tab_at.setdefault((t.strip(), round(y / 2), round(sz)), set()).add(p)
        tab_at = {k: ps for k, ps in tab_at.items() if any(p + 1 in ps for p in ps)}
    tab_chapter = sum(len(ps) for k, ps in tab_at.items() if k[0].lower() == "chapter") >= 10

    chapters, cur, cur_notes = [], [], []
    drop = None  # (letter, page) of a drop cap waiting for the paragraph it starts
    ocr = _ocr_layer(doc)
    bms = {} if ocr else _bookmarks(doc)
    printed = bool(bms) and bool(getattr(doc, "_printed_toc", None))  # outline read off the printed contents
    if printed:
        blocks = _printed_heads(blocks, bms, doc)
    # ponytail (Jon 11-26, Dark Continents): Duke set the chapter titles at 11.5pt on a 10.5pt body
    # (x1.095, under h2_cut) and the PDF has no outline: the EPUB had no chapter at all. When almost
    # nothing reaches the cut, a size a step over the body that only short lines use, on 3+ pages,
    # is the title size.
    title_sz = 0
    if not bms and not ocr:
        big = {p for p, y, sz, t in blocks if sz >= h2_cut and isinstance(t, str) and re.search(r"[A-Za-z]{3}", t)}
        if len(big) < 3:
            sizes = {}
            for p, y, sz, t in blocks:
                if sz > 0 and isinstance(t, str) and body * 1.04 <= sz < h2_cut:
                    c = sizes.setdefault(round(sz, 1), [set(), 0])
                    c[0].add(p)
                    c[1] = max(c[1], len(t))
            title_sz = max((z for z, (ps, longest) in sizes.items() if len(ps) >= 3 and longest < 120), default=0)
    # ponytail (Jon 12-01, Adorno): Routledge sets ~150 section heads ("THE QUALITATIVE MOMENT OF
    # RATIONALITY") in capitals at 11pt on a 10pt body, under h2_cut; the outline lists chapters only,
    # so the sections were plain paragraphs and missing from the contents. A size a step over the body
    # used only by short capitals lines on 5+ pages is the section size.
    sec_sz = 0
    if not ocr:
        cand = {}
        for p, y, sz, t in blocks:
            if sz > 0 and isinstance(t, str) and body * 1.04 <= sz < h2_cut:
                c = cand.setdefault(round(sz, 1), [set(), 0, 0])
                c[0].add(p)
                c[1] += 1
                letters = [ch for ch in t if ch.isalpha()]
                if len(t) < 100 and letters and sum(ch.isupper() for ch in letters) >= 0.8 * len(letters) \
                        and not SENT_END.search(t):
                    c[2] += 1
        sec_sz = max((z for z, (ps, n, caps) in cand.items()
                      if len(ps) >= 5 and caps >= 0.9 * n and abs(z - title_sz) >= 0.06), default=0)
    in_notes = [False]  # inside the back-of-book Notes: its "INTRODUCTION", "I. FREEDOM" group the notes
    # the printed contents page points at page numbers an e-book does not have, and its "Preface ix",
    # "Index" lines read as chapters (Jon 11-26, Dark Continents); with an outline _blocks drops it
    contents_pg = {p for p, y, sz, t in blocks if not bms and p < 15 and isinstance(t, str)
                   and CONTENTS_HEAD.fullmatch(t.strip()) and (sz >= h2_cut or title_sz and abs(sz - title_sz) < 0.06)}
    # "Book Cover", "Title", "Contents" bookmarks (Routledge e-library) are not where the book starts
    bm_first = min((p for p, es in bms.items() if not all(BM_FRONT.fullmatch(e[2]) for e in es)),
                   default=min(bms)) if bms else 0
    # (Snail 12-17, Falklands) the outline names the title page too ("The Official History of ..."), so its lines
    # were 9 chapters; nothing before the bookmarked contents page is one unless the outline says so
    bm_toc = next((p for p, es in sorted(bms.items()) if p < 25 and any(e[2] in ("contents", "tableofcontents") for e in es)), None)
    if bm_toc is not None:
        bm_first = max(bm_first, min((p for p in bms if p > bm_toc), default=bm_first))
    title_keys = [re.sub(r"\d", "", e[2]) for es in bms.values() for e in es if len(e[2]) >= 5]
    # an outline that has the book's sections too: a heading it does not list is a section inside one of them
    deep = bool(bms) and not printed and sum(e[0] >= 2 for es in bms.values() for e in es) >= 8
    if bms and big_rows and not ocr:
        in_row = lambda y: {round(y / 2) - 1, round(y / 2), round(y / 2) + 1} & big_rows
        lower = {}  # page -> titles printed below the running head
        for p, y, sz, t in blocks:
            if sz > 0 and isinstance(t, str) and len(t) < 160 and not in_row(y):
                lower.setdefault(p, set()).add(_bm_norm(t))
        def is_run(p, y, sz, t):
            if not (sz >= h2_cut and isinstance(t, str) and len(t) < 90 and in_row(y)):
                return False
            k = re.sub(r"^\d+|\d+$", "", _bm_norm(t))
            here = [e for e in bms.get(p, []) if k and (k == e[2] or k == e[4])]
            return not here or k in lower.get(p, ())  # the title itself, when the page prints it nowhere else
        blocks = [b for b in blocks if not is_run(*b)]
    in_index = [False]  # inside the back-of-book index (its lowercase headwords are entries, Jon 11-26)
    bm_rest = None  # (page, norm) of a bookmark whose printed title came first: its subtitle lines go with it
    if bms and tab_at:  # before the outline joins title lines: the tab's "Chapter" + "ECG approach" are not a title
        blocks = [b for b in blocks if not (b[2] > 0 and isinstance(b[3], str) and b[1] < ph * 0.12
                                            and (b[3].strip(), round(b[1] / 2), round(b[2])) in tab_at)]
    if bms:
        blocks = _bm_join(list(blocks), bms)
    list_item = re.compile(r"^(?:[-–•·*▪◦]|\d{1,3}[.)]|#)\s")
    # "Chapter 1 — Childhood" in body type; OCR reads the 1 as | or l ("Chapter | - Childhood")
    ch_title = re.compile(r"^(chapter|part)\s+(\d{1,3}|[ivxlc]{1,7}|\|)\s*[—–:.\-]+\s*\S.{0,80}$", re.I)
    # ponytail: count chapter lines only. An anthology scan's Introduction / Preface / Prologue
    # made 4 "named" lines, so its story titles never split and 30 stories ran on in 5 chapters
    # (reddit 11-19, "the short stories do not start on a fresh page")
    named = sum(1 for _, _, sz, t in blocks if sz > 0 and len(t) < 120
                and (ch_title.match(t) or (head_word.match(t) and re.match(r"(chapter|part|book)\b", t, re.I))))
    known = Counter(w.lower() for _, _, sz, t in blocks if sz > 0 for w in WORD3.findall(t))

    def caps_title(t):
        """A short line in capitals, mostly letters: "JACKKNIFED", "JACK BE NIMBLE. JACK BE QUICK".
        Such a title is in the book once, so the junk check (words must recur) can't apply to
        it; junk is rarely mostly letters in capitals, and "HELLOJACKHELLOJACK" (a run-together
        screen message) has a word too long for a title."""
        letters = [c for c in t if c.isalpha()]
        ws = WORD3.findall(t)
        # the novel's screen messages are capitals too, but run on as sentences
        breaks = len(re.findall(r"\w[.!?]\s", t))
        if t[:1].islower() or breaks > 1 or (breaks and len(t.split()) > 6):
            return False
        return (bool(ws) and len(letters) >= 4 and len(t.split()) <= 12
                and sum(c.isupper() for c in letters) >= 0.7 * len(letters)
                and len(letters) >= 0.7 * len(t.replace(" ", "")) and max(len(w) for w in ws) <= 15
                and not SENT_END.search(t.rstrip("!") if not breaks else t))  # "A SPOILED PRIEST!" (OCR)

    def size_head(t):
        """A line set big by an OCR layer, is it a heading? Bible verses and quoted letters
        set large end in a full stop; OCR junk ("; oe ¢ pee ee") has no real words."""
        if not ocr:
            return True
        if caps_title(t):
            return True
        ws = WORD3.findall(t)
        # ponytail: a paragraph's first line, a little bigger by OCR noise, is a full line of
        # mixed-case prose ("From the fourth floor of the mathematics"), opens with a quote or
        # holds a sentence break. Headings are short or set in capitals (reddit 11-18 novel).
        prose = len(t) >= 35 or t[:1] in "\"“‘'" or re.search(r"\w[.!?][\"”’]?\s+[A-Z\"“]", t)
        return (len(t.split()) <= 12 and not SENT_END.search(t) and not t[:1].islower()
                and not prose and bool(ws) and sum(known[w.lower()] >= 3 for w in ws) >= 0.6 * len(ws))

    def open_para():
        """Index in cur of the paragraph a new block may continue: the last item, or the last
        paragraph with only pictures after it (at most 3). -1 when there is none.

        ponytail: a photo set mid-paragraph (Ageless Spine, 11-22 corpus: 25 of its 29 page-end
        splits) sits between the two halves, so the half after it became a new paragraph."""
        k = len(cur) - 1
        while k >= 0 and cur[k][0] in ("img", "tcap") and len(cur) - 1 - k < 4:
            k -= 1
        return k if k >= 0 and cur[k][0] == "p" and isinstance(cur[k][1], str) else -1

    def continues(t, sz):
        # OCR layers size each line differently, so a mid-paragraph line can look like a heading
        # by font size alone; an open sentence before it or a lowercase start says otherwise.
        k = open_para()
        if k < 0:
            return False
        if ocr and sz >= h2_cut and caps_title(t):
            return False  # a chapter title after a page that ends mid-sentence
        prev = cur[k][1]
        if t[:1].islower() and re.search(r"\b(?:[A-Z]\.){2,}$", prev) and not list_item.match(t):
            return True  # "men of comparable I.Q." / "should be able to ...": an abbreviation, not an end (Jon 12-01)
        if list_item.match(t) or SENT_END.search(prev) or VERSE_BREAK in t or VERSE_BREAK in prev:
            return False  # (a poem is a paragraph of its own: Jon 11-26)
        if in_index[0] and re.search(r"\d\s*$", prev):
            return False  # an index entry ends on its page numbers; "aesthetics, of ..." is the next one
        if re.search(r"[a-z]-$", prev) or t[:1].islower():
            return True
        if t[:1] in "—…" and t[1:2].islower():
            return True  # "on that team" / "—no,” he paused": dialogue picked up after a dash
        # ponytail (Jon 12-11, In the Break): some PDFs store each printed line as a block of its own, so a
        # line opening on a name ("Beauford to the Nogent clinic") started a new paragraph, and in the notes
        # every line was one. The block before was one full printed line, same type, no sentence end: same
        # paragraph. A short line (verse, a list) keeps its break
        if not ocr and k == len(cur) - 1 and last_blk[0] is not None and 55 <= len(last_blk[0]) <= 95 \
                and abs(last_blk[1] - sz) < 0.3 and prev.endswith(last_blk[0]) \
                and (last_blk[2], round(last_blk[3], 1)) in getattr(doc, "_one_line", ()) \
                and not REFS_HEAD.fullmatch(next((h for kk, h in reversed(cur) if kk in ("h1", "h2", "s2", "s3")
                                                  and isinstance(h, str)), "").strip().lower()):
            return True  # (not in a reference list: there each line-block is an entry of its own)
        # a born-digital block without a full stop is a list or a cell; past a picture, only a
        # lowercase start or a broken word says the sentence goes on
        return ocr and len(prev) >= 50 and k == len(cur) - 1

    def flush():
        if cur:
            cur.extend(("fn", t) for t in cur_notes)
            chapters.append(cur.copy())
            cur.clear()
        cur_notes.clear()
    last_blk, this_blk = (None, 0.0, -1, 0.0), (None, 0.0, -1, 0.0)  # text, size, page, y of the block before
    for pno, y, sz, t in blocks:
        last_blk, this_blk = this_blk, (t if isinstance(t, str) else None, sz, pno, y)
        in_notes[0] = bool(cur) and cur[0][0] == "h1" and _bm_norm(cur[0][1]) in ("notes", "endnotes")
        if sz < 0:
            if isinstance(t, tuple) and t[0][:6] == b"<table" and t[1]:
                # its caption is a row of its own, so a note's marker in it links; never part of the text around it
                cur.append(("tcap", t[1]))
                t = (t[0], "")
            cur.append(("img", t))
            continue
        if BLANK_PAGE.fullmatch(t.strip()):
            continue  # "This page intentionally left blank" came out as 5 chapters (Jon 12-11, In the Break)
        if tab_chapter and re.search(r"\S\s+chapter$", t, re.I):
            t = t[:-7].rstrip()  # "Case (metabolic acidosis with normal anion gap) Chapter": the tab's word, in the same PDF block
        tab = tab_at.get((t.strip(), round(y / 2), round(sz))) if tab_at and y < ph * 0.12 else None
        if tab and (bms or pno - 1 in tab):
            continue  # (the first page of the run keeps it when no outline says what the chapters are)
        if bms and re.fullmatch(r"(?:chapter|part|book)[\s.:]*", t.strip(), re.I):
            # (Ali 12-20, Chest X-ray Made Easy) "CHAPTER" over a number set white on a red box: the outline names
            # the chapter, the bare label alone was a chapter of its own before each one
            continue
        if bms and sz >= h2_cut and not re.search(r"\w", t):
            continue  # (Ali 12-20) the "&" of "Electrolytes / & / Osmotic disorders": the outline's title has it
        if printed and pno >= bm_first and len(t) < 160 and re.search(r"\s\.(?:\s?\.)*\s*\d{1,4}$", t):
            continue  # "1.2 Technical quality . . . . 4": the chapter's own short contents, its sections are linked
        if ocr:  # ponytail: a scan's ornament before a title OCRs to "/ ", "» ", "¥ " (reddit 11-19)
            t = re.sub(r"^[/»¥]\s+(?=\S)", "", t)
        if y < 60 and t in top_heads and not re.match(r"(chapter|part|book)\b", t, re.I) \
                and not (bms and _bm_match(bms, pno, t)):
            continue  # (a title alone at the top of its first page is the chapter, though its head repeats it)
        if ocr and y < 60 and len(t) < 80 and len(top_key(t).split()) >= 2 and top_keys[top_key(t)] >= 3 \
                and not re.match(r"(chapter|part|book)\b", top_key(t)):
            continue
        if ocr and y < 60 and len(t) < 80 and run_heads and re.search(r"\d", t) \
                and not re.match(r"(chapter|part|book)\b", t, re.I) and _near_head(t, run_heads):
            continue  # the same running head with a letter or two misread ("I;AST SIXTY-FIVE YEARS. 27")
        if t in banned or boiler.search(t) or PAGE_NO.fullmatch(t):
            continue  # ponytail: page numbers ("12", "[12]", "- 12 -")/running heads dropped, no config
        if (y < 60 or y > foot_y) and len(t) < 80 and (_furn_key(t) in furniture or not _furn_key(t)) \
                and not re.match(r"(chapter|part|book)\b", t, re.I) \
                and not (bms and (sz >= h2_cut or (y < 60 and printed)) and _bm_match(bms, pno, t)):
            # (an essay's title in heading type is in the outline; its running foot repeats it)
            continue  # a footer/head with a symbol-font page number, or that glyph alone (11-22)
        if run_rows and sz < h2_cut and len(t) < 90 and {round(y / 2) - 1, round(y / 2), round(y / 2) + 1} & run_rows \
                and not ocr:
            continue
        if mid_heads and not ocr and sz < h2_cut and pno in text_top and ph * 0.12 <= y < min(ph * 0.2, text_top[pno] - 4) \
                and digits(t).strip() in mid_heads and not re.match(r"(chapter|part|book)\b", t, re.I):
            continue
        if y > foot_y and sz < fn_cut and len(t) < 80 and run_foots and foot_key(t) in run_foots:
            continue
        if y > foot_y and sz < fn_cut and len(t) < 80 and (foot_word(t) in run_feet or head_word.match(t)):
            continue  # (a heading word in small type at the foot is the foot of a 2-page preface)
        if low_feet and (pno, y, foot_word(t)) in low_feet:
            continue
        if pno in contents_pg:
            continue
        if printed and (y < 60 or y > foot_y) and sz >= h2_cut and pno not in bms and len(t) < 160 \
                and not any(c.isupper() for c in t):
            # (Snail 12-17) "25 4 transmission of lethal doses ..." in 12pt small capitals on a 10.5pt body: the
            # running head, in heading size and with its folio, was a section on the first page after each chapter's
            # (only lines without a capital: matched any wider, it ate index entries and "CHAPTER VI." elsewhere)
            n = re.sub(r"\d", "", _bm_norm(t.replace("&", "and")))
            if n in title_keys or len(n) >= 8 and any(
                    n in key or len(n) >= 12 and SequenceMatcher(None, n, key).ratio() >= 0.9 for key in title_keys):
                continue
        if (y < 60 or y > foot_y) and re.fullmatch(r"[ivxlcdm]{1,7}", t.strip(), re.I) and t.strip().lower() != "i":
            continue  # a roman page number in the front matter ("ix", "xiv")
        if not re.sub(r"[\s\ue000-\uf8ff\x00-\x1f\x7f]", "", t):
            continue  # an icon in a symbol font (Pro Git's note/tip glyphs) is not a heading
        if not ocr and drop:
            # ponytail: a drop cap is its own big block ("I" at 28pt, then "t was a bright cold day"),
            # so it became a chapter heading and the first sentence lost its letter (1984, 11-22 QA)
            d, dp = drop
            drop = None
            if dp == pno and t[:1].isalpha():
                first = re.match(r"[^\W\d_]+", t).group(0)
                spaced = d in ("I", "A") and len(first) >= 3 and known[first.lower()] >= 2 \
                    and not known[(d + first).lower()]
                t = d + (" " if spaced else "") + t
                _dc_note(t)
            else:
                cur.append(("p", d))
        if not ocr and sz >= h2_cut and len(t) <= 2 and DROP_CAP.fullmatch(t):
            drop = (t, pno)
            continue
        # ponytail: a running head carries its page number, so the text differs on every page
        # and the repeated-header counter misses it; it sits at the top edge in smaller type.
        if y < head_cut and sz < fn_cut and len(t) < 120 and re.search(r"\d", t):
            continue
        if bm_rest:
            n = _bm_norm(t)
            if bm_rest[0] == pno and sz >= h2_cut and len(n) >= 3 and n in bm_rest[1]:
                continue  # the subtitle under it: the bookmark title already holds it
            bm_rest = None
        bm = _bm_match(bms, pno, t) if bms and len(t) < 260 else None
        if bm:
            # the author's outline: level 1 starts a chapter, levels 2-3 are its sections ("s2", "s3",
            # headings that also get a contents entry)
            bm[3] = True
            n = _bm_norm(t)
            if n == bm[2] and re.match(r"[^\w\"'\u2018\u201c(]", t):
                t = bm[1]  # ". . . Praying with Eric": a verse's closing dots ran into the title (Jon 12-11)
            if n != bm[2] and (BM_LABEL.match(bm[1]) or ":" in bm[1]):
                t = bm[1]  # "Traveling Analysis Wulf Sachs, ..." read without its "3." and colon: the outline's
            if n == bm[4] != bm[2]:
                # the page printed the title only: the bookmark names it whole ("1. On Good Authority:
                # Anna Freud, ..."), so its label line ("CHAPTER ONE", "PART ONE") goes too
                if cur and isinstance(cur[-1][1], str) and cur[-1][0] in ("h1", "h2", "p") \
                        and re.fullmatch(r"(part|chapter|book)\s+[\w-]+", cur[-1][1].strip(), re.I) \
                        and BM_LABEL.match(bm[1]):
                    cur.pop()
                t = bm[1]
                bm_rest = (pno, bm[2])
            if bm[0] == 1:
                in_index[0] = _bm_norm(t) == "index" and pno >= len(doc) * 0.6
                flush()
                cur.append(("h1", t))
            else:
                cur.append((f"s{bm[0]}", t))
            continue
        if printed and sz >= h2_cut and len(t) < 120 and cur and cur[-1][0] == "h1":
            # "PART II. The Origin of Bubonic Plague" / "and the History of Plague" / "before the Black Death": the
            # title's next lines, already in the heading, were sections of their own
            n = re.sub(r"[\d\u00b9\u00b2\u00b3\u2070-\u2079]", "", _bm_norm(t))
            if len(n) >= 8 and any(e[3] and n in e[2] and n != e[2] for e in bms.get(pno, [])) and n in _bm_norm(cur[-1][1]):
                continue
        if printed and pno < bm_first and len(t) < 120:
            # (Jon 12-15, Manning) the half-title and title pages before the printed contents' first entry
            # ("Always" / "More" / "Than One" / "Erin Manning", twice) were 9 contents entries: plain text
            cur.append(("p", t))
            continue
        # shortcut: marker + small font + bottom half is a heuristic; a numbered list set in
        # smaller type at the foot of a page can be moved into Notes. upgrade to a ruled-off
        # / superscript-marker check if that shows up in real books.
        # ponytail (Jon 12-01, Adorno): a long note fills half the page and starts above the middle
        # (y 208 of 612); small type under the page's last body paragraph is the foot all the same
        # (Snail 12-17, Falklands) inside the back-of-book Notes every line is small: "4 'In brief, ..." low on
        # the page was taken for a footnote of the Notes and went to their end
        foot = not in_notes[0] and sz < fn_cut and (body_pages[pno] >= 3 or pno in body_low) and (y > doc[pno].rect.height * 0.55 or y > body_low.get(pno, 1e9))
        if foot and fn_more.match(t):
            # ponytail: Springer carries a long note onto the next page under "Footnote 1
            # (continued)", the label and the text as separate blocks. The text starts lowercase,
            # so it was glued to the body paragraph above it (reddit 11-16/11-18). Find the note,
            # keep it open, and the small blocks under the label on this page go into it.
            n, rest = fn_more.match(t).group(1), fn_more.sub("", t)
            open_note = None
            for notes in (cur_notes, *reversed(chapters)):
                k = next((j for j in range(len(notes) - 1, -1, -1)
                          if (notes[j][1].startswith(n + " ") and notes[j][0] == "fn" if isinstance(notes[j], tuple)
                              else notes[j].startswith(n + " "))), None)
                if k is not None:
                    open_note = (notes, k)
                    break
            if open_note is None:
                cur_notes.append(n)
                open_note = (cur_notes, len(cur_notes) - 1)
            if rest:
                _note_add(open_note, rest)
            last_fn_page = pno
        elif foot and fn_mark.match(t) and re.search(r"[a-z]{3}", t):
            cur_notes.append(t)
            open_note = (cur_notes, len(cur_notes) - 1)
            last_fn_page = pno
        elif foot and open_note and pno == last_fn_page and open_note[1] < len(open_note[0]):
            _note_add(open_note, t)  # an unmarked small block under a note: its address, its rest
        elif foot and open_note and pno == last_fn_page + 1 and open_note[1] < len(open_note[0]) \
                and (not SENT_END.search(_note_text(open_note))
                     or (open_para() >= 0 and not SENT_END.search(cur[open_para()][1]))):
            # ponytail (Jon 12-01, Adorno): a note left mid-sentence at a page foot runs on at the next
            # page's foot with no marker; or the note ends a sentence and goes on as a new one under a
            # body paragraph left open ("... Existentialism raises" / "Nominalism parted company ...").
            # It went into the prose and cut the body paragraph in two
            _note_add(open_note, t)
            last_fn_page = pno
        elif in_notes[0] and len(t) < 100 and caps_title(re.sub(r"^[IVXLC]+\.\s+", "", t)) and cur:
            cur.append(("s2", t))  # "INTRODUCTION", "I. THE ONTOLOGICAL NEED" over their notes in the back
        elif sec_sz and abs(sz - sec_sz) < 0.06 and len(t) < 100 and cur:
            cur.append(("s2", t))
        elif sz < fn_cut and head_word.match(t) and not re.match(r"(chapter|part|book)\b", t, re.I):
            # ponytail: "Preface" in note type over its notes in the back (Jon 11-26) is no chapter
            cur.append(("p", t))
        elif printed and cur and head_word.match(t) and len(t) < 120 and not re.match(r"(chapter|part|book)\b", t, re.I):
            cur.append(("s2", t))  # "Introduction" over the notes in the back, "References": the printed contents lists no such chapter
        elif printed and cur and ch_title.match(t) and len(t) < 120:
            # (Jon 12-15) "Chapter 1. For a Pragmatics..." over its notes in the back, "Part 1: Choreographic
            # Ensembles" inside chapter 5: the printed contents lists neither, so a section, not a chapter
            cur.append(("s2", t))
        elif bms and pno < 25 and len(t) < 120 and sz >= h2_cut and re.search(r"\w\s+[ivxlc]{1,7}$", t):
            cur.append(("p", t))  # "The South Atlantic xii": a row of the list of maps, not a chapter
        elif bm_toc is not None and pno < bm_first and len(t) < 120 and (sz >= h2_cut or head_word.match(t)):
            cur.append(("p", t))
        elif (head_word.match(t) or ch_title.match(t)) and len(t) < 120:
            in_index[0] = t.strip().lower() == "index" and pno >= len(doc) * 0.6
            flush()
            cur.append(("h1", re.sub(r"^(chapter|part)\s+\|", r"\1 1", t, flags=re.I)))
        elif printed and cur and len(t) < (200 if re.match(r"\d{1,2}\.\s", t) else 120) and not OPEN_END.search(t) and re.search(r"[A-Za-z]{3}", t) \
                and (title_sz and abs(sz - title_sz) < 0.06 or sz >= h2_cut):
            # ponytail (anotherlevl 12-12, Thinking, Fast and Slow): the printed contents names the chapters;
            # a heading it does not list ("Origins", "Speaking of Anchors") is a section of the chapter, not
            # a chapter: 278 flat contents entries beside the book's 50
            if cur[-1][0] == "s2" and last_blk[0] == cur[-1][1].rsplit(" ", 1)[-1] or cur[-1][0] == "s2" and last_blk[0] \
                    and cur[-1][1].endswith(last_blk[0]):
                if last_blk[2] == pno and abs(last_blk[1] - sz) < 0.3 and 0 < y - last_blk[3] < sz * 2.2 \
                        and not re.search(r"[.!?:]$", cur[-1][1]):
                    # (Ali 12-20, Pre-Rotation Book) a callout over two lines ("Common after thrombolysis, may
                    # indicate reperfusion" / "but can be life-threatening!") was two contents entries
                    cur[-1] = ("s2", cur[-1][1] + " " + t)
                    continue
            if re.search(r"\w[.!]$", t) and len(t.split()) >= 3:
                cur.append(("p", t))  # (Ali 12-20) "ABG is performed.", "BP: 106/67 mmHg." in a case box set big: sentences
                continue
            cur.append(("s2", t))
        elif title_sz and abs(sz - title_sz) < 0.06 and len(t) < 120 and re.search(r"[A-Za-z]{3}", t):
            flush()
            cur.append(("h1", t))
        elif VERSE_BREAK in t and open_para() >= 0 and VERSE_BREAK in cur[open_para()][1] \
                and t[:1].islower() and not SENT_END.search(cur[open_para()][1]):
            k = open_para()  # a poem or list that runs on over the page: one block, line breaks kept
            cur[k] = ("p", cur[k][1] + VERSE_BREAK + t)
        elif continues(t, sz):
            # ponytail: a block that picks up a sentence the last one left open (a new page, or
            # an OCR text layer that cut the paragraph into blocks) is the same paragraph. Pictures
            # between the halves stay where they are, after the joined paragraph.
            k = open_para()
            prev = cur[k][1]
            if prev.endswith("-") and prev[-2:-1].isalpha():
                _hy_note(prev[:-1], t)
            glue = prev[:-1] if prev.endswith("-") and prev[-2:-1].isalpha() else \
                prev if t[:1] in "—…" else prev + " "
            cur[k] = ("p", glue + t)
        elif sz >= h2_cut and len(t) < 120 and not OPEN_END.search(t) and ocr and not size_head(t):
            if any(c.isalpha() for c in t) and WORD3.search(t):
                cur.append(("p", t))  # big but not a heading: a verse, a quoted letter
        elif sz >= h2_cut and not ocr and len(t) < 120 and re.search(r"[A-Za-z]", t) \
                and not re.search(r"[^\W\d_]{3}", t) and not re.fullmatch(r"[\dIVXLCivxlc.\s]+", t) \
                or sz >= h2_cut and not ocr and len(t) < 40 and re.search(r"[\u02da\u00b0%]", t) and not re.search(r"[a-z]{3}", t):
            # ponytail: a notation set big ("-o-oo--oo--o oo-oo-", Schizoanalytic Cartographies 11-23)
            # has letters but no word; it came out as a chapter. A heading has a word or a number.
            cur.append(("p", t))
        elif bms and pno < bm_first and sz >= h2_cut and len(t) < 120 and any(k in ("h1", "h2") for k, _ in cur):
            # ponytail: the title page before the outline's first entry ("The Political Clinic",
            # "Psychoanalysis and Social Change", "in the Twentieth Century", author) is one entry (Jon 11-26)
            cur.append(("p", t))
        elif deep and cur and pno >= bm_first and h2_cut <= sz < h1_cut and len(t) < 120 and not OPEN_END.search(t) \
                and re.search(r"[^\W\d_]{3}", t):
            # "ECG" of a margin icon on 20 pages is no section of any of them
            lone = len(t.split()) == 1 and sum(b[3] == t for b in blocks if isinstance(b[3], str)) >= 4
            cur.append(("p" if lone else "s3", t))  # (Ali 12-18) "THE WIRING DIAGRAM OF THE HEART" under "The electricity of the heart"
        elif sz >= h1_cut and len(t) < 120 and not OPEN_END.search(t):
            if not (ocr and named >= 3):
                flush()  # ponytail: an OCR scan with its own "Chapter N" lines splits on those only
            cur.append(("h1", t))
        elif sz >= h2_cut and len(t) < 120 and not OPEN_END.search(t):
            if not (ocr and named >= 3):
                flush()
            cur.append(("h2", t))
        else:
            cur.append(("p", t))
    flush()
    # ponytail: a heading printed on two lines can come out as heading "... THE ES-" plus a caps scrap
    # "SENCE" in body type (Paramattha 11-21). A heading ending mid-word takes the scrap back.
    for ch in chapters:
        k = 0
        while k + 1 < len(ch):
            kind, t = ch[k]
            nk, nt = ch[k + 1]
            caps_line = kind == "p" and isinstance(t, str) and len(t) < 80 and t.upper() == t
            if (kind in ("h1", "h2", "s2", "s3") or caps_line) and isinstance(t, str) and re.search(r"[A-Z]-$", t) \
                    and nk == "p" and isinstance(nt, str) and len(nt) < 60 and nt.upper() == nt:
                ch[k] = (kind, t[:-1] + nt)
                del ch[k + 1]
                continue
            k += 1
    _tidy_heads(chapters, blocks)
    # a few words above the title ("OPEN FORUM", a journal's section label) were a chapter of
    # their own; put them under the title instead
    if len(chapters) > 1 and all(k == "p" for k, _ in chapters[0]) \
            and sum(len(t) for _, t in chapters[0]) < 60 and chapters[1][0][0] in ("h1", "h2"):
        label = chapters.pop(0)
        chapters[0][1:1] = label
    # ponytail: a section that starts mid-page takes the notes printed at that page's foot,
    # even when their markers sit in the section before (notes 22-23 landed under References,
    # reddit 11-16). Move a note back when only the previous chapter carries its marker.
    for k in range(1, len(chapters)):
        def says(ch, sup):
            return any(sup in t for kind, t in ch if kind != "fn" and isinstance(t, str))
        keep, back = [], []
        for item in chapters[k]:
            m = re.match(r"(\d{1,3}) ", item[1]) if item[0] == "fn" else None
            sup = m.group(1).translate(SUP) if m else ""
            (back if sup and not says(chapters[k], sup) and says(chapters[k - 1], sup) else keep).append(item)
        if back:
            chapters[k] = keep
            chapters[k - 1].extend(back)
    # ponytail: a chapter title set in a decorative face OCRs to junk ("LIF6 BeCINSXT KJXNSI")
    # while the same title as a plain running head reads clean ("LIFE BEGINS AT NANSI"). Running
    # heads are dropped above, but they still spell the title, so a heading close to one takes it.
    if ocr and top_heads:
        for ch in chapters:
            for k, (kind, t) in enumerate(ch):
                if kind in ("h1", "h2") and isinstance(t, str) and t not in top_heads and len(t) >= 8:
                    best = max(top_heads, key=lambda h: SequenceMatcher(None, t.upper(), h.upper()).ratio())
                    if SequenceMatcher(None, t.upper(), best.upper()).ratio() >= 0.6:
                        ch[k] = (kind, best)
    return chapters


def _rest(kind: str, total: int, v: str = "") -> tuple[str, str, tuple]:
    """The offer for the rest of a scan, the same one the page makes: (offer, price, (link, link text)).

    12-18: the free part's last page said $5 to everyone; 62 of 72 readers had been offered $1 or $3."""
    offer, price = ("layer", LAYER_PRICE) if kind == "layer" else (
        ("short", "$3") if total <= SHORT_MAX_PAGES else ("onebook", "$5"))
    link = f"https://epub.ftak.net/go/{offer}?why=epub" + (f"&v={v}" if v else "")
    return offer, price, (link, f"Get the whole book - {price}")


@app.post("/convert")
async def convert(request: Request, f: UploadFile = File(...), title: str = Form(""), author: str = Form(""),
                  email: str = Form(""), preview: str = Form(""), free: str = Form(""), ai: str = Form(""),
                  scan_free: str = Form(""), as_comic: str = Form("", alias="look")):
    throttle(request)
    ref = ref_of(request)
    key = shelf_key(request)  # ponytail: a paying subscriber gets a bigger ceiling, no account needed
    raw = await f.read()
    kb_in = len(raw) // 1024
    # ponytail: a worker killed for memory leaves no log line, so note the size before the heavy work
    # ponytail (12-12, K L, $5 one-book, 758-page scan): a ?paid= purchase logged paid=false, so the deploy
    # guard (scripts/paid_busy.py) saw no paid job and two redeploys killed the book 28 and 50 min in
    event("start", request, kb=kb_in, paid=bool(key or request.query_params.get("paid") or free))
    def work():
        nonlocal author  # ponytail: reassigned from the PDF metadata below
        # ponytail: ?paid=CHECKOUT_ID is the $5 one-book, converted on the spot by the converter
        cid = (request.query_params.get("paid") or "")[:80]
        digest = hashlib.sha256(raw).hexdigest()[:32]
        book_max = onebook_ok(cid, digest) if cid else 0
        book = bool(book_max)
        if cid and not book:
            log(False, 0, kb_in, 0, "paid-refused", ref, request=request)
            raise HTTPException(402, "this checkout is not confirmed as paid, or it already converted a "
                                f"different book. Reply to the Polar receipt or email {SHELF_MAIL}")
        freeb = bool(free) and not key and not book and freebook_ok(free[:40], digest)
        if free and not freeb and not key and not book:
            log(False, 0, kb_in, 0, "free-refused", ref, request=request)
            raise HTTPException(402, "this free book was already used on a different file. The next book is $5, "
                                "or $10 for 30 days of unlimited books")
        if freeb:
            book_max = SHELF_MAX_PAGES
        paid = bool(key or book or freeb)
        max_pages = SHELF_MAX_PAGES if key else (book_max or MAX_PAGES)
        max_mb = SHELF_MAX_MB if paid else MAX_MB
        if len(raw) > max_mb * 1024 * 1024:
            log(False, 0, kb_in, 0, "too big", ref, email.strip()[:120], request=request)
            raise HTTPException(413, f"over {max_mb}MB - one book is $5 (up to 2,000 pages)"
                if not paid else f"over {max_mb}MB, that is the top of the paid tier, email {SHELF_MAIL} and we will raise your limit")
        if not (f.filename or "").lower().endswith(".pdf") or not raw.startswith(b"%PDF"):
            raise HTTPException(400, "PDF only in v1")
        try:
            doc = pymupdf.open(stream=raw, filetype="pdf")
        except Exception:
            log(False, 0, kb_in, 0, "unreadable pdf", ref, request=request)
            raise HTTPException(400, "unreadable PDF")
        if doc.needs_pass:
            doc.close()
            log(False, 0, kb_in, 0, "encrypted pdf", ref, request=request)
            raise HTTPException(400, "this PDF is password protected, remove the password and upload it again")
        if book and paid_checkout(cid, LAYER_PRODUCT) and not _ocr_layer(doc):
            doc.close()  # ponytail: the $1 is for a scan that already has text; the checkout stays unused
            log(False, 0, kb_in, 0, "layer-wrong-kind", ref, request=request)
            raise HTTPException(402, "this $1 checkout covers a scanned book that already has a text layer, "
                                f"and this PDF is not one. Reply to the Polar receipt or email {SHELF_MAIL} "
                                "and we will sort it out")
        total = len(doc)
        # (12-24, a buyer's 436-page manga) the text converter keeps the words and loses the drawings, so a comic
        # goes to comics.py: one picture a page, no OCR. look=text or look=pages is the reader's own choice
        comic = as_comic == "pages" or (as_comic != "text" and comics.is_comic(doc))
        pack = bool(key) and key_credits(key) is not None
        if pack:
            # ponytail: a credit key pays per book by what it needs; refuse before the work, not after
            kind = "text" if comic else "layer" if DRIVE_REFRESH and _ocr_layer(doc) else ("text" if _text_blocks(doc) else "ocr")
            need, left = credit_cost(kind, total), credits_left(key)
            if need > left:
                doc.close()
                log(False, total, kb_in, 0, "credits-short", ref, request=request)
                raise HTTPException(402, f"this book needs {need} credits and your key has {left} left. "
                                    "Another 500 credits are $5: epub.ftak.net/go/pack")
            _AI_PAGES.set((left - need) // AI_CREDITS if ai == "1" and kind != "text" else 0)
        # ponytail: a long book gets its first pages free, so the $5 is for a book they have already seen work
        cut_pages = preview == "1" and not paid and total > max_pages
        cap = ""  # ponytail: "pages:380" / "ocr:246" tells the page to pitch $5 after the free part, one upload instead of two
        if cut_pages:
            log(False, total, kb_in, 0, "too many pages", ref, email.strip()[:120], request=request)  # same cap stat as before
            cap = f"pages:{total}"
            doc = _first_pages(doc, max_pages)
        if len(doc) > max_pages:
            n0 = len(doc)
            doc.close()
            log(False, n0, kb_in, 0, "too many pages", ref, email.strip()[:120], request=request)
            raise HTTPException(413, f"over {max_pages} pages ({n0} here) - one book is $5 (up to 2,000 pages)"
                if not paid else f"{n0} pages is over the {max_pages}-page limit of this purchase. Email {SHELF_MAIL} "
                f"with your checkout ID and we will raise the limit for your book, no extra charge")

        doc = ligfix.repair(doc, LIG_KEYS, LIG_WORDS)  # "Te", "frst": joined letters the text layer cuts to one

        def done(data: bytes, pages: int, kind: str):
            log(True, pages, kb_in, len(data) // 1024, kind, ref, email.strip()[:120], request=request)
            if kind.startswith(("layer", "ocr")):
                _frag_later(data, ref, pages, kind)
            if pack:
                k = "layer" if kind.startswith("layer") else ("ocr" if kind.startswith("ocr") else
                                                              ("text" if kind in ("", "pages-preview", "comic") else ""))
                spent = credit_cost(k, pages) if k else 0
                credits_use(key, spent)
                event("credits", request, spent=spent, kind=k, pages=pages, left=credits_left(key))
            if book:
                onebook_use(cid, digest)
                event("paid_convert", request, checkout_id=cid, pages=pages)
            if freeb:
                freebook_use(free[:40], digest)
                event("free_convert", request, pages=pages)
            hdr = {"Content-Disposition": _epub_disp(f.filename)}
            if cap:
                hdr["X-Cap"] = cap
            return Response(data, media_type="application/epub+zip", headers=hdr)

        npages = len(doc)
        meta = doc.metadata or {}
        # ponytail: most PDFs carry their own /Title and /Author, so the two fields are usually a no-op
        meta_title = (meta.get("title") or "").strip()
        meta_author = (meta.get("author") or "").strip()
        if _JUNK_TITLE.match(meta_title):
            if re.match(r"irfanview|camscanner|adobe scan", meta_title, re.I):
                meta_author = ""  # (Silver) the scanning program's own user, not who wrote the book
            meta_title = ""
        guess_t, guess_a = ("", "") if (title and author) or (meta_title and meta_author) \
            else cover_title_author(doc)
        safe_title = (title or meta_title or guess_t
                      or (f.filename or "book").rsplit(".", 1)[0])[:120] or "book"
        if "_" in safe_title and " " not in safe_title:
            safe_title = safe_title.replace("_", " ")  # "Into_the_Blue" on the Kindle shelf -> "Into the Blue"
        author = (author or meta_author or guess_a)[:120]
        if comic:
            kind = "layer" if DRIVE_REFRESH and _ocr_layer(doc) else ("ocr" if not _text_blocks(doc) else "")
            cut = bool(kind) and not paid and npages > FREE_OCR_PAGES  # the same free part and price as any scan
            if cut and "1" not in (preview, scan_free):
                doc.close()
                log(False, npages, kb_in, 0, "ocr-wall", ref, email.strip()[:120], request=request)
                raise HTTPException(402, (f"scanned PDF with a text layer ({npages} here) - free reads the first "
                                          f"{FREE_OCR_PAGES} pages, the whole book is {LAYER_PRICE}") if kind == "layer" else
                                    f"scanned PDF ({npages} here) - free OCR reads the first {FREE_OCR_PAGES} pages, the whole book is $5")
            end, buy = "", None
            if cut:
                cap = f"{kind}:{total}"
                _job_note(scan=cap)
                if not cut_pages:
                    log(False, total, kb_in, 0, "ocr-wall", ref, email.strip()[:120], request=request)
                doc = _first_pages(doc, FREE_OCR_PAGES)
                _, price, buy = _rest(kind, total, vid_of(request))
                end = f"This is the free preview: the first {FREE_OCR_PAGES} of {total} pages. The whole book is {price} at epub.ftak.net."
            elif cut_pages:
                end = f"This is the free preview: the first {max_pages} of {total} pages. The whole book is $5 at epub.ftak.net."
            cap = (cap or ":") + ":comic"  # "layer:436:comic", or "::comic" for a whole book: the page says what it did
            data = comics.build(doc, safe_title, author, doc_lang(doc), end, buy)
            n = len(doc)
            doc.close()
            event("comic", request, pages=n, total=total, paid=paid, look=as_comic[:5], mb=len(data) >> 20)
            return done(data, n, "comic-preview" if cut or cut_pages else "comic")
        if DRIVE_REFRESH and _ocr_layer(doc):
            # ponytail (11-21): a scan with someone else's OCR layer is a scan, so it is read again
            # (layer_scan_pages) under the scan limits: 20 free pages, the whole book paid. Its old
            # layer was the book before, 150 free pages of misreads and handwriting.
            cut = "1" in (preview, scan_free) and not paid and npages > FREE_OCR_PAGES
            if npages > FREE_OCR_PAGES and not paid and not cut:
                doc.close()
                log(False, npages, kb_in, 0, "ocr-wall", ref, email.strip()[:120], request=request)
                raise HTTPException(402, f"scanned PDF with a text layer ({npages} here) - free reads the first "
                                    f"{FREE_OCR_PAGES} pages, the whole book is {LAYER_PRICE}")
            if cut:
                cap = f"layer:{total}"  # scan_free (12-17): the first upload gives the free part, no second one
                _job_note(scan=cap)
                if not cut_pages:
                    log(False, total, kb_in, 0, "ocr-wall", ref, email.strip()[:120], request=request)
                doc = _first_pages(doc, FREE_OCR_PAGES)
            elang = doc_lang(doc)
            thumbs = {}
            pics = layer_pics(doc)
            ital = {}
            pages = layer_scan_pages(doc, elang, key or (f"co:{cid}" if book else ""), paid=paid, thumbs=thumbs,
                                     pics=pics, italics=ital)
            event("layer_scan", request, pages=len(doc), total=total, paid=paid, ok=bool(pages))
            texts = [t for t, _ in pages or []]
            if pages and ocr_ok(texts):
                figs = _scan_figures(doc, pages, pics)
                cover = scan_cover(doc, texts, figs)
                scan_title_pages(doc, texts, figs, safe_title)
                texts = _place_pics(doc, _exhibits(doc, texts, figs, pics, thumbs), figs, pics)
                chapters = ocr_chapters(texts, figs, pdf_toc(doc), pdf_subs(doc))
                if cut:
                    _, price, buy = _rest("layer", total, vid_of(request))
                    chapters.append([("h1", "The rest of this book"),
                        ("p", f"This is the free preview: the first {FREE_OCR_PAGES} of {total} pages. "
                              f"The whole book is {price} at epub.ftak.net, converted on the spot.")])
                data = build_epub(chapters, safe_title, author[:120], elang, cover, scan_italics(doc, ital), cover_page=True,
                                  buy=buy if cut else None, pages=pagelist.of_doc(doc, texts),
                                  credit=not (key or book))
                doc.close()
                return done(data, len(texts), "layer-preview" if cut else "layer")
            npages = len(doc)  # Drive failed: the old layer, as before (cut to the free part if cut)
        blocks = _text_blocks(doc)
        if not blocks:
            # scanned PDF: OCR is the only thing that helps before falling back
            cut = "1" in (preview, scan_free) and not paid and npages > FREE_OCR_PAGES
            if npages > FREE_OCR_PAGES and not paid and not cut:
                doc.close()
                log(False, npages, kb_in, 0, "ocr-wall", ref, email.strip()[:120], request=request)
                raise HTTPException(402, f"scanned PDF ({npages} here) - free OCR reads the first "
                                    f"{FREE_OCR_PAGES} pages, the whole book is $5")
            if cut:
                cap = f"ocr:{total}"
                _job_note(scan=cap)
                if not cut_pages:
                    log(False, total, kb_in, 0, "ocr-wall", ref, email.strip()[:120], request=request)
                doc = _first_pages(doc, FREE_OCR_PAGES)  # ponytail: the free taste of a long scan, then the wall
            if npages <= (min(PAID_OCR_MAX_PAGES, max_pages) if paid else FREE_OCR_PAGES) or cut:
                tlang, elang = ocr_lang(doc)
                pics, confs, look = {}, {}, {}
                pages = ocr_doc(doc, layout=True, lang=tlang, pics=pics, confs=confs, look=look) or []
                # ponytail (11-23): a $3/$5 one-book buyer has a checkout, not a key, so their scan stayed raw
                # Tesseract ("many characters garbled", refund asked, 74-p scan 11-22). Every paid run gets
                # Drive's free re-read of unsure pages; the AI pass still needs a Library key.
                drive_raw, ital = {}, {}
                if pages and (paid or elang in RTL_LANGS):
                    reread_pages(doc, pages, confs, elang, key, every=elang in RTL_LANGS, raw=drive_raw, italics=ital, look=look)
                texts = [t for t, _ in pages]
                if ocr_ok(texts):
                    figs = _scan_figures(doc, pages, pics, look)
                    cover = scan_cover(doc, texts, figs)
                    scan_title_pages(doc, texts, figs, safe_title)
                    author = author or running_author(look, safe_title)
                    chapters = arabic_chapters(texts, drive_raw, figs) if elang in RTL_LANGS \
                        else ocr_chapters(texts, figs, pdf_toc(doc), pdf_subs(doc), look)
                    weak = weak_pages(pages, confs)
                    if weak:
                        chapters.append(check_chapter(weak, len(texts)))
                        event("weak_ocr", request, pages=len(texts), weak=len(weak), paid=paid)
                    if cut:
                        _, price, buy = _rest("ocr", total, vid_of(request))
                        chapters.append([("h1", "The rest of this book"),
                            ("p", f"This is the free preview: the first {FREE_OCR_PAGES} of {total} pages. "
                                  f"The whole book is {price} at epub.ftak.net, converted on the spot.")])
                    data = build_epub(chapters, safe_title, author[:120], elang, cover, scan_italics(doc, ital, look), cover_page=True,
                                      buy=buy if cut else None, pages=pagelist.of_doc(doc, texts),
                                  credit=not (key or book))
                    doc.close()
                    return done(data, len(texts), "ocr-preview" if cut else ("ocr+fig" if figs else "ocr"))
            # ponytail: calibre still last resort (image-only epub beats error)
            doc.close()
            fb = calibre_convert(raw)
            if fb:
                return done(fb, npages, "calibre-fallback")
            big = npages > PAID_OCR_MAX_PAGES
            log(False, npages, kb_in, 0, "scan-over-ocr-cap" if big else "scan-no-text", ref, request=request)
            raise HTTPException(422, f"scanned PDF, {npages} pages, too long to OCR in one go. Email it to "
                                f"{SHELF_MAIL} and we will raise the limit for your file"
                if big else "scanned PDF — OCR found no readable text (photo of handwriting?)")
        chapters = _structure(blocks, doc)
        if ligfix.lost_letters("\n".join(t for ch in chapters for _, t in ch if isinstance(t, str))):
            event("suspect", request, why="lost-letters", pages=len(doc), ch=len(chapters), ocr_layer=_ocr_layer(doc))
        why = _suspect(chapters, len(doc))
        if why:
            event("suspect", request, why=why, pages=len(doc), ch=len(chapters), ocr_layer=_ocr_layer(doc))
            if (key or book) and not cut_pages:  # paid books only: the AI read costs per page
                try:
                    alt = suspect_rebuild(doc, key=key or (f"co:{cid}" if book else ""))
                except Exception as e:
                    print(f"suspect_rebuild: {type(e).__name__}: {str(e)[:120]}", flush=True)
                    alt = None
                fixed = bool(alt) and not _suspect(alt, len(doc))
                event("suspect_fixed", request, why=why, pages=len(doc), ch=len(chapters),
                      ch_ai=len(alt or []), ok=fixed)
                if fixed:
                    chapters = alt
        if cut_pages:
            chapters.append([("h1", "The rest of this book"),
                ("p", f"This is the free preview: the first {max_pages} of {total} pages. "
                      "The whole book is $5 at epub.ftak.net, converted on the spot.")])

        data = build_epub(chapters, safe_title, author[:120], doc_lang(doc), text_cover(doc), italic_runs(doc),
                          bold=bold_runs(doc), colours=head_colours(doc),
                          pages=pagelist.of_doc(doc), credit=not (key or book))
        _lint_later(raw, data, ref, npages)
        # ponytail: nothing stored, files die with request — matches their privacy pitch for free
        doc.close()
        return done(data, npages, "pages-preview" if cut_pages else "")

    def traced():
        # ponytail: a crash used to leave only a traceback on stdout, so /stats never saw it.
        # log the exception type and where it broke; the file itself is never kept
        try:
            if kb_in > BIG_MB * 1024:
                import fcntl
                with open(BIG_LOCK, "w") as lk:
                    fcntl.flock(lk, fcntl.LOCK_EX)  # released when the file closes
                    return work()
            return work()
        except HTTPException:
            raise
        except Exception as e:
            log(False, 0, kb_in, 0, crash_reason(e), ref, email.strip()[:120], request=request)
            raise

    if request.headers.get("x-job") == "1":
        # ponytail: the page polls /job/<id>, so no request runs past railway's 5-minute idle cut
        cid = (request.query_params.get("paid") or "")[:80] or key_checkout(key)
        retry_of = (request.headers.get("x-retry-of") or "")[:40]
        if re.fullmatch(r"[0-9A-Za-z_-]{20,40}", retry_of) and (JOB_DIR / f"{retry_of}.json").exists():
            _job_write(retry_of, state="retried")  # the tab re-sent it after a server restart: no sorry-mail
            event("job_retried", request, job=retry_of[:6])
        jid = _job_start(traced, email, re.sub(r"[\r\n]", " ", f.filename or "book.pdf")[:200],
                         cid=cid, owner=key or cid)
        return JSONResponse({"job": jid}, status_code=202)
    # ponytail: off the event loop, so one heavy book no longer freezes the site for everyone else
    return await run_in_threadpool(traced)

def _proc_start(pid: int) -> str:
    """Kernel start time of a process ("" where /proc is missing), so a reused pid is not mistaken for ours."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return ""


_PROC = f"{os.getpid()}:{_proc_start(os.getpid())}"


def _proc_alive(tag: str) -> bool:
    try:
        pid, start = tag.split(":", 1)
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (ValueError, PermissionError):
        return True  # unreadable tag or someone else's process: don't call it dead
    return not start or _proc_start(int(pid)) == start


def _job_write(jid: str, **state):
    if state.get("state") in ("queued", "running"):
        state["proc"] = _PROC  # ponytail (12-05, P-worker-death): which uvicorn worker owns the job
    tmp = JOB_DIR / f"{jid}.json.tmp"
    tmp.write_text(json.dumps({"t": time.time(), **state}))
    tmp.replace(JOB_DIR / f"{jid}.json")


_JOB_NOW = threading.local()  # the job this runner thread is working on, for _job_note


def _job_note(**note):
    """Tell the polling page something while its book is still converting (12-17: "this is a scan"). Notes add up."""
    jid = getattr(_JOB_NOW, "jid", "")
    if jid:
        _JOB_NOW.note = {**getattr(_JOB_NOW, "note", {}), **note}
        _job_write(jid, state="running", paid=_JOB_NOW.paid, **_JOB_NOW.note)


def _job_part(done: float, lo: int = 0, hi: int = 100):
    """How much of the book is done, for the clock on the page: `done` (0 to 1) of the step from lo to hi percent.
    Never goes back. (Linda 12-26: a clock alone "stopped for a long time", so they restarted a running book)"""
    pct = int(lo + (hi - lo) * min(1.0, done))
    if getattr(_JOB_NOW, "jid", "") and pct > getattr(_JOB_NOW, "note", {}).get("pct", 0):
        try:
            _job_note(pct=pct)
        except OSError:
            pass  # a full disk must not fail the book over its clock


def _parted(it, n: int, lo: int, hi: int):
    """The same items, telling the page as each one comes."""
    for k, x in enumerate(it):
        _job_part((k + 1) / max(1, n), lo, hi)
        yield x


def _job_sweep():
    now = time.time()
    try:
        for f in KEEP_DIR.iterdir():
            if now - f.stat().st_mtime > KEEP_DAYS * 86400:
                f.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        for f in JOB_DIR.iterdir():
            age = now - f.stat().st_mtime
            if f.suffix == ".got" and age > GOT_GRACE:
                _job_drop(f.stem)
            elif age > JOB_TTL:
                # ponytail: a 2,000-page paid scan runs for well over an hour; its status file must outlive the TTL
                if f.suffix == ".json" and age < JOB_MAX_RUN and '"running"' in f.read_text()[:200]:
                    continue
                f.unlink(missing_ok=True)
    except OSError:
        pass


def _keep_book(jid: str, data: bytes):
    """A paid book's copy for KEEP_DAYS, served by /job/{jid}/epub once the job's own file is gone."""
    try:
        KEEP_DIR.mkdir(parents=True, exist_ok=True)
        (KEEP_DIR / f"{jid}.epub").write_bytes(data)
        try:
            (KEEP_DIR / f"{jid}.name").write_text((JOB_DIR / f"{jid}.name").read_text())
        except OSError:
            pass
        cid = _read(JOB_DIR / f"{jid}.cid")
        if cid:
            (KEEP_DIR / f"{jid}.cid").write_text(cid)
    except OSError as e:
        print(f"keep: {e}", flush=True)


def _read(p: Path) -> str:
    try:
        return p.read_text().strip()
    except OSError:
        return ""


def _mailed_already(jid: str, cid: str) -> bool:
    """This checkout's book went out by mail in the last hour (a reload can convert the same book twice)."""
    for f in KEEP_DIR.glob("*.sent"):
        if f.stem != jid and time.time() - f.stat().st_mtime < 3600 and _read(f) == cid:
            return True
    return False


def _mail_link(jid: str, to: str, name: str):
    """Mail the finished book MAIL_AFTER seconds later: attached when it fits, and always with its link.
    12-25 (a buyer, r/eink): they tapped Download on an iPhone, could not find the file, and the link mail was lost
    too. A one-book buyer gets the mail even after a download in the tab; everybody else only if nobody took it."""
    time.sleep(MAIL_AFTER)
    kept = (KEEP_DIR / f"{jid}.epub").exists()
    cid = _read(KEEP_DIR / f"{jid}.cid")
    one = kept and bool(cid) and onebook_pages(cid) > 0
    if one:
        if _mailed_already(jid, cid):
            return
    elif not (JOB_DIR / f"{jid}.epub").exists() or (JOB_DIR / f"{jid}.got").exists():
        return  # ponytail: downloaded in the tab already, no mail
    src = (KEEP_DIR if kept else JOB_DIR) / f"{jid}.epub"
    try:
        data = src.read_bytes() if src.stat().st_size <= MAIL_ATTACH_MAX else b""
    except OSError:
        data = b""
    title = re.sub(r"\.pdf$", "", name, flags=re.I)
    body = ((f"Your EPUB of {name} is attached to this mail.\n\nYou can also download it here:\n" if data else
             f"Your EPUB of {name} is ready:\n\n") + f"https://epub.ftak.net/job/{jid}/epub\n\n"
            + (f"The link works for {KEEP_DAYS} days, as often as you like. " if kept else
               "The link works once and for about an hour after the conversion finished, then the file is deleted. "
               "If it has expired, upload the PDF again.")
            + "\n\nIf anything looks wrong, reply with a screenshot of that page and I will fix it and send you a new copy.\n\nKrishav, ftak EPUB")
    subject = f"Your EPUB is ready: {name}"
    if data:
        ok, err = _send_mail(to, subject, body, attach=(re.sub(r'[\\/:*?"<>|\r\n]', " ", title)[:120] + ".epub", data))
        if not ok:  # the attachment was refused: the link alone still gets them the book
            ok, err = _send_mail(to, subject, body.replace(" is attached to this mail.\n\nYou can also download it here:\n", " is ready:\n\n"))
            data = b""
    else:
        ok, err = _send_mail(to, subject, body)
    if ok:
        event("link_mailed", None, job=jid[:6], sender=ok, attached=bool(data))
        if one:
            (KEEP_DIR / f"{jid}.sent").write_text(cid)
    else:
        event("link_mail_failed", None, job=jid[:6], err=err)


def onebook_job(cid: str) -> dict:
    """The book this checkout already has: {"job", "name", "done"}, or {}. A reload of the paid page used to show
    an empty upload box, so a buyer sent the same book three times (12-25)."""
    def named(d, jid):
        return _read(d / f"{jid}.name") or "book.pdf"
    try:
        done = [f for f in KEEP_DIR.glob("*.cid") if _read(f) == cid and f.with_suffix(".epub").exists()]
        if done:
            jid = max(done, key=lambda f: f.stat().st_mtime).stem
            return {"job": jid, "name": named(KEEP_DIR, jid), "done": True}
        for f in sorted(JOB_DIR.glob("*.cid"), key=lambda f: f.stat().st_mtime, reverse=True):
            if _read(f) != cid:
                continue
            s = json.loads(_read(f.with_suffix(".json")) or "{}")
            if s.get("state") in ("queued", "running") and _proc_alive(s.get("proc") or ""):
                return {"job": f.stem, "name": named(JOB_DIR, f.stem), "done": False}
    except (OSError, ValueError):
        pass
    return {}


def _job_mail_to(jid: str, email: str = "", cid: str = "") -> str:
    """Who gets the book by mail: the email typed on the page, one added while it ran, else the buyer's Polar email."""
    to = (email or "").strip()
    if not to:
        try:
            to = (JOB_DIR / f"{jid}.mail").read_text().strip()
        except OSError:
            to = ""
    if not to and cid:
        to = _order_email(cid)
    return to if re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}", to) else ""


# ponytail (12-20, P-worker-death root cause): a 30 MB free PDF killed its uvicorn worker twice in a row
# (OtFXAR, NSbV1T, ~6m45s in each time). PyMuPDF holds the GIL inside one long native call, the worker could
# not answer uvicorn's health ping for 120 s, and uvicorn killed it with every book it held. Each book now
# converts in a forked child: the worker only waits (GIL free), a stuck book hits its own time limit, and a
# crash (segfault, OOM kill) fails that one book instead of the worker. Linux only: on the Mac the tests run
# in-process, macOS frameworks are not fork-safe.
import sys  # noqa: E402
JOB_FORK = sys.platform.startswith("linux") and os.environ.get("JOB_FORK", "1") != "0"
FREE_JOB_LIMIT = 30 * 60  # a free book still converting after 30 min is stuck; paid books get JOB_MAX_RUN


class _JobCrash(Exception):
    """The forked child gave no result: it timed out or died."""


def _job_child(jid: str, work):
    """In the forked child: convert, hand the result to the parent as two files, exit. Never returns."""
    import signal
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, signal.SIG_DFL)  # uvicorn's handlers belong to the worker
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG: die with the worker
    except Exception:
        pass
    # a lock another thread held at fork time stays locked forever in the child: fresh ones
    global _JOB_LIVE_LOCK, _SHARP_LOCK, _DRIVE_LOCK
    _JOB_LIVE_LOCK, _SHARP_LOCK, _DRIVE_LOCK = threading.Lock(), threading.Lock(), threading.Lock()
    sys.stdout = open(1, "w", buffering=1, closefd=False)
    sys.stderr = open(2, "w", buffering=1, closefd=False)
    try:
        resp = work()
        (JOB_DIR / f"{jid}.out").write_bytes(resp.body)
        res = {"ok": 1, "cap": resp.headers.get("x-cap", "")}
    except HTTPException as e:
        res = {"status": e.status_code, "detail": str(e.detail)}
    except BaseException:
        traceback.print_exc()
        res = {"status": 500}
    try:
        tmp = JOB_DIR / f"{jid}.res.tmp"
        tmp.write_text(json.dumps(res))
        tmp.replace(JOB_DIR / f"{jid}.res")
    except OSError:
        pass
    for t in threading.enumerate():  # the parent already has the book; the lint check finishes here
        if t is not threading.current_thread():
            t.join(600)
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(0)


def _reap(pid: int):
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass


def _job_fork(jid: str, work, limit: float):
    """Run work() in a forked child and return its Response; raise its HTTPException, or _JobCrash."""
    res_f, out_f = JOB_DIR / f"{jid}.res", JOB_DIR / f"{jid}.out"
    for f in (res_f, out_f):
        f.unlink(missing_ok=True)
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if pid == 0:
        _job_child(jid, work)
    end, status = time.monotonic() + limit, None
    while not res_f.exists():
        got, st = os.waitpid(pid, os.WNOHANG)
        if got:
            status = st
            break
        if time.monotonic() > end:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
            status = "timeout"
            break
        time.sleep(0.5)
    if status is None:
        threading.Thread(target=_reap, args=(pid,), daemon=True).start()
    try:
        res = json.loads(res_f.read_text())
    except (OSError, ValueError):
        res = None
    res_f.unlink(missing_ok=True)
    if res is None:
        if status == "timeout":
            raise _JobCrash(f"timeout {int(limit)}s")
        sig = os.WTERMSIG(status) if status is not None and os.WIFSIGNALED(status) else 0
        raise _JobCrash(f"signal {sig}" if sig else f"exit {os.WEXITSTATUS(status) if status is not None else '?'}")
    if res.get("ok"):
        body = out_f.read_bytes()
        out_f.unlink(missing_ok=True)
        return Response(body, media_type="application/epub+zip",
                        headers={"X-Cap": res["cap"]} if res.get("cap") else None)
    if res.get("status") == 500 and not res.get("detail"):
        raise _JobCrash("crash")  # the child printed the traceback
    raise HTTPException(res["status"], res.get("detail") or "")


def _job_run(jid: str, work, email: str = "", name: str = "book", cid: str = ""):
    try:
        was = bool(json.loads((JOB_DIR / f"{jid}.json").read_text()).get("paid"))
    except (OSError, ValueError):
        was = False
    paid = bool(cid) or was
    _job_write(jid, state="running", paid=paid)
    _JOB_NOW.jid, _JOB_NOW.paid, _JOB_NOW.note = jid, paid, {}
    _dc_reset()  # drop caps noted for the last book on this thread are not this book's
    try:
        resp = _job_fork(jid, work, JOB_MAX_RUN if paid else FREE_JOB_LIMIT) if JOB_FORK else work()
        (JOB_DIR / f"{jid}.epub").write_bytes(resp.body)
        _job_write(jid, state="done", cap=resp.headers.get("x-cap", ""))
        if paid:
            _keep_book(jid, resp.body)
        # ponytail (12-12): paid books always go by mail too (the buyer's Polar email), so "you can close this
        # tab" is true; a pass key's book is still not mailed when the tab already downloaded it
        to = _job_mail_to(jid, email, cid)
        if RESEND_KEY and to:
            threading.Thread(target=_mail_link, args=(jid, to, name), daemon=True).start()
    except HTTPException as e:
        _job_write(jid, state="error", status=e.status_code, detail=str(e.detail))
    except _JobCrash as e:
        why = str(e)
        event("job_child_failed", None, job=jid[:6], why=why, paid=paid)
        slow = why.startswith("timeout")
        _job_write(jid, state="error", status=500, detail=(
            f"this book took too long to convert. Email it to {SHELF_MAIL} so we can fix the converter for it"
            if slow else f"the converter failed on this file. Email it to {SHELF_MAIL} so we can fix the "
            "converter for it and rerun it"))
        if why != "crash":  # a plain exception is in the log already; a kill or timeout is news
            threading.Thread(target=_send_mail, daemon=True, args=(
                SHELF_MAIL, f"[pdf2epub] book {why}{' (PAID)' if paid else ''}: {name}",
                f"Job {jid[:6]} ({why}) failed alone in its own process; the worker and other books kept going.")).start()
    except Exception:
        traceback.print_exc()
        _job_write(jid, state="error", status=500, detail="the converter failed on this file. Email it to "
                   f"{SHELF_MAIL} so we can fix the converter for it and rerun it")
    finally:
        _JOB_NOW.jid = ""


def _job_start(work, email: str = "", name: str = "book", cid: str = "", owner: str = "") -> str:
    JOB_DIR.mkdir(parents=True, exist_ok=True)
    _job_sweep()
    jid = secrets.token_urlsafe(18)
    _job_write(jid, state="queued", paid=bool(cid or owner))  # a pass key with no checkout is paid too (deploy guard)
    try:
        (JOB_DIR / f"{jid}.name").write_text(name)
        if cid:
            (JOB_DIR / f"{jid}.cid").write_text(cid)
        if email.strip():
            (JOB_DIR / f"{jid}.mail").write_text(email.strip()[:254])
    except OSError:
        pass
    owner = owner or cid
    with _JOB_LIVE_LOCK:
        busy = _JOB_LIVE[owner] if owner else 0
        if owner:
            _JOB_LIVE[owner] += 1
    # (0, 0) paid with nothing running, (0, n) paid with n books in already, (1, 0) free
    prio = (0, busy) if cid else (1, 0)
    _JOB_Q.put((prio, next(_JOB_SEQ), owner, _job_run, (jid, work, email, name, cid)))
    return jid


def _job_path(jid: str, ext: str) -> Path:
    if not re.fullmatch(r"[0-9A-Za-z_-]{20,40}", jid):
        raise HTTPException(404, "no such job")
    return JOB_DIR / f"{jid}.{ext}"


@app.get("/job/{jid}")
def job_status(jid: str):
    p = _job_path(jid, "json")
    try:
        s = json.loads(p.read_text())
    except (OSError, ValueError):
        raise HTTPException(404, "no such job")
    # ponytail (12-05, P-worker-death): a uvicorn worker died mid-book (no traceback, twice: 12-01, 12-05 on
    # ysvsr's paid batch) and its jobs said "running" until the tab gave up hours later. A dead owner = 503,
    # which the batch page retries after 30 s and the single page answers with "email it to us"
    if s.get("state") in ("queued", "running") and s.get("proc") and not _proc_alive(s["proc"]):
        s = _job_orphan(jid, s)
    return JSONResponse(s, headers={"Cache-Control": "no-store"})


ORPHAN_MAIL_AFTER = 180  # ponytail: the open tab re-sends the book within seconds; mail only if nobody did


def _job_orphan(jid: str, s: dict) -> dict:
    """Mark a job whose uvicorn worker died. The page re-sends the file on its own (it still has it)."""
    s = {"t": time.time(), "state": "error", "status": 503, "orphan": 1, "paid": s.get("paid", False),
         "detail": "the server restarted while converting this book. Upload it again; it is not your file"}
    try:
        _job_write(jid, **s)
    except OSError:
        pass
    event("job_orphaned", None, job=jid[:6], paid=s["paid"])
    return s


def _orphan_mail(jid: str, s: dict):
    """No tab re-sent an orphaned book: tell the reader (it is gone, the PDF is never kept) and tell us."""
    try:
        name = (JOB_DIR / f"{jid}.name").read_text()
    except OSError:
        name = "your book"
    try:
        cid = (JOB_DIR / f"{jid}.cid").read_text().strip()
    except OSError:
        cid = ""
    to = _job_mail_to(jid, "", cid)
    _job_write(jid, **{**s, "mailed": 1})
    if RESEND_KEY and to:
        body = (f"Sorry: our server restarted while it was converting {name}, so the book did not finish. "
                "It is on our side, not your file. We never keep your PDF, so please upload it again at "
                "https://epub.ftak.net (with your key link if you have one).\n\n"
                "If it fails again, reply to this email with a screenshot and the file name, and I will convert it "
                "and send you the EPUB myself.\n\nKrishav, ftak EPUB")
        ok, err = _send_mail(to, f"Your book didn't finish: {name}", body)
        event("orphan_mailed" if ok else "orphan_mail_failed", None, job=jid[:6], err=err or "")
    _send_mail(SHELF_MAIL, f"[pdf2epub] job orphaned{' (PAID)' if cid else ''}: {name}",
               f"Job {jid[:6]} died with its worker and no tab re-sent it. Reader mailed: {bool(to)}.")


def _orphan_watch():
    """Every minute: find books whose worker died (even with the tab closed) and mail when nobody re-sent them."""
    while True:
        time.sleep(60)
        try:
            for f in JOB_DIR.glob("*.json"):
                try:
                    s = json.loads(f.read_text())
                except (OSError, ValueError):
                    continue
                if s.get("state") in ("queued", "running") and s.get("proc") and not _proc_alive(s["proc"]):
                    _job_orphan(f.stem, s)
                elif (s.get("orphan") and s.get("state") == "error" and not s.get("mailed")
                      and time.time() - s.get("t", 0) > ORPHAN_MAIL_AFTER):
                    _orphan_mail(f.stem, s)
        except Exception:
            traceback.print_exc()


threading.Thread(target=_orphan_watch, daemon=True, name="orphan-watch").start()


@app.post("/job/{jid}/email")
async def job_email(jid: str, request: Request):
    """'Taking a while? Leave your email': the book is mailed when it is done (or now, if it already is)."""
    throttle(request)
    try:
        to = ((await request.json()) or {}).get("email", "").strip()[:254]
    except Exception:
        to = ""
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}", to):
        raise HTTPException(400, "that email doesn't look right")
    p = _job_path(jid, "json")
    if not p.exists():
        raise HTTPException(404, "no such job")
    _job_path(jid, "mail").write_text(to)
    event("job_email", request, job=jid[:6])
    try:
        s = json.loads(p.read_text())
    except (OSError, ValueError):
        s = {}
    if s.get("state") == "done" and RESEND_KEY:
        name = (JOB_DIR / f"{jid}.name").read_text() if (JOB_DIR / f"{jid}.name").exists() else "book"
        threading.Thread(target=_mail_link, args=(jid, to, name), daemon=True).start()
    return JSONResponse({"ok": True})


@app.get("/job/{jid}/epub")
def job_file(jid: str):
    p = _job_path(jid, "epub")
    if not p.exists():
        kept = KEEP_DIR / f"{jid}.epub"
        if re.fullmatch(r"[\w-]{6,40}", jid) and kept.exists():
            try:
                name = (KEEP_DIR / f"{jid}.name").read_text()
            except OSError:
                name = "book.pdf"
            return FileResponse(kept, media_type="application/epub+zip", headers={"Content-Disposition": _epub_disp(name)})
        raise HTTPException(404, "no such job")

    got = _job_path(jid, "got")
    if not got.exists():
        # ponytail: first download starts a 10 min clock, then the epub is gone ("deleted after the download")
        got.touch()
        t = threading.Timer(GOT_GRACE, _job_drop, args=(jid,))
        t.daemon = True
        t.start()
    try:
        name = _job_path(jid, "name").read_text()
    except OSError:
        name = "book.pdf"
    return FileResponse(p, media_type="application/epub+zip", headers={"Content-Disposition": _epub_disp(name)})


def _job_drop(jid: str):
    for ext in ("epub", "got", "name", "mail", "cid"):
        (JOB_DIR / f"{jid}.{ext}").unlink(missing_ok=True)
    # ponytail (12-01, P-paid-retry-502): Lowe took his 1,512-p book from the mailed link; 10 min later the job
    # was gone, his sleeping tab woke, got 404 = "job lost" and re-uploaded the whole book (50 min of OCR again).
    # a "taken" status (swept after JOB_TTL) tells the tab the book was already downloaded
    if (JOB_DIR / f"{jid}.json").exists():
        _job_write(jid, state="taken")


@app.exception_handler(HTTPException)
async def http_err(request: Request, exc: HTTPException):
    if "text/html" in request.headers.get("accept", ""):
        return err_page(str(exc.detail), exc.status_code)
    from fastapi.responses import JSONResponse
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

import translate  # noqa: E402  ponytail: ftak.net/translate-pdf backend, kept out of this file
app.include_router(translate.router)
import notelinks  # noqa: E402  ponytail (12-17): tappable footnotes and endnotes
import comics  # noqa: E402  (12-24) comics keep their pages as pictures
import verse as verse_  # noqa: E402  ponytail (12-25): poetry books keep their lines and indents
import tables as tables_  # noqa: E402  ponytail (12-17): captioned tables as tables
import pagelist
import pagelook  # noqa: E402  ponytail (12-18): the printed page numbers
import manypages
import layerfill
import ligfix  # noqa: E402  ponytail (12-17): ligatures the text layer cuts to their first letter
import book_translate  # noqa: E402  ponytail (12-16): "Translate this book" after a conversion
app.include_router(book_translate.router)


@app.middleware("http")
async def translate_cors(request: Request, call_next):
    # ponytail: errors (400/402/429) must carry the header too, or ftak.net can't show the message
    resp = await call_next(request)
    origin = request.headers.get("origin", "")
    if request.url.path.startswith("/translate") and origin in translate.ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
    return resp

PRIVATE_PATHS = ("/thanks", "/onebook")


@app.middleware("http")
async def no_private_index(request: Request, call_next):
    # ponytail (12-24): Google had listed /thanks?checkout_id=... and /onebook?checkout_id=...; a paid checkout id
    # opens the buyer's key there, and ?k= carries the key itself. Never index or pass on those addresses.
    resp = await call_next(request)
    if request.url.path in PRIVATE_PATHS or {"checkout_id", "k"} & set(request.query_params):
        resp.headers["X-Robots-Tag"] = "noindex, noarchive"
        resp.headers["Referrer-Policy"] = "same-origin"
    return resp


class HeadAsGet:
    """ponytail (Ahrefs audit 12-06): every page answered HEAD with 405, so link checkers and some crawlers
    saw the site as broken. A HEAD runs the GET route and sends its headers with no body."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "HEAD":
            return await self.inner(scope, receive, send)

        async def no_body(msg):
            if msg["type"] == "http.response.body":
                if msg.get("more_body"):
                    return
                msg = {"type": "http.response.body", "body": b"", "more_body": False}
            await send(msg)
        IS_HEAD.set(True)
        await self.inner(dict(scope, method="GET"), receive, no_body)


app.add_middleware(HeadAsGet)

AI_BOT = re.compile(r"OAI-SearchBot|ChatGPT-User|GPTBot|PerplexityBot|Perplexity-User|Claude-SearchBot|Claude-User|ClaudeBot", re.I)


class AiBotLog:
    """ponytail: which page an AI crawler read and the status it got ("ev": "ai_bot"), on every route.
    Only the home pages logged a visit, so nobody could see if ChatGPT's crawler reads the guides."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        ua = dict(scope.get("headers") or []).get(b"user-agent", b"").decode("latin-1") if scope["type"] == "http" else ""
        bot = AI_BOT.search(ua)
        if not bot:
            return await self.inner(scope, receive, send)
        status = 500  # a route that raises never sends a start message

        async def keep_status(msg):
            nonlocal status
            if msg["type"] == "http.response.start":
                status = msg["status"]
            await send(msg)
        try:
            await self.inner(scope, receive, keep_status)
        finally:
            _write(json.dumps({"t": datetime.now(timezone.utc).isoformat(), "ev": "ai_bot", "bot": bot.group(0),
                               "path": scope["path"][:120], "status": status, "ua": ua[:120]}))


app.add_middleware(AiBotLog)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, port=8000)
