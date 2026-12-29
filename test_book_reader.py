# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
import io
import json
import re
import sqlite3
import zipfile
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import numpy as np
import pymupdf
import pytest

import book_exporter as be
import book_reader as br
import komunikaty
import politico_bridge as pb

FONT = pymupdf.Font("helv")
TEXT = [
    "Uchwała Nr XII/69/2024 Rady Miejskiej w Ćmielowie",
    "w sprawie zmian w budżecie gminy na 2024 rok",
    "Przewodnicząca Rady przeczytała treść uchwały.",
    "Kwota wydatków wynosi 39 323,50 zł brutto.",
]


def scan(draw, turn=0, tilt=0.0):
    """Strona zamieniona w obraz, jak ze skanera."""
    d = pymupdf.open()
    p = d.new_page()
    draw(p)
    pix = p.get_pixmap(matrix=pymupdf.Matrix(200 / 72, 200 / 72).prerotate(turn + tilt))
    out = pymupdf.open()
    q = out.new_page(width=pix.w * 0.36, height=pix.h * 0.36)
    q.insert_image(q.rect, pixmap=pix)
    return out.tobytes()


def prose(p):
    tw = pymupdf.TextWriter(p.rect)
    for i, t in enumerate(TEXT * 3):
        tw.append((70, 90 + i * 22), t, font=FONT, fontsize=12)
    tw.write_text(p)


def table(p):
    tw = pymupdf.TextWriter(p.rect)
    for i, (a, b, c) in enumerate(
        [
            ("4210", "Zakup materiałów i wyposażenia", "-1 000,00"),
            ("4260", "Zakup energii", "5 000,00"),
            ("4270", "Zakup usług remontowych", "49 730,63"),
            ("4300", "Zakup usług pozostałych", "16 000,00"),
        ]
        * 2
    ):
        y = 100 + i * 14
        for x, t in ((62, a), (100, b), (420, c)):
            tw.append((x, y + 10), t, font=FONT, fontsize=9)
        for x0, x1 in ((58, 96), (96, 410), (410, 500)):
            p.draw_rect((x0, y, x1, y + 14), width=0.8)
    tw.write_text(p)


@pytest.mark.parametrize(("turn", "tilt"), [(0, 0.0), (0, 1.5), (90, 0.0), (180, 0.0)])
def test_prose(turn, tilt):
    raw = scan(prose, turn, tilt)
    pages = br.read_document(raw, cache=None)
    text = br.plain_text(pages)
    assert text.count("mielowie") == 3 and text.count("39 323,50 zł") == 3 and text.count("Przewodnicząca Rady przeczytała treść uchwały.") == 3
    assert br.quality(pages)["sure_pct"] >= 90
    with pymupdf.open("pdf", br.searchable_pdf(raw, pages)) as d:
        hits = d[0].search_for("Przewodnicząca") if turn == 0 else [1]
        assert "mielowie" in d[0].get_text() and hits and len(d[0].get_images()) == 1


def test_ruled_table_keeps_amounts():
    pages = br.read_document(scan(table), cache=None)
    text = br.plain_text(pages)
    for amount in ("-1 000,00", "5 000,00", "49 730,63", "16 000,00"):
        n = text.count(amount)
        assert n == 2 or (n == 1 and br.quality(pages)["unsure"]), text  # pomylka musi byc oznaczona
    assert "Zakup materiałów i wyposażenia" in text and br.is_table(br.page_lines(pages[0]["words"]))
    with pymupdf.open("pdf", br.readable_pdf(pages, "t")) as d:
        assert "49 730,63" in d[0].get_text()


def test_born_digital_page_is_not_guessed():
    d = pymupdf.open()
    prose(d.new_page())
    pages = br.read_document(d.tobytes(), cache=None)
    assert not pages[0]["ocr"] and all(w[5] for w in pages[0]["words"]) and br.quality(pages)["sure_pct"] is None


def test_disagreement_is_marked():
    a, b = [[0, 0, 50, 10, "Nowak"], [60, 0, 90, 10, "14"]], [[0, 0, 50, 10, "Nowak,"], [60, 0, 90, 10, "11"]]
    assert {w[4]: w[5] for w in br.merge_readings(a, b)}.get("Nowak", 1) == 1
    assert next(w[5] for w in br.merge_readings(a, b) if w[4] in ("14", "11")) == 0


def test_numeric_punctuation_and_minus_must_agree():
    """v2.0: Utrata minusa, przecinka lub zmiana kropki na przecinek w liczbie musi oznaczyc slowo jako niepewne."""
    assert not br._same_word("-1000,00", "1000,00")
    assert not br._same_word("32350", "323,50")
    assert not br._same_word("1.250", "1,250")
    assert br._same_word("–1000,00", "-1000,00")
    a, b = [[0, 0, 50, 10, "-1000,00"]], [[0, 0, 50, 10, "1000,00"]]
    assert br.merge_readings(a, b)[0][5] == 0


def test_sentence_cut_by_page_end():
    para = lambda t: {"words": [[x, 1] for x in t.split()], "centred": False, "sizes": [1]}
    got = br.join_pages([[para("Rada postanowiła przyjąć wieloletni pro-")], [para("gram inwestycji."), para("Nowy akapit.")]])
    assert " ".join(w for w, _ in got[0][0]["words"]).endswith("wieloletni program inwestycji.") and len(got[1]) == 1


def test_cache_files_and_originals(tmp_path):
    src = tmp_path / "skan.pdf"
    src.write_bytes(scan(prose))
    before = src.read_bytes()
    r = br.convert(src)
    assert src.read_bytes() == before and sorted(p.name for p in tmp_path.iterdir()) == ["skan.pdf", "skan.txt", "skan_czytelny.pdf", "skan_przeszukiwalny.pdf"]
    assert br.collect([tmp_path]) == [src] and r["scans"] == 1


def test_multiformat_export_pdf_epub_md_txt(tmp_path):
    """v2.0: Jednoczesne generowanie PDF (przeszukiwalny + czytelny), EPUB 3, Markdown (.md) i TXT."""
    src = tmp_path / "ksiazka_skan.pdf"
    src.write_bytes(scan(table))
    r = br.convert(src, formats="all")
    assert set(r["files"].keys()) == {"przeszukiwalny", "czytelny", "epub", "md", "tekst"}

    epub_file = tmp_path / "ksiazka_skan.epub"
    md_file = tmp_path / "ksiazka_skan.md"
    assert epub_file.is_file() and md_file.is_file()

    # Walidacja struktury EPUB 3
    with zipfile.ZipFile(epub_file, "r") as zf:
        names = zf.namelist()
        assert names[0] == "mimetype"
        assert zf.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"
        assert "META-INF/container.xml" in names
        assert "OEBPS/content.opf" in names
        assert "OEBPS/nav.xhtml" in names
        assert "OEBPS/toc.ncx" in names
        xhtml = zf.read("OEBPS/content.xhtml").decode("utf-8")
        assert "Zakup materiałów" in xhtml and "<table>" in xhtml

    # Walidacja tabeli GFM w pliku Markdown
    md_txt = md_file.read_text(encoding="utf-8")
    assert "| --- |" in md_txt and "49 730,63" in md_txt


def test_book_mode_strips_running_headers_and_splits_chapters():
    """v2.0: Tryb ksiazki usuwa powtarzalna zywa pagine i numery stron oraz dzieli rozdzialy w EPUB 3 i PDF TOC."""
    pages = []
    for idx, ch_num in enumerate(("Rozdział I", "Rozdział I", "Rozdział II", "Rozdział II"), start=1):
        words = [
            [60, 25, 250, 35, f"Kronika Miasta {idx}", 1],  # zywa pagina na gorze
        ]
        if idx in (1, 3):
            words.append([60, 90, 220, 112, ch_num, 1])
        words.append([60, 140, 460, 152, "Treść właściwa akapitu książki o historii samorządu.", 1])
        words.append([280, 790, 300, 802, str(idx), 1])  # samotny numer strony na dole
        pages.append({"ocr": True, "words": words, "size": (595.0, 842.0), "matrix": [1, 0, 0, 1, 0, 0], "angle": 0})

    book_txt = be.build_book_txt(pages)
    assert "Kronika Miasta" not in book_txt
    assert "Rozdział I" in book_txt and "Rozdział II" in book_txt

    epub_raw = br.epub_bytes(pages, "Kronika", book_mode=True)
    with zipfile.ZipFile(io.BytesIO(epub_raw), "r") as zf:
        assert "OEBPS/chapter_001.xhtml" in zf.namelist()
        assert "OEBPS/chapter_002.xhtml" in zf.namelist()

    pdf_raw = br.readable_pdf(pages, "Kronika", book_mode=True)
    with pymupdf.open("pdf", pdf_raw) as doc:
        toc_titles = [item[1] for item in doc.get_toc()]
        assert "Rozdział I" in toc_titles and "Rozdział II" in toc_titles


def test_spread_splitting_in_book_mode():
    """v2.0: Rozkladowka (szeroka podwojna strona) jest dzielona na lewa i prawa strone w trybie ksiazki."""
    d = pymupdf.open()
    p = d.new_page(width=900, height=550)
    tw = pymupdf.TextWriter(p.rect)
    for i in range(6):
        tw.append((60, 100 + i * 24), "Lewa strona książki z wyraźnym drukiem.", font=FONT, fontsize=12)
        tw.append((520, 100 + i * 24), "Prawa strona książki po drugiej stronie.", font=FONT, fontsize=12)
    tw.write_text(p)
    pix = p.get_pixmap(matrix=pymupdf.Matrix(180 / 72, 180 / 72))
    out = pymupdf.open()
    q = out.new_page(width=900, height=550)
    q.insert_image(q.rect, pixmap=pix)
    raw = out.tobytes()

    single = br.read_document(raw, cache=None, book_mode=False)
    split = br.read_document(raw, cache=None, book_mode=True)
    assert len(single) == 1 and len(split) == 2
    assert "Lewa" in br.plain_text([split[0]]) and "Prawa" in br.plain_text([split[1]])


