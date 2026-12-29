# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
AC AIOCR Book Reader v2.0 — Serwer i kontroler futurystycznego interfejsu GUI (styl Aquarius Codex Pro).

Architektura "Zero-Bloat Native App":
  - Lokalny serwer wielowatkowy 127.0.0.1 + okno aplikacyjne Microsoft Edge (--app, silnik Chromium/WebView2),
  - Natywne okna dialogowe Windows 10/11 przez Win32 API (ctypes: comdlg32 + shell32, 64-bit safe) — 0 MB narzutu
    w pliku .exe (brak ciezkiego pythonnet, Qt oraz Tcl/Tk!),
  - Obsluga pojedynczej instancji: ponowne przeciagniecie pliku na .exe doklada plik do otwartego okna,
  - Automatyczne zamkniecie procesu po zamknieciu okna przez uzytkownika + zapis logow sesji do logs/.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import book_reader as br
import drugi_silnik as ds
import politico_bridge as pb
import translator_bridge as tb
from komunikaty import kom, set_language
from ui_assets import (
    BOOK_READER_ICON_SVG,
    DEFAULT_UI_LANG,
    HTML_UI_TEMPLATE,
    SUPPORTED_UI_LANGS,
    load_all_lang_packs,
    load_lang_pack,
    normalize_ui_lang,
)


def _fmt_names(formats: Any) -> str:
    """Nazwy formatów do dziennika. Klucze "przeszukiwalny" i "czytelny" to nazwy wewnętrzne, reszta to rozszerzenia plików."""
    names = {"przeszukiwalny": kom("przeszukiwalny"), "czytelny": kom("czytelny"), "tekst": "txt", "tabele_xlsx": "xlsx"}
    return ", ".join(names.get(f, f) for f in formats)


# ============================================================ NATYWNE DIALOGI WIN32 (64-BIT SAFE, ZERO TCL/TK)
if sys.platform == "win32":

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ("lStructSize", wintypes.DWORD),
            ("hwndOwner", wintypes.HWND),
            ("hInstance", wintypes.HINSTANCE),
            ("lpstrFilter", ctypes.c_void_p),
            ("lpstrCustomFilter", wintypes.LPWSTR),
            ("nMaxCustFilter", wintypes.DWORD),
            ("nFilterIndex", wintypes.DWORD),
            ("lpstrFile", ctypes.c_void_p),
            ("nMaxFile", wintypes.DWORD),
            ("lpstrFileTitle", wintypes.LPWSTR),
            ("nMaxFileTitle", wintypes.DWORD),
            ("lpstrInitialDir", wintypes.LPCWSTR),
            ("lpstrTitle", wintypes.LPCWSTR),
            ("Flags", wintypes.DWORD),
            ("nFileOffset", wintypes.WORD),
            ("nFileExtension", wintypes.WORD),
            ("lpstrDefExt", wintypes.LPCWSTR),
            ("lCustData", wintypes.LPARAM),
            ("lpfnHook", ctypes.c_void_p),
            ("lpTemplateName", wintypes.LPCWSTR),
            ("pvReserved", ctypes.c_void_p),
            ("dwReserved", wintypes.DWORD),
            ("FlagsEx", wintypes.DWORD),
        ]

    class BROWSEINFOW(ctypes.Structure):
        _fields_ = [
            ("hwndOwner", wintypes.HWND),
            ("pidlRoot", ctypes.c_void_p),
            ("pszDisplayName", ctypes.c_void_p),
            ("lpszTitle", wintypes.LPCWSTR),
            ("ulFlags", wintypes.UINT),
            ("lpfn", ctypes.c_void_p),
            ("lParam", wintypes.LPARAM),
            ("iImage", ctypes.c_int),
        ]


def win32_pick_files(title: str, filter_spec: str, *, multi: bool = True) -> list[str]:
    """Otwiera natywne okno wyboru plikow Windows 10/11 bez uzycia Tkintera."""
    if sys.platform != "win32":
        return []
    comdlg32 = ctypes.windll.comdlg32
    user32 = ctypes.windll.user32
    comdlg32.GetOpenFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
    comdlg32.GetOpenFileNameW.restype = wintypes.BOOL

    buf_len = 65536 if multi else 4096
    file_buf = ctypes.create_unicode_buffer(buf_len)
    flt_buf = ctypes.create_unicode_buffer(filter_spec)

    OFN_EXPLORER = 0x00080000
    OFN_FILEMUSTEXIST = 0x00001000
    OFN_PATHMUSTEXIST = 0x00000800
    OFN_NOCHANGEDIR = 0x00000008
    OFN_ALLOWMULTISELECT = 0x00000200

    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = user32.GetForegroundWindow()
    ofn.lpstrFilter = ctypes.addressof(flt_buf)
    ofn.nFilterIndex = 1
    ofn.lpstrFile = ctypes.addressof(file_buf)
    ofn.nMaxFile = buf_len
    ofn.lpstrTitle = title
    ofn.Flags = OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | (OFN_ALLOWMULTISELECT if multi else 0)

    if not comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
        return []

    raw = file_buf[:]
    parts = raw.split("\0")
    tokens: list[str] = []
    for p in parts:
        if not p:
            break
        tokens.append(p)
    if not tokens:
        return []
    if len(tokens) == 1:
        return [tokens[0]]
    directory = Path(tokens[0])
    return [str(directory / name) for name in tokens[1:]]


