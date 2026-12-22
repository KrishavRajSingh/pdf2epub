"""Narrow problem guides (12-23): served, dated, linked, and the benchmark page carries the correction.

Run: python3 test_narrow_guides_1223.py
"""
import json, os, re, tempfile

os.environ["LOG_DIR"] = tempfile.mkdtemp()
from fastapi.testclient import TestClient
import app as a

NEW = {"research-paper-pdf-to-epub": "seo-paper", "page-numbers-in-text-after-pdf-to-epub": "seo-pagenum",
       "broken-lines-and-split-words-after-pdf-to-epub": "seo-lines"}


def main():
    c = TestClient(a.app)
    index, site = c.get("/guides").text, c.get("/sitemap.xml").text
    for slug, tag in NEW.items():
        r = c.get("/guides/" + slug)
        assert r.status_code == 200 and f'href="/?s={tag}"' in r.text, slug
        assert "December 2026" in r.text and "/guides/pdf-to-epub-converters-tested" in r.text, slug
        assert f"/guides/{slug}" in index and f"/guides/{slug}" in site, slug
    t = c.get("/guides/pdf-to-epub-converters-tested").text
    assert "10 of 10 books came out clean" in t and "Correction, 23 December 2026" in t
    assert "9 of 10" not in t and "<td>lost text" not in t and ", lost text" not in t.split("</table>")[0]
    for path in ("/", "/pt/", "/de/"):
        lds = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', c.get(path).text, re.S)]
        assert {"FAQPage", "WebApplication"} <= {d["@type"] for d in lds}, path
        assert "__APPLD__" not in c.get(path).text
    print("ok narrow guides")


main()