def test_table_decimal_sum_verification():
    """v2.0 (Prompt 4): Suma zgodna, jedna cyfra zmieniona, brak wiersza sumy, wartosci ujemne."""
    mk_row = lambda a, b, s=0: [{"text": a, "sure": 1, "bbox": [0, 0, 10, 10]}, {"text": b, "sure": s, "bbox": [20, 0, 50, 10]}]

    # 1 & 4: Suma zgodna + wartosci ujemne -> wszystkie skladniki potwierdzone (sure == 1), bez zmian cyfr
    good_rows = [mk_row("Pozycja A", "-1 000,00", 0), mk_row("Pozycja B", "5 250,50", 0), mk_row("Pozycja C", "749,50", 1), mk_row("Razem", "5 000,00", 0)]
    checks = br.verify_table_sums(good_rows)
    assert len(checks) == 1 and checks[0]["ok"] is True
    assert all(r[1]["sure"] == 1 for r in good_rows)

    # 2: Jedna cyfra zmieniona -> cala kolumna oznaczona jako niepewna (sure == 0), liczby NIE zostaly zmienione
    bad_rows = [mk_row("Pozycja A", "-1 000,00", 1), mk_row("Pozycja B", "5 250,50", 1), mk_row("Pozycja C", "749,50", 1), mk_row("Ogółem", "5 080,00", 1)]
    bad_checks = br.verify_table_sums(bad_rows)
    assert len(bad_checks) == 1 and bad_checks[0]["ok"] is False and bad_checks[0]["diff"] == "+80,00"
    assert all(r[1]["sure"] == 0 for r in bad_rows)
    assert bad_rows[3][1]["text"] == "5 080,00"  # zakaz poprawiania liczby pod sume

    # 3: Brak wiersza sumy -> pusta lista kontroli, pewnosc komorek bez zmian
    no_sum_rows = [mk_row("Pozycja A", "100,00", 1), mk_row("Pozycja B", "200,00", 0), mk_row("Pozycja C", "300,00", 1)]
    assert br.verify_table_sums(no_sum_rows) == []
    assert [r[1]["sure"] for r in no_sum_rows] == [1, 0, 1]


def test_tables_xlsx_and_office_magic_bytes(tmp_path):
    """v2.0 (Prompt 3, 7, 8): Zapis <nazwa>_tabele.xlsx z zoltymi komorkami, office_text po pierwszych bajtach i warianty OCR."""
    # Prompt 8: warianty z roznych odczytow
    merged, variants = br.merge_readings_with_variants([[0, 0, 50, 10, "14 000,00"]], [[0, 0, 50, 10, "11 000,00"]])
    assert merged[0][5] == 0 and set(variants["0"]) == {"14 000,00", "11 000,00"}

    # Prompt 3: eksport tabeli do .xlsx z niepewna komorka na zolto (#FFFFED73) i odczyt zwrotny przez office_text
    page_with_table = {
        "ocr": True,
        "words": [],
        "size": (595.0, 842.0),
        "matrix": [1, 0, 0, 1, 0, 0],
        "angle": 0,
        "tables": [{
            "cols": 2,
            "rows": [
                [{"text": "Paragraf", "sure": 1, "bbox": [0, 0, 10, 10]}, {"text": "Kwota", "sure": 1, "bbox": [20, 0, 50, 10]}],
                [{"text": "4210 Zakup", "sure": 1, "bbox": [0, 20, 10, 30]}, {"text": "49 730,63", "sure": 0, "bbox": [20, 20, 50, 30]}],
            ],
            "sum_checks": [],
        }],
    }
    xlsx_path = tmp_path / "budzet_tabele.xlsx"
    xlsx_path.write_bytes(br.tables_xlsx_bytes([page_with_table], "Budżet"))
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        styles = zf.read("xl/styles.xml").decode("utf-8")
        sheet = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert "FFFFED73" in styles
        assert 's="2"' in sheet and "49 730,63" in sheet
    assert "49 730,63" in br.office_text(xlsx_path)

    # Prompt 7: plik z rozszerzeniem .doc bedacy w rzeczywistosci HTML, RTF oraz .docx
    fake_html_doc = tmp_path / "uchwala_html.doc"
    fake_html_doc.write_text("<html><body><p>Uchwała Rady w Ćmielowie</p><table><tr><td>4210</td><td>15 200,00</td></tr></table></body></html>", encoding="utf-8")
    assert "Ćmielowie" in br.office_text(fake_html_doc) and "4210    15 200,00" in br.office_text(fake_html_doc)

    fake_rtf_doc = tmp_path / "pismo_rtf.doc"
    fake_rtf_doc.write_bytes(b"{\\rtf1\\ansi\\uc1 Zarz\\u261?dzenie Nr 5 \\par Kwota 12 300,00 z\\u322?}")
    rtf_txt = br.office_text(fake_rtf_doc)
    assert "Zarządzenie Nr 5" in rtf_txt and "12 300,00 zł" in rtf_txt

    fake_docx_doc = tmp_path / "nowy_word.doc"
    with zipfile.ZipFile(fake_docx_doc, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Protokół sesji w Ostrowcu Świętokrzyskim</w:t></w:r></w:p></w:body></w:document>",
        )
    assert "Ostrowcu Świętokrzyskim" in br.office_text(fake_docx_doc)


def test_human_word_corrections_and_crop(tmp_path):
    """v2.0: Poprawione przez czlowieka slowo staje sie pewne (1), a wycinek PNG generuje sie poprawnie."""
    src = tmp_path / "dokument.pdf"
    src.write_bytes(scan(prose))
    pages = br.read_document(src, cache=None, apply_saved_fixes=False)
    pages[0]["words"][0][5] = 0
    fid = br.word_fix_id(0, pages[0]["words"][0])
    fixed = br.apply_corrections(pages, {fid: {"text": "Uchwała", "deleted": False}})
    assert fixed[0]["words"][0][4] == "Uchwała" and fixed[0]["words"][0][5] == 1

    crop_png = br.render_word_crop_png(src, 0, pages[0]["words"][0][:4], pages[0])
    assert crop_png.startswith(b"\x89PNG\r\n\x1a\n")


def test_politico_json_cli_bridge(tmp_path, capsys):
    src = tmp_path / "pismo.pdf"
    src.write_bytes(scan(prose))
    code = br.main(["--politico-json", "--tylko-pewne-liczby", str(src)])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True and "39 323,50" in payload["text"] and payload["quality"]["scans"] == 1
    assert isinstance(pb.politico_status(), dict)


def test_bad_files():
    with pytest.raises(br.ReaderError):
        br.read_document(b"to nie jest pdf")
    with pytest.raises(br.ReaderError):
        br.read_document(scan(prose), lang="xyz")
    assert br.skew_angle(np.full((300, 300), 255, np.uint8)) == 0.0


def test_unsure_amount_is_hidden_whole():
    w = [
        [0, 0, 40, 10, "Dotacja", 1],
        [45, 0, 60, 10, "407", 0],
        [64, 0, 90, 10, "344,86", 1],
        [93, 0, 100, 10, "zł", 1],
        [0, 20, 40, 30, "Razem", 1],
        [45, 20, 60, 30, "118", 1],
        [64, 20, 80, 30, "244", 1],
    ]
    page = {"ocr": True, "words": w, "size": (200, 200), "matrix": [1, 0, 0, 1, 0, 0], "angle": 0}
    text = br.plain_text([page], only_sure_numbers=True)
    assert "344,86" not in text and "[?] [?] zł" in text and "118 244" in text and "407 344,86" in br.plain_text([page])


def test_third_reading_settles_the_dispute():
    a, b, c = ([[0, 0, 50, 10, t]] for t in ("14000", "11000", "14000"))
    assert br.merge_readings(a, b)[0][5] == 0 and br.merge_readings(a, b, c) == [[0, 0, 50, 10, "14000", 1]]


# ============================================================ v2.0.1: bledy znalezione podczas kontroli
def budget_words(rows):
    out = []
    for i, (label, amount) in enumerate(rows):
        for x, text in ((50, label), (400, amount)):
            for t in text.split():
                out.append([x, 40 + i * 20, x + len(t) * 5, 50 + i * 20, t, 1])
                x += len(t) * 5 + 3
    return out


def as_page(words):
    return {"ocr": True, "words": words, "size": (595, 842), "matrix": [1, 0, 0, 1, 0, 0], "angle": 0}


def test_wrong_sum_reaches_text_and_politico():
    w = budget_words([("Zakup energii", "5 000,00"), ("Zakup usług", "49 780,63"), ("Pozostałe", "1 000,00"), ("Razem", "55 730,63")])
    br.extract_page_tables(w, mark_words=True)
    text = br.plain_text([as_page(w)], only_sure_numbers=True)
    assert "49 780,63" not in text and "55 730,63" not in text and "[?]" in text and "Zakup energii" in text
    assert "49 780,63" in br.plain_text([as_page(w)])  # cyfry bez zmian


BUDGET = [("600 Transport", "3 000,00"), ("60016 Drogi gminne", "3 000,00"), ("4210 Materiały", "1 000,00"), ("4300 Usługi", "2 000,00"),
          ("Dział 700 Mieszkania", "500,00"), ("Rozdział 70005 Grunty", "500,00"), ("§ 4300 Usługi", "500,00"), ("Ogółem", "3 500,00")]


def test_subtotals_are_not_counted_twice():
    w = budget_words(BUDGET)
    tb = br.extract_page_tables(w, mark_words=True)[0]
    assert tb["sums_ok"] is True and all(x[5] for x in w)


def test_wrong_digit_deep_in_budget_marks_its_own_group():
    rows = [("4210 Materiały", "1 900,00") if r[0].startswith("4210") else r for r in BUDGET]
    w = budget_words(rows)
    tb = br.extract_page_tables(w, mark_words=True)[0]
    text = br.plain_text([as_page(w)], only_sure_numbers=True)
    assert tb["sums_ok"] is False and "1 900,00" not in text and "3 500,00" in text and text.count("500,00") >= 3


