# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
Drugi, niezalezny silnik OCR: PP-OCRv6 (Apache 2.0) przez onnxruntime. Lokalnie, bez internetu.

Tesseract czyta strone kilka razy, ale to zawsze ten sam silnik, wiec potrafi powtorzyc wlasny blad.
Ten modul czyta kazde znalezione slowo jeszcze raz, innym silnikiem. Sam niczego nie szuka i nie zgaduje.

Silnik jest dodatkiem. Program szuka go kolejno:
  1. w folderze silnik2 obok programu (model .onnx i podfolder lib z onnxruntime),
  2. w zainstalowanych pakietach Pythona (rapidocr i onnxruntime).
Bez niego Book Reader dziala tak jak w wersji 2.0.4.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np

from komunikaty import kom

MODEL = "PP-OCRv6_rec_small.onnx"
HEIGHT = 48
NAME = "PP-OCRv6"
_state: dict[str, Any] = {}


def _folders() -> list[Path]:
    here = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    return [Path(p) for p in (os.environ.get("AIOCR_SILNIK2"), here / "silnik2", Path(__file__).resolve().parent / "silnik2") if p]


def _model_path() -> Path | None:
    for folder in _folders():
        if (folder / MODEL).is_file():
            lib = folder / "lib"
            if lib.is_dir() and str(lib) not in sys.path:
                sys.path.append(str(lib))
            return folder / MODEL
    spec = importlib.util.find_spec("rapidocr")
    if spec and spec.origin:
        path = Path(spec.origin).parent / "models" / MODEL
        if path.is_file():
            return path
    return None


def _load() -> dict[str, Any]:
    if not _state:
        _state["session"] = None
        if os.environ.get("AIOCR_SILNIK2") == "0":
            _state["why"] = "wyłączony"
            return _state
        try:
            path = _model_path()
            if path is None:
                _state["why"] = "brak modelu"
                return _state
            import onnxruntime as ort

            opt = ort.SessionOptions()
            opt.intra_op_num_threads = 1  # strony i tak sa czytane w kilku procesach naraz
            opt.inter_op_num_threads = 1
            opt.log_severity_level = 3
            session = ort.InferenceSession(str(path), opt, providers=["CPUExecutionProvider"])
            chars = session.get_modelmeta().custom_metadata_map["character"].split("\n")
            missing = [c for c in "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ" if c not in chars]
            if missing:
                raise ValueError("model nie zna liter " + "".join(missing))
            _state.update(session=session, chars=["", *chars, " "], input=session.get_inputs()[0].name, why="")
        except Exception as exc:  # noqa: BLE001  dodatek nie moze zatrzymac programu
            _state.update(session=None, why=f"{type(exc).__name__}: {exc}"[:200])
    return _state


def available() -> bool:
    return _load()["session"] is not None


def status() -> str:
    """Jedno zdanie do logu: czy silnik dziala, a jezeli nie, to dlaczego."""
    if available():
        return kom("drugi silnik {name}: działa", name=NAME)
    why = _load()["why"]
    why = {"wyłączony": kom("wyłączony"), "brak modelu": kom("brak modelu")}.get(why, why)
    return kom("drugi silnik {name}: nie działa ({why})", name=NAME, why=why)


def _fit(crop: np.ndarray) -> np.ndarray:
    """Wycinek w skali szarosci na wysokosc 48 px, dwuliniowo. Przy zmniejszaniu najpierw usrednianie, zeby nie gubic kresek."""
    while crop.shape[0] >= 2 * HEIGHT and crop.shape[1] >= 2:
        h, w = crop.shape[0] // 2 * 2, crop.shape[1] // 2 * 2
        crop = crop[:h, :w].reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    h, w = crop.shape
    width = max(16, int(np.ceil(HEIGHT * w / h)))
    y = np.clip((np.arange(HEIGHT) + 0.5) * h / HEIGHT - 0.5, 0, h - 1)
    x = np.clip((np.arange(width) + 0.5) * w / width - 0.5, 0, w - 1)
    y0, x0 = y.astype(int), x.astype(int)
    y1, x1 = np.minimum(y0 + 1, h - 1), np.minimum(x0 + 1, w - 1)
    fy, fx = (y - y0)[:, None], (x - x0)[None, :]
    c = crop.astype(np.float32)
    return (c[y0][:, x0] * (1 - fx) + c[y0][:, x1] * fx) * (1 - fy) + (c[y1][:, x0] * (1 - fx) + c[y1][:, x1] * fx) * fy


def read_crops(crops: list[np.ndarray], batch: int = 16) -> list[tuple[str, float]]:
    """Tekst i pewnosc (0-1) kazdego wycinka."""
    st = _load()
    out: list[tuple[str, float]] = [("", 0.0)] * len(crops)
    if st["session"] is None or not crops:
        return out
    fitted = [_fit(c) for c in crops]
    order = sorted(range(len(crops)), key=lambda i: fitted[i].shape[1])
    for start in range(0, len(order), batch):
        part = order[start : start + batch]
        width = max(HEIGHT, max(fitted[i].shape[1] for i in part))
        data = np.zeros((len(part), 3, HEIGHT, width), np.float32)
        for row, i in enumerate(part):
            data[row, :, :, : fitted[i].shape[1]] = fitted[i] / 127.5 - 1.0
        prob = st["session"].run(None, {st["input"]: data})[0]
        best, conf = prob.argmax(axis=2), prob.max(axis=2)
        for row, i in enumerate(part):
            text, scores, last = [], [], 0
            for code, score in zip(best[row].tolist(), conf[row].tolist(), strict=True):
                if code and code != last:
                    text.append(st["chars"][code] if code < len(st["chars"]) else " ")
                    scores.append(score)
                last = code
            out[i] = ("".join(text).strip(), float(np.mean(scores)) if scores else 0.0)
    return out
