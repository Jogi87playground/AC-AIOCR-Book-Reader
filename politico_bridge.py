# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
AC AIOCR Book Reader v2.0 — Most dwukierunkowej integracji z Aquarius Codex Politico.

Wykrywa instalacje zrodlowa lub wersje Portable programu Aquarius Codex Politico:
  - odczytuje statystyki samorzadow i oczekujacych skanow z radar_sejm.db (w trybie bezpiecznym dla WAL),
  - pozwala czytac oczekujace skany samorzadowe bezposrednio z poziomu Book Readera (z zachowaniem zasad Politico:
    pomijanie oswiadczen majatkowych MAJATEK, maskowanie niepewnych liczb [?], anonimizacja danych osobowych),
  - pozwala uruchomic AquariusCodexPolitico.exe / Start_Politico.bat jednym kliknieciem.
"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Any

import book_reader as br
import drugi_silnik as ds
from komunikaty import kom

POLITICO_FOLDER_NAMES = (
    "Aquarius Codex Politico",
    "AquariusCodexPolitico_Portable",
    "AquariusCodexPolitico_Portable_Personal",
    "Politico",
)
READABLE_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff")
OFFICE_EXTS = (".doc", ".docx", ".rtf", ".xls", ".xlsx")
OFFICE_NOTE = "Odczytane z pliku Office"
MIN_WORDS = 15
MIN_SURE = 20
MAX_PAGES = 200
MAX_TEXT_CHARS = 250_000
SCAN_NOTE = "Odczytane ze skanu"
READER_MARK = f"{SCAN_NOTE} (odczyt 2)"
UNREADABLE = "Skan nieczytelny (odczyt 2): plan, mapa albo pismo ręczne"
KEEP_EARLIER_TAG = "zachowano wcześniejszy tekst"
RETRY_CLEAN_TAG = "po czyszczeniu tła"
WEAK_SURE_LIMIT = 90
WEAK_TABLE_RETRY_LIMIT = 75
MAX_QUALITY_DROP = 10
_PRIORITY = ("GLOSOWANIA", "PROTOKOLY", "UCHWALY", "BUDZET", "ZARZADZENIA", "ZAMOWIENIA", "INTERPELACJE")


def _note_pct(note: str | None) -> int | None:
    m = re.search(r"(\d+)%", note or "")
    return int(m.group(1)) if m else None