def test_human_word_survives_sum_check_and_can_fix_it():
    w = budget_words([("Zakup energii", "5 000,00"), ("Zakup usług", "49 780,63"), ("Pozostałe", "1 000,00"), ("Razem", "55 730,63")])
    br.extract_page_tables(w, mark_words=True)
    bad = next(x for x in w if x[4] == "780,63")
    good = br.apply_corrections([as_page(w)], {br.word_fix_id(0, bad): {"text": "730,63"}})[0]
    assert all(x[5] for x in good["words"]) and good["tables"][0]["sums_ok"] is True
    still = br.apply_corrections([as_page(w)], {br.word_fix_id(0, bad): {"text": "781,63"}})[0]
    assert next(x for x in still["words"] if x[4] == "781,63")[5] == 1


def test_foreign_and_edited_files_are_never_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "CACHE", tmp_path / "pamiec")
    src = tmp_path / "skan.pdf"
    src.write_bytes(scan(table))
    for ext in ("txt", "epub", "md"):
        (tmp_path / f"skan.{ext}").write_text("CUDZY", encoding="utf-8")
    pages = br.read_document(src, cache=None)
    first = br.export_pages(src, pages, formats="pelne")
    assert all((tmp_path / f"skan.{e}").read_text(encoding="utf-8") == "CUDZY" for e in ("txt", "epub", "md"))
    assert br.export_pages(src, pages, formats="pelne") == first  # wlasne pliki odswieza w miejscu
    sheet = next(p for p in tmp_path.glob("skan_tabele*.xlsx"))
    sheet.write_bytes(b"poprawione recznie")
    again = br.export_pages(src, pages, formats="pelne")
    assert sheet.read_bytes() == b"poprawione recznie" and again["tabele_xlsx"].endswith("skan_tabele_2.xlsx")
    assert br.collect([tmp_path]) == [src] or {p.suffix for p in br.collect([tmp_path])} <= {".pdf"}


def test_enhancement_is_off_by_default(monkeypatch):
    def forbidden(*_a, **_k):
        raise AssertionError("ulepszanie wlaczone bez zgody")

    monkeypatch.setattr(br, "clean_margins", forbidden)
    monkeypatch.setattr(br, "flatten_shadow", forbidden)
    raw = scan(prose)
    assert "mielowie" in br.plain_text(br.read_document(raw, cache=None))
    with pymupdf.open("pdf", raw) as d:
        assert br._page_key(d[0], "pol", "", "off") != br._page_key(d[0], "pol", "", "auto")


def politico_db(folder, status, note, text):
    db = sqlite3.connect(folder / "radar_sejm.db")
    db.executescript("CREATE TABLE gov_units(id INTEGER,name,kind); CREATE TABLE gov_documents(id INTEGER,unit_id,kind,event_date,modified_at);"
                     "CREATE TABLE gov_files(id INTEGER,document_id,local_name,name,pages,status,note,text);"
                     "INSERT INTO gov_units VALUES(1,'G','x'); INSERT INTO gov_documents VALUES(1,1,'UCHWALY','2025','2025');")
    db.execute("INSERT INTO gov_files VALUES(1,1,'a.pdf','a',1,?,?,?)", (status, note, text))
    db.commit()
    files = folder / "pdfs_cache" / "gmina" / "1"
    files.mkdir(parents=True)
    (files / "a.pdf").write_bytes(scan(prose))
    return db


@pytest.mark.parametrize("failure", [BrokenProcessPool("pamiec"), MemoryError(), RuntimeError("awaria"), br.ReaderError("nie moge zapisac")])
def test_failure_never_erases_politico_text(tmp_path, monkeypatch, failure):
    def boom(*_a, **_k):
        raise failure

    row = ("TEKST", "Odczytane ze skanu, pewnych słów 80%", "DOBRY TEKST")
    db = politico_db(tmp_path, *row)
    monkeypatch.setattr(br, "read_document", boom)
    if isinstance(failure, (BrokenProcessPool, MemoryError)):
        with pytest.raises(br.ReaderError):
            pb.read_politico_scans(custom_path=tmp_path)
    else:
        assert pb.read_politico_scans(custom_path=tmp_path)["errors"] == 1
    assert db.execute("SELECT status, note, text FROM gov_files").fetchone() == row


def test_weak_or_broken_scan_keeps_earlier_politico_text(tmp_path, monkeypatch):
    db = politico_db(tmp_path, "TEKST", "Odczytane ze skanu, pewnych słów 80%", "DOBRY TEKST")
    monkeypatch.setattr(br, "read_document", lambda *_a, **_k: [as_page([])])
    assert pb.read_politico_scans(custom_path=tmp_path)["unreadable"] == 1
    status, text, note = db.execute("SELECT status, text, note FROM gov_files").fetchone()
    assert (status, text) == ("TEKST", "DOBRY TEKST") and note.startswith(pb.READER_MARK)


@pytest.mark.parametrize("broken", [("6OO Transport", "3 000,00"), ("600 Transport", "3 OOO,00")])
def test_table_read_with_gaps_is_not_judged(broken):
    """Zgubiony kod albo nieczytelna kwota psuje rachunek, ale nie znaczy, ze pozostale cyfry sa zle."""
    w = budget_words([broken, *BUDGET[1:]])
    tb = br.extract_page_tables(w, mark_words=True)[0]
    assert tb["sum_checks"] == [] and all(x[5] for x in w)


def test_table_squeezed_into_one_column_does_not_crash():
    """v2.0.2: szerokie wiersze zlewaly wszystkie kolumny w jedna i odczyt konczyl sie 'list index out of range'."""
    w = []
    for i, spans in enumerate([((50, 200), (260, 400)), ((120, 330), (350, 500))] * 3):
        w += [[x0, 40 + i * 20, x1, 50 + i * 20, t, 1] for (x0, x1), t in zip(spans, ("opis", "12,50"), strict=True)]
    assert br.is_table(br.page_lines(w)) and br.extract_page_tables(w, mark_words=True) == []
    assert "12,50" in br.plain_text([as_page(w)])


def test_gui_log_polling_never_duplicates_entries(tmp_path, monkeypatch):
    """v2.0.2 (Zadanie 1): nakladajace sie odpytania /api/status?since=... nie moga zdublowac wpisu [10/100] w oknie."""
    import gui_pro as gp
    import ui_assets as ua

    monkeypatch.setattr(br, "HERE", tmp_path)
    ctrl = gp.ReaderController()
    for i in range(1, 12):
        ctrl.log(f"[{i}/100] plik_{i}.pdf")
    log_files = list((tmp_path / "logs").glob("book_reader_*.log"))
    assert len(log_files) == 1
    assert log_files[0].read_text(encoding="utf-8").count("[10/100]") == 1

    # Symulacja dwoch rownoleglych odpowiedzi z tym samym reqSince=9 (opozniony serwer >700 ms)
    rendered = []
    last_idx = 9
    for req_since in (9, 9):
        batch = ctrl.logs[req_since:]
        log_next = len(ctrl.logs)
        if batch and log_next > last_idx:
            skip = max(0, last_idx - req_since)
            rendered.extend(batch[skip:])
            last_idx = log_next
    assert rendered == ["[10/100] plik_10.pdf", "[11/100] plik_11.pdf"]
    assert "if (state.polling) return;" in ua.HTML_UI_TEMPLATE
    assert "state.lastLogIdx - reqSince" in ua.HTML_UI_TEMPLATE


def test_halftone_cleaning_removes_dotted_raster_and_preserves_outside():
    """v2.0.3 (Zadanie 2): usuwa kropkowany raster CCITT w naglowku, nie zmieniajac ani jednego piksela poza strefa rastra."""
    d = pymupdf.open()
    p = d.new_page(width=500, height=320)
    tw = pymupdf.TextWriter(p.rect)
    tw.append((40, 65), "Planowane wydatki w roku 2026", font=FONT, fontsize=13)
    tw.append((40, 210), "4210 Zakup materiałów   595 454,31   0,00   200 000,00", font=FONT, fontsize=11)
    tw.write_text(p)
    pix = p.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w].copy()

    # Nakladamy gesty kropkowany raster 2x2 co 6 px na pas naglowka (y = 110..360 px w 300 dpi)
    before_lower = img[450:, :].copy()
    for y in range(110, 360, 6):
        for x in range(80, pix.w - 80, 6):
            img[y : y + 2, x : x + 2] = 0

    cleaned, zone, has_raster = br.clean_halftone_300(img)
    assert has_raster is True and zone[180:300, 120:600].mean() > 0.8
    assert not zone[500:, :].any()
    assert np.array_equal(cleaned[450:, :], before_lower)  # poza strefa rastra 0 zmienionych pikseli

    # Strona bez rastra musi zostac pominieta (has_raster == False)
    plain_img = np.full((600, 800), 255, dtype=np.uint8)
    plain_img[200:220, 100:500] = 0
    c_plain, _, has_plain = br.clean_halftone_300(plain_img)
    assert has_plain is False and np.array_equal(c_plain, plain_img)

    # Pelny odczyt strony z rastrem przez read_document (przy domyslnym enhance='off')
    px_doc = pymupdf.Pixmap(pymupdf.csGRAY, img.shape[1], img.shape[0], img.tobytes(), False)
    pdf_doc = pymupdf.open()
    pg = pdf_doc.new_page(width=500, height=320)
    pg.insert_image(pg.rect, pixmap=px_doc)
    pages = br.read_document(pdf_doc.tobytes(), cache=None)
    txt = br.plain_text(pages, only_sure_numbers=True)
    assert "Planowane wydatki" in txt and "595 454,31" in txt and "200 000,00" in txt


