# bench31: WandPDF's 31-PDF list (wandpdf.com/pdf-to-epub-converters-tested, run 2026-11-26)
Fetched 2026-11-28 run (11-27 IST evening). Public documents only. 10 of 31 so far; rest = TODO.

| file | WandPDF title | pages | source |
|---|---|---|---|
| christmas-carol.pdf | A Christmas Carol | 106 | https://www.planetebook.com/free-ebooks/a-christmas-carol.pdf |
| gatsby.pdf | The Great Gatsby | 193 | https://www.planetebook.com/free-ebooks/the-great-gatsby.pdf |
| heart-of-darkness.pdf | Heart of Darkness | 131 | https://www.planetebook.com/free-ebooks/heart-of-darkness.pdf |
| fcm200.pdf | Full Circle Magazine #200 | 67 | https://dl.fullcirclemagazine.org/issue200_en.pdf |
| fed-fsr-2024-04.pdf | Financial Stability Report, April 2024 | 69 | https://www.federalreserve.gov/publications/files/financial-stability-report-20240419.pdf |
| irs501.pdf | IRS Publication 501 | 31 | https://www.irs.gov/pub/irs-pdf/p501.pdf (current year edition, may differ from theirs) |
| llama.pdf | LLaMA | 27 | https://arxiv.org/pdf/2302.13971 |
| nist80063b.pdf | NIST SP 800-63B | 80 | https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-63b.pdf |
| sbert.pdf | Sentence-BERT | 11 | https://arxiv.org/pdf/1908.10084 |
| scotus-303creative.pdf | 303 Creative LLC v. Elenis | 70 | https://www.supremecourt.gov/opinions/22pdf/21-476_c185.pdf |

Not fetched (URL returned HTML): GNU grep manual (gnu.org/software/grep/manual/grep.pdf), Constitución Española (boe.es), The Yellow Wallpaper (planetebook). TODO: the other 18 incl. Arabic Merchant of Venice, Japanese Miyazawa, Chinese LaTeX intro, Russian Pushkin.

Run: ours = scripts/manual_convert.py at 4faaff5 (same pipeline as the site); Calibre 8.5.0 = `ebook-convert in.pdf out.epub` defaults (python:3.11-slim + apt calibre, local Docker). Score: `uv run --with pymupdf python score.py pdf ours calibre` → results-2026-11-28.txt.

## Full list (WandPDF page fetched 12-05; no source URLs given there, find each by title)
Their result 11-26 (31 books, clean = no defect): WandPDF 23, Marker 2.1.0 16, Docling 2.145.0 13, Calibre 8.5 2.
Their thresholds (stricter than score.py in places): split > 1/50 paras; page numbers ≥ 2; running heads ≥ 1;
lost text = runs of 12+ missing words > 0.3% and > 20; hyphens > 5 + 1/1000 words; lines not joined = avg < 12 words/para
(200+ paras); columns ≥ 3 joins and ≥ 1/15k words; garbage ≥ 1 bad char; text→headings ≥ 10 cut sentences or ≥ 3 labels;
Arabic/CJK broken > 1%. TODO: port these thresholds into score.py so our table compares like for like.

Done (10): christmas-carol, gatsby, heart-of-darkness, fcm200, fed-fsr-2024-04, irs501, llama, nist80063b, sbert, scotus-303creative.
To fetch (21): Bayesian Inference for Dynamic Spatial Quantile Models with Interactive Effects (arXiv, 30 p); How Do You Sleep? (Book Dash, 18 p);
CC Certificate Course Handbook (22 p); Les licences Creative Commons (poster, FR, 1 p); Constitución Española (BOE, ES, 39 p);
GNU grep manual (44 p); Le Grand Meaulnes (FR, 423 p); LibreOffice: Using Styles and Templates (21 p);
The Not So Short Introduction to LaTeX, Chinese (139 p); The Merchant of Venice, Arabic tr. Elias Fayyad (60 p);
The Restaurant of Many Orders, Miyazawa (JA, 6 p); NASA: Propulsion With the Space Launch System educator guide (48 p);
Open Research (OER Hub, 79 p); Domain Adaptation in NMT using a Qualia-Enriched FrameNet (LREC 2022, 12 p);
The Queen of Spades, Pushkin (RU, 16 p); Sugar the Robot and the Race to Save the Earth (102 p);
Sendov's Conjecture for Sufficiently High Degree Polynomials, Tao (38 p); UK DfT TAG unit A4.2 Distributional Impact Appraisal (85 p);
La Lupa, Verga (IT, 46 p); Later Poems, W. B. Yeats (244 p); The Yellow Wallpaper (15 p).
Their per-book fails worth beating: all four failed fcm200, irs501, LaTeX-zh, Merchant-ar, NASA SLS, fed-fsr, DfT TAG; WandPDF failed only LLaMA there.
Fetched 12-05: tao-sendov.pdf (38 p, https://arxiv.org/pdf/2012.04125), constitucion-es.pdf (39 p, https://www.boe.es/buscar/pdf/1978/BOE-A-1978-31229-consolidado.pdf).
