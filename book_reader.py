# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
AC AIOCR Book Reader v2.2: czyta skany (PDF i zdjecia) i zapisuje je jako pliki edytowalne, dokumenty oraz e-booki
gotowe do edycji i dalszego tlumaczenia na inne jezyki (np. w AC PRO - Hybrid AI Book Translator, Word, LibreOffice, DeepL).

Obslugiwane formaty wyjsciowe:
  skan_przeszukiwalny.pdf  oryginalne strony z niewidoczna warstwa tekstu i zakladkami TOC,
  skan_czytelny.pdf        tekst zlozony na nowo czysta typografia (slowa niepewne opcjonalnie na zoltym tle),
  skan.docx                w pelni edytowalny dokument Word / LibreOffice (naglowki, akapity, tabele, ilustracje),
  skan.epub                pelny e-book EPUB 3 (rozdzialy, spis tresci, okladka, tabele, ilustracje, przypisy),
  skan.html                edytowalny dokument HTML5 pod przegladarki i narzedzia tlumaczeniowe CAT,
  skan.md                  ustrukturyzowany Markdown (naglowki, tabele GFM, akapity, ilustracje),
  skan.txt                 czysty tekst UTF-8 (z opcjonalnym maskowaniem niepewnych liczb [?] dla Politico).

Wszystko dzieje sie na tym komputerze, bez internetu i bez modelu jezykowego. Model potrafi "poprawic" nazwisko
albo kwote, a tu liczy sie to, co naprawde stoi na papierze. Kazda strona jest czytana wielokrotnie na roznych
wersjach obrazu, a slowo, ktore nie powtorzylo sie w innym odczycie (z twardym sprawdzeniem znakow przy kwotach),
jest oznaczone jako niepewne.

Uzycie CLI:
  python book_reader.py plik.pdf [folder ...] [--wynik FOLDER] [--jezyk pol] [--formaty pdf,epub,md,txt] [--ksiazka]
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
import unicodedata
from bisect import bisect_right
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np
import pymupdf

import drugi_silnik as ds
import translator_bridge as tb
from komunikaty import kom

VERSION = "2.2.1"
FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
HERE = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
TESSDATA = HERE / "tessdata" if (HERE / "tessdata").is_dir() else BUNDLE_DIR / "tessdata"
CACHE = HERE / "_cache"
IMAGES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")
OFFICE = (".doc", ".docx", ".rtf", ".xls", ".xlsx")
READ_DPI = 200
SECOND_SCALE = 1.35
THIRD_SCALE = 2.0
ENOUGH = 0.93  # przy tylu zgodnych slowach trzeci odczyt juz nic nie daje
MAX_SIDE = 5000  # wieksze strony (plany, mapy) sa zmniejszane, zeby nie zabraklo pamieci

Word = list[Any]  # [x0, y0, x1, y1, tekst, pewne 1/0] w punktach, na wyprostowanej stronie


class ReaderError(RuntimeError):
    pass


# ============================================================ SCIEZKI I JEZYKI (PORTABLE + EXE)
def _tessdata_dirs() -> list[Path]:
    candidates = [
        os.environ.get("TESSDATA_PREFIX"),
        HERE / "tessdata",
        BUNDLE_DIR / "tessdata",
        Path(__file__).resolve().parent / "tessdata",
    ]
    out: list[Path] = []
    for raw in candidates:
        if raw:
            p = Path(raw)
            if p.is_dir() and p not in out:
                out.append(p)
    return out


def resolve_tessdata(lang: str = "pol") -> Path:
    parts = [p.strip() for p in lang.split("+") if p.strip()]
    for folder in _tessdata_dirs():
        if all((folder / f"{part}.traineddata").is_file() for part in parts):
            return folder
    return TESSDATA


def available_languages() -> list[str]:
    found: set[str] = set()
    for folder in _tessdata_dirs():
        for f in folder.glob("*.traineddata"):
            if f.stem != "osd":
                found.add(f.stem)
    ordered = [code for code in ("pol", "eng") if code in found]
    ordered += sorted(found - set(ordered))
    if "pol" in found and "eng" in found:
        ordered.append("pol+eng")
    return ordered or ["pol"]


def check_language(lang: str) -> Path:
    parts = [p.strip() for p in lang.split("+") if p.strip()]
    if not parts:
        raise ReaderError(kom("Nie podano języka odczytu."))
    folder = resolve_tessdata(lang)
    for part in parts:
        if not (folder / f"{part}.traineddata").is_file():
            raise ReaderError(kom("Brak pliku języka {code}.traineddata w folderze tessdata.", code=part))
    return folder


