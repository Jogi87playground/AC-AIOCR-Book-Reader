# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
Komunikaty programu (dziennik, etap pracy, błędy) w języku okna.

Kluczem jest polski tekst, tłumaczenia leżą w sekcji "log" plików lang/<kod>.json.
Bez tych plików (np. gdy moduły wczytuje Politico) komunikaty zostają po polsku.
"""

from __future__ import annotations

from typing import Any

_state: dict[str, Any] = {"lang": "pl", "texts": {}}


def set_language(code: str | None) -> None:
    lang, texts = (code or "pl"), {}
    if lang != "pl":
        try:
            from ui_assets import load_lang_pack

            texts = load_lang_pack(lang).get("log") or {}
        except Exception:  # noqa: BLE001  brak tlumaczenia nie moze zatrzymac programu
            texts = {}
    _state.update(lang=lang, texts=texts)


def kom(text: str, **kwargs: Any) -> str:
    """Komunikat w języku okna. Pola {nazwa} wypełnia podanymi wartościami."""
    out = str(_state["texts"].get(text) or text)
    for k, v in kwargs.items():
        out = out.replace("{" + k + "}", str(v))
    return out
