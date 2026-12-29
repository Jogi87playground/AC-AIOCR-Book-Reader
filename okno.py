# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""AC AIOCR Book Reader v2.0: okno programu (futurystyczny interfejs HUD w stylu Aquarius Codex Pro)."""

from __future__ import annotations

import multiprocessing
import sys

from gui_pro import run_gui


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(run_gui(sys.argv[1:]))
