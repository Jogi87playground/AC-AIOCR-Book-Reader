# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
Miernik jakosci odczytu AC AIOCR Book Reader.

  python zmierz.py            mierzy strony z test/wzorzec, ktorych plik .txt jest juz poprawiony
  python zmierz.py --szkice   tworzy brakujace pliki .txt z obecnego odczytu (istniejacych nie rusza)

A  slowa oznaczone jako pewne, ale bledne (cel: jak najblizej zera)
B  kwoty oznaczone jako pewne, ale bledne (cel: 0)
C  procent slow wzorca odczytanych poprawnie (pewnych i niepewnych)
D  czas na strone, bez pamieci stron

Porownywanie: wielkosc liter i znaki na brzegach slowa nie maja znaczenia, polskie litery maja. W liczbach
licza sie takze minus, przecinek i kropka. Poprawne slowo w innej kolejnosci nie jest bledem, ale jest zliczane
jako przestawione, bo w tabeli moze oznaczac kwote w zlym wierszu.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
import time
import unicodedata
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import pymupdf

import book_reader as br

HERE = Path(__file__).resolve().parent
PAGES = HERE / "test" / "wzorzec"
RESULTS = HERE / "test" / "wyniki"
HEADER = """### SZKIC - miernik pomija ten plik, dopóki jest w nim ta linia
### Porównaj z oryginałem KAŻDE słowo i każdą cyfrę, także te, które wyglądają dobrze. Potem usuń wszystkie linie z ###.
### Układ zostaw jak jest: cztery spacje oddzielają kolumny, jedna spacja jest wewnątrz kwoty (49 730,63).
### Gdzie jest pismo ręczne, podpis, nieczytelna pieczątka: skasuj śmieci i wpisz [pismo ręczne], [pieczątka] albo [nieczytelne].
"""
MARK = "\0"  # miejsce oznaczone we wzorcu jako nie do przeczytania
MARK_WORDS = 15  # tyle slow odczytu moze najwyzej przypadac na jedno takie miejsce
_MARKER = re.compile(r"\[(?:pismo ręczne|pieczątka|nieczytelne|\?)\]", re.I)
_AMOUNT = re.compile(r"(?<![\w.,/-])[-–−+]?(?:\d{1,3}(?:[ .]\d{3})+(?:,\d{1,2})?|\d+,\d{2})(?![\w/]|[.,]\d| \d{3}(?!\d))")

Token = tuple[str, bool]


def key(text: str) -> str:
    """Postac slowa do porownania. Pusta oznacza sam znak przestankowy."""
    t = re.sub(r"[–—−]", "-", unicodedata.normalize("NFC", text))
    if re.search(r"\d", t):
        t = re.sub(r"[^\w%§]+$", "", re.sub(r"^[^\w§+-]+", "", t))
        return t.casefold()
    return re.sub(r"^\W+|\W+$", "", t).casefold()


def amount_key(text: str) -> str:
    return re.sub(r"[ .+]", "", re.sub(r"[–−]", "-", text))


def amounts_in(text: str) -> list[tuple[str, int, int]]:
    return [(amount_key(m.group()), m.start(), m.end()) for m in _AMOUNT.finditer(text)]


def page_rows(page: dict[str, Any]) -> list[list[list[Token]]]:
    """Wiersze, w nich kolumny, w nich slowa. Ta sama kolejnosc co w plain_text."""
    words = page["words"]
    lines = br.page_lines(words)
    if br.is_table(lines):
        return [[[(w[4], bool(w[5])) for w in seg] for seg in br._segments(ln)] for ln in lines]
    return [[[(t, bool(ok)) for t, ok in br._dehyphen(p["words"])]] for p in br.paragraphs(words)]


def read_result(page: dict[str, Any]) -> tuple[list[Token], list[Token]]:
    """Slowa i kwoty z odczytu, kazde z informacja, czy program uznal je za pewne."""
    tokens: list[Token] = []
    amounts: list[Token] = []
    for row in page_rows(page):
        text, spans = "", []
        for seg in row:
            text += "    " if text else ""
            for n, (t, ok) in enumerate(seg):
                text += " " if n else ""
                spans.append((len(text), len(text) + len(t), ok))
                text += t
                tokens.append((t, ok))
        amounts += [(k, all(ok for a, b, ok in spans if a < end and b > start)) for k, start, end in amounts_in(text)]
    return _join(tokens), amounts