def test_split_thousands_agreement_and_column_safe_masking():
    """v2.0.3 (Zadanie 2): '176' + '001,00' zgadza sie ze sklejonym '176001,00', a niepewne '0,00' obok nie kasuje sasiedniej kolumny."""
    r1 = [[10, 10, 30, 20, "176"], [33, 10, 72, 20, "001,00"]]
    r2 = [[10, 10, 72, 20, "176001,00"]]
    merged = br.merge_readings(r1, r2)
    assert all(w[5] == 1 for w in merged)

    # Zmiana znaku minusa lub cyfry groszy nadal musi oznaczyc brak zgodnosci!
    bad_sign = br.merge_readings([[-2, 10, 30, 20, "-176"], [33, 10, 72, 20, "001,00"]], r2)
    assert any(w[5] == 0 for w in bad_sign)
    bad_cents = br.merge_readings(r1, [[10, 10, 72, 20, "176001,80"]])
    assert any(w[5] == 0 for w in bad_cents)

    # Sasiednie waskie kolumny: niepewne '0,00' w kol. 7 nie moze zamaskowac pewnego '200 000,00' w kol. 8
    words = [
        [100, 10, 130, 20, "0,00", 0],
        [140, 10, 165, 20, "200", 1],
        [168, 10, 205, 20, "000,00", 1],
    ]
    # v2.0.4: rozdziela je narysowana linia siatki. Bez linii nie wiadomo, gdzie konczy sie kwota, wiec zakryte jest wszystko
    grid = {"cols": [90.0, 135.0, 210.0], "rows": [5.0, 25.0]}
    assert [w[4] for w in br.mask_numbers(words, grid=grid)] == ["[?]", "200", "000,00"]
    assert [w[4] for w in br.mask_numbers(words)] == ["[?]", "[?]", "[?]"]


def test_politico_second_read_protects_quality_filters_scope_and_eta(tmp_path, monkeypatch):
    """v2.0.3 (Zadanie 3): prog 10 pkt chroni lepszy stary tekst, filtr 'weak' pomija >=90%, BEZ_TEKSTU idzie pierwsze, powtorka <75%."""
    db = sqlite3.connect(tmp_path / "radar_sejm.db")
    db.executescript(
        "CREATE TABLE gov_units(id INTEGER,name,level);"
        "CREATE TABLE gov_documents(id INTEGER,unit_id,kind,event_date,modified_at);"
        "CREATE TABLE gov_files(id INTEGER,document_id,local_name,name,pages,status,note,text);"
        "INSERT INTO gov_units VALUES(1,'Ćmielów','GMINA');"
        "INSERT INTO gov_documents VALUES(1,1,'BUDZET','2026','2026');"
    )
    files_dir = tmp_path / "pdfs_cache" / "gmina" / "1"
    files_dir.mkdir(parents=True)
    raw_pdf = scan(prose)
    for idx, (fname, st, note, txt) in enumerate(
        [
            ("strong94.pdf", "TEKST", "Odczytane ze skanu, pewnych słów 94%", "BARDZO DOBRY TEKST 94"),
            ("drop_old88.pdf", "TEKST", "Odczytane ze skanu, pewnych słów 88%", "LEPSZY STARY TEKST 88"),
            ("improve_old60.pdf", "TEKST", "Odczytane ze skanu, pewnych słów 60%", "SLABY STARY TEKST 60"),
            ("fresh_notext.pdf", "BEZ_TEKSTU", "Skan bez warstwy tekstowej", None),
            ("retry_tab55.pdf", "TEKST", f"{pb.READER_MARK}, pewnych słów 55%", "TABELA Z KROPKAMI 55"),
        ],
        start=1,
    ):
        (files_dir / fname).write_bytes(raw_pdf)
        db.execute("INSERT INTO gov_files VALUES(?,1,?,?,1,?,?,?)", (idx, fname, fname, st, note, txt))
    db.commit()

    # Sprawdzenie statusu (kompatybilnosc z kolumna gov_units.level w prawdziwej bazie Politico)
    st_info = pb.politico_status(tmp_path)
    assert st_info["pending_scans"] == 4 and st_info["pending_weak"] == 3 and st_info["pending_no_text"] == 1
    assert st_info["weak_tables_retry"] == 1

    order_seen: list[str] = []

    def fake_read_doc(fpath, **_kw):
        name = fpath.name
        order_seen.append(name)
        # Symulacja wyniku 75% pewnych slow (30 pewnych na 40 slow):
        # - dla drop_old88 (88% -> 75%, spadek o 13 pkt > 10) musi zachowac stary tekst!
        # - dla improve_old60 (60% -> 75%) i fresh_notext musi zapisac nowy tekst!
        w = [[10, 10 + i * 12, 60, 20 + i * 12, f"slowo{i}", 1 if i < 30 else 0] for i in range(40)]
        return [as_page(w)]

    monkeypatch.setattr(br, "read_document", fake_read_doc)
    etas: list[str] = []
    stats_weak = pb.read_politico_scans(custom_path=tmp_path, scope="weak", limit=10, eta_cb=etas.append)

    # 1) BEZ_TEKSTU czytany zawsze na samym poczatku; strong94 (>=90%) pominiety w domyslnym trybie 'weak'
    assert order_seen == ["fresh_notext.pdf", "improve_old60.pdf", "drop_old88.pdf"]
    assert stats_weak["read"] == 2 and stats_weak["kept_old"] == 1 and etas

    # 2) Wpis z 88% (nowy 75%, roznica 13 > 10) zachowal wczesniejszy tekst i dopisek 'zachowano wcześniejszy tekst'
    st_88, note_88, txt_88 = db.execute("SELECT status, note, text FROM gov_files WHERE local_name='drop_old88.pdf'").fetchone()
    assert st_88 == "TEKST" and txt_88 == "LEPSZY STARY TEKST 88"
    assert note_88.startswith(pb.READER_MARK) and "zachowano wcześniejszy tekst" in note_88

    # 3) Wpis >=90% nadal nietkniety przy scope='weak', ale czytany przy scope='all'
    assert db.execute("SELECT text FROM gov_files WHERE local_name='strong94.pdf'").fetchone()[0] == "BARDZO DOBRY TEKST 94"
    stats_all = pb.read_politico_scans(custom_path=tmp_path, scope="all", limit=10)
    assert stats_all["kept_old"] == 1  # 94% -> 75% (spadek o 19 pkt) -> rowniez chroniony!

    # 4) Przycisk 'Przeczytaj jeszcze raz słabe tabele' dla wpisow '(odczyt 2)' ponizej 75%
    order_seen.clear()
    stats_retry = pb.read_politico_scans(custom_path=tmp_path, scope="retry_weak_tables", limit=10)
    assert order_seen == ["retry_tab55.pdf"] and stats_retry["read"] == 1
    assert pb.politico_status(tmp_path)["weak_tables_retry"] == 0
    assert pb.READER_MARK == "Odczytane ze skanu (odczyt 2)"
    assert pb.UNREADABLE == "Skan nieczytelny (odczyt 2): plan, mapa albo pismo ręczne"


def test_map_and_plan_keeps_only_sure_title_lines():
    """v2.0.3 (Zadanie 4): mapa z rozproszonymi literami i dzialkami zachowuje wylacznie pewne wiersze tytulu/legendy."""
    title_tokens = ["Załącznik", "do", "Uchwały", "Nr", "XL/234/2026", "Rady", "Miejskiej", "w", "Ćmielowie"]
    words = []
    x = 80.0
    for tok in title_tokens:
        words.append([x, 42.0, x + len(tok) * 6.0, 54.0, tok, 1])
        x += len(tok) * 6.0 + 5.0

    # Rozrzucone po calej mapie przypadkowe litery, numery dzialek i niepewne odczyty z kresek
    garbage = [
        (110, 140, "518", 0), (310, 155, "A", 0), (520, 162, "OBRREE", 0), (680, 175, "x", 0),
        (95, 220, "2744", 1), (260, 235, "Oak", 0), (440, 248, "R", 0), (610, 260, "ZPN", 0),
        (130, 310, "p", 0), (290, 325, "494/10", 0), (480, 332, "k", 0), (700, 345, "m", 0),
        (150, 410, "z", 1), (340, 422, "Q", 0), (530, 438, "SSRY", 0), (690, 450, "c", 0),
        (180, 505, "7", 0), (390, 515, "BRO", 0), (560, 528, "t", 0), (720, 540, "j", 0),
        (100, 570, "e", 0), (250, 580, "KAJ", 0), (430, 590, "l", 0), (640, 600, "w", 0),
    ]
    for gx, gy, gt, gs in garbage:
        words.append([float(gx), float(gy), float(gx + len(gt) * 6), float(gy + 10), gt, gs])

    assert br.is_map_or_plan(words) is True
    kept = br.filter_map_words(words)
    kept_txt = " ".join(w[4] for w in kept)
    assert kept_txt == "Załącznik do Uchwały Nr XL/234/2026 Rady Miejskiej w Ćmielowie"
    assert "OBRREE" not in kept_txt and "ZPN" not in kept_txt

    # Zwykla tabela budzetowa z wieloma kwotami nie moze zostac uznana za mape nawet przy niskim udziale pewnych slow
    tab_words = budget_words([("600 Transport", "15 000,00"), ("4210 Materiały", "5 000,00"), ("4300 Usługi", "10 000,00"), ("Razem", "30 000,00")])
    for w in tab_words[::2]:
        w[5] = 0
    assert br.is_map_or_plan(tab_words) is False


