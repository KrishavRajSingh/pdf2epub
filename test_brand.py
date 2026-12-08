"""Icon + share card are served and linked from every page (Google favicon, Reddit/X/WhatsApp previews)."""
from fastapi.testclient import TestClient

import app as a


def main():
    c = TestClient(a.app)
    for path, ctype in (("/favicon.ico", "image/x-icon"), ("/icon.png", "image/png"),
                        ("/apple-touch-icon.png", "image/png"), ("/og.png", "image/png")):
        r = c.get(path)
        assert r.status_code == 200 and r.headers["content-type"] == ctype and len(r.content) > 1000, path
    for page in ("/", "/es/", "/scan", "/publish", "/onebook", "/shelf"):
        h = c.get(page).text
        assert 'rel="icon" href="/favicon.ico"' in h and 'rel="apple-touch-icon"' in h, page
    h = c.get("/").text
    assert 'property="og:image" content="https://epub.ftak.net/og.png"' in h and "summary_large_image" in h
    print("brand ok")


if __name__ == "__main__":
    main()
