"""12-24: a reader who reloads while the free scan pages are read came back to "Done. book.epub is ready.":
nothing said it was only the first pages, and the offer was never shown."""
import app as A
import i18n


def _resume(page):
    s = page[page.index("const p=pendingJob();if(!p)return"):]
    return s[:s.index("function freePart(")]


def test_resumed_preview_shows_the_offer():
    s = _resume(A._page())
    for f in ("pitchLayer(", "pitchOcr(", "pitchPages(", "freeBtn()", "ev('pitch'"):
        assert f in s, f
    assert s.index("window.previewDone=true") < s.index("pitchLayer("), "the offer needs the free-pages line"
    assert "is ready." in s, "a whole book still just says it is ready"


def test_every_language():
    for code in i18n.LANGS:
        assert "freeBtn()" in _resume(A._page(code)), code


if __name__ == "__main__":
    test_resumed_preview_shows_the_offer()
    test_every_language()
    print("ok")