def win32_pick_folder(title: str) -> str:
    """Otwiera natywne okno wyboru folderu Windows 10/11 (z drzewem i przyciskiem Utworz nowy folder)."""
    if sys.platform != "win32":
        return ""
    ole32 = ctypes.windll.ole32
    shell32 = ctypes.windll.shell32
    user32 = ctypes.windll.user32

    ole32.CoInitialize(None)
    shell32.SHBrowseForFolderW.argtypes = [ctypes.POINTER(BROWSEINFOW)]
    shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
    shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
    shell32.SHGetPathFromIDListW.restype = wintypes.BOOL
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]

    disp_buf = ctypes.create_unicode_buffer(260)
    bi = BROWSEINFOW()
    bi.hwndOwner = user32.GetForegroundWindow()
    bi.pszDisplayName = ctypes.addressof(disp_buf)
    bi.lpszTitle = title
    bi.ulFlags = 0x0001 | 0x0040  # BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE

    pidl = shell32.SHBrowseForFolderW(ctypes.byref(bi))
    if not pidl:
        return ""
    try:
        path_buf = ctypes.create_unicode_buffer(1024)
        if shell32.SHGetPathFromIDListW(pidl, path_buf):
            return path_buf.value
        return ""
    finally:
        ole32.CoTaskMemFree(pidl)


