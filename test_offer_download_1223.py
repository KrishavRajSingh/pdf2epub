"""12-23: since the Download button (12-20) the scan offer said "Your first 20 pages are downloaded" while the
only button sat under the whole offer, and its dl_click event was dropped by the server."""
import json

from fastapi.testclient import TestClient

import app as A
import i18n

UA = {"user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


def test_dl_click_is_logged():
    got, old = [], A._write
    A._write = got.append
    try:
        TestClient(A.app).post("/e", content=json.dumps({"n": "dl_click", "v": "testvisitor1", "why": "layer"}), headers=UA)
    finally:
        A._write = old
    rows = [json.loads(x) for x in got]
    assert [(r["ev"], r["why"]) for r in rows if r.get("ev")] == [("dl_click", "layer")], rows


def test_offer_has_the_button_on_top():
    en = A._page()
    assert "pages are downloaded" not in en
    seen = en[en.index("function seen()"):]
    seen = seen[:seen.index("\n")]
    assert "are ready" in seen and 'id="dlslot"' in seen
    for f in ("pitchPages", "pitchLayer", "pitchOcr"):
        body = en[en.index("function " + f + "("):]
        assert body.index("seen()") < body.index("Get the full book"), f
    conv = en[en.index("async function convert(preview){"):]
    assert conv.index("pitchLayer(window.capPages)") < conv.index("freeBtn()"), "button moves in after the offer is drawn"


def test_every_language():
    en = A._page()
    for code in i18n.LANGS:
        page = A._page(code)
        assert 'id="dlslot"' in page, code
        for s in ("Your first '+PN", "'Download your free '+PN"):
            assert s in en and s not in page, (code, s)


if __name__ == "__main__":
    for t in (test_dl_click_is_logged, test_offer_has_the_button_on_top, test_every_language):
        t()
    print("ok")
