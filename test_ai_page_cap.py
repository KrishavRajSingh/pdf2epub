"""An AI page read asks for at most SHARP_MAX_TOKENS and drops a page that ran into the cap.

ponytail (12-12): no output cap; 1,980 page reads wrote 2,227 tokens a page and cost $7.20 in a day.
Run: python3 test_ai_page_cap.py
"""
import io, json, os, tempfile, urllib.request

os.environ["LOG_DIR"] = tempfile.mkdtemp()
import app as pdf2epub


def main():
    sent, reply = [], {}

    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake(req, timeout=0):
        sent.append(json.loads(req.data))
        return R(json.dumps(reply).encode())
    urllib.request.urlopen = fake
    pdf2epub.OPENROUTER_KEY = "k"
    reply.update(choices=[{"finish_reason": "stop", "message": {"content": "A real page of text."}}])
    assert pdf2epub._sharp_page(b"x", "en") == "A real page of text."
    assert sent[-1]["max_tokens"] == pdf2epub.SHARP_MAX_TOKENS <= 2000, sent[-1].get("max_tokens")
    n = len(sent)
    reply.update(choices=[{"finish_reason": "length", "message": {"content": "[?] " * 2000}}])
    assert pdf2epub._sharp_page(b"x", "en") is None
    assert len(sent) == n + 1, "a capped page must not be asked again"
    print("ok ai page cap")


if __name__ == "__main__":
    main()
