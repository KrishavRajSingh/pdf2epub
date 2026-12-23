"""Checkout pages and key links stay out of search (12-24: Google listed two checkout pages); normal pages stay in."""
import os
import tempfile
os.environ.setdefault("LOG_DIR", tempfile.mkdtemp())
from fastapi.testclient import TestClient  # noqa: E402
import app  # noqa: E402

c = TestClient(app.app)
for u in ("/thanks", "/thanks?checkout_id=x", "/onebook?checkout_id=x", "/?k=abc", "/?checkout_id=x"):
    h = c.get(u).headers
    assert "noindex" in h.get("x-robots-tag", ""), u
    assert h.get("referrer-policy") == "same-origin", u
for u in ("/", "/?s=medium-calibre", "/shelf", "/privacy", "/sitemap.xml"):
    assert "x-robots-tag" not in c.get(u).headers, u
print("ok private noindex")