def test_politico_office_reader_redacts_skips_majatek_and_warns_once_without_libreoffice(tmp_path, monkeypatch):
    """v2.0.3 (Zadanie 5): czyta pliki Office z Politico bez OCR, anonimizuje dane, pomija MAJATEK i bez konwertera pokazuje 1 komunikat."""
    import office_reader as ofr

    db = sqlite3.connect(tmp_path / "radar_sejm.db")
    db.executescript(
        "CREATE TABLE gov_units(id INTEGER,name,level);"
        "CREATE TABLE gov_documents(id INTEGER,unit_id,kind,event_date,modified_at);"
        "CREATE TABLE gov_files(id INTEGER,document_id,local_name,name,pages,status,note,text);"
        "INSERT INTO gov_units VALUES(1,'Ćmielów','GMINA');"
        "INSERT INTO gov_documents VALUES(1,1,'ZAMOWIENIA','2026','2026');"
        "INSERT INTO gov_documents VALUES(2,1,'MAJATEK','2026','2026');"
    )
    fdir = tmp_path / "pdfs_cache" / "gmina" / "1"
    fdir.mkdir(parents=True)

    # 1) Plik RTF pod rozszerzeniem .doc ze statusem ZAPISANY oraz numerem PESEL do anonimizacji
    (fdir / "umowa.doc").write_bytes(b"{\\rtf1\\ansi\\uc1 Wz\\u243?r umowy z wykonawc\\u261?, PESEL 85010112345, kwota 45 000,00 z\\u322?.}")
    db.execute("INSERT INTO gov_files VALUES(1,1,'umowa.doc','umowa.doc',NULL,'ZAPISANY','Plik biurowy',NULL)")

    # 2) Oswiadczenie majatkowe MAJATEK (.doc) — musi zostac pominiete!
    (fdir / "majatek.doc").write_bytes(b"{\\rtf1\\ansi Tajne oswiadczenie majatkowe}")
    db.execute("INSERT INTO gov_files VALUES(2,2,'majatek.doc','majatek.doc',NULL,'ZAPISANY','Oświadczenie majątkowe',NULL)")

    # 3 i 4) Dwa stare binarne pliki OLE2 (.doc i .xls) ze statusem BEZ_TEKSTU
    ole_header = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 128
    (fdir / "stary1.doc").write_bytes(ole_header)
    (fdir / "stary2.xls").write_bytes(ole_header)
    db.execute("INSERT INTO gov_files VALUES(3,1,'stary1.doc','stary1.doc',NULL,'BEZ_TEKSTU','Brak tekstu',NULL)")
    db.execute("INSERT INTO gov_files VALUES(4,1,'stary2.xls','stary2.xls',NULL,'BEZ_TEKSTU','Brak tekstu',NULL)")
    db.commit()

    assert pb.politico_status(tmp_path)["pending_office"] == 3  # bez MAJATEK

    # Symulacja braku LibreOffice i braku MS Word/Excel COM
    monkeypatch.setattr(ofr, "find_soffice", lambda: None)
    monkeypatch.setattr(ofr, "_convert_via_ms_com", lambda *_a, **_k: None)

    logs: list[str] = []
    stats = pb.read_politico_office(custom_path=tmp_path, log_cb=logs.append)
    assert stats["read"] == 1 and stats["skipped_no_converter"] == 2

    # Dokladnie JEDEN jasny komunikat o braku LibreOffice/Worda (a nie dwa dla dwoch plikow OLE2!)
    warn_msgs = [m for m in logs if "LibreOffice" in m]
    assert len(warn_msgs) == 1

    # Plik RTF->.doc odczytany: status='TEKST', note='Odczytane z pliku Office' (nie zaczyna sie od 'Odczytane ze skanu'), PESEL zanonimizowany
    st1, note1, txt1 = db.execute("SELECT status, note, text FROM gov_files WHERE id=1").fetchone()
    assert st1 == "TEKST" and note1 == "Odczytane z pliku Office" and not note1.startswith(pb.SCAN_NOTE)
    assert "45 000,00 zł" in txt1 and "85010112345" not in txt1

    # MAJATEK oraz oba binarne pliki OLE2 bez konwertera — nietkniete w bazie!
    assert db.execute("SELECT status, text FROM gov_files WHERE id=2").fetchone() == ("ZAPISANY", None)
    assert db.execute("SELECT status, note, text FROM gov_files WHERE id=3").fetchone() == ("BEZ_TEKSTU", "Brak tekstu", None)
    assert db.execute("SELECT status, note, text FROM gov_files WHERE id=4").fetchone() == ("BEZ_TEKSTU", "Brak tekstu", None)


def test_table_columns_from_drawn_grid_lines():
    """v2.0.3 (Zadanie 6): rozdziela kolumny tabeli wedlug narysowanej siatki linii nawet przy malym odstepie kwot."""

    def narrow_grid_table(p):
        tw = pymupdf.TextWriter(p.rect)
        # 5 waskich kolumn, w ktorych kwoty leza zaledwie ~5 pt od kreski sasiedniej kolumny (< 1.6 * h),
        # wiec metoda odstepowa skleiłaby je w jedna komorke, a siatka linii rozdziela na 5 osobnych komorek.
        col_edges = [50, 75, 225, 295, 365, 435]
        rows_data = [
            ("Lp.", "Nazwa zadania", "Nakłady", "Wydatki", "Kredyty"),
            ("1", "Przebudowa drogi", "595 454,31", "395 454,31", "200 000,00"),
            ("2", "Modernizacja sieci", "120 000,00", "120 000,00", "0,00"),
            ("3", "Oświetlenie uliczne", "85 500,00", "45 500,00", "40 000,00"),
        ]
        for r_i, row_vals in enumerate(rows_data):
            y0 = 110 + r_i * 20
            for c_i, val in enumerate(row_vals):
                x0, x1 = col_edges[c_i], col_edges[c_i + 1]
                # Wyrownanie liczb do prawej krawedzi komorki (blisko pionowej linii!)
                w_len = FONT.text_length(val, 8.5)
                tx = (x1 - w_len - 2.5) if c_i >= 2 and r_i >= 1 else (x0 + 3.0)
                tw.append((tx, y0 + 13), val, font=FONT, fontsize=8.5)
                p.draw_rect((x0, y0, x1, y0 + 20), width=0.8)
        tw.write_text(p)

    pages = br.read_document(scan(narrow_grid_table), cache=None)
    assert "table_grid" in pages[0]
    tb = pages[0]["tables"][0]
    assert tb["cols"] == 5
    row1 = next(r for r in tb["rows"] if r[0]["text"].strip() == "1")
    assert row1[2]["text"] == "595 454,31"
    assert row1[3]["text"] == "395 454,31"
    assert row1[4]["text"] == "200 000,00"

    # W tabelach bez narysowanej siatki nadal dziala dotychczasowy podzial po odstepach
    unruled_words = [
        [60.0, 100.0, 85.0, 110.0, "4210", 1],
        [130.0, 100.0, 220.0, 110.0, "Materiały", 1],
        [320.0, 100.0, 375.0, 110.0, "15 000,00", 1],
        [60.0, 118.0, 85.0, 128.0, "4300", 1],
        [130.0, 118.0, 205.0, 128.0, "Usługi", 1],
        [320.0, 118.0, 375.0, 128.0, "25 000,00", 1],
        [60.0, 136.0, 95.0, 146.0, "Razem", 1],
        [320.0, 136.0, 375.0, 146.0, "40 000,00", 1],
    ]
    unruled_tb = br.extract_page_tables(unruled_words, grid=None)[0]
    assert unruled_tb["cols"] == 3 and unruled_tb["sums_ok"] is True








# ============================================================ v2.0.4: bledne kwoty nie moga wygladac na pewne
@pytest.mark.parametrize("tokens", [
    [("49", 0), ("73,63", 1)], [("1", 0), ("2500,00", 1)], [("49", 0), (".730,63", 1)], [("0", 0), ("344,86", 1)],
    [("49", 1), ("73O", 0), ("630,00", 1)], [("49", 1), ("730", 1), (",63", 0)], [("407", 0), ("344,86", 1)],
])
def test_no_piece_of_unsure_amount_stays_visible(tokens):
    words, x = [], 50
    for t, ok in tokens:
        words.append([x, 100, x + 5 * len(t), 110, t, ok])
        x += 5 * len(t) + 3
    text = br.plain_text([as_page(words)], marks=False, only_sure_numbers=True)
    assert not re.search(r"\d", text), text


def dotted_scan(size=8.5, pitch=11):
    """Kwoty na kropkowanym tle, 1 bit, 200 dpi, gestosc kropek jak w zalacznikach budzetowych."""
    d = pymupdf.open()
    p = d.new_page()
    tw = pymupdf.TextWriter(p.rect)
    amounts = []
    for i in range(24):
        row = [f"{(i * 37 + k * 211) % 900 + 100} {(i * 53 + k * 97) % 900 + 100},{(i * 7 + k * 31) % 90 + 10}" for k in range(3)]
        amounts += row
        for x, t in zip((60, 95, 230, 330, 430), ("4210", "Zakup usług", *row), strict=True):
            tw.append((x, 90 + i * 2 * size), t, font=FONT, fontsize=size)
    tw.write_text(p)
    pix = p.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    dark = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w] < 140
    yy, xx = np.indices(dark.shape)
    h = pitch // 2
    dots = ((xx % pitch < 2) & (yy % pitch < 2)) | (((xx + h) % pitch < 2) & ((yy + h) % pitch < 2))
    dots[:190] = False
    img = np.where(dark | dots, 0, 255).astype(np.uint8)
    out = pymupdf.open()
    q = out.new_page()
    q.insert_image(q.rect, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, img.shape[1], img.shape[0], img.tobytes(), False))
    return out.tobytes(), amounts


def test_amounts_on_dotted_background_are_never_sure():
    raw, amounts = dotted_scan()
    pages = br.read_document(raw, cache=None)
    seen = [m for m in re.findall(r"\d{3} \d{3},\d{2}", br.plain_text(pages, only_sure_numbers=True))]
    assert set(seen) <= set(amounts), set(seen) - set(amounts)
    assert sum(w[5] for w in pages[0]["words"] if "," in w[4] and re.search(r"\d", w[4])) <= 3


def test_percent_column_is_not_summed():
    w = budget_words([("Dochody bieżące", "95,20"), ("Dochody majątkowe", "88,10"), ("Dotacje", "91,00"), ("Subwencje", "99,90"), ("Ogółem", "93,40")])
    assert br.extract_page_tables(w, mark_words=True)[0]["sum_checks"] == [] and all(x[5] for x in w)


