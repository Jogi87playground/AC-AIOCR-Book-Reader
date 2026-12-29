# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
AC AIOCR Book Reader v2.0 — Eksportery wieloformatowe (PDF Książka + Zakładki TOC, EPUB 3, Markdown, TXT).

Wzorce trybu książki zaadaptowane z Aquarius Codex PRO (acx_core):
  - epub_builder.py   : struktura pakietu EPUB 3 (mimetype, container.xml, content.opf, nav.xhtml, toc.ncx, podział rozdziałów, _to_xhtml_safe),
  - layout_cleaner.py : wykrywanie i usuwanie żywej paginy (running headers), samotnych numerów stron oraz sklejanie akapitów między stronami,
  - toc_builder.py    : rozpoznawanie nagłówków rozdziałów i limit bezpiecznika CHAPTER_START_MAX.

Moduł używa wyłącznie biblioteki standardowej Pythona + PyMuPDF + numpy (0 dodatkowych zależności w pliku .exe).
"""

from __future__ import annotations

import base64
import html as html_lib
import io
import re
import uuid
import xml.parsers.expat as xml_expat
import zipfile
from collections import Counter
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np
import pymupdf

import book_reader as br

CHAPTER_START_MAX = 150

# Usuwanie niewidocznych znaków sterujących z OCR psujących czytniki EPUB 3 i dokumenty OpenXML (z AC PRO v2.1.1)
_XML_INVALID_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")

# Wielojęzyczne rozpoznawanie rozdziałów (PL, EN, DE, FR, ES, IT, PT, CS, SK, UK, RU) pod kątem tłumaczeń książek
_CHAPTER_LVL1_RE = re.compile(
    r"^(?:"
    r"ROZDZIAŁ|Rozdział|CZĘŚĆ|Część|KSIĘGA|Księga|TOM|Tom|PROLOG|Prolog|EPILOG|Epilog|WSTĘP|Wstęp|ZAKOŃCZENIE|Zakończenie"
    r"|CHAPTER|Chapter|PART|Part|BOOK|Book|VOLUME|Volume|PROLOGUE|Prologue|EPILOGUE|Epilogue|INTRODUCTION|Introduction"
    r"|KAPITEL|Kapitel|TEIL|Teil|BUCH|Buch|EINLEITUNG|Einleitung"
    r"|CHAPITRE|Chapitre|PARTIE|Partie|LIVRE|Livre"
    r"|CAPÍTULO|Capítulo|CAPITULO|Capitulo|CAPITOLO|Capitolo|PARTE|Parte|LIBRO|Libro|PRÓLOGO|Prólogo"
    r"|KAPITOLA|Kapitola|ČÁST|Část|ÚVOD|Úvod"
    r"|РОЗДІЛ|Розділ|ЧАСТИНА|Частина|ГЛАВА|Глава|ЧАСТЬ|Часть|КНИГА|Книга|ТОМ|Том|ВСТУП|Вступ|ВВЕДЕНИЕ|Введение"
    r")\b"
    r"|^[IVXLCDM]{1,6}[.)]\s+[A-ZŻŹĆĄŚĘŁÓŃÄÖÜÉÈÊÀÁÍÓÚČŘŠŽА-ЯІЇЄҐ]",
)
_SECTION_LVL2_RE = re.compile(
    r"^(?:Art\.|§|Sec\.|Section)\s*\d+[a-z]?(?:[.)]|\b)"
    r"|^\d{1,2}\.\d{1,2}\.?\s+[A-ZŻŹĆĄŚĘŁÓŃÄÖÜÉÈÊÀÁÍÓÚČŘŠŽА-ЯІЇЄҐ]",
)
_PAGE_NUM_ONLY_RE = re.compile(
    r"^\s*(?:[-–—•·\[\(]?\s*(?:str\.|strona|page|p\.|s\.|seite|pág\.)?\s*\d{1,4}\s*[-–—•·\]\)]?|[ivxlcdm]{1,6})\s*$",
    re.IGNORECASE,
)
_FOOTNOTE_START_RE = re.compile(r"^(?:\[\d{1,3}\]|\d{1,2}\)|[*†‡¹²³⁴⁵⁶⁷⁸⁹])\s*\S")

_TOC_HEADINGS: dict[str, str] = {
    "pl": "Spis treści",
    "en": "Table of Contents",
    "de": "Inhaltsverzeichnis",
    "fr": "Table des matières",
    "es": "Índice",
    "it": "Indice",
    "pt": "Índice",
    "cs": "Obsah",
    "sk": "Obsah",
    "uk": "Зміст",
    "ru": "Содержание",
}


def strip_xml_ctrl(text: str) -> str:
    """Usuwa znaki sterujące spoza zakresu dozwolonego w XML 1.0 / XHTML / OpenXML."""
    return _XML_INVALID_CTRL_RE.sub("", text or "")


def validate_xml_bytes(data: bytes) -> bool:
    """Sprawdza poprawność składniową XML za pomocą wbudowanego parsera expat (wzorzec z AC PRO v2.1.1)."""
    parser = xml_expat.ParserCreate()
    parser.Parse(data, True)
    return True


def toc_heading_for_lang(iso_lang: str) -> str:
    base = (iso_lang or "pl").split("-", 1)[0].lower()
    return _TOC_HEADINGS.get(base, "Table of Contents" if base != "pl" else "Spis treści")


def _norm_header(text: str) -> str:
    t = re.sub(r"^\s*\d{1,4}\s*[-–—|·]?\s*|\s*[-–—|·]?\s*\d{1,4}\s*$", "", text.strip())
    t = re.sub(r"\s+", " ", t).strip(" .,-–—|")
    return t.casefold()


def detect_running_headers(pages: list[dict[str, Any]]) -> set[str]:
    """Znajduje powtarzajace sie zywe paginy na gorze i dole stron (od 4 stron wzwyz)."""
    if len(pages) < 4:
        return set()
    candidates: Counter[str] = Counter()
    for p in pages:
        words = p.get("words", ())
        if not words:
            continue
        _, h = p.get("size", (595.0, 842.0))
        lines = br.page_lines(words)
        if not lines:
            continue
        edge_lines = []
        if lines[0][0][1] <= 0.12 * h:
            edge_lines.append(lines[0])
        if len(lines) > 1 and lines[-1][-1][3] >= 0.88 * h:
            edge_lines.append(lines[-1])
        seen_on_page: set[str] = set()
        for ln in edge_lines:
            raw = " ".join(w[4] for w in ln).strip()
            if len(raw) > 95 or _CHAPTER_LVL1_RE.match(raw):
                continue
            norm = _norm_header(raw)
            if 3 <= len(norm) <= 85 and not norm.isdigit():
                seen_on_page.add(norm)
        for norm in seen_on_page:
            candidates[norm] += 1

    min_hits = max(3, int(len(pages) * 0.30))
    confirmed = {txt for txt, cnt in candidates.items() if cnt >= min_hits}
    return confirmed


def _is_furniture_line(line: list[Any], page_h: float, header_refs: set[str]) -> bool:
    """Czy wiersz na skraju strony to numer strony albo zywa pagina."""
    y0, y1 = min(w[1] for w in line), max(w[3] for w in line)
    if not (y0 <= 0.115 * page_h or y1 >= 0.885 * page_h):
        return False
    raw = " ".join(w[4] for w in line).strip()
    if not raw:
        return True
    if _PAGE_NUM_ONLY_RE.match(raw):
        return True
    if len(raw) > 100 or _CHAPTER_LVL1_RE.match(raw):
        return False
    norm = _norm_header(raw)
    if not norm:
        return True
    if norm in header_refs:
        return True
    return any(SequenceMatcher(None, norm, ref).ratio() >= 0.84 for ref in header_refs)


def clean_book_words(page: dict[str, Any], header_refs: set[str]) -> list[Any]:
    """Usuwa zywa pagine i numery stron ze skrajow strony w trybie ksiazki."""
    words = page.get("words", ())
    if not words:
        return []
    _, h = page.get("size", (595.0, 842.0))
    lines = br.page_lines(words)
    if len(lines) <= 2:
        return [list(w) for w in words]
    kept: list[Any] = []
    for idx, ln in enumerate(lines):
        if idx in (0, len(lines) - 1) and _is_furniture_line(ln, h, header_refs):
            continue
        kept.extend(list(w) for w in ln)
    return kept


def _detect_scan_illustration_boxes(
    page: pymupdf.Page,
    p_meta: dict[str, Any],
    work_rect: pymupdf.Rect,
) -> list[tuple[float, float, float, float]]:
    """
    Wykrywa obszary ilustracji, wykresów i rycin bezpośrednio na pełnostronicowym skanie PDF (w czystym numpy).
    Gdy strona PDF jest pojedynczym zeskanowanym obrazem całej kartki, page.get_image_info() zwraca tylko
    1 obraz o pokryciu ~100%, przez co zwykła ekstrakcja obiektów PDF pomijałaby ryciny w skanowanych książkach.
    """
    if not p_meta.get("ocr") or p_meta.get("is_map"):
        return []
    words = p_meta.get("words", ())
    grid = p_meta.get("table_grid")
    lines = br.page_lines(words)
    if br.is_table(lines, grid=grid):
        return []

    angle = float(p_meta.get("angle", 0.0))
    pw, ph = p_meta.get("size", (work_rect.width, work_rect.height))
    if pw < 140 or ph < 140:
        return []

    # Render w skali ~1 px = 1 pt (już w układzie wyprostowanej strony, zgodnym ze współrzędnymi words)
    m = pymupdf.Matrix(1.0, 1.0).prerotate(angle)
    pix = page.get_pixmap(matrix=m, colorspace=pymupdf.csGRAY, alpha=False, clip=work_rect)
    H, W = pix.h, pix.w
    if H < 120 or W < 120:
        return []
    gray = np.frombuffer(pix.samples, np.uint8).reshape(H, pix.stride)[:, :W].copy()
    paper = float(np.percentile(gray, 82))
    ink = gray < max(45.0, paper - 32.0)

    # 1. Wycinamy zewnętrzne 4,5% marginesów (ramki skanera, cień grzbietu, dziurkacz)
    mx, my = max(4, int(W * 0.045)), max(4, int(H * 0.045))
    ink[:my, :] = False
    ink[H - my :, :] = False
    ink[:, :mx] = False
    ink[:, W - mx :] = False

    # 2. Maskujemy rozpoznane wiersze tekstu oraz tabele
    text_mask = np.zeros((H, W), dtype=bool)
    for tb in p_meta.get("tables", ()):
        bx = tb.get("bbox")
        if bx and len(bx) == 4:
            tx0, ty0 = max(0, int(bx[0]) - 12), max(0, int(bx[1]) - 12)
            tx1, ty1 = min(W, int(bx[2]) + 12), min(H, int(bx[3]) + 12)
            ink[ty0:ty1, tx0:tx1] = False
            text_mask[ty0:ty1, tx0:tx1] = True

    for ln in lines:
        sure_cnt = sum(1 for w in ln if w[5])
        is_prose_line = len(ln) >= 3 or sure_cnt >= 2 or (len(ln) >= 1 and sure_cnt == len(ln))
        for idx_w, w in enumerate(ln):
            pad_x = 9 if (w[5] or is_prose_line) else 3
            pad_y = 6 if (w[5] or is_prose_line) else 2
            x0, y0 = max(0, int(w[0]) - pad_x), max(0, int(w[1]) - pad_y)
            x1, y1 = min(W, int(w[2]) + pad_x), min(H, int(w[3]) + pad_y)
            ink[y0:y1, x0:x1] = False
            if w[5] or is_prose_line:
                text_mask[y0:y1, x0:x1] = True
            if is_prose_line and idx_w + 1 < len(ln) and (ln[idx_w + 1][0] - w[2]) < 42:
                gx0, gx1 = max(0, int(w[2])), min(W, int(ln[idx_w + 1][0]))
                ink[y0:y1, gx0:gx1] = False
                text_mask[y0:y1, gx0:gx1] = True

    if int(ink.sum()) < int(0.004 * W * H):
        return []

    # 3. Kafelkowanie 8x8 pt łączy sąsiednie kreski rysunku / zdjęcia w spójny blok ilustracji
    tile = 8
    gh, gw = H // tile, W // tile
    if gh < 10 or gw < 10:
        return []
    cropped_ink = ink[: gh * tile, : gw * tile].reshape(gh, tile, gw, tile)
    grid_active = cropped_ink.mean(axis=(1, 3)) >= 0.075

    # Dylatacja o 1 kafelek (8 pt), aby scalić elementy jednego schematu lub fotografii
    dil = grid_active.copy()
    dil[1:, :] |= grid_active[:-1, :]
    dil[:-1, :] |= grid_active[1:, :]
    dil[:, 1:] |= grid_active[:, :-1]
    dil[:, :-1] |= grid_active[:, 1:]

    # 8-spójne składowe na małej siatce (gh x gw <= ~120 x 90)
    visited = np.zeros_like(dil, dtype=bool)
    boxes: list[tuple[float, float, float, float]] = []
    page_area = float(W * H)

    for r0 in range(gh):
        for c0 in range(gw):
            if not dil[r0, c0] or visited[r0, c0]:
                continue
            stack = [(r0, c0)]
            visited[r0, c0] = True
            min_r = max_r = r0
            min_c = max_c = c0
            active_tiles = 0
            while stack:
                cr, cc = stack.pop()
                if grid_active[cr, cc]:
                    active_tiles += 1
                    min_r, max_r = min(min_r, cr), max(max_r, cr)
                    min_c, max_c = min(min_c, cc), max(max_c, cc)
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        nr, nc = cr + dr, cc + dc
                        if 0 <= nr < gh and 0 <= nc < gw and dil[nr, nc] and not visited[nr, nc]:
                            visited[nr, nc] = True
                            stack.append((nr, nc))

            if active_tiles < 8:
                continue
            x0 = max(float(mx), float(min_c * tile - 4))
            y0 = max(float(my), float(min_r * tile - 4))
            x1 = min(float(W - mx), float((max_c + 1) * tile + 4))
            y1 = min(float(H - my), float((max_r + 1) * tile + 4))
            bw, bh = x1 - x0, y1 - y0
            if bw < 92.0 or bh < 72.0:
                continue
            # Odrzucamy wąskie poziome/pionowe linie rozdzielające
            if bw / max(1.0, bh) > 8.5 or bh / max(1.0, bw) > 8.5:
                continue
            area = bw * bh
            share = area / max(1.0, page_area)
            if share < 0.042 or share >= 0.76:
                continue
            ix0, iy0, ix1, iy1 = int(x0), int(y0), int(x1), int(y1)
            prose_ratio = float(text_mask[iy0:iy1, ix0:ix1].mean())
            vis_ratio = float(ink[iy0:iy1, ix0:ix1].mean())
            if prose_ratio > 0.22 or vis_ratio < 0.038:
                continue
            boxes.append((round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)))

    boxes.sort(key=lambda b: (b[1], b[0]))
    return boxes


def extract_page_figures(source: str | Path | bytes | None, pages: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    """
    Wyodrębnia ilustracje zarówno z dokumentów hybrydowych/cyfrowych PDF (osobne obiekty graficzne),
    jak i z pełnostronicowych skanów PDF (detekcja obszarów graficznych poza tekstem OCR w czystym numpy).
    """
    if source is None:
        return {}
    out: dict[int, list[dict[str, Any]]] = {}
    try:
        with br._open(source) as doc:
            for p_idx, p_meta in enumerate(pages):
                src_idx = int(p_meta.get("source_page", p_idx))
                if src_idx < 0 or src_idx >= len(doc):
                    continue
                page = doc[src_idx]
                clip_raw = p_meta.get("source_clip")
                work_rect = pymupdf.Rect(*clip_raw) if clip_raw else page.rect
                fig_num = 0
                for info in page.get_image_info():
                    bbox = pymupdf.Rect(info["bbox"]) & work_rect
                    if bbox.is_empty or bbox.width < 48 or bbox.height < 48:
                        continue
                    share = abs(bbox.get_area()) / max(1.0, abs(work_rect.get_area()))
                    # Pomijamy pelnostronicowy skan (>= 0.72) oraz malenkie ikony (< 0.025)
                    if share < 0.025 or share >= 0.72:
                        continue
                    rel_y0 = bbox.y0 - work_rect.y0
                    fig_num += 1
                    zoom = min(2.0, 1400.0 / max(bbox.width, bbox.height))
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=bbox, alpha=False)
                    out.setdefault(p_idx, []).append({
                        "name": f"fig_p{p_idx + 1:03d}_{fig_num}.png",
                        "y0": float(rel_y0),
                        "png": pix.tobytes("png"),
                        "width": pix.w,
                        "height": pix.h,
                    })

                # Jezeli strona jest pelnostronicowym skanem (brak osobnych obiektow graficznych < 0.72),
                # wykrywamy ryciny / zdjecia / wykresy bezposrednio na obrazie skanu
                if fig_num == 0 and p_meta.get("ocr"):
                    angle = float(p_meta.get("angle", 0.0))
                    scan_boxes = _detect_scan_illustration_boxes(page, p_meta, work_rect)
                    if scan_boxes:
                        # Renderujemy wyprostowana strone w 180 DPI i wycinamy wykryte ryciny
                        hi_zoom = min(180.0 / 72.0, 2200.0 / max(1.0, work_rect.width, work_rect.height))
                        hi_pix = page.get_pixmap(
                            matrix=pymupdf.Matrix(hi_zoom, hi_zoom).prerotate(angle),
                            colorspace=pymupdf.csRGB,
                            alpha=False,
                            clip=work_rect,
                        )
                        rgb = (
                            np.frombuffer(hi_pix.samples, np.uint8)
                            .reshape(hi_pix.h, hi_pix.stride)[:, : hi_pix.w * 3]
                            .reshape(hi_pix.h, hi_pix.w, 3)
                        )
                        for bx0, by0, bx1, by1 in scan_boxes:
                            px0 = max(0, int(round(bx0 * hi_zoom)))
                            py0 = max(0, int(round(by0 * hi_zoom)))
                            px1 = min(hi_pix.w, int(round(bx1 * hi_zoom)))
                            py1 = min(hi_pix.h, int(round(by1 * hi_zoom)))
                            if px1 - px0 < 64 or py1 - py0 < 48:
                                continue
                            crop_arr = np.ascontiguousarray(rgb[py0:py1, px0:px1, :])
                            sub_pix = pymupdf.Pixmap(pymupdf.csRGB, px1 - px0, py1 - py0, crop_arr.tobytes(), False)
                            fig_num += 1
                            out.setdefault(p_idx, []).append({
                                "name": f"fig_p{p_idx + 1:03d}_{fig_num}.png",
                                "y0": float(by0),
                                "png": sub_pix.tobytes("png"),
                                "width": sub_pix.w,
                                "height": sub_pix.h,
                            })
    except Exception:
        return {}
    return out


def render_auto_cover_png(source: str | Path | bytes | None, cover_path: str | Path | None = None) -> bytes | None:
    """Tworzy obrazek PNG okladki z podanego pliku albo z 1. strony dokumentu."""
    target = Path(cover_path) if cover_path and Path(cover_path).is_file() else source
    if target is None:
        return None
    try:
        with br._open(target) as doc:
            if not len(doc):
                return None
            p0 = doc[0]
            scale = min(2.2, 1400.0 / max(1.0, p0.rect.width, p0.rect.height))
            pix = p0.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)
            return pix.tobytes("png")
    except Exception:
        return None


def _classify_heading(para: dict[str, Any], text: str) -> int | None:
    """Zwraca poziom naglowka (1 lub 2) albo None dla zwyklego akapitu."""
    clean = text.strip()
    if not clean or len(clean) > 130:
        return None
    if _CHAPTER_LVL1_RE.match(clean):
        return 1
    if _SECTION_LVL2_RE.match(clean) and len(clean) <= 105:
        return 2
    med_size = median(para["sizes"]) if para.get("sizes") else 1.0
    word_cnt = len(para.get("words", ()))
    if med_size >= 1.38 and word_cnt <= 16 and not clean.endswith((",", ";")):
        return 1
    if med_size >= 1.24 and word_cnt <= 14 and not clean.endswith((".", ",", ";")):
        return 2
    return None


def _is_footnote_para(para: dict[str, Any], text: str, page_h: float) -> bool:
    if para.get("y0", 0.0) < 0.74 * page_h:
        return False
    med_size = median(para["sizes"]) if para.get("sizes") else 1.0
    if _FOOTNOTE_START_RE.match(text.strip()) and med_size <= 1.02:
        return True
    return med_size <= 0.82 and len(para.get("words", ())) >= 3


def build_document_blocks(
    pages: list[dict[str, Any]],
    *,
    book_mode: bool = False,
    only_sure_numbers: bool = False,
    source: str | Path | bytes | None = None,
) -> tuple[list[dict[str, Any]], list[tuple[int, str, str, int]]]:
    """
    Przetwarza strony na uporzadkowana liste blokow:
      heading, paragraph, table, footnote, figure, page_marker
    oraz spis tresci: [(poziom, tytul, anchor_id, strona_1based), ...].
    """
    header_refs = detect_running_headers(pages) if book_mode else set()
    figures_by_page = extract_page_figures(source, pages) if book_mode else {}

    # 1. Przygotowanie stron: maskowanie liczb, czyszczenie paginy, wykrywanie tabel lub akapitow
    page_items: list[tuple[int, str, Any, float]] = []
    prose_run: list[tuple[int, list[dict[str, Any]], float]] = []

    def flush_prose() -> None:
        if not prose_run:
            return
        joined = br.join_pages([paras for _, paras, _ in prose_run])
        for (p_idx, _, p_h), paras in zip(prose_run, joined, strict=True):
            page_items.append((p_idx, "prose", paras, p_h))
        prose_run.clear()

    for p_idx, raw_page in enumerate(pages):
        words = [list(w) for w in raw_page.get("words", ())]
        grid = raw_page.get("table_grid")
        if only_sure_numbers and raw_page.get("ocr"):
            words = br.mask_numbers(words, grid=grid)
        if book_mode:
            words = clean_book_words({**raw_page, "words": words}, header_refs)
        _, p_h = raw_page.get("size", (595.0, 842.0))
        lines = br.page_lines(words)
        if br.is_table(lines, grid=grid):
            flush_prose()
            tables = br.extract_page_tables(words, grid=grid)
            page_items.append((p_idx, "table", (tables, words, grid), p_h))
        else:
            prose_run.append((p_idx, br.paragraphs(words), p_h))
    flush_prose()

    # 2. Budowa blokow i spisu tresci TOC
    blocks: list[dict[str, Any]] = []
    toc: list[tuple[int, str, str, int]] = []
    heading_seq = 0

    for p_idx, kind, payload, p_h in page_items:
        p_num = p_idx + 1
        if not book_mode:
            blocks.append({"type": "page_marker", "page": p_num})

        figs = sorted(figures_by_page.get(p_idx, ()), key=lambda f: f["y0"])
        fig_cursor = 0

        if kind == "table":
            tables, fallback_words, grid = payload
            for f in figs:
                blocks.append({"type": "figure", "page": p_num, **f})
            if tables:
                t_y0 = min(tb["bbox"][1] for tb in tables)
                t_y1 = max(tb["bbox"][3] for tb in tables)
                pre_words = [w for w in fallback_words if (w[1] + w[3]) / 2.0 < t_y0 - 5.0] if grid else []
                post_words = [w for w in fallback_words if (w[1] + w[3]) / 2.0 > t_y1 + 5.0] if grid else []
                for para in br.paragraphs(pre_words):
                    if para.get("words"):
                        dehyph = br._dehyphen(para["words"])
                        plain = " ".join(t for t, _ in dehyph).strip()
                        if plain:
                            blocks.append({
                                "type": "paragraph",
                                "centred": bool(para.get("centred")),
                                "tokens": dehyph,
                                "text": plain,
                                "page": p_num,
                            })
                for tb in tables:
                    blocks.append({"type": "table", "page": p_num, "table": tb})
                for para in br.paragraphs(post_words):
                    if para.get("words"):
                        dehyph = br._dehyphen(para["words"])
                        plain = " ".join(t for t, _ in dehyph).strip()
                        if plain:
                            blocks.append({
                                "type": "paragraph",
                                "centred": bool(para.get("centred")),
                                "tokens": dehyph,
                                "text": plain,
                                "page": p_num,
                            })
            else:
                blocks.append({"type": "pre", "page": p_num, "text": br.layout_text(fallback_words, grid=grid)})
            continue

        paras: list[dict[str, Any]] = payload
        for para in paras:
            if not para.get("words"):
                continue
            p_y0 = float(para.get("y0", 0.0))
            while fig_cursor < len(figs) and figs[fig_cursor]["y0"] <= p_y0:
                blocks.append({"type": "figure", "page": p_num, **figs[fig_cursor]})
                fig_cursor += 1

            dehyph = br._dehyphen(para["words"])
            plain = " ".join(t for t, _ in dehyph).strip()
            if not plain:
                continue

            if book_mode and _is_footnote_para(para, plain, p_h):
                blocks.append({"type": "footnote", "page": p_num, "tokens": dehyph, "text": plain})
                continue

            lvl = _classify_heading(para, plain)
            if lvl is not None:
                heading_seq += 1
                anchor = f"sec-{heading_seq:03d}"
                toc.append((lvl, plain[:110], anchor, p_num))
                blocks.append({
                    "type": "heading",
                    "level": lvl,
                    "anchor": anchor,
                    "title": plain,
                    "tokens": dehyph,
                    "page": p_num,
                })
            else:
                blocks.append({
                    "type": "paragraph",
                    "centred": bool(para.get("centred")),
                    "tokens": dehyph,
                    "text": plain,
                    "page": p_num,
                })

        while fig_cursor < len(figs):
            blocks.append({"type": "figure", "page": p_num, **figs[fig_cursor]})
            fig_cursor += 1

    # Bezpiecznik z epub_builder.py: zbyt wiele "rozdzialow" poz. 1 zmieniamy na poziom 2, zeby nie ciac na setki stron
    lvl1_count = sum(1 for lvl, _, _, _ in toc if lvl == 1)
    if lvl1_count > CHAPTER_START_MAX:
        toc = [(2 if lvl == 1 else lvl, ti, anc, pg) for lvl, ti, anc, pg in toc]
        for b in blocks:
            if b["type"] == "heading" and b["level"] == 1:
                b["level"] = 2

    return blocks, toc


def extract_pdf_outline(pages: list[dict[str, Any]], max_page: int) -> list[list[Any]]:
    """Zakladki PDF Outline [[level, title, page_1based], ...] dla searchable_pdf."""
    _, toc = build_document_blocks(pages, book_mode=True)
    if not toc:
        return []
    outline: list[list[Any]] = []
    # PyMuPDF wymaga, by pierwszy wpis zakladek mial poziom 1 i przyrost poziomu <= 1
    prev_lvl = 0
    for lvl, title, _anc, p_idx_1 in toc:
        src_page = int(pages[min(len(pages) - 1, max(0, p_idx_1 - 1))].get("source_page", p_idx_1 - 1)) + 1
        src_page = max(1, min(max_page, src_page))
        eff_lvl = 1 if not outline else min(lvl, prev_lvl + 1)
        outline.append([eff_lvl, title, src_page])
        prev_lvl = eff_lvl
    return outline


# ============================================================ XHTML / EPUB 3 (wzorzec Aquarius Codex Pro v2.2)
def _to_xhtml_safe(fragment: str) -> str:
    fragment = strip_xml_ctrl(fragment)
    fragment = fragment.replace("&nbsp;", "&#160;").replace("\u00a0", "&#160;")
    fragment = re.sub(r"<(img|br|hr|meta|link)([^>]*?)(?<!/)>", r"<\1\2 />", fragment, flags=re.IGNORECASE)
    return fragment


def _tokens_html(tokens: list[list[Any]], highlight_unsure: bool) -> str:
    return " ".join(
        html_lib.escape(strip_xml_ctrl(str(t)))
        if (ok or not highlight_unsure)
        else f'<span class="u">{html_lib.escape(strip_xml_ctrl(str(t)))}</span>'
        for t, ok in tokens
    )


def _table_html(tb: dict[str, Any], highlight_unsure: bool) -> str:
    rows_html: list[str] = []
    rows = tb.get("rows", ())
    for r_idx, row in enumerate(rows):
        tag = "th" if r_idx == 0 and len(rows) > 1 else "td"
        cells_html = []
        for cell in row:
            txt = html_lib.escape(strip_xml_ctrl(cell.get("text", "")))
            cls = ' class="u"' if (highlight_unsure and txt and not cell.get("sure", 1)) else ""
            cells_html.append(f"<{tag}{cls}>{txt}</{tag}>")
        rows_html.append("<tr>" + "".join(cells_html) + "</tr>")
    notes: list[str] = []
    for chk in tb.get("sum_checks", ()):
        if not chk.get("ok"):
            notes.append(
                f'<p class="sum-warn">Kontrola sumy ({html_lib.escape(strip_xml_ctrl(chk["label"]))}, kol. {chk["col"] + 1}): '
                f'w tabeli {chk["reported"]}, z sumowania {chk["expected"]} (różnica {chk["diff"]}).</p>'
            )
    return "<table>" + "".join(rows_html) + "</table>" + "".join(notes)


def build_epub_bytes(
    pages: list[dict[str, Any]],
    title: str,
    *,
    lang: str = "pl",
    book_mode: bool = True,
    highlight_unsure: bool = False,
    only_sure_numbers: bool = False,
    source: str | Path | bytes | None = None,
    cover_path: str | Path | None = None,
) -> bytes:
    """Buduje kompletny plik EPUB 3.0 zgodny z czytnikami i Aquarius Codex Pro / Hybrid AI Book Translator."""
    blocks, toc = build_document_blocks(
        pages,
        book_mode=book_mode,
        only_sure_numbers=only_sure_numbers,
        source=source,
    )
    book_uuid = f"urn:uuid:{uuid.uuid4()}"
    modified_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    safe_title = html_lib.escape(strip_xml_ctrl(title or "Dokument"))
    toc_heading = toc_heading_for_lang(lang)

    epub_css = """
