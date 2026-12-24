"""Guide pages for search traffic. Honest content, one tool link each.

ponytail: separate file so app.py stays about the app. slug -> (title, description, body html)
"""
GUIDES = {
    "pdf-to-epub": (
        "PDF to EPUB: how to convert a PDF into a real book",
        "Convert a PDF to EPUB with working chapters and a table of contents. What breaks in a PDF "
        "conversion, why one paragraph per printed line is the thing to check, and what to do about it.",
        """
<p>The short version: drop the PDF on <a href="/?s=seo-guide">the converter</a>, wait a minute, download the
EPUB and send it to your reader. The rest of this page is what to check in the result, because most PDF to
EPUB conversions come out with broken paragraphs, and it takes ten seconds to tell.</p>
<h2>How to convert a PDF to EPUB, step by step</h2>
<ol>
<li><b>Check the PDF has text.</b> Open it and drag across a sentence. If it highlights, it's a text PDF.
If nothing highlights, it's a scan and needs OCR (the converter does that too; see below).</li>
<li><b>Drop it on the converter.</b> No account. Text PDFs convert free up to 2,000 pages; scans, the first 20 pages.</li>
<li><b>Download the EPUB</b> when it's done, usually under a minute for a novel.</li>
<li><b>Open the first chapter and look at one paragraph.</b> It should be one block of text, not one line
per printed line, with no page number or book title in the middle of a sentence.</li>
<li><b>Send it to your reader.</b> Kindle: the Send to Kindle app or email (<a href="/guides/send-pdf-to-kindle">how</a>).
Kobo, Boox, PocketBook: copy it over USB. Phone: Apple Books or Google Play Books.</li>
</ol>
<p><a class="cta" href="/?s=seo-guide">Convert a PDF to EPUB</a></p>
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
<h2>How often converters get these wrong</h2>
<p>We ran 10 public PDFs (three novels, two research papers, a Supreme Court opinion, an IRS guide, a NIST
standard, a magazine and a Fed report) through this converter and through Calibre on its default settings,
and counted the four defects above. This converter: 10 of 10 books clean. Calibre: 0 of 10. In Calibre's
A Christmas Carol, 1,023 of 1,866 paragraphs stop mid-sentence; its IRS guide kept 342 line-break hyphens.
<a href="/guides/pdf-to-epub-converters-tested">Full results, and what we still miss</a>.</p>
<h2>Scanned PDFs</h2>
<p>A scan is photos of pages, so the words have to be read with OCR before any of the above can happen.
Here OCR runs as part of the conversion and the paragraphs and chapters are rebuilt after it. Clean print
reads well; faded pages and tiny footnotes still produce mistakes you'll see. More in
<a href="/guides/scanned-pdf-to-epub">scanned PDF to EPUB</a>.</p>
<h2>Price and privacy</h2>
<p>Free up to 2,000 pages, no signup, no watermark. A whole scanned book is $1, $3 or $5 once, by length and scan type (up to 2,000 pages), with a full
refund if you're not happy. We don't keep your PDF. A free EPUB is deleted after you download it, a paid
one after 7 days. <a href="/privacy">How files are handled</a>.</p>
""",
        [
            ("How do I convert a PDF to EPUB?",
             "Drop the PDF on epub.ftak.net, wait for the conversion, and download the EPUB. Books up to 2,000 pages "
             "are free with no account. Then send the EPUB to your Kindle, or copy it to a Kobo, Boox or phone."),
            ("Why does my converted EPUB have broken paragraphs?",
             "Many converters turn every printed line into its own paragraph and leave page numbers and running heads "
             "in the text. This converter joins the lines back into paragraphs and drops the page furniture."),
            ("Can I convert a scanned PDF to EPUB?",
             "Yes. OCR runs as part of the conversion; the first 20 scanned pages are free."),
            ("Will the EPUB have chapters?",
             "Yes, when the book has headings: they become chapters and a clickable table of contents."),
            ("Is it free?",
             "Free up to 2,000 pages, no signup. Whole scanned books are $1, $3 or $5 once, with a full refund if you're not happy."),
        ],
        "PDF to EPUB: how to convert a PDF into a real book",
    ),
    "scanned-pdf-to-epub": (
        "Scanned PDF to EPUB: OCR a book scan, get real chapters",
        "Turn a scanned PDF into an EPUB with OCR, real paragraphs and a chapter list. The first 20 pages "
        "are free with no signup; a whole book is $1, $3 or $5 once.",
        """
<p>Drop a scanned book into the converter. Each page goes through OCR, the lines get joined back
into paragraphs, and the headings become chapters in the table of contents. You get an EPUB3 file
that opens on a Kindle (through Send to Kindle), a Kobo, Apple Books and most phone readers.</p>
<p><a class="cta" href="/?s=seo-scan">Convert a scanned PDF</a></p>
<p><b>Free: the first 20 pages.</b> Try it on your own scan before you pay anything. No account,
and no watermark.</p>
<p><b>The whole book is a one-time payment</b>, up to 2,000 pages. A scan that already has a text layer costs $1.
A picture-only scan costs $3 up to 400 pages and $5 above that. You pay, come back to the upload box, and
the converter runs on the full book straight away. Full refund within 30 days if the result isn't
good enough. For comparison, AI page reading elsewhere costs $5-10 per 100 pages and needs an account.</p>
<ul>
<li>Free: the first 20 pages of a scan, no account</li>
<li>Longest book: 2,000 pages</li>
<li>Reads: English, Portuguese, Spanish, Hindi, Tamil, Telugu and Arabic</li>
<li>Comics and manga: each page stays a picture</li>
<li>Opens on: Kobo, Apple Books, Boox, and Kindle through Send to Kindle</li>
</ul>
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
text?" see that line, skip OCR, and hand back an almost empty book. ftak EPUB looks at how much of
each page is actually text, so those scans still get read.</p>
<p>Internet Archive PDFs come with their own text layer, which is often messy. ftak EPUB rebuilds
the paragraphs from it instead of keeping one line per printed line.</p>
<h2>Getting a better result</h2>
<ul>
<li>Scan at 300 dpi, pages straight, no shadow along the spine.</li>
<li>One page per image works better than two-page spreads.</li>
<li>No scanner? <a href="/scan">Scan a book with your phone</a>: take photos of the pages and
they become the book.</li>
</ul>
<h2>Your file</h2>
<p>We don't keep your PDF. To read a scan, its pages are sent to Google's OCR, and pages that are hard to
read can also go to an AI model. A free EPUB is deleted after you download it, or after an hour. A paid one
stays for 7 days so you can download it again.</p>
<p>Next: <a href="/guides/send-pdf-to-kindle">get the EPUB onto a Kindle, Kobo or Boox</a>.</p>
""",
        [
            ("Can I convert a scanned PDF to EPUB for free?",
             "Yes, the first 20 pages of a scan. A PDF that already has text is free up to 2,000 pages."),
            ("How much does a whole scanned book cost?",
             "$1, $3 or $5 once for one book up to 2,000 pages, by length and scan type, OCR included. There's no subscription. If you're not happy "
             "with it, you get a full refund within 30 days."),
            ("Will the EPUB have typos?",
             "Some, yes. All OCR makes mistakes on worn or unusual print. Clean, straight 300 dpi scans give the fewest."),
            ("Does it work on Kindle?",
             "Yes. Send the EPUB with Amazon's Send to Kindle and it shows up in your library. Kobo and Apple Books "
             "open it directly."),
            ("My scan came out empty in another converter. Will this one work?",
             "Probably. That usually happens when a scan has a stamp or footer with real text, so the other converter "
             "skips OCR. ftak EPUB runs OCR on those pages anyway. Try the free 20 pages to check."),
            ("Can I convert a book I bought on Kindle or Kobo?",
             "No. Store books are locked with DRM and aren't PDFs."),
        ],
        "Scanned PDF to EPUB",
    ),
    # 12-06 rewrite (draft 11-24): title/H1 match "send pdf to kindle" (US >1000/mo); the old page told
    # readers to put "convert" in the subject for an EPUB (not needed) and had 278 words.
    "send-pdf-to-kindle": (
        "Send a PDF to Kindle (and make the text actually readable)",
        "Three ways to send a PDF to your Kindle, and why converting it to EPUB first gives you resizable "
        "text and chapters. Free up to 2,000 pages, no signup.",
        """
<p>Sent a PDF to your Kindle and got tiny text you can't make bigger? That's the PDF, not the
Kindle. Here's how to send a file, and how to make it read like a real Kindle book.</p>
<h2>Three ways to send a file to a Kindle</h2>
<ol>
<li><b>Send to Kindle app</b> (phone or computer): open the file, share it to Send to Kindle, pick your device.</li>
<li><b>amazon.com/sendtokindle</b> in a browser: sign in and drag the file in.</li>
<li><b>Email</b>: attach the file and send it to your Kindle's @kindle.com address. You'll find it on the
Kindle under Settings, Your Account, or in Amazon's "Manage Your Content and Devices". The address you send
from has to be on your approved list there.</li>
</ol>
<p>All three take PDF and EPUB. The file shows up on every Kindle and Kindle app on your account within a few minutes.</p>
<h2>Why the PDF looks wrong once it arrives</h2>
<p>A PDF sent as-is stays a fixed page. On a 6-inch screen that means small text you can only read by zooming
and panning. You can ask Amazon to convert a PDF (by email, put "convert" in the subject line), but a book PDF
converted that way usually keeps the printed line breaks, so sentences break in the middle, and you get no chapters.</p>
<p>Convert it to EPUB first and send that instead. The text reflows to your font size, paragraphs stay whole,
page numbers and running heads are gone, and the chapters show in the Kindle's Go To menu. On 10 public PDFs
we tested, our EPUBs came out clean on 8; Calibre's default conversion on none
(<a href="/guides/pdf-to-epub-converters-tested">the full test</a>).</p>
<p><a class="cta" href="/?s=seo-kindle">Convert your PDF to EPUB</a></p>
<h2>PDF too big to send?</h2>
<p>Send to Kindle has a size limit, and email's is lower than the app's. Picture-heavy PDFs hit it often. The EPUB
is usually much smaller: our own 66.8 MB illustrated test PDF came out as a 3.7 MB EPUB with all 7 plates kept.</p>
<h2>Kindle Paperwhite, Scribe and older Kindles</h2>
<p>All of them get Send to Kindle files the same way. Amazon delivers an EPUB as a Kindle book, so even older
models that never opened EPUB files directly can read it. On a Scribe, a PDF you want to write on can stay a PDF;
send the EPUB for books you just want to read.</p>
<h2>Copying over USB</h2>
<p>Newer Kindle firmware has made USB transfer less reliable on some computers. Send to Kindle (app, web or email)
is unaffected, which is why it's the route to use.</p>
<h2>Kobo, Boox, PocketBook and phones</h2>
<p>Kobo, Boox and PocketBook read EPUB directly: copy it over USB into the books folder. On a Boox or PocketBook
you can also install KOReader. On a phone, open the EPUB in Apple Books or Google Play Books.</p>
<h2>Price</h2>
<p>Free up to 2,000 pages, no signup (scans: the first 20 pages free). A whole scanned book is $1, $3 or $5 once, by length and scan type, converted up
to 2,000 pages, with a full refund if you're not happy.</p>
""",
        [
            ("How do I send a PDF to my Kindle?",
             "Use the Send to Kindle app, the amazon.com/sendtokindle page, or email it to your @kindle.com address. "
             "It arrives on every device on your account."),
            ("Why is the text so small when I read a PDF on my Kindle?",
             "A PDF keeps the printed page layout, so it shrinks to fit the screen. Convert it to EPUB first and the "
             "text reflows to whatever font size you pick."),
            ("Do I need to type \"convert\" in the email subject?",
             "Only if you send a PDF and want Amazon to convert it. If you send an EPUB, leave the subject empty."),
            ("Will my book have chapters on the Kindle?",
             "If you send an EPUB from ftak EPUB, yes. The chapters come from the book's headings and show in the Go To menu."),
            ("My PDF is too large for Send to Kindle. What can I do?",
             "Convert it to EPUB. Book EPUBs are usually a fraction of the PDF's size: our 66.8 MB illustrated test "
             "PDF became a 3.7 MB EPUB."),
        ],
        "How to send a PDF to your Kindle",
    ),
    # 12-06: was 288 words of opinion; now carries the benchmark numbers (tests/bench31, 11-24 EPUBCheck run).
    "pdf-to-epub-vs-calibre": (
        "PDF to EPUB: this converter vs Calibre, tested",
        "Calibre vs this converter on the same public PDFs: split paragraphs, hyphens, page numbers, EPUBCheck "
        "errors, scans and setup. Numbers, not opinions, and where Calibre wins.",
        """
<p>Calibre is free, runs on your computer, and manages a library better than anything else. For turning a
PDF into an EPUB, though, its defaults leave most of the printed page in the book. We ran both on the same
public PDFs and counted.</p>
<h2>The numbers</h2>
<ul>
<li><b>10 public PDFs</b> (novels, papers, a court opinion, a tax guide, a standard, a magazine, a Fed report):
this converter clean on 10, Calibre 8.5 on default settings clean on 0.
<a href="/guides/pdf-to-epub-converters-tested">Full table</a>.</li>
<li><b>Split paragraphs:</b> in Calibre's A Christmas Carol, 1,023 of 1,866 paragraphs stop mid-sentence and go
on in the next one. Ours: 0.</li>
<li><b>Line-break hyphens</b> ("exam- ple"): 342 in Calibre's IRS Publication 501. Ours: 0.</li>
<li><b>Page numbers in the text:</b> 186 in Calibre's Fed Financial Stability Report. Ours: 0.</li>
<li><b>EPUBCheck</b> (the W3C validator stores use), Little Brother by Cory Doctorow: Calibre 27 errors and no
book language set; ours 0 errors.</li>
</ul>
<h2>Calibre's heuristics don't close the gap</h2>
<p>Calibre has an <code>--enable-heuristics</code> switch that tries to unwrap lines, remove headers and fix
hyphens. In WandPDF's own 31-book test it still left 29 of 31 books with a defect, the same as without it, and
four books ran past 15 minutes. You end up fixing the file by hand in Sigil or Calibre's editor.</p>
<h2>Where Calibre wins</h2>
<ul>
<li><b>Your file never leaves your computer.</b> Ours is uploaded, converted and not kept, but it does reach our server.</li>
<li><b>Long text books are free.</b> So are we now, up to 2,000 pages; we charge only for whole scans.</li>
<li><b>Libraries and formats.</b> Hundreds of books, MOBI, AZW3, KEPUB, metadata editing: Calibre.</li>
<li><b>Charts and magazine sidebars.</b> On a magazine and a chart-heavy report we dropped about 4% of the words
(chart labels, sidebars); Calibre keeps them, as loose lines.</li>
</ul>
<h2>Scans</h2>
<p>Calibre has no OCR: a scanned PDF comes out as pictures of pages, or nothing. Here OCR runs as part of the
conversion, with paragraphs and chapters rebuilt after it; the first 20 scanned pages are free.</p>
<h2>Which to use</h2>
<p>One book you want readable on a Kindle or Kobo tonight: <a href="/?s=seo-calibre">convert it here</a> and look
at the result. A library of books you manage yourself, or a file that must stay on your computer: Calibre.</p>
""",
        [
            ("Is Calibre good for PDF to EPUB?",
             "Calibre is a great ebook manager, but its PDF conversion keeps printed line breaks, hyphens and page "
             "numbers on default settings. On 10 public PDFs none of its EPUBs came out clean; ours were clean on 8."),
            ("Does Calibre's heuristic processing fix PDF conversions?",
             "Partly. It unwraps some lines and removes some headers, but in WandPDF's 31-book test it left the same "
             "number of books with defects as the default settings."),
            ("Can Calibre convert a scanned PDF to EPUB?",
             "Not on its own: Calibre has no OCR. This converter runs OCR as part of the conversion, free for the first 20 pages."),
            ("When should I use Calibre instead?",
             "When the file must stay on your computer, when you convert long text books often and don't want to pay, "
             "or when you manage a whole library or need MOBI, AZW3 or KEPUB."),
        ],
        "This converter vs Calibre",
    ),
    # 11-11: AI answers to "best free pdf to epub converter" quote comparison pages (pdf2ereader's,
    # DR 3, is cited by ChatGPT and named "for chapters"). Ours leads with the row they skip: scans.
    "pdf-to-epub-converters-compared": (
        "11 PDF to EPUB converters compared (December 2026)",
        "Eleven PDF to EPUB converters side by side: which read scanned books with OCR, which keep "
        "chapters, what is free, what it costs, and who keeps your file. Checked 12 December 2026.",
        """
<style>.tw{overflow-x:auto;margin:18px 0}.tw table{border-collapse:collapse;font-size:14px;min-width:640px}
.tw th,.tw td{border:1px solid #e4ded2;padding:7px 9px;text-align:left;vertical-align:top;color:#3b3731}
.tw th{background:#f4f0e7}</style>
<p>Eleven converters, and the question most comparisons skip: <b>can it read a scanned book?</b>
For a PDF that already has text, almost any of these gives you a usable EPUB, and several do it
free with no page limit. For a scan (photographed or photocopied pages with no text layer), most
of them either refuse, hand you an EPUB of page images, or send you to a separate OCR tool first.
Seven do OCR, paragraphs and chapters in one pass, and their free limits differ a lot.</p>
<p><a class="cta" href="/?s=seo-compare">Try this converter on your PDF</a></p>
<div class="tw"><table>
<tr><th>Tool</th><th>Runs on</th><th>Scanned books (OCR)</th><th>Chapters and table of contents</th><th>Free</th><th>Paid</th><th>Your file</th></tr>
<tr><td><b>ftak EPUB</b> (this site)</td><td>Our server</td><td>Yes, built in, one step</td><td>Yes, from the headings</td><td>Text PDFs up to 2,000 pages; scans: first 20 pages. No account</td><td>A whole scanned book $1 (scan that already has text), $3 (up to 400 pages) or $5 (up to 2,000) once, full refund if unhappy; Shelf $10 a month</td><td>PDF not kept; free EPUB deleted 10 minutes after download, an hour at most; paid one kept 7 days</td></tr>
<tr><td>Calibre</td><td>Your computer (desktop app)</td><td>No (needs a plugin)</td><td>Yes, with the right settings</td><td>Free, open source</td><td>None</td><td>Never leaves your computer</td></tr>
<tr><td>Convert2EPUB</td><td>Their server</td><td>Yes, first 10 pages per book free</td><td>Yes</td><td>Text PDFs free with no page limit, up to 100 MB; formulas and tables rebuilt for credits (5 to 77 on our test books), with no way to turn that off</td><td>1 credit per OCR page, 30 free on sign-up: packs from $5.95 for 500, or monthly from $4.95</td><td>Deleted automatically (no time stated)</td></tr>
<tr><td>EpubCC</td><td>Their server</td><td>Yes: one scanned PDF a day free</td><td>Yes, from the outline or headings</td><td>Text PDFs free, up to 5,000 pages, 10 files an hour, up to 200 MB, no account</td><td>24-hour pass $1.99, or Pro $3 a month ($24 a year)</td><td>EPUB deleted 1 hour after first download (24 hours at most)</td></tr>
<tr><td>RifflePages</td><td>Their server</td><td>Yes</td><td>Yes</td><td>8-page preview</td><td>One-time price per book</td><td>Deleted after 24 hours</td></tr>
<tr><td>QuickCatPDF</td><td>Your browser</td><td>Yes, OCR in the browser (31 languages)</td><td>Yes, from the headings (you pick main or sub-headings)</td><td>Free, no account, no daily limit (ad-supported)</td><td>None</td><td>Never uploaded</td></tr>
<tr><td>BoostPDF</td><td>Their server</td><td>Yes, OCR on scanned pages</td><td>Yes, from the headings</td><td>Free, no registration, up to 500 pages and 50 MB; a free-conversion limit (ours stopped after 9 files in one afternoon)</td><td>Pro raises the file size to 100 MB and lifts the limit</td><td>Not checked</td></tr>
<tr><td>ReadQuiet</td><td>Their server</td><td>Yes</td><td>Yes</td><td>3-page preview</td><td>1.5&cent; a page, charged once per book ($4.50 for 300 pages), $0.99 minimum; credit packs from $8</td><td>Not checked</td></tr>
<tr><td>pdf2ereader</td><td>Your browser</td><td>No</td><td>Yes, from bookmarks or headings</td><td>Free, no limit</td><td>None (sponsored)</td><td>Never uploaded</td></tr>
<tr><td>PDF24</td><td>Their server</td><td>Two steps: its OCR tool, then the converter</td><td>Not stated</td><td>Free, ad-supported</td><td>None</td><td>Not checked</td></tr>
<tr><td>CloudConvert</td><td>Their server</td><td>Paid OCR</td><td>Not stated</td><td>10 conversions a day</td><td>Credit packages</td><td>Not checked</td></tr>
</table></div>
<p style="font-size:13px">Checked on each tool's own page (EpubCC, QuickCatPDF, BoostPDF and ReadQuiet on 12 December 2026, Convert2EPUB on 27 November 2026, the rest on 11 November 2026):
<a href="https://convert2epub.com/pricing/" rel="nofollow">Convert2EPUB pricing</a>,
<a href="https://epubcc.com/pricing/" rel="nofollow">EpubCC pricing</a>,
<a href="https://www.quickcatpdf.com/pdf-to-epub" rel="nofollow">QuickCatPDF PDF to EPUB</a>,
<a href="https://boostpdf.com/en/pdf-to-epub" rel="nofollow">BoostPDF PDF to EPUB</a>,
<a href="https://readquiet.com/" rel="nofollow">ReadQuiet</a>,
<a href="https://rifflepages.com/" rel="nofollow">RifflePages</a>,
<a href="https://pdf2ereader.com/" rel="nofollow">pdf2ereader</a>,
<a href="https://tools.pdf24.org/en/pdf-to-epub" rel="nofollow">PDF24 PDF to EPUB</a>,
<a href="https://cloudconvert.com/pricing" rel="nofollow">CloudConvert pricing</a>,
<a href="https://calibre-ebook.com/" rel="nofollow">Calibre</a>. Prices and limits change; tell us
if one is out of date.</p>
<h2>Which one to use</h2>
<p><b>Your PDF is a scan.</b> Use a converter with OCR built in, so you don't have to run OCR,
download a new PDF and convert again. Here the first 20 pages are free, so you can check the OCR
on your own book before paying; a whole book is $1, $3 or $5 once, with a full refund if it reads badly.
EpubCC does one whole scanned PDF a day free; QuickCatPDF and BoostPDF run OCR free; RifflePages,
Convert2EPUB and ReadQuiet give an 8-, 10- and 3-page free sample.</p>
<p><b>A long text PDF, and you want to pay nothing.</b> This site, Calibre, Convert2EPUB, EpubCC,
QuickCatPDF or pdf2ereader: all six convert long text PDFs free (here up to 2,000 pages). How clean the
result is differs a lot: see <a href="/guides/pdf-to-epub-converters-tested">the same 10 PDFs through each</a>.</p>
<p><b>The file must never leave your computer.</b> Calibre, QuickCatPDF or pdf2ereader. All three convert on your
own machine. This site, like every server converter, receives the PDF to convert it.</p>
<p><b>A whole library, or you want MOBI, AZW3 or full control.</b> Calibre. It manages a library,
writes every format and has twenty years of work in it, at the cost of an install and an
afternoon learning its settings.</p>
<h2>Where this site loses</h2>
<ul>
<li><b>Fewer free scanned pages.</b> We read 20 scanned pages free; EpubCC reads one whole scanned
PDF a day free, and QuickCatPDF and BoostPDF run OCR free.</li>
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
{"@type":"ListItem","position":1,"name":"ftak EPUB","url":"https://epub.ftak.net/"},
{"@type":"ListItem","position":2,"name":"Calibre","url":"https://calibre-ebook.com/"},
{"@type":"ListItem","position":3,"name":"Convert2EPUB","url":"https://convert2epub.com/"},
{"@type":"ListItem","position":4,"name":"EpubCC","url":"https://epubcc.com/"},
{"@type":"ListItem","position":5,"name":"RifflePages","url":"https://rifflepages.com/"},
{"@type":"ListItem","position":6,"name":"QuickCatPDF","url":"https://www.quickcatpdf.com/pdf-to-epub"},
{"@type":"ListItem","position":7,"name":"BoostPDF","url":"https://boostpdf.com/en/pdf-to-epub"},
{"@type":"ListItem","position":8,"name":"ReadQuiet","url":"https://readquiet.com/"},
{"@type":"ListItem","position":9,"name":"pdf2ereader","url":"https://pdf2ereader.com/"},
{"@type":"ListItem","position":10,"name":"PDF24","url":"https://tools.pdf24.org/en/pdf-to-epub"},
{"@type":"ListItem","position":11,"name":"CloudConvert","url":"https://cloudconvert.com/"}]}</script>
""",
        [
            ("What is the best free PDF to EPUB converter?",
             "For a PDF that already has text, Calibre gives the most control and is free, but it is a desktop install. "
             "ftak EPUB converts text PDFs free up to 2,000 pages, and Convert2EPUB, EpubCC, QuickCatPDF and pdf2ereader convert "
             "text PDFs free too. On the same 10 public PDFs, ftak EPUB came out clean on 8. For a scanned book, pick one with "
             "OCR built in: ftak EPUB converts the first 20 scanned pages free and a whole book for $1, $3 or $5 once; EpubCC "
             "does one scanned PDF a day free."),
            ("Which PDF to EPUB converter works on scanned books?",
             "One that runs OCR as part of the conversion: ftak EPUB, EpubCC, QuickCatPDF, BoostPDF, ReadQuiet, RifflePages and "
             "Convert2EPUB do OCR, paragraphs and chapters in one pass. Calibre and pdf2ereader have no OCR. PDF24 needs its separate OCR tool first."),
            ("Can I convert a scanned PDF to EPUB in one step?",
             "Yes. On ftak EPUB you drop the scan in, OCR runs on every page, and you get an EPUB with real paragraphs "
             "and a chapter list. The first 20 pages are free with no account."),
            ("Which converters keep chapters and a table of contents?",
             "ftak EPUB, Calibre, Convert2EPUB, EpubCC, QuickCatPDF, BoostPDF, ReadQuiet, RifflePages and pdf2ereader all build a table of contents, from the "
             "PDF's bookmarks or its headings. Generic file converters often don't say."),
            ("Do online PDF to EPUB converters keep my file?",
             "Server converters receive the PDF. ftak EPUB never saves it and deletes the EPUB 10 minutes after download, an hour "
             "at most. EpubCC deletes the EPUB an hour after first download; RifflePages deletes files after 24 hours. Calibre, QuickCatPDF and pdf2ereader never receive your file at all."),
        ],
        "PDF to EPUB converters compared",
    ),
    # 12-05 (user: "be perfect in one thing"): the benchmark page. 10 of the 31 public PDFs WandPDF
    # used in their own test (tests/bench31/: sources.md, score.py, results-2026-12-05.txt). Losses named.
    "pdf-to-epub-converters-tested": (
        "PDF to EPUB converters tested on 10 public PDFs (December 2026)",
        "We ran our converter, EpubCC, Convert2EPUB, QuickCatPDF, BoostPDF and Calibre 8.5 on 10 public PDFs and counted split paragraphs, "
        "page numbers, running heads, hyphens and lost text. Full table, and what we still miss.",
        """
<style>.tw{overflow-x:auto;margin:18px 0}.tw table{border-collapse:collapse;font-size:14px;min-width:980px}
.tw th,.tw td{border:1px solid #e4ded2;padding:7px 9px;text-align:left;vertical-align:top;color:#3b3731}
.tw th{background:#f4f0e7}.ok{color:#2f6b3a;font-weight:700}</style>
<p>Every converter says its EPUBs are clean. So we took 10 public PDFs from the 31-book list that
WandPDF used in <a href="https://wandpdf.com/pdf-to-epub-converters-tested" rel="nofollow">their own
test</a> (novels, research papers, a Supreme Court opinion, a tax guide, a standard, a magazine, a
central-bank report), converted each one, and counted the defects that make an ebook annoying to read.</p>
<p><b>Result: 10 of 10 books came out clean with this converter. EpubCC: 1 of 10. Convert2EPUB: 2 of 7. QuickCatPDF: 0 of 10. BoostPDF: 3 of 9. Calibre 8.5: 0 of 10.</b></p>
<p><a class="cta" href="/?s=seo-bench">Try it on your own PDF</a></p>
<div class="tw"><table>
<tr><th>Book</th><th>Pages</th><th>This site</th><th>EpubCC</th><th>Convert2EPUB</th><th>QuickCatPDF</th><th>BoostPDF</th><th>Calibre 8.5</th></tr>
<tr><td>A Christmas Carol (Dickens)</td><td>106</td><td class="ok">clean</td><td class="ok">clean</td><td class="ok">clean</td><td>split paragraphs</td><td class="ok">clean</td><td>lines not joined, hyphens</td></tr>
<tr><td>The Great Gatsby</td><td>193</td><td class="ok">clean</td><td>split paragraphs</td><td class="ok">clean</td><td>split paragraphs</td><td class="ok">clean</td><td>split paragraphs</td></tr>
<tr><td>Heart of Darkness</td><td>131</td><td class="ok">clean</td><td>split paragraphs</td><td>split paragraphs</td><td>lines not joined</td><td class="ok">clean</td><td>split paragraphs, hyphens</td></tr>
<tr><td>IRS Publication 501</td><td>31</td><td class="ok">clean</td><td>split paragraphs, hyphens</td><td>lines not joined, page numbers, hyphens</td><td>lines not joined, page numbers, hyphens, text turned into headings</td><td>split paragraphs, page numbers, text turned into headings</td><td>lines not joined, running heads, hyphens</td></tr>
<tr><td>LLaMA (research paper)</td><td>27</td><td class="ok">clean</td><td>split paragraphs, page numbers</td><td>not run: free mode asks for 31 credits</td><td>split paragraphs, page numbers, hyphens</td><td>split paragraphs</td><td>lines not joined, hyphens</td></tr>
<tr><td>Sentence-BERT (research paper)</td><td>11</td><td class="ok">clean</td><td>split paragraphs, running heads</td><td>split paragraphs, running heads, hyphens</td><td>split paragraphs, running heads, hyphens</td><td>running heads</td><td>lines not joined, running heads, hyphens</td></tr>
<tr><td>NIST SP 800-63B (standard)</td><td>80</td><td class="ok">clean</td><td>split paragraphs, running heads, broken symbols</td><td>split paragraphs, page numbers, broken symbols</td><td>split paragraphs, broken symbols</td><td>not run (free limit reached)</td><td>lines not joined, page numbers, running heads, hyphens, broken symbols</td></tr>
<tr><td>303 Creative v. Elenis (Supreme Court)</td><td>70</td><td class="ok">clean</td><td>split paragraphs, broken symbols</td><td>split paragraphs, page numbers, running heads, broken symbols</td><td>split paragraphs, running heads</td><td>split paragraphs, running heads</td><td>lines not joined, page numbers, running heads, hyphens, broken symbols</td></tr>
<tr><td>Full Circle Magazine #200</td><td>67</td><td class="ok">clean</td><td>lines not joined</td><td>not run: free mode asks for 77 credits</td><td>lines not joined, running heads, hyphens, text turned into headings</td><td>split paragraphs, text turned into headings</td><td>lines not joined, running heads, hyphens</td></tr>
<tr><td>Fed Financial Stability Report, Apr 2024</td><td>69</td><td class="ok">clean</td><td>split paragraphs, page numbers, text turned into headings</td><td>not run: free mode asks for 36 credits</td><td>split paragraphs, page numbers, running heads, hyphens, text turned into headings</td><td>split paragraphs, page numbers, text turned into headings</td><td>lines not joined, page numbers, running heads, hyphens</td></tr>
</table></div>
<p style="font-size:13px">Run on 5 December 2026 (Convert2EPUB's Standard mode re-run on 12 December 2026, signed in with its 30 free
credits: same results as on 27 November; for the magazine, LLaMA and the Fed report its free mode now asks for
more credits than that, so they weren't run. EpubCC's free converter, BoostPDF and QuickCatPDF, which converts inside your browser, on 12 December 2026;
BoostPDF's free plan stopped after 9 files, so it has no NIST result). Calibre with
default settings (<code>ebook-convert book.pdf book.epub</code>), the engine many online converters run.
This site re-run on 23 December 2026 with the same code that runs on the converter. OCR off: all 10 PDFs already have text.</p>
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
<h2>What we still miss</h2>
<p>On the three novels BoostPDF matches us: clean on all three. In the Fed report 1.8% of the words don't reach our
EPUB (it was 3% on 12 December). That is under the 2% line this test uses, so it counts as clean, but only just. If
your PDF is a report full of charts and you need every chart credit, check them.</p>
<p><b>Correction, 23 December 2026.</b> Our script had two mistakes, and both made other converters look worse. It
read invisible soft hyphens in the Supreme Court PDF as word breaks, so it marked EpubCC, Convert2EPUB, QuickCatPDF
and BoostPDF as losing text there. They didn't. It also counted single numbers in table cells as page numbers. We
fixed the script, scored every EPUB again, and changed the cells it got wrong. No other
converter's count of clean books changed.</p>
<p>The magazine is fixed since the 5 December run, which dropped whole news items from its multi-column pages
(about 4% of the words). The same code now keeps them.</p>
<p>Two books we lost on the first run, on 28 November, are fixed: the Supreme Court opinion's running
heads (they sit lower on the page than most books') and the boxes in place of bullets.</p>
<h2>How we counted</h2>
<p>A script reads each EPUB and the PDF it came from and flags: paragraphs that stop mid-sentence and go on
in the next one, printed lines never joined, page numbers left in the text, running heads and footers,
line-break hyphens, words in the PDF that never reach the EPUB (more than 2%), symbol-font garbage, and
body text turned into headings. Columns read across and Arabic or Chinese text aren't scored yet; none
of these 10 books tests them well. Email us and we'll send the script and all six sets of EPUBs.</p>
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
             "line breaks or page numbers. BoostPDF was clean on all three too, Convert2EPUB on two, EpubCC on one; QuickCatPDF and Calibre "
             "split paragraphs or left printed lines in all three."),
            ("Which converter is best for research papers?",
             "Both papers (LLaMA, Sentence-BERT) came out clean here. Equations and tables were not scored, so if your "
             "paper is mostly math, keep the PDF too."),
            ("What about scanned PDFs?",
             "Not in this test: all 10 have a text layer. Scans need OCR, which is free here up to 20 pages. Scans are "
             "the next round of the test."),
            ("How much does it cost?",
             "Free up to 2,000 pages, no signup. Whole scanned books are $1, $3 or $5, with a full refund if you're not happy."),
            ("Can I check the results myself?",
             "Yes. Every PDF is public (the list is WandPDF's) and we send the scoring script and the EPUBs to anyone who asks."),
        ],
        "PDF to EPUB converters tested",
    ),
    # ponytail: answer pages, one per buyer question we re-ask AI assistants each week (12-06: named 0/14)
    "best-pdf-to-epub-converter-with-chapters": (
        "Best website to convert a PDF book to EPUB with proper chapters",
        "Which PDF to EPUB converter keeps chapters and a working table of contents, tested on 10 public PDFs. "
        "Short answer, numbers, and when to use Calibre instead.",
        """
<p><b>Short answer:</b> use a converter that rebuilds the book from its headings, not one that copies the printed
lines. <a href="/?s=answers">ftak EPUB</a> turns headings into chapters with a clickable table of contents, joins
wrapped lines back into paragraphs and drops page numbers; books up to 2,000 pages are free with no signup.</p>
<p><a class="cta" href="/?s=answers">Convert a PDF with chapters</a></p>
<h2>The number</h2>
<p>On 10 public PDFs (novels, papers, a court opinion, a tax guide), Calibre 8.5 on default settings left split
paragraphs or page numbers in all 10. <a href="/guides/pdf-to-epub-converters-tested">The test, book by book</a>.</p>
<h2>How to check any converter in ten seconds</h2>
<ul>
<li>Open the table of contents: each entry should jump to a chapter, not to "Page 12".</li>
<li>Open the first chapter: one paragraph should be one block of text, not one line per printed line.</li>
<li>Search for the book's title: it should not appear in the middle of the text (running headers).</li>
</ul>
<h2>Use something else when</h2>
<ul>
<li><b>Calibre:</b> you want to tune every setting by hand, or keep everything offline.</li>
<li><b>Fixed layout / keep the PDF:</b> the book is mostly tables, math or pictures. Reflowing can't help those.</li>
</ul>
""",
        [
            ("Does the table of contents work on Kindle?",
             "Yes. Send the EPUB with Send to Kindle; the chapters show in the Go To menu."),
            ("How much does it cost?",
             "Free up to 2,000 pages, no signup. Whole scanned books are $1, $3 or $5 once, with a full refund if you're not happy."),
            ("What if my PDF has no headings?",
             "Then no converter can find chapters from structure alone; you get one long section. Send the file and we look at it."),
        ],
        "What is the best website to convert a PDF book to EPUB with proper chapters?",
    ),
    "scanned-pdf-to-epub-for-kindle": (
        "How to convert a scanned PDF book to EPUB with OCR for Kindle",
        "Scanned PDF to Kindle in one online step: OCR, real paragraphs, chapters, then Send to Kindle. "
        "First 20 pages free, and when a desktop OCR app is the better pick.",
        """
<p><b>Short answer:</b> drop the scan on <a href="/?s=answers">ftak EPUB</a>. It runs OCR on every page, joins the
lines into paragraphs, makes chapters from the headings and gives you an EPUB; then send that EPUB to your Kindle
with the Send to Kindle app or email. The first 20 scanned pages are free, no signup.</p>
<p><a class="cta" href="/?s=answers">Convert a scanned PDF</a></p>
<h2>Why not send the scan to Kindle directly?</h2>
<p>A scan is pictures of pages. Send to Kindle keeps it as a PDF of pictures: no resizable text, no search, zooming
on every page. The words have to be read with OCR first, and the lines joined back into paragraphs, or the
Kindle shows one short line per printed line.</p>
<h2>Steps</h2>
<ol>
<li>Drop the scanned PDF on <a href="/?s=answers">the converter</a>. OCR runs on its own; nothing to set.</li>
<li>Download the EPUB. Weak pages (blurry, stained) are listed at the end of the book so you know what to check.</li>
<li>Kindle: open <a href="https://www.amazon.com/sendtokindle" rel="nofollow">Send to Kindle</a>, upload the EPUB.
<a href="/guides/send-pdf-to-kindle">Other ways</a>.</li>
</ol>
<h2>Use something else when</h2>
<ul>
<li><b>ABBYY FineReader</b> (paid desktop app): you scan books every week and want to correct OCR by hand.</li>
<li><b>OCRmyPDF + Calibre</b> (free, command line): you're comfortable in a terminal and want everything offline.</li>
</ul>
""",
        [
            ("Is the OCR free?",
             "The first 20 pages of a scan are free, so you can check the result on your own book. A whole book is $1, $3 or $5 once."),
            ("Does it work for non-English scans?",
             "Yes. Readers have converted Portuguese, Spanish and Telugu scans here."),
            ("How long does a whole scanned book take?",
             "A few minutes for a 300-page scan. Keep the tab open; the download starts when it's done."),
        ],
        "How do I convert a scanned PDF book to EPUB with OCR for my Kindle?",
    ),
    "best-pdf-to-epub-converter-for-kindle": (
        "Best tool to convert PDF to EPUB for Kindle",
        "Send to Kindle converts PDFs itself, but keeps printed lines and page numbers. When it's enough, "
        "and when to convert to EPUB first.",
        """
<p><b>Short answer:</b> for a short, simple PDF, Amazon's own Send to Kindle is enough. For a book you'll actually
read, convert it to EPUB first with <a href="/?s=answers">ftak EPUB</a> (real paragraphs, chapters in the Go To menu,
no page numbers in the text), then send the EPUB with Send to Kindle. Free up to 2,000 pages.</p>
<p><a class="cta" href="/?s=answers">Convert a PDF for Kindle</a></p>
<h2>What Send to Kindle does with a PDF</h2>
<p>It keeps the page as a page, or, with "convert", reflows the text line by line. Either way the running headers,
page numbers and line-break hyphens of the print book usually stay in the text, and there's often no chapter list.</p>
<h2>The number</h2>
<p>On 10 public PDFs, Calibre on default settings left split paragraphs or page numbers in all 10.
<a href="/guides/pdf-to-epub-converters-tested">The test, book by book</a>.</p>
<h2>Use something else when</h2>
<ul>
<li><b>Send to Kindle alone:</b> the PDF is a few pages, or a form you need to see as printed.</li>
<li><b>Kindle Create:</b> you're the author and publishing on KDP.</li>
</ul>
""",
        [
            ("Does Kindle read EPUB?",
             "Yes, through Send to Kindle (app, web or email). Amazon converts the EPUB to its own format on the way."),
            ("What about scanned PDFs?",
             "They need OCR first; see the scanned PDF to Kindle answer. The first 20 scanned pages are free here."),
            ("Is my file kept?",
             "We don't keep your PDF. A free EPUB is deleted after the download, a paid one after 7 days. Scanned pages are sent to Google's OCR to be read, and hard ones can go to an AI model."),
        ],
        "What's the best tool to convert PDF to EPUB for Kindle?",
    ),
    "best-free-pdf-to-epub-converter": (
        "Best free PDF to EPUB converter",
        "Free PDF to EPUB converters compared by what you actually get: limits, chapters, scans, signup. "
        "Calibre, PDF24, CloudConvert and ftak EPUB.",
        """
<p><b>Short answer:</b> for a free online converter that keeps paragraphs and chapters, use
<a href="/?s=answers">ftak EPUB</a>: free up to 2,000 pages per book, no signup, no watermark. For a free offline
app, use Calibre and expect to clean up line breaks by hand.</p>
<p><a class="cta" href="/?s=answers">Convert a PDF free</a></p>
<h2>What "free" gets you</h2>
<ul>
<li><b>ftak EPUB:</b> 2,000 pages per book free (scans: 20 pages), chapters and table of contents, no account.</li>
<li><b>Calibre:</b> free with no limits, offline. Keeps printed lines and page numbers unless you tune it; none of 10
books came out clean on default settings in <a href="/guides/pdf-to-epub-converters-tested">our test</a>.</li>
<li><b>PDF24, CloudConvert:</b> free general converters. Fine for short documents; they copy the layout line by line.</li>
</ul>
<h2>Use something else when</h2>
<ul>
<li><b>Calibre:</b> your books are long and you'll convert many, and you don't mind fixing them by hand.</li>
</ul>
""",
        [
            ("Is it really free?",
             "Yes, up to 2,000 pages per book, as many books as you like. Whole scanned books are $1, $3 or $5 once."),
            ("Do I need an account?",
             "No. Drop the PDF, download the EPUB."),
            ("Is there a watermark?",
             "No."),
        ],
        "What is the best free PDF to EPUB converter?",
    ),
    "scanned-pdf-to-epub-kobo-boox": (
        "Scanned PDF to EPUB for Kobo, Boox and other e-readers, with real chapters",
        "Turn a scanned book into an EPUB with OCR and real chapters for Kobo, Boox, PocketBook or Kindle. "
        "One online step, first 20 pages free.",
        """
<p><b>Short answer:</b> run the scan through <a href="/?s=answers">ftak EPUB</a>: OCR on every page, lines joined into
paragraphs, headings turned into chapters, and an EPUB3 file that Kobo, Boox, PocketBook and Kindle (via Send to
Kindle) all open. Copy it over USB or your reader's cloud. The first 20 scanned pages are free.</p>
<p><a class="cta" href="/?s=answers">Convert a scanned book</a></p>
<h2>Why a scan reads badly on an e-reader</h2>
<p>A scanned PDF is page pictures. On a 6-7 inch screen you zoom and pan on every page, and you can't change the font
size or search. After OCR and rebuilding, the text reflows to the screen like any ebook.</p>
<h2>Chapters from a scan</h2>
<p>The chapters come from the headings on the pages and the book's own contents page. Check the table of contents
after converting; if a chapter is missing, send the file and we fix the book.</p>
<h2>Use something else when</h2>
<ul>
<li><b>KOReader's reflow</b> (Boox, Kobo, PocketBook): you only need to read one scan once and don't need search.</li>
<li><b>A desktop OCR app</b> such as ABBYY FineReader: the scan is a hard one (handwriting, very old print) and you want to correct it by hand.</li>
</ul>
""",
        [
            ("Which e-readers open the EPUB?",
             "Kobo, Boox, PocketBook, Tolino, Apple Books, Google Play Books, and Kindle through Send to Kindle."),
            ("How much is a whole scanned book?",
             "$1, $3 or $5 once, up to 2,000 pages, with a full refund if you're not happy. The first 20 pages are free to check. AI page reading elsewhere costs $5-10 per 100 pages and needs an account."),
            ("Can I scan a paper book with my phone?",
             "Yes: take photos of the pages on epub.ftak.net/scan and get one EPUB."),
        ],
        "Best way to convert a scanned PDF to EPUB for Kindle or Kobo with real chapters",
    ),
    # 12-09: new-owner pages for the Christmas window (new Kindle / Kobo owners search these 12-25 → 01-05).
    "put-pdf-books-on-new-kindle": (
        "New Kindle? How to put your PDF books on it",
        "Just got a Kindle? Put your own PDF books on it in a few minutes: Send to Kindle, and why converting "
        "the PDF to EPUB first gives you real chapters and text you can resize. Free up to 2,000 pages.",
        """
<p><b>Short answer:</b> convert the PDF to EPUB on <a href="/?s=seo-newkindle">ftak EPUB</a>, then upload the EPUB
at <a href="https://www.amazon.com/sendtokindle" rel="nofollow">amazon.com/sendtokindle</a> with the same Amazon
account your Kindle uses. It shows up on the Kindle in a few minutes, with chapters and text you can make bigger.</p>
<p><a class="cta" href="/?s=seo-newkindle">Convert a PDF for my Kindle</a></p>
<h2>Step by step</h2>
<ol>
<li><b>Set up the Kindle</b> with your Amazon account and Wi-Fi. Everything below goes to that account.</li>
<li><b>Convert the PDF.</b> Drop it on <a href="/?s=seo-newkindle">the converter</a>. Books up to 2,000 pages are
free, no signup; for a scan, the first 20 pages.</li>
<li><b>Send the EPUB.</b> Use the Send to Kindle page in a browser, the Send to Kindle app on a computer or phone,
or email it to your Kindle's @kindle.com address (<a href="/guides/send-pdf-to-kindle">details</a>).</li>
<li><b>Open it on the Kindle.</b> It lands in your Library. Tap Aa to change the font size; the chapters are in the
Go To menu.</li>
</ol>
<h2>Why not just send the PDF?</h2>
<p>You can, and it will open. But a PDF keeps the printed page, so on a 6 or 7 inch screen the text is tiny and you
zoom and scroll on every page. An EPUB is a real ebook: the text reflows to the size you pick, like the books you buy
from Amazon. That is the difference most new Kindle owners notice on day one.</p>
<h2>Scanned books</h2>
<p>If you can't highlight words in the PDF, it's a scan (photos of pages). The converter reads those too, page by
page, and gives you real text. <a href="/guides/scanned-pdf-to-epub-for-kindle">More on scans</a>.</p>
<h2>Books you bought from another store</h2>
<p>Store books with DRM can't be converted here; this is for PDFs you can open yourself: your own documents, public
domain books, course readers, papers, books an author sent you.</p>
<h2>Price</h2>
<p>Free up to 2,000 pages. A whole scanned book is $1, $3 or $5 once, by length and scan type, converted up to 2,000 pages, with a full refund if you're not happy.</p>
""",
        [
            ("Can a Kindle read PDF files?",
             "Yes, but as fixed pages, so the text is small and doesn't resize. Convert the PDF to EPUB and send that "
             "instead; it reads like a normal Kindle book."),
            ("Do new Kindles support EPUB?",
             "Yes, through Send to Kindle. Upload the EPUB at amazon.com/sendtokindle or with the app, and Amazon delivers "
             "it to your Kindle as a Kindle book."),
            ("Is it free?",
             "Books up to 2,000 pages convert free with no signup. Whole scanned books are $1, $3 or $5 once."),
        ],
        "How do I put my PDF books on my new Kindle?",
    ),
    "pdf-text-too-small-on-kindle": (
        "PDF text too small on Kindle? How to fix it",
        "Why a PDF shows tiny text on a Kindle and won't let you change the font size, and the fix: convert it to "
        "EPUB so the text reflows. Free up to 2,000 pages, no signup.",
        """
<p><b>Short answer:</b> a PDF is a fixed page, so the Kindle shrinks the whole page to fit the screen and the font
size button does nothing. Convert the PDF to EPUB on <a href="/?s=seo-small">ftak EPUB</a> and send the EPUB to your
Kindle instead. Then the Aa button works like on any Kindle book.</p>
<p><a class="cta" href="/?s=seo-small">Fix my PDF</a></p>
<h2>What you can try on the Kindle itself</h2>
<ul>
<li><b>Turn the Kindle sideways</b> (landscape). The page gets wider, so the text is a little bigger.</li>
<li><b>Pinch to zoom</b> and pan. Works, but you do it on every page.</li>
<li><b>Contrast</b> in the Aa menu makes thin print darker, not bigger.</li>
</ul>
<p>None of these change the font size, because a PDF has no flowing text to resize.</p>
<h2>The fix that works</h2>
<ol>
<li>Drop the PDF on <a href="/?s=seo-small">the converter</a>.</li>
<li>Download the EPUB. Paragraphs stay whole, page numbers and running heads are removed, headings become chapters.</li>
<li>Send it to the Kindle with <a href="https://www.amazon.com/sendtokindle" rel="nofollow">Send to Kindle</a>
(<a href="/guides/send-pdf-to-kindle">all the ways</a>).</li>
</ol>
<h2>What about Amazon's own "convert"?</h2>
<p>If you email a PDF with "convert" in the subject, Amazon makes a Kindle book from it. For books it usually keeps the
printed line breaks, so sentences break mid-line, and you get no chapter list. Try it on a short PDF and compare.</p>
<h2>When to keep the PDF</h2>
<p>Comics, music scores, forms and pages that are mostly pictures read better as PDF on a bigger screen. Text books
read better as EPUB.</p>
""",
        [
            ("Why can't I change the font size of a PDF on Kindle?",
             "A PDF stores fixed pages, not flowing text, so there is nothing to resize. Convert it to EPUB and the font "
             "size setting works."),
            ("Does converting keep the chapters?",
             "Yes. Headings become chapters you can jump to from the Kindle's Go To menu."),
            ("Is it free?",
             "Free up to 2,000 pages, no signup. Whole scanned books are $1, $3 or $5 once with a full refund if you're not happy."),
        ],
        "How do I make PDF text bigger on my Kindle?",
    ),
    "put-pdf-books-on-new-kobo": (
        "New Kobo? How to read your PDF books on it",
        "Just got a Kobo? How to get your PDF books onto it, and why an EPUB reads much better than a PDF on a Kobo "
        "screen. Free up to 2,000 pages, no signup.",
        """
<p><b>Short answer:</b> a Kobo opens PDF, but as tiny fixed pages. Convert the PDF to EPUB on
<a href="/?s=seo-newkobo">ftak EPUB</a>, plug the Kobo into a computer with its USB cable and drag the EPUB onto it.
Unplug, and the book is in your library with chapters and text you can resize.</p>
<p><a class="cta" href="/?s=seo-newkobo">Convert a PDF for my Kobo</a></p>
<h2>Step by step</h2>
<ol>
<li><b>Convert the PDF.</b> Drop it on <a href="/?s=seo-newkobo">the converter</a>. Free up to 2,000 pages, no signup;
scans, the first 20 pages.</li>
<li><b>Connect the Kobo</b> to your computer with the USB cable and tap Connect on the Kobo screen. It shows up like a
USB stick.</li>
<li><b>Drag the EPUB</b> onto the Kobo drive. Any folder works.</li>
<li><b>Eject and unplug.</b> The Kobo imports the book, and it appears in My Books.</li>
</ol>
<p>Some Kobo models can also pull books from a cloud folder (look under More in the Kobo menu). If yours can, put the
EPUB there instead of using the cable.</p>
<h2>Why EPUB and not PDF</h2>
<p>EPUB is the Kobo's own format. Text reflows to the font and size you choose, and the table of contents works. A
PDF stays the printed page, so on a 6 to 8 inch screen you zoom and pan on every page.</p>
<h2>Scanned PDFs</h2>
<p>If the words in your PDF can't be highlighted, it's a scan. The converter reads every page and gives you real
text. <a href="/guides/scanned-pdf-to-epub-kobo-boox">Scans on Kobo and Boox</a>.</p>
<h2>Price</h2>
<p>Free up to 2,000 pages. A whole scanned book is $1, $3 or $5 once, by length and scan type, converted up to 2,000 pages, with a full refund if you're not happy.</p>
""",
        [
            ("Can a Kobo read PDF files?",
             "Yes, but as fixed pages with small text. An EPUB reads much better: the text reflows to your font size."),
            ("How do I put an EPUB on a Kobo?",
             "Connect the Kobo to a computer with USB, tap Connect, drag the EPUB onto the Kobo drive, then eject."),
            ("Is it free?",
             "Books up to 2,000 pages convert free with no signup. Whole scanned books are $1, $3 or $5 once."),
        ],
        "How do I put my PDF books on my new Kobo?",
    ),
    # 12-23: one narrow problem per page, each with our own counts (tests/bench31, scored 12-23). Broad "best ..."
    # questions never named us; the pages other small sites get cited for answer one exact question with a number.
    "research-paper-pdf-to-epub": (
        "Two-column research paper PDF to EPUB: 2 arXiv papers, 6 converters (December 2026)",
        "What happens to a two-column arXiv paper when you convert it to EPUB. LLaMA and Sentence-BERT through 6 "
        "converters: which ones read across the columns, split words, and what happens to tables and equations.",
        """
<style>.tw{overflow-x:auto;margin:18px 0}.tw table{border-collapse:collapse;font-size:14px;min-width:560px}
.tw th,.tw td{border:1px solid #e4ded2;padding:7px 9px;text-align:left;vertical-align:top;color:#3b3731}
.tw th{background:#f4f0e7}.ok{color:#2f6b3a;font-weight:700}
blockquote{margin:12px 0;padding:10px 16px;background:#fffdf8;border:1px solid #e4ded2;border-radius:6px;color:#3b3731}</style>
<p><b>Short answer:</b> check one sentence near the column gap before you trust the file. Of the 6 converters we ran
on two-column arXiv papers, two (Calibre on default settings and QuickCatPDF) read straight across both columns and
mixed two sentences into one. <a href="/?s=seo-paper">ftak EPUB</a>, EpubCC, BoostPDF and Convert2EPUB kept the
columns apart.</p>
<p><a class="cta" href="/?s=seo-paper">Convert a paper</a></p>
<h2>What reading across the columns looks like</h2>
<p>From page 1 of Sentence-BERT (arXiv 1908.10084). The paper says:</p>
<blockquote>it requires that both sentences are fed into the network, which causes a massive computational overhead</blockquote>
<p>QuickCatPDF's EPUB says:</p>
<blockquote>it requires that both sentences are fed sentences are passed to the transformer network into the network,
which causes a massive com- and the target value is predicted.</blockquote>
<p>The extra words belong to the other column. Calibre's file has the same mix, cut into separate paragraphs.</p>
<h2>The numbers</h2>
<div class="tw"><table>
<tr><th>Converter</th><th>Columns kept apart</th><th>Cut sentences, LLaMA (27 pages)</th><th>Cut sentences, Sentence-BERT (11 pages)</th><th>Words left split ("com- putational"), both</th></tr>
<tr><td>ftak EPUB (this site)</td><td class="ok">yes</td><td>0</td><td>0</td><td>0</td></tr>
<tr><td>BoostPDF</td><td class="ok">yes</td><td>29</td><td>9</td><td>0</td></tr>
<tr><td>EpubCC</td><td class="ok">yes</td><td>20</td><td>13</td><td>4</td></tr>
<tr><td>Convert2EPUB</td><td class="ok">yes</td><td>not run</td><td>35</td><td>5 (one paper)</td></tr>
<tr><td>QuickCatPDF</td><td>no</td><td>51</td><td>30</td><td>33</td></tr>
<tr><td>Calibre 8.5</td><td>no</td><td>439</td><td>256</td><td>182</td></tr>
</table></div>
<p style="font-size:13px">A cut sentence is a paragraph that stops mid-sentence and carries on in the next one. The other
converters' files are from 5 and 12 December 2026, ours from 23 December. Counted by our own script, so run your own
paper too. <a href="/guides/pdf-to-epub-converters-tested">All 10 test PDFs</a>.</p>
<h2>Tables, figures and equations</h2>
<ul>
<li><b>Figures and most tables</b> stay as pictures, so the numbers in them are right but don't resize with the text.</li>
<li><b>Equations on their own line</b> become pictures too. Symbols inside a sentence stay text.</li>
<li><b>Chapters:</b> Sentence-BERT got its numbered sections in the contents list. LLaMA got only four entries, so on
some papers you'll scroll or search instead.</li>
</ul>
<h2>Use something else when</h2>
<ul>
<li><b>arXiv's HTML version:</b> many newer papers have an HTML link next to the PDF. If yours does, it reads well on a phone as it is.</li>
<li><b>The PDF itself:</b> the paper is mostly math, or you have a 10 inch or bigger screen.</li>
</ul>
""",
        [
            ("How do I know if a converter mixed the columns?",
             "Open the EPUB at the first page with two columns and read three full sentences. If a sentence suddenly changes "
             "subject and later comes back, the converter read across the gap."),
            ("Can I read an arXiv paper on a Kindle?",
             "Yes. Convert the PDF to EPUB, then send the EPUB with Send to Kindle. The text resizes; figures and most tables stay pictures."),
            ("Is it free?",
             "Yes, for papers with selectable text: up to 2,000 pages, no signup."),
        ],
        "How do I convert a two-column research paper from PDF to EPUB?",
    ),
    "page-numbers-in-text-after-pdf-to-epub": (
        "Page numbers and headers in the middle of sentences after PDF to EPUB: 6 converters counted",
        "Why page numbers and running headers end up inside the text of a converted EPUB, how many each of 6 converters "
        "left in the same PDFs, and how to get rid of them.",
        """
<style>.tw{overflow-x:auto;margin:18px 0}.tw table{border-collapse:collapse;font-size:14px;min-width:560px}
.tw th,.tw td{border:1px solid #e4ded2;padding:7px 9px;text-align:left;vertical-align:top;color:#3b3731}
.tw th{background:#f4f0e7}.ok{color:#2f6b3a;font-weight:700}
blockquote{margin:12px 0;padding:10px 16px;background:#fffdf8;border:1px solid #e4ded2;border-radius:6px;color:#3b3731}</style>
<p><b>Short answer:</b> a PDF doesn't mark page numbers or headers as separate from the book, so a converter has to
notice that they repeat and drop them. If yours didn't, convert the PDF again with one that does.
<a href="/?s=seo-pagenum">ftak EPUB</a> left no page numbers and one header line in the two PDFs below; Calibre
left 194 loose page numbers and 97 header lines in the same two.</p>
<p><a class="cta" href="/?s=seo-pagenum">Convert the PDF again</a></p>
<h2>What it looks like</h2>
<p>From the Supreme Court opinion 303 Creative v. Elenis, converted with Calibre:</p>
<blockquote>See, e.g., Hurley, 515 U. S., at 571,<br>Cite as: 600 U. S. ____ (2023) 5<br>Syllabus<br>578; Dale, 530 U. S., at 659.</blockquote>
<p>The two middle lines are the top of page 5. They landed inside a citation.</p>
<h2>How many each converter left</h2>
<div class="tw"><table>
<tr><th>Converter</th><th>Supreme Court opinion (70 pages): header lines</th><th>Same: loose page numbers</th><th>Fed report (69 pages): loose page numbers</th></tr>
<tr><td>ftak EPUB (this site)</td><td>0</td><td>0</td><td>0</td></tr>
<tr><td>EpubCC</td><td>0</td><td>1</td><td>115</td></tr>
<tr><td>BoostPDF</td><td>69</td><td>0</td><td>98</td></tr>
<tr><td>QuickCatPDF</td><td>69</td><td>0</td><td>85</td></tr>
<tr><td>Convert2EPUB</td><td>69</td><td>64</td><td>not run</td></tr>
<tr><td>Calibre 8.5</td><td>69</td><td>8</td><td>186</td></tr>
</table></div>
<p style="font-size:13px">Loose page numbers = paragraphs that hold only a number, outside tables. In the Fed report some of
those are numbers from chart axes, which break up the text the same way. The other converters' files are from 5 and 12
December 2026, ours from 23 December. Our own script did the counting.
<a href="/guides/pdf-to-epub-converters-tested">All 10 test PDFs</a>.</p>
<h2>How to check your EPUB in ten seconds</h2>
<p>Search it for the book's title or the author's name. If the result list shows a hit every page or two, the headers are still in there.</p>
<h2>If you want to keep using Calibre</h2>
<p>Open the convert dialog, go to Search &amp; replace, and add a pattern for your book's header, for example the
exact title line. It works when the header is the same on every page. Each book needs its own pattern.</p>
""",
        [
            ("Why are there random numbers in my converted ebook?",
             "They are the printed page numbers. The converter copied them as text because a PDF doesn't label them."),
            ("Can I remove them from an EPUB I already have?",
             "Yes, by hand in an EPUB editor such as Sigil or Calibre's editor with search and replace. Converting the PDF "
             "again is usually quicker."),
            ("Is it free?",
             "Yes for PDFs with selectable text, up to 2,000 pages, no signup. For scans the first 20 pages are free."),
        ],
        "Why are page numbers and headers in the middle of my EPUB text?",
    ),
    "broken-lines-and-split-words-after-pdf-to-epub": (
        "PDF to EPUB broke every line? 1,023 cut sentences in one novel, and how to fix it",
        "Lines that stop halfway and words like exam- ple after converting a PDF to EPUB: why it happens, how 6 "
        "converters did on the same three novels, and the fix.",
        """
<style>.tw{overflow-x:auto;margin:18px 0}.tw table{border-collapse:collapse;font-size:14px;min-width:560px}
.tw th,.tw td{border:1px solid #e4ded2;padding:7px 9px;text-align:left;vertical-align:top;color:#3b3731}
.tw th{background:#f4f0e7}.ok{color:#2f6b3a;font-weight:700}
blockquote{margin:12px 0;padding:10px 16px;background:#fffdf8;border:1px solid #e4ded2;border-radius:6px;color:#3b3731}</style>
<p><b>Short answer:</b> the converter copied each printed line as its own paragraph. No reader setting repairs that;
the lines have to be joined when the PDF is converted. <a href="/?s=seo-lines">ftak EPUB</a> left 0 cut sentences in
A Christmas Carol. Calibre on default settings left 1,023 in the same PDF.</p>
<p><a class="cta" href="/?s=seo-lines">Convert the PDF again</a></p>
<h2>Cut sentences in three novels</h2>
<div class="tw"><table>
<tr><th>Converter</th><th>A Christmas Carol</th><th>The Great Gatsby</th><th>Heart of Darkness</th></tr>
<tr><td>ftak EPUB (this site)</td><td>0</td><td>0</td><td>0</td></tr>
<tr><td>BoostPDF</td><td>0</td><td>1</td><td>0</td></tr>
<tr><td>Convert2EPUB</td><td>4</td><td>8</td><td>13</td></tr>
<tr><td>EpubCC</td><td>9</td><td>11</td><td>6</td></tr>
<tr><td>QuickCatPDF</td><td>85</td><td>128</td><td>106</td></tr>
<tr><td>Calibre 8.5</td><td>1,023</td><td>10</td><td>46</td></tr>
</table></div>
<p>Calibre did fine on Gatsby and badly on A Christmas Carol, both from the same free ebook site. So one good result
doesn't tell you how the next PDF will come out.</p>
<h2>Words split by a hyphen</h2>
<p>When a printed word breaks over two lines, a plain copy gives you "exam- ple". In IRS Publication 501 (31 pages),
Calibre left 342 of these, QuickCatPDF 162, Convert2EPUB 47, EpubCC 26, and BoostPDF and ftak EPUB none.</p>
<p style="font-size:13px">A cut sentence is a paragraph that stops mid-sentence and carries on in the next one. The other
converters' files are from 5 and 12 December 2026, ours from 23 December. Our own script did the counting, so try your
own book as well. <a href="/guides/pdf-to-epub-converters-tested">All 10 test PDFs</a>.</p>
<h2>How to fix it</h2>
<ol>
<li><b>Go back to the PDF.</b> Repairing a broken EPUB by hand takes far longer than converting again.</li>
<li><b>Convert it with something that joins lines.</b> <a href="/?s=seo-lines">Ours</a> does it by itself.</li>
<li><b>In Calibre,</b> tick Enable heuristic processing in the convert dialog and leave Unwrap lines on. It helps on
some books (<a href="/guides/pdf-to-epub-vs-calibre">what it missed in one test</a>).</li>
<li><b>Check one page.</b> Make the font bigger. Every line should refill the full width of the screen.</li>
</ol>
""",
        [
            ("Why does each line end halfway across the screen?",
             "Each printed line became its own paragraph, so the text can't flow to fill your screen. The PDF has to be "
             "converted again with the lines joined."),
            ("Does Send to Kindle fix broken lines?",
             "No. If the EPUB already has broken lines, Send to Kindle delivers them as they are."),
            ("Is it free?",
             "Yes for PDFs with selectable text, up to 2,000 pages, no signup. For scans the first 20 pages are free."),
        ],
        "Why does my EPUB have broken lines and split words after converting from PDF?",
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
<h2>Quick answers</h2>
<ul>
<li><a href="/guides/best-pdf-to-epub-converter-with-chapters">Best website to convert a PDF book to EPUB with chapters</a></li>
<li><a href="/guides/scanned-pdf-to-epub-for-kindle">Scanned PDF to EPUB with OCR for Kindle</a></li>
<li><a href="/guides/best-pdf-to-epub-converter-for-kindle">Best tool to convert PDF to EPUB for Kindle</a></li>
<li><a href="/guides/best-free-pdf-to-epub-converter">Best free PDF to EPUB converter</a></li>
<li><a href="/guides/scanned-pdf-to-epub-kobo-boox">Scanned PDF to EPUB for Kobo, Boox and other e-readers</a></li>
</ul>
<h2>Fix a bad conversion</h2>
<ul>
<li><a href="/guides/broken-lines-and-split-words-after-pdf-to-epub">Broken lines and split words after PDF to EPUB</a></li>
<li><a href="/guides/page-numbers-in-text-after-pdf-to-epub">Page numbers and headers in the middle of the text</a></li>
<li><a href="/guides/research-paper-pdf-to-epub">Two-column research papers: 6 converters tested</a></li>
</ul>
<h2>New e-reader?</h2>
<ul>
<li><a href="/guides/put-pdf-books-on-new-kindle">New Kindle? How to put your PDF books on it</a></li>
<li><a href="/guides/pdf-text-too-small-on-kindle">PDF text too small on Kindle? How to fix it</a></li>
<li><a href="/guides/put-pdf-books-on-new-kobo">New Kobo? How to read your PDF books on it</a></li>
</ul>
"""