def _join(tokens: list[Token]) -> list[Token]:
    return [(k, bool(ok)) for t, ok in br._dehyphen([[t, ok] for t, ok in tokens]) if (k := MARK if t == MARK else key(t))]


def truth(text: str) -> tuple[list[str], list[str]]:
    lines = [_MARKER.sub(f" {MARK} ", x) for x in text.splitlines()]
    words = [k for k, _ in _join([(t, True) for x in lines for t in x.split()])]
    return words, [k for x in lines for k, _, _ in amounts_in(x)]


def is_draft(text: str) -> bool:
    return any(re.match(r"\W*SZKIC\b", x) for x in text.splitlines())


def compare(good: list[str], got: list[Token]) -> dict[str, Any]:
    """Najpierw dopasowanie po kolei, potem reszta bez wzgledu na kolejnosc."""
    keys = [k for k, _ in got]
    left_good: Counter[str] = Counter()
    left_got: list[tuple[Token, int]] = []  # slowo i numer bloku
    room: dict[int, int] = {}
    hits = 0
    for n, (op, a, b, c, d) in enumerate(SequenceMatcher(None, good, keys, autojunk=False).get_opcodes()):
        if op == "equal":
            hits += b - a
            continue
        left_good.update(k for k in good[a:b] if k != MARK)
        room[n] = MARK_WORDS * good[a:b].count(MARK)
        left_got += [(got[i], n) for i in range(c, d)]
    moved, skipped, wrong = 0, 0, []
    for (k, sure), n in left_got:
        if left_good[k] > 0:
            left_good[k] -= 1
            moved += 1
        elif room[n] > 0:
            room[n] -= 1
            skipped += 1
        elif sure:
            wrong.append(k)
    return {"all": sum(k != MARK for k in good), "ok": hits + moved, "moved": moved, "skipped": skipped, "wrong_sure": wrong, "missing": sorted(left_good.elements())}


def measure(text: str, page: dict[str, Any]) -> dict[str, Any]:
    good, good_amounts = truth(text)
    got, got_amounts = read_result(page)
    w, m = compare(good, got), compare(good_amounts, got_amounts)
    return {
        "A": len(w["wrong_sure"]), "B": len(m["wrong_sure"]), "slowa": w["all"], "slowa_ok": w["ok"], "kwoty": m["all"], "kwoty_ok": m["ok"],
        "slowa_przestawione": w["moved"], "kwoty_przestawione": m["moved"], "pominiete_przy_znacznikach": w["skipped"],
        "bledne_pewne_slowa": w["wrong_sure"], "bledne_pewne_kwoty": m["wrong_sure"], "nieodczytane_slowa": w["missing"], "nieodczytane_kwoty": m["missing"],
    }


def total(pages: dict[str, dict[str, Any]]) -> dict[str, Any]:
    names = ("A", "B", "slowa", "slowa_ok", "kwoty", "kwoty_ok", "slowa_przestawione", "kwoty_przestawione", "pominiete_przy_znacznikach")
    out: dict[str, Any] = {k: sum(p[k] for p in pages.values()) for k in names}
    out["C"] = round(100 * out["slowa_ok"] / out["slowa"], 2) if out["slowa"] else 0.0
    out["D"] = round(sum(p["D"] for p in pages.values()) / len(pages), 2) if pages else 0.0
    return out


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def previous() -> dict[str, Any] | None:
    found = []
    for f in RESULTS.glob("pomiar_*.json"):
        try:
            found.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            print(f"Pomijam uszkodzony plik {f.name}")
    return max(found, key=lambda r: r["kiedy"], default=None)


