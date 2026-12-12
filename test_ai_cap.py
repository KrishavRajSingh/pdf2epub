"""AI page reads per key are capped per 30 days; a 403 key-limit answer pauses the AI like a 402.

Run: python3 test_ai_cap.py
"""
import io, os, sys, tempfile, urllib.error, urllib.request
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pymupdf
import app as pdf2epub

LINE = "The quiet harbour waited under heavy cloud while fishermen mended nets beside the wall."


def book(n):
    doc = pymupdf.open()
    for i in range(n):
        doc.new_page().insert_text((72, 100), f"{LINE} Page {i}.", fontsize=9)
    return pymupdf.open(stream=doc.tobytes(), filetype="pdf")


def main():
    calls = []
    pdf2epub.OPENROUTER_KEY = "test"
    pdf2epub.DRIVE_REFRESH = "test"
    pdf2epub.AI_KEY_PAGES = 3
    pdf2epub._sharp_page = lambda img, lang: calls.append("ai") or LINE
    pdf2epub._drive_page = lambda img, lang: calls.append("drive") or LINE
    mail = []
    pdf2epub._send_mail = lambda *a: mail.append(a)

    # a key gets AI_KEY_PAGES AI reads; the rest of the book goes to Drive
    assert pdf2epub.ai_key_left("K1") == 3
    pdf2epub.layer_scan_pages(book(5), "en", "K1")
    assert calls.count("ai") == 3 and calls.count("drive") == 2, calls
    assert pdf2epub.ai_key_left("K1") == 0
    # next book on the same key: Drive only
    calls.clear()
    pdf2epub.layer_scan_pages(book(4), "en", "K1")
    assert calls.count("ai") == 0 and calls.count("drive") == 4, calls
    # another key and a keyless free preview are not touched by K1's use
    calls.clear()
    pdf2epub.layer_scan_pages(book(2), "en", "K2")
    pdf2epub.layer_scan_pages(book(4), "en", "")
    # (12-12, user) a free reader gets Drive only, never an AI read
    assert calls.count("ai") == 2 and calls.count("drive") == 4, calls
    # the rebuild of a broken-looking paid text book counts against the same key
    calls.clear()
    pdf2epub.suspect_rebuild(book(4), key="K4")
    assert calls.count("ai") == 3 and pdf2epub.ai_key_left("K4") == 0, calls
    # the site's daily budget is for free previews: once they use it up, paid books still get the AI
    pdf2epub.AI_KEY_PAGES = 1500
    pdf2epub._AI_DAY.update(d=pdf2epub.datetime.now(pdf2epub.timezone.utc).date().isoformat(),
                            n=pdf2epub.AI_DAY_PAGES)
    calls.clear()
    pdf2epub.layer_scan_pages(book(2), "en", "")
    assert calls.count("ai") == 0, calls
    pdf2epub.layer_scan_pages(book(2), "en", "K5")
    pdf2epub.layer_scan_pages(book(2), "en", "", paid=True)  # a one-book purchase, no key
    assert calls.count("ai") == 4, calls
    pdf2epub.AI_KEY_PAGES = 3
    # (12-12) a one-book purchase: $1 layer scan 300 AI pages, $5 book 600, counted for good, re-runs included
    cid1, cid5 = "11111111-1111-1111-1111-111111111111", "55555555-5555-5555-5555-555555555555"
    pdf2epub.PAID.write_text(f"{cid1} {pdf2epub.LAYER_PRODUCT}\n{cid5} {pdf2epub.ONEBOOK_PRODUCT}\n")
    assert pdf2epub.ai_key_left("co:" + cid1) == 300 and pdf2epub.ai_key_left("co:" + cid5) == 600
    pdf2epub.AI_LAYER_BUY_PAGES = 3
    calls.clear()
    pdf2epub.layer_scan_pages(book(5), "en", "co:" + cid1, paid=True)
    assert calls.count("ai") == 3, calls
    calls.clear()
    pdf2epub.layer_scan_pages(book(5), "en", "co:" + cid1, paid=True)  # the same purchase run again
    assert calls.count("ai") == 0 and calls.count("drive") == 5, calls
    pdf2epub.AI_KEY_USED.write_text(f"2000-01-01 co:{cid1} 999\n")  # a purchase never gets its pages back
    assert pdf2epub.ai_key_left("co:" + cid1) == 0
    # usage older than the window no longer counts
    pdf2epub.AI_KEY_USED.write_text("2000-01-01 K3 999\n")
    assert pdf2epub.ai_key_left("K3") == 3

    # OpenRouter's per-key spend cap: 403, which must pause the AI and mail the owner
    def forbidden(*a, **k):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {}, io.BytesIO(b'{"error":"Key limit exceeded"}'))
    import importlib
    real = importlib.reload(pdf2epub)  # the real _sharp_page
    real._send_mail = lambda *a: mail.append(a)
    real.OPENROUTER_KEY = "test"
    urllib.request.urlopen = forbidden
    assert real._sharp_page(b"x", "en") is None
    assert real._AI_BROKE["until"] > 0, "403 did not pause the AI"
    import time; time.sleep(0.2)
    assert any("spend limit" in a[2] for a in mail), mail
    print("ok test_ai_cap")


if __name__ == "__main__":
    main()