body { font-family: Georgia, "Times New Roman", serif; font-size: 1em; line-height: 1.55; margin: 1em; text-align: justify; color: #111; }
h1, h2, h3 { font-family: "Segoe UI", Helvetica, Arial, sans-serif; font-weight: 700; text-align: left; page-break-after: avoid; margin-top: 1.25em; margin-bottom: 0.5em; color: #183152; }
h1 { font-size: 1.38em; border-bottom: 1.5px solid #2b4c7e; padding-bottom: 3px; }
h2 { font-size: 1.16em; }
p { margin-top: 0; margin-bottom: 0.7em; text-indent: 1.2em; }
p.centred { text-align: center; text-indent: 0; }
p.page-mark { font-family: sans-serif; font-size: 0.78em; color: #64748b; text-indent: 0; margin: 1em 0 0.35em 0; }
p.acx-footnote { text-indent: 0; font-size: 0.86em; color: #334155; margin: 0.3em 0 0.75em 0; padding-left: 0.8em; border-left: 2px solid #cbd5e1; }
p.sum-warn { text-indent: 0; font-family: sans-serif; font-size: 0.84em; color: #92400e; background: #fef3c7; padding: 5px 8px; border-left: 3px solid #f59e0b; }
span.u, td.u, th.u { background-color: #ffed73; }
table { width: 100%; border-collapse: collapse; margin: 0.95em 0; font-size: 0.88em; }
th, td { border: 1px solid #cbd5e1; padding: 5px 7px; text-align: left; }
th { background-color: #eef4fa; font-family: sans-serif; font-weight: 700; }
figure.image-zone { text-align: center; margin: 1em auto; page-break-inside: avoid; }
figure.image-zone img { max-width: 100%; height: auto; }
ol.epub-toc { list-style: none; padding-left: 0; }
ol.epub-toc li.toc-lvl-1 { font-weight: bold; margin-top: 0.55em; border-bottom: 1px solid #e2e8f0; padding-bottom: 0.2em; }
ol.epub-toc li.toc-lvl-2 { padding-left: 1.2em; margin-top: 0.25em; }
"""

    chapters: list[list[str]] = [[]]
    embedded_images: list[tuple[str, bytes, str]] = []
    seen_images: set[str] = set()
    has_any_lvl1 = any(b["type"] == "heading" and b["level"] == 1 for b in blocks)

    if not has_any_lvl1:
        chapters[0].append(f'<h1 id="sec-000">{safe_title}</h1>')

    for b in blocks:
        btype = b["type"]
        if btype == "heading":
            if b["level"] == 1 and any(x.strip() for x in chapters[-1]):
                chapters.append([])
            tag = "h1" if b["level"] == 1 else "h2"
            chapters[-1].append(f'<{tag} id="{b["anchor"]}">{_tokens_html(b["tokens"], highlight_unsure)}</{tag}>')
        elif btype == "paragraph":
            cls = ' class="centred"' if b.get("centred") else ""
            chapters[-1].append(f"<p{cls}>{_tokens_html(b['tokens'], highlight_unsure)}</p>")
        elif btype == "footnote":
            chapters[-1].append(f'<p class="acx-footnote">{_tokens_html(b["tokens"], highlight_unsure)}</p>')
        elif btype == "table":
            chapters[-1].append(_table_html(b["table"], highlight_unsure))
        elif btype == "pre":
            chapters[-1].append(f"<pre>{html_lib.escape(strip_xml_ctrl(b['text']))}</pre>")
        elif btype == "figure":
            zip_rel = f"images/{b['name']}"
            if zip_rel not in seen_images:
                seen_images.add(zip_rel)
                embedded_images.append((zip_rel, b["png"], "image/png"))
            chapters[-1].append(f'<figure class="image-zone"><img src="{zip_rel}" alt="Ilustracja" /></figure>')
        elif btype == "page_marker":
            chapters[-1].append(f'<p class="page-mark">Strona {b["page"]}</p>')

    if not any(any(x.strip() for x in ch) for ch in chapters):
        chapters = [[f"<p>{safe_title}</p>"]]

    non_empty_chapters = ["\n".join(ch) for ch in chapters if any(x.strip() for x in ch)]
    part_files = (
        ["content.xhtml"]
        if len(non_empty_chapters) == 1
        else [f"chapter_{n:03d}.xhtml" for n in range(1, len(non_empty_chapters) + 1)]
    )
    id_to_file: dict[str, str] = {}
    content_docs: list[tuple[str, str]] = []
    for fname, frag in zip(part_files, non_empty_chapters, strict=True):
        for el_id in re.findall(r'\sid="([^"]+)"', frag):
            id_to_file.setdefault(el_id, fname)
        xhtml_doc = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{lang}" lang="{lang}">
<head>
  <title>{safe_title}</title>
  <link rel="stylesheet" type="text/css" href="style.css" />
</head>
<body>
{_to_xhtml_safe(frag)}
</body>
</html>
"""
        content_docs.append((fname, xhtml_doc))

    first_file = part_files[0]
    cover_png = render_auto_cover_png(source if book_mode else None, cover_path)
    has_cover = cover_png is not None

    nav_items: list[str] = []
    ncx_points: list[str] = []
    if toc:
        for idx, (lvl, ti, anc, _pg) in enumerate(toc, start=1):
            clean_ti = strip_xml_ctrl(ti)
            href = f"{id_to_file.get(anc, first_file)}#{anc}"
            lvl_c = 1 if lvl <= 1 else 2
            prefix = "– " if lvl_c == 2 else ""
            nav_items.append(f'      <li class="toc-lvl-{lvl_c}"><a href="{href}">{prefix}{html_lib.escape(clean_ti)}</a></li>')
            ncx_points.append(
                f'    <navPoint id="navPoint-{idx}" playOrder="{idx}">\n'
                f'      <navLabel><text>{html_lib.escape(clean_ti)}</text></navLabel>\n'
                f'      <content src="{href}" />\n'
                "    </navPoint>"
            )
    else:
        nav_items.append(f'      <li class="toc-lvl-1"><a href="{first_file}">{safe_title}</a></li>')
        ncx_points.append(
            '    <navPoint id="navPoint-1" playOrder="1">\n'
            f"      <navLabel><text>{safe_title}</text></navLabel>\n"
            f'      <content src="{first_file}" />\n'
            "    </navPoint>"
        )

    nav_xhtml = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}" lang="{lang}">
<head>
  <title>{html_lib.escape(toc_heading)}</title>
  <link rel="stylesheet" type="text/css" href="style.css" />
</head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>{html_lib.escape(toc_heading)}</h1>
    <ol class="epub-toc">
{chr(10).join(nav_items)}
    </ol>
  </nav>
</body>
</html>
"""

    toc_ncx = f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="{book_uuid}" />
    <meta name="dtb:depth" content="2" />
    <meta name="dtb:totalPageCount" content="0" />
    <meta name="dtb:maxPageNumber" content="0" />
  </head>
  <docTitle><text>{safe_title}</text></docTitle>
  <navMap>
{chr(10).join(ncx_points)}
  </navMap>
</ncx>
"""

    manifest_items = [
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />',
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml" />',
        '    <item id="css" href="style.css" media-type="text/css" />',
    ]
    spine_items: list[str] = []
    if has_cover:
        manifest_items.append('    <item id="cover-image" href="images/cover.png" media-type="image/png" properties="cover-image" />')
        manifest_items.append('    <item id="cover" href="cover.xhtml" media-type="application/xhtml+xml" />')
        spine_items.append('    <itemref idref="cover" />')

    spine_items.append('    <itemref idref="nav" />')
    for idx, (fname, _) in enumerate(content_docs, start=1):
        manifest_items.append(f'    <item id="content{idx}" href="{fname}" media-type="application/xhtml+xml" />')
        spine_items.append(f'    <itemref idref="content{idx}" />')
    for idx, (zip_rel, _, mtype) in enumerate(embedded_images, start=1):
        manifest_items.append(f'    <item id="img_{idx}" href="{zip_rel}" media-type="{mtype}" />')

    content_opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">{book_uuid}</dc:identifier>
    <dc:title>{safe_title}</dc:title>
    <dc:language>{lang}</dc:language>
    <dc:creator>AC AIOCR Book Reader {br.VERSION}</dc:creator>
    <meta property="dcterms:modified">{modified_iso}</meta>
  </metadata>
  <manifest>
{chr(10).join(manifest_items)}
  </manifest>
  <spine toc="ncx">
{chr(10).join(spine_items)}
  </spine>
</package>
"""

    container_xml = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml" />
  </rootfiles>
</container>
"""

    # Walidacja poprawności XML wszystkich plików EPUB 3 przed zapisem archiwum (wzorzec z AC PRO v2.1.1)
    for xml_txt in (container_xml, content_opf, nav_xhtml, toc_ncx, *(doc for _, doc in content_docs)):
        validate_xml_bytes(xml_txt.encode("utf-8"))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", content_opf, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/style.css", epub_css, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", toc_ncx, compress_type=zipfile.ZIP_DEFLATED)
        if has_cover and cover_png is not None:
            cover_xhtml = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{lang}" lang="{lang}">
<head><title>Okładka</title></head>
<body style="margin:0;padding:0;text-align:center;">
  <img src="images/cover.png" alt="Okładka" style="max-width:100%;max-height:100%;" />
</body>
</html>
"""
            zf.writestr("OEBPS/cover.xhtml", cover_xhtml, compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/images/cover.png", cover_png, compress_type=zipfile.ZIP_DEFLATED)
        for fname, doc in content_docs:
            zf.writestr(f"OEBPS/{fname}", doc, compress_type=zipfile.ZIP_DEFLATED)
        for zip_rel, img_bytes, _ in embedded_images:
            zf.writestr(f"OEBPS/{zip_rel}", img_bytes, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


# ============================================================ MARKDOWN (.md) I CZYSTY TEKST KSIAZKI (.txt)
def _md_escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _table_markdown(tb: dict[str, Any], mark_unsure: bool) -> str:
    rows = tb.get("rows", ())
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    lines: list[str] = []
    for r_idx, row in enumerate(rows):
        cells: list[str] = []
        for c_idx in range(ncols):
            cell = row[c_idx] if c_idx < len(row) else {"text": "", "sure": 1}
            txt = _md_escape_cell(cell.get("text", ""))
            if mark_unsure and txt and not cell.get("sure", 1):
                txt = f"=={txt}=="
            cells.append(txt)
        lines.append("| " + " | ".join(cells) + " |")
        if r_idx == 0:
            lines.append("| " + " | ".join("---" for _ in range(ncols)) + " |")
    for chk in tb.get("sum_checks", ()):
        if not chk.get("ok"):
            lines.append(
                f"\n> ⚠️ **Kontrola sumy ({chk['label']}, kol. {chk['col'] + 1}):** "
                f"odczytano `{chk['reported']}`, suma składników `{chk['expected']}` (różnica `{chk['diff']}`)."
            )
    return "\n".join(lines)


def _tokens_md(tokens: list[list[Any]], mark_unsure: bool) -> str:
    return " ".join(str(t) if (ok or not mark_unsure) else f"=={t}==" for t, ok in tokens)


def build_markdown(
    pages: list[dict[str, Any]],
    title: str = "",
    *,
    book_mode: bool = False,
    only_sure_numbers: bool = False,
    mark_unsure: bool = False,
    source: str | Path | bytes | None = None,
    media_dir: Path | None = None,
) -> str:
    """Generuje ustrukturyzowany dokument Markdown (.md) z naglowkami, tabelami GFM i ilustracjami."""
    blocks, toc = build_document_blocks(
        pages,
        book_mode=book_mode,
        only_sure_numbers=only_sure_numbers,
        source=source,
    )
    parts: list[str] = []
    if title:
        parts.append(f"# {title}\n")
    if book_mode and len(toc) >= 2:
        toc_lines = ["## Spis treści\n"]
        for lvl, ti, _anc, _pg in toc:
            indent = "  " if lvl >= 2 else ""
            toc_lines.append(f"{indent}- {ti}")
        parts.append("\n".join(toc_lines) + "\n")

    for b in blocks:
        btype = b["type"]
        if btype == "page_marker":
            parts.append(f"<!-- Strona {b['page']} -->")
        elif btype == "heading":
            hashes = "##" if b["level"] == 1 else "###"
            parts.append(f"{hashes} {_tokens_md(b['tokens'], mark_unsure)}")
        elif btype == "paragraph":
            parts.append(_tokens_md(b["tokens"], mark_unsure))
        elif btype == "footnote":
            parts.append(f"> *Przypis:* {_tokens_md(b['tokens'], mark_unsure)}")
        elif btype == "table":
            md_tb = _table_markdown(b["table"], mark_unsure)
            if md_tb:
                parts.append(md_tb)
        elif btype == "pre":
            parts.append(f"```text\n{b['text']}\n```")
        elif btype == "figure":
            if media_dir is not None:
                media_dir.mkdir(parents=True, exist_ok=True)
                img_path = media_dir / b["name"]
                br._write_atomic(img_path, b["png"])
                parts.append(f"![Ilustracja]({media_dir.name}/{b['name']})")
            else:
                b64 = base64.b64encode(b["png"]).decode("ascii")
                parts.append(f"![Ilustracja](data:image/png;base64,{b64})")

    return "\n\n".join(p for p in parts if p.strip()).strip() + "\n"


def build_book_txt(pages: list[dict[str, Any]], *, only_sure_numbers: bool = False) -> str:
    """Czysty tekst ksiazki bez znacznikow stron i bez zywej paginy, ze sklejonymi akapitami."""
    blocks, _ = build_document_blocks(pages, book_mode=True, only_sure_numbers=only_sure_numbers)
    parts: list[str] = []
    for b in blocks:
        btype = b["type"]
        if btype == "heading":
            parts.append(f"\n{b['title']}\n" + ("=" * min(60, len(b["title"])) if b["level"] == 1 else ""))
        elif btype == "paragraph":
            parts.append(b["text"])
        elif btype == "footnote":
            parts.append(f"  [Przypis] {b['text']}")
        elif btype == "table":
            rows = b["table"].get("rows", ())
            lines = ["    ".join(c.get("text", "") for c in r).rstrip() for r in rows]
            parts.append("\n".join(lines))
        elif btype == "pre":
            parts.append(b["text"])
    return "\n\n".join(p.strip() for p in parts if p.strip()).strip()


# ============================================================ SKLAD KSIAZKOWY PDF (z zakladkami i ilustracjami)
def build_book_pdf(
    pages: list[dict[str, Any]],
    title: str,
    *,
    source: str | Path | bytes | None = None,
    highlight_unsure: bool = False,
) -> bytes:
    """Sklada czysta ksiazke PDF (A4/B5 czytelny) z usunietymi paginami, ilustracjami, tabelami i zakladkami TOC."""
    blocks, toc = build_document_blocks(pages, book_mode=True, source=source)
    archive = pymupdf.Archive()
    html_parts: list[str] = []

    if not any(b["type"] == "heading" and b["level"] == 1 for b in blocks):
        html_parts.append(f"<h1>{html_lib.escape(title)}</h1>")

    for b in blocks:
        btype = b["type"]
        if btype == "heading":
            tag = "h1" if b["level"] == 1 else "h2"
            cls = ' class="ch"' if b["level"] == 1 and len(html_parts) > 2 else ""
            html_parts.append(f"<{tag}{cls}>{_tokens_html(b['tokens'], highlight_unsure)}</{tag}>")
        elif btype == "paragraph":
            cls = "c" if b.get("centred") else "p"
            html_parts.append(f'<p class="{cls}">{_tokens_html(b["tokens"], highlight_unsure)}</p>')
        elif btype == "footnote":
            html_parts.append(f'<p class="fn">{_tokens_html(b["tokens"], highlight_unsure)}</p>')
        elif btype == "table":
            html_parts.append(_table_html(b["table"], highlight_unsure))
        elif btype == "figure":
            archive.add(b["png"], b["name"])
            html_parts.append(f'<div class="fig"><img src="{b["name"]}" style="max-width:440pt;max-height:320pt;" /></div>')

    if not html_parts:
        html_parts.append(f"<p>{html_lib.escape(title)}</p>")

    css = (
        "body{font-family:serif;font-size:11.5pt;line-height:1.48;color:#111}"
        "h1{font-family:sans-serif;font-size:15.5pt;font-weight:bold;color:#183152;margin:14pt 0 8pt 0}"
        "h1.ch{page-break-before:always}"
        "h2{font-family:sans-serif;font-size:12.8pt;font-weight:bold;color:#1e3a5f;margin:11pt 0 6pt 0}"
        ".p{margin:0 0 6.5pt 0;text-align:justify;text-indent:14pt}"
        ".c{margin:0 0 6.5pt 0;text-align:center}"
        ".fn{margin:2pt 0 5pt 12pt;font-size:9.2pt;color:#475569}"
        ".fig{text-align:center;margin:8pt 0}"
        ".u{background-color:#ffed73}"
        "table{width:100%;border-collapse:collapse;margin:8pt 0;font-size:9.5pt}"
        "th,td{border:0.5pt solid #94a3b8;padding:4pt 5pt;text-align:left}"
        "th{background-color:#eef4fa;font-family:sans-serif;font-weight:bold}"
        ".sum-warn{font-family:sans-serif;font-size:8.5pt;color:#92400e;background-color:#fef3c7;padding:4pt}"
    )

    box = pymupdf.paper_rect("a4")
    story = pymupdf.Story(html="".join(html_parts), user_css=css, archive=archive)
    out = pymupdf.open()
    with io.BytesIO() as buf:
        writer = pymupdf.DocumentWriter(buf)
        more = 1
        while more:
            dev = writer.begin_page(box)
            more, _ = story.place(box + (58, 52, -58, -52))
            story.draw(dev)
            writer.end_page()
        writer.close()
        with pymupdf.open("pdf", buf.getvalue()) as part:
            out.insert_pdf(part)

    if not len(out):
        out.new_page()

    font = pymupdf.Font("helv")
    total = len(out)
    for idx, page in enumerate(out, start=1):
        page.wrap_contents()
        tw = pymupdf.TextWriter(page.rect, color=(0.45, 0.45, 0.45))
        label = f"{idx} / {total}"
        tw.append((page.rect.width / 2 - 14, page.rect.height - 20), label, font=font, fontsize=8)
        tw.write_text(page)

    # Dopasowanie zakladek TOC do wygenerowanych stron PDF
    if toc:
        pdf_toc: list[list[Any]] = []
        prev_lvl = 0
        cursor_page = 1
        for lvl, ti, _anc, _orig_p in toc:
            needle = ti[:36].strip()
            found_p = cursor_page
            for p_num in range(cursor_page - 1, len(out)):
                if needle and needle.lower() in out[p_num].get_text().lower():
                    found_p = p_num + 1
                    cursor_page = found_p
                    break
            eff_lvl = 1 if not pdf_toc else min(lvl, prev_lvl + 1)
            pdf_toc.append([eff_lvl, ti, found_p])
            prev_lvl = eff_lvl
        if pdf_toc:
            out.set_toc(pdf_toc)

    out.set_metadata({"title": title, "producer": f"AC AIOCR Book Reader {br.VERSION} (Tryb Książka)"})
    out.subset_fonts()
    return out.tobytes(garbage=3, deflate=True)


# ============================================================ EKSPORT TABEL DO EXCEL (.xlsx, OpenXML bez zewn. bibliotek)
def _xlsx_col_name(col_idx_0: int) -> str:
    n = col_idx_0 + 1
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def build_tables_xlsx_bytes(pages: list[dict[str, Any]], title: str = "Tabele") -> bytes:
    """
    Zapisuje wszystkie wykryte tabele do natywnego pliku Excel .xlsx (OpenXML).
    Niepewne komorki (pewne == 0) oraz kolumny z niezgodna suma Razem/Ogolem otrzymuja zolte tlo (#FFED73).
    """
    all_tables: list[tuple[int, dict[str, Any]]] = []
    for p_idx, p in enumerate(pages, start=1):
        for tb in p.get("tables", ()):
            if tb.get("rows"):
                all_tables.append((p_idx, tb))

    content_types_sheets = []
    workbook_sheets = []
    workbook_rels = []
    sheet_xmls: list[tuple[str, str]] = []

    if not all_tables:
        all_tables = [(1, {"rows": [[{"text": "Brak wykrytych tabel w dokumencie", "sure": 1}]], "sum_checks": []})]

    for s_idx, (page_num, tb) in enumerate(all_tables[:64], start=1):
        sheet_name = html_lib.escape(f"Str_{page_num}_Tab_{s_idx}"[:31])
        content_types_sheets.append(
            f'  <Override PartName="/xl/worksheets/sheet{s_idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        workbook_sheets.append(f'    <sheet name="{sheet_name}" sheetId="{s_idx}" r:id="rId{s_idx}"/>')
        workbook_rels.append(
            f'  <Relationship Id="rId{s_idx}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{s_idx}.xml"/>'
        )

        rows = tb.get("rows", ())
        bad_cols = {int(chk["col"]) for chk in tb.get("sum_checks", ()) if not chk.get("ok")}
        ncols = max((len(r) for r in rows), default=1)
        col_widths = [12.0] * ncols

        xml_rows: list[str] = []
        for r_i, row in enumerate(rows, start=1):
            row_label = " ".join(c.get("text", "") for c in row[:2]).strip()
            is_sum_row = bool(br._SUMMARY_ROW_RE.match(row_label))
            cells_xml: list[str] = []
            for c_i in range(ncols):
                cell = row[c_i] if c_i < len(row) else {"text": "", "sure": 1}
                txt = str(cell.get("text", "")).strip()
                sure = bool(cell.get("sure", 1)) and (c_i not in bad_cols or not any(ch.isdigit() for ch in txt))
                col_widths[c_i] = min(52.0, max(col_widths[c_i], len(txt) * 1.12 + 3.0))

                # Style: 0 = zwykla, 1 = naglowek, 2 = niepewna zolta (#FFED73), 3 = wiersz sumy
                if txt and not sure:
                    style_id = 2
                elif r_i == 1 and len(rows) > 1:
                    style_id = 1
                elif is_sum_row:
                    style_id = 3
                else:
                    style_id = 0

                ref = f"{_xlsx_col_name(c_i)}{r_i}"
                dec_val = br.parse_decimal_amount(txt) if sure else None
                if dec_val is not None:
                    cells_xml.append(f'<c r="{ref}" s="{style_id}"><v>{dec_val}</v></c>')
                else:
                    safe_t = html_lib.escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", txt))
                    cells_xml.append(f'<c r="{ref}" s="{style_id}" t="inlineStr"><is><t xml:space="preserve">{safe_t}</t></is></c>')
            xml_rows.append(f'    <row r="{r_i}">{"".join(cells_xml)}</row>')

        # Dopisujemy komunikaty kontroli rachunkowej Decimal pod tabela, jezeli wykryto rozbieznosc
        extra_r = len(rows) + 2
        for chk in tb.get("sum_checks", ()):
            if not chk.get("ok"):
                msg = (
                    f"UWAGA - niezgodna suma ({chk['label']}, kol. {chk['col'] + 1}): "
                    f"w tabeli {chk['reported']}, suma składników {chk['expected']}, różnica {chk['diff']}"
                )
                safe_m = html_lib.escape(msg)
                xml_rows.append(
                    f'    <row r="{extra_r}"><c r="A{extra_r}" s="2" t="inlineStr"><is><t>{safe_m}</t></is></c></row>'
                )
                extra_r += 1

        cols_xml = "".join(
            f'<col min="{i + 1}" max="{i + 1}" width="{round(w, 1)}" customWidth="1"/>' for i, w in enumerate(col_widths)
        )
        ws_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <cols>{cols_xml}</cols>
  <sheetData>
{chr(10).join(xml_rows)}
  </sheetData>
</worksheet>"""
        sheet_xmls.append((f"xl/worksheets/sheet{s_idx}.xml", ws_xml))

    style_rel_id = len(sheet_xmls) + 1
    workbook_rels.append(
        f'  <Relationship Id="rId{style_rel_id}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    )

    content_types = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
{chr(10).join(content_types_sheets)}
</Types>"""

    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

    workbook_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
{chr(10).join(workbook_sheets)}
  </sheets>
</workbook>"""

    wb_rels_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
{chr(10).join(workbook_rels)}
</Relationships>"""

    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="2">
    <font><sz val="10"/><name val="Segoe UI"/></font>
    <font><b/><sz val="10"/><name val="Segoe UI"/></font>
  </fonts>
  <fills count="4">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFEEF4FA"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFED73"/><bgColor indexed="64"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFCBD5E1"/></left>
      <right style="thin"><color rgb="FFCBD5E1"/></right>
      <top style="thin"><color rgb="FFCBD5E1"/></top>
      <bottom style="thin"><color rgb="FFCBD5E1"/></bottom>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="4">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1"/>
    <xf numFmtId="0" fontId="1" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1"/>
  </cellXfs>
</styleSheet>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
        zf.writestr("xl/styles.xml", styles_xml)
        for path_in_zip, xml_txt in sheet_xmls:
            zf.writestr(path_in_zip, xml_txt)
    return buf.getvalue()


# ============================================================ EDYTOWALNY DOKUMENT WORD (.docx, OpenXML — 0 zewn. bibliotek)
_ISO_TO_OOXML_LANG: dict[str, str] = {
    "pl": "pl-PL",
    "en": "en-US",
    "de": "de-DE",
    "fr": "fr-FR",
    "es": "es-ES",
    "it": "it-IT",
    "pt": "pt-PT",
    "nl": "nl-NL",
    "cs": "cs-CZ",
    "sk": "sk-SK",
    "uk": "uk-UA",
    "ru": "ru-RU",
    "sv": "sv-SE",
    "la": "la-LATN",
    "zh": "zh-CN",
    "ja": "ja-JP",
    "ar": "ar-SA",
}


def _docx_xml_escape(text: str) -> str:
    return html_lib.escape(strip_xml_ctrl(text), quote=True)


def _docx_runs_from_tokens(tokens: list[list[Any]], highlight_unsure: bool) -> str:
    """
    Łączy sąsiednie słowa o tym samym statusie pewności w ciągłe przebiegi <w:r>,
    dzięki czemu Word, LibreOffice, DeepL oraz narzędzia CAT widzą całe zdania bez poszatkowanych tagów XML.
    """
    if not tokens:
        return ""
    grouped: list[tuple[bool, list[str]]] = []
    for raw_tok, raw_ok in tokens:
        txt = strip_xml_ctrl(str(raw_tok))
        if not txt:
            continue
        is_hl = bool(highlight_unsure and not raw_ok)
        if grouped and grouped[-1][0] == is_hl:
            grouped[-1][1].append(txt)
        else:
            grouped.append((is_hl, [txt]))

    runs_xml: list[str] = []
    for idx, (is_hl, words_grp) in enumerate(grouped):
        chunk = " ".join(words_grp)
        if idx < len(grouped) - 1:
            chunk += " "
        rpr = "<w:rPr><w:highlight w:val=\"yellow\"/></w:rPr>" if is_hl else ""
        runs_xml.append(f'<w:r>{rpr}<w:t xml:space="preserve">{_docx_xml_escape(chunk)}</w:t></w:r>')
    return "".join(runs_xml)


def _docx_table_xml(tb: dict[str, Any], highlight_unsure: bool) -> str:
    rows = tb.get("rows", ())
    if not rows:
        return ""
    ncols = max((len(r) for r in rows), default=1)
    bad_cols = {int(chk["col"]) for chk in tb.get("sum_checks", ()) if not chk.get("ok")}
    col_w_twips = max(900, int(9020 / max(1, ncols)))
    grid_cols = "".join(f'<w:gridCol w:w="{col_w_twips}"/>' for _ in range(ncols))

    tr_list: list[str] = []
    for r_idx, row in enumerate(rows):
        is_hdr = r_idx == 0 and len(rows) > 1
        tr_pr = "<w:trPr><w:tblHeader/></w:trPr>" if is_hdr else ""
        tc_list: list[str] = []
        for c_idx in range(ncols):
            cell = row[c_idx] if c_idx < len(row) else {"text": "", "sure": 1}
            txt = strip_xml_ctrl(str(cell.get("text", ""))).strip()
            sure = bool(cell.get("sure", 1)) and (c_idx not in bad_cols or not any(ch.isdigit() for ch in txt))
            fill = ""
            if highlight_unsure and txt and not sure:
                fill = '<w:shd w:val="clear" w:color="auto" w:fill="FFED73"/>'
            elif is_hdr:
                fill = '<w:shd w:val="clear" w:color="auto" w:fill="EEF4FA"/>'
            tc_pr = f'<w:tcPr><w:tcW w:w="{col_w_twips}" w:type="dxa"/>{fill}</w:tcPr>'
            r_pr = "<w:rPr><w:b/><w:sz w:val=\"19\"/></w:rPr>" if is_hdr else "<w:rPr><w:sz w:val=\"19\"/></w:rPr>"
            run_xml = f'<w:r>{r_pr}<w:t xml:space="preserve">{_docx_xml_escape(txt)}</w:t></w:r>' if txt else ""
            tc_list.append(f'<w:tc>{tc_pr}<w:p><w:pPr><w:spacing w:before="40" w:after="40"/></w:pPr>{run_xml}</w:p></w:tc>')
        tr_list.append(f"<w:tr>{tr_pr}{''.join(tc_list)}</w:tr>")

    tbl_xml = f"""<w:tbl>
      <w:tblPr>
        <w:tblW w:w="5000" w:type="pct"/>
        <w:tblBorders>
          <w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>
          <w:left w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>
          <w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>
          <w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>
          <w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>
          <w:insideV w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>
        </w:tblBorders>
      </w:tblPr>
      <w:tblGrid>{grid_cols}</w:tblGrid>
      {"".join(tr_list)}
    </w:tbl>"""

    warn_paras: list[str] = []
    for chk in tb.get("sum_checks", ()):
        if not chk.get("ok"):
            msg = (
                f"Kontrola sumy ({strip_xml_ctrl(chk['label'])}, kol. {chk['col'] + 1}): "
                f"w tabeli {chk['reported']}, z sumowania {chk['expected']} (różnica {chk['diff']})."
            )
            warn_paras.append(
                '<w:p><w:pPr><w:pStyle w:val="FootnoteBlock"/></w:pPr>'
                f'<w:r><w:rPr><w:b/><w:color w:val="92400E"/></w:rPr><w:t>{_docx_xml_escape(msg)}</w:t></w:r></w:p>'
            )
    return tbl_xml + "".join(warn_paras)


def _docx_inline_image_xml(rel_id: str, doc_pr_id: int, name: str, width_px: int, height_px: int) -> str:
    """Buduje blok <w:p> z osadzoną ilustracją PNG w jednostkach EMU (1 pt = 12700 EMU, maks. 430x500 pt na A4)."""
    w_pt = max(36.0, float(width_px) * 0.62)
    h_pt = max(36.0, float(height_px) * 0.62)
    scale = min(1.0, 430.0 / w_pt, 500.0 / h_pt)
    cx = int(round(w_pt * scale * 12700))
    cy = int(round(h_pt * scale * 12700))
    safe_n = _docx_xml_escape(name)
    return f"""<w:p>
      <w:pPr><w:pStyle w:val="Centered"/><w:spacing w:before="140" w:after="140"/></w:pPr>
      <w:r>
        <w:drawing>
          <wp:inline distT="0" distB="0" distL="0" distR="0">
            <wp:extent cx="{cx}" cy="{cy}"/>
            <wp:docPr id="{doc_pr_id}" name="{safe_n}"/>
            <a:graphic>
              <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
                <pic:pic>
                  <pic:nvPicPr>
                    <pic:cNvPr id="{doc_pr_id}" name="{safe_n}"/>
                    <pic:cNvPicPr/>
                  </pic:nvPicPr>
                  <pic:blipFill>
                    <a:blip r:embed="{rel_id}"/>
                    <a:stretch><a:fillRect/></a:stretch>
                  </pic:blipFill>
                  <pic:spPr>
                    <a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
                    <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
                  </pic:spPr>
                </pic:pic>
              </a:graphicData>
            </a:graphic>
          </wp:inline>
        </w:drawing>
      </w:r>
    </w:p>"""


def build_docx_bytes(
    pages: list[dict[str, Any]],
    title: str,
    *,
    lang: str = "pl",
    book_mode: bool = False,
    highlight_unsure: bool = True,
    only_sure_numbers: bool = False,
    source: str | Path | bytes | None = None,
) -> bytes:
    """
    Generuje w pełni edytowalny dokument Microsoft Word / LibreOffice Writer (.docx, OpenXML)
    gotowy do bezpośredniej edycji oraz tłumaczenia na inne języki (DeepL, Word, Google, narzędzia CAT, AC PRO).
    """
    blocks, _toc = build_document_blocks(
        pages,
        book_mode=book_mode,
        only_sure_numbers=only_sure_numbers,
        source=source,
    )
    iso_base = (lang or "pl").split("-", 1)[0].lower()
    ooxml_lang = _ISO_TO_OOXML_LANG.get(iso_base, f"{iso_base}-{iso_base.upper()}" if len(iso_base) == 2 else "pl-PL")
    safe_title = _docx_xml_escape(title or "Dokument")
    modified_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    body_nodes: list[str] = []
    media_files: list[tuple[str, bytes]] = []
    doc_rels: list[str] = [
        '  <Relationship Id="rIdStyles" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    ]
    seen_imgs: dict[str, str] = {}
    img_seq = 0

    has_lvl1 = any(b["type"] == "heading" and b["level"] == 1 for b in blocks)
    if book_mode and not has_lvl1 and title:
        body_nodes.append(
            f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{safe_title}</w:t></w:r></w:p>'
        )

    for b in blocks:
        btype = b["type"]
        if btype == "page_marker":
            lbl = _docx_xml_escape(f"— Strona {b['page']} —")
            body_nodes.append(
                f'<w:p><w:pPr><w:pStyle w:val="PageMark"/></w:pPr><w:r><w:t>{lbl}</w:t></w:r></w:p>'
            )
        elif btype == "heading":
            st_name = "Heading1" if b["level"] == 1 else "Heading2"
            runs = _docx_runs_from_tokens(b["tokens"], highlight_unsure)
            body_nodes.append(f'<w:p><w:pPr><w:pStyle w:val="{st_name}"/></w:pPr>{runs}</w:p>')
        elif btype == "paragraph":
            st_name = "Centered" if b.get("centred") else "Normal"
            runs = _docx_runs_from_tokens(b["tokens"], highlight_unsure)
            if runs:
                body_nodes.append(f'<w:p><w:pPr><w:pStyle w:val="{st_name}"/></w:pPr>{runs}</w:p>')
        elif btype == "footnote":
            runs = _docx_runs_from_tokens(b["tokens"], highlight_unsure)
            if runs:
                body_nodes.append(f'<w:p><w:pPr><w:pStyle w:val="FootnoteBlock"/></w:pPr>{runs}</w:p>')
        elif btype == "table":
            tb_xml = _docx_table_xml(b["table"], highlight_unsure)
            if tb_xml:
                body_nodes.append(tb_xml)
        elif btype == "pre":
            for ln in strip_xml_ctrl(b["text"]).splitlines():
                body_nodes.append(
                    '<w:p><w:pPr><w:spacing w:before="0" w:after="20"/></w:pPr>'
                    f'<w:r><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/><w:sz w:val="18"/></w:rPr>'
                    f'<w:t xml:space="preserve">{_docx_xml_escape(ln)}</w:t></w:r></w:p>'
                )
        elif btype == "figure":
            fname = b["name"]
            if fname not in seen_imgs:
                img_seq += 1
                rel_id = f"rIdImg{img_seq}"
                seen_imgs[fname] = rel_id
                media_files.append((f"word/media/{fname}", b["png"]))
                doc_rels.append(
                    f'  <Relationship Id="{rel_id}" '
                    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                    f'Target="media/{fname}"/>'
                )
            body_nodes.append(
                _docx_inline_image_xml(
                    seen_imgs[fname],
                    img_seq,
                    fname,
                    int(b.get("width", 400)),
                    int(b.get("height", 300)),
                )
            )

    if not body_nodes:
        body_nodes.append(f"<w:p><w:r><w:t>{safe_title}</w:t></w:r></w:p>")

    document_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
            xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
            xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
            xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
  <w:body>
    {"".join(body_nodes)}
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="708" w:footer="708" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>"""

    styles_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr>
        <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>
        <w:sz w:val="22"/>
        <w:szCs w:val="22"/>
        <w:lang w:val="{ooxml_lang}"/>
      </w:rPr>
    </w:rPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:qFormat/>
    <w:pPr>
      <w:spacing w:after="140" w:line="276" w:lineRule="auto"/>
      <w:jc w:val="both"/>
    </w:pPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:next w:val="Normal"/>
    <w:qFormat/>
    <w:pPr>
      <w:keepNext/>
      <w:spacing w:before="320" w:after="140"/>
      <w:pBdr><w:bottom w:val="single" w:sz="8" w:space="4" w:color="2B4C7E"/></w:pBdr>
      <w:jc w:val="left"/>
      <w:outlineLvl w:val="0"/>
    </w:pPr>
    <w:rPr>
      <w:b/>
      <w:color w:val="183152"/>
      <w:sz w:val="32"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/>
    <w:basedOn w:val="Normal"/>
    <w:next w:val="Normal"/>
    <w:qFormat/>
    <w:pPr>
      <w:keepNext/>
      <w:spacing w:before="240" w:after="100"/>
      <w:jc w:val="left"/>
      <w:outlineLvl w:val="1"/>
    </w:pPr>
    <w:rPr>
      <w:b/>
      <w:color w:val="1E3A5F"/>
      <w:sz w:val="26"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Centered">
    <w:name w:val="Centered"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:jc w:val="center"/></w:pPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="FootnoteBlock">
    <w:name w:val="Footnote Block"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr>
      <w:pBdr><w:left w:val="single" w:sz="8" w:space="8" w:color="CBD5E1"/></w:pBdr>
      <w:spacing w:before="60" w:after="100"/>
      <w:ind w:left="220"/>
      <w:jc w:val="left"/>
    </w:pPr>
    <w:rPr><w:color w:val="334155"/><w:sz w:val="19"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="PageMark">
    <w:name w:val="Page Marker"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:spacing w:before="180" w:after="60"/><w:jc w:val="left"/></w:pPr>
    <w:rPr><w:color w:val="64748B"/><w:sz w:val="16"/></w:rPr>
  </w:style>
</w:styles>"""

    doc_rels_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
{chr(10).join(doc_rels)}
</Relationships>"""

    root_rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>"""

    core_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
                   xmlns:dc="http://purl.org/dc/elements/1.1/"
                   xmlns:dcterms="http://purl.org/dc/terms/"
                   xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>{safe_title}</dc:title>
  <dc:language>{_docx_xml_escape(ooxml_lang)}</dc:language>
  <dc:creator>AC AIOCR Book Reader {br.VERSION}</dc:creator>
  <cp:lastModifiedBy>AC AIOCR Book Reader {br.VERSION}</cp:lastModifiedBy>
  <dcterms:created xsi:type="dcterms:W3CDTF">{modified_iso}</dcterms:created>
  <dcterms:modified xsi:type="dcterms:W3CDTF">{modified_iso}</dcterms:modified>
</cp:coreProperties>"""

    app_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">
  <Application>AC AIOCR Book Reader {br.VERSION}</Application>
</Properties>"""

    png_default = '  <Default Extension="png" ContentType="image/png"/>\n' if media_files else ""
    content_types_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
{png_default}  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>"""

    for part_xml in (content_types_xml, root_rels_xml, doc_rels_xml, styles_xml, core_xml, app_xml, document_xml):
        validate_xml_bytes(part_xml.encode("utf-8"))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("docProps/core.xml", core_xml)
        zf.writestr("docProps/app.xml", app_xml)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/styles.xml", styles_xml)
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml)
        for zip_path, raw_bytes in media_files:
            zf.writestr(zip_path, raw_bytes)
    return buf.getvalue()


# ============================================================ EDYTOWALNY DOKUMENT HTML5 (.html — pod edycję i CAT)
def build_html(
    pages: list[dict[str, Any]],
    title: str = "",
    *,
    lang: str = "pl",
    book_mode: bool = False,
    highlight_unsure: bool = False,
    only_sure_numbers: bool = False,
    source: str | Path | bytes | None = None,
    media_dir: Path | None = None,
) -> str:
    """Generuje samodzielny, czysty dokument HTML5 (.html) do bezpośredniej edycji i tłumaczenia w narzędziach CAT / WWW."""
    blocks, toc = build_document_blocks(
        pages,
        book_mode=book_mode,
        only_sure_numbers=only_sure_numbers,
        source=source,
    )
    safe_title = html_lib.escape(strip_xml_ctrl(title or "Dokument"))
    toc_heading = html_lib.escape(toc_heading_for_lang(lang))
    body_parts: list[str] = []

    if title and not any(b["type"] == "heading" and b["level"] == 1 for b in blocks):
        body_parts.append(f"<h1>{safe_title}</h1>")

    if book_mode and len(toc) >= 2:
        toc_items = [
            f'<li class="toc-lvl-{1 if lvl <= 1 else 2}"><a href="#{anc}">{html_lib.escape(strip_xml_ctrl(ti))}</a></li>'
            for lvl, ti, anc, _pg in toc
        ]
        body_parts.append(
            f'<nav class="book-toc"><h2>{toc_heading}</h2><ol>{"".join(toc_items)}</ol></nav>'
        )

    for b in blocks:
        btype = b["type"]
        if btype == "page_marker":
            body_parts.append(f'<p class="page-mark">Strona {b["page"]}</p>')
        elif btype == "heading":
            tag = "h1" if b["level"] == 1 else "h2"
            body_parts.append(f'<{tag} id="{b["anchor"]}">{_tokens_html(b["tokens"], highlight_unsure)}</{tag}>')
        elif btype == "paragraph":
            cls = ' class="centred"' if b.get("centred") else ""
            body_parts.append(f"<p{cls}>{_tokens_html(b['tokens'], highlight_unsure)}</p>")
        elif btype == "footnote":
            body_parts.append(f'<p class="acx-footnote">{_tokens_html(b["tokens"], highlight_unsure)}</p>')
        elif btype == "table":
            body_parts.append(_table_html(b["table"], highlight_unsure))
        elif btype == "pre":
            body_parts.append(f"<pre>{html_lib.escape(strip_xml_ctrl(b['text']))}</pre>")
        elif btype == "figure":
            if media_dir is not None:
                media_dir.mkdir(parents=True, exist_ok=True)
                img_path = media_dir / b["name"]
                br._write_atomic(img_path, b["png"])
                src_attr = f"{html_lib.escape(media_dir.name)}/{html_lib.escape(b['name'])}"
            else:
                b64 = base64.b64encode(b["png"]).decode("ascii")
                src_attr = f"data:image/png;base64,{b64}"
            body_parts.append(f'<figure class="image-zone"><img src="{src_attr}" alt="Ilustracja" /></figure>')

    return f"""<!DOCTYPE html>
<html lang="{html_lib.escape(lang)}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="generator" content="AC AIOCR Book Reader {br.VERSION}">
  <title>{safe_title}</title>
  <style>
    body {{ font-family: Georgia, "Times New Roman", serif; max-width: 820px; margin: 2rem auto; padding: 0 1.25rem; line-height: 1.6; color: #111827; background: #ffffff; }}
    h1, h2 {{ font-family: "Segoe UI", system-ui, sans-serif; color: #183152; margin-top: 1.5em; margin-bottom: 0.5em; }}
    h1 {{ font-size: 1.55em; border-bottom: 2px solid #2b4c7e; padding-bottom: 0.2em; }}
    h2 {{ font-size: 1.22em; }}
    p {{ margin: 0 0 0.8em 0; text-align: justify; }}
    p.centred {{ text-align: center; }}
    p.page-mark {{ font-family: sans-serif; font-size: 0.8em; color: #64748b; margin-top: 1.4em; border-top: 1px dashed #e2e8f0; padding-top: 0.35em; }}
    p.acx-footnote {{ font-size: 0.88em; color: #334155; padding-left: 0.85em; border-left: 3px solid #cbd5e1; }}
    p.sum-warn {{ font-family: sans-serif; font-size: 0.85em; color: #92400e; background: #fef3c7; padding: 6px 10px; border-left: 3px solid #f59e0b; }}
    span.u, td.u, th.u {{ background-color: #ffed73; }}
    nav.book-toc {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 0.9rem 1.2rem; margin-bottom: 1.6rem; font-family: "Segoe UI", sans-serif; }}
    nav.book-toc h2 {{ margin-top: 0; font-size: 1.1em; }}
    nav.book-toc ol {{ list-style: none; padding-left: 0; margin: 0; }}
    nav.book-toc li.toc-lvl-1 {{ font-weight: 700; margin-top: 0.35em; }}
    nav.book-toc li.toc-lvl-2 {{ padding-left: 1.2em; margin-top: 0.2em; }}
    nav.book-toc a {{ color: #1d4ed8; text-decoration: none; }}
    nav.book-toc a:hover {{ text-decoration: underline; }}
    table {{ width: 100%; border-collapse: collapse; margin: 1em 0; font-size: 0.9em; font-family: "Segoe UI", sans-serif; }}
    th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }}
    th {{ background: #eef4fa; font-weight: 700; }}
    figure.image-zone {{ text-align: center; margin: 1.2em auto; }}
    figure.image-zone img {{ max-width: 100%; height: auto; border-radius: 4px; }}
  </style>
</head>
<body>
{chr(10).join(body_parts)}
</body>
</html>
"""