# ============================================================ STAN APLIKACJI I KOLEJKI
class ReaderController:
    def __init__(self, initial_paths: list[str] | None = None) -> None:
        self.lock = threading.Lock()
        self.queue: list[dict[str, Any]] = []
        self.pages_mem: dict[str, list[dict[str, Any]]] = {}
        self.raw_pages_mem: dict[str, list[dict[str, Any]]] = {}
        self.written_mem: dict[str, dict[str, str]] = {}
        self.logs: list[str] = []
        self.busy = False
        self.dialog_open = False
        self.stop_ev = threading.Event()
        self.pct = 0
        self.stage = "Gotowy · 0%"
        self.out_dir = ""
        self.last_result_dir: Path = br.HERE
        self.last_sure_pct: int | None = None
        self.sum_mismatches = 0
        self.eta_text = ""
        self.client_connected = False
        self.last_ping = time.monotonic()
        self.close_requested_at: float | None = None

        self.logs_dir = br.HERE / "logs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.session_log = self.logs_dir / f"book_reader_{datetime.now().strftime('%Y%m%d')}.log"

        self.ui_lang = DEFAULT_UI_LANG
        self.ui_lang_saved = False
        self._load_saved_ui_lang()
        set_language(self.ui_lang)
        self.stage = self.tr_ui("stage_ready", default="Gotowy · 0%")

        if initial_paths:
            self.add_paths(initial_paths)

    def _ui_lang_file(self) -> Path:
        return br.CACHE / "ui_lang.json"

    def _load_saved_ui_lang(self) -> None:
        cfg_file = self._ui_lang_file()
        if cfg_file.is_file():
            try:
                data = json.loads(cfg_file.read_text(encoding="utf-8"))
                raw = str(data.get("lang") or "").strip().lower()
                if raw in SUPPORTED_UI_LANGS:
                    self.ui_lang = raw
                    self.ui_lang_saved = True
            except Exception:
                pass

    def set_ui_lang(self, code: str | None) -> str:
        norm = normalize_ui_lang(code)
        with self.lock:
            self.ui_lang = norm
            set_language(norm)
            self.ui_lang_saved = True
            was_busy = self.busy
            cur_pct = self.pct
        if not was_busy and cur_pct == 0:
            stage_txt = self.tr_ui("stage_ready", default="Gotowy · 0%")
            with self.lock:
                self.stage = stage_txt
        try:
            cfg_file = self._ui_lang_file()
            cfg_file.parent.mkdir(parents=True, exist_ok=True)
            br._write_atomic(cfg_file, json.dumps({"lang": norm}, ensure_ascii=False).encode("utf-8"))
        except Exception:
            pass
        return norm

    def tr_dialog(self, key: str, default: str = "", **kwargs: Any) -> str:
        pack = load_lang_pack(self.ui_lang)
        raw = str((pack.get("dialogs") or {}).get(key) or default or key)
        for k, v in kwargs.items():
            raw = raw.replace("{" + k + "}", str(v))
        return raw

    def tr_ui(self, key: str, default: str = "", **kwargs: Any) -> str:
        pack = load_lang_pack(self.ui_lang)
        raw = str((pack.get("ui") or {}).get(key) or default or key).replace("__APP_VERSION__", br.VERSION)
        for k, v in kwargs.items():
            raw = raw.replace("{" + k + "}", str(v))
        return raw

    def log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        with self.lock:
            self.logs.append(msg)
        try:
            with self.session_log.open("a", encoding="utf-8") as fh:
                fh.write(f"[{stamp}] {msg}\n")
        except OSError:
            pass

    def add_paths(self, paths: list[str | Path], *, dropped: bool = False) -> list[dict[str, Any]]:
        found = br.collect(paths)
        with self.lock:
            existing = {it["path"] for it in self.queue}
            added = 0
            for f in found:
                sp = str(f.resolve())
                if sp not in existing:
                    self.queue.append({
                        "path": sp,
                        "name": f.name,
                        "status": "pending",
                        "note": self.tr_ui("q_note_waiting", default="czeka"),
                        "note_kind": "waiting",
                        "unsure": 0,
                        "dropped": dropped,
                    })
                    existing.add(sp)
                    added += 1
            snap = [dict(x) for x in self.queue]
        if added:
            self.log(self.tr_dialog("log_added_queue", default=f"📄 Dodano do kolejki: {added} plik(ów). Razem na liście: {len(snap)}.", added=added, total=len(snap)))
        return snap

    def remove_path(self, path: str) -> list[dict[str, Any]]:
        with self.lock:
            self.queue = [x for x in self.queue if x["path"] != path]
            return [dict(x) for x in self.queue]

    def clear_queue(self) -> list[dict[str, Any]]:
        with self.lock:
            self.queue.clear()
            return []

    def latest_benchmark_info(self) -> tuple[str, bool]:
        res_dir = br.HERE / "test" / "wyniki"
        if res_dir.is_dir():
            files = sorted(res_dir.glob("pomiar_*.json"))
            if files:
                try:
                    d = json.loads(files[-1].read_text(encoding="utf-8"))
                    t = d.get("razem", {})
                    return (
                        f"📏 ({d.get('wersja')}): A={t.get('A')}, B={t.get('B')}, C={t.get('C')}%, D={t.get('D')} s/p.",
                        True,
                    )
                except Exception:
                    pass
        return (
            self.tr_ui(
                "bench_default",
                default="📏 Miernik jakości (zmierz.py): gotowy · ochrona znaków liczbowych i kontrola sum Decimal aktywne",
            ),
            False,
        )

    def latest_benchmark_text(self) -> str:
        return self.latest_benchmark_info()[0]

    def start_batch(self, cfg: dict[str, Any]) -> dict[str, Any]:
        prep_txt = self.tr_dialog("stage_prep", default="Przygotowanie odczytu...")
        err_busy = self.tr_dialog("err_busy", default="Przetwarzanie już trwa.")
        err_empty = self.tr_dialog("err_empty_queue", default="Kolejka jest pusta — najpierw dodaj pliki PDF lub zdjęcia.")
        with self.lock:
            if self.busy:
                return {"ok": False, "error": err_busy}
            if not self.queue:
                return {"ok": False, "error": err_empty}
            self.busy = True
            self.stop_ev.clear()
            self.pct = 1
            self.stage = prep_txt
            items = [dict(x) for x in self.queue]

        threading.Thread(target=self._worker_batch, args=(items, cfg), daemon=True).start()
        return {"ok": True}

    def _update_item(self, path: str, **updates: Any) -> None:
        with self.lock:
            for it in self.queue:
                if it["path"] == path:
                    it.update(updates)
                    break

    def _worker_batch(self, items: list[dict[str, Any]], cfg: dict[str, Any]) -> None:
        lang = str(cfg.get("lang") or "pol")
        workers = max(1, min(8, int(cfg.get("workers") or br.default_workers())))
        formats = cfg.get("formats") or ["przeszukiwalny", "czytelny", "docx", "epub", "md", "txt", "xlsx"]
        book_mode = bool(cfg.get("book_mode"))
        enhance = str(cfg.get("enhance") or "off")
        highlight_unsure = bool(cfg.get("highlight_unsure", True))
        only_sure_numbers = bool(cfg.get("only_sure_numbers", False))
        custom_out = str(cfg.get("out_dir") or "").strip()
        cover_path = str(cfg.get("cover_path") or "").strip() or None

        mode_lbl = kom("📚 Książka") if book_mode else ("🏛️ Politico" if only_sure_numbers else kom("📄 Dokument"))
        self.log(
            kom("▶ Start przetwarzania {n} plik(ów) | {mode} | Język: {lang} | Formaty: {formats}", n=len(items), mode=mode_lbl, lang=lang, formats=_fmt_names(formats))
        )

        self.log(kom("⚙️ Silniki: Tesseract, {engine2}", engine2=ds.status()))
        ok_cnt = 0
        recent_times: list[float] = []
        try:
            for idx, it in enumerate(items):
                if self.stop_ev.is_set():
                    self.log(kom("⏹ Przerwano kolejkę na życzenie użytkownika."))
                    break

                t_item0 = time.perf_counter()
                src = Path(it["path"])
                if custom_out:
                    target_dir = Path(custom_out)
                elif it.get("dropped"):
                    target_dir = br.HERE / "Wyniki"
                else:
                    target_dir = src.parent

                self._update_item(it["path"], status="running", note=self.tr_ui("q_note_reading", default="czytam..."), note_kind="reading")
                self.log(kom("[{i}/{n}] Czytam: {name}...", i=idx + 1, n=len(items), name=src.name))

                def on_page(done_p: int, total_p: int, _i: int = idx, _name: str = src.name, _path: str = it["path"]) -> None:
                    frac = (_i + done_p / max(1, total_p)) / max(1, len(items))
                    pct_val = max(2, min(98, int(round(frac * 100))))
                    st_txt = self.tr_dialog("stage_page", default=f"{_name}: strona {done_p}/{total_p} ({pct_val}%)", name=_name, done=done_p, total=total_p, pct=pct_val)
                    with self.lock:
                        self.pct = pct_val
                        self.stage = st_txt
                    self._update_item(_path, note=f"str. {done_p}/{total_p}", note_kind="page", page_done=done_p, page_total=total_p)

                try:
                    raw_pages = br.read_document(
                        src,
                        lang=lang,
                        workers=workers,
                        progress=on_page,
                        stop=self.stop_ev,
                        book_mode=book_mode,
                        enhance=enhance,
                        apply_saved_fixes=False,
                    )
                    fixes = br.load_corrections(src)
                    pages = br.apply_corrections(raw_pages, fixes) if fixes else raw_pages
                    with self.lock:
                        self.raw_pages_mem[it["path"]] = raw_pages
                        self.pages_mem[it["path"]] = pages

                    written = br.export_pages(
                        src,
                        pages,
                        out_dir=target_dir,
                        lang=lang,
                        formats=formats,
                        book_mode=book_mode,
                        highlight_unsure=highlight_unsure,
                        only_sure_numbers=only_sure_numbers,
                        cover_path=cover_path,
                    )
                    with self.lock:
                        self.written_mem[it["path"]] = dict(written)
                    q = br.quality(pages)
                    ok_cnt += 1
                    self.last_result_dir = target_dir
                    if q["sure_pct"] is not None:
                        self.last_sure_pct = q["sure_pct"]
                    self.sum_mismatches = q.get("sum_mismatches", 0)
                    if q["sure_pct"] is not None:
                        badge = self.tr_ui("q_note_sure", default=f"{q['sure_pct']}% pewnych", pct=q["sure_pct"])
                        self._update_item(it["path"], status="done", note=badge, note_kind="sure", sure_pct=q["sure_pct"], unsure=q["unsure"])
                    else:
                        badge = self.tr_ui("q_note_digital", default="tekst cyfrowy")
                        self._update_item(it["path"], status="done", note=badge, note_kind="digital", unsure=q["unsure"])

                    sum_info = ""
                    if q.get("sum_checks"):
                        sum_info = kom(" | Sumy tabel: {ok}/{n} zgodnych", ok=q["sum_checks"] - q["sum_mismatches"], n=q["sum_checks"])
                    self.log(
                        kom(
                            "✅ {name} → zapisano ({formats}) w {dir} | Stron: {pages}, żółtych słów: {unsure}{sums}",
                            name=src.name, formats=_fmt_names(written), dir=target_dir, pages=q["pages"], unsure=q["unsure"], sums=sum_info,
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    self._update_item(it["path"], status="error", note=self.tr_ui("q_note_error", default="błąd"), note_kind="error")
                    self.log(kom("❌ BŁĄD ({name}): {exc}", name=src.name, exc=exc))

                dt_item = max(0.01, time.perf_counter() - t_item0)
                recent_times = [*recent_times[-9:], dt_item]
                rem_items = max(0, len(items) - (idx + 1))
                avg_item = sum(recent_times) / len(recent_times)
                with self.lock:
                    if rem_items > 0:
                        self.eta_text = kom("~{eta} (pozostało: {n}, z ost. {last})", eta=pb.format_eta(avg_item * rem_items), n=rem_items, last=len(recent_times))
                    else:
                        self.eta_text = ""
        finally:
            done_stage = self.tr_dialog("stage_done", default=f"Gotowe: {ok_cnt}/{len(items)} plików", ok=ok_cnt, total=len(items))
            with self.lock:
                self.busy = False
                self.pct = 100 if ok_cnt else 0
                self.stage = done_stage

    def get_review_words(self, path: str) -> list[dict[str, Any]]:
        src = Path(path)
        raw_pages = self.raw_pages_mem.get(path)
        if raw_pages is None and src.is_file():
            raw_pages = br.read_document(src, workers=br.default_workers(), apply_saved_fixes=False)
            self.raw_pages_mem[path] = raw_pages
        if not raw_pages:
            return []
        fixes = br.load_corrections(src)
        out: list[dict[str, Any]] = []
        for p_idx, p in enumerate(raw_pages):
            if not p.get("ocr"):
                continue
            p_vars = p.get("variants") or {}
            for w in p.get("words", ()):
                fid = br.word_fix_id(p_idx, w)
                if not w[5] or fid in fixes:
                    fx = fixes.get(fid)
                    pos_key = f"{round(float(w[0]), 1)}:{round(float(w[1]), 1)}"
                    v_list = p_vars.get(pos_key) or [w[4]]
                    spell_hints = tb.spell_suggestions_for_word(w[4], limit=4) if not w[5] else []
                    out.append({
                        "fix_id": fid,
                        "page": p_idx,
                        "bbox": [round(float(v), 2) for v in w[:4]],
                        "orig": w[4],
                        "variants": v_list,
                        "spell_hints": [h for h in spell_hints if h not in v_list],
                        "text": fx.get("text", w[4]) if fx else w[4],
                        "deleted": bool(fx.get("deleted")) if fx else False,
                        "fixed": fx is not None,
                    })
        return out

    def save_word_fix(self, path: str, fix_id: str, text: str, deleted: bool) -> dict[str, Any]:
        src = Path(path)
        fixes = br.load_corrections(src)
        fixes[fix_id] = {"text": text, "deleted": deleted}
        br.save_corrections(src, fixes)
        if path in self.raw_pages_mem:
            self.pages_mem[path] = br.apply_corrections(self.raw_pages_mem[path], fixes)
        return {"ok": True}

    def rebuild_with_fixes(self, cfg: dict[str, Any]) -> dict[str, Any]:
        path = str(cfg.get("path") or "")
        src = Path(path)
        if not src.is_file():
            return {"ok": False, "error": self.tr_dialog("err_src_missing", default="Plik źródłowy nie istnieje.")}
        raw_pages = self.raw_pages_mem.get(path) or br.read_document(src, workers=br.default_workers(), apply_saved_fixes=False)
        self.raw_pages_mem[path] = raw_pages
        fixes = br.load_corrections(src)
        pages = br.apply_corrections(raw_pages, fixes)
        self.pages_mem[path] = pages

        custom_out = str(cfg.get("out_dir") or "").strip()
        is_dropped = any(it["path"] == path and it.get("dropped") for it in self.queue)
        target_dir = Path(custom_out) if custom_out else ((br.HERE / "Wyniki") if is_dropped else src.parent)

        written = br.export_pages(
            src,
            pages,
            out_dir=target_dir,
            lang=str(cfg.get("lang") or "pol"),
            formats=cfg.get("formats") or ["przeszukiwalny", "czytelny", "docx", "epub", "md", "txt"],
            book_mode=bool(cfg.get("book_mode")),
            highlight_unsure=bool(cfg.get("highlight_unsure", True)),
            only_sure_numbers=bool(cfg.get("only_sure_numbers", False)),
            cover_path=str(cfg.get("cover_path") or "").strip() or None,
        )
        with self.lock:
            self.written_mem[path] = dict(written)
        q = br.quality(pages)
        self.last_result_dir = target_dir
        if q["sure_pct"] is not None:
            self.last_sure_pct = q["sure_pct"]
        pct_val = q["sure_pct"] if q["sure_pct"] is not None else 100
        self._update_item(path, unsure=q["unsure"], note=self.tr_ui("q_note_sure", default=f"{pct_val}% pewnych", pct=pct_val), note_kind="sure", sure_pct=pct_val)
        with self.lock:
            q_snap = [dict(x) for x in self.queue]
        return {"ok": True, "files": written, "unsure": q["unsure"], "queue": q_snap}

    def start_politico_job(self, cfg: dict[str, Any]) -> dict[str, Any]:
        err_other = self.tr_dialog("err_other_job", default="Inne zadanie już trwa.")
        with self.lock:
            if self.busy:
                return {"ok": False, "error": err_other}
            self.busy = True
            self.stop_ev.clear()
            self.pct = 2
            self.eta_text = kom("obliczanie z ostatnich 10 plików...")
            self.stage = kom("Łączenie z bazą Politico...")

        def run() -> None:
            try:
                stats = pb.read_politico_scans(
                    custom_path=cfg.get("path") or None,
                    unit_id=cfg.get("unit_id"),
                    limit=int(cfg.get("limit") or 100),
                    workers=int(cfg.get("workers") or br.default_workers()),
                    scope=str(cfg.get("scope") or "weak"),
                    stop=self.stop_ev,
                    log_cb=self.log,
                    progress_cb=lambda d, t, s: self._set_prog(int(100 * d / max(1, t)), s),
                    eta_cb=self._set_eta,
                )
                kept_info = kom(", zachowano wcześniejszych {n}", n=stats["kept_old"]) if stats.get("kept_old") else ""
                self.log(
                    kom(
                        "🏛️ Zakończono sesję Politico: odczytano {read}{kept}, nieczytelnych {unreadable}, błędów odczytu {errors}, pozostało {left}.",
                        read=stats["read"], kept=kept_info, unreadable=stats["unreadable"], errors=stats["errors"], left=stats["left"],
                    )
                )
            except Exception as exc:  # noqa: BLE001
                self.log(kom("❌ Błąd integracji Politico: {exc}", exc=exc))
            finally:
                with self.lock:
                    self.busy = False
                    self.pct = 100
                    self.stage = kom("Politico: zakończono")

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    def _set_eta(self, eta_text: str) -> None:
        with self.lock:
            self.eta_text = eta_text

    def start_politico_office_job(self, cfg: dict[str, Any]) -> dict[str, Any]:
        err_other = self.tr_dialog("err_other_job", default="Inne zadanie już trwa.")
        with self.lock:
            if self.busy:
                return {"ok": False, "error": err_other}
            self.busy = True
            self.stop_ev.clear()
            self.pct = 2
            self.eta_text = kom("odczyt plików Office...")
            self.stage = kom("Łączenie z bazą Politico (pliki Office)...")

        def run() -> None:
            try:
                stats = pb.read_politico_office(
                    custom_path=cfg.get("path") or None,
                    unit_id=cfg.get("unit_id"),
                    limit=int(cfg.get("limit") or 500),
                    stop=self.stop_ev,
                    log_cb=self.log,
                    progress_cb=lambda d, t, s: self._set_prog(int(100 * d / max(1, t)), s),
                    eta_cb=self._set_eta,
                )
                skip_info = kom(", bez konwertera {n}", n=stats["skipped_no_converter"]) if stats.get("skipped_no_converter") else ""
                self.log(
                    kom(
                        "📄 Zakończono odczyt plików Office: odczytano {read}{skipped}, błędów {errors}, pozostało {left}.",
                        read=stats["read"], skipped=skip_info, errors=stats["errors"], left=stats["left"],
                    )
                )
            except Exception as exc:  # noqa: BLE001
                self.log(kom("❌ Błąd odczytu plików Office Politico: {exc}", exc=exc))
            finally:
                with self.lock:
                    self.busy = False
                    self.pct = 100
                    self.stage = kom("Politico Office: zakończono")

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    def _set_prog(self, pct: int, stage: str) -> None:
        with self.lock:
            self.pct = pct
            self.stage = stage


# ============================================================ SERWER HTTP I MOST OKNA CHROMIUM / EDGE APP
def _make_handler(ctrl: ReaderController) -> type[BaseHTTPRequestHandler]:
    rendered_html = (
        HTML_UI_TEMPLATE.replace("__APP_VERSION__", br.VERSION)
        .replace("__ICON_SVG__", BOOK_READER_ICON_SVG)
        .replace("__DEFAULT_WORKERS__", str(br.default_workers()))
        .encode("utf-8")
    )
    svg_bytes = BOOK_READER_ICON_SVG.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return  # cisza w konsoli

        def _send_json(self, data: dict[str, Any], status: int = 200) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return {}

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            ctrl.last_ping = time.monotonic()
            ctrl.client_connected = True
            ctrl.close_requested_at = None

            if path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(rendered_html)))
                self.end_headers()
                self.wfile.write(rendered_html)
                return

            if path == "/favicon.svg":
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml")
                self.send_header("Content-Length", str(len(svg_bytes)))
                self.end_headers()
                self.wfile.write(svg_bytes)
                return

            if path == "/api/init":
                with ctrl.lock:
                    q_snap = [dict(x) for x in ctrl.queue]
                    cur_ui_lang = ctrl.ui_lang
                    was_saved = ctrl.ui_lang_saved
                self._send_json({
                    "version": br.VERSION,
                    "ui_lang": cur_ui_lang,
                    "ui_lang_saved": was_saved,
                    "ui_packs": load_all_lang_packs(),
                    "languages": br.available_languages(),
                    "lang_labels": tb.LANGUAGE_LABELS,
                    "downloadable_langs": list(tb.DOWNLOADABLE_LANGS),
                    "engine2": ds.available(),
                    "translator": tb.translator_status(),
                    "queue": q_snap,
                })
                return

            if path.startswith("/lang/") and path.endswith(".json"):
                code = Path(path).stem
                if code in SUPPORTED_UI_LANGS:
                    self._send_json(load_lang_pack(code))
                    return
                self.send_response(404)
                self.end_headers()
                return

            if path == "/api/status":
                qs = urllib.parse.parse_qs(parsed.query)
                since = int((qs.get("since") or ["0"])[0])
                bench_txt, has_bench = ctrl.latest_benchmark_info()
                with ctrl.lock:
                    new_logs = ctrl.logs[since:]
                    log_next = len(ctrl.logs)
                    q_snap = [dict(x) for x in ctrl.queue]
                    payload = {
                        "busy": ctrl.busy,
                        "pct": ctrl.pct,
                        "stage": ctrl.stage,
                        "logs": new_logs,
                        "log_next": log_next,
                        "queue": q_snap,
                        "last_sure_pct": ctrl.last_sure_pct,
                        "sum_mismatches": ctrl.sum_mismatches,
                        "eta_text": ctrl.eta_text,
                        "bench_text": bench_txt,
                        "has_bench_json": has_bench,
                    }
                self._send_json(payload)
                return

            if path == "/api/review/page_preview":
                qs = urllib.parse.parse_qs(parsed.query)
                doc_path = (qs.get("path") or [""])[0]
                p_idx = int((qs.get("page") or ["0"])[0])
                raw_pages = ctrl.raw_pages_mem.get(doc_path)
                meta = raw_pages[p_idx] if (raw_pages and 0 <= p_idx < len(raw_pages)) else {}
                try:
                    png = br.render_page_preview_png(doc_path, p_idx, meta)
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(png)))
                    self.end_headers()
                    self.wfile.write(png)
                except Exception:
                    self.send_response(404)
                    self.end_headers()
                return

            if path == "/api/review/crop":
                qs = urllib.parse.parse_qs(parsed.query)
                doc_path = (qs.get("path") or [""])[0]
                p_idx = int((qs.get("page") or ["0"])[0])
                bbox = [float((qs.get(k) or ["0"])[0]) for k in ("x0", "y0", "x1", "y1")]
                raw_pages = ctrl.raw_pages_mem.get(doc_path)
                meta = raw_pages[p_idx] if (raw_pages and 0 <= p_idx < len(raw_pages)) else {}
                try:
                    png = br.render_word_crop_png(doc_path, p_idx, bbox, meta)
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(png)))
                    self.end_headers()
                    self.wfile.write(png)
                except Exception:
                    self.send_response(404)
                    self.end_headers()
                return

            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            ctrl.last_ping = time.monotonic()

            if path == "/api/close":
                ctrl.close_requested_at = time.monotonic()
                self._send_json({"ok": True})
                return

            if path == "/api/drop_upload":
                qs = urllib.parse.parse_qs(parsed.query)
                raw_name = Path((qs.get("name") or ["skan.pdf"])[0]).name
                safe_name = re.sub(r'[<>:"/\\|?*]', "_", raw_name)
                length = int(self.headers.get("Content-Length") or 0)
                data = self.rfile.read(length) if length > 0 else b""
                drop_dir = br.CACHE / "upuszczone"
                drop_dir.mkdir(parents=True, exist_ok=True)
                dst = drop_dir / safe_name
                br._write_atomic(dst, data)
                q = ctrl.add_paths([dst], dropped=True)
                self._send_json({"ok": True, "queue": q})
                return

            body = self._read_json()

            if path == "/api/ui_lang":
                chosen = ctrl.set_ui_lang(str(body.get("lang") or ""))
                bench_txt, has_bench = ctrl.latest_benchmark_info()
                self._send_json({
                    "ok": True,
                    "ui_lang": chosen,
                    "pack": load_lang_pack(chosen),
                    "bench_text": bench_txt,
                    "has_bench_json": has_bench,
                })
                return

            if path == "/api/add_paths":
                q = ctrl.add_paths(body.get("paths") or [])
                self._send_json({"ok": True, "queue": q})
                return

            if path == "/api/dialog/files":
                ctrl.dialog_open = True
                try:
                    f_title = ctrl.tr_dialog("pick_files_title", default="Wybierz skany PDF, zdjęcia lub pliki Word/Excel")
                    f_main = ctrl.tr_dialog("pick_files_filter_main", default="Skany PDF, zdjęcia i Office")
                    f_all = ctrl.tr_dialog("pick_files_filter_all", default="Wszystkie pliki")
                    picked = win32_pick_files(
                        f_title,
                        f"{f_main}\0*.pdf;*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp;*.webp;*.doc;*.docx;*.rtf;*.xls;*.xlsx\0{f_all}\0*.*\0\0",
                        multi=True,
                    )
                finally:
                    ctrl.dialog_open = False
                    ctrl.last_ping = time.monotonic()
                q = ctrl.add_paths(picked) if picked else [dict(x) for x in ctrl.queue]
                self._send_json({"ok": True, "queue": q})
                return

            if path == "/api/review/vlm_hint":
                doc_path = str(body.get("path") or "")
                p_idx = int(body.get("page") or 0)
                bbox = body.get("bbox") or [0, 0, 50, 20]
                api_url = str(body.get("api_url") or "")
                lang_code = str(body.get("lang") or "pol")
                raw_pages = ctrl.raw_pages_mem.get(doc_path)
                meta = raw_pages[p_idx] if (raw_pages and 0 <= p_idx < len(raw_pages)) else {}
                try:
                    crop_png = br.render_word_crop_png(doc_path, p_idx, bbox, meta)
                    res = br.vlm_crop_hint(crop_png, api_url=api_url, lang=lang_code)
                    self._send_json(res)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": str(exc)})
                return

            if path == "/api/lang/download":
                code = str(body.get("code") or "").strip().lower()
                try:
                    saved = tb.download_tessdata_lang(code, br.HERE / "tessdata")
                    ctrl.log(ctrl.tr_dialog("log_downloaded_lang", default=f"🌐 Pobrano słownik języka OCR: {saved.name}", name=saved.name))
                    self._send_json({
                        "ok": True,
                        "code": code,
                        "path": str(saved),
                        "languages": br.available_languages(),
                    })
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": str(exc)})
                return

            if path == "/api/translator/status":
                self._send_json(tb.translator_status(body.get("path") or None))
                return

            if path == "/api/translator/launch":
                custom_p = body.get("path") or None
                files_to_send: list[str] = []
                with ctrl.lock:
                    w_mem = dict(ctrl.written_mem)
                    q_done = [it["path"] for it in ctrl.queue if it.get("status") == "done"]
                for src_p in q_done:
                    if src_p in w_mem:
                        files_to_send.extend(tb.pick_best_files_for_translation(w_mem[src_p]))
                res = tb.launch_book_translator(files=files_to_send, custom_path=custom_p)
                if res.get("ok"):
                    names = ", ".join(Path(f).name for f in res.get("files", ())) or kom("pusta kolejka")
                    ctrl.log(kom("🌐 Przekazano do AC PRO - Hybrid AI Book Translator: {names}", names=names))
                self._send_json(res)
                return

            if path == "/api/translator/launch_aiocr":
                res = tb.launch_aiocr_illustrations(body.get("path") or None)
                if res.get("ok"):
                    ctrl.log(kom("🖼️ Uruchomiono AIOCR Translator (tłumaczenie napisów na ilustracjach)."))
                self._send_json(res)
                return

            if path == "/api/dialog/cover":
                ctrl.dialog_open = True
                try:
                    c_title = ctrl.tr_dialog("pick_cover_title", default="Wybierz obrazek okładki EPUB")
                    c_filter = ctrl.tr_dialog("pick_cover_filter", default="Obrazy i PDF")
                    picked = win32_pick_files(
                        c_title,
                        f"{c_filter}\0*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.pdf\0\0",
                        multi=False,
                    )
                finally:
                    ctrl.dialog_open = False
                    ctrl.last_ping = time.monotonic()
                p_str = picked[0] if picked else ""
                self._send_json({"ok": True, "path": p_str, "name": Path(p_str).name if p_str else ""})
                return

            if path == "/api/dialog/folder":
                purpose = body.get("purpose") or "input"
                titles = {
                    "input": ctrl.tr_dialog("pick_folder_input", default="Wybierz folder ze skanami PDF / zdjęciami"),
                    "output": ctrl.tr_dialog("pick_folder_output", default="Wybierz folder docelowy na wygenerowane pliki"),
                    "politico": ctrl.tr_dialog("pick_folder_politico", default="Wskaż folder programu Aquarius Codex Politico"),
                }
                ctrl.dialog_open = True
                try:
                    folder = win32_pick_folder(titles.get(purpose, ctrl.tr_dialog("pick_folder_default", default="Wybierz folder")))
                finally:
                    ctrl.dialog_open = False
                    ctrl.last_ping = time.monotonic()
                if purpose == "input" and folder:
                    q = ctrl.add_paths([folder])
                    self._send_json({"ok": True, "path": folder, "queue": q})
                else:
                    if purpose == "output" and folder:
                        ctrl.out_dir = folder
                        ctrl.last_result_dir = Path(folder)
                    self._send_json({"ok": True, "path": folder})
                return

            if path == "/api/queue/remove":
                self._send_json({"ok": True, "queue": ctrl.remove_path(str(body.get("path") or ""))})
                return

            if path == "/api/queue/clear":
                self._send_json({"ok": True, "queue": ctrl.clear_queue()})
                return

            if path == "/api/set_outdir":
                ctrl.out_dir = str(body.get("path") or "")
                self._send_json({"ok": True})
                return

            if path == "/api/start":
                self._send_json(ctrl.start_batch(body))
                return

            if path == "/api/stop":
                ctrl.stop_ev.set()
                ctrl.log(ctrl.tr_dialog("stage_stopping", default="⏳ Zatrzymywanie po bieżącej stronie..."))
                self._send_json({"ok": True})
                return

            if path == "/api/review/words":
                self._send_json({"ok": True, "words": ctrl.get_review_words(str(body.get("path") or ""))})
                return

            if path == "/api/review/fix":
                self._send_json(
                    ctrl.save_word_fix(
                        str(body.get("path") or ""),
                        str(body.get("fix_id") or ""),
                        str(body.get("text") or ""),
                        bool(body.get("deleted")),
                    )
                )
                return

            if path == "/api/review/rebuild":
                self._send_json(ctrl.rebuild_with_fixes(body))
                return

            if path == "/api/politico/status":
                self._send_json(pb.politico_status(body.get("path") or None))
                return

            if path == "/api/politico/read_scans":
                self._send_json(ctrl.start_politico_job(body))
                return

            if path == "/api/politico/read_office":
                self._send_json(ctrl.start_politico_office_job(body))
                return

            if path == "/api/politico/launch":
                self._send_json(pb.launch_politico(body.get("path") or None))
                return

            if path == "/api/open_folder":
                kind = body.get("kind")
                if kind == "logs":
                    target = ctrl.logs_dir
                elif kind == "plan":
                    plan_f = br.HERE / "PLAN_ROZBUDOWY.md"
                    target = plan_f if plan_f.is_file() else br.HERE
                else:
                    target = Path(ctrl.out_dir) if ctrl.out_dir else ctrl.last_result_dir
                try:
                    if sys.platform == "win32":
                        os.startfile(str(target))  # type: ignore[attr-defined]
                except OSError:
                    pass
                self._send_json({"ok": True, "target": str(target)})
                return

            if path == "/api/clipboard":
                txt = str(body.get("text") or "")
                if sys.platform == "win32":
                    try:
                        p = subprocess.Popen(["clip"], stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
                        p.communicate(input=txt.encode("utf-16le"))
                    except OSError:
                        pass
                self._send_json({"ok": True})
                return

            self._send_json({"ok": False, "error": "Unknown endpoint"}, status=404)

    return Handler


def _find_app_browser() -> str | None:
    """Szuka przegladarki Chromium/Edge obslugujacej bezramkowy tryb okienkowy --app=..."""
    candidates = [
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Microsoft\Edge\Application\msedge.exe"),
        shutil.which("msedge") or "",
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Google\Chrome\Application\chrome.exe"),
        shutil.which("chrome") or "",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def _try_reuse_running_instance(initial_paths: list[str]) -> bool:
    """Jesli okno Book Readera juz dziala, przekazuje mu nowe pliki zamiast mnozyc procesy."""
    inst_file = br.CACHE / "gui_instance.json"
    if not inst_file.is_file():
        return False
    try:
        meta = json.loads(inst_file.read_text(encoding="utf-8"))
        port = int(meta["port"])
        url = f"http://127.0.0.1:{port}"
        req = urllib.request.Request(
            f"{url}/api/add_paths",
            data=json.dumps({"paths": initial_paths}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=0.6) as resp:
            if resp.status == 200:
                if not initial_paths:
                    browser = _find_app_browser()
                    if browser:
                        subprocess.Popen([browser, f"--app={url}", "--window-size=1220,850"])
                    else:
                        webbrowser.open(url)
                return True
    except Exception:
        pass
    return False


def run_gui(initial_paths: list[str] | None = None) -> int:
    paths = [p for p in (initial_paths or []) if p and not p.startswith("-")]
    if _try_reuse_running_instance(paths):
        return 0

    ctrl = ReaderController(paths)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()

    server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(ctrl))
    url = f"http://127.0.0.1:{port}"

    inst_file = br.CACHE / "gui_instance.json"
    try:
        br._write_atomic(inst_file, json.dumps({"port": port, "pid": os.getpid()}).encode("utf-8"))
    except Exception:
        pass

    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    browser = _find_app_browser()
    if browser:
        subprocess.Popen([browser, f"--app={url}", "--window-size=1220,850", "--disable-extensions"])
    else:
        webbrowser.open(url)

    # Petla zycia okna: zamyka serwer po zamknieciu okna przez uzytkownika
    boot_time = time.monotonic()
    try:
        while True:
            time.sleep(0.5)
            now = time.monotonic()
            if ctrl.busy or ctrl.dialog_open:
                ctrl.last_ping = now
                continue
            if ctrl.close_requested_at is not None and (now - ctrl.close_requested_at) >= 1.6:
                break
            if ctrl.client_connected and (now - ctrl.last_ping) > 30.0:
                break
            if not ctrl.client_connected and (now - boot_time) > 45.0:
                break
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        try:
            if inst_file.is_file():
                inst_file.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    raise SystemExit(run_gui(sys.argv[1:]))