def test_kept_politico_text_hides_unconfirmed_amounts(tmp_path, monkeypatch):
    old = "Uchwała Nr XII/69/2024 z 5.03.2024. Dział 600, rozdział 60016. Zakup 49 780,63 zł, usługi 5 000,00 zł, razem 54 780,63."
    db = politico_db(tmp_path, "TEKST", "Odczytane ze skanu, pewnych słów 88%", old)
    words = budget_words([("Zakup energii i materiałów do budynku", "49 730,63"), ("Usługi remontowe oraz transportowe gminy", "5 000,00"),
                          ("Pozostałe wydatki rzeczowe i bieżące urzędu", "1,00"), ("Koszty utrzymania dróg i chodników", "2,00")])
    for w in words[:7]:
        w[5] = 0  # 26 slow, wynik ponizej 78%
    monkeypatch.setattr(br, "read_document", lambda *_a, **_k: [as_page(words)])
    assert pb.read_politico_scans(custom_path=tmp_path)["kept_old"] == 1
    text, note = db.execute("SELECT text, note FROM gov_files").fetchone()
    assert "49 780,63" not in text and "54 780,63" not in text and "5 000,00 zł" in text and pb.KEEP_EARLIER_TAG in note
    assert "XII/69/2024 z 5.03.2024. Dział 600, rozdział 60016" in text


def test_masking_old_text_without_new_reading_hides_every_amount():
    assert pb.mask_unconfirmed_amounts("Kwota 1 250,00 zł i -300,50 oraz 1250000, tel. 600 § 4210") == "Kwota [?] zł i [?] oraz [?], tel. 600 § 4210"


# ============================================================ v2.1.0: drugi silnik i rozpoznawanie rodzaju strony
def fake_engine(monkeypatch, answers):
    """Drugi silnik, ktory odpowiada po kolei podanymi tekstami. Przy powtorce spornych liczb nie widzi nic nowego."""
    left = [list(answers)]
    monkeypatch.setattr(br.ds, "read_crops", lambda crops: left.pop() if left else [("", 0.0)] * len(crops))


def opinion(monkeypatch, tokens, answers, variants=None, strict=False):
    words, x = [], 50
    for t, ok in tokens:
        words.append([x, 100, x + 8 * len(t), 114, t, ok])
        x += 8 * len(t) + 6
    fake_engine(monkeypatch, answers)
    v = variants or {}
    br.second_opinion(words, v, np.full((400, 900), 255, np.uint8), 1.0, strict=strict)
    return [(w[4], w[5]) for w in words], v


def test_second_engine_decides_what_is_sure(monkeypatch):
    got, var = opinion(monkeypatch, [("344,86", 1), ("Kowalska", 1), ("gminy", 1), ("drogi", 1), ("budżet", 0)],
                       [("341,86", 0.99), ("Kowalska", 0.99), ("gmny", 0.5), ("drogl", 0.99), ("budżet", 0.9)])
    assert got == [("344,86", 0), ("Kowalska", 1), ("gminy", 1), ("drogi", 0), ("budżet", 1)]
    assert "341,86" in var["0"]  # do wyboru w oknie korekty


def test_second_engine_picks_confirmed_variant_but_never_its_own_guess(monkeypatch):
    got, _ = opinion(monkeypatch, [("11000", 0), ("5000", 0)], [("14000", 0.99), ("6000", 0.99)], {"0": ["11000", "14000"], "1": ["5000", "8000"]})
    assert got == [("14000", 1), ("5000", 0)]


def test_lost_comma_or_minus_is_not_agreement(monkeypatch):
    got, _ = opinion(monkeypatch, [("323,50", 1), ("-100,00", 1)], [("32350", 0.99), ("100,00", 0.99)])
    assert [s for _, s in got] == [0, 0]


def test_weak_page_trusts_only_both_engines(monkeypatch):
    assert opinion(monkeypatch, [("gminy", 1)], [("gmny", 0.5)], strict=True)[0] == [("gminy", 0)]


def test_glued_thousands_are_split_but_codes_are_not():
    row = lambda *t: [[a, 10, b, 20, s, 1] for a, b, s in t]
    text = lambda ws: [w[4] for w in br.split_glued_thousands(ws)]
    assert text(row((10, 30, "1318"), (33, 60, "565,19"))) == ["1", "318", "565,19"]
    assert text(row((10, 34, "-1021"), (37, 64, "318,25"))) == ["-1", "021", "318,25"]
    assert text(row((10, 30, "4300"), (60, 90, "565,19"))) == ["4300", "565,19"]
    assert [w[4] for w in br.split_glued_thousands(row((10, 30, "4300"), (33, 60, "565,19")), [31.5])] == ["4300", "565,19"]


def test_program_works_without_second_engine(monkeypatch):
    monkeypatch.setattr(br.ds, "available", lambda: False)
    p = br.read_document(scan(prose), cache=None)[0]
    assert p["engines"] == 1 and "39 323,50" in br.plain_text([p])


@pytest.mark.skipif(not br.ds.available(), reason="drugi silnik nie jest zainstalowany")
def test_second_engine_reads_polish_page():
    p = br.read_document(scan(prose), cache=None)[0]
    q = br.quality([p])
    assert p["engines"] == 2 and q["one_engine_pct"] is not None and "39 323,50" in br.plain_text([p], only_sure_numbers=True)


def with_text(raw, text, mode=0, size=9):
    d = pymupdf.open("pdf", raw)
    tw = pymupdf.TextWriter(d[0].rect)
    for i, t in enumerate(text):
        tw.append((60, 700 + 12 * i), t, font=FONT, fontsize=size)
    tw.write_text(d[0], render_mode=mode)
    return d


def test_scan_kinds():
    raw = scan(prose)
    assert br.scan_kind(pymupdf.open("pdf", raw)[0]) == "skan"
    stamp = ["Dokument podpisany elektronicznie przez Jan Testowy, data 2026-01-02, strona 1"]
    assert br.scan_kind(with_text(raw, stamp)[0]) == "mieszana"
    assert br.scan_kind(with_text(raw, [t * 2 for t in TEXT] * 2, mode=3)[0]) == "obca"
    assert br.scan_kind(with_text(raw, ["\ue001\ue002\ue003\ue004 " * 12])[0]) in ("uszkodzona", "mieszana")
    d = pymupdf.open()
    prose(d.new_page())
    assert br.scan_kind(d[0]) == ""


def test_signed_scan_is_read_and_real_text_is_kept():
    stamp = "Dokument podpisany elektronicznie przez Jan Testowy, data 2026-01-02, strona 1"
    p = br.read_document(with_text(scan(prose), [stamp]).tobytes(), cache=None)[0]
    text = br.plain_text([p])
    assert p["ocr"] and "39 323,50" in text and text.count("elektronicznie") == 1
    assert next(w for w in p["words"] if w[4] == "elektronicznie")[5] == 1


def test_politico_compares_like_with_like(tmp_path, monkeypatch):
    """Surowsza ocena dwoch silnikow nie moze sprawic, ze gorszy stary odczyt wygra z nowym."""
    db = politico_db(tmp_path, "TEKST", "Odczytane ze skanu, pewnych słów 80%", "STARY TEKST")
    words = budget_words([("Zakup energii i materiałów do budynku szkoły", "49 730,63")] * 4)
    for w in words[:14]:
        w[5] = 0
    page = {**as_page(words), "one_engine": [len(words) - 2, len(words)]}
    monkeypatch.setattr(br, "read_document", lambda *_a, **_k: [page])
    assert pb.read_politico_scans(custom_path=tmp_path)["read"] == 1
    assert "STARY" not in db.execute("SELECT text FROM gov_files").fetchone()[0]


def test_odd_number_formats_are_not_sure():
    w = [[0, 0, 9, 9, t, 1] for t in ("871.96", "20344.68", "15203251", "871,96", "12.05", "2026", "85010112345", "1.10")]
    br.distrust_odd_numbers(w)
    assert [x[5] for x in w] == [0, 0, 0, 1, 1, 1, 1, 1]


def test_zero_with_lost_comma_is_repaired_but_other_numbers_are_not(monkeypatch):
    got, var = opinion(monkeypatch, [("000", 1), ("123456", 1), ("000", 1)], [("0.00", 0.9), ("1234,56", 0.99), ("008", 0.9)])
    assert got == [("0,00", 1), ("123456", 0), ("000", 0)] and "1234,56" in var["1"]


def test_space_in_thousands_and_table_rule_are_not_a_dispute(monkeypatch):
    got, _ = opinion(monkeypatch, [("12345", 1), ("999,99", 1), ("12,50", 1)], [("12 345", 0.9), ("999,99|", 0.9), ("1250", 0.9)])
    assert [s for _, s in got] == [1, 1, 0]


def test_disputed_number_gets_a_second_crop(monkeypatch):
    replies = [[("999,9", 0.9), ("gminy", 0.9)], [("999,99", 0.9)]]
    monkeypatch.setattr(br.ds, "read_crops", lambda crops: replies.pop(0))
    words = [[50, 100, 98, 114, "999,99", 1], [110, 100, 150, 114, "gminy", 1]]
    br.second_opinion(words, {}, np.full((400, 900), 255, np.uint8), 1.0)
    assert [w[5] for w in words] == [1, 1] and not replies


def test_lonely_triple_zero_is_not_sure():
    w = [[10, 0, 20, 12, "49", 1], [23, 0, 40, 12, "000", 1], [90, 0, 107, 12, "000", 1]]
    br.distrust_odd_numbers(w)
    assert [x[5] for x in w] == [1, 1, 0]


