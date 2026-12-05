"""Guide pages for search traffic. Honest content, one tool link each.

ponytail: separate file so app.py stays about the app. slug -> (title, description, body html)
"""
GUIDES = {
    "pdf-to-epub": (
        "PDF to EPUB: how to convert a PDF into a real book",
        "Convert a PDF to EPUB with working chapters and a table of contents. What breaks in a PDF "
        "conversion, why one paragraph per printed line is the thing to check, and what to do about it.",
        """
<h2>What a PDF conversion actually has to get right</h2>
<p>A PDF is a fixed layout page. It stores the position of every glyph on a sheet of paper, not a
structure. An EPUB is a flow of paragraphs with a table of contents. Converting one to the other
means guessing where the paragraphs are, and that guess is where converters go wrong.</p>
<p>Four things decide whether the result is readable:</p>
<ul>
<li><b>Paragraphs.</b> The text of a wrapped paragraph has to end up as one paragraph. Plenty of
converters split it into one paragraph per printed line, which makes a normal book read like a
receipt. This is the single most common defect and the easiest to spot: open the EPUB and look at
the first paragraph.</li>
<li><b>Running headers and page numbers.</b> The book title and the page number repeat on every
page of a print PDF. If they are not removed they end up inside the text, and your search and
navigation suffer.</li>
<li><b>Hyphenated line breaks.</b> When a word is split across two lines, the hyphen has to go.
Otherwise your reader sees "informa- tion" everywhere.</li>
<li><b>Headings.</b> Headings are what turn a pile of pages into a book. If they are detected, you
get a clickable table of contents, and on a Kindle the jump-to-chapter menu works.</li>
</ul>
<h2>Does the PDF have a text layer?</h2>
<p>Open the PDF and drag across a paragraph. If the text highlights, the file has text and a
converter can work with it. If you get a blank selection, the page is an image, and you need OCR
first. Everything else depends on that one check.</p>
<h2>Fixed layout or reflowable?</h2>
<p>Reflowable text is what you want for a book: the text resizes to whatever screen it lands on.
Fixed layout keeps the original page as an image, which looks identical everywhere but cannot be
reflowed, cannot be searched, and on a small screen means zooming. For a scanned book, fixed layout
is the honest fallback.</p>
<h2>Try it</h2>
<p>The converter below strips headers and page numbers, joins wrapped lines into real paragraphs,
detects headings and builds a table of contents. No signup, and the file is deleted after the
download.</p>
""",
    ),
    "scanned-pdf-to-epub": (
        "Scanned PDF to EPUB: OCR a book scan, get real chapters",
        "Turn a scanned PDF into an EPUB with OCR, real paragraphs and a chapter list. The first 20 pages "
        "are free with no signup; a whole book is $5 once.",
        """
<p>Drop a scanned book into the converter. Each page goes through OCR, the lines get joined back
into paragraphs, and the headings become chapters in the table of contents. You get an EPUB3 file
that opens on a Kindle (through Send to Kindle), a Kobo, Apple Books and most phone readers.</p>
<p><a class="cta" href="/?s=seo-scan">Convert a scanned PDF</a></p>
<p><b>Free: the first 20 pages.</b> Try it on your own scan before you pay anything. No account,
and no watermark.</p>
<p><b>$5 once: the whole book</b>, up to 2,000 pages. You pay, come back to the upload box, and
the converter runs on the full book straight away. Full refund within 30 days if the result isn't
good enough.</p>
<h2>What OCR gets right, and what it doesn't</h2>
<p>OCR reads the pixels on a page and guesses the letters. On clean printed text it does well. It
struggles with broken letters, stains, decorative capitals and small footnote type, so the EPUB
will have some typos. Check the first two pages of the free preview: if those read fine, the rest
of the book will too.</p>
<p>A scan has no chapter markers, so the converter infers them from bigger type, short lines
standing alone, and lines that start with "Chapter" or "Part". If a book has none of those, you
get one long text and an empty table of contents. The free 20 pages show you which case you're
in.</p>
<h2>Scans that other converters skip</h2>
<p>Many PDFs from libraries and archives are scans with a little real text on top: a "Downloaded
from" footer, a library stamp, a filled-in form field. Converters that check "does this PDF have
text?" see that line, skip OCR, and hand back an almost empty book. pdf2epub looks at how much of
each page is actually text, so those scans still get read.</p>
<p>Internet Archive PDFs come with their own text layer, which is often messy. pdf2epub rebuilds
the paragraphs from it instead of keeping one line per printed line.</p>
<h2>Getting a better result</h2>
<ul>
<li>Scan at 300 dpi, pages straight, no shadow along the spine.</li>
<li>One page per image works better than two-page spreads.</li>
<li>No scanner? <a href="/scan">Scan a book with your phone</a>: take photos of the pages and
they become the book.</li>
</ul>
<h2>Your file</h2>
<p>The PDF is never saved. The finished EPUB is deleted after you download it, or after an hour
if you don't.</p>
<p>Next: <a href="/guides/send-pdf-to-kindle">get the EPUB onto a Kindle, Kobo or Boox</a>.</p>
""",
        [
            ("Can I convert a scanned PDF to EPUB for free?",
             "Yes, the first 20 pages of a scan. A PDF that already has text is free up to 150 pages."),
            ("How much does a whole scanned book cost?",
             "$5 once for one book up to 2,000 pages, OCR included. There's no subscription. If you're not happy "
             "with it, you get a full refund within 30 days."),
            ("Will the EPUB have typos?",
             "Some, yes. All OCR makes mistakes on worn or unusual print. Clean, straight 300 dpi scans give the fewest."),
            ("Does it work on Kindle?",
             "Yes. Send the EPUB with Amazon's Send to Kindle and it shows up in your library. Kobo and Apple Books "
             "open it directly."),
            ("My scan came out empty in another converter. Will this one work?",
             "Probably. That usually happens when a scan has a stamp or footer with real text, so the other converter "
             "skips OCR. pdf2epub runs OCR on those pages anyway. Try the free 20 pages to check."),
            ("Can I convert a book I bought on Kindle or Kobo?",
             "No. Store books are locked with DRM and aren't PDFs."),
        ],
        "Scanned PDF to EPUB",
    ),
    "send-pdf-to-kindle": (
        "How to get a PDF book onto a Kindle, Kobo, Boox or your phone",
        "Send a converted EPUB to your Kindle by email, load it on Apple Books, Kobo or Boox, and "
        "what side-loading means on newer Kindles.",
        """
<h2>Kindle, the easy way</h2>
<p>Amazon's Send to Kindle address is an email address. Attach the EPUB and put "convert" in the
subject line. The file lands on every device on your account, and Amazon converts the format for
older devices that do not accept EPUB directly. That is the whole workflow, and it works from a
phone.</p>
<h2>Kobo, Boox, PocketBook</h2>
<p>These read EPUB natively. Kobo also has its own KEPUB variant, which is an EPUB with a little
extra, and some Kobo apps are pickier about it. USB is the reliable path: connect the reader as a
mass storage device and copy the file into the books folder. On a Boox or a PocketBook you can also
install KOReader, which reads EPUB, PDF, DOCX and CBZ in one app and renders PDFs with reflow.</p>
<h2>Apple Books and phones</h2>
<p>Apple Books takes EPUB and PDF. On iOS the file comes in through Files or a share sheet, and it
is usually easier to convert first and open the EPUB than to read a PDF in a viewer that cannot
reflow.</p>
<h2>Side-loading on 2026 Kindles</h2>
<p>MTP file transfer has been getting restricted on newer firmware. Copying over USB still works, and
Send to Kindle by email is unaffected, which is why the email route is the one that has not broken
for anyone.</p>
""",
    ),
    "pdf-to-epub-vs-calibre": (
        "PDF to EPUB: this converter vs Calibre",
        "An honest comparison of a web converter and Calibre for turning PDFs into EPUBs: setup, "
        "quality on text PDFs, scans, large files and privacy.",
        """
<h2>Calibre is excellent, and it is a lot of software</h2>
<p>Calibre is free, local, and it can do things no web converter does: edit the EPUB afterwards in
Sigil, manage a large library, convert on a schedule, output KEPUB. If you already have it and you
like owning your tools, keep using it.</p>
<h2>Where it gets painful</h2>
<p>Installing it, learning the conversion settings, and accepting the output quality. Calibre's PDF
input is the weakest part: it does not have a document structure model the way Word or InDesign
does, so it has to guess. Two settings do most of the work: <code>--enable-heuristics</code> (which
removes headers and footers, unwraps lines and removes hyphens) and <code>--output-profile
kindle</code> for device-sized output. Even then, the paragraphs sometimes come out wrong and you
end up fixing the file by hand in Sigil.</p>
<h2>What a web converter is good at</h2>
<p>One file, no install, no library to maintain, and nothing left on your machine. It is the right
tool when you have one PDF of a textbook and you want it on the Kindle tonight. It is the wrong tool
when you have four hundred of them and you want a pipeline.</p>
<h2>Scans specifically</h2>
<p>Calibre needs an OCR plugin wired up and configured before it will read a scan, and the result
still needs cleanup. OCR built into a converter is one click. If your book is a scan, that is the
difference between an evening and a weekend.</p>
""",
    ),
    # 11-11: AI answers to "best free pdf to epub converter" quote comparison pages (pdf2ereader's,
    # DR 3, is cited by ChatGPT and named "for chapters"). Ours leads with the row they skip: scans.
    "pdf-to-epub-converters-compared": (
        "PDF to EPUB converters compared: scans, chapters and free limits",
        "Eight PDF to EPUB converters side by side: which read scanned books with OCR, which keep "
        "chapters, what is free, what it costs, and who keeps your file. Checked 27 November 2026.",
        """
<style>.tw{overflow-x:auto;margin:18px 0}.tw table{border-collapse:collapse;font-size:14px;min-width:640px}
.tw th,.tw td{border:1px solid #e4ded2;padding:7px 9px;text-align:left;vertical-align:top;color:#3b3731}
.tw th{background:#f4f0e7}</style>
<p>Eight converters, and the question most comparisons skip: <b>can it read a scanned book?</b>
For a PDF that already has text, almost any of these gives you a usable EPUB, and several do it
free with no page limit. For a scan (photographed or photocopied pages with no text layer), most
of them either refuse, hand you an EPUB of page images, or send you to a separate OCR tool first.
Only four do OCR, paragraphs and chapters in one pass.</p>
<p><a class="cta" href="/?s=seo-compare">Try this converter on your PDF</a></p>
<div class="tw"><table>
<tr><th>Tool</th><th>Runs on</th><th>Scanned books (OCR)</th><th>Chapters and table of contents</th><th>Free</th><th>Paid</th><th>Your file</th></tr>
<tr><td><b>pdf2epub</b> (this site)</td><td>Our server</td><td>Yes, built in, one step</td><td>Yes, from the headings</td><td>Up to 150 pages per PDF; scans: first 20 pages. No account</td><td>One book $5 once (up to 2,000 pages), scans included, full refund if unhappy; Shelf $10 a month</td><td>PDF never saved; EPUB deleted after download, an hour at most</td></tr>
<tr><td>Calibre</td><td>Your computer (desktop app)</td><td>No (needs a plugin)</td><td>Yes, with the right settings</td><td>Free, open source</td><td>None</td><td>Never leaves your computer</td></tr>
<tr><td>Convert2EPUB</td><td>Their server</td><td>Yes, first 10 pages per book free</td><td>Yes</td><td>Text PDFs free with no page limit, no account, up to 100 MB</td><td>1 credit per OCR page: packs from $6.95 for 500, or monthly from $4.95; account needed past 10 scanned pages</td><td>Deleted automatically (no time stated)</td></tr>
<tr><td>EpubCC</td><td>Their server</td><td>Yes: one scanned PDF a day free</td><td>Yes, from the outline or headings</td><td>Text PDFs free, any length, 10 files an hour, up to 200 MB, no account</td><td>24-hour pass $1.99, or a Pro subscription</td><td>EPUB deleted 1 hour after first download (24 hours at most)</td></tr>
<tr><td>RifflePages</td><td>Their server</td><td>Yes</td><td>Yes</td><td>8-page preview</td><td>One-time price per book</td><td>Deleted after 24 hours</td></tr>
<tr><td>pdf2ereader</td><td>Your browser</td><td>No</td><td>Yes, from bookmarks or headings</td><td>Free, no limit</td><td>None (sponsored)</td><td>Never uploaded</td></tr>
<tr><td>PDF24</td><td>Their server</td><td>Two steps: its OCR tool, then the converter</td><td>Not stated</td><td>Free, ad-supported</td><td>None</td><td>Not checked</td></tr>
<tr><td>CloudConvert</td><td>Their server</td><td>Paid OCR</td><td>Not stated</td><td>10 conversions a day</td><td>Credit packages</td><td>Not checked</td></tr>
</table></div>
<p style="font-size:13px">Checked on each tool's own page (Convert2EPUB and EpubCC on 27 November 2026, the rest on 11 November 2026):
<a href="https://convert2epub.com/pricing/" rel="nofollow">Convert2EPUB pricing</a>,
<a href="https://epubcc.com/pricing/" rel="nofollow">EpubCC pricing</a>,
<a href="https://rifflepages.com/" rel="nofollow">RifflePages</a>,
<a href="https://pdf2ereader.com/" rel="nofollow">pdf2ereader</a>,
<a href="https://tools.pdf24.org/en/pdf-to-epub" rel="nofollow">PDF24 PDF to EPUB</a>,
<a href="https://cloudconvert.com/pricing" rel="nofollow">CloudConvert pricing</a>,
<a href="https://calibre-ebook.com/" rel="nofollow">Calibre</a>. Prices and limits change; tell us
if one is out of date.</p>
<h2>Which one to use</h2>
<p><b>Your PDF is a scan.</b> Use a converter with OCR built in, so you don't have to run OCR,
download a new PDF and convert again. Here the first 20 pages are free, so you can check the OCR
on your own book before paying; a whole book is $5 once, with a full refund if it reads badly.
EpubCC does one whole scanned PDF a day free; RifflePages and Convert2EPUB give an 8-page and a
10-page free sample.</p>
<p><b>A long text PDF, and you want to pay nothing.</b> Calibre, Convert2EPUB, EpubCC or pdf2ereader.
All four convert text PDFs past 150 pages free. We don't.</p>
<p><b>The file must never leave your computer.</b> Calibre or pdf2ereader. Both convert on your
own machine. This site, like every server converter, receives the PDF to convert it.</p>
<p><b>A whole library, or you want MOBI, AZW3 or full control.</b> Calibre. It manages a library,
writes every format and has twenty years of work in it, at the cost of an install and an
afternoon learning its settings.</p>
<h2>Where this site loses</h2>
<ul>
<li><b>Long text books aren't free.</b> Past 150 pages you pay $5, where four of the tools
above convert text PDFs free with no page cap.</li>
<li><b>Fewer free scanned pages.</b> We read 20 scanned pages free; EpubCC reads one whole scanned
PDF a day free.</li>
<li><b>Your PDF is uploaded.</b> It is converted and not saved, but it does reach our server.</li>
<li><b>EPUB only.</b> No MOBI, AZW3 or DOCX. Send to Kindle takes EPUB directly.</li>
<li><b>OCR is OCR.</b> Clean print reads well; stained pages, tiny footnotes and decorative type
still produce mistakes you'll see in the text.</li>
</ul>
<h2>Why scans are the row that matters</h2>
<p>A text PDF already holds the words, so a converter only has to rebuild paragraphs and chapters.
A scan holds photos of pages. Without OCR you get an EPUB of pictures that won't resize or search,
and with OCR as a separate step you lose the chapter structure on the way. That is why "is it a
scan?" decides which converter you need. To check, open the PDF and try to select a sentence: if
nothing highlights, it's a scan. More in <a href="/guides/scanned-pdf-to-epub">scanned PDF to
EPUB</a> and <a href="/guides/pdf-to-epub-vs-calibre">this converter vs Calibre</a>.</p>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"ItemList","name":"PDF to EPUB converters compared",
"url":"https://epub.ftak.net/guides/pdf-to-epub-converters-compared","itemListElement":[
{"@type":"ListItem","position":1,"name":"pdf2epub","url":"https://epub.ftak.net/"},
{"@type":"ListItem","position":2,"name":"Calibre","url":"https://calibre-ebook.com/"},
{"@type":"ListItem","position":3,"name":"Convert2EPUB","url":"https://convert2epub.com/"},
{"@type":"ListItem","position":4,"name":"EpubCC","url":"https://epubcc.com/"},
{"@type":"ListItem","position":5,"name":"RifflePages","url":"https://rifflepages.com/"},
{"@type":"ListItem","position":6,"name":"pdf2ereader","url":"https://pdf2ereader.com/"},
{"@type":"ListItem","position":7,"name":"PDF24","url":"https://tools.pdf24.org/en/pdf-to-epub"},
{"@type":"ListItem","position":8,"name":"CloudConvert","url":"https://cloudconvert.com/"}]}</script>
""",
        [
            ("What is the best free PDF to EPUB converter?",
             "For a PDF that already has text, Calibre gives the most control and is free, but it is a desktop install. "
             "Convert2EPUB, EpubCC and pdf2ereader convert text PDFs free in the browser with no page limit. For a scanned "
             "book, pick one with OCR built in: pdf2epub converts the first 20 scanned pages free and a whole book for "
             "$5 once, with chapters and a table of contents; EpubCC does one scanned PDF a day free."),
            ("Which PDF to EPUB converter works on scanned books?",
             "One that runs OCR as part of the conversion: pdf2epub, EpubCC, RifflePages and Convert2EPUB do OCR, paragraphs "
             "and chapters in one pass. Calibre and pdf2ereader have no OCR. PDF24 needs its separate OCR tool first."),
            ("Can I convert a scanned PDF to EPUB in one step?",
             "Yes. On pdf2epub you drop the scan in, OCR runs on every page, and you get an EPUB with real paragraphs "
             "and a chapter list. The first 20 pages are free with no account."),
            ("Which converters keep chapters and a table of contents?",
             "pdf2epub, Calibre, Convert2EPUB, EpubCC, RifflePages and pdf2ereader all build a table of contents, from the "
             "PDF's bookmarks or its headings. Generic file converters often don't say."),
            ("Do online PDF to EPUB converters keep my file?",
             "Server converters receive the PDF. pdf2epub never saves it and deletes the EPUB after download, an hour "
             "at most. EpubCC deletes the EPUB an hour after first download; RifflePages deletes files after 24 hours. Calibre and pdf2ereader never receive your file at all."),
        ],
        "PDF to EPUB converters compared",
    ),
    # 12-05 (user: "be perfect in one thing"): the benchmark page. 10 of the 31 public PDFs WandPDF
    # used in their own test (tests/bench31/: sources.md, score.py, results-2026-12-05.txt). Losses named.
    "pdf-to-epub-converters-tested": (
        "PDF to EPUB converters tested on 10 public PDFs (December 2026)",
        "We ran our converter, Calibre 8.5 and Convert2EPUB on 10 public PDFs and counted split paragraphs, "
        "page numbers, running heads, hyphens and lost text. Full table, the two books where we lose.",
        """
<style>.tw{overflow-x:auto;margin:18px 0}.tw table{border-collapse:collapse;font-size:14px;min-width:620px}
.tw th,.tw td{border:1px solid #e4ded2;padding:7px 9px;text-align:left;vertical-align:top;color:#3b3731}
.tw th{background:#f4f0e7}.ok{color:#2f6b3a;font-weight:700}</style>
<p>Every converter says its EPUBs are clean. So we took 10 public PDFs from the 31-book list that
WandPDF used in <a href="https://wandpdf.com/pdf-to-epub-converters-tested" rel="nofollow">their own
test</a> (novels, research papers, a Supreme Court opinion, a tax guide, a standard, a magazine, a
central-bank report), converted each one, and counted the defects that make an ebook annoying to read.</p>
<p><b>Result: 8 of 10 books came out clean with this converter. Convert2EPUB: 2 of 9. Calibre 8.5: 0 of 10.</b></p>
<p><a class="cta" href="/?s=seo-bench">Try it on your own PDF</a></p>
<div class="tw"><table>
<tr><th>Book</th><th>Pages</th><th>This site</th><th>Convert2EPUB</th><th>Calibre 8.5</th></tr>
<tr><td>A Christmas Carol (Dickens)</td><td>106</td><td class="ok">clean</td><td class="ok">clean</td><td>lines not joined, hyphens</td></tr>
<tr><td>The Great Gatsby</td><td>193</td><td class="ok">clean</td><td class="ok">clean</td><td>split paragraphs</td></tr>
<tr><td>Heart of Darkness</td><td>131</td><td class="ok">clean</td><td>split paragraphs</td><td>split paragraphs, hyphens</td></tr>
<tr><td>IRS Publication 501</td><td>31</td><td class="ok">clean</td><td>lines not joined, page numbers, hyphens</td><td>lines not joined, running heads, hyphens</td></tr>
<tr><td>LLaMA (research paper)</td><td>27</td><td class="ok">clean</td><td>split paragraphs, page numbers</td><td>lines not joined, hyphens</td></tr>
<tr><td>Sentence-BERT (research paper)</td><td>11</td><td class="ok">clean</td><td>split paragraphs, page numbers, running heads, hyphens</td><td>lines not joined, running heads, hyphens</td></tr>
<tr><td>NIST SP 800-63B (standard)</td><td>80</td><td class="ok">clean</td><td>split paragraphs, page numbers, broken symbols</td><td>lines not joined, page numbers, running heads, hyphens, broken symbols</td></tr>
<tr><td>303 Creative v. Elenis (Supreme Court)</td><td>70</td><td class="ok">clean</td><td>split paragraphs, page numbers, running heads, lost text, broken symbols</td><td>lines not joined, page numbers, running heads, hyphens, broken symbols</td></tr>
<tr><td>Full Circle Magazine #200</td><td>67</td><td>lost text (4%)</td><td>did not finish (stalled twice)</td><td>lines not joined, running heads, hyphens</td></tr>
<tr><td>Fed Financial Stability Report, Apr 2024</td><td>69</td><td>lost text (3.4%)</td><td>split paragraphs, page numbers, hyphens</td><td>lines not joined, page numbers, running heads, hyphens</td></tr>
</table></div>
<p style="font-size:13px">Run on 5 December 2026 (Convert2EPUB's Standard mode on 27 November 2026). Calibre with
default settings (<code>ebook-convert book.pdf book.epub</code>), the engine many online converters run.
This site with the same code that runs on the converter. OCR off: all 10 PDFs already have text.</p>
<h2>What the defects look like on a Kindle</h2>
<ul>
<li><b>Lines not joined / split paragraphs.</b> Each printed line, or each page, becomes its own paragraph,
so a sentence breaks in the middle and carries on below. In Calibre's A Christmas Carol, 1,023 of 1,866
paragraphs stop mid-sentence.</li>
<li><b>Page numbers and running heads.</b> "Cite as: 600 U. S. ____ (2023)" or a bare "186" in the
middle of a sentence, once per printed page.</li>
<li><b>Hyphens.</b> "exam- ple" left from the printed line breaks: 342 in Calibre's IRS Publication 501.</li>
<li><b>Broken symbols.</b> Bullets drawn with a symbol font come out as empty boxes.</li>
<li><b>Lost text.</b> Words in the PDF that never reach the EPUB.</li>
</ul>
<h2>Where we lose</h2>
<p>Two books, and we'd rather say so. In the magazine and the Fed report we drop about 4% of the words:
labels inside charts, "Source:" notes under them, and some sidebar headlines in the magazine. Calibre
keeps those words, as loose lines between paragraphs. If your PDF is a magazine or a report full of
charts, check the sidebars. We're working on it, and this table changes when it's fixed.</p>
<p>Two books we lost on the first run, on 28 November, are fixed: the Supreme Court opinion's running
heads (they sit lower on the page than most books') and the boxes in place of bullets.</p>
<h2>How we counted</h2>
<p>A script reads each EPUB and the PDF it came from and flags: paragraphs that stop mid-sentence and go on
in the next one, printed lines never joined, page numbers left in the text, running heads and footers,
line-break hyphens, words in the PDF that never reach the EPUB (more than 2%), symbol-font garbage, and
body text turned into headings. Columns read across and Arabic or Chinese text aren't scored yet; none
of these 10 books tests them well. Email us and we'll send the script and all three sets of EPUBs.</p>
<p>It's our script and our converter, so treat it like any vendor's test, WandPDF's included: run your
own PDF and look. The other 21 books on the list (Arabic, Japanese, Chinese, Russian, poetry, manuals)
and a set of scanned books come next, and this page gets updated with them.</p>
<p>More: <a href="/guides/pdf-to-epub-converters-compared">converters compared on scans, chapters and
free limits</a>, <a href="/guides/pdf-to-epub-vs-calibre">this converter vs Calibre</a>.</p>
""",
        [
            ("Is Calibre bad at PDF to EPUB?",
             "Calibre is a great ebook manager. With PDFs it keeps the printed lines, hyphens and page numbers unless you "
             "tune its settings by hand. In this test none of its 10 books came out clean on default settings."),
            ("Which PDF to EPUB converter is best for novels?",
             "On the three novels here (Dickens, Fitzgerald, Conrad) this converter gave whole paragraphs with no leftover "
             "line breaks or page numbers. Convert2EPUB was clean on two of the three; Calibre split paragraphs in all three."),
            ("Which converter is best for research papers?",
             "Both papers (LLaMA, Sentence-BERT) came out clean here. Equations and tables were not scored, so if your "
             "paper is mostly math, keep the PDF too."),
            ("What about scanned PDFs?",
             "Not in this test: all 10 have a text layer. Scans need OCR, which is free here up to 20 pages. Scans are "
             "the next round of the test."),
            ("How much does it cost?",
             "Free up to 150 pages, no signup. Longer books are $5, with a full refund if you're not happy."),
            ("Can I check the results myself?",
             "Yes. Every PDF is public (the list is WandPDF's) and we send the scoring script and the EPUBs to anyone who asks."),
        ],
        "PDF to EPUB converters tested",
    ),
}

INDEX_BODY = """
<p>Short, practical guides. No newsletter, no signup.</p>
<ul>
<li><a href="/guides/pdf-to-epub">PDF to EPUB: how to convert a PDF into a real book</a></li>
<li><a href="/guides/scanned-pdf-to-epub">Scanned PDF to EPUB: OCR and what to expect</a></li>
<li><a href="/guides/send-pdf-to-kindle">Getting a PDF book onto a Kindle, Kobo, Boox or phone</a></li>
<li><a href="/guides/pdf-to-epub-vs-calibre">This converter vs Calibre</a></li>
<li><a href="/guides/pdf-to-epub-converters-compared">PDF to EPUB converters compared: scans, chapters, free limits</a></li>
<li><a href="/guides/pdf-to-epub-converters-tested">PDF to EPUB converters tested on 10 public PDFs</a></li>
</ul>
"""
