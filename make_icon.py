# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""Generuje wielorozdzielcza ikone Windows .ico (16..256 px) z wektorowego emblematu SVG przy pomocy PyMuPDF."""

from __future__ import annotations

import struct
from pathlib import Path

import pymupdf

from ui_assets import BOOK_READER_ICON_SVG


def build_ico(out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sizes = (16, 32, 48, 64, 256)
    png_frames: list[tuple[int, bytes]] = []
    with pymupdf.open("svg", BOOK_READER_ICON_SVG.encode("utf-8")) as svg_doc:
        page = svg_doc[0]
        base_w = max(1.0, page.rect.width)
        for sz in sizes:
            scale = sz / base_w
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=True)
            png_frames.append((sz, pix.tobytes("png")))

    header = struct.pack("<HHH", 0, 1, len(png_frames))
    offset = 6 + 16 * len(png_frames)
    entries = bytearray()
    payload = bytearray()
    for sz, data in png_frames:
        dim = 0 if sz >= 256 else sz
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        payload += data
        offset += len(data)

    out_path.write_bytes(bytes(header + entries + payload))
    return out_path


if __name__ == "__main__":
    target = Path(__file__).resolve().parent / "assets" / "book_reader.ico"
    build_ico(target)
    print(f"Wygenerowano ikone: {target} ({target.stat().st_size} B)")
