"""Every homepage sells the $3 book (up to 400 pages) next to the $5 one, and no page says a scan is only $5.
r/eink 2026-12-25: a reader with two PDFs under 400 pages asked if the $3 option was gone; only $5 had a button."""
import re

from fastapi.testclient import TestClient

import app

c = TestClient(app.app)
for path, cap in (("/", "400 pages"), ("/pt/", "400 páginas"), ("/es/", "400 páginas"), ("/fr/", "400 pages"),
                  ("/de/", "400 Seiten"), ("/it/", "400 pagine"), ("/nl/", "400 pagina's")):
    h = c.get(path).text
    short = re.search(r'<a href="/go/short\?why=landing"[^>]*>([^<]+)</a>', h)
    assert short and cap in short.group(1) and "3" in short.group(1), (path, short and short.group(1))
    assert '<a href="/go/onebook?why=landing"' in h, path
    assert "scan is $5 once" not in h, path
s = c.get("/shelf").text
assert "/go/short?why=shelfpage" in s and "/go/onebook?why=shelfpage" in s
print("ok: $3 and $5 buttons on every homepage and the Shelf page")