# ============================================================ TESTY v2.2.0: EDYTOWALNE FORMATY, ILUSTRACJE SKANÓW I MOST TŁUMACZA
def test_docx_and_html_editable_export_roundtrip(tmp_path):
    """v2.2: Konwersja skanu do edytowalnego Worda (.docx) i HTML5 (.html) z pełnym odczytem zwrotnym."""
    import translator_bridge as tb

    pages = [
        {
            "ocr": True,
            "words": [
                [60, 80, 240, 104, "Rozdział I", 1],
                [60, 130, 140, 144, "Pierwsze", 1],
                [146, 130, 220, 144, "zdanie", 1],
                [226, 130, 320, 144, "przeznaczone", 1],
                [326, 130, 355, 144, "do", 1],
                [361, 130, 460, 144, "tłumaczenia.", 1],
            ],
            "size": (595.0, 842.0),
            "matrix": [1, 0, 0, 1, 0, 0],
            "angle": 0,
            "tables": [
                {
                    "bbox": [60.0, 200.0, 500.0, 260.0],
                    "cols": 2,
                    "rows": [
                        [{"text": "Pozycja", "sure": 1, "bbox": [60, 200, 200, 220]}, {"text": "Kwota", "sure": 1, "bbox": [300, 200, 450, 220]}],
                        [{"text": "Energia", "sure": 1, "bbox": [60, 225, 200, 245]}, {"text": "1 250,00", "sure": 1, "bbox": [300, 225, 450, 245]}],
                    ],
                    "sum_checks": [],
                    "sums_ok": None,
                }
            ],
        },
        {
            "ocr": True,
            "words": [
                [60, 80, 250, 104, "Rozdział II", 1],
                [60, 130, 150, 144, "Kolejny", 1],
                [156, 130, 230, 144, "akapit", 1],
                [236, 130, 310, 144, "książki.", 1],
            ],
            "size": (595.0, 842.0),
            "matrix": [1, 0, 0, 1, 0, 0],
            "angle": 0,
        },
        {
            "ocr": True,
            "words": [
                [60, 100, 140, 114, "Pozycja", 1],
                [340, 100, 410, 114, "Kwota", 1],
                [60, 125, 140, 139, "Energia", 1],
                [340, 125, 420, 139, "1 250,00", 1],
                [60, 150, 150, 164, "Materiały", 1],
                [340, 150, 420, 164, "3 400,00", 1],
            ],
            "size": (595.0, 842.0),
            "matrix": [1, 0, 0, 1, 0, 0],
            "angle": 0,
        },
    ]
    src = tmp_path / "ksiazka.pdf"
    src.write_bytes(scan(prose))
    written = br.export_pages(src, pages, out_dir=tmp_path, lang="deu", formats="tlumaczenie", book_mode=True)
    assert set(written.keys()) == {"przeszukiwalny", "docx", "epub", "html", "md", "tekst"}

    docx_path = tmp_path / "ksiazka.docx"
    html_path = tmp_path / "ksiazka.html"
    assert docx_path.is_file() and html_path.is_file()

    with zipfile.ZipFile(docx_path, "r") as zf:
        for xml_member in ("[Content_Types].xml", "word/document.xml", "word/styles.xml", "docProps/core.xml"):
            assert be.validate_xml_bytes(zf.read(xml_member))
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        styles_xml = zf.read("word/styles.xml").decode("utf-8")
        # Ciągłe zdanie w jednym przebiegu <w:t> (kluczowe dla DeepL / Word Translate / CAT)
        assert "Pierwsze zdanie przeznaczone do tłumaczenia." in doc_xml
        assert 'w:val="Heading1"' in doc_xml
        assert 'w:val="de-DE"' in styles_xml

    # Odczyt zwrotny przez natywny parser office_reader
    parsed_back = br.office_text(docx_path)
    assert "Rozdział I" in parsed_back
    assert "Pierwsze zdanie przeznaczone do tłumaczenia." in parsed_back
    assert "1 250,00" in parsed_back

    html_txt = html_path.read_text(encoding="utf-8")
    assert 'lang="de"' in html_txt and "Inhaltsverzeichnis" in html_txt and "<nav class=\"book-toc\">" in html_txt
    assert tb.pick_best_files_for_translation(written) == [str((tmp_path / "ksiazka.epub").resolve())]


def test_epub_and_docx_strip_ocr_xml_control_chars():
    """v2.2 (z AC PRO v2.1.1): Niewidoczne znaki sterujące z OCR nie mogą uszkodzić XML w EPUB 3 ani DOCX."""
    dirty_pages = [
        {
            "ocr": True,
            "words": [
                [60, 90, 220, 112, "Rozdział\x00 I\x07", 1],
                [60, 140, 320, 154, "Tekst\x0bze\x1fznakami\ufffesterującymi.", 0],
            ],
            "size": (595.0, 842.0),
            "matrix": [1, 0, 0, 1, 0, 0],
            "angle": 0,
        }
    ]
    ep_raw = br.epub_bytes(dirty_pages, "Tytuł\x01Książki", book_mode=True, highlight_unsure=True)
    with zipfile.ZipFile(io.BytesIO(ep_raw), "r") as zf:
        for name in zf.namelist():
            if name.endswith((".xml", ".xhtml", ".opf", ".ncx")):
                assert be.validate_xml_bytes(zf.read(name))

    dx_raw = br.docx_bytes(dirty_pages, "Tytuł\x02Książki", book_mode=False, highlight_unsure=True)
    with zipfile.ZipFile(io.BytesIO(dx_raw), "r") as zf:
        for name in zf.namelist():
            if name.endswith(".xml") or name.endswith(".rels"):
                assert be.validate_xml_bytes(zf.read(name))


def test_fullpage_scan_extracts_embedded_illustration_into_epub_docx_and_md(tmp_path):
    """v2.2: Na pełnostronicowym skanie PDF rycina/schemat między akapitami jest wykrywana i osadzana w DOCX, EPUB 3 i MD."""
    def prose_with_diagram(p: pymupdf.Page) -> None:
        tw = pymupdf.TextWriter(p.rect)
        tw.append((70, 95), "Rozdział I", font=FONT, fontsize=15)
        tw.append((70, 130), "Poniższy schemat przedstawia budowę układu pomiarowego w książce.", font=FONT, fontsize=11)
        # Rysujemy wyraźny schemat graficzny w środku strony (y = 190..390, x = 120..460)
        p.draw_rect((120, 190, 460, 390), color=(0.1, 0.1, 0.1), fill=(0.82, 0.82, 0.82), width=2.5)
        p.draw_circle((220, 290), 52, color=(0.05, 0.05, 0.05), fill=(0.35, 0.35, 0.35), width=2.5)
        p.draw_rect((320, 235, 430, 345), color=(0.05, 0.05, 0.05), fill=(0.25, 0.25, 0.25), width=2.5)
        p.draw_line((272, 290), (320, 290), color=(0, 0, 0), width=3.0)
        tw.append((70, 460), "Po schemacie następuje dalszy ciąg tekstu rozdziału przeznaczonego do edycji.", font=FONT, fontsize=11)
        tw.write_text(p)

    # Pełnostronicowy skan: w PDF jest wyłącznie JEDEN obraz pokrywający 100% strony
    raw_scan = scan(prose_with_diagram)
    with pymupdf.open("pdf", raw_scan) as check_doc:
        assert len(check_doc[0].get_images()) == 1

    src = tmp_path / "ilustrowany_skan.pdf"
    src.write_bytes(raw_scan)
    res = br.convert(src, out_dir=tmp_path, formats="docx,epub,html,md", book_mode=True)
    assert set(res["files"].keys()) == {"docx", "epub", "html", "md"}

    with zipfile.ZipFile(tmp_path / "ilustrowany_skan.epub", "r") as zf:
        ep_imgs = [n for n in zf.namelist() if n.startswith("OEBPS/images/fig_")]
        assert len(ep_imgs) == 1

    with zipfile.ZipFile(tmp_path / "ilustrowany_skan.docx", "r") as zf:
        dx_imgs = [n for n in zf.namelist() if n.startswith("word/media/fig_")]
        assert len(dx_imgs) == 1
        assert "wp:inline" in zf.read("word/document.xml").decode("utf-8")

    media_files = list((tmp_path / "ilustrowany_skan_media").glob("fig_*.png"))
    assert len(media_files) == 1

    # Zwykła strona czystego tekstu skanu NIE może generować fałszywych wycinków ilustracji
    plain_pages = br.read_document(scan(prose), cache=None, book_mode=True)
    assert be.extract_page_figures(scan(prose), plain_pages) == {}


def test_multilingual_dehyphenation_and_chapter_headings():
    """v2.2: Łączenie wyrazów podzielonych dywizem i rozpoznawanie rozdziałów działa dla języków obcych."""
    joined = br._dehyphen([
        ["Überset-", 1], ["zung", 1],
        ["littéra-", 1], ["ture", 1],
        ["konwer\u00ad", 1], ["sja", 0],
        ["NATO-", 1], ["wskie", 1],
    ])
    assert joined == [
        ["Übersetzung", 1],
        ["littérature", 1],
        ["konwersja", 0],
        ["NATO-", 1],
        ["wskie", 1],
    ]

    for heading in ("Kapitel 1", "Chapitre II", "Capítulo 3", "Розділ 1", "Глава 2", "IV. Einführung"):
        para = {"words": [[t, 1] for t in heading.split()], "sizes": [1.0]}
        assert be._classify_heading(para, heading) == 1


def test_polish_spellchecker_suggestions_and_translator_bridge(tmp_path, monkeypatch):
    """v2.2: Słownik PL (z AIOCR v2.12) podpowiada polskie znaki tylko dla słów (nigdy liczb), a VLM chroni port 9379."""
    import translator_bridge as tb

    aff = tmp_path / "pl_PL.aff"
    dic = tmp_path / "pl_PL.dic"
    aff.write_text("SET UTF-8\nSFX A Y 1\nSFX A 0 ów .\n", encoding="utf-8")
    dic.write_text("3\nĆmielów\nświętokrzyskie\nbudżet/A\n", encoding="utf-8")

    spell = tb.PolishSpellchecker(str(tmp_path / "pl_PL"))
    assert spell.available
    assert "Ćmielów" in spell.suggest("Cmielow")
    assert "świętokrzyskie" in spell.suggest("swietokrzyskie")
    assert "budżetów" in spell.suggest("budzetow")
    assert spell.suggest("49730,63") == []

    monkeypatch.setenv("AQUARIUS_AIOCR_API_URL", "http://127.0.0.1:9379/v1")
    monkeypatch.setenv("AQUARIUS_AIOCR_EXTRA_URLS", "http://127.0.0.1:1234/v1")
    endpoints = tb.discover_vlm_endpoints("http://127.0.0.1:9379/v1")
    assert all(":9379" not in u for u in endpoints)
    assert "http://127.0.0.1:1234/v1" in endpoints