# ============================================================ AUDYT I ULEPSZANIE OBRAZU (BEZ MODELI AI)
def audit_image(img: np.ndarray, dpi: int = READ_DPI) -> dict[str, Any]:
    """Szybka diagnoza jakosci skanu na czystym numpy: kontrast, cien/gradient tla, czarne brzegi, niska rozdzielczosc."""
    if img.size == 0:
        return {"contrast": 0.0, "shadow_span": 0.0, "dark_border": False, "faded": False, "low_dpi": dpi < 150}
    step = max(1, min(img.shape) // 360)
    small = img[::step, ::step]
    p10, p50, p85 = (float(x) for x in np.percentile(small, (10, 50, 85)))
    contrast = round(p85 - p10, 1)

    gh, gw = min(6, small.shape[0]), min(6, small.shape[1])
    tiles: list[float] = []
    if gh >= 2 and gw >= 2:
        ys = np.linspace(0, small.shape[0], gh + 1, dtype=int)
        xs = np.linspace(0, small.shape[1], gw + 1, dtype=int)
        for r in range(gh):
            for c in range(gw):
                blk = small[ys[r] : ys[r + 1], xs[c] : xs[c + 1]]
                if blk.size >= 16:
                    tiles.append(float(np.percentile(blk, 82)))
    shadow_span = round(max(tiles) - min(tiles), 1) if len(tiles) >= 4 else 0.0

    bh = max(2, int(small.shape[0] * 0.028))
    bw = max(2, int(small.shape[1] * 0.028))
    strips = (small[:bh, :], small[-bh:, :], small[:, :bw], small[:, -bw:])
    dark_thresh = max(60.0, p85 - 70.0)
    dark_border = any(float((s < dark_thresh).mean()) > 0.48 for s in strips if s.size)

    return {
        "contrast": contrast,
        "paper": round(p85, 1),
        "median": round(p50, 1),
        "shadow_span": shadow_span,
        "dark_border": bool(dark_border),
        "faded": bool(contrast < 65.0 and p85 > 170.0),
        "low_dpi": bool(dpi < 150),
    }


def clean_margins(img: np.ndarray) -> np.ndarray:
    """Usuwa czarne paski skanera i cienie na samym brzegu kartki (zewnetrzne 3%), nie dotykajac wnetrza strony."""
    h, w = img.shape
    if h < 64 or w < 64:
        return img
    paper = int(np.percentile(img, 80))
    dark_cut = max(55, paper - 65)
    out = img.copy()
    bh, bw = max(2, int(h * 0.03)), max(2, int(w * 0.03))

    for r in range(bh):
        if float((out[r, :] < dark_cut).mean()) > 0.42:
            out[r, out[r, :] < paper] = paper
        else:
            break
    for r in range(h - 1, h - 1 - bh, -1):
        if float((out[r, :] < dark_cut).mean()) > 0.42:
            out[r, out[r, :] < paper] = paper
        else:
            break
    for c in range(bw):
        if float((out[:, c] < dark_cut).mean()) > 0.42:
            out[out[:, c] < paper, c] = paper
        else:
            break
    for c in range(w - 1, w - 1 - bw, -1):
        if float((out[:, c] < dark_cut).mean()) > 0.42:
            out[out[:, c] < paper, c] = paper
        else:
            break
    return out


def flatten_shadow(img: np.ndarray, grid: int = 14) -> np.ndarray:
    """Wyrownuje cien grzbietu ksiazki i nierowne oswietlenie zdjecia z telefonu przez lokalna mape bieli papieru."""
    h, w = img.shape
    if h < 48 or w < 48:
        return img
    gh = max(3, min(grid, h // 16))
    gw = max(3, min(grid, w // 16))
    ys = np.linspace(0, h, gh + 1, dtype=int)
    xs = np.linspace(0, w, gw + 1, dtype=int)
    bg_grid = np.empty((gh, gw), dtype=np.float32)
    global_paper = float(np.percentile(img[::4, ::4], 82))
    for r in range(gh):
        for c in range(gw):
            patch = img[ys[r] : ys[r + 1] : 2, xs[c] : xs[c + 1] : 2]
            bg_grid[r, c] = float(np.percentile(patch, 84)) if patch.size else global_paper

    # Dwuliniowa interpolacja siatki tla do pelnego rozmiaru obrazu w czystym numpy
    ry = np.linspace(0, gh - 1, h, dtype=np.float32)
    rx = np.linspace(0, gw - 1, w, dtype=np.float32)
    y0 = np.floor(ry).astype(np.int32)
    x0 = np.floor(rx).astype(np.int32)
    y1 = np.minimum(y0 + 1, gh - 1)
    x1 = np.minimum(x0 + 1, gw - 1)
    wy = (ry - y0)[:, None]
    wx = (rx - x0)[None, :]

    top = bg_grid[y0][:, x0] * (1.0 - wx) + bg_grid[y0][:, x1] * wx
    bot = bg_grid[y1][:, x0] * (1.0 - wx) + bg_grid[y1][:, x1] * wx
    bg = np.maximum(45.0, top * (1.0 - wy) + bot * wy)

    norm = np.clip(img.astype(np.float32) * (246.0 / bg), 0.0, 255.0)
    return norm.astype(np.uint8)


# ============================================================ OBRAZ I ODCZYT
def scan_kind(page: pymupdf.Page) -> str:
    """Co jest na stronie. Pusty napis oznacza zwykly tekst, ktorego nie trzeba czytac z obrazu.

    skan       obraz i prawie brak tekstu (progi z page_scan.py),
    obca       skan z niewidocznym tekstem z innego programu OCR; nie wiadomo, ile w nim bledow, wiec czytamy od nowa,
    uszkodzona tekst jest, ale zamiast liter ma znaki zastepcze,
    mieszana   skan, na ktorym ktos dodal troche prawdziwego tekstu (podpis elektroniczny, pieczec wplywu, numer strony).
    """
    text = re.sub(r"\s+", " ", page.get_text()).strip()
    area = max(1.0, abs(page.rect.get_area()))
    shares = [abs((pymupdf.Rect(i["bbox"]) & page.rect).get_area()) / area for i in page.get_image_info()]
    top = max(shares, default=0.0)
    if len(text) < 40:
        return "skan" if top >= 0.30 or sum(shares) >= 0.45 else ""
    broken = sum(c == "\ufffd" or "\ue000" <= c <= "\uf8ff" for c in text)
    if broken > 0.10 * len(text):
        return "uszkodzona"
    if top < 0.60:
        return ""
    hidden = seen = 0
    for span in page.get_texttrace():
        n = len(span["chars"])
        hidden += n if span["type"] == 3 else 0
        seen += n
    if seen and hidden >= 0.8 * seen:
        return "obca"
    return "mieszana" if len(text) < 400 else ""


def is_scan(page: pymupdf.Page) -> bool:
    return bool(scan_kind(page))


def _gray(
    page: pymupdf.Page,
    matrix: pymupdf.Matrix,
    no_colour: bool,
    clip: pymupdf.Rect | None = None,
) -> tuple[np.ndarray, int, int]:
    pix = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csRGB, alpha=False, clip=clip)
    rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * 3].reshape(pix.h, pix.w, 3)
    # Najjasniejszy kanal: kolorowa pieczatka i podpis znikaja, czarny druk zostaje
    img = rgb.max(axis=2) if no_colour else (rgb @ np.array([77, 150, 29], np.uint32) >> 8).astype(np.uint8)
    return img, pix.x, pix.y


def _stretch(img: np.ndarray) -> np.ndarray:
    """Papier na bialo, druk na czarno. Progi z samej strony, wiec dziala tez na szarych kserokopiach."""
    ink, paper = np.percentile(img, 1), np.percentile(img, 70)
    if paper - ink < 40:
        return img
    lut = np.clip((np.arange(256) - ink) * 255.0 / max(1.0, (paper - ink) * 0.92), 0, 255).astype(np.uint8)
    return lut[img]


def _runs(dark: np.ndarray, length: int) -> np.ndarray:
    """Punkty lezace na poziomej kresce o podanej dlugosci (z tolerancja drobnych przerw)."""
    if dark.shape[1] <= length:
        return np.zeros_like(dark)
    acc = np.zeros((dark.shape[0], dark.shape[1] + 1), np.int32)
    np.cumsum(dark, axis=1, dtype=np.int32, out=acc[:, 1:])
    full = (acc[:, length:] - acc[:, :-length]) >= 0.94 * length  # poczatki pelnych okien
    mark = np.zeros((dark.shape[0], dark.shape[1] + 1), np.int32)
    mark[:, : full.shape[1]] += full
    mark[:, length : length + full.shape[1]] -= full[:, : mark.shape[1] - length]
    return np.cumsum(mark, axis=1)[:, :-1] > 0


def _grow(mask: np.ndarray, n: int, axis: int) -> np.ndarray:
    out = mask.copy()
    for k in range(1, n + 1):
        out |= np.roll(mask, k, axis) | np.roll(mask, -k, axis)
    return out


def remove_rules(img: np.ndarray, dpi: int) -> np.ndarray:
    """Usuwa linie tabel. Bez tego kratka skleja sie z literami i liczbami, a odczyt tabel jest bezuzyteczny."""
    dark = img < min(200, int(np.percentile(img, 70)) - 25)
    # Kreska musi byc cienka: gruby ciemny pasek to tlo naglowka albo zdjecie
    solid = _runs(dark, dpi // 2) & (np.roll(dark, dpi // 14, 0) & np.roll(dark, -(dpi // 14), 0))
    flat = _runs(dark, dpi // 2) & ~solid
    t = dark.T
    solid_v = _runs(t, int(dpi * 0.32)) & (np.roll(t, dpi // 14, 0) & np.roll(t, -(dpi // 14), 0))
    tall = (_runs(t, int(dpi * 0.32)) & ~solid_v).T
    if flat.sum() + tall.sum() < dpi:
        return img
    out = img.copy()
    out[_grow(flat, 1, 0) | _grow(tall, 2, 1)] = int(np.percentile(img, 70))
    return out


def _cluster_1d(indices: np.ndarray, max_gap: int = 4) -> list[float]:
    if indices.size == 0:
        return []
    groups: list[list[int]] = [[int(indices[0])]]
    for idx in indices[1:]:
        val = int(idx)
        if val - groups[-1][-1] <= max_gap:
            groups[-1].append(val)
        else:
            groups.append([val])
    return [sum(g) / len(g) for g in groups]


def detect_table_grid(img: np.ndarray, dpi: int, zoom: float) -> dict[str, list[float]] | None:
    """v2.0.3 (Zadanie 6): zapamietuje polozenie pionowych i poziomych linii siatki tabeli przed remove_rules."""
    if img.size == 0 or zoom <= 0:
        return None
    dark = img < min(200, int(np.percentile(img, 70)) - 25)
    solid = _runs(dark, dpi // 2) & (np.roll(dark, dpi // 14, 0) & np.roll(dark, -(dpi // 14), 0))
    flat_raw = _runs(dark, dpi // 2) & ~solid
    t = dark.T
    solid_v = _runs(t, int(dpi * 0.32)) & (np.roll(t, dpi // 14, 0) & np.roll(t, -(dpi // 14), 0))
    tall_raw = (_runs(t, int(dpi * 0.32)) & ~solid_v).T
    if flat_raw.sum() + tall_raw.sum() < dpi:
        return None

    # Poszerzenie jak w remove_rules kompensuje delikatny skos skanu przy rzutowaniu kresek na osie X/Y
    flat = _grow(flat_raw, 1, 0)
    tall = _grow(tall_raw, 2, 1)

    v_prof = tall.sum(axis=0)
    max_v = int(v_prof.max()) if v_prof.size else 0
    if max_v < int(dpi * 0.32):
        return None
    v_thresh = max(int(dpi * 0.32), min(int(dpi * 0.65), int(0.42 * max_v)))
    v_xs_px = _cluster_1d(np.flatnonzero(v_prof >= v_thresh), max_gap=max(4, dpi // 32))
    if len(v_xs_px) < 3:
        return None

    cols_pt = [round(px / zoom, 2) for px in v_xs_px]
    clean_cols = [cols_pt[0]]
    for cx in cols_pt[1:]:
        if cx - clean_cols[-1] >= 8.0:
            clean_cols.append(cx)
    if len(clean_cols) < 3 or (clean_cols[-1] - clean_cols[0]) < 150.0:
        return None

    x0_px = max(0, int(round(clean_cols[0] * zoom)) - 2)
    x1_px = min(img.shape[1], int(round(clean_cols[-1] * zoom)) + 3)
    t_width = max(1, x1_px - x0_px)

    # Zasieg pionowy tabeli wyznaczaja pionowe linie siatki (odrzuca kreski naglowka/stopki poza tabela)
    ys_tall = np.flatnonzero(tall[:, x0_px:x1_px].sum(axis=1) >= max(6, len(clean_cols)))
    if ys_tall.size < 2:
        return None
    pad_y = max(6, dpi // 20)
    y0_px = max(0, int(ys_tall[0]) - pad_y)
    y1_px = min(img.shape[0], int(ys_tall[-1]) + pad_y + 1)

    h_prof = np.zeros(img.shape[0], dtype=np.int32)
    h_prof[y0_px:y1_px] = flat[y0_px:y1_px, x0_px:x1_px].sum(axis=1)
    h_ys_px = _cluster_1d(np.flatnonzero(h_prof >= 0.52 * t_width), max_gap=max(4, dpi // 36))
    if len(h_ys_px) < 2:
        return None

    rows_pt = [round(py / zoom, 2) for py in h_ys_px]
    clean_rows = [rows_pt[0]]
    for ry in rows_pt[1:]:
        if ry - clean_rows[-1] >= 5.0:
            clean_rows.append(ry)
    if len(clean_rows) < 2:
        return None
    return {"cols": clean_cols, "rows": clean_rows}


def _small_components_mask(dark: np.ndarray, max_area: int) -> np.ndarray:
    """v2.0.3 (Zadanie 2): 8-spojne plamki czerni o polu <= max_area w czystym numpy + RLE Union-Find (bez scipy/cv2)."""
    h, w = dark.shape
    if h == 0 or w == 0 or max_area <= 0:
        return np.zeros_like(dark, dtype=bool)
    padded = np.empty((h, w + 2), dtype=np.int8)
    padded[:, 0] = 0
    padded[:, 1:-1] = dark
    padded[:, -1] = 0
    diff = np.diff(padded, axis=1)
    r_starts, x_starts = np.nonzero(diff == 1)
    _, x_ends = np.nonzero(diff == -1)
    n_runs = len(r_starts)
    if n_runs == 0:
        return np.zeros_like(dark, dtype=bool)

    lengths = (x_ends - x_starts).astype(np.int32)
    parent = list(range(n_runs))
    size = lengths.tolist()
    row_counts = np.bincount(r_starts, minlength=h)
    row_offsets = np.zeros(h + 1, dtype=np.int32)
    np.cumsum(row_counts, out=row_offsets[1:])
    xs_list = x_starts.tolist()
    xe_list = x_ends.tolist()
    ro_list = row_offsets.tolist()

    for r in range(1, h):
        a0, a_end = ro_list[r - 1], ro_list[r]
        b0, b_end = ro_list[r], ro_list[r + 1]
        if a0 == a_end or b0 == b_end:
            continue
        ia, ib = a0, b0
        while ia < a_end and ib < b_end:
            xa0, xa1 = xs_list[ia], xe_list[ia]
            xb0, xb1 = xs_list[ib], xe_list[ib]
            if xa1 < xb0:
                ia += 1
            elif xb1 < xa0:
                ib += 1
            else:
                ra, rb = ia, ib
                while parent[ra] != ra:
                    parent[ra] = parent[parent[ra]]
                    ra = parent[ra]
                while parent[rb] != rb:
                    parent[rb] = parent[parent[rb]]
                    rb = parent[rb]
                if ra != rb:
                    if size[ra] < size[rb]:
                        ra, rb = rb, ra
                    parent[rb] = ra
                    size[ra] += size[rb]
                if xa1 <= xb1:
                    ia += 1
                else:
                    ib += 1

    keep_run = np.zeros(n_runs, dtype=bool)
    for i in range(n_runs):
        ri = i
        while parent[ri] != ri:
            ri = parent[ri]
        if size[ri] <= max_area:
            keep_run[i] = True
    if not keep_run.any():
        return np.zeros_like(dark, dtype=bool)

    out_mark = np.zeros((h, w + 1), dtype=np.int32)
    np.add.at(out_mark, (r_starts[keep_run], x_starts[keep_run]), 1)
    np.add.at(out_mark, (r_starts[keep_run], x_ends[keep_run]), -1)
    return np.cumsum(out_mark, axis=1)[:, :-1] > 0


def _box_density(mask: np.ndarray, win: int = 61) -> np.ndarray:
    """Srednia gestosc maski w oknie win x win przez dwuwymiarowa sume prefiksowa."""
    h, w = mask.shape
    half = win // 2
    ii = np.zeros((h + 1, w + 1), dtype=np.int32)
    np.cumsum(np.cumsum(mask, axis=0, dtype=np.int32), axis=1, dtype=np.int32, out=ii[1:, 1:])
    ys = np.arange(h)
    xs = np.arange(w)
    y0 = np.maximum(0, ys - half)
    y1 = np.minimum(h, ys + half + 1)
    x0 = np.maximum(0, xs - half)
    x1 = np.minimum(w, xs + half + 1)
    sums = ii[y1[:, None], x1[None, :]] - ii[y0[:, None], x1[None, :]] - ii[y1[:, None], x0[None, :]] + ii[y0[:, None], x0[None, :]]
    areas = ((y1 - y0)[:, None] * (x1 - x0)[None, :]).astype(np.float32)
    return sums / areas


def _morph_open_2x2(dark: np.ndarray) -> np.ndarray:
    """Otwarcie morfologiczne 2x2 odklejajace kropki rastra od krawedzi liter."""
    h, w = dark.shape
    if h < 2 or w < 2:
        return dark.copy()
    er = dark[:-1, :-1] & dark[1:, :-1] & dark[:-1, 1:] & dark[1:, 1:]
    out = np.zeros_like(dark, dtype=bool)
    out[:-1, :-1] |= er
    out[1:, :-1] |= er
    out[:-1, 1:] |= er
    out[1:, 1:] |= er
    return out


def clean_halftone_300(img300: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool]:
    """Usuwa kropkowane tlo (raster CCITT) na obrazie 300 dpi, zostawiajac obszar poza strefa rastra bez zmian."""
    if img300.size == 0:
        return img300, np.zeros_like(img300, dtype=bool), False
    dark = img300 < 128
    specks = _small_components_mask(dark, 12)
    if int(specks.sum()) < 80:
        return img300, np.zeros_like(dark), False
    dark_dens = _box_density(dark, 61)
    # Gdy ponad 3,5% strony to zalane czernia plamy ksero (>0,42), wycinanie dziur pogarsza segmentacje calej strony
    if float((dark_dens > 0.42).mean()) > 0.035:
        return img300, np.zeros_like(dark), False
    dens = _box_density(specks, 61)
    raw_zone = (dens > 0.03) & (dark_dens < 0.46)
    if int(raw_zone.sum()) < 2500:
        return img300, np.zeros_like(dark), False
    zone = raw_zone & ~_small_components_mask(raw_zone, 2500)
    if int(zone.sum()) < 2500:
        return img300, np.zeros_like(dark), False

    work = dark & ~(specks & zone)
    opened = _morph_open_2x2(work)
    work = np.where(zone, opened, work)
    rem = _small_components_mask(work, 20)
    work = work & ~(rem & zone)

    paper = np.uint8(max(245, int(np.percentile(img300, 75))))
    out = np.where(zone, np.where(work, img300, paper), img300)
    return out, zone, True


def _build_halftone_patch(page: pymupdf.Page, turn_skew_deg: float, clip: pymupdf.Rect | None = None) -> tuple[np.ndarray, np.ndarray] | None:
    target = (clip & page.rect) if clip is not None else page.rect
    zoom300 = min(300.0 / 72.0, MAX_SIDE / max(1.0, target.width, target.height))
    img300, _, _ = _gray(page, pymupdf.Matrix(zoom300, zoom300).prerotate(turn_skew_deg), False, clip=clip)
    cleaned, zone, has_raster = clean_halftone_300(img300)
    return (cleaned, zone) if has_raster else None


def _apply_halftone_patch(img: np.ndarray, patch: tuple[np.ndarray, np.ndarray] | None) -> np.ndarray:
    """Podmienia wylacznie piksele w strefie rastra; poza strefa oryginalne renderowanie danego przebiegu zostaje nietkniete."""
    if patch is None:
        return img
    clean300, zone300 = patch
    h, w = img.shape
    sh, sw = clean300.shape
    if (h, w) == (sh, sw):
        out = img.copy()
        out[zone300] = clean300[zone300]
        return out
    ry = np.linspace(0, sh - 1, h, dtype=np.float32)
    rx = np.linspace(0, sw - 1, w, dtype=np.float32)
    yi = np.rint(ry).astype(np.int32)
    xi = np.rint(rx).astype(np.int32)
    zone_m = zone300[yi[:, None], xi[None, :]]
    if not zone_m.any():
        return img
    y0 = np.floor(ry).astype(np.int32)
    x0 = np.floor(rx).astype(np.int32)
    y1 = np.minimum(y0 + 1, sh - 1)
    x1 = np.minimum(x0 + 1, sw - 1)
    wy = (ry - y0)[:, None]
    wx = (rx - x0)[None, :]
    c_f = clean300.astype(np.float32)
    top = c_f[y0][:, x0] * (1.0 - wx) + c_f[y0][:, x1] * wx
    bot = c_f[y1][:, x0] * (1.0 - wx) + c_f[y1][:, x1] * wx
    sampled = np.rint(top * (1.0 - wy) + bot * wy).astype(np.uint8)
    out = img.copy()
    out[zone_m] = sampled[zone_m]
    return out


def distrust_numbers_on_halftone(words: list[list[Any]], zone: np.ndarray, shape: tuple[int, int]) -> None:
    """Liczba lezaca na kropkowanym tle nigdy nie jest pewna.

    Czyszczenie kropek gubi tam przecinki, minusy i kawalki cyfr jednakowo we wszystkich odczytach,
    wiec zgoda odczytow niczego nie dowodzi. words: polozenie w pikselach obrazu o rozmiarze shape.
    """
    ky, kx = zone.shape[0] / shape[0], zone.shape[1] / shape[1]
    for w in words:
        if w[5] and re.search(r"\d", w[4]):
            pad = 0.25 * (w[3] - w[1])
            y0, y1 = max(0, int((w[1] - pad) * ky)), max(0, int((w[3] + pad) * ky) + 1)
            x0, x1 = max(0, int((w[0] - pad) * kx)), max(0, int((w[2] + pad) * kx) + 1)
            if zone[y0:y1, x0:x1].any():
                w[5] = 0


def _soften(img: np.ndarray) -> np.ndarray:
    """Lekkie rozmycie: kropkowane szare tlo naglowkow zlewa sie w rowna szarosc, a litery zostaja."""
    f = np.pad(img.astype(np.uint16), 1, mode="edge")
    f = f[:-2] + 2 * f[1:-1] + f[2:]
    return ((f[:, :-2] + 2 * f[:, 1:-1] + f[:, 2:]) >> 4).astype(np.uint8)


def skew_angle(img: np.ndarray) -> float:
    """Przechyl skanu w stopniach. Przy dobrym kacie wiersze daja najostrzejszy profil jasnosci."""
    step = max(1, img.shape[1] // 700)
    small = 255.0 - img[::step, ::step]
    small[small < 90] = 0
    if small.sum() < 1000:
        return 0.0
    cols = np.arange(small.shape[1]) - small.shape[1] / 2
    ys, xs = np.nonzero(small)

    def score(deg: float) -> float:
        rows = (ys - np.tan(np.radians(deg)) * cols[xs]).astype(np.int32)
        prof = np.bincount(rows - rows.min()).astype(np.float64)
        return float(((prof[1:] - prof[:-1]) ** 2).sum())

    best = max(np.arange(-4, 4.01, 0.5), key=score)
    best = max(np.arange(best - 0.4, best + 0.41, 0.1), key=score)
    return float(best) if abs(best) >= 0.3 and score(best) > 1.05 * score(0.0) else 0.0


def _ocr(img: np.ndarray, dpi: int, lang: str) -> list[list[Any]]:
    """Slowa z polozeniem w pikselach. Tesseract jest wbudowany w PyMuPDF, potrzebny jest tylko plik jezyka."""
    h, w = img.shape
    tess_dir = resolve_tessdata(lang)
    pix = pymupdf.Pixmap(pymupdf.csRGB, w, h, np.repeat(img[:, :, None], 3, 2).tobytes(), False)
    pix.set_dpi(dpi, dpi)
    with pymupdf.open("pdf", pix.pdfocr_tobytes(language=lang, tessdata=str(tess_dir))) as doc:
        page = doc[0]
        k = w / page.rect.width
        return [[x[0] * k, x[1] * k, x[2] * k, x[3] * k, t] for x in page.get_text("words", sort=False) if (t := _tidy(x[4]))]


def _thin(img: np.ndarray) -> np.ndarray:
    """Wygladza i odchudza zlany druk (grube ksero), zeby sasiednie litery sie rozkleily."""
    for _ in range(4):
        img = _soften(img)
    for axis in (0, 1):
        img = np.maximum(img, np.roll(img, 1, axis))
    return img


def split_glued_thousands(words: list[list[Any]], columns: Sequence[float] = ()) -> list[list[Any]]:
    """'1318' + '565,19' to 1 318 565,19. Bez rozdzielenia dalsze programy widza kwote 565,19.

    Rozdziela tylko wtedy, gdy przerwa jest zwykla spacja w kwocie i nie przechodzi tedy linia kolumny.
    """
    out: list[list[Any]] = []
    for line in page_lines(words):
        for w, nxt in zip(line, [*line[1:], None], strict=True):
            m = re.fullmatch(r"([-–−+]?)(\d{4,6})", w[4])
            gap = nxt[0] - w[2] if nxt else 1e9
            if (
                m and nxt and re.fullmatch(r"\d{3},\d{2}[.,;)]?", nxt[4])
                and gap < 0.6 * min(w[3] - w[1], nxt[3] - nxt[1])
                and not any(w[2] - 1 <= c <= nxt[0] + 1 for c in columns)
            ):
                head, tail = m.group(1) + m.group(2)[:-3], m.group(2)[-3:]
                cut = w[0] + (w[2] - w[0]) * len(head) / (len(head) + 3)
                pad = 0.02 * (w[2] - w[0])
                out += [[w[0], w[1], cut - pad, w[3], head, *w[5:]], [cut + pad, w[1], w[2], w[3], tail, *w[5:]]]
            else:
                out.append(w)
    return out


SECOND_DPI = 300
WEAK_PAGE = 0.80
OBJECTION = 0.90  # od tej pewnosci sprzeciw drugiego silnika odbiera pewnosc zwyklemu slowu


def _confirms(candidate: str, text: str) -> bool:
    """Czy drugi silnik przeczytal to samo. Spacja miedzy tysiacami i kreska tabeli na brzegu nie sa roznica, przecinek i minus sa."""
    if not re.search(r"\w", text):
        return False
    if re.search(r"\d", candidate) and not re.search(r"[^\W\d_]", candidate):
        text = re.sub(r"(?<=\d) (?=\d)", "", text.strip(" |[]"))
    return _same_word(candidate, text)


def second_opinion(
    words: list[list[Any]],
    variants: dict[str, list[str]],
    view: np.ndarray,
    scale: float,
    strict: bool = False,
) -> int:
    """Kazde slowo czyta jeszcze raz drugi silnik. Zmienia words (tekst i pewnosc) na miejscu, zwraca liczbe zgodnych slow.

    Liczby i slowa wielka litera (nazwiska) sa pewne tylko wtedy, gdy oba silniki przeczytaly to samo.
    Zwykle slowo zachowuje pewnosc z Tesseracta, chyba ze drugi silnik jest pewny czegos innego.
    Niepewne slowo staje sie pewne, gdy drugi silnik potwierdza jeden z odczytow Tesseracta.
    strict: slaba strona, na ktorej powtorzony odczyt Tesseracta niczego nie dowodzi. Pewne jest tylko to, co potwierdza oba silniki.
    view: obraz strony, scale: ile jego pikseli przypada na jednostke words.
    """
    index = {id(w): i for i, w in enumerate(words)}
    lines = page_lines(words)

    def look(wanted: set[int] | None, side: float, share: float, up: float) -> dict[int, tuple[str, float]]:
        """Wycinki slow: margines boczny side (w wysokosciach slowa), najwyzej share odstepu do sasiada, gora i dol up."""
        jobs: list[int] = []
        crops: list[np.ndarray] = []
        for line in lines:
            for k, w in enumerate(line):
                if wanted is not None and index[id(w)] not in wanted:
                    continue
                h = w[3] - w[1]
                left = min(side * h, max(0.0, w[0] - line[k - 1][2]) * share) if k else side * h
                right = min(side * h, max(0.0, line[k + 1][0] - w[2]) * share) if k + 1 < len(line) else side * h
                y0, y1 = max(0, int((w[1] - up * h) * scale)), int((w[3] + up * h) * scale)
                x0, x1 = max(0, int((w[0] - left) * scale)), int((w[2] + right) * scale)
                crop = view[y0:y1, x0:x1]
                if crop.shape[0] > 5 and crop.shape[1] > 3:
                    jobs.append(index[id(w)])
                    crops.append(crop)
        return dict(zip(jobs, ds.read_crops(crops), strict=True))

    def confirmed(i: int, text: str) -> str | None:
        return next((c for c in (words[i][4], *variants.get(str(i), ())) if _confirms(c, text)), None)

    answers = look(None, 0.35, 0.5, 0.18)
    # Sporne liczby jeszcze raz, z innym wycieciem: zbyt ciasna ramka ucina ostatnia cyfre. Nie na slabej stronie, tam druga proba czesciej trafia w blad
    doubt = {i for i, (text, _) in answers.items() if re.search(r"\d", words[i][4]) and confirmed(i, text) is None} if not strict else set()
    if doubt:
        for i, (text, conf) in look(doubt, 0.7, 0.8, 0.10).items():
            if confirmed(i, text) is not None:
                answers[i] = (text, conf)
    agreed = 0
    for i, (text, conf) in answers.items():
        w = words[i]
        match = confirmed(i, text)
        if match is None and re.sub(r"[.,;:|]+$", "", w[4]) == "000" and re.fullmatch(r"0[.,]00", text.strip(" |[]")):
            match = "0,00"  # Tesseract zgubil przecinek. Zapis 000 nie istnieje, a cyfry zgadzaja sie w obu silnikach
        if match is not None:
            w[4], w[5] = match, 1
            agreed += 1
            variants.pop(str(i), None)
            continue
        hard = re.search(r"\d", w[4]) or re.match(r"\W*[A-ZŻŹĆĄŚĘŁÓŃ]", w[4])
        if w[5] and (strict or hard or conf >= OBJECTION):
            w[5] = 0
        if not w[5] and re.search(r"\w", text):
            seen = variants.setdefault(str(i), [w[4]])
            if text not in seen:
                seen.append(text)
    return agreed


_ODD_NUMBER = re.compile(r"[-–−+(]?(?:\d*\d{3}\.\d{2}|\d{7,8})[)%]?[.,;:]?")


def distrust_odd_numbers(words: list[list[Any]]) -> None:
    """'871.96' to w polskim dokumencie prawie zawsze 871,96 z zamazanym przecinkiem, a '15203251' to 152 032,51.

    Na slabym skanie oba silniki myla sie tu tak samo, wiec ich zgoda nie wystarcza. Daty i numery (12.05, 1.10) zostaja.
    """
    for w in words:
        if w[5] and _ODD_NUMBER.fullmatch(w[4]):
            w[5] = 0
    for line in page_lines(words):
        for before, w in zip([None, *line], line, strict=False):
            # '000' ma sens tylko jako koniec kwoty '49 000'. Samo to 0,00 bez przecinka
            tail = before is not None and re.search(r"\d$", before[4]) and w[0] - before[2] < 0.8 * (w[3] - w[1])
            if w[5] and re.fullmatch(r"000[.,;:]?", w[4]) and not tail:
                w[5] = 0


def overlay_layer(words: list[list[Any]], layer: list[list[Any]]) -> list[list[Any]]:
    """Prawdziwy tekst z pliku zastepuje odczyt z obrazu w tym samym miejscu."""
    grid = _Grid(layer)
    return [w for w in words if not grid.near(w)] + layer


def _tidy(text: str) -> str:
    """Resztki linii tabeli przyklejone do slowa: '_Zakup', '|4210', '"4210'."""
    text = unicodedata.normalize("NFC", text).strip("_|¦")
    return re.sub(r'^["„”\']+(?=\d)', "", text)


def _noise(text: str) -> bool:
    return not re.search(r"\w", text) and text not in {"-", "–", "—", "%", "§", "&", "+", "="}


def _good(words: list[list[Any]]) -> int:
    """Ile jest slow wygladajacych jak tekst. Sluzy do wyboru obrotu strony i lepszego z dwoch odczytow."""
    return sum(
        len(w[4])
        for w in words
        if re.fullmatch(r"[„(\"]?(?:[A-ZŻŹĆĄŚĘŁÓŃ]?[a-zżźćńółęąś]{2,}|[A-ZŻŹĆĄŚĘŁÓŃ]{3,}|\d[\d.,/:-]*)[.,;:)\"”]*", w[4])
    )


_COMMON = frozenset(["na", "do", "nr", "od", "dla", "oraz", "się", "jest", "nie", "za", "przez", "po", "ze", "the", "of", "and", "to", "in", "is", "for"])


def _upright(words: list[list[Any]]) -> float:
    """Czy to tekst, czy litery do gory nogami. Rozstrzygaja zwykle krotkie slowa."""
    return _good(words) + 30 * sum(w[4].lower() in _COMMON for w in words)


def _cover(a: list[Any], b: list[Any]) -> float:
    """Jaka czesc mniejszej ramki lezy w drugiej."""
    ix, iy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if ix <= 0 or iy <= 0:
        return 0.0
    return ix * iy / max(1e-6, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def _num_token(text: str) -> str:
    """Normalizacja liczby/kwoty: zachowuje minus, przecinek, kropke, procent, paragraf i ukosnik."""
    t = re.sub(r"[–—−]", "-", unicodedata.normalize("NFC", text)).strip()
    t = re.sub(r'^["„”\'(\[{]+|["„”\')\]};:!?]+$', "", t)
    return t.casefold()


def _same_word(a: str, b: str) -> bool:
    """v2.0: W liczbach i kwotach minus, przecinek i kropka musza sie zgadzac (-1000,00 != 1000,00; 32350 != 323,50)."""
    if re.search(r"\d", a) or re.search(r"\d", b):
        return _num_token(a) == _num_token(b)
    norm = [re.sub(r"[^\w]", "", x).lower() for x in (a, b)]
    return norm[0] == norm[1]


_SHORT = frozenset(["a", "i", "o", "u", "w", "z", "na", "do", "od", "ze", "we", "to", "za", "po", "co", "ul", "nr", "zł", "ha", "km", "cm", "mm", "r", "p", "im", "st", "gr", "dz", "al", "os", "ma", "że", "tj", "np"])


def _speck(text: str) -> bool:
    """Paproch, brzeg pieczatki albo dziurka po dziurkaczu odczytane jako jedna czy dwie litery, i to tylko za jednym razem."""
    core = re.sub(r"[^\w]", "", text)
    return len(core) <= 2 and not core.isdigit() and core.lower() not in _SHORT


class _Grid:
    """Szybkie szukanie sasiednich ramek."""

    def __init__(self, words: Iterable[list[Any]], cell: float = 60.0) -> None:
        self.cell = cell
        self.data: dict[tuple[int, int], list[list[Any]]] = {}
        for w in words:
            self.add(w)

    def _keys(self, w: list[Any]) -> Iterable[tuple[int, int]]:
        for i in range(int(w[0] // self.cell), int(w[2] // self.cell) + 1):
            for j in range(int(w[1] // self.cell), int(w[3] // self.cell) + 1):
                yield i, j

    def add(self, w: list[Any]) -> None:
        for k in self._keys(w):
            self.data.setdefault(k, []).append(w)

    def near(self, w: list[Any]) -> list[list[Any]]:
        out = {id(o): o for k in self._keys(w) for o in self.data.get(k, ())}
        mid, h = w[1] + w[3], w[3] - w[1]  # za wysoka ramka z sasiedniego wiersza to nie to samo slowo
        return [o for o in out.values() if _cover(w, o) > 0.45 and abs(o[1] + o[3] - mid) < 1.1 * min(h, o[3] - o[1])]


def _single(words: list[list[Any]]) -> list[list[Any]]:
    """Tesseract czasem czyta ten sam wiersz dwa razy. Zostaje czytelniejsze slowo."""
    grid, out = _Grid([]), []
    for w in sorted((w for w in words if not _noise(w[4])), key=lambda w: (-_good([w]), -(w[2] - w[0]))):
        if not grid.near(w):
            grid.add(w)
            out.append(w)
    return out


def merge_readings_with_variants(*readings: list[list[Any]]) -> tuple[list[list[Any]], dict[str, list[str]]]:
    """Laczenie odczytow wraz z lista wariantow z poszczegolnych przebiegow dla okna korekty zoltych slow."""
    reads = sorted((_single(x) for x in readings), key=_good, reverse=True)
    grids = [_Grid(x) for x in reads]
    out: list[list[Any]] = []
    variants: dict[str, list[str]] = {}
    placed = _Grid([])
    for i, words in enumerate(reads):
        # Grupy tysieczne jednej kwoty w przebiegu i (np. ['176', '001,00'] albo ['1', '250', '000,00'])
        num_groups: dict[int, list[list[Any]]] = {}
        for ln in page_lines([w for w in words if len(w) >= 5]):
            grp: list[list[Any]] = []
            for tok in ln:
                if not grp and re.fullmatch(r"[-–+]?[1-9]\d{0,2}", tok[4]):
                    grp = [tok]
                elif (
                    grp
                    and "," not in grp[-1][4]
                    and re.fullmatch(r"\d{3}(?:,\d{1,2})?", tok[4])
                    and 0 <= tok[0] - grp[-1][2] < 1.5 * min(grp[-1][3] - grp[-1][1], tok[3] - tok[1])
                ):
                    grp.append(tok)
                else:
                    if len(grp) >= 2:
                        for m_tok in grp:
                            num_groups[id(m_tok)] = grp
                    grp = [tok] if re.fullmatch(r"[-–+]?[1-9]\d{0,2}", tok[4]) else []
            if len(grp) >= 2:
                for m_tok in grp:
                    num_groups[id(m_tok)] = grp

        for w in words:
            if i and (not _good([w]) or placed.near(w)):
                continue
            neighbors: list[str] = []
            sure = 0
            for k, g in enumerate(grids):
                if k == i:
                    continue
                near_k = sorted(g.near(w), key=lambda o: o[0])
                for o in near_k:
                    neighbors.append(o[4])
                    if _same_word(w[4], o[4]):
                        sure = 1
                if not sure and len(near_k) >= 2 and re.search(r"\d", w[4]):
                    num_k = [o for o in near_k if re.search(r"\d", o[4])]
                    if len(num_k) >= 2 and all(b[0] >= a[2] - 2 for a, b in pairwise(num_k)):
                        if _same_word(w[4], "".join(o[4] for o in num_k)):
                            sure = 1
                if not sure and id(w) in num_groups:
                    grp_w = num_groups[id(w)]
                    joined_w = "".join(m_tok[4] for m_tok in grp_w)
                    common_ids = set.intersection(*(set(map(id, g.near(m_tok))) for m_tok in grp_w))
                    for o in near_k:
                        if id(o) in common_ids and _same_word(joined_w, o[4]):
                            sure = 1
            if sure or not _speck(w[4]):
                out.append([*w, sure])
                if not sure:
                    seen_v: list[str] = []
                    for cand in (w[4], *neighbors):
                        if cand and cand not in seen_v:
                            seen_v.append(cand)
                    if seen_v:
                        v_key = f"{len(out) - 1}"
                        variants[v_key] = seen_v
        for w in out:
            placed.add(w)
    return out, variants


def merge_readings(*readings: list[list[Any]]) -> list[list[Any]]:
    """Slowo jest pewne, gdy powtorzylo sie w innym odczycie. Czego nie ma w najlepszym odczycie, bierzemy z pozostalych."""
    merged, _ = merge_readings_with_variants(*readings)
    return merged


def detect_nonprint_zones(page: pymupdf.Page, matrix: pymupdf.Matrix, zoom: float, clip: pymupdf.Rect | None = None) -> list[dict[str, Any]]:
    """Wykrywa obszary kolorowych pieczatek i podpisow ([pieczatka] / [pismo reczne]), nie mieszajac ich z tekstem words."""
    pix = page.get_pixmap(matrix=matrix, colorspace=pymupdf.csRGB, alpha=False, clip=clip)
    if pix.w < 32 or pix.h < 32:
        return []
    rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * 3].reshape(pix.h, pix.w, 3)
    step = max(2, min(pix.h, pix.w) // 240)
    small = rgb[::step, ::step]
    chroma = small.max(axis=2).astype(np.int16) - small.min(axis=2).astype(np.int16)
    darkness = 255 - small.min(axis=2).astype(np.int16)
    colored_mask = (chroma >= 52) & (darkness >= 45)
    zones: list[dict[str, Any]] = []
    if float(colored_mask.mean()) >= 0.002:
        ys, xs = np.nonzero(colored_mask)
        if ys.size >= 12:
            x0, y0 = float(np.percentile(xs, 5) * step / zoom), float(np.percentile(ys, 5) * step / zoom)
            x1, y1 = float(np.percentile(xs, 95) * step / zoom), float(np.percentile(ys, 95) * step / zoom)
            if (x1 - x0) >= 18 and (y1 - y0) >= 12:
                zones.append({"kind": "pieczątka", "marker": "[pieczątka]", "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]})
    return zones


def find_spread_gutter(page: pymupdf.Page) -> float | None:
    """Wykrywa grzbiet podwojnej strony ksiazki (rozkladowki). Zwraca x podzialu w punktach strony albo None."""
    w_pt, h_pt = page.rect.width, page.rect.height
    if w_pt < 1.26 * h_pt:
        return None
    scale = min(1.0, 900.0 / max(1.0, w_pt))
    img, _, _ = _gray(page, pymupdf.Matrix(scale, scale), False)
    if img.shape[1] < 120 or img.shape[0] < 80:
        return None
    # Srodkowe 20% szerokosci (40%..60%), z pominieciem gornych/dolnych 8% marginesu
    y0, y1 = int(img.shape[0] * 0.08), int(img.shape[0] * 0.92)
    x0, x1 = int(img.shape[1] * 0.40), int(img.shape[1] * 0.60)
    band = img[y0:y1, x0:x1]
    paper = float(np.percentile(img, 80))
    # Szukamy pionowego pasa o najmniejszej ilosci druku (albo cienia grzbietu bez liter)
    ink = (band < max(40.0, paper - 45.0)).astype(np.float32).mean(axis=0)
    kernel = np.ones(7, dtype=np.float32) / 7.0
    smooth = np.convolve(ink, kernel, mode="same")
    best_rel = int(np.argmin(smooth))
    # Musi istniec druk po lewej i po prawej stronie rozkladowki
    left_ink = float((img[y0:y1, int(img.shape[1] * 0.12) : x0] < paper - 40.0).mean())
    right_ink = float((img[y0:y1, x1 : int(img.shape[1] * 0.88)] < paper - 40.0).mean())
    if left_ink < 0.008 or right_ink < 0.008:
        return None
    gx_px = x0 + best_rel
    return round(page.rect.x0 + (gx_px / scale), 2)


def read_page(
    page: pymupdf.Page,
    lang: str = "pol",
    *,
    clip: pymupdf.Rect | None = None,
    enhance: str = "off",
) -> dict[str, Any]:
    """Slowa jednej strony (lub polowki rozkladowki). 'matrix' przenosi je z powrotem na oryginalna strone."""
    target_rect = (clip & page.rect) if clip is not None else page.rect
    size = (target_rect.width, target_rect.height)
    kind = scan_kind(page)
    if not kind:
        raw_words = page.get_text("words", sort=False, clip=target_rect) if clip is not None else page.get_text("words", sort=False)
        dx, dy = target_rect.x0, target_rect.y0
        words = [[w[0] - dx, w[1] - dy, w[2] - dx, w[3] - dy, unicodedata.normalize("NFC", w[4]), 1] for w in raw_words]
        res: dict[str, Any] = {"ocr": False, "words": words, "size": size, "matrix": [1, 0, 0, 1, dx, dy], "angle": 0}
        grid = None
        if len(page.get_drawings()) >= 4:
            g_zoom = 2.0
            g_img = _gray(page, pymupdf.Matrix(g_zoom, g_zoom), False, clip=clip)[0]
            grid = detect_table_grid(g_img, 144, g_zoom)
        if grid:
            res["table_grid"] = grid
        tables = extract_page_tables(words, grid=grid)
        if tables:
            res["tables"] = tables
        return res

    zoom = min(READ_DPI / 72, MAX_SIDE / max(size))
    dpi = max(70, round(zoom * 72))
    best: tuple[
        float,
        int,
        list[list[Any]],
        np.ndarray,
        int,
        int,
        pymupdf.Matrix,
        float,
        dict[str, Any],
        tuple[np.ndarray, np.ndarray] | None,
        dict[str, list[float]] | None,
    ] | None = None

    for turn in (0, 90, 270, 180):
        probe_img = _gray(page, pymupdf.Matrix(zoom, zoom).prerotate(turn), False, clip=clip)[0]
        skew = skew_angle(probe_img)
        deg = turn - skew
        m = pymupdf.Matrix(zoom, zoom).prerotate(deg)
        img, x, y = _gray(page, m, False, clip=clip)
        audit = audit_image(img, dpi)
        ht_patch = _build_halftone_patch(page, deg, clip=clip)
        work_img = _apply_halftone_patch(img, ht_patch)
        if enhance in ("auto", "always"):
            if enhance == "always" or audit["dark_border"]:
                work_img = clean_margins(work_img)
            if enhance == "always" or audit["shadow_span"] >= 46.0:
                work_img = flatten_shadow(work_img)
            if audit["faded"]:
                work_img = _stretch(work_img)
        grid = detect_table_grid(work_img, dpi, zoom)
        work_img = remove_rules(work_img, dpi)
        words = _ocr(work_img, dpi, lang)
        good = _upright(words)
        if best is None or good > best[0] * 1.3:
            best = (good, turn, words, img, x, y, m, skew, audit, ht_patch, grid)
        if (
            good >= 150 and good > 1.1 * sum(len(w[4]) for w in words)
            or turn == 0 and good >= 60 and good > 0.9 * sum(len(w[4]) for w in words)
        ):
            break  # strona lezy prosto, nie ma po co jej obracac

    good, turn, words, img, x, y, m, skew, audit, ht_patch, grid = best  # type: ignore[misc]

    def again(scale: float, soft: bool) -> list[list[Any]]:
        k = min(scale, MAX_SIDE / max(img.shape))
        view = _gray(page, m * pymupdf.Matrix(k, k), True, clip=clip)[0]
        view = _apply_halftone_patch(view, ht_patch)
        if enhance in ("auto", "always"):
            if enhance == "always" or audit["dark_border"]:
                view = clean_margins(view)
            if enhance == "always" or audit["shadow_span"] >= 30.0:
                view = flatten_shadow(view)
        view = remove_rules(view, round(dpi * k))
        found = _ocr(_stretch(_soften(view) if soft else view), round(dpi * k), lang)
        return [[w[0] / k, w[1] / k, w[2] / k, w[3] / k, w[4]] for w in found]

    # Drugi odczyt w innej skali i bez kolorow, zeby nie powtorzyl tego samego bledu
    reads = [words, again(SECOND_SCALE, False)]
    merged, raw_variants = merge_readings_with_variants(*reads)
    sure = sum(w[5] for w in merged)
    if len(merged) >= 8 and sure < ENOUGH * len(merged):  # drobny druk, szare tabele, slaba kopia
        reads.append(again(THIRD_SCALE, True))
        merged, raw_variants = merge_readings_with_variants(*reads)
    weak = False
    # Strona nadal slaba: czwarty odczyt z odchudzonym drukiem. Tylko z drugim silnikiem, bo kazdy kolejny
    # odczyt Tesseracta zwieksza szanse, ze ten sam blad sie powtorzy, a ktos musi to sprawdzic.
    if len(merged) >= 8 and sum(w[5] for w in merged) < WEAK_PAGE * len(merged) and ds.available():
        k = min(SECOND_DPI / dpi, MAX_SIDE / max(img.shape))
        view = remove_rules(_apply_halftone_patch(_gray(page, m * pymupdf.Matrix(k, k), False, clip=clip)[0], ht_patch), round(dpi * k))
        weak = True
        reads.append([[w[0] / k, w[1] / k, w[2] / k, w[3] / k, w[4]] for w in _ocr(_thin(view), round(dpi * k), lang)])
        merged, raw_variants = merge_readings_with_variants(*reads)

    # Drugi silnik oglada kazde slowo osobno
    agreed = None
    one_engine = [w[5] for w in merged]  # ocena samego Tesseracta, porownywalna z wczesniejszymi wersjami
    if merged and ds.available():
        k = min(SECOND_DPI / dpi, MAX_SIDE / max(img.shape))
        close = _apply_halftone_patch(_gray(page, m * pymupdf.Matrix(k, k), False, clip=clip)[0], ht_patch)
        agreed = second_opinion(merged, raw_variants, close, k, strict=weak)
    distrust_odd_numbers(merged)
    if ht_patch is not None:
        distrust_numbers_on_halftone(merged, ht_patch[1], img.shape)
    out = [[w[0] / zoom, w[1] / zoom, w[2] / zoom, w[3] / zoom, w[4], w[5]] for w in merged]
    variants_by_pos: dict[str, list[str]] = {}
    for idx_str, v_list in raw_variants.items():
        w_item = out[int(idx_str)]
        pos_key = f"{round(float(w_item[0]), 1)}:{round(float(w_item[1]), 1)}"
        variants_by_pos[pos_key] = v_list

    looks_like_map = is_map_or_plan([[*w[:5], s] for w, s in zip(out, one_engine, strict=True)])
    if kind == "mieszana":
        shift = pymupdf.Matrix(zoom, 0, 0, zoom, x, y) * ~m
        layer = []
        for t in page.get_text("words", sort=False, clip=target_rect):
            box = (pymupdf.Rect(t[:4]) * ~shift).normalize()
            layer.append([box.x0, box.y0, box.x1, box.y1, unicodedata.normalize("NFC", t[4]), 1])
        out = overlay_layer(out, layer)
    out = split_glued_thousands(out, (grid or {}).get("cols", ()))

    map_detected = looks_like_map and kind != "mieszana"
    if map_detected:
        out = filter_map_words(out)

    # piksel -> punkt oryginalnej strony
    back = pymupdf.Matrix(zoom, 0, 0, zoom, x, y) * ~m
    result: dict[str, Any] = {
        "ocr": True,
        "words": out,
        "size": (img.shape[1] / zoom, img.shape[0] / zoom),
        "matrix": list(back),
        "angle": round(turn - skew, 1),
        "audit": audit,
        "scan_kind": kind,
        "engines": 1 if agreed is None else 2,
        "one_engine": [sum(s for w, s in zip(merged, one_engine, strict=True) if re.search(r"\w", w[4])), sum(bool(re.search(r"\w", w[4])) for w in merged)],
    }
    if map_detected:
        result["is_map"] = True
    elif variants_by_pos:
        result["variants"] = variants_by_pos
    zones = detect_nonprint_zones(page, m, zoom, clip=clip)
    if zones:
        result["nonprint_zones"] = zones
    if not map_detected:
        if grid:
            result["table_grid"] = grid
        tables = extract_page_tables(out, mark_words=True, grid=grid)
        if tables:
            result["tables"] = tables
    return result


_MAP_WORD_RE = re.compile(r"^[„(\"]?(?:[A-ZŻŹĆĄŚĘŁÓŃ]?[a-zżźćńółęąś]{2,}|[A-ZŻŹĆĄŚĘŁÓŃ]{3,})[.,;:)\"”]*$")
_MAP_BUDGET_NUM_RE = re.compile(r"^(?:-?\d{1,3}(?:[ .]\d{3})*(?:,\d{2})|\d{4,5})$")
_MAP_DEC_RE = re.compile(r",\d{2}(?!\d)")


def is_map_or_plan(words: list[Word]) -> bool:
    """v2.0.3 (Zadanie 4): rozpoznaje mapy, plany i zdjecia — malo slow w rownych wierszach, duzo pojedynczych znakow, niski % pewnych."""
    alnum = [w for w in words if re.search(r"\w", w[4])]
    if len(alnum) < 6:
        return False
    sure_ratio = sum(int(w[5]) for w in alnum) / len(alnum)
    if sure_ratio >= 0.60:
        return False

    # Tabela budzetowa ma wiele kwot z groszami (,dd) albo wiersze z kodami i kwotami
    if sum(1 for w in alnum if _MAP_DEC_RE.search(w[4])) >= 4:
        return False

    tiny = 0
    for w in alnum:
        core = re.sub(r"[^\w]", "", w[4])
        if len(core) <= 1 or (len(core) == 2 and not core.isdigit() and core.lower() not in _COMMON and core.lower() not in _SHORT):
            tiny += 1
    tiny_ratio = tiny / len(alnum)

    lines = page_lines(alnum)
    budget_rows = sum(1 for ln in lines if sum(1 for w in ln if _MAP_BUDGET_NUM_RE.match(w[4].strip(".,;:"))) >= 3)
    if budget_rows >= 2:
        return False

    segs = [seg for ln in lines for seg in _segments(ln)]
    avg_seg_words = len(alnum) / max(1, len(segs))

    prose_segs = 0
    for seg in segs:
        clean_words = [w for w in seg if _MAP_WORD_RE.match(w[4])]
        sure_clean = [w for w in clean_words if w[5]]
        if len(clean_words) >= 5 and len(sure_clean) >= 3:
            prose_segs += 1

    # Czysta mapa z rozrzuconymi nazwami miejscowosci i numerami (zero zdan >=5 slow, bardzo krotkie odcinki)
    if prose_segs == 0 and avg_seg_words < 2.3 and tiny_ratio >= 0.20:
        return True
    if sure_ratio >= 0.45:
        return False
    if sure_ratio >= 0.40 and prose_segs >= 2:
        return False
    return prose_segs <= 4 and (tiny_ratio >= 0.20 or avg_seg_words < 2.8 or sure_ratio < 0.30)


def filter_map_words(words: list[Word]) -> list[Word]:
    """Zostawia z mapy/planu wylacznie pewne, czytelne wiersze (np. tytul 'Załącznik do Uchwały Nr...', skale, legende)."""
    kept: list[Word] = []
    for ln in page_lines(words):
        for seg in _segments(ln):
            alnum = [w for w in seg if re.search(r"\w", w[4])]
            if len(alnum) < 2:
                continue
            sure_alnum = [w for w in alnum if w[5]]
            sure_clean = [w for w in sure_alnum if _MAP_WORD_RE.match(w[4])]
            if len(sure_alnum) / len(alnum) >= 0.68 and len(sure_clean) >= 2:
                for w in seg:
                    core = re.sub(r"[^\w]", "", w[4])
                    if w[5] and (len(core) >= 2 or core.isdigit() or core.lower() in _SHORT):
                        kept.append(w)
    return kept


# ============================================================ PAMIEC STRON I POPRAWKI CZLOWIEKA
def _page_key(page: pymupdf.Page, lang: str, clip_tag: str = "", enhance: str = "off") -> str:
    enh_tag = f"|enh:{enhance}|g1|s{2 if ds.available() else 1}"
    h = hashlib.sha256(f"{VERSION}|{lang}|{tuple(page.rect)}|{page.rotation}{clip_tag}{enh_tag}".encode())
    h.update(page.read_contents() or b"")
    for img in page.get_images(full=True):
        try:
            h.update(page.parent.xref_stream_raw(img[0]) or b"")
        except (RuntimeError, ValueError):
            h.update(str(img[:9]).encode())
    return h.hexdigest()[:32]


def doc_fingerprint(source: str | Path | bytes) -> str:
    """Stabilny skrot pliku zrodlowego do przechowywania recznych poprawek slow."""
    h = hashlib.sha256()
    if isinstance(source, bytes):
        h.update(source)
    else:
        p = Path(source)
        st = p.stat()
        h.update(f"{p.name}|{st.st_size}".encode())
        with p.open("rb") as fh:
            h.update(fh.read(65536))
            if st.st_size > 65536:
                fh.seek(max(0, st.st_size - 65536))
                h.update(fh.read(65536))
    return h.hexdigest()[:24]


def corrections_path(source: str | Path | bytes, cache: Path | None = CACHE) -> Path:
    base = Path(cache) if cache else CACHE
    return base / "poprawki" / f"{doc_fingerprint(source)}.json"


def load_corrections(source: str | Path | bytes, cache: Path | None = CACHE) -> dict[str, dict[str, Any]]:
    path = corrections_path(source, cache)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_corrections(source: str | Path | bytes, fixes: dict[str, dict[str, Any]], cache: Path | None = CACHE) -> Path:
    path = corrections_path(source, cache)
    _write_atomic(path, json.dumps(fixes, ensure_ascii=False, indent=2).encode("utf-8"))
    return path


def word_fix_id(page_index: int, w: Word) -> str:
    return f"{page_index}:{round(float(w[0]), 1)}:{round(float(w[1]), 1)}"


def apply_corrections(pages: list[dict[str, Any]], fixes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Naklada poprawki czlowieka na odczytane strony. Slowo zatwierdzone lub wpisane przez czlowieka jest pewne (1)."""
    if not fixes:
        return pages
    out_pages: list[dict[str, Any]] = []
    for p_idx, page in enumerate(pages):
        new_words: list[Word] = []
        human: set[int] = set()
        changed = False
        for w in page.get("words", ()):
            fid = word_fix_id(p_idx, w)
            fix = fixes.get(fid)
            if not fix:
                new_words.append(list(w))
                continue
            changed = True
            if fix.get("deleted"):
                continue
            txt = str(fix.get("text", w[4])).strip()
            if not txt:
                continue
            new_words.append([w[0], w[1], w[2], w[3], txt, 1])
            human.add(id(new_words[-1]))
        if changed:
            updated = {**page, "words": new_words}
            tables = extract_page_tables(
                new_words,
                mark_words=bool(page.get("ocr")),
                human=frozenset(human),
                grid=page.get("table_grid"),
            )
            if tables:
                updated["tables"] = tables
            elif "tables" in updated:
                updated.pop("tables", None)
            out_pages.append(updated)
        else:
            out_pages.append(page)
    return out_pages


def render_word_crop_png(
    source: str | Path | bytes,
    page_index: int,
    word_bbox: Sequence[float],
    page_meta: dict[str, Any],
    *,
    pad_pt: float = 34.0,
) -> bytes:
    """Wycinek oryginalnego skanu wokol wybranego slowa (PNG) dla okna korekty zoltych slow."""
    with _open(source) as doc:
        src_idx = int(page_meta.get("source_page", page_index))
        src_idx = max(0, min(len(doc) - 1, src_idx))
        page = doc[src_idx]
        clip_raw = page_meta.get("source_clip")
        src_clip = pymupdf.Rect(*clip_raw) if clip_raw else None
        angle = float(page_meta.get("angle", 0.0))
        zoom = 2.5
        m = pymupdf.Matrix(zoom, zoom).prerotate(angle)
        pix = page.get_pixmap(matrix=m, colorspace=pymupdf.csRGB, alpha=False, clip=src_clip)

        x0, y0, x1, y1 = (float(v) * zoom for v in word_bbox[:4])
        pad = pad_pt * zoom
        cx0 = max(0, int(round(x0 - pad * 1.8)))
        cy0 = max(0, int(round(y0 - pad)))
        cx1 = min(pix.w, int(round(x1 + pad * 1.8)))
        cy1 = min(pix.h, int(round(y1 + pad)))
        if cx1 <= cx0 + 4 or cy1 <= cy0 + 4:
            return pix.tobytes("png")

        # Rysujemy delikatna ramke wokol slowa na kopii PDF 1-stronicowej
        out_doc = pymupdf.open()
        w_crop, h_crop = cx1 - cx0, cy1 - cy0
        sub = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w_crop, h_crop), False)
        rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * 3].reshape(pix.h, pix.w, 3)
        cropped = np.ascontiguousarray(rgb[cy0:cy1, cx0:cx1, :])
        sub = pymupdf.Pixmap(pymupdf.csRGB, w_crop, h_crop, cropped.tobytes(), False)

        p_out = out_doc.new_page(width=w_crop, height=h_crop)
        p_out.insert_image(p_out.rect, pixmap=sub)
        hl_rect = pymupdf.Rect(x0 - cx0 - 3, y0 - cy0 - 2, x1 - cx0 + 3, y1 - cy0 + 2)
        p_out.draw_rect(hl_rect, color=(0.96, 0.72, 0.18), width=2.2)
        final_pix = p_out.get_pixmap(alpha=False)
        data = final_pix.tobytes("png")
        out_doc.close()
        return data


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.25 * (attempt + 1))
    raise ReaderError(kom("Nie mogę zapisać pliku {name}. Zamknij go w innym programie i spróbuj ponownie.", name=path.name))


def _open(source: str | Path | bytes) -> pymupdf.Document:
    try:
        if isinstance(source, bytes):
            doc = pymupdf.open(stream=source, filetype="pdf")
        else:
            doc = pymupdf.open(source)
        if not doc.is_pdf:
            doc = pymupdf.open("pdf", doc.convert_to_pdf())
    except (RuntimeError, ValueError, OSError) as exc:
        raise ReaderError(kom("Nie mogę otworzyć pliku: {exc}", exc=exc)) from exc
    if doc.needs_pass:
        raise ReaderError(kom("Plik jest zabezpieczony hasłem."))
    return doc


def _job(
    source: str | bytes,
    number: int,
    lang: str,
    cache: str | None,
    clip_tuple: tuple[float, float, float, float] | None = None,
    spread_part: str | None = None,
    enhance: str = "off",
) -> dict[str, Any]:
    with _open(source) as doc:
        page = doc[number]
        clip_rect = pymupdf.Rect(*clip_tuple) if clip_tuple else None
        clip_tag = f"|clip:{clip_tuple}" if clip_tuple else ""
        path = Path(cache) / f"{_page_key(page, lang, clip_tag, enhance)}.json" if cache else None
        if path and path.is_file():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                cached.setdefault("source_page", number)
                if clip_tuple:
                    cached["source_clip"] = list(clip_tuple)
                if spread_part:
                    cached["spread_part"] = spread_part
                return cached
            except (OSError, ValueError):
                pass
        res = read_page(page, lang, clip=clip_rect, enhance=enhance)
        res["source_page"] = number
        if clip_tuple:
            res["source_clip"] = list(clip_tuple)
        if spread_part:
            res["spread_part"] = spread_part
        if path and res["ocr"]:
            _write_atomic(path, json.dumps(res, ensure_ascii=False).encode("utf-8"))
        return res


def office_text(path: str | Path) -> str:
    """Odczytuje czysty tekst z plikow Word / Excel / RTF (.doc, .docx, .rtf, .xls, .xlsx) bez OCR (Prompt 7)."""
    import office_reader as ofr

    return ofr.office_text(path)


def render_page_preview_png(source: str | Path | bytes, page_index: int, page_meta: dict[str, Any]) -> bytes:
    """Renderuje podglad calej strony skanu (lewa kolumna okna korekty slow)."""
    with _open(source) as doc:
        src_idx = max(0, min(len(doc) - 1, int(page_meta.get("source_page", page_index))))
        page = doc[src_idx]
        clip_raw = page_meta.get("source_clip")
        src_clip = pymupdf.Rect(*clip_raw) if clip_raw else None
        angle = float(page_meta.get("angle", 0.0))
        scale = min(1.5, 950.0 / max(1.0, page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale).prerotate(angle), colorspace=pymupdf.csRGB, alpha=False, clip=src_clip)
        return pix.tobytes("png")


def vlm_crop_hint(
    crop_png: bytes,
    *,
    api_url: str = "",
    model: str = "qwen/qwen3-vl-4b",
    lang: str = "pol",
    timeout_sec: float = 18.0,
) -> dict[str, Any]:
    """
    Opcjonalna podpowiedz modelu wizyjnego (Prompt 6 — domyslnie wylaczona w GUI, zaktualizowana wg AIOCR v2.13).
    Automatycznie wykrywa lokalny serwer LM Studio / OpenAI-compatible (z ochrona portu 9379 AC Alex)
    oraz zaladowany model Vision. Nigdy nie trafia sama do words, plain_text ani do Politico.
    """
    import base64
    import urllib.error
    import urllib.request

    candidates = tb.discover_vlm_endpoints(api_url)
    chosen_base = candidates[0] if candidates else "http://127.0.0.1:1234/v1"
    chosen_model = model

    for cand in candidates:
        try:
            req_m = urllib.request.Request(f"{cand}/models", method="GET")
            with urllib.request.urlopen(req_m, timeout=2.5) as resp_m:
                m_data = json.loads(resp_m.read().decode("utf-8", errors="replace"))
                ids = [str(it.get("id") or "") for it in (m_data.get("data") or ()) if isinstance(it, dict) and it.get("id")]
                chosen_base = cand
                if ids and model not in ids:
                    vis = [
                        mid for mid in ids
                        if any(k in mid.lower() for k in ("vl", "vision", "pixtral", "llava", "minicpm", "gemma-3", "gemma-4", "qwen3"))
                    ]
                    chosen_model = vis[0] if vis else ids[0]
                break
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            continue

    b64 = base64.b64encode(crop_png).decode("ascii")
    endpoint = chosen_base.rstrip("/") + "/chat/completions"
    iso = tb.lang_to_iso(lang)
    if iso == "pl":
        prompt = (
            "Odczytaj krótki napis lub słowo z wycinka skanu w oryginalnym brzmieniu. "
            "Jeżeli to odręczny podpis lub nieczytelna parafka, odpowiedz wyłącznie: [podpis - nie odczytuję nazwisk]. "
            "Podaj sam odczyt bez komentarza."
        )
    else:
        prompt = (
            f"Read the exact printed word or short phrase from this document scan crop (language: {iso}). "
            "If it is a handwritten signature, reply only: [signature]. Output only the exact transcription without commentary."
        )
    payload = {
        "model": chosen_model,
        "temperature": 0.0,
        "max_tokens": 80,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            }
        ],
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            hint = str(data["choices"][0]["message"]["content"]).strip()
            return {"ok": True, "hint": hint, "model": chosen_model, "api_url": chosen_base}
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as exc:
        return {"ok": False, "error": kom("Brak połączenia z lokalnym modelem VLM w LM Studio ({url}): {exc}", url=chosen_base, exc=exc)}


def read_document(
    source: str | Path | bytes,
    lang: str = "pol",
    *,
    workers: int = 1,
    cache: Path | None = CACHE,
    progress: Callable[[int, int], None] | None = None,
    stop: threading.Event | None = None,
    book_mode: bool = False,
    enhance: str = "off",
    apply_saved_fixes: bool = True,
) -> list[dict[str, Any]]:
    """Wszystkie strony po kolei. Pliki biurowe (.doc/.rtf/.xls/.docx/.xlsx) czyta bez OCR."""
    if not isinstance(source, bytes) and Path(source).suffix.lower() in OFFICE:
        import office_reader as ofr

        pages = ofr.office_to_pages(source)
        if progress:
            progress(len(pages), len(pages))
        return pages

    check_language(lang)
    src: str | bytes = source if isinstance(source, bytes) else str(source)
    args: list[tuple[str | bytes, int, str, str | None, tuple[float, float, float, float] | None, str | None, str]] = []
    cache_str = str(cache) if cache else None

    with _open(source) as doc:
        for i in range(len(doc)):
            page = doc[i]
            gx = find_spread_gutter(page) if (book_mode and is_scan(page)) else None
            if gx is not None:
                r = page.rect
                left_clip = (float(r.x0), float(r.y0), float(gx), float(r.y1))
                right_clip = (float(gx), float(r.y0), float(r.x1), float(r.y1))
                args.append((src, i, lang, cache_str, left_clip, "L", enhance))
                args.append((src, i, lang, cache_str, right_clip, "R", enhance))
            else:
                args.append((src, i, lang, cache_str, None, None, enhance))

    total = len(args)
    out: list[Any] = [None] * total

    def tick(n: int) -> None:
        if stop and stop.is_set():
            raise ReaderError(kom("Przerwane. Przeczytane strony są zapamiętane."))
        if progress:
            progress(n, total)

    if workers <= 1 or total <= 1:
        for idx, a in enumerate(args):
            out[idx] = _job(*a)
            tick(idx + 1)
    else:
        with ProcessPoolExecutor(min(workers, total)) as pool:
            todo = {pool.submit(_job, *a): idx for idx, a in enumerate(args)}
            try:
                for n, f in enumerate(as_completed(todo), start=1):
                    out[todo[f]] = f.result()
                    tick(n)
            except ReaderError:
                pool.shutdown(wait=False, cancel_futures=True)
                raise

    if apply_saved_fixes and cache is not None:
        fixes = load_corrections(source, cache)
        if fixes:
            out = apply_corrections(out, fixes)
    return out


# ============================================================ UKLAD TEKSTU, TABELE I KONTROLA RACHUNKOWA
def page_lines(words: list[Word]) -> list[list[Word]]:
    """Wiersze od gory do dolu, slowa od lewej do prawej."""
    lines: list[list[Word]] = []
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        mid, h = (w[1] + w[3]) / 2, w[3] - w[1]
        best = None
        for ln in lines[-6:]:
            c = sum((x[1] + x[3]) / 2 for x in ln) / len(ln)
            lh = median(x[3] - x[1] for x in ln)
            if abs(mid - c) < 0.42 * min(max(h, 4), max(lh, 4)) and (best is None or abs(mid - c) < best[0]):
                best = (abs(mid - c), ln)
        if best:
            best[1].append(w)
        else:
            lines.append([w])
    for ln in lines:
        ln.sort(key=lambda w: w[0])
    return sorted(lines, key=lambda ln: median(w[1] for w in ln))


def _word_grid_col(w: Word, grid: dict[str, list[float]] | None) -> int | None:
    if not grid:
        return None
    cols = grid.get("cols") or ()
    rows = grid.get("rows") or ()
    if len(cols) < 3 or len(rows) < 2:
        return None
    xm = (w[0] + w[2]) / 2.0
    ym = (w[1] + w[3]) / 2.0
    if not (cols[0] - 8.0 <= xm <= cols[-1] + 8.0 and rows[0] - 5.0 <= ym <= rows[-1] + 5.0):
        return None
    return min(len(cols) - 2, max(0, bisect_right(cols, xm) - 1))


def _segments(line: list[Word], grid: dict[str, list[float]] | None = None) -> list[list[Word]]:
    """Dzieli wiersz na granicy narysowanej siatki kolumn albo tam, gdzie jest odstep kolumny."""
    h = median(w[3] - w[1] for w in line)
    out = [[line[0]]]
    prev_col = _word_grid_col(line[0], grid)
    for prev, w in pairwise(line):
        cur_col = _word_grid_col(w, grid)
        crossed_rule = (prev_col is not None or cur_col is not None) and prev_col != cur_col
        if crossed_rule or w[0] - prev[2] > 1.6 * h:
            out.append([])
        out[-1].append(w)
        prev_col = cur_col
    return out


def is_table(lines: list[list[Word]], grid: dict[str, list[float]] | None = None) -> bool:
    long = [ln for ln in lines if ln]
    return len(long) >= 3 and sum(len(_segments(ln, grid=grid)) >= 2 for ln in long) >= 0.3 * len(long)


_DECIMAL_AMOUNT_RE = re.compile(
    r"^\s*\(?[-–—−+]?\s*(?:\d{1,3}(?:[ .\u00a0]\d{3})+|\d+)(?:,\d{1,2})\s*\)?\s*(?:zł|PLN|%)?\s*$",
    re.IGNORECASE,
)
_SUMMARY_ROW_RE = re.compile(r"^\s*(?:razem|ogółem|ogolem|suma|łącznie|lacznie)\b", re.IGNORECASE)
_SUBTOTAL_SKIP_RE = re.compile(r"\bw\s+tym\b", re.IGNORECASE)


def parse_decimal_amount(text: str) -> Decimal | None:
    """Zamienia polska kwote z tabeli ('-1 000,00', '49 730,63', '(500,00)') na Decimal albo None."""
    raw = (text or "").strip()
    if not raw or "[?]" in raw or not _DECIMAL_AMOUNT_RE.match(raw):
        return None
    neg = raw.startswith("(") and raw.endswith(")")
    cleaned = re.sub(r"(?:zł|PLN|%|\(|\))", "", raw, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"[–—−]", "-", cleaned)
    cleaned = re.sub(r"[ \u00a0.]", "", cleaned).replace(",", ".")
    try:
        val = Decimal(cleaned)
        return -abs(val) if neg else val
    except InvalidOperation:
        return None


_LEVEL_RE = re.compile(r"^\W*(?:(dzia[łl])\w*|(rozdzia[łl])\w*|(§|par\.|paragraf))?\W*(\d{3,5})(?![\d,]|[ .]\d{3}(?!\d))", re.IGNORECASE)


def _budget_level(label: str) -> int | None:
    """Klasyfikacja budzetowa: dzial ma 3 cyfry (600), paragraf 4 (4210), rozdzial 5 (60016). '600 60016 4210' to paragraf."""
    level = None
    while m := _LEVEL_RE.match(label):
        want = 3 if m.group(1) else 5 if m.group(2) else 4 if m.group(3) else len(m.group(4))
        if len(m.group(4)) != want:
            break
        level = {3: 1, 5: 2, 4: 3}[want]
        label = label[m.end() :]
    return level


def _is_additive(vals: list[Decimal], total: Decimal, header: str, coded: bool = False) -> bool:
    """Czy kolumne w ogole wolno sumowac. Procentow wykonania nie, a wiersza, ktory juz jest suma innych, nie liczy sie drugi raz."""
    if "%" in header:
        return False
    if len(vals) >= 3 and all(0 <= v < 1000 for v in vals) and min(vals) <= total <= max(vals):
        return False
    if coded:
        return True  # dzialy i rozdzialy maja wlasna kontrole poziomow
    for i, v in enumerate(vals):
        if not v:
            continue
        for step in (1, -1):
            acc, n, j = Decimal(0), 0, i + step
            while 0 <= j < len(vals):
                acc += vals[j]
                n += bool(vals[j])
                if n >= 2 and acc == v:
                    return False
                j += step
    return True


def verify_table_sums(rows: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Kontrola rachunkowa Decimal dla wierszy 'Razem' / 'Ogolem' / 'Suma' (bez modyfikacji odczytanych cyfr!).

    Najpierw zwykla suma wszystkich wierszy. Gdy sie nie zgadza, a wiersze maja kody klasyfikacji, sumowany jest
    najwyzszy poziom (dzialy), a kazdy dzial i rozdzial porownywany z wlasnymi skladnikami.
    Tabela odczytana z lukami moze zostac potwierdzona, ale niezgodnosc niczego w niej nie podwaza.
    """
    if len(rows) < 3:
        return []
    ncols = max((len(r) for r in rows), default=0)
    labels = [" ".join(c["text"] for c in row[:2] if c.get("text")).strip() for row in rows]
    levels = [_budget_level(x) for x in labels]
    checks: list[dict[str, Any]] = []
    start_row = 0

    def note(row: int, col: int, target: Decimal, calc: Decimal) -> bool:
        diff = target - calc
        checks.append({
            "row": row,
            "col": col,
            "label": labels[row][:60],
            "expected": f"{calc:.2f}".replace(".", ","),
            "reported": f"{target:.2f}".replace(".", ","),
            "diff": f"{diff:+.2f}".replace(".", ","),
            "ok": diff == 0,
        })
        return diff == 0

    for r_idx, row in enumerate(rows):
        if not _SUMMARY_ROW_RE.match(labels[r_idx]):
            continue
        if r_idx - start_row < 2:
            start_row = r_idx + 1
            continue
        for c_idx in range(1, min(ncols, len(row))):
            target_val = parse_decimal_amount(row[c_idx]["text"])
            if target_val is None:
                continue
            vals: list[tuple[int, Decimal]] = []
            for i in range(start_row, r_idx):
                if _SUBTOTAL_SKIP_RE.search(labels[i]) or c_idx >= len(rows[i]):
                    continue
                v = parse_decimal_amount(rows[i][c_idx]["text"])
                if v is not None:
                    vals.append((i, v))
            if len(vals) < 2:
                continue
            # Niezgodnosc cos znaczy tylko w tabeli odczytanej w calosci. Zgubiony kod dzialu albo sklejona kwota
            # tez psuja rachunek, a wtedy cyfry moga byc dobre: takiej tabeli nie oceniamy.
            has = {i for i, _ in vals}
            first = vals[0][0]  # wyzej jest naglowek, w ktorym cyfry (np. rok) sa normalne
            coded = [levels[i] is not None for i in has]
            first_lp = rows[first][0]["text"].strip() if rows[first] else ""
            is_continuation = len(rows[first]) >= 3 and bool(re.fullmatch(r"(?:[2-9]|[1-9]\d)\.?", first_lp))
            complete = (not is_continuation) and (all(coded) or not any(coded)) and not any(
                i not in has and not _SUBTOTAL_SKIP_RE.search(labels[i])
                and (levels[i] is not None or i > first and c_idx < len(rows[i]) and re.search(r"\d", rows[i][c_idx]["text"]))
                for i in range(start_row, r_idx)
            )
            header = " ".join(rows[i][c_idx]["text"] for i in range(start_row, first) if c_idx < len(rows[i]))
            if not _is_additive([v for _, v in vals], target_val, header, any(coded)):
                complete = False
            verdict: dict[int, bool] = {}
            flat = sum((v for _, v in vals), Decimal("0.00"))
            known = sorted({lv for i, _ in vals if (lv := levels[i]) is not None})
            if flat == target_val or len(known) < 2:
                if flat != target_val and not complete:
                    continue
                good = note(r_idx, c_idx, target_val, flat)
                verdict = {i: good for i, _ in (*vals, (r_idx, target_val))}
            else:
                top = [(i, v) for i, v in vals if levels[i] == known[0]]
                top_sum = sum((v for _, v in top), Decimal("0.00"))
                if top_sum != target_val and not complete:
                    continue
                good = note(r_idx, c_idx, target_val, top_sum)
                if not good:
                    verdict = {i: False for i, _ in (*vals, (r_idx, target_val))}
                else:
                    verdict = {i: True for i, _ in (*top, (r_idx, target_val))}
                    for n, (i, v) in enumerate(vals):
                        if levels[i] is None:
                            continue
                        under: list[tuple[int, Decimal]] = []
                        for j, u in vals[n + 1 :]:
                            if levels[j] is None:
                                continue
                            if levels[j] <= levels[i]:  # type: ignore[operator]
                                break
                            under.append((j, u))
                        if not under:
                            continue
                        nearest = min(levels[j] for j, _ in under)  # type: ignore[type-var]
                        kids = [(j, u) for j, u in under if levels[j] == nearest]
                        calc = sum((u for _, u in kids), Decimal("0.00"))
                        fits = calc == v
                        if not fits and not complete:
                            continue
                        if not fits:
                            note(i, c_idx, v, calc)
                        for j, _ in (*kids, (i, v)):
                            verdict[j] = verdict.get(j, True) and fits
            # Prompt 4: zgodna suma potwierdza skladniki, niezgodna oznacza je jako niepewne. Cyfry zostaja bez zmian.
            for i, fine in verdict.items():
                cell = rows[i][c_idx]
                if cell.get("text"):
                    cell["sure"] = int(fine)
                    cell["confirmed_by_sum"] = fine
        start_row = r_idx + 1
    return checks


def _extract_grid_table_rows(
    words: list[Word],
    cols_pt: Sequence[float],
    rows_pt: Sequence[float],
) -> tuple[list[list[dict[str, Any]]], tuple[float, float, float, float]] | None:
    ncols = len(cols_pt) - 1
    nrows = len(rows_pt) - 1
    if ncols < 2 or nrows < 1:
        return None
    v0, v1 = float(cols_pt[0]), float(cols_pt[-1])
    h0, h1 = float(rows_pt[0]), float(rows_pt[-1])
    inside = [
        w
        for w in words
        if (v0 - 8.0) <= (w[0] + w[2]) / 2.0 <= (v1 + 8.0) and (h0 - 5.0) <= (w[1] + w[3]) / 2.0 <= (h1 + 5.0)
    ]
    if len(inside) < 4:
        return None

    bands: list[list[Word]] = [[] for _ in range(nrows)]
    for w in inside:
        ym = (w[1] + w[3]) / 2.0
        r_idx = min(nrows - 1, max(0, bisect_right(rows_pt, ym) - 1))
        bands[r_idx].append(w)

    # Wiersz podsumowania ('Razem' / 'Ogolem') bywa wydrukowany tuz pod dolna kreska tabeli bez dolnej ramki
    below = [
        w
        for w in words
        if (v0 - 8.0) <= (w[0] + w[2]) / 2.0 <= (v1 + 8.0) and (h1 + 5.0) < (w[1] + w[3]) / 2.0 <= (h1 + 30.0)
    ]
    if below:
        ext_grid = {"cols": list(cols_pt), "rows": [h0, h1 + 30.0]}
        for ln in page_lines(below):
            ln_txt = " ".join(w[4] for w in ln).strip()
            dec_segs = sum(
                1 for seg in _segments(ln, grid=ext_grid) if parse_decimal_amount(" ".join(w[4] for w in seg)) is not None
            )
            if _SUMMARY_ROW_RE.search(ln_txt) or dec_segs >= 2:
                bands.append(ln)

    table_rows: list[list[dict[str, Any]]] = []
    t_x0, t_y0, t_x1, t_y1 = v0, h0, v1, h1

    for band_words in bands:
        if not band_words:
            continue
        by_col: list[list[Word]] = [[] for _ in range(ncols)]
        for w in band_words:
            c_idx = min(ncols - 1, max(0, bisect_right(cols_pt, (w[0] + w[2]) / 2.0) - 1))
            by_col[c_idx].append(w)

        # Jesli w jednej klatce pionowej leza >=2 osobne wiersze z kwotami (,dd), dzielimy te sekcje na wiersze tekstu
        multi_amount_lines = False
        for cw in by_col:
            if len(cw) >= 2:
                c_lns = page_lines(cw)
                if sum(1 for cln in c_lns if _MAP_DEC_RE.search(" ".join(w[4] for w in cln))) >= 2:
                    multi_amount_lines = True
                    break
        non_empty_c = sum(1 for cw in by_col if cw)
        unruled_box = nrows <= 2 and non_empty_c >= 2 and all(len(page_lines(cw)) >= 3 for cw in by_col if cw)
        sub_rows = page_lines(band_words) if (multi_amount_lines or unruled_box) else [band_words]

        for sr_words in sub_rows:
            cells: list[dict[str, Any]] = [
                {"text": "", "sure": 1, "bbox": [0.0, 0.0, 0.0, 0.0], "_w": []} for _ in range(ncols)
            ]
            sr_by_col: list[list[Word]] = [[] for _ in range(ncols)]
            for w in sr_words:
                c_idx = min(ncols - 1, max(0, bisect_right(cols_pt, (w[0] + w[2]) / 2.0) - 1))
                sr_by_col[c_idx].append(w)
            for c_idx, cw in enumerate(sr_by_col):
                if not cw:
                    continue
                ordered = [w for ln in page_lines(cw) for w in ln]
                sx0, sy0 = min(w[0] for w in ordered), min(w[1] for w in ordered)
                sx1, sy1 = max(w[2] for w in ordered), max(w[3] for w in ordered)
                t_x0, t_y0 = min(t_x0, sx0), min(t_y0, sy0)
                t_x1, t_y1 = max(t_x1, sx1), max(t_y1, sy1)
                cells[c_idx] = {
                    "text": " ".join(w[4] for w in ordered),
                    "sure": int(all(w[5] for w in ordered)),
                    "bbox": [round(sx0, 1), round(sy0, 1), round(sx1, 1), round(sy1, 1)],
                    "_w": ordered,
                }
            if any(c["text"] for c in cells):
                table_rows.append(cells)

    if len(table_rows) < 2:
        return None
    return table_rows, (t_x0, t_y0, t_x1, t_y1)


def extract_page_tables(
    words: list[Word],
    mark_words: bool = False,
    human: frozenset[int] = frozenset(),
    grid: dict[str, list[float]] | None = None,
) -> list[dict[str, Any]]:
    """Buduje strukture tabel z komorkami (tekst, pewne, ramka) i kontrola sum Decimal.

    mark_words: wynik kontroli sum trafia tez do slow, zeby tekst, PDF i Politico widzialy to samo co tabela.
    human: id() slow poprawionych przez czlowieka. Tych kontrola nie podwaza.
    grid: opcjonalna narysowana siatka pionowych i poziomych linii (Zadanie 6).
    """
    lines = page_lines(words)
    if not is_table(lines, grid=grid):
        return []

    table_rows: list[list[dict[str, Any]]] = []
    t_x0, t_y0, t_x1, t_y1 = float("inf"), float("inf"), 0.0, 0.0
    used_grid = False

    if grid and len(grid.get("cols", ())) >= 3 and len(grid.get("rows", ())) >= 2:
        grid_res = _extract_grid_table_rows(words, grid["cols"], grid["rows"])
        if grid_res is not None:
            table_rows, (t_x0, t_y0, t_x1, t_y1) = grid_res
            used_grid = True

    if not used_grid:
        seg_rows = [_segments(ln) for ln in lines if ln]
        # Wyznaczanie przedzialow kolumn z wierszy wielokolumnowych
        multi = [segs for segs in seg_rows if len(segs) >= 2]
        if len(multi) < 2:
            return []

        spans = sorted((seg[0][0], seg[-1][2]) for segs in multi for seg in segs)
        cols: list[list[float]] = []
        for x0, x1 in spans:
            placed = False
            for col in cols:
                overlap = min(x1, col[1]) - max(x0, col[0])
                min_w = max(8.0, min(x1 - x0, col[1] - col[0]))
                if overlap > -6.0 and (overlap / min_w > 0.22 or abs((x0 + x1) / 2 - (col[0] + col[1]) / 2) < 22.0):
                    col[0] = min(col[0], x0)
                    col[1] = max(col[1], x1)
                    placed = True
                    break
            if not placed:
                cols.append([float(x0), float(x1)])
        cols.sort(key=lambda c: c[0])
        if len(cols) > 14:
            # Zbyt drobna siatka — scal najblizsze sasiednie kolumny
            merged_cols: list[list[float]] = [cols[0]]
            for c in cols[1:]:
                if c[0] - merged_cols[-1][1] < 8.0:
                    merged_cols[-1][1] = max(merged_cols[-1][1], c[1])
                else:
                    merged_cols.append(c)
            cols = merged_cols

        if len(cols) < 2:
            return []  # wszystko zlalo sie w jedna kolumne: to nie jest tabela, tekst strony zostaje w words
        ncols = len(cols)

        for segs in seg_rows:
            cells: list[dict[str, Any]] = [
                {"text": "", "sure": 1, "bbox": [0.0, 0.0, 0.0, 0.0], "_w": []} for _ in range(ncols)
            ]
            for seg in segs:
                sx0, sy0 = min(w[0] for w in seg), min(w[1] for w in seg)
                sx1, sy1 = max(w[2] for w in seg), max(w[3] for w in seg)
                t_x0, t_y0, t_x1, t_y1 = min(t_x0, sx0), min(t_y0, sy0), max(t_x1, sx1), max(t_y1, sy1)
                mid_x = (sx0 + sx1) / 2.0
                best_c = min(
                    range(ncols),
                    key=lambda idx: 0.0
                    if cols[idx][0] <= mid_x <= cols[idx][1]
                    else min(abs(mid_x - cols[idx][0]), abs(mid_x - cols[idx][1])),
                )
                txt = " ".join(w[4] for w in seg)
                sure = int(all(w[5] for w in seg))
                cur = cells[best_c]
                cur["_w"] += seg
                if cur["text"]:
                    cur["text"] = f"{cur['text']} {txt}"
                    cur["sure"] = min(cur["sure"], sure)
                    cur["bbox"] = [
                        min(cur["bbox"][0], sx0),
                        min(cur["bbox"][1], sy0),
                        max(cur["bbox"][2], sx1),
                        max(cur["bbox"][3], sy1),
                    ]
                else:
                    cur.update(text=txt, sure=sure, bbox=[round(sx0, 1), round(sy0, 1), round(sx1, 1), round(sy1, 1)])
            if any(c["text"] for c in cells):
                table_rows.append(cells)

        if not table_rows:
            return []
        # W trybie bez siatki usuwamy calkowicie puste kolumny
        non_empty_cols = [c_idx for c_idx in range(ncols) if any(r[c_idx]["text"] for r in table_rows)]
        if non_empty_cols and len(non_empty_cols) < ncols:
            table_rows = [[r[c_idx] for c_idx in non_empty_cols] for r in table_rows]

    if not table_rows:
        return []

    sum_checks = verify_table_sums(table_rows)
    for cell in (c for r in table_rows for c in r):
        own = cell.pop("_w")
        if "confirmed_by_sum" not in cell:
            continue
        if own and all(id(w) in human for w in own):
            cell["sure"] = 1
        elif mark_words:
            for w in own:
                if id(w) not in human:
                    w[5] = cell["sure"]
    return [{
        "bbox": [round(t_x0, 1), round(t_y0, 1), round(t_x1, 1), round(t_y1, 1)],
        "cols": len(table_rows[0]),
        "rows": table_rows,
        "sum_checks": sum_checks,
        "sums_ok": all(chk["ok"] for chk in sum_checks) if sum_checks else None,
    }]


def layout_text(words: list[Word], grid: dict[str, list[float]] | None = None) -> str:
    """Tekst z kolumnami oddzielonymi kilkoma spacjami, jak w tabeli na papierze."""
    return "\n".join("    ".join(" ".join(w[4] for w in seg) for seg in _segments(ln, grid=grid)) for ln in page_lines(words))


_END = (".", "!", "?", ":", ";", "”", "\"", "…")
_ITEM = re.compile(r"^(?:§|\d{1,3}[.)]|[a-z][.)]|[-–—•]|[IVXL]{1,5}[.)]|Art\.|Ust\.)")


def paragraphs(words: list[Word]) -> list[dict[str, Any]]:
    """Akapity z jednej strony: nowy zaczyna sie po odstepie, od wciecia albo od numeru punktu."""
    lines = page_lines(words)
    if not lines:
        return []
    gaps = [b[0][1] - a[0][1] for a, b in pairwise(lines)]
    step = median(gaps) if gaps else 14
    full = [ln for ln in lines if len(ln) >= 4] or lines  # numer strony i paproch na marginesie nie wyznaczaja kolumny
    left, right = float(np.percentile([ln[0][0] for ln in full], 15)), float(np.percentile([ln[-1][2] for ln in full], 85))
    size = median(w[3] - w[1] for w in words)
    out: list[dict[str, Any]] = []
    for i, ln in enumerate(lines):
        text = " ".join(w[4] for w in ln)
        l_gap, r_gap = ln[0][0] - left, right - ln[-1][2]
        centred = l_gap > 0.12 * (right - left) and abs(l_gap - r_gap) < 0.1 * (right - left)
        prev = lines[i - 1] if i else None
        ln_h = median(w[3] - w[1] for w in ln)
        prev_h = median(w[3] - w[1] for w in prev) if prev else ln_h
        size_jump = prev is not None and max(ln_h, prev_h) >= 1.32 * max(1.0, min(ln_h, prev_h))
        fresh = (
            prev is None
            or size_jump
            or ln[0][1] - prev[0][1] > 1.45 * step
            or bool(_ITEM.match(text))
            or centred != out[-1]["centred"]
            or (l_gap > 1.2 * size and prev[0][0] - left < 0.6 * size)
            or right - prev[-1][2] > 0.25 * (right - left)
        )
        if fresh:
            out.append({"words": [], "centred": centred, "sizes": [], "y0": ln[0][1], "y1": ln[-1][3]})
        out[-1]["sizes"] += [(w[3] - w[1]) / size for w in ln]
        out[-1]["words"] += [[w[4], w[5]] for w in ln]
        out[-1]["y1"] = max(out[-1]["y1"], ln[-1][3])
    return out


def join_pages(pages: list[list[dict[str, Any]]]) -> list[list[dict[str, Any]]]:
    """Zdanie przeciete granica strony wraca do jednego akapitu (jak heal_split_paragraphs w translatorze)."""
    last: dict[str, Any] | None = None
    for page in pages:
        if page and last:
            first = page[0]
            a, b = last["words"][-1][0], first["words"][0][0]
            if not last["centred"] and not first["centred"] and not a.endswith(_END) and b[:1].islower() and len(last["words"]) > 3:
                if re.search(r"[^\W\d_]-$", a):
                    last["words"][-1] = [a[:-1] + b, min(last["words"][-1][1], first["words"][0][1])]
                    first["words"].pop(0)
                last["words"] += first["words"]
                page.pop(0)
        last = page[-1] if page else last if not page else None
    return pages


def _dehyphen(words: list[list[Any]]) -> list[list[Any]]:
    """Skleja wyrazy podzielone dywizem na koncu wiersza we wszystkich jezykach (PL, EN, DE, FR, ES, CS, UK, RU...)."""
    out: list[list[Any]] = []
    for t, ok in words:
        if out and t[:1].islower():
            prev = str(out[-1][0])
            if re.search(r"[^\W\d_][-\u00ad]$", prev):
                stem = prev[:-1]
                # Nie usuwamy dywizu po skrotowcach WERSALIKAMI (np. 'UE-owskie', 'NATO-wskie', 'COVID-owe')
                letters_only = "".join(ch for ch in stem if ch.isalpha())
                if letters_only and not (len(letters_only) >= 2 and letters_only.isupper()):
                    out[-1] = [stem + t, min(out[-1][1], ok)]
                    continue
        out.append([t, ok])
    return out


_NUM = re.compile(r"^[-–(+]?\d[\d.,]*[)%]?[.,;]?$")
_NUM_DAMAGED = re.compile(r"^(?=.*\d)[-–(+.,:;'\dOoIlSBZ|]+[)%]?$")  # niepewny kawalek kwoty: '73O', '.730,63', ',63'


def mask_numbers(words: list[Word], grid: dict[str, list[float]] | None = None) -> list[Word]:
    """Zakrywa liczby, ktorych program nie jest pewny. Jedna niepewna grupa cyfr zakrywa cala kwote: '[?] 344,86' byloby falszywa kwota."""
    out: list[Word] = []
    for line in page_lines([list(w) for w in words]):
        run: list[Word] = []
        for w in [*line, None]:
            can_join = False
            if w is not None and (_NUM.match(w[4]) or (run or not w[5]) and _NUM_DAMAGED.match(w[4])):
                if not run:
                    can_join = True
                else:
                    # Osobne kwoty rozdziela tylko narysowana linia albo pewny, pelny zapis obu stron.
                    # Sam wyglad cyfr nie wystarcza: '49? 73,63' to moze byc zle odczytane 49 730,63.
                    c_prev = _word_grid_col(run[-1], grid)
                    c_cur = _word_grid_col(w, grid)
                    ruled_apart = c_prev is not None and c_cur is not None and c_prev != c_cur
                    can_join = not ruled_apart and w[0] - run[-1][2] < 1.6 * (w[3] - w[1])
            if can_join:
                run.append(w)
                continue
            if any(not x[5] for x in run):
                for x in run:
                    x[4] = "[?]"
            run = [w] if w is not None and (_NUM.match(w[4]) or not w[5] and _NUM_DAMAGED.match(w[4])) else []
            if w is not None and not run and not w[5] and re.search(r"\d", w[4]):
                w[4] = "[?]"
        out += line
    return out


def plain_text(pages: list[dict[str, Any]], marks: bool = True, only_sure_numbers: bool = False) -> str:
    """Tekst dla czlowieka i dla programu Politico (ten drugi bez niepewnych liczb)."""
    out = []
    for n, p in enumerate(pages, start=1):
        grid = p.get("table_grid")
        if only_sure_numbers and p["ocr"]:
            p = {**p, "words": mask_numbers(p["words"], grid=grid)}
        lines = page_lines(p["words"])
        body = (
            layout_text(p["words"], grid=grid)
            if is_table(lines, grid=grid)
            else "\n".join(" ".join(t for t, _ in _dehyphen(x["words"])) for x in paragraphs(p["words"]))
        )
        out.append(f"--- STRONA {n} ---\n{body}" if marks else body)
    return "\n\n".join(out).strip()


def _one_engine_pct(pages: list[dict[str, Any]]) -> int | None:
    """Procent pewnych slow liczony jak przed wersja 2.1. Tylko on nadaje sie do porownan ze starymi odczytami."""
    counts = [p["one_engine"] for p in pages if p["ocr"] and "one_engine" in p]
    if not counts or len(counts) != sum(bool(p["ocr"]) for p in pages):
        return None
    total = sum(n for _, n in counts)
    return round(100 * sum(s for s, _ in counts) / total) if total else None


def quality(pages: list[dict[str, Any]]) -> dict[str, Any]:
    words = [w for p in pages if p["ocr"] for w in p["words"] if re.search(r"\w", w[4])]
    sure = sum(w[5] for w in words)
    tables_count = sum(len(p.get("tables", ())) for p in pages)
    sum_checks = [chk for p in pages for tb in p.get("tables", ()) for chk in tb.get("sum_checks", ())]
    return {
        "pages": len(pages),
        "scans": sum(p["ocr"] for p in pages),
        "words": len(words),
        "unsure": len(words) - sure,
        "sure_pct": round(100 * sure / len(words)) if words else None,
        "one_engine_pct": _one_engine_pct(pages),
        "tables": tables_count,
        "sum_checks": len(sum_checks),
        "sum_mismatches": sum(not chk["ok"] for chk in sum_checks),
    }


# ============================================================ ZAPIS PDF, EPUB 3, MD, TXT
_FONT = pymupdf.Font("helv")


def _fit(text: str, w: Word, limit: float = 40) -> float:
    return max(3.0, min(limit, (w[2] - w[0]) / max(0.01, _FONT.text_length(text, 1))))


def searchable_pdf(source: str | Path | bytes, pages: list[dict[str, Any]], *, add_toc: bool = True) -> bytes:
    """Oryginalny plik z niewidoczna warstwa tekstu dokladnie nad drukiem oraz zakladkami PDF."""
    with _open(source) as doc:
        # Grupowanie po source_page (obsluguje tez podzielone rozkladowki)
        by_src: dict[int, list[dict[str, Any]]] = {}
        for idx, p in enumerate(pages):
            s_idx = int(p.get("source_page", idx))
            by_src.setdefault(s_idx, []).append(p)

        for s_idx, page in enumerate(doc):
            for p in by_src.get(s_idx, ()):
                if not p["ocr"] or not p["words"]:
                    continue
                back = pymupdf.Matrix(*p["matrix"])
                tw = pymupdf.TextWriter(page.rect)
                for w in p["words"]:
                    pt = pymupdf.Point(w[0], w[3] - 0.2 * (w[3] - w[1])) * back
                    tw.append(pt, w[4] + " ", font=_FONT, fontsize=_fit(w[4], w))
                tw.write_text(page, render_mode=3)

        if add_toc and not doc.get_toc():
            try:
                import book_exporter as be

                toc = be.extract_pdf_outline(pages, max_page=len(doc))
                if toc:
                    doc.set_toc(toc)
            except Exception:
                pass
        return doc.tobytes(garbage=3, deflate=True)


def readable_pdf(
    pages: list[dict[str, Any]],
    title: str,
    *,
    book_mode: bool = False,
    highlight_unsure: bool = True,
    source: str | Path | bytes | None = None,
) -> bytes:
    """Czysty wydruk. W trybie ksiazki usuwa zywa pagine, zachowuje ilustracje i tworzy zakladki rozdzialow."""
    if book_mode:
        import book_exporter as be

        return be.build_book_pdf(pages, title, source=source, highlight_unsure=highlight_unsure)

    out = pymupdf.open()
    prose: list[tuple[int, list[dict[str, Any]]]] = []

    def flush() -> None:
        if not prose:
            return
        joined = join_pages([x for _, x in prose])
        _write_prose(out, [(n, x) for (n, _), x in zip(prose, joined, strict=True)], highlight_unsure=highlight_unsure)
        prose.clear()

    for n, p in enumerate(pages, start=1):
        if is_table(page_lines(p["words"]), grid=p.get("table_grid")):
            flush()
            _write_layout(out, n, p, highlight_unsure=highlight_unsure)
        else:
            prose.append((n, paragraphs(p["words"])))
    flush()
    if not len(out):
        out.new_page()
    total = len(out)
    note = "odczyt maszynowy, żółte słowa sprawdź w oryginale" if highlight_unsure else "odczyt maszynowy AC AIOCR Book Reader"
    for i, page in enumerate(out, start=1):
        page.wrap_contents()
        tw = pymupdf.TextWriter(page.rect, color=(0.45, 0.45, 0.45))
        tw.append((40, page.rect.height - 18), f"{title[:80]}   |   {note}   |   {i} / {total}", font=_FONT, fontsize=7)
        tw.write_text(page)
    out.set_metadata({"title": title, "producer": f"AC AIOCR Book Reader {VERSION}"})
    out.subset_fonts()
    return out.tobytes(garbage=3, deflate=True)


def _write_layout(out: pymupdf.Document, number: int, p: dict[str, Any], *, highlight_unsure: bool = True) -> None:
    w, h = p["size"]
    page = out.new_page(width=w, height=h + 24)
    tw = pymupdf.TextWriter(page.rect)
    grid = p.get("table_grid")
    for line in page_lines(p["words"]):
        size = max(5.5, min(26, median(_fit(x[4], x) for x in line)))
        base = median(x[3] - 0.22 * (x[3] - x[1]) for x in line)
        for seg in _segments(line, grid=grid):
            x = seg[0][0]
            room = max(seg[-1][2] - x, 1)
            s = min(size, room / max(0.01, _FONT.text_length(" ".join(k[4] for k in seg), 1)))
            for k in seg:
                adv = _FONT.text_length(k[4], s)
                if highlight_unsure and not k[5]:
                    page.draw_rect(
                        pymupdf.Rect(x - 0.5, base - 0.85 * s, x + adv + 0.5, base + 0.25 * s),
                        color=None,
                        fill=(1, 0.93, 0.45),
                        overlay=False,
                    )
                tw.append((x, base), k[4], font=_FONT, fontsize=s)
                x += adv + _FONT.text_length(" ", s)
    tw.append((w - 95, 12), f"strona {number} oryginału", font=_FONT, fontsize=7)
    tw.write_text(page)


def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _write_prose(
    out: pymupdf.Document,
    pages: list[tuple[int, list[dict[str, Any]]]],
    *,
    highlight_unsure: bool = True,
) -> None:
    html = []
    for n, paras in pages:
        html.append(f'<p class="s">strona {n} oryginału</p>')
        for x in paras:
            if not x["words"]:
                continue
            body = " ".join(
                _esc(t) if (ok or not highlight_unsure) else f'<span class="u">{_esc(t)}</span>'
                for t, ok in _dehyphen(x["words"])
            )
            cls = "h" if median(x["sizes"]) > 1.3 and len(x["words"]) < 16 else "c" if x["centred"] else "p"
            html.append(f'<p class="{cls}">{body}</p>')
    css = (
        "body{font-family:serif;font-size:11.5pt;line-height:1.4}.p{margin:0 0 7pt 0;text-align:left}.c{text-align:center;margin:0 0 7pt 0}"
        ".h{font-size:14pt;font-weight:bold;margin:8pt 0 8pt 0}.s{font-family:sans-serif;font-size:7.5pt;color:#777;margin:10pt 0 5pt 0}.u{background-color:#ffed73}"
    )
    box = pymupdf.paper_rect("a4")
    story = pymupdf.Story(html="".join(html), user_css=css)
    with io.BytesIO() as buf:
        writer = pymupdf.DocumentWriter(buf)
        more = 1
        while more:
            dev = writer.begin_page(box)
            more, _ = story.place(box + (56, 50, -56, -50))
            story.draw(dev)
            writer.end_page()
        writer.close()
        with pymupdf.open("pdf", buf.getvalue()) as part:
            out.insert_pdf(part)


def markdown_text(
    pages: list[dict[str, Any]],
    title: str = "",
    *,
    book_mode: bool = False,
    only_sure_numbers: bool = False,
    mark_unsure: bool = False,
    source: str | Path | bytes | None = None,
    media_dir: Path | None = None,
) -> str:
    """Generuje czytelny dokument Markdown (.md) z naglowkami, tabelami GFM i ilustracjami."""
    import book_exporter as be

    return be.build_markdown(
        pages,
        title=title,
        book_mode=book_mode,
        only_sure_numbers=only_sure_numbers,
        mark_unsure=mark_unsure,
        source=source,
        media_dir=media_dir,
    )


def epub_bytes(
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
    """Generuje kompletny pakiet EPUB 3 (.epub) ze spisem tresci, rozdzialami, tabelami, ilustracjami i okladka."""
    import book_exporter as be

    return be.build_epub_bytes(
        pages,
        title=title,
        lang=lang,
        book_mode=book_mode,
        highlight_unsure=highlight_unsure,
        only_sure_numbers=only_sure_numbers,
        source=source,
        cover_path=cover_path,
    )


def tables_xlsx_bytes(pages: list[dict[str, Any]], title: str = "Tabele") -> bytes:
    """Zapisuje tabele z odczytu do arkusza Excel .xlsx (niepewne komorki na zolto — Prompt 3)."""
    import book_exporter as be

    return be.build_tables_xlsx_bytes(pages, title=title)


def docx_bytes(
    pages: list[dict[str, Any]],
    title: str,
    *,
    lang: str = "pl",
    book_mode: bool = False,
    highlight_unsure: bool = True,
    only_sure_numbers: bool = False,
    source: str | Path | bytes | None = None,
) -> bytes:
    """Generuje w pelni edytowalny dokument Word (.docx, OpenXML) pod edycje i tlumaczenie na inne jezyki."""
    import book_exporter as be

    return be.build_docx_bytes(
        pages,
        title=title,
        lang=lang,
        book_mode=book_mode,
        highlight_unsure=highlight_unsure,
        only_sure_numbers=only_sure_numbers,
        source=source,
    )


def html_text(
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
    """Generuje edytowalny dokument HTML5 (.html) pod przegladarki i narzedzia CAT."""
    import book_exporter as be

    return be.build_html(
        pages,
        title=title,
        lang=lang,
        book_mode=book_mode,
        highlight_unsure=highlight_unsure,
        only_sure_numbers=only_sure_numbers,
        source=source,
        media_dir=media_dir,
    )


# ============================================================ PLIKI I KONWERSJA WIELOFORMATOWA
ALL_FORMATS = ("przeszukiwalny", "czytelny", "docx", "epub", "html", "md", "txt", "xlsx")
DEFAULT_FORMATS = ("przeszukiwalny", "czytelny", "txt")
TRANSLATION_FORMATS = ("przeszukiwalny", "docx", "epub", "html", "md", "txt")


def parse_formats(raw: str | Sequence[str] | None) -> tuple[str, ...]:
    if raw is None:
        return DEFAULT_FORMATS
    items = [x.strip().lower() for x in (raw.split(",") if isinstance(raw, str) else raw) if str(x).strip()]
    if not items:
        return DEFAULT_FORMATS
    out: list[str] = []
    for item in items:
        if item in ("all", "wszystkie"):
            for k in ("przeszukiwalny", "czytelny", "epub", "md", "txt"):
                if k not in out:
                    out.append(k)
        elif item in ("edycja", "tlumaczenie", "translate", "all+docx"):
            for k in TRANSLATION_FORMATS:
                if k not in out:
                    out.append(k)
        elif item in ("all+xlsx", "pelne"):
            for k in ALL_FORMATS:
                if k not in out:
                    out.append(k)
        elif item == "pdf":
            for k in ("przeszukiwalny", "czytelny"):
                if k not in out:
                    out.append(k)
        elif item in ("przeszukiwalny", "pdf_searchable", "searchable"):
            if "przeszukiwalny" not in out:
                out.append("przeszukiwalny")
        elif item in ("czytelny", "pdf_readable", "readable"):
            if "czytelny" not in out:
                out.append("czytelny")
        elif item in ("docx", "word"):
            if "docx" not in out:
                out.append("docx")
        elif item == "epub":
            if "epub" not in out:
                out.append("epub")
        elif item in ("html", "htm"):
            if "html" not in out:
                out.append("html")
        elif item in ("md", "markdown"):
            if "md" not in out:
                out.append("md")
        elif item in ("txt", "tekst", "text"):
            if "txt" not in out:
                out.append("txt")
        elif item in ("xlsx", "excel", "tabele"):
            if "xlsx" not in out:
                out.append("xlsx")
        else:
            raise ReaderError(kom("Nieznany format wyjściowy: {name}", name=item))
    return tuple(out) or DEFAULT_FORMATS


def collect(paths: Iterable[str | Path]) -> list[Path]:
    out: list[Path] = []
    allowed = (".pdf", *IMAGES, *OFFICE)
    known_outputs = set(_written_files().keys())
    for raw in paths:
        if not raw:
            continue
        p = Path(raw)
        if p.is_dir():
            out += [
                f
                for f in sorted(p.rglob("*"))
                if f.is_file()
                and f.suffix.lower() in allowed
                and not _MADE_BY_US.search(f.stem)
                and os.path.normcase(str(f.resolve())) not in known_outputs
            ]
        elif p.is_file() and p.suffix.lower() in allowed and not _MADE_BY_US.search(p.stem):
            out.append(p)
    return list(dict.fromkeys(out))


_OUTPUTS = "zapisane_pliki.json"
_MADE_BY_US = re.compile(r"(?:_przeszukiwalny|_czytelny|_ksiazka|_tabele|_edycja)(?:_\d+)?$")


def _written_files() -> dict[str, list[str]]:
    try:
        data = json.loads((CACHE / _OUTPUTS).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_output(target: Path, data: bytes, src: Path, spare: str = "_odczyt") -> Path:
    """Nadpisuje tylko plik, ktory program sam zapisal z tego samego skanu i ktorego nikt od tej pory nie zmienil.

    W kazdym innym razie wynik dostaje nowa nazwe: skan_odczyt.epub, skan_odczyt_2.epub...
    """
    known = _written_files()
    origin = os.path.normcase(str(src.resolve()))

    def ours(p: Path) -> bool:
        if not p.exists():
            return True
        try:
            return known.get(os.path.normcase(str(p.resolve()))) == [hashlib.sha256(p.read_bytes()).hexdigest(), origin]
        except OSError:
            return False

    path, n = target, 1
    while not ours(path):
        tail = spare if n == 1 and spare else f"{spare}_{n + (not spare)}"
        path = target.with_name(f"{target.stem}{tail}{target.suffix}")
        n += 1
    _write_atomic(path, data)
    known = {k: v for k, v in _written_files().items() if os.path.exists(k)}
    known[os.path.normcase(str(path.resolve()))] = [hashlib.sha256(data).hexdigest(), origin]
    try:
        _write_atomic(CACHE / _OUTPUTS, json.dumps(known, ensure_ascii=False, indent=1).encode("utf-8"))
    except (OSError, ReaderError):
        pass  # bez spisu nastepny zapis dostanie nowa nazwe, nic nie zginie
    return path


def export_pages(
    src: Path,
    pages: list[dict[str, Any]],
    out_dir: str | Path | None = None,
    *,
    lang: str = "pol",
    formats: Sequence[str] | str | None = None,
    book_mode: bool = False,
    highlight_unsure: bool = True,
    only_sure_numbers: bool = False,
    cover_path: str | Path | None = None,
) -> dict[str, str]:
    """Zapisuje juz odczytane strony do wybranych formatow (PDF, DOCX, EPUB 3, HTML, MD, TXT, XLSX)."""
    folder = Path(out_dir) if out_dir else src.parent
    folder.mkdir(parents=True, exist_ok=True)
    chosen = parse_formats(formats)
    iso_lang = tb.lang_to_iso(lang)
    is_office_src = src.suffix.lower() in OFFICE
    written: dict[str, str] = {}

    if "przeszukiwalny" in chosen and not is_office_src:
        target = folder / f"{src.stem}_przeszukiwalny.pdf"
        _write_atomic(target, searchable_pdf(src, pages, add_toc=True))
        written["przeszukiwalny"] = str(target)

    if "czytelny" in chosen:
        target = folder / f"{src.stem}_czytelny.pdf"
        work_pages = (
            [{**p, "words": mask_numbers(p["words"], grid=p.get("table_grid"))} if (only_sure_numbers and p["ocr"]) else p for p in pages]
            if only_sure_numbers
            else pages
        )
        _write_atomic(
            target,
            readable_pdf(work_pages, src.stem, book_mode=book_mode, highlight_unsure=highlight_unsure, source=src),
        )
        written["czytelny"] = str(target)

    if "docx" in chosen:
        docx_target = _write_output(
            folder / f"{src.stem}.docx",
            docx_bytes(
                pages,
                src.stem,
                lang=iso_lang,
                book_mode=book_mode,
                highlight_unsure=highlight_unsure and not book_mode,
                only_sure_numbers=only_sure_numbers,
                source=src,
            ),
            src,
            "_edycja",
        )
        written["docx"] = str(docx_target)

    if "epub" in chosen:
        target = _write_output(
            folder / f"{src.stem}.epub",
            epub_bytes(
                pages,
                src.stem,
                lang=iso_lang,
                book_mode=book_mode,
                highlight_unsure=highlight_unsure and not book_mode,
                only_sure_numbers=only_sure_numbers,
                source=src,
                cover_path=cover_path,
            ),
            src,
        )
        written["epub"] = str(target)

    if "html" in chosen:
        html_target = folder / f"{src.stem}.html"
        media_dir = (folder / f"{src.stem}_media") if book_mode else None
        html_content = html_text(
            pages,
            title=src.stem,
            lang=iso_lang,
            book_mode=book_mode,
            highlight_unsure=highlight_unsure and not book_mode,
            only_sure_numbers=only_sure_numbers,
            source=src,
            media_dir=media_dir,
        )
        html_target = _write_output(html_target, html_content.encode("utf-8"), src, "_edycja")
        written["html"] = str(html_target)

    if "md" in chosen:
        target = folder / f"{src.stem}.md"
        media_dir = (folder / f"{src.stem}_media") if book_mode else None
        md_content = markdown_text(
            pages,
            title=src.stem,
            book_mode=book_mode,
            only_sure_numbers=only_sure_numbers,
            mark_unsure=highlight_unsure and not book_mode,
            source=src,
            media_dir=media_dir,
        )
        target = _write_output(target, md_content.encode("utf-8"), src)
        written["md"] = str(target)

    if "txt" in chosen:
        if book_mode:
            import book_exporter as be

            txt_str = be.build_book_txt(pages, only_sure_numbers=only_sure_numbers)
        else:
            txt_str = plain_text(pages, marks=True, only_sure_numbers=only_sure_numbers)
        txt_target = _write_output(folder / f"{src.stem}.txt", txt_str.encode("utf-8-sig"), src, "_tekst")
        written["tekst"] = str(txt_target)

    if "xlsx" in chosen and any(p.get("tables") for p in pages):
        xlsx_target = _write_output(folder / f"{src.stem}_tabele.xlsx", tables_xlsx_bytes(pages, title=src.stem), src, "")
        written["tabele_xlsx"] = str(xlsx_target)

    return written


def convert(
    path: str | Path,
    out_dir: str | Path | None = None,
    lang: str = "pol",
    *,
    workers: int = 1,
    progress: Callable[[int, int], None] | None = None,
    stop: threading.Event | None = None,
    formats: Sequence[str] | str | None = None,
    book_mode: bool = False,
    enhance: str = "off",
    highlight_unsure: bool = True,
    only_sure_numbers: bool = False,
    cover_path: str | Path | None = None,
) -> dict[str, Any]:
    """Konwertuje skan na wybrane formaty (domyslnie: PDF przeszukiwalny, PDF czytelny i TXT; opcjonalnie EPUB 3 i MD)."""
    src = Path(path)
    pages = read_document(
        src,
        lang,
        workers=workers,
        progress=progress,
        stop=stop,
        book_mode=book_mode,
        enhance=enhance,
    )
    files = export_pages(
        src,
        pages,
        out_dir=out_dir,
        lang=lang,
        formats=formats,
        book_mode=book_mode,
        highlight_unsure=highlight_unsure,
        only_sure_numbers=only_sure_numbers,
        cover_path=cover_path,
    )
    return {"files": files, **quality(pages)}


def default_workers() -> int:
    return max(1, min(6, (os.cpu_count() or 2) // 2 - 1))


def _run_politico_json(source_path: str, lang: str, only_sure_numbers: bool) -> int:
    """Tryb mostu JSON dla zewnetrznych programow (np. Aquarius Codex Politico w trybie samego pliku EXE)."""
    try:
        pages = read_document(source_path, lang=lang, workers=default_workers(), cache=None)
        payload = {
            "ok": True,
            "version": VERSION,
            "text": plain_text(pages, only_sure_numbers=only_sure_numbers),
            "quality": quality(pages),
            "pages": pages,
        }
    except Exception as exc:  # noqa: BLE001
        payload = {"ok": False, "error": str(exc)}
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()
    return 0 if payload.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="AC AIOCR Book Reader v2.2: skany PDF na DOCX, EPUB 3, PDF, HTML, Markdown i TXT")
    ap.add_argument("pliki", nargs="*", help="Pliki PDF, zdjęcia albo foldery")
    ap.add_argument("--wynik", help="Folder na wyniki (domyślnie obok oryginału)")
    ap.add_argument("--jezyk", default="pol", help="Kod języka Tesseract, np. pol, eng, pol+eng, deu, fra, spa, ukr")
    ap.add_argument("--pobierz-jezyk", default=None, help="Pobierz słownik(i) OCR do tessdata, np. deu,fra,ukr")
    ap.add_argument("--formaty", default=None, help="Lista formatów: pdf,przeszukiwalny,czytelny,docx,epub,html,md,txt,xlsx,tlumaczenie,all")
    ap.add_argument("--ksiazka", action="store_true", help="Tryb książki: rozdziały, spis treści, żywa pagina, rozkładówki, ilustracje")
    ap.add_argument("--do-tlumaczenia", action="store_true", help="Tryb pod edycję i dalsze tłumaczenie (DOCX + EPUB 3 + PDF + HTML + MD + TXT, bez paginy)")
    ap.add_argument("--ulepsz", default="off", choices=("auto", "always", "off"), help="Ulepszanie obrazu przed odczytem (próbne, domyślnie wyłączone do czasu pomiaru)")
    ap.add_argument("--bez-zoltych", action="store_true", help="Nie zaznaczaj niepewnych słów na żółto w czystym PDF/DOCX/EPUB")
    ap.add_argument("--tylko-pewne-liczby", action="store_true", help="Maskuj niepewne liczby jako [?] (tryb bezpieczeństwa Politico)")
    ap.add_argument("--okladka", default=None, help="Ścieżka do własnego obrazka okładki EPUB")
    ap.add_argument("--politico-json", action="store_true", help="Wypisz wynik odczytu pojedynczego pliku jako JSON na stdout")
    a = ap.parse_args(argv)

    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")

    if a.pobierz_jezyk:
        dest = HERE / "tessdata"
        codes = [c.strip().lower() for c in a.pobierz_jezyk.split(",") if c.strip()]
        bad_dl = 0
        for code in codes:
            try:
                saved = tb.download_tessdata_lang(code, dest)
                print(f"Pobrano słownik OCR: {saved}", flush=True)
            except (ValueError, RuntimeError, OSError) as exc:
                bad_dl += 1
                print(f"BŁĄD pobierania ({code}): {exc}", flush=True)
        if not a.pliki:
            return 1 if bad_dl else 0

    if a.politico_json:
        if not a.pliki:
            sys.stdout.write(json.dumps({"ok": False, "error": "Brak ścieżki pliku"}))
            return 1
        return _run_politico_json(a.pliki[0], a.jezyk, a.tylko_pewne_liczby)

    if not a.pliki:
        ap.print_help()
        return 1

    book_mode = bool(a.ksiazka or a.do_tlumaczenia)
    highlight_unsure = not (a.bez_zoltych or a.do_tlumaczenia)
    formats = a.formaty or ("tlumaczenie" if a.do_tlumaczenia else ("all" if a.ksiazka else None))
    files, bad = collect(a.pliki), 0
    for i, f in enumerate(files, start=1):
        print(f"[{i}/{len(files)}] {f.name}", flush=True)
        try:
            r = convert(
                f,
                a.wynik,
                a.jezyk,
                workers=default_workers(),
                progress=lambda n, t: print(f"    strona {n} z {t}", end="\r", flush=True),
                formats=formats,
                book_mode=book_mode,
                enhance=a.ulepsz,
                highlight_unsure=highlight_unsure,
                only_sure_numbers=a.tylko_pewne_liczby,
                cover_path=a.okladka,
            )
            fmts_done = ", ".join(r["files"].keys())
            print(
                f"    gotowe ({fmts_done}): {r['pages']} stron, skanów {r['scans']}"
                + (f", pewnych słów {r['sure_pct']}%" if r["sure_pct"] is not None else ""),
                flush=True,
            )
        except (ReaderError, OSError, RuntimeError) as exc:
            bad += 1
            print(f"    BŁĄD: {exc}", flush=True)
    if not files:
        print("Nie znalazłem plików PDF ani zdjęć.")
    return 1 if bad or not files else 0


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    raise SystemExit(main())
