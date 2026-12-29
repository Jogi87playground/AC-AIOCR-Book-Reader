# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""Testy miernika. Miernik, ktory przeoczy zla kwote, jest gorszy niz jego brak."""

import json

import zmierz as z


def page(*lines):
    """Kazdy wiersz to lista kolumn, kolumna to lista (slowo, pewne)."""
    words = []
    for y, cols in enumerate(lines):
        for c, col in enumerate(cols):
            x = 40 + c * 200
            for t, ok in col:
                words.append([x, 40 + y * 20, x + 5 * len(t), 50 + y * 20, t, ok])
                x += 5 * len(t) + 3
    return {"ocr": True, "words": words, "size": (600, 800), "matrix": [1, 0, 0, 1, 0, 0], "angle": 0}


def cell(text, ok=1):
    return [(t, ok) for t in text.split()]


TRUTH = "4210    Zakup materiałów    -1 000,00\n4270    Zakup usług    49 730,63\n4300    Pozostałe    5 000,00"


def rows(second="49 730,63", ok=1, first="-1 000,00"):
    return page([cell("4210"), cell("Zakup materiałów"), cell(first)], [cell("4270"), cell("Zakup usług"), cell(second, ok)], [cell("4300"), cell("Pozostałe"), cell("5 000,00")])


def test_perfect_reading():
    r = z.measure(TRUTH, rows())
    assert (r["A"], r["B"], r["slowa"], r["slowa_ok"], r["kwoty"], r["kwoty_ok"]) == (0, 0, 14, 14, 3, 3)


def test_wrong_digit_sure_and_unsure():
    r = z.measure(TRUTH, rows("49 780,63"))
    assert r["A"] == 1 and r["B"] == 1 and r["bledne_pewne_kwoty"] == ["49780,63"] and r["kwoty_ok"] == 2
    r = z.measure(TRUTH, rows("49 780,63", ok=0))
    assert r["A"] == 0 and r["B"] == 0 and r["kwoty_ok"] == 2


def test_lost_minus_and_comma_are_errors():
    assert z.measure(TRUTH, rows(first="1 000,00"))["B"] == 1
    assert z.measure(TRUTH, rows("49 73063"))["A"] == 1


def test_cut_amount_is_an_error():
    assert z.measure(TRUTH, rows("730,63"))["B"] == 1


def test_swapped_amounts_are_reported():
    r = z.measure(TRUTH, rows("5 000,00"))
    assert r["B"] == 1  # drugie 5 000,00 nie ma pokrycia we wzorcu
    p = page([cell("4210"), cell("Zakup materiałów"), cell("49 730,63")], [cell("4270"), cell("Zakup usług"), cell("-1 000,00")], [cell("4300"), cell("Pozostałe"), cell("5 000,00")])
    r = z.measure(TRUTH, p)
    assert r["B"] == 0 and r["kwoty_przestawione"] == 1


def test_letters_punctuation_and_name():
    ok = page([cell("Radna Łucja Żak, przyjęła")])
    bad = page([cell("Radna Łucja Zak, przyjęła")])
    assert z.measure("radna „Łucja” Żak przyjęła.", ok)["A"] == 0
    assert z.measure("Radna Łucja Żak, przyjęła", bad)["bledne_pewne_slowa"] == ["zak"]


def test_marker_forgives_words_but_not_amounts():
    r = z.measure("Podpis [pismo ręczne] koniec", page([cell("Podpis Mvl 12,50 koniec")]))
    assert r["A"] == 0 and r["pominiete_przy_znacznikach"] == 2 and r["B"] == 1 and r["slowa"] == 2


def test_draft_is_skipped_only_when_marked():
    assert z.is_draft(z.HEADER + "treść") and z.is_draft("tekst\nSZKIC\ntekst")
    assert not z.is_draft("Załącznik: szkic działki\nMapa i SZKIC sytuacyjny")


def test_run_saves_and_compares(tmp_path, monkeypatch, capsys):
    from test_book_reader import prose, scan

    pages, results = tmp_path / "wzorzec", tmp_path / "wyniki"
    pages.mkdir()
    monkeypatch.setattr(z, "PAGES", pages)
    monkeypatch.setattr(z, "RESULTS", results)
    (pages / "s1.pdf").write_bytes(scan(prose))
    assert z.main(["--szkice"]) == 0 and z.main([]) == 1 and not results.exists()
    txt = pages / "s1.txt"
    body = "\n".join(x for x in txt.read_text(encoding="utf-8-sig").splitlines() if not x.startswith("###"))
    txt.write_text(body, encoding="utf-8")
    assert z.main(["--szkice"]) == 0 and txt.read_text(encoding="utf-8") == body
    assert z.main([]) == 0
    saved = json.loads((results / f"pomiar_{z.br.VERSION}.json").read_text(encoding="utf-8"))
    assert saved["razem"]["A"] == 0 and saved["razem"]["C"] == 100 and saved["razem"]["kwoty_ok"] == 3
    assert z.main([]) == 0 and "wspólnych stron: 1" in capsys.readouterr().out
