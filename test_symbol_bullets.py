"""bench31 11-28 (NIST SP 800-63B, a Supreme Court opinion): Word list bullets set in Symbol or Wingdings
keep the font's private-use code in the text layer; Kindle showed a box before every list item."""
import app


def line(font, text):
    return {"spans": [{"font": font, "text": text}]}


for font, raw, want in [("SymbolMT", "", "•"), ("Wingdings-Regular", "", "◆"),
                        ("Wingdings-Regular", "", "▪"), ("Symbol", " x", "• x")]:
    ln = line(font, raw)
    app._fix_line(ln, {})
    got = ln["spans"][0]["text"]
    assert got == want, (font, raw, got)

# an ordinary font keeps its private-use codes (an icon font uses them for pictures)
ln = line("Helvetica", "")
app._fix_line(ln, {})
assert ln["spans"][0]["text"] == ""
print("ok symbol bullets")
