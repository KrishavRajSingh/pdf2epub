"""AI crawlers: every guide links to every other guide, and each AI bot request is logged with path and status.

Run: python3 test_ai_bots.py
"""
import json, os, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()  # keep the real conversions.log clean
from fastapi.testclient import TestClient
import app as a


def rows():
    out = [json.loads(l) for l in a.LOG.read_text().splitlines()] if a.LOG.exists() else []
    return [(r["bot"], r["path"], r["status"]) for r in out if r.get("ev") == "ai_bot"]


def main():
    c = TestClient(a.app)
    human = {"user-agent": "Mozilla/5.0 (Macintosh) Safari/605"}
    for slug in a.GUIDES:
        page = c.get("/guides/" + slug, headers=human).text
        more = page.split("<h2>More guides</h2>")[1]
        assert f'href="/guides/{slug}"' not in more, slug
        for other in a.GUIDES:
            assert other == slug or f'href="/guides/{other}"' in more, (slug, other)
    assert "More guides" not in c.get("/guides", headers=human).text
    assert rows() == []  # a reader is no bot

    before = c.get("/stats", headers=human).json()
    bot = {"user-agent": "Mozilla/5.0 (compatible; OAI-SearchBot/1.3; +https://openai.com/searchbot)"}
    for path in ("/guides/pdf-to-epub", "/sitemap.xml", "/guides/nope"):
        c.get(path, headers=bot)
    assert rows() == [("OAI-SearchBot", "/guides/pdf-to-epub", 200), ("OAI-SearchBot", "/sitemap.xml", 200),
                      ("OAI-SearchBot", "/guides/nope", 404)], rows()
    after = c.get("/stats", headers=human).json()
    changed = {k for k in after if after[k] != before.get(k)}
    assert not changed, changed  # bot lines never move visits or conversions
    print("ok")


main()
