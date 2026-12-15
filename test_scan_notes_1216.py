"""Esteban 12-16 (El mundo en el oído, Spanish 576-p scan with a text layer): footnotes at each page foot
stood in the prose between two halves of a sentence, and the odd/even running heads ("OÍDO Y
CONOCIMIENTO" / "I. EL SONIDO DEL ORIGEN") made a chapter of every page (515 contents entries).

Run: python3 test_scan_notes_1216.py
"""
import os, sys, tempfile
from pathlib import Path

os.environ["LOG_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app as pdf2epub

PROSE = ("Oír sirve para sancionar el ahora y predecirlo, y en la cultura del país del Nilo se acostumbraba "
         "a pintar una oreja de toro en señal de vigilancia y atención, pues éste permanecía siempre alerta. ")


def book():
    pages = ["EL MUNDO EN EL OÍDO\n\nRAMÓN ANDRÉS", "",
             "I. EL SONIDO DEL ORIGEN\n\nOÍDO Y CONOCIMIENTO\n\n" + PROSE * 3 + "\n\n15"]
    n = 1
    for folio in range(16, 26):
        head = "I. EL SONIDO DEL ORIGEN" if folio % 2 == 0 else "OÍDO Y CONOCIMIENTO"
        body = PROSE * 2 + f"Así lo narra Apolodoro{n} con toda diligencia.{n + 1} " + PROSE
        if folio == 17:
            body += "y él, por contra, cuidó"  # the sentence goes on over the page
        notes = f"{n} Iconologia di... nella quale si descrivono diversi imagini, Siena, 1613.\n\n" \
                f"{n + 1} Biblioteca mitológica I, 97."
        if folio == 18:
            body = "de las crías de los reptiles, tuvo su recompensa. " + body
        pages.append(f"{head}\n\n{body}\n\n{notes}\n\n{folio}")
        n += 2
    return pages


def main():
    chapters = pdf2epub.ocr_chapters(book())
    rows = [r for ch in chapters for r in ch]
    heads = [t for k, t in rows if k in ("h1", "part", "h2")]
    assert len(heads) <= 3, heads  # the chapter (and its section), not one per page
    assert all(heads.count(h) == 1 for h in heads), heads
    fns = [t for k, t in rows if k == "fn"]
    assert len(fns) == 20, fns
    assert fns[0].startswith("1 Iconologia") and fns[1] == "2 Biblioteca mitológica I, 97.", fns[:2]
    prose = [t for k, t in rows if k == "p"]
    assert not any("Iconologia" in t or "Biblioteca" in t for t in prose), [t for t in prose if "Biblio" in t]
    assert any("Apolodoro¹ con toda diligencia.²" in t for t in prose)  # markers raised
    assert any("cuidó de las crías" in t for t in prose)  # the notes no longer cut the sentence
    # a numbered list at a page foot is no footnote (no marker for it above)
    body, notes = pdf2epub._page_notes(["Steps for the dish you cook for your whole family at the weekend "
                                        "after work, in order, with what you need for it", "1 cup of flour", "2 eggs"])
    assert notes == [] and body[-1] == "2 eggs"
    print("ok test_scan_notes_1216")


if __name__ == "__main__":
    main()