def test_cli_do_tlumaczenia_flag(tmp_path):
    """v2.2: Flaga --do-tlumaczenia tworzy czysty zestaw plików edytowalnych (DOCX, EPUB 3, PDF, HTML, MD, TXT)."""
    src = tmp_path / "skan_en.pdf"
    src.write_bytes(scan(prose))
    out_dir = tmp_path / "out"
    rc = br.main([str(src), "--do-tlumaczenia", "--wynik", str(out_dir)])
    assert rc == 0
    for expected in (
        "skan_en.docx",
        "skan_en.epub",
        "skan_en_przeszukiwalny.pdf",
        "skan_en.html",
        "skan_en.md",
        "skan_en.txt",
    ):
        assert (out_dir / expected).is_file(), expected
    txt = (out_dir / "skan_en.txt").read_text(encoding="utf-8-sig")
    assert "--- STRONA" not in txt and "39 323,50" in txt


def test_four_ui_languages_and_hud_tooltips_in_lang_dir(tmp_path, monkeypatch):
    """4 wersje językowe (en, pl, ru, zh) w katalogu lang/ oraz komplet opisów w dymkach HUD."""
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    import gui_pro as gp
    import ui_assets as ua

    lang_dir = ua.resolve_lang_dir()
    assert lang_dir.name == "lang" and lang_dir.is_dir()
    assert set(ua.SUPPORTED_UI_LANGS) == {"en", "pl", "ru", "zh"}

    packs = ua.load_all_lang_packs()
    assert set(packs.keys()) == {"en", "pl", "ru", "zh"}

    ref = packs["pl"]
    for code in ("en", "pl", "ru", "zh"):
        fp = lang_dir / f"{code}.json"
        assert fp.is_file(), f"Brak pliku {fp}"
        p = packs[code]
        assert p["meta"]["code"] == code
        for section in ("meta", "ui", "tips", "ocr_langs", "dialogs", "log"):
            assert section in p and isinstance(p[section], dict) and p[section]
            assert set(p[section].keys()) == set(ref[section].keys()), f"Rozbieżność kluczy {section} w {code}.json"
            for k, val in p[section].items():
                assert isinstance(val, str) and val.strip(), f"Pusty klucz {section}.{k} w {code}.json"

    # Wszystkie atrybuty data-i18n* oraz wywołania t(...) / tTip(...) w szablonie HTML muszą istnieć we wszystkich 4 językach
    html = ua.HTML_UI_TEMPLATE
    assert 'title="' not in html  # wszystkie opisy przechodzą przez zlokalizowane szklane dymki data-i18n-tip
    ui_keys_in_html = set(re.findall(r'data-i18n(?:-html|-ph)?="([^"]+)"', html))
    ui_keys_in_js = set(re.findall(r'\bt\("([^"]+)"', html))
    plural_keys_in_js = {
        k
        for tup in re.findall(r'tPlural\([^,]+,\s*"([^"]+)",\s*"([^"]+)",\s*"([^"]+)"\)', html)
        for k in tup
    }
    tip_keys_in_html = set(re.findall(r'data-i18n-tip="([^"]+)"', html))
    tip_keys_in_js = set(re.findall(r'\btTip\("([^"]+)"', html))

    assert len(tip_keys_in_html) >= 55  # bogate opisy w dymkach dla kontrolek całego interfejsu
    for code, p in packs.items():
        missing_ui = (ui_keys_in_html | ui_keys_in_js | plural_keys_in_js) - set(p["ui"].keys())
        missing_tips = (tip_keys_in_html | tip_keys_in_js) - set(p["tips"].keys())
        assert not missing_ui, f"Brak kluczy UI w {code}: {missing_ui}"
        assert not missing_tips, f"Brak opisów dymków w {code}: {missing_tips}"

    # Przełączanie i trwały zapis wybranego języka w kontrolerze oraz przez HTTP API (/api/init, /api/ui_lang, /lang/<code>.json)
    monkeypatch.setattr(br, "HERE", tmp_path)
    monkeypatch.setattr(br, "CACHE", tmp_path / "_cache")
    ctrl = gp.ReaderController()
    assert ctrl.ui_lang == "pl"

    srv = ThreadingHTTPServer(("127.0.0.1", 0), gp._make_handler(ctrl))
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/init", timeout=3) as resp:
            init_data = json.loads(resp.read().decode("utf-8"))
        assert set(init_data["ui_packs"].keys()) == {"en", "pl", "ru", "zh"}

        for target_lang, expected_ready in (("en", "Ready · 0%"), ("ru", "Готов · 0%"), ("zh", "就绪 · 0%"), ("pl", "Gotowy · 0%")):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/ui_lang",
                data=json.dumps({"lang": target_lang}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                r_lang = json.loads(resp.read().decode("utf-8"))
            assert r_lang["ok"] is True and r_lang["ui_lang"] == target_lang
            assert ctrl.stage == expected_ready

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/lang/{target_lang}.json", timeout=3) as resp:
                raw_pack = json.loads(resp.read().decode("utf-8"))
            assert raw_pack["meta"]["code"] == target_lang and len(raw_pack["tips"]) == len(ref["tips"])
    finally:
        srv.shutdown()
        srv.server_close()

    # Sprawdzenie odtworzenia zapisanego języka w nowej sesji
    ctrl.set_ui_lang("zh")
    ctrl2 = gp.ReaderController()
    assert ctrl2.ui_lang == "zh" and ctrl2.ui_lang_saved is True
    komunikaty.set_language("pl")


def test_windows_installer_silent_install_and_uninstall(tmp_path):
    """Sprawdza pełny cykl instalacji i deinstalacji pakietu AC_AIOCR_Book_Reader_Setup_v2.2.1.exe w izolowanym folderze."""
    import subprocess
    import sys

    if sys.platform != "win32":
        pytest.skip("Test instalatora Windows dotyczy wyłącznie platformy win32")

    setup_exe = br.HERE / "installer" / f"AC_AIOCR_Book_Reader_Setup_v{br.VERSION}.exe"
    if not setup_exe.is_file():  # przy nowej wersji testy ruszaja, zanim instalator powstanie
        pytest.skip(f"Instalator {setup_exe.name} nie jest jeszcze zbudowany")

    target_dir = tmp_path / "InstalledApp"
    rc_inst = subprocess.run(
        [
            str(setup_exe),
            "/S",
            f"/DIR={target_dir}",
            "/LANG=ru",
            "/NO-SHORTCUTS",
            "/NO-REGISTRY",
            "/NO-LAUNCH",
        ],
        check=False,
        timeout=90,
    ).returncode
    assert rc_inst == 0

    assert (target_dir / "AC_AIOCR_Book_Reader.exe").is_file()
    assert (target_dir / "Uninstall.exe").is_file()
    for code in ("en", "pl", "ru", "zh"):
        assert (target_dir / "lang" / f"{code}.json").is_file()
    for tess in ("pol.traineddata", "eng.traineddata"):
        assert (target_dir / "tessdata" / tess).is_file()
    saved_lang = json.loads((target_dir / "_cache" / "ui_lang.json").read_text(encoding="utf-8"))
    assert saved_lang == {"lang": "ru"}

    # Plik użytkownika w folderze Wyniki musi przetrwać deinstalację
    user_doc = target_dir / "Wyniki" / "moja_ksiazka.docx"
    user_doc.write_bytes(b"USER_DATA")

    rc_uninst = subprocess.run(
        [str(target_dir / "Uninstall.exe"), "/S", "/NO-REGISTRY"],
        check=False,
        timeout=45,
    ).returncode
    assert rc_uninst == 0
    assert not (target_dir / "AC_AIOCR_Book_Reader.exe").exists()
    assert not (target_dir / "lang").exists()
    assert not (target_dir / "tessdata").exists()
    assert user_doc.is_file() and user_doc.read_bytes() == b"USER_DATA"


def test_log_messages_follow_the_window_language(tmp_path, monkeypatch):
    """Każdy komunikat kom("...") ma tłumaczenie z tymi samymi polami, a dziennik jest w języku okna."""
    import ast

    import gui_pro as gp
    from ui_assets import load_all_lang_packs

    packs = load_all_lang_packs()
    used = set()
    for name in ("book_reader", "drugi_silnik", "gui_pro", "office_reader", "politico_bridge", "translator_bridge"):
        tree = ast.parse(Path(br.__file__).with_name(f"{name}.py").read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "kom":
                used.add(n.args[0].value)
                assert {k.arg for k in n.keywords} == set(re.findall(r"{(\w+)}", n.args[0].value)), n.args[0].value
    for code, p in packs.items():
        assert set(p["log"]) == used, code
        for k, v in p["log"].items():
            assert sorted(re.findall(r"{\w+}", k)) == sorted(re.findall(r"{\w+}", v)), (code, k)

    monkeypatch.setattr(br, "HERE", tmp_path)
    monkeypatch.setattr(br, "CACHE", tmp_path / "_cache")
    ctrl = gp.ReaderController()
    src = tmp_path / "skan.pdf"
    src.write_bytes(b"to nie jest PDF")
    try:
        for code, start, err in (("en", "Processing started", "ERROR"), ("ru", "Начата обработка", "ОШИБКА"), ("zh", "开始处理", "错误"), ("pl", "Start przetwarzania", "BŁĄD")):
            ctrl.set_ui_lang(code)
            ctrl.logs.clear()
            ctrl._worker_batch([{"path": str(src), "name": src.name}], {"workers": 1})
            text = "\n".join(ctrl.logs)
            assert start in text and err in text
            if code != "pl":
                assert not re.search(r"[ąćęłńśźż]", text.replace(str(tmp_path), "")), text
    finally:
        komunikaty.set_language("pl")