def format_eta(seconds: float) -> str:
    """Formatuje przewidywany czas kolejki po polsku (np. '42 s', '14 min 20 s', '1 godz. 18 min')."""
    sec = max(0, int(round(seconds)))
    if sec <= 0:
        return kom("{s} s", s=0)
    if sec < 60:
        return kom("{s} s", s=sec)
    if sec < 3600:
        return kom("{m} min {s} s", m=sec // 60, s=f"{sec % 60:02d}")
    h = sec // 3600
    m = (sec % 3600) // 60
    return kom("{h} godz. {m} min", h=h, m=f"{m:02d}")


def _parse_simple_env(env_path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not env_path.is_file():
        return out
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def _is_politico_dir(p: Path) -> bool:
    if not p.is_dir():
        return False
    return (
        (p / "radar_sejm.db").is_file()
        or (p / "AquariusCodexPolitico.exe").is_file()
        or (p / "src" / "aquarius_politico" / "scans.py").is_file()
    )


def find_politico_dir(custom_path: str | Path | None = None) -> Path | None:
    """Szuka folderu Aquarius Codex Politico (zrodlowego lub Portable) obok Book Readera."""
    candidates: list[Path] = []
    if custom_path:
        candidates.append(Path(custom_path))
    if env_dir := os.environ.get("POLITICO_DIR"):
        candidates.append(Path(env_dir))

    roots = [br.HERE, br.HERE.parent, br.HERE.parent.parent, Path(__file__).resolve().parent.parent]
    for r in roots:
        if _is_politico_dir(r) and r.resolve() != br.HERE.resolve():
            candidates.append(r)
        for name in POLITICO_FOLDER_NAMES:
            candidates.append(r / name)
            candidates.append(r / "portable" / name)

    seen: set[Path] = set()
    for c in candidates:
        try:
            rc = c.resolve()
        except OSError:
            continue
        if rc in seen or rc == br.HERE.resolve():
            continue
        seen.add(rc)
        if _is_politico_dir(rc):
            return rc
    return None


def _resolve_politico_paths(p_dir: Path) -> tuple[Path, Path, Path | None]:
    env = _parse_simple_env(p_dir / ".env")
    db_rel = env.get("DB_PATH", "radar_sejm.db")
    pdf_rel = env.get("PDF_CACHE_DIR", "pdfs_cache")
    db_path = Path(db_rel) if Path(db_rel).is_absolute() else (p_dir / db_rel)
    pdf_dir = Path(pdf_rel) if Path(pdf_rel).is_absolute() else (p_dir / pdf_rel)

    exe_path: Path | None = None
    for candidate in (
        p_dir / "AquariusCodexPolitico.exe",
        p_dir / "dist" / "AquariusCodexPolitico.exe",
        p_dir / "Start_Politico.bat",
        p_dir / "start_dashboard.bat",
    ):
        if candidate.is_file():
            exe_path = candidate
            break
    return db_path, pdf_dir, exe_path


def redact_personal_fallback(text: str) -> str:
    """Bezpieczna anonimizacja PESEL, telefonow i prywatnych e-maili (gdy Politico dziala jako sam plik .exe)."""
    t = re.sub(r"\b\d{11}\b", "[PESEL]", text)
    t = re.sub(r"(?i)\b[a-z0-9._%+-]+@(?!.*\.gov\.pl\b)[a-z0-9.-]+\.[a-z]{2,}\b", "[EMAIL]", t)
    t = re.sub(r"(?<!\d)(?:\+48[\s-]?)?(?:\d{3}[\s-]\d{3}[\s-]\d{3}|\d{2}[\s-]\d{3}[\s-]\d{2}[\s-]\d{2})(?!\d)", "[TEL]", t)
    return t


def _load_politico_redactor(p_dir: Path) -> Callable[[str], str]:
    src_dir = p_dir / "src"
    if (src_dir / "aquarius_politico" / "gov_scan.py").is_file():
        try:
            if str(src_dir) not in sys.path:
                sys.path.insert(0, str(src_dir))
            from aquarius_politico import gov_scan  # type: ignore[import-not-found]

            return gov_scan.redact_personal
        except Exception:
            pass
    return redact_personal_fallback


def politico_status(custom_path: str | Path | None = None) -> dict[str, Any]:
    """Zwraca stan polaczenia z Aquarius Codex Politico i liczniki skanow samorzadowych."""
    p_dir = find_politico_dir(custom_path)
    if p_dir is None:
        return {
            "found": False,
            "dir": None,
            "exe_path": None,
            "db_path": None,
            "db_exists": False,
            "units_count": 0,
            "docs_count": 0,
            "scans_read": 0,
            "pending_scans": 0,
            "pending_weak": 0,
            "pending_no_text": 0,
            "weak_tables_retry": 0,
            "pending_office": 0,
            "units": [],
        }

    db_path, pdf_dir, exe_path = _resolve_politico_paths(p_dir)
    info: dict[str, Any] = {
        "found": True,
        "dir": str(p_dir),
        "exe_path": str(exe_path) if exe_path else None,
        "db_path": str(db_path),
        "pdf_cache_dir": str(pdf_dir),
        "db_exists": db_path.is_file(),
        "db_size_mb": round(db_path.stat().st_size / (1024 * 1024), 1) if db_path.is_file() else 0.0,
        "units_count": 0,
        "docs_count": 0,
        "scans_read": 0,
        "pending_scans": 0,
        "pending_weak": 0,
        "pending_no_text": 0,
        "weak_tables_retry": 0,
        "pending_office": 0,
        "units": [],
    }
    if not db_path.is_file():
        return info

    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "gov_units" in tables:
                info["units_count"] = int(conn.execute("SELECT COUNT(*) FROM gov_units").fetchone()[0])
            if "gov_documents" in tables:
                info["docs_count"] = int(conn.execute("SELECT COUNT(*) FROM gov_documents").fetchone()[0])
            if {"gov_files", "gov_documents", "gov_units"} <= tables:
                info["scans_read"] = int(
                    conn.execute("SELECT COUNT(*) FROM gov_files WHERE status = 'TEKST' AND note LIKE ?", (f"{SCAN_NOTE}%",)).fetchone()[0]
                )
                u_cols = {r[1] for r in conn.execute("PRAGMA table_info(gov_units)")}
                u_kind_col = "u.level" if "level" in u_cols else ("u.kind" if "kind" in u_cols else "''")
                rows = conn.execute(
                    f"""
                    SELECT u.id, u.name, {u_kind_col} AS unit_kind,
                           SUM(CASE WHEN f.status = 'TEKST' AND f.note LIKE ? THEN 1 ELSE 0 END) AS read_cnt
                    FROM gov_units u
                    LEFT JOIN gov_documents d ON d.unit_id = u.id
                    LEFT JOIN gov_files f ON f.document_id = d.id
                    GROUP BY u.id, u.name, unit_kind
                    ORDER BY u.id
                    """,
                    (f"{SCAN_NOTE}%",),
                ).fetchall()

                pend_rows = conn.execute(
                    """
                    SELECT d.unit_id, f.local_name, f.note, f.status
                    FROM gov_files f
                    JOIN gov_documents d ON d.id = f.document_id
                    WHERE d.kind != 'MAJATEK'
                      AND f.local_name IS NOT NULL
                      AND (f.status = 'BEZ_TEKSTU' OR (f.status = 'TEKST' AND f.note LIKE ?))
                    """,
                    (f"{SCAN_NOTE}%",),
                ).fetchall()
                by_unit_all: dict[int, int] = {}
                by_unit_weak: dict[int, int] = {}
                by_unit_retry: dict[int, int] = {}
                total_no_text = 0
                for pr in pend_rows:
                    ext = Path(pr["local_name"]).suffix.lower()
                    if ext not in READABLE_EXTS:
                        continue
                    note = pr["note"] or ""
                    uid = int(pr["unit_id"])
                    pct = _note_pct(note)
                    if note.startswith(READER_MARK):
                        if (
                            pr["status"] == "TEKST"
                            and pct is not None
                            and pct < WEAK_TABLE_RETRY_LIMIT
                            and RETRY_CLEAN_TAG not in note
                            and KEEP_EARLIER_TAG not in note
                        ):
                            by_unit_retry[uid] = by_unit_retry.get(uid, 0) + 1
                        continue
                    if note.startswith(UNREADABLE):
                        continue
                    by_unit_all[uid] = by_unit_all.get(uid, 0) + 1
                    if pr["status"] == "BEZ_TEKSTU":
                        total_no_text += 1
                        by_unit_weak[uid] = by_unit_weak.get(uid, 0) + 1
                    elif pct is None or pct < WEAK_SURE_LIMIT:
                        by_unit_weak[uid] = by_unit_weak.get(uid, 0) + 1

                units_list = []
                total_all = 0
                total_weak = 0
                total_retry = 0
                for r in rows:
                    uid = int(r["id"])
                    p_all = by_unit_all.get(uid, 0)
                    p_weak = by_unit_weak.get(uid, 0)
                    p_ret = by_unit_retry.get(uid, 0)
                    total_all += p_all
                    total_weak += p_weak
                    total_retry += p_ret
                    units_list.append({
                        "id": uid,
                        "name": r["name"],
                        "kind": r["unit_kind"],
                        "read": int(r["read_cnt"] or 0),
                        "pending": p_all,
                        "pending_weak": p_weak,
                        "weak_tables": p_ret,
                    })
                info["pending_scans"] = total_all
                info["pending_weak"] = total_weak
                info["pending_no_text"] = total_no_text
                info["weak_tables_retry"] = total_retry
                office_rows = conn.execute(
                    """
                    SELECT f.local_name
                    FROM gov_files f
                    JOIN gov_documents d ON d.id = f.document_id
                    WHERE d.kind != 'MAJATEK'
                      AND f.local_name IS NOT NULL
                      AND f.status IN ('ZAPISANY', 'BEZ_TEKSTU')
                    """
                ).fetchall()
                info["pending_office"] = sum(1 for r in office_rows if Path(r["local_name"]).suffix.lower() in OFFICE_EXTS)
                info["units"] = units_list
        finally:
            conn.close()
    except sqlite3.Error as exc:
        info["db_error"] = str(exc)
    return info


_TEXT_AMOUNT = re.compile(
    r"(?<![\w.,/\[-])[-–−+]?(?:\d{1,3}(?:[ .\u00a0]\d{3})+(?:,\d{1,2})?|\d+,\d{1,2}|\d{6,})(?![\w/]|[.,]\d)"
)


def _amount_key(text: str) -> str:
    return re.sub(r"[ .+\u00a0]", "", re.sub(r"[–−]", "-", text))


def mask_unconfirmed_amounts(old_text: str, new_text: str = "") -> str:
    """Zakrywa w starym tekscie kwoty, ktorych nowy odczyt nie potwierdza.

    Starsze odczyty nie zapisywaly, czy kwota jest pewna. new_text to nowy odczyt z zakrytymi niepewnymi liczbami,
    wiec kazda widoczna w nim kwota jest pewna. Bez nowego odczytu zakryte zostaja wszystkie kwoty.
    """
    left: dict[str, int] = {}
    for m in _TEXT_AMOUNT.finditer(new_text):
        k = _amount_key(m.group())
        left[k] = left.get(k, 0) + 1

    def check(m: re.Match[str]) -> str:
        k = _amount_key(m.group())
        if left.get(k, 0) > 0:
            left[k] -= 1
            return m.group()
        return "[?]"

    return _TEXT_AMOUNT.sub(check, old_text)


def _keep_earlier(conn: sqlite3.Connection, row: sqlite3.Row, note: str, new_text: str = "") -> None:
    """Zostawia wczesniejszy tekst, ale bez kwot, za ktore nikt nie reczy."""
    old = conn.execute("SELECT text FROM gov_files WHERE id = ?", (row["id"],)).fetchone()[0] or ""
    if not (row["note"] or "").startswith(READER_MARK):  # odczyt 2 ma juz zakryte niepewne liczby
        old = mask_unconfirmed_amounts(old, new_text)
    conn.execute("UPDATE gov_files SET text = ?, note = ? WHERE id = ?", (old, note, row["id"]))


def _mark_unreadable(conn: sqlite3.Connection, row: sqlite3.Row, extra_tag: str = "") -> None:
    """Skan bez uzytecznego odczytu. Tekst odczytany wczesniej zostaje: slabszy odczyt jest lepszy niz zaden."""
    if row["status"] == "TEKST":
        suffix = f", {extra_tag}" if extra_tag else ""
        _keep_earlier(conn, row, f"{READER_MARK}, {KEEP_EARLIER_TAG}{suffix}")
    else:
        conn.execute("UPDATE gov_files SET status = 'BEZ_TEKSTU', text = NULL, note = ? WHERE id = ?", (UNREADABLE, row["id"]))


def _opens(path: Path) -> bool:
    """Czy plik jest dobrym dokumentem. Blokada albo brak dostepu to nie wina pliku, wiec wychodzi jako OSError."""
    with path.open("rb") as fh:
        fh.read(1)
    try:
        br._open(path).close()
        return True
    except br.ReaderError:
        return False


def read_politico_scans(
    *,
    custom_path: str | Path | None = None,
    unit_id: int | None = None,
    limit: int = 200,
    workers: int | None = None,
    scope: str = "weak",
    stop: threading.Event | None = None,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    eta_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Czyta oczekujace skany samorzadowe w bazie Politico z zachowaniem maskowania kwot [?] i ochrony wczesniejszego tekstu."""
    log = log_cb or (lambda _m: None)
    prog = progress_cb or (lambda _d, _t, _s: None)
    on_eta = eta_cb or (lambda _e: None)
    stop_ev = stop or threading.Event()
    br.check_language("pol")  # brak pliku jezyka to blad programu, a nie skanow
    p_dir = find_politico_dir(custom_path)
    if p_dir is None:
        raise br.ReaderError(kom("Nie znaleziono folderu Aquarius Codex Politico."))

    db_path, pdf_cache_dir, _ = _resolve_politico_paths(p_dir)
    if not db_path.is_file():
        raise br.ReaderError(kom("Brak bazy danych Politico: {path}", path=db_path))

    redact = _load_politico_redactor(p_dir)
    eff_workers = workers or br.default_workers()

    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    stats: dict[str, Any] = {
        "read": 0,
        "kept_old": 0,
        "unreadable": 0,
        "missing": 0,
        "errors": 0,
        "left": 0,
        "paused": False,
        "eta_queue_sec": 0.0,
        "eta_text": "",
    }
    try:
        where_unit = "AND d.unit_id = ?" if unit_id else ""
        params: tuple[Any, ...] = (f"{SCAN_NOTE}%", unit_id) if unit_id else (f"{SCAN_NOTE}%",)
        raw_rows = conn.execute(
            f"""
            SELECT f.id, f.local_name, f.name, f.pages, f.status, f.note,
                   CASE WHEN f.text IS NULL OR TRIM(f.text) = '' THEN 1 ELSE 0 END AS empty_txt,
                   d.unit_id, d.kind, u.name AS unit_name
            FROM gov_files f
            JOIN gov_documents d ON d.id = f.document_id
            JOIN gov_units u ON u.id = d.unit_id
            WHERE d.kind != 'MAJATEK'
              AND f.local_name IS NOT NULL
              AND (f.status = 'BEZ_TEKSTU' OR (f.status = 'TEKST' AND f.note LIKE ?))
              {where_unit}
            ORDER BY COALESCE(d.event_date, d.modified_at) DESC
            """,
            params,
        ).fetchall()

        def rank(r: sqlite3.Row) -> tuple[int, int]:
            # Skany bez zadnego tekstu czytaj zawsze na samym poczatku!
            if r["status"] == "BEZ_TEKSTU" or r["empty_txt"]:
                return 0, _PRIORITY.index(r["kind"]) if r["kind"] in _PRIORITY else len(_PRIORITY)
            pct = _note_pct(r["note"])
            return 1, pct if pct is not None else 0

        def eligible(r: sqlite3.Row) -> bool:
            if Path(r["local_name"]).suffix.lower() not in READABLE_EXTS:
                return False
            note = r["note"] or ""
            pct = _note_pct(note)
            if scope == "retry_weak_tables":
                return (
                    r["status"] == "TEKST"
                    and note.startswith(READER_MARK)
                    and RETRY_CLEAN_TAG not in note
                    and KEEP_EARLIER_TAG not in note
                    and pct is not None
                    and pct < WEAK_TABLE_RETRY_LIMIT
                )
            if note.startswith((READER_MARK, UNREADABLE)):
                return False
            if r["status"] == "BEZ_TEKSTU" or r["empty_txt"]:
                return True
            if scope == "weak" and pct is not None and pct >= WEAK_SURE_LIMIT:
                return False
            return True

        todo = sorted((r for r in raw_rows if eligible(r)), key=rank)
        queue_total = len(todo)
        target_rows = todo[: max(1, limit)]
        total = len(target_rows)
        if not total:
            log(kom("✅ Brak oczekujących skanów w wybranym zakresie."))
            on_eta(kom("Brak oczekujących plików w kolejce"))
            return stats

        scope_lbl = {
            "weak": kom("Tylko słabe (poniżej 90%)"),
            "all": kom("Wszystkie"),
            "retry_weak_tables": kom("Przeczytaj jeszcze raz słabe tabele (<75%)"),
        }.get(scope, scope)
        log(
            kom(
                "🏛️ Rozpoczynam czytanie {n} z {all} skanów Politico (zakres: {scope}, tryb bezpiecznych kwot [?], wątki: {workers})...",
                n=total, all=queue_total, scope=scope_lbl, workers=eff_workers,
            )
        )

        log(kom("⚙️ Silniki: Tesseract, {engine2}", engine2=ds.status()))
        recent_times: list[float] = []
        extra_tag = RETRY_CLEAN_TAG if scope == "retry_weak_tables" else ""

        for idx, r in enumerate(target_rows, start=1):
            if stop_ev.is_set():
                stats["paused"] = True
                log(kom("⏹ Zatrzymano czytanie skanów Politico na życzenie użytkownika."))
                break

            file_dir = pdf_cache_dir / "gmina" / str(r["unit_id"])
            file_path = file_dir / r["local_name"]
            if not file_path.is_file():
                stats["missing"] += 1
                continue

            t_file0 = time.perf_counter()
            eta_hint = kom(" · Kolejka: {eta}", eta=stats["eta_text"]) if stats["eta_text"] else ""
            prog(idx - 1, total, f"[{idx}/{total}] {r['unit_name']}: {r['local_name']}{eta_hint}")
            if (r["pages"] or 1) > MAX_PAGES:
                _mark_unreadable(conn, r, extra_tag)
                conn.commit()
                stats["unreadable"] += 1
                continue

            try:
                if not _opens(file_path):
                    _mark_unreadable(conn, r, extra_tag)
                    conn.commit()
                    stats["unreadable"] += 1
                    log(kom("🟨 [{i}/{n}] {name} — plik uszkodzony albo z hasłem", name=r["local_name"], i=idx, n=total))
                    continue
                pages = br.read_document(file_path, workers=eff_workers, cache=br.CACHE, stop=stop_ev)
                text = br.plain_text(pages, only_sure_numbers=True)
                q = br.quality(pages)
            except (BrokenProcessPool, MemoryError) as exc:
                raise br.ReaderError(
                    kom("Zabrakło pamięci albo proces odczytu został przerwany. Zatrzymałem czytanie, wpis tego skanu w bazie jest bez zmian.")
                ) from exc
            except Exception as exc:  # noqa: BLE001
                if stop_ev.is_set():
                    stats["paused"] = True
                    break
                stats["errors"] += 1  # awaria odczytu nie mowi nic o skanie: wpis w bazie zostaje bez zmian
                log(kom("⚠️ [{i}/{n}] {name} — błąd odczytu, wpis w bazie bez zmian: {exc}", name=r["local_name"], i=idx, n=total, exc=exc))
                continue

            sure = int(q["words"]) - int(q.get("unsure", 0))
            new_pct = int(q["sure_pct"] or 0)
            # Drugi silnik ocenia surowiej. Ze starym wynikiem porownywalna jest tylko ocena samego Tesseracta
            like_pct = int(q["one_engine_pct"]) if q.get("one_engine_pct") is not None else new_pct
            old_pct = _note_pct(r["note"]) if (r["status"] == "TEKST" and not r["empty_txt"]) else None
            tag_suffix = f", {extra_tag}" if extra_tag else ""
            has_map_title = any(p.get("is_map") and len(p.get("words", ())) >= 4 for p in pages)
            min_req_words = 4 if has_map_title else MIN_WORDS

            if sure >= min_req_words and like_pct >= MIN_SURE:
                if old_pct is not None and like_pct < old_pct - MAX_QUALITY_DROP:
                    keep_note = f"{READER_MARK}, {KEEP_EARLIER_TAG} ({old_pct}%){tag_suffix}"
                    _keep_earlier(conn, r, keep_note, text)
                    stats["kept_old"] += 1
                    log(
                        kom(
                            "🛡️ [{i}/{n}] {name} — nowy odczyt słabszy ({new}% vs {old}%), zachowano wcześniejszy tekst",
                            name=r["local_name"], i=idx, n=total, new=like_pct, old=old_pct,
                        )
                    )
                else:
                    clean_txt = redact(text)[:MAX_TEXT_CHARS]
                    note = f"{READER_MARK}, pewnych słów {new_pct}%{tag_suffix}"
                    conn.execute("UPDATE gov_files SET status = 'TEKST', text = ?, note = ? WHERE id = ?", (clean_txt, note, r["id"]))
                    stats["read"] += 1
                    log(kom("✅ [{i}/{n}] {name} — odczytano ({pages} str., pewnych słów {pct}%)", name=r["local_name"], i=idx, n=total, pages=q["pages"], pct=new_pct))
            else:
                _mark_unreadable(conn, r, extra_tag)
                stats["unreadable"] += 1
                log(
                    kom("🟨 [{i}/{n}] {name} — nieczytelny (mapa/pismo ręczne)", name=r["local_name"], i=idx, n=total)
                    + (kom(", wcześniejszy tekst zachowany") if r["status"] == "TEKST" else "")
                )
            conn.commit()

            dt = max(0.01, time.perf_counter() - t_file0)
            recent_times = [*recent_times[-9:], dt]
            avg_sec = sum(recent_times) / len(recent_times)
            rem_queue = max(0, queue_total - idx)
            eta_sec = avg_sec * rem_queue
            stats["eta_queue_sec"] = round(eta_sec, 1)
            if rem_queue > 0:
                eta_fmt = format_eta(eta_sec)
                stats["eta_text"] = kom(
                    "~{eta} (pozostało w kolejce: {left}, śr. {avg} s/plik z ost. {last})", eta=eta_fmt, left=rem_queue, avg=f"{avg_sec:.1f}", last=len(recent_times)
                )
                on_eta(stats["eta_text"])
                prog(idx, total, kom("Przetworzono {i}/{n} · Cała kolejka ({left}): ~{eta}", i=idx, n=total, left=rem_queue, eta=eta_fmt))
            else:
                stats["eta_text"] = kom("0 s (kolejka ukończona)")
                on_eta(stats["eta_text"])
                prog(idx, total, kom("Przetworzono {i} z {n}", i=idx, n=total))

        # Jezeli mamy dostep do modulu gov_scan w Politico, przeliczamy indeksy kwot/firm dla dotknietych jednostek
        if stats["read"] and (p_dir / "src" / "aquarius_politico" / "gov_scan.py").is_file():
            try:
                from aquarius_politico import gov_scan as gs  # type: ignore[import-not-found]

                touched_units = sorted({int(r["unit_id"]) for r in target_rows})
                for uid in touched_units:
                    gs.scan_unit(conn, uid)
                conn.commit()
                log(kom("🔍 Zaktualizowano indeks kwot, wykonawców i terminów w bazie Politico."))
            except Exception:
                pass

        stats["left"] = max(0, queue_total - stats["read"] - stats["kept_old"] - stats["unreadable"] - stats["missing"])
    finally:
        conn.close()
    return stats


def read_politico_office(
    *,
    custom_path: str | Path | None = None,
    unit_id: int | None = None,
    limit: int = 500,
    stop: threading.Event | None = None,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    eta_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Czyta oczekujace pliki biurowe (.doc, .xls, .rtf, .docx, .xlsx) w bazie Politico bez OCR."""
    import office_reader as ofr

    log = log_cb or (lambda _m: None)
    prog = progress_cb or (lambda _d, _t, _s: None)
    on_eta = eta_cb or (lambda _e: None)
    stop_ev = stop or threading.Event()

    p_dir = find_politico_dir(custom_path)
    if p_dir is None:
        raise br.ReaderError(kom("Nie znaleziono folderu Aquarius Codex Politico."))

    db_path, pdf_cache_dir, _ = _resolve_politico_paths(p_dir)
    if not db_path.is_file():
        raise br.ReaderError(kom("Brak bazy danych Politico: {path}", path=db_path))

    redact = _load_politico_redactor(p_dir)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    stats: dict[str, Any] = {
        "read": 0,
        "skipped_no_converter": 0,
        "missing": 0,
        "errors": 0,
        "left": 0,
        "paused": False,
        "missing_converter_msg": "",
    }
    try:
        where_unit = "AND d.unit_id = ?" if unit_id else ""
        params: tuple[Any, ...] = (unit_id,) if unit_id else ()
        raw_rows = conn.execute(
            f"""
            SELECT f.id, f.local_name, f.name, f.status, f.note, d.unit_id, d.kind, u.name AS unit_name
            FROM gov_files f
            JOIN gov_documents d ON d.id = f.document_id
            JOIN gov_units u ON u.id = d.unit_id
            WHERE d.kind != 'MAJATEK'
              AND f.local_name IS NOT NULL
              AND f.status IN ('ZAPISANY', 'BEZ_TEKSTU')
              {where_unit}
            ORDER BY COALESCE(d.event_date, d.modified_at) DESC, f.id ASC
            """,
            params,
        ).fetchall()

        todo = [r for r in raw_rows if Path(r["local_name"]).suffix.lower() in OFFICE_EXTS]
        queue_total = len(todo)
        target_rows = todo[: max(1, limit)]
        total = len(target_rows)
        if not total:
            log(kom("✅ Brak oczekujących plików Office (.doc/.xls/.rtf) w bazie Politico."))
            on_eta(kom("Brak oczekujących plików Office"))
            return stats

        log(kom("📄 Rozpoczynam odczyt {n} z {all} plików Office z bazy Politico (bez OCR)...", n=total, all=queue_total))
        no_ole_converter = False
        converter_warned = False
        recent_times: list[float] = []

        for idx, r in enumerate(target_rows, start=1):
            if stop_ev.is_set():
                stats["paused"] = True
                log(kom("⏹ Zatrzymano odczyt plików Office na życzenie użytkownika."))
                break

            file_path = pdf_cache_dir / "gmina" / str(r["unit_id"]) / r["local_name"]
            if not file_path.is_file():
                stats["missing"] += 1
                continue

            t0 = time.perf_counter()
            prog(idx - 1, total, f"[{idx}/{total}] Office: {r['local_name']}")

            try:
                if no_ole_converter and ofr.sniff_office_format(file_path) in ("ole_doc", "ole_xls", "odf"):
                    stats["skipped_no_converter"] += 1
                    continue
                raw_txt = ofr.office_text(file_path)
            except Exception as exc:  # noqa: BLE001
                msg_exc = str(exc)
                if getattr(exc, "no_converter", False) or "zainstaluj darmowy pakiet LibreOffice" in msg_exc or "wymaga zainstalowanego programu LibreOffice" in msg_exc:
                    no_ole_converter = True
                    stats["skipped_no_converter"] += 1
                    if not converter_warned:
                        converter_warned = True
                        warn_txt = kom(
                            "⚠️ Brak programu LibreOffice oraz Microsoft Word/Excel — nie można otworzyć starych plików "
                            "binarnych (.doc/.xls). Zainstaluj LibreOffice; wpisy tych plików w bazie pozostawiono bez zmian."
                        )
                        stats["missing_converter_msg"] = warn_txt
                        log(warn_txt)
                    continue
                stats["errors"] += 1
                log(kom("⚠️ [{i}/{n}] {name} — błąd odczytu pliku Office, wpis bez zmian: {exc}", name=r["local_name"], i=idx, n=total, exc=exc))
                continue

            clean_txt = redact(raw_txt).strip()[:MAX_TEXT_CHARS]
            if not clean_txt:
                stats["errors"] += 1
                log(kom("🟨 [{i}/{n}] {name} — plik Office nie zawiera tekstu, wpis w bazie bez zmian", name=r["local_name"], i=idx, n=total))
                continue

            conn.execute(
                "UPDATE gov_files SET status = 'TEKST', text = ?, note = ? WHERE id = ?",
                (clean_txt, OFFICE_NOTE, r["id"]),
            )
            conn.commit()
            stats["read"] += 1
            log(kom("✅ [{i}/{n}] {name} — odczytano z pliku Office ({chars} zn.)", name=r["local_name"], i=idx, n=total, chars=len(clean_txt)))

            dt = max(0.01, time.perf_counter() - t0)
            recent_times = [*recent_times[-9:], dt]
            rem = max(0, queue_total - idx)
            if rem > 0:
                avg_s = sum(recent_times) / len(recent_times)
                eta_str = format_eta(avg_s * rem)
                on_eta(kom("~{eta} (pozostało plików Office: {n})", eta=eta_str, n=rem))
                prog(idx, total, kom("Pliki Office {i}/{n} · Pozostało ({left}): ~{eta}", i=idx, n=total, left=rem, eta=eta_str))
            else:
                on_eta(kom("0 s (pliki Office odczytane)"))
                prog(idx, total, kom("Pliki Office: {i} z {n}", i=idx, n=total))

        if stats["read"] and (p_dir / "src" / "aquarius_politico" / "gov_scan.py").is_file():
            try:
                from aquarius_politico import gov_scan as gs  # type: ignore[import-not-found]

                for uid in sorted({int(r["unit_id"]) for r in target_rows}):
                    gs.scan_unit(conn, uid)
                conn.commit()
                log(kom("🔍 Zaktualizowano indeks kwot, wykonawców i terminów w bazie Politico."))
            except Exception:
                pass

        stats["left"] = max(0, queue_total - stats["read"] - stats["missing"])
    finally:
        conn.close()
    return stats


def launch_politico(custom_path: str | Path | None = None) -> dict[str, Any]:
    """Uruchamia Aquarius Codex Politico (plik .exe lub skrypt startowy)."""
    p_dir = find_politico_dir(custom_path)
    if p_dir is None:
        return {"ok": False, "error": kom("Nie znaleziono folderu Aquarius Codex Politico.")}
    _, _, exe_path = _resolve_politico_paths(p_dir)
    if exe_path is None:
        return {"ok": False, "error": kom("W folderze {dir} nie znaleziono pliku AquariusCodexPolitico.exe ani Start_Politico.bat.", dir=p_dir)}
    try:
        if sys.platform == "win32":
            os.startfile(str(exe_path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen([str(exe_path)], cwd=str(p_dir))
        return {"ok": True, "launched": str(exe_path)}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