def show_change(old: dict[str, Any], new: dict[str, Any]) -> None:
    """Porownanie tylko na stronach, ktorych wzorzec sie nie zmienil. Inaczej poprawka wzorca udawalaby postep."""
    same = [n for n, p in new["strony"].items() if old["strony"].get(n, {}).get("wzorzec") == p["wzorzec"]]
    print(f"\nPorównanie z wersją {old['wersja']} z {old['kiedy']}, wspólnych stron: {len(same)}")
    if not same:
        return
    a, b = (total({n: r["strony"][n] for n in same}) for r in (old, new))
    for k, name in (("A", "A słowa pewne, błędne"), ("B", "B kwoty pewne, błędne"), ("C", "C % słów poprawnych"), ("D", "D sekund na stronę")):
        print(f"  {name:<24}{a[k]:>9} -> {b[k]:>9}   ({b[k] - a[k]:+.2f})")
    for n in same:
        p, q = old["strony"][n], new["strony"][n]
        if q["A"] > p["A"] or q["B"] > p["B"]:
            print(f"  GORZEJ: {n}: A {p['A']} -> {q['A']}, B {p['B']} -> {q['B']}")
    if old["komputer"] != new["komputer"]:
        print("  Uwaga: pomiary z różnych komputerów, czasu D nie porównuj.")
    if old["wersja"] == new["wersja"] and old["kod"] != new["kod"]:
        print("  Uwaga: book_reader.py się zmienił, a VERSION nie. Podnieś VERSION.")


def drafts() -> int:
    made = 0
    for pdf in sorted(PAGES.glob("*.pdf")):
        txt = pdf.with_suffix(".txt")
        if txt.exists():
            continue
        pages = br.read_document(pdf, cache=None)
        br._write_atomic(txt, (HEADER + br.plain_text(pages, marks=False) + "\n").encode("utf-8-sig"))
        made += 1
        print(f"szkic: {txt.name}", flush=True)
    print(f"Nowych szkiców: {made}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Miernik jakości odczytu")
    ap.add_argument("--szkice", action="store_true", help="utwórz brakujące pliki .txt do ręcznego poprawienia")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if a.szkice:
        return drafts()
    pages: dict[str, dict[str, Any]] = {}
    waiting = 0
    print(f"{'strona':<58}{'A':>5}{'B':>5}{'C %':>8}{'D s':>8}")
    for pdf in sorted(PAGES.glob("*.pdf")):
        txt = pdf.with_suffix(".txt")
        text = txt.read_text(encoding="utf-8-sig") if txt.exists() else ""
        if not text.strip() or is_draft(text):
            waiting += 1
            continue
        with pymupdf.open(pdf) as doc:
            start = time.perf_counter()
            page = br.read_page(doc[0])
            took = time.perf_counter() - start
        r = {**measure(text, page), "D": round(took, 2), "wzorzec": digest(text.encode())}
        r["C"] = round(100 * r["slowa_ok"] / r["slowa"], 2) if r["slowa"] else 0.0
        pages[pdf.stem] = r
        print(f"{pdf.stem[:56]:<58}{r['A']:>5}{r['B']:>5}{r['C']:>8}{r['D']:>8}", flush=True)
    if waiting:
        print(f"Pominięte, bo to jeszcze SZKIC albo brak wzorca: {waiting}")
    if not pages:
        print("Nie ma żadnego poprawionego wzorca, więc nie ma czego mierzyć. Nic nie zapisuję.")
        return 1
    t = total(pages)
    print(f"{'RAZEM':<58}{t['A']:>5}{t['B']:>5}{t['C']:>8}{t['D']:>8}")
    print(f"Słów {t['slowa']}, kwot {t['kwoty']} (odczytanych {t['kwoty_ok']}). Przestawione: słowa {t['slowa_przestawione']}, kwoty {t['kwoty_przestawione']}. "
          f"Pominięte przy znacznikach: {t['pominiete_przy_znacznikach']}.")
    for n, p in pages.items():
        for k in p["bledne_pewne_kwoty"]:
            print(f"  BŁĘDNA PEWNA KWOTA: {k}   ({n})")
    result = {"wersja": br.VERSION, "kiedy": datetime.now().isoformat(timespec="seconds"), "komputer": f"{platform.node()} {platform.system()}",
              "kod": digest(Path(br.__file__).read_bytes()), "razem": t, "strony": pages}
    old = previous()
    br._write_atomic(RESULTS / f"pomiar_{br.VERSION}.json", json.dumps(result, ensure_ascii=False, indent=1).encode())
    if old:
        show_change(old, result)
    else:
        print("\nTo pierwszy pomiar, nie ma z czym porównać.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
