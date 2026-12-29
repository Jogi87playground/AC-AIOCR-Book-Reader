# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
AC AIOCR Book Reader v2.2 — Szablon HTML5 / CSS3 / JS w futurystycznym stylu HUD Aquarius Codex Pro
z pełną obsługą 4 wersji językowych (EN, PL, RU, ZH) i opisów w szklanych dymkach HUD ładowanych z katalogu lang/.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

SUPPORTED_UI_LANGS: tuple[str, ...] = ("en", "pl", "ru", "zh")
DEFAULT_UI_LANG = "pl"


def _candidate_lang_dirs() -> list[Path]:
    frozen = bool(getattr(sys, "frozen", False))
    here = Path(sys.executable).resolve().parent if frozen else Path(__file__).resolve().parent
    bundle = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    src_dir = Path(__file__).resolve().parent
    out: list[Path] = []
    for base in (here, bundle, src_dir):
        cand = base / "lang"
        if cand.is_dir() and cand not in out:
            out.append(cand)
    return out


def resolve_lang_dir() -> Path:
    dirs = _candidate_lang_dirs()
    return dirs[0] if dirs else (Path(__file__).resolve().parent / "lang")


def normalize_ui_lang(code: str | None) -> str:
    raw = (code or "").strip().lower().split("-", 1)[0].split("_", 1)[0]
    return raw if raw in SUPPORTED_UI_LANGS else DEFAULT_UI_LANG


def load_lang_pack(code: str | None) -> dict[str, Any]:
    norm = normalize_ui_lang(code)
    for folder in _candidate_lang_dirs():
        fp = folder / f"{norm}.json"
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
    for folder in _candidate_lang_dirs():
        fp = folder / f"{DEFAULT_UI_LANG}.json"
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
    return {"meta": {"code": norm, "label": norm.upper(), "name": norm, "native": norm}, "ui": {}, "tips": {}, "ocr_langs": {}, "dialogs": {}}


def load_all_lang_packs() -> dict[str, dict[str, Any]]:
    return {code: load_lang_pack(code) for code in SUPPORTED_UI_LANGS}


BOOK_READER_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect x="6" y="6" width="116" height="116" rx="26" fill="#091a2e" stroke="#38bdf8" stroke-width="5"/>
  <path d="M16 44 C30 50, 40 57, 49 64 C35 62, 24 57, 17 50 Z" fill="#ffffff"/>
  <path d="M22 57 C34 61, 42 65, 49 69 C38 69, 28 66, 23 62 Z" fill="#38bdf8"/>
  <path d="M112 44 C98 50, 88 57, 79 64 C93 62, 104 57, 111 50 Z" fill="#f5c754"/>
  <path d="M106 57 C94 61, 86 65, 79 69 C90 69, 100 66, 105 62 Z" fill="#e5a932"/>
  <rect x="46" y="34" width="36" height="46" rx="5" fill="#0d2239" stroke="#f5c754" stroke-width="3"/>
  <circle cx="72" cy="70" r="21" fill="#163b60" fill-opacity="0.82" stroke="#f5c754" stroke-width="5.5"/>
  <line x1="87" y1="85" x2="105" y2="103" stroke="#e5a932" stroke-width="9" stroke-linecap="round"/>
  <path d="M55 48 H73 M55 56 H71 M55 64 H68" stroke="#7dd3fc" stroke-width="2.6" stroke-linecap="round"/>
</svg>"""

HTML_UI_TEMPLATE = r"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AC AIOCR Book Reader v__APP_VERSION__</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; }
  html, body { width: 100%; height: 100%; overflow: hidden; background: #061221; }
  body {
    font-family: 'Segoe UI', 'Microsoft YaHei', system-ui, -apple-system, sans-serif;
    background: radial-gradient(circle at 18% 12%, #133252 0%, #091a2e 55%, #061221 100%);
    color: #ffffff;
    display: flex;
    flex-direction: column;
  }

  /* === TOPBAR === */
  .topbar {
    display: flex; justify-content: space-between; align-items: center;
    background: rgba(5, 15, 28, 0.88); border-bottom: 1px solid rgba(56, 189, 248, 0.28);
    padding: 6px 18px; font-size: 13px; flex-shrink: 0;
  }
  .menu-left { display: flex; gap: 10px; align-items: center; }
  .menu-item { position: relative; cursor: pointer; color: #cde4f7; padding: 4px 9px; border-radius: 6px; transition: all 0.15s; }
  .menu-item:hover { background: rgba(56, 189, 248, 0.16); color: #fff; }
  .dropdown {
    display: none; position: absolute; top: 100%; left: 0; min-width: 235px;
    background: #0d2239; border: 1px solid #38bdf8; border-radius: 10px;
    box-shadow: 0 10px 28px rgba(0,0,0,0.65); padding: 6px 0; z-index: 200;
  }
  .menu-item:hover .dropdown { display: block; }
  .dropdown div { padding: 8px 14px; color: #e2f1ff; cursor: pointer; white-space: nowrap; font-size: 12.5px; }
  .dropdown div:hover { background: #16426b; color: #fff; }
  .dropdown div.active-lang { color: #f5c754; font-weight: 800; background: rgba(245, 199, 84, 0.12); }
  .dropdown hr { border: none; border-top: 1px solid rgba(56, 189, 248, 0.2); margin: 4px 0; }
  .topbar-right { display: flex; align-items: center; gap: 9px; color: #8ec5e8; font-weight: 600; font-size: 12.5px; }
  .politico-pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px; border-radius: 999px;
    background: rgba(6, 22, 40, 0.9); border: 1px solid rgba(56, 189, 248, 0.4);
    font-size: 11.5px; cursor: pointer; color: #dbeafe; transition: all 0.15s;
  }
  .politico-pill:hover { border-color: #f5c754; color: #fff; }

  .lang-bar {
    display: inline-flex; align-items: center; gap: 3px; padding: 2px 4px; border-radius: 999px;
    background: rgba(6, 20, 36, 0.92); border: 1px solid rgba(56, 189, 248, 0.42);
  }
  .lang-pill {
    padding: 2px 7px; border-radius: 999px; border: 1px solid transparent;
    background: transparent; color: #9bc0e0; font-size: 11px; font-weight: 800;
    cursor: pointer; letter-spacing: 0.4px; transition: all 0.15s ease;
    font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
  }
  .lang-pill:hover { color: #ffffff; border-color: rgba(56, 189, 248, 0.55); }
  .lang-pill.active {
    background: linear-gradient(180deg, #1b5080, #123659);
    border-color: #f5c754; color: #fef08a;
    box-shadow: 0 0 8px rgba(245, 199, 84, 0.35);
  }

  /* === CONTAINER & HEADER === */
  .container { flex: 1; display: flex; flex-direction: column; padding: 10px 22px 9px 22px; gap: 9px; min-height: 0; }
  .header { display: flex; justify-content: space-between; align-items: center; flex-shrink: 0; }
  .header-title { font-size: 23px; font-weight: 800; letter-spacing: 0.7px; text-shadow: 0 0 14px rgba(56, 189, 248, 0.28); }
  .header-sub { font-size: 12.5px; color: #9bc0e0; margin-top: 2px; }
  .brand-emblem {
    display: flex; align-items: center; gap: 9px; padding: 4px 10px; border-radius: 12px;
    background: rgba(8, 25, 45, 0.75); border: 1px solid rgba(56, 189, 248, 0.3);
  }
  .brand-emblem svg { width: 42px; height: 42px; filter: drop-shadow(0 0 6px rgba(56, 189, 248, 0.45)); }
  .brand-emblem-txt { font-size: 10.5px; font-weight: 800; color: #cde8ff; line-height: 1.2; letter-spacing: 0.5px; text-align: right; }
  .brand-emblem-txt b { color: #f5c754; display: block; font-size: 11.5px; }

  /* === WORKSPACE 2-COLUMN === */
  .workspace { display: grid; grid-template-columns: 31% 1fr; gap: 14px; align-items: stretch; flex-shrink: 0; }
  .drop-col { display: flex; flex-direction: column; gap: 7px; min-width: 0; }
  .drop-zone {
    min-height: 158px; border: 2.5px dashed #38bdf8; border-radius: 16px;
    background: linear-gradient(145deg, rgba(16, 44, 74, 0.86), rgba(9, 28, 49, 0.92));
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    text-align: center; padding: 14px; cursor: pointer; transition: all 0.2s ease;
  }
  .drop-zone:hover, .drop-zone.dragover {
    border-color: #f5c754;
    background: linear-gradient(145deg, rgba(22, 58, 96, 0.95), rgba(12, 36, 62, 0.98));
    box-shadow: 0 0 18px rgba(245, 199, 84, 0.28);
  }
  .pdf-wings-svg { width: 108px; height: 60px; margin-bottom: 6px; }
  .drop-text { font-size: 13.5px; font-weight: 600; color: #ffffff; line-height: 1.38; white-space: pre-line; }
  .drop-sub { font-size: 11px; color: #8ec5e8; margin-top: 4px; }

  .queue-toolbar { display: flex; gap: 6px; align-items: center; }
  .btn-mini {
    padding: 4px 9px; border-radius: 7px; border: 1px solid rgba(56, 189, 248, 0.45);
    background: rgba(16, 52, 86, 0.78); color: #e2f1ff; font-size: 11.5px; font-weight: 700; cursor: pointer;
    transition: all 0.15s; white-space: nowrap;
  }
  .btn-mini:hover { border-color: #f5c754; color: #fff; background: rgba(24, 72, 118, 0.92); }
  .btn-mini:disabled { opacity: 0.45; cursor: not-allowed; }
  .file-count-lbl { margin-left: auto; font-size: 12px; font-weight: 700; color: #38bdf8; font-family: 'Consolas', monospace; }
  .file-count-lbl.has-files { color: #4ade80; }

  .queue-list {
    display: flex; flex-direction: column; gap: 4px; height: 104px; overflow-y: auto;
    padding: 5px; border-radius: 10px; background: rgba(6, 18, 32, 0.85);
    border: 1px solid rgba(56, 189, 248, 0.25);
  }
  .queue-list::-webkit-scrollbar { width: 5px; }
  .queue-list::-webkit-scrollbar-thumb { background: rgba(56, 189, 248, 0.45); border-radius: 4px; }
  .queue-empty { margin: auto; font-size: 11.5px; color: #6e94b5; text-align: center; }
  .queue-row {
    display: grid; grid-template-columns: 20px 1fr auto 22px; align-items: center; gap: 6px;
    padding: 4px 7px; border-radius: 7px; background: rgba(11, 30, 52, 0.88);
    border: 1px solid rgba(56, 189, 248, 0.22); font-size: 12px; cursor: pointer;
  }
  .queue-row:hover { border-color: #38bdf8; }
  .queue-row.q-running { border-color: #f5c754; background: rgba(245, 199, 84, 0.12); }
  .queue-row.q-done { border-color: rgba(74, 222, 128, 0.45); }
  .queue-row.q-err { border-color: rgba(248, 113, 113, 0.55); }
  .queue-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; color: #e6f2ff; }
  .queue-badge-sm {
    font-size: 10.5px; font-family: 'Consolas', monospace; padding: 1px 6px; border-radius: 5px;
    background: rgba(6, 19, 34, 0.9); color: #9bc8e8; border: 1px solid rgba(56, 189, 248, 0.25);
  }
  .btn-rm { background: transparent; border: none; color: #f87171; font-weight: 800; cursor: pointer; font-size: 12px; }
  .btn-rm:hover { color: #ef4444; }

  .picker-strip {
    display: flex; align-items: center; gap: 6px; padding: 4px 8px; border-radius: 9px;
    background: rgba(6, 19, 34, 0.86); border: 1px solid rgba(56, 189, 248, 0.3);
    font-size: 11.5px; color: #9bc0e0; min-height: 31px;
  }
  .picker-strip.active-gold { border-color: #f5c754; background: rgba(245, 199, 84, 0.10); color: #fef08a; }
  .picker-lbl { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; }

  /* === TABS COLUMN === */
  .tabs-col { display: flex; flex-direction: column; min-width: 0; }
  .tab-bar { display: flex; gap: 5px; padding-left: 2px; }
  .tab-btn {
    padding: 7px 14px; border-radius: 12px 12px 0 0; background: rgba(14, 35, 58, 0.82);
    border: 1px solid rgba(56, 189, 248, 0.3); border-bottom: none; color: #9bc0e0;
    font-weight: 700; font-size: 12.5px; cursor: pointer; transition: all 0.15s;
  }
  .tab-btn:hover { color: #fff; }
  .tab-btn.active { background: linear-gradient(180deg, #1b5080, #123659); color: #ffffff; border-color: #38bdf8; }
  .tab-badge {
    display: inline-block; margin-left: 5px; padding: 0 6px; border-radius: 999px;
    font-size: 10.5px; font-family: 'Consolas', monospace; background: rgba(245, 199, 84, 0.22);
    color: #fcd34d; border: 1px solid rgba(245, 199, 84, 0.6);
  }
  .tab-panel {
    flex: 1; height: 342px; background: rgba(12, 32, 54, 0.93); border: 1.5px solid #38bdf8;
    border-radius: 0 14px 14px 14px; padding: 10px 14px; display: none; flex-direction: column; gap: 8px;
    overflow-y: auto;
  }
  .tab-panel.active { display: flex; }
  .tab-panel::-webkit-scrollbar { width: 6px; }
  .tab-panel::-webkit-scrollbar-thumb { background: rgba(56, 189, 248, 0.45); border-radius: 4px; }

  /* === HUD CONTROLS === */
  .hud-top-row { display: grid; grid-template-columns: 1.05fr 1.35fr; gap: 12px; align-items: center; }
  .hud-field { display: flex; align-items: center; gap: 8px; min-width: 0; }
  .hud-field label { font-size: 12px; font-weight: 700; color: #cde8ff; white-space: nowrap; }
  .hud-field select, .hud-input {
    flex: 1; min-width: 0; background: rgba(6, 19, 34, 0.92); border: 1px solid rgba(56, 189, 248, 0.45);
    border-radius: 8px; color: #ffffff; padding: 5px 9px; font-size: 12.5px; outline: none;
  }
  .hud-input { user-select: text !important; font-family: 'Consolas', 'Segoe UI', monospace; }
  .hud-field select:focus, .hud-input:focus { border-color: #38bdf8; box-shadow: 0 0 8px rgba(56, 189, 248, 0.35); }

  .hud-slider-wrap { display: flex; align-items: center; gap: 8px; flex: 1; min-width: 0; }
  .hud-range-track {
    position: relative; flex: 1; display: flex; align-items: center; height: 24px;
    padding: 0 6px; border-radius: 7px;
    background:
      repeating-linear-gradient(90deg, rgba(56, 189, 248, 0.32) 0 1px, transparent 1px 12px),
      linear-gradient(180deg, rgba(6, 20, 36, 0.92), rgba(10, 30, 52, 0.85));
    border: 1px solid rgba(56, 189, 248, 0.4);
    box-shadow: inset 0 0 10px rgba(14, 165, 233, 0.16);
  }
  .hud-range-track input[type="range"] { -webkit-appearance: none; appearance: none; width: 100%; background: transparent; cursor: pointer; }
  .hud-range-track input[type="range"]::-webkit-slider-runnable-track {
    height: 4px; border-radius: 999px; background: linear-gradient(90deg, #0ea5e9, #38bdf8, #34d399);
    box-shadow: 0 0 8px rgba(56, 189, 248, 0.6);
  }
  .hud-range-track input[type="range"]::-webkit-slider-thumb {
    -webkit-appearance: none; appearance: none; width: 15px; height: 15px; border-radius: 50%;
    margin-top: -5.5px; background: #e0f7ff; border: 2px solid #38bdf8;
    box-shadow: 0 0 10px #38bdf8, 0 0 18px rgba(56, 189, 248, 0.7);
  }
  .hud-badge-val {
    min-width: 68px; text-align: center; padding: 3px 8px; border-radius: 7px;
    background: rgba(6, 19, 34, 0.92); border: 1px solid rgba(56, 189, 248, 0.5);
    color: #f5c754; font-size: 12px; font-weight: 700; font-family: 'Consolas', monospace;
  }

  .hud-section-lbl { font-size: 10.5px; font-weight: 800; color: #7dd3fc; text-transform: uppercase; letter-spacing: 0.6px; }
  .hud-pills-row { display: flex; flex-wrap: wrap; gap: 6px; }
  .hud-pills-row > .hud-pill { flex: 1 1 auto; }
  .hud-pill {
    display: inline-flex; align-items: center; justify-content: center; gap: 5px;
    padding: 5px 9px; border-radius: 999px; cursor: pointer;
    background: rgba(6, 19, 34, 0.76); border: 1px solid rgba(100, 140, 175, 0.35);
    color: #88a8c4; font-size: 11.5px; font-weight: 700; white-space: nowrap;
    transition: all 0.16s ease;
  }
  .hud-pill input[type="checkbox"] { display: none; }
  .hud-pill .pill-dot { width: 8px; height: 8px; border-radius: 50%; background: #475569; transition: all 0.16s; flex-shrink: 0; }
  .hud-pill:hover { border-color: rgba(56, 189, 248, 0.75); color: #e2f3ff; }
  .hud-pill.active {
    background: linear-gradient(180deg, rgba(16, 62, 98, 0.94), rgba(9, 36, 62, 0.96));
    border-color: #38bdf8; color: #ffffff;
    box-shadow: 0 0 12px rgba(56, 189, 248, 0.34), inset 0 0 8px rgba(56, 189, 248, 0.18);
  }
  .hud-pill.active .pill-dot { background: #38bdf8; box-shadow: 0 0 8px #38bdf8; }
  .hud-pill.pill-gold.active {
    border-color: #f5c754; color: #fef08a;
    box-shadow: 0 0 12px rgba(245, 199, 84, 0.32);
  }
  .hud-pill.pill-gold.active .pill-dot { background: #f5c754; box-shadow: 0 0 8px #f5c754; }
  .hud-pill.pill-green.active {
    border-color: #34d399; color: #d1fae5;
    box-shadow: 0 0 12px rgba(52, 211, 153, 0.32);
  }
  .hud-pill.pill-green.active .pill-dot { background: #34d399; box-shadow: 0 0 8px #34d399; }

  /* === MODE SWITCH + LEDS === */
  .mode-switch { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; }
  .mode-btn {
    padding: 6px 8px; border-radius: 9px; border: 1px solid rgba(56, 189, 248, 0.32);
    background: rgba(6, 19, 34, 0.86); color: #9bc0e0; font-size: 12px; font-weight: 700;
    cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 6px;
    transition: all 0.15s;
  }
  .mode-btn:hover { border-color: #38bdf8; color: #fff; }
  .mode-btn.active {
    background: linear-gradient(180deg, #1b5080, #123659); border-color: #38bdf8; color: #ffffff;
    box-shadow: 0 0 11px rgba(56, 189, 248, 0.38);
  }
  .led {
    display: inline-block; width: 9px; height: 9px; border-radius: 50%;
    background: #64748b; box-shadow: 0 0 4px rgba(100,116,139,0.6); flex-shrink: 0;
  }
  .led.ok { background: #22c55e; box-shadow: 0 0 8px #22c55e; }
  .led.gold { background: #f5c754; box-shadow: 0 0 8px #f5c754; }
  .led.cyan { background: #38bdf8; box-shadow: 0 0 8px #38bdf8; }
  .led.err { background: #ef4444; box-shadow: 0 0 8px #ef4444; }

  /* === 4 HEXAGON HUD CARDS === */
  .hex-grid {
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px;
    padding: 2px 1px 0 1px; align-items: stretch; margin-top: auto;
  }
  .hex-card-wrap {
    filter: drop-shadow(0 0 6px rgba(56, 189, 248, 0.36));
    transition: transform 0.16s ease, filter 0.16s ease;
  }
  .hex-card-wrap:hover { transform: translateY(-2px); filter: drop-shadow(0 0 11px rgba(56, 189, 248, 0.72)); }
  .hex-card-wrap.st-ok { filter: drop-shadow(0 0 7px rgba(52, 211, 153, 0.52)); }
  .hex-card-wrap.st-gold { filter: drop-shadow(0 0 7px rgba(245, 199, 84, 0.58)); }
  .hex-card-border {
    padding: 1.8px; height: 100%;
    clip-path: polygon(12% 0%, 88% 0%, 100% 50%, 88% 100%, 12% 100%, 0% 50%);
    background: linear-gradient(135deg, #38bdf8, #0ea5e9 55%, #34d399);
  }
  .hex-card-wrap.st-gold .hex-card-border { background: linear-gradient(135deg, #f5c754, #38bdf8); }
  .hex-card-inner {
    clip-path: polygon(12% 0%, 88% 0%, 100% 50%, 88% 100%, 12% 100%, 0% 50%);
    background: radial-gradient(circle at 50% 25%, rgba(20, 58, 92, 0.96), rgba(7, 22, 39, 0.98));
    padding: 9px 14px 8px 14px; min-height: 98px;
    display: flex; flex-direction: column; align-items: center; justify-content: space-between;
    text-align: center; cursor: pointer; gap: 2px;
  }
  .hex-title { font-size: 12px; font-weight: 800; color: #ffffff; line-height: 1.15; }
  .hex-badge {
    padding: 1px 6px; border-radius: 4px; font-size: 9.5px; font-weight: 800;
    font-family: 'Consolas', monospace; background: rgba(56, 189, 248, 0.18);
    border: 1px solid rgba(56, 189, 248, 0.55); color: #e0f2fe;
  }
  .hex-role { font-size: 10.5px; color: #9bc8e8; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
  .hex-model { font-size: 10.5px; font-family: 'Consolas', monospace; color: #f5c754; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }

  /* === ACTION PILL BUTTONS & PROGRESS === */
  .actions { display: grid; grid-template-columns: 1.3fr 0.85fr 0.95fr; gap: 14px; flex-shrink: 0; }
  .pill-btn {
    border-radius: 999px; padding: 9px 18px; font-size: 13.5px; font-weight: 800;
    color: #ffffff; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 8px;
    transition: all 0.15s; letter-spacing: 0.3px;
  }
  .btn-start { background: linear-gradient(180deg, #1680c2 0%, #0c588c 100%); border: 2px solid #5ee2ff; box-shadow: 0 0 14px rgba(56, 189, 248, 0.28); }
  .btn-start:hover:not(:disabled) { filter: brightness(1.1); box-shadow: 0 0 18px rgba(94, 226, 255, 0.5); }
  .btn-start:disabled { opacity: 0.5; cursor: not-allowed; }
  .btn-stop { background: linear-gradient(180deg, #e84525 0%, #b82911 100%); border: 2px solid #ff8c69; }
  .btn-stop:disabled { background: #3b262b; border-color: #633d44; color: #9c7a80; cursor: not-allowed; }
  .btn-folder { background: linear-gradient(180deg, #25b34f 0%, #178236 100%); border: 2px solid #6bf091; }
  .btn-folder:hover:not(:disabled) { filter: brightness(1.08); }
  .btn-folder:disabled { opacity: 0.48; cursor: not-allowed; }

  .progress-wrap { display: flex; align-items: center; gap: 12px; flex-shrink: 0; }
  .progress-track { flex: 1; height: 13px; background: rgba(5, 15, 28, 0.92); border: 1px solid rgba(56, 189, 248, 0.5); border-radius: 999px; overflow: hidden; }
  .progress-fill {
    height: 100%; width: 0%;
    background:
      repeating-linear-gradient(90deg, rgba(6, 18, 33, 0.45) 0 2px, transparent 2px 10px),
      linear-gradient(90deg, #0ea5e9, #38bdf8, #34d399);
    box-shadow: 0 0 10px rgba(56, 189, 248, 0.55);
    transition: width 0.28s ease;
  }
  .progress-label { min-width: 170px; max-width: 360px; text-align: right; font-size: 12px; font-weight: 700; color: #f5c754; font-family: 'Consolas', monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  /* === LOGS & GOLDEN TIPS === */
  .log-row { flex: 1; min-height: 130px; display: flex; gap: 10px; overflow: hidden; }
  .log-row.collapsed { flex: 0 0 36px; min-height: 36px; }
  .log-row.collapsed .log-content, .log-row.collapsed .notes-content { display: none; }
  .log-box { flex: 1; min-width: 0; background: rgba(5, 15, 28, 0.92); border: 1.5px solid rgba(56, 189, 248, 0.55); border-radius: 14px; display: flex; flex-direction: column; overflow: hidden; }
  .log-header { display: flex; justify-content: space-between; align-items: center; padding: 6px 12px; background: rgba(13, 34, 57, 0.82); border-bottom: 1px solid rgba(56, 189, 248, 0.25); }
  .log-title { font-size: 13px; font-weight: 700; color: #e2f1ff; display: flex; align-items: center; gap: 8px; cursor: pointer; }
  .log-content { flex: 1; padding: 8px 12px; overflow-y: auto; font-family: 'Consolas', monospace; font-size: 12px; line-height: 1.45; display: flex; flex-direction: column; gap: 2px; user-select: text !important; cursor: text; }
  .log-content * { user-select: text !important; }
  .log-content::-webkit-scrollbar { width: 6px; }
  .log-content::-webkit-scrollbar-thumb { background: rgba(56, 189, 248, 0.45); border-radius: 4px; }
  .log-line { display: flex; gap: 8px; }
  .log-time { color: rgba(142, 197, 232, 0.65); flex-shrink: 0; }
  .log-msg { white-space: pre-wrap; word-break: break-word; color: #dbeafe; }
  .log-ok .log-msg { color: #4ade80; }
  .log-warn .log-msg { color: #f5c754; }
  .log-err .log-msg { color: #ff6b6b; }
  .log-info .log-msg { color: #38bdf8; }

  .notes-box { width: 270px; background: rgba(12, 32, 54, 0.92); border: 1.5px solid rgba(245, 199, 84, 0.55); border-radius: 14px; display: flex; flex-direction: column; overflow: hidden; transition: width 0.2s ease; flex-shrink: 0; }
  .notes-box.side-collapsed { width: 42px; }
  .notes-box.side-collapsed .notes-title, .notes-box.side-collapsed .notes-content { display: none; }
  .notes-header { display: flex; justify-content: space-between; align-items: center; padding: 6px 10px; background: rgba(20, 44, 72, 0.9); border-bottom: 1px solid rgba(245, 199, 84, 0.25); cursor: pointer; }
  .notes-title { font-size: 12px; font-weight: 700; color: #f5c754; white-space: nowrap; }
  .notes-content { flex: 1; padding: 9px 11px; overflow-y: auto; font-size: 11.5px; line-height: 1.45; color: #dbeafe; white-space: pre-line; user-select: text !important; }
  .notes-content b { color: #f5c754; }

  .footer { display: flex; justify-content: space-between; align-items: center; font-size: 11.5px; color: #7ea3c4; flex-shrink: 0; }

  /* === REVIEW STUDIO (TAB 2) === */
  .review-grid { display: grid; grid-template-columns: 205px 190px 1fr; gap: 8px; flex: 1; min-height: 0; }
  .orig-preview-box { background: #040c16; border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 9px; display: flex; flex-direction: column; overflow: hidden; }
  .orig-preview-head { padding: 4px 8px; font-size: 10.5px; font-weight: 700; color: #7dd3fc; background: rgba(12, 32, 54, 0.9); border-bottom: 1px solid rgba(56, 189, 248, 0.2); }
  .orig-preview-img { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; overflow: hidden; padding: 4px; }
  .orig-preview-img img { max-width: 100%; max-height: 100%; object-fit: contain; }
  .word-list-box { background: #061322; border: 1px solid #265078; border-radius: 9px; overflow-y: auto; padding: 4px; display: flex; flex-direction: column; gap: 3px; }
  .word-item { padding: 5px 8px; border-radius: 6px; font-size: 12px; cursor: pointer; display: flex; justify-content: space-between; align-items: center; background: rgba(14, 36, 60, 0.7); border: 1px solid transparent; }
  .word-item:hover { border-color: #38bdf8; }
  .word-item.active { border-color: #f5c754; background: rgba(245, 199, 84, 0.16); color: #fef08a; font-weight: 700; }
  .word-item.fixed { border-color: rgba(74, 222, 128, 0.45); color: #86efac; }
  .crop-stage { background: #061322; border: 1px solid rgba(56, 189, 248, 0.4); border-radius: 10px; padding: 8px 10px; display: flex; flex-direction: column; gap: 6px; justify-content: space-between; min-width: 0; }
  .crop-img-wrap { flex: 1; min-height: 92px; display: flex; align-items: center; justify-content: center; background: #040c16; border-radius: 8px; overflow: hidden; border: 1px dashed rgba(245, 199, 84, 0.35); }
  .crop-img-wrap img { max-width: 100%; max-height: 135px; object-fit: contain; }
  .variants-strip { display: flex; gap: 5px; align-items: center; flex-wrap: wrap; font-size: 11px; color: #9bc0e0; min-height: 22px; }
  .var-chip { padding: 2px 8px; border-radius: 999px; background: rgba(56, 189, 248, 0.15); border: 1px solid rgba(56, 189, 248, 0.5); color: #e0f2fe; font-family: 'Consolas', monospace; font-size: 11px; cursor: pointer; }
  .var-chip:hover { border-color: #f5c754; color: #fef08a; }
  .vlm-hint-box { padding: 5px 8px; border-radius: 7px; background: rgba(168, 85, 247, 0.14); border: 1px solid rgba(192, 132, 252, 0.5); color: #e9d5ff; font-size: 11.5px; display: none; }

  #hud-tooltip {
    position: fixed; z-index: 9999; pointer-events: none; max-width: 370px; padding: 7px 11px; border-radius: 9px;
    background: rgba(6, 20, 37, 0.96); border: 1px solid rgba(56, 189, 248, 0.88);
    box-shadow: 0 10px 26px rgba(0,0,0,0.82), 0 0 14px rgba(56, 189, 248, 0.32);
    color: #e2f3ff; font-size: 11.5px; line-height: 1.42; white-space: pre-line;
    opacity: 0; transition: opacity 0.12s ease;
  }
  #hud-tooltip.visible { opacity: 1; }

  /* === POLITICO & PLAN CARDS (TAB 3 & 4) === */
  .kpi-row-4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
  .kpi-box { background: rgba(6, 19, 34, 0.88); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 10px; padding: 8px 10px; text-align: center; }
  .kpi-val { font-size: 19px; font-weight: 800; color: #f5c754; font-family: 'Consolas', monospace; }
  .kpi-lbl { font-size: 11px; color: #9bc0e0; margin-top: 2px; }
  .plan-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .plan-card { background: rgba(6, 19, 34, 0.86); border: 1px solid rgba(56, 189, 248, 0.32); border-radius: 9px; padding: 8px 10px; font-size: 11.5px; line-height: 1.42; color: #dbeafe; }
  .plan-card b { color: #4ade80; display: block; margin-bottom: 3px; font-size: 12px; }

  /* === MODAL === */
  .modal-overlay { display: none; position: fixed; inset: 0; background: rgba(3, 10, 18, 0.8); backdrop-filter: blur(4px); align-items: center; justify-content: center; z-index: 500; }
  .modal-overlay.open { display: flex; }
  .modal-card { width: 640px; max-width: 92vw; max-height: 82vh; background: #0d2239; border: 1.5px solid #38bdf8; border-radius: 16px; display: flex; flex-direction: column; overflow: hidden; box-shadow: 0 16px 40px rgba(0,0,0,0.75); }
  .modal-head { padding: 12px 18px; background: #081728; border-bottom: 1px solid rgba(56,189,248,0.28); font-size: 15px; font-weight: 800; color: #f5c754; display: flex; justify-content: space-between; align-items: center; }
  .modal-body { padding: 16px 18px; overflow-y: auto; font-size: 13px; line-height: 1.55; color: #e2f1ff; white-space: pre-wrap; user-select: text !important; }
  .modal-foot { padding: 10px 18px; background: #081728; display: flex; justify-content: flex-end; gap: 8px; }
</style>
</head>
<body>

<div class="topbar">
  <div class="menu-left">
    <div class="menu-item" data-i18n-tip="tip_menu_file">
      <span id="m-file" data-i18n="menu_file">Plik</span>
      <div class="dropdown">
        <div onclick="pickFiles()" data-i18n="menu_add_files" data-i18n-tip="tip_add_files">📄 Dodaj pliki PDF / zdjęcia...</div>
        <div onclick="pickFolder()" data-i18n="menu_add_folder" data-i18n-tip="tip_add_dir">📁 Dodaj cały folder skanów...</div>
        <div onclick="clearQueue()" data-i18n="menu_clear_queue" data-i18n-tip="tip_clear_queue">🗑 Wyczyść kolejkę</div>
        <hr>
        <div onclick="openOutputFolder()" data-i18n="menu_open_out" data-i18n-tip="tip_btn_open_out">📂 Otwórz folder z wynikami</div>
        <hr>
        <div onclick="exitApp()" data-i18n="menu_exit" data-i18n-tip="tip_menu_exit">❌ Zakończ program</div>
      </div>
    </div>
    <div class="menu-item" onclick="switchTab('engine')" data-i18n-tip="tip_menu_settings"><span data-i18n="menu_settings">Ustawienia ⚙️</span></div>
    <div class="menu-item" onclick="switchTab('politico')" data-i18n-tip="tip_menu_politico"><span data-i18n="menu_politico">Politico 🏛️</span></div>
    <div class="menu-item" data-i18n-tip="tip_menu_info">
      <span data-i18n="menu_info">Informacje</span>
      <div class="dropdown">
        <div onclick="openInfoModal('guide')" data-i18n="menu_guide" data-i18n-tip="tip_menu_guide">📘 Instrukcja i tryby pracy</div>
        <div onclick="switchTab('plan')" data-i18n="menu_plan" data-i18n-tip="tip_tab_plan">🗺️ Plan rozbudowy v2.2</div>
        <div onclick="openInfoModal('license')" data-i18n="menu_license" data-i18n-tip="tip_menu_license">📜 Licencja i kod źródłowy (AGPL-3.0)</div>
      </div>
    </div>
    <div class="menu-item" data-i18n-tip="tip_lang_switch">
      <span data-i18n="menu_lang">🌐 Język</span>
      <div class="dropdown">
        <div id="menu-lang-en" onclick="setUiLanguage('en')" data-i18n-tip="tip_lang_en">🇬🇧 English (EN)</div>
        <div id="menu-lang-pl" onclick="setUiLanguage('pl')" data-i18n-tip="tip_lang_pl">🇵🇱 Polski (PL)</div>
        <div id="menu-lang-ru" onclick="setUiLanguage('ru')" data-i18n-tip="tip_lang_ru">🇷🇺 Русский (RU)</div>
        <div id="menu-lang-zh" onclick="setUiLanguage('zh')" data-i18n-tip="tip_lang_zh">🇨🇳 简体中文 (ZH)</div>
      </div>
    </div>
  </div>
  <div class="topbar-right">
    <div class="lang-bar" data-i18n-tip="tip_lang_switch">
      <button type="button" class="lang-pill" id="btn-ui-lang-en" onclick="setUiLanguage('en')" data-i18n-tip="tip_lang_en">EN</button>
      <button type="button" class="lang-pill active" id="btn-ui-lang-pl" onclick="setUiLanguage('pl')" data-i18n-tip="tip_lang_pl">PL</button>
      <button type="button" class="lang-pill" id="btn-ui-lang-ru" onclick="setUiLanguage('ru')" data-i18n-tip="tip_lang_ru">RU</button>
      <button type="button" class="lang-pill" id="btn-ui-lang-zh" onclick="setUiLanguage('zh')" data-i18n-tip="tip_lang_zh">ZH</button>
    </div>
    <span class="politico-pill" onclick="launchTranslatorApp()" data-i18n-tip="tip_top_translator">
      <span class="led" id="top-translator-led"></span>
      <span id="top-translator-txt" data-i18n="top_translator_checking">Tłumacz AC PRO: sprawdzam...</span>
    </span>
    <span class="politico-pill" onclick="switchTab('politico')" data-i18n-tip="tip_top_politico">
      <span class="led" id="top-politico-led"></span>
      <span id="top-politico-txt" data-i18n="top_politico_checking">Politico: sprawdzam...</span>
    </span>
    <span>AC AIOCR Book Reader v__APP_VERSION__</span>
  </div>
</div>

<div class="container">
  <div class="header">
    <div>
      <div class="header-title" data-i18n="header_title">AC AIOCR BOOK READER</div>
      <div class="header-sub" data-i18n="header_sub">Czytnik Skanów PDF i Książek → Edytowalny Word (.docx) + EPUB 3 + PDF + HTML + MD + TXT · Pod Edycję i Tłumaczenie</div>
    </div>
    <div class="brand-emblem" data-i18n-tip="tip_brand_emblem">
      __ICON_SVG__
      <div class="brand-emblem-txt"><b>AQUARIUS CODEX</b>AIOCR BOOK READER</div>
    </div>
  </div>

  <div class="workspace">
    <!-- LEWA KOLUMNA: DROP ZONE + KOLEJKA + FOLDER + OKLADKA -->
    <div class="drop-col">
      <div class="drop-zone" id="drop-zone" onclick="pickFiles()" data-i18n-tip="tip_drop_zone">
        <svg class="pdf-wings-svg" viewBox="0 0 160 90" fill="none">
          <path d="M10 18 C30 28, 44 38, 56 48 C38 45, 24 38, 12 28 Z" fill="#ffffff"/>
          <path d="M18 36 C34 42, 46 48, 56 54 C42 54, 28 50, 20 44 Z" fill="#9bc0e0"/>
          <path d="M28 52 C40 55, 48 58, 56 60 C44 62, 34 60, 28 56 Z" fill="#38bdf8"/>
          <path d="M150 18 C130 28, 116 38, 104 48 C122 45, 136 38, 148 28 Z" fill="#f5c754"/>
          <path d="M142 36 C126 42, 114 48, 104 54 C118 54, 132 50, 140 44 Z" fill="#e5a932"/>
          <path d="M132 52 C120 55, 112 58, 104 60 C116 62, 126 60, 132 56 Z" fill="#c98916"/>
          <rect x="58" y="18" width="44" height="54" rx="5" fill="#0d2239" stroke="#f5c754" stroke-width="2.5"/>
          <rect x="52" y="37" width="56" height="20" rx="4" fill="#f5c754"/>
          <text x="80" y="50" text-anchor="middle" fill="#081728" font-size="8.8" font-weight="900" font-family="Segoe UI" data-i18n="svg_scan_badge">SKAN / PDF</text>
        </svg>
        <div class="drop-text" data-i18n="drop_text">Przeciągnij i upuść skany PDF, zdjęcia lub Office tutaj&#10;(albo kliknij, aby wybrać)</div>
        <div class="drop-sub" data-i18n="drop_sub">PDF · PNG · JPG · TIFF · DOC · DOCX · RTF · XLS · XLSX</div>
      </div>

      <div class="queue-toolbar">
        <button class="btn-mini" id="btn-add-files" onclick="pickFiles()" data-i18n="btn_add_files" data-i18n-tip="tip_add_files">➕ Pliki</button>
        <button class="btn-mini" id="btn-add-dir" onclick="pickFolder()" data-i18n="btn_add_dir" data-i18n-tip="tip_add_dir">📁 Folder</button>
        <button class="btn-mini" id="btn-clear-q" onclick="clearQueue()" data-i18n="btn_clear_q" data-i18n-tip="tip_clear_queue">🗑 Wyczyść</button>
        <span class="file-count-lbl" id="file-count-lbl" data-i18n-tip="tip_file_count">0 plików</span>
      </div>

      <div class="queue-list" id="queue-list" data-i18n-tip="tip_queue_list">
        <div class="queue-empty" data-i18n="queue_empty">Brak plików w kolejce — dodaj skany PDF lub zdjęcia.</div>
      </div>

      <div class="picker-strip" id="out-dir-strip" data-i18n-tip="tip_out_dir">
        <span>📂</span>
        <span class="picker-lbl" id="out-dir-lbl">Wyniki: Obok oryginału</span>
        <button class="btn-mini" onclick="pickOutDir()" data-i18n="btn_change_outdir" data-i18n-tip="tip_change_outdir">Zmień</button>
        <button class="btn-rm" id="btn-reset-outdir" style="display:none;" onclick="resetOutDir()" data-i18n-tip="tip_reset_outdir">✕</button>
      </div>

      <div class="picker-strip" id="cover-strip" data-i18n-tip="tip_cover">
        <span>🖼️</span>
        <span class="picker-lbl" id="cover-lbl">Okładka EPUB: Auto (1. strona)</span>
        <button class="btn-mini" onclick="pickCover()" data-i18n="btn_pick_cover" data-i18n-tip="tip_pick_cover">Okładka</button>
        <button class="btn-rm" id="btn-reset-cover" style="display:none;" onclick="resetCover()" data-i18n-tip="tip_reset_cover">✕</button>
      </div>
    </div>

    <!-- PRAWA KOLUMNA: ZAKLADKI HUD -->
    <div class="tabs-col">
      <div class="tab-bar">
        <button class="tab-btn active" id="tab-btn-engine" onclick="switchTab('engine')" data-i18n="tab_engine" data-i18n-tip="tip_tab_engine">⚙️ Silnik i Formaty</button>
        <button class="tab-btn" id="tab-btn-review" onclick="switchTab('review')" data-i18n-tip="tip_tab_review"><span data-i18n="tab_review">🔍 Korekta słów</span> <span class="tab-badge" id="unsure-tab-badge">0</span></button>
        <button class="tab-btn" id="tab-btn-politico" onclick="switchTab('politico')" data-i18n="tab_politico" data-i18n-tip="tip_tab_politico">🏛️ Integracja Politico</button>
        <button class="tab-btn" id="tab-btn-plan" onclick="switchTab('plan')" data-i18n="tab_plan" data-i18n-tip="tip_tab_plan">📊 Plan i Jakość</button>
      </div>

      <!-- TAB 1: SILNIK I FORMATY -->
      <div class="tab-panel active" id="panel-engine">
        <div class="hud-top-row">
          <div class="hud-field" data-i18n-tip="tip_ocr_lang">
            <label for="ocr-lang" data-i18n="lbl_ocr_lang">🌐 Język skanu:</label>
            <select id="ocr-lang" onchange="refreshHexCards()" data-i18n-tip="tip_ocr_lang">
              <option value="pol">Polski (pol)</option>
              <option value="pol+eng">Polski + Angielski (pol+eng)</option>
              <option value="eng">Angielski (eng)</option>
            </select>
            <button type="button" class="btn-mini" onclick="openLangDownloadModal()" data-i18n="btn_dl_lang" data-i18n-tip="tip_dl_lang">➕ Język</button>
          </div>
          <div class="hud-field" data-i18n-tip="tip_workers">
            <label for="workers-range" data-i18n="lbl_workers">⚡ Wątki CPU:</label>
            <div class="hud-slider-wrap">
              <div class="hud-range-track">
                <input type="range" id="workers-range" min="1" max="8" value="__DEFAULT_WORKERS__" oninput="onWorkersChanged(this.value)" data-i18n-tip="tip_workers">
              </div>
              <span class="hud-badge-val" id="workers-val" data-i18n-tip="tip_workers">__DEFAULT_WORKERS__ wątki</span>
            </div>
          </div>
        </div>

        <div class="hud-section-lbl" data-i18n="sec_formats">📦 Formaty wyjściowe (do edycji i dalszego tłumaczenia na inne języki):</div>
        <div class="hud-pills-row">
          <label class="hud-pill pill-green active" id="pill-fmt-docx" data-i18n-tip="tip_fmt_docx">
            <input type="checkbox" id="fmt-docx" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="fmt_docx">📘 Word (.docx)</span>
          </label>
          <label class="hud-pill pill-gold active" id="pill-fmt-epub" data-i18n-tip="tip_fmt_epub">
            <input type="checkbox" id="fmt-epub" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="fmt_epub">📚 EPUB 3</span>
          </label>
          <label class="hud-pill active" id="pill-fmt-przeszukiwalny" data-i18n-tip="tip_fmt_przeszukiwalny">
            <input type="checkbox" id="fmt-przeszukiwalny" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="fmt_przeszukiwalny">🔍 PDF Przeszukiwalny</span>
          </label>
          <label class="hud-pill active" id="pill-fmt-czytelny" data-i18n-tip="tip_fmt_czytelny">
            <input type="checkbox" id="fmt-czytelny" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="fmt_czytelny">📄 PDF Czytelny</span>
          </label>
          <label class="hud-pill pill-green" id="pill-fmt-html" data-i18n-tip="tip_fmt_html">
            <input type="checkbox" id="fmt-html" onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="fmt_html">🌐 HTML (.html)</span>
          </label>
          <label class="hud-pill pill-green active" id="pill-fmt-md" data-i18n-tip="tip_fmt_md">
            <input type="checkbox" id="fmt-md" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="fmt_md">📝 Markdown (.md)</span>
          </label>
          <label class="hud-pill active" id="pill-fmt-txt" data-i18n-tip="tip_fmt_txt">
            <input type="checkbox" id="fmt-txt" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="fmt_txt">📃 Tekst (.txt)</span>
          </label>
          <label class="hud-pill pill-gold active" id="pill-fmt-xlsx" data-i18n-tip="tip_fmt_xlsx">
            <input type="checkbox" id="fmt-xlsx" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="fmt_xlsx">📊 Tabele (.xlsx)</span>
          </label>
        </div>

        <div class="hud-section-lbl" data-i18n="sec_quality">🛡️ Opcje jakości i bezpieczeństwa danych:</div>
        <div class="hud-pills-row">
          <label class="hud-pill pill-green" id="pill-opt-enhance" data-i18n-tip="tip_opt_enhance">
            <input type="checkbox" id="opt-enhance" onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="opt_enhance">✨ Ulepsz obraz (próbne)</span>
          </label>
          <label class="hud-pill pill-gold active" id="pill-opt-yellow" data-i18n-tip="tip_opt_yellow">
            <input type="checkbox" id="opt-yellow" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="opt_yellow">🟨 Oznacz niepewne słowa</span>
          </label>
          <label class="hud-pill active" id="pill-opt-sums" data-i18n-tip="tip_opt_sums">
            <input type="checkbox" id="opt-sums" checked onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="opt_sums">🧮 Kontrola sum tabel</span>
          </label>
          <label class="hud-pill pill-gold" id="pill-opt-sure-nums" data-i18n-tip="tip_opt_sure_nums">
            <input type="checkbox" id="opt-sure-nums" onchange="syncPills()">
            <span class="pill-dot"></span><span data-i18n="opt_sure_nums">🔒 Maskuj niepewne kwoty [?]</span>
          </label>
        </div>

        <div class="mode-switch">
          <button type="button" class="mode-btn active" id="mode-doc" onclick="setWorkMode('doc')" data-i18n-tip="tip_mode_doc">
            <span class="led cyan"></span><span data-i18n="mode_doc">📄 Dokument / Urząd</span>
          </button>
          <button type="button" class="mode-btn" id="mode-book" onclick="setWorkMode('book')" data-i18n-tip="tip_mode_book">
            <span class="led gold"></span><span data-i18n="mode_book">📚 Książka / Do tłumaczenia</span>
          </button>
          <button type="button" class="mode-btn" id="mode-politico" onclick="setWorkMode('politico')" data-i18n-tip="tip_mode_politico">
            <span class="led ok"></span><span data-i18n="mode_politico">🏛️ Tryb Politico ([?] kwoty)</span>
          </button>
        </div>

        <!-- 4 SZESCIOKATNE KARTY TELEMETRII HUD -->
        <div class="hex-grid">
          <div class="hex-card-wrap st-ok" onclick="openInfoModal('guide')" data-i18n-tip="tip_hex_ocr">
            <div class="hex-card-border"><div class="hex-card-inner">
              <div class="hex-title" data-i18n="hex1_title">1. Silnik OCR</div>
              <span class="hex-badge" data-i18n="hex1_badge">OFFLINE · 3x</span>
              <div class="hex-role" data-i18n="hex1_role">Tesseract + PyMuPDF</div>
              <div class="hex-model" id="hex-lang-lbl">pol · 200–400 DPI</div>
            </div></div>
          </div>
          <div class="hex-card-wrap st-ok" onclick="switchTab('review')" data-i18n-tip="tip_hex_qual">
            <div class="hex-card-border"><div class="hex-card-inner">
              <div class="hex-title" data-i18n="hex2_title">2. Pewność i Sumy</div>
              <span class="hex-badge" id="hex-qual-badge">GOTOWY</span>
              <div class="hex-role" data-i18n="hex2_role">Ochrona znaków i kwot</div>
              <div class="hex-model" id="hex-qual-lbl">Decimal · 0 błędów</div>
            </div></div>
          </div>
          <div class="hex-card-wrap st-gold" onclick="switchTab('engine')" data-i18n-tip="tip_hex_fmt">
            <div class="hex-card-border"><div class="hex-card-inner">
              <div class="hex-title" data-i18n="hex3_title">3. Generator Książek</div>
              <span class="hex-badge" id="hex-fmt-badge">7 FORMATÓW</span>
              <div class="hex-role" id="hex-mode-lbl">Tryb: Dokument</div>
              <div class="hex-model" id="hex-fmt-lbl">DOCX · EPUB 3 · PDF · MD</div>
            </div></div>
          </div>
          <div class="hex-card-wrap st-ok" id="hex-politico-card" onclick="switchTab('politico')" data-i18n-tip="tip_hex_pol">
            <div class="hex-card-border"><div class="hex-card-inner">
              <div class="hex-title" data-i18n="hex4_title">4. Most Politico</div>
              <span class="hex-badge" id="hex-pol-badge">SZUKAM...</span>
              <div class="hex-role" data-i18n="hex4_role">Aquarius Codex Politico</div>
              <div class="hex-model" id="hex-pol-lbl">sprawdzanie bazy...</div>
            </div></div>
          </div>
        </div>
      </div>

      <!-- TAB 2: KOREKTA SLOW -->
      <div class="tab-panel" id="panel-review">
        <div style="display:flex; gap:7px; align-items:center; flex-wrap:wrap;">
          <label style="font-size:12px; font-weight:700; color:#cde8ff;" data-i18n="rev_doc_lbl">Dokument:</label>
          <select id="review-doc-sel" class="hud-input" style="font-family:'Segoe UI',sans-serif;" onchange="loadReviewWords()" data-i18n-tip="tip_rev_doc"></select>
          <span class="hud-badge-val" id="review-left-lbl" data-i18n-tip="tip_rev_left">0 żółtych</span>
          <label class="hud-pill" id="pill-opt-vlm" style="padding:4px 9px;" data-i18n-tip="tip_rev_vlm">
            <input type="checkbox" id="opt-vlm-hint" onchange="toggleVlmSwitch(this.checked)">
            <span class="pill-dot"></span><span data-i18n="rev_vlm_pill">🤖 VLM</span>
          </label>
          <button class="btn-mini" style="border-color:#4ade80; color:#bbf7d0;" data-i18n="rev_btn_rebuild" data-i18n-tip="tip_rev_rebuild" onclick="rebuildReviewedDoc()">💾 Zapisz PDF / XLSX / EPUB / MD / TXT</button>
        </div>
        <div class="review-grid">
          <div class="orig-preview-box" data-i18n-tip="tip_rev_orig">
            <div class="orig-preview-head" id="orig-page-head">📄 Oryginał strony</div>
            <div class="orig-preview-img" id="orig-page-wrap">
              <span style="font-size:11px; color:#6e94b5; text-align:center;" data-i18n="rev_orig_placeholder">Podgląd oryginalnej strony</span>
            </div>
          </div>
          <div class="word-list-box" id="review-word-list" data-i18n-tip="tip_rev_list">
            <div class="queue-empty" data-i18n="rev_list_empty_init">Przeczytaj najpierw skan, aby sprawdzić żółte słowa.</div>
          </div>
          <div class="crop-stage">
            <div style="font-size:11px; color:#9bc0e0; display:flex; justify-content:space-between; gap:6px;">
              <span id="crop-meta-lbl" data-i18n="rev_pick_word">Wybierz żółte słowo</span>
              <span style="color:#f5c754;" data-i18n="rev_shortcuts">Enter = zatwierdź · Alt+N = następne</span>
            </div>
            <div class="crop-img-wrap" id="crop-img-wrap" data-i18n-tip="tip_rev_crop">
              <span style="font-size:11.5px; color:#6e94b5;" data-i18n="rev_crop_placeholder">Powiększony wycinek skanu</span>
            </div>
            <div class="variants-strip" id="variants-strip"></div>
            <div class="vlm-hint-box" id="vlm-hint-box"></div>
            <div style="display:flex; gap:6px; align-items:center;">
              <input type="text" id="review-word-inp" class="hud-input" placeholder="Poprawny tekst słowa..." data-i18n-ph="rev_input_ph" data-i18n-tip="tip_rev_input" onkeydown="if(event.key==='Enter')saveCurrentWordFix(false)">
              <button class="btn-mini" style="border-color:#38bdf8;" data-i18n="rev_btn_ok" data-i18n-tip="tip_rev_ok" onclick="saveCurrentWordFix(false)">✓ OK</button>
              <button class="btn-mini" id="btn-ask-vlm" style="display:none; border-color:#c084fc; color:#e9d5ff;" data-i18n-tip="tip_rev_ask_vlm" onclick="askVlmHint()">🤖</button>
              <button class="btn-mini" style="border-color:#f87171; color:#fca5a5;" data-i18n-tip="tip_rev_del" onclick="saveCurrentWordFix(true)">🗑</button>
              <button class="btn-mini" data-i18n-tip="tip_rev_next" onclick="nextUnsureWord()">→</button>
            </div>
          </div>
        </div>
      </div>

      <!-- TAB 3: INTEGRACJA POLITICO -->
      <div class="tab-panel" id="panel-politico">
        <div style="display:flex; gap:7px; align-items:center;">
          <span style="font-size:12px; font-weight:700; color:#cde8ff;" data-i18n="pol_dir_lbl">Folder Politico:</span>
          <input type="text" id="politico-dir-inp" class="hud-input" placeholder="Automatyczne wykrywanie obok programu..." data-i18n-ph="pol_dir_ph" data-i18n-tip="tip_pol_dir">
          <button class="btn-mini" onclick="pickPoliticoDir()" data-i18n="pol_btn_pick" data-i18n-tip="tip_pol_pick">📁 Wskaż</button>
          <button class="btn-mini" onclick="refreshPoliticoStatus()" data-i18n="pol_btn_refresh" data-i18n-tip="tip_pol_refresh">🔄 Odśwież</button>
        </div>

        <div class="kpi-row-4">
          <div class="kpi-box" data-i18n-tip="tip_pol_kpi_units"><div class="kpi-val" id="pol-kpi-units">0</div><div class="kpi-lbl" data-i18n="pol_kpi_units">Samorządy w bazie</div></div>
          <div class="kpi-box" data-i18n-tip="tip_pol_kpi_docs"><div class="kpi-val" id="pol-kpi-docs">0</div><div class="kpi-lbl" data-i18n="pol_kpi_docs">Dokumenty BIP</div></div>
          <div class="kpi-box" data-i18n-tip="tip_pol_kpi_read"><div class="kpi-val" id="pol-kpi-read" style="color:#4ade80;">0</div><div class="kpi-lbl" data-i18n="pol_kpi_read">Skany odczytane</div></div>
          <div class="kpi-box" data-i18n-tip="tip_pol_kpi_pending"><div class="kpi-val" id="pol-kpi-pending" style="color:#38bdf8;">0</div><div class="kpi-lbl" data-i18n="pol_kpi_pending">Skany oczekujące</div></div>
        </div>

        <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
          <label style="font-size:12px; font-weight:700; color:#cde8ff;" data-i18n="pol_unit_lbl">Jednostka:</label>
          <select id="pol-unit-sel" class="hud-input" style="font-family:'Segoe UI',sans-serif; min-width:190px;" data-i18n-tip="tip_pol_unit">
            <option value="" data-i18n="pol_unit_all">Wszystkie jednostki samorządu</option>
          </select>
          <label style="font-size:12px; font-weight:700; color:#cde8ff;" data-i18n="pol_scope_lbl">Zakres:</label>
          <select id="pol-scope-sel" class="hud-input" style="font-family:'Segoe UI',sans-serif; max-width:215px;" onchange="applyPoliticoScopeCounts()" data-i18n-tip="tip_pol_scope">
            <option value="weak" selected data-i18n="pol_scope_weak">Tylko słabe (poniżej 90%)</option>
            <option value="all" data-i18n="pol_scope_all">Wszystkie</option>
          </select>
          <label style="font-size:12px; font-weight:700; color:#cde8ff;" data-i18n="pol_limit_lbl">Limit:</label>
          <input type="text" id="pol-limit-inp" class="hud-input" value="100" style="max-width:62px; text-align:center;" data-i18n-tip="tip_pol_limit">
        </div>

        <div style="display:flex; justify-content:space-between; align-items:center; padding:5px 10px; border-radius:8px; background:rgba(6,19,34,0.88); border:1px solid rgba(56,189,248,0.3); font-size:11.5px; color:#cde8ff;" data-i18n-tip="tip_pol_eta">
          <span data-i18n="pol_eta_title">⏱ Przewidywany czas całej kolejki (z ostatnich 10 plików):</span>
          <b id="pol-eta-lbl" style="color:#f5c754; font-family:'Consolas',monospace;" data-i18n="pol_eta_waiting">oczekuje na start</b>
        </div>

        <div style="display:grid; grid-template-columns: repeat(4, 1fr); gap:7px; margin-top:auto;">
          <button class="pill-btn btn-start" id="btn-pol-scan" style="padding:8px 9px; font-size:11.5px;" onclick="startPoliticoScans()" data-i18n="pol_btn_scan" data-i18n-tip="tip_pol_scan">
            🏛️ Czytaj skany
          </button>
          <button class="pill-btn btn-start" id="btn-pol-retry-tables" style="padding:8px 9px; font-size:11.5px; border-color:#f5c754; background:linear-gradient(180deg, #9a6b12 0%, #6b4708 100%);" data-i18n-tip="tip_pol_retry" onclick="startPoliticoScans('retry_weak_tables')">
            🔄 Przeczytaj jeszcze raz słabe tabele
          </button>
          <button class="pill-btn btn-start" id="btn-pol-office" style="padding:8px 9px; font-size:11.5px; border-color:#34d399; background:linear-gradient(180deg, #0f766e 0%, #115e59 100%);" data-i18n-tip="tip_pol_office" onclick="startPoliticoOffice()">
            📄 Przeczytaj pliki Office
          </button>
          <button class="pill-btn btn-folder" style="padding:8px 9px; font-size:11.5px;" onclick="launchPoliticoApp()" data-i18n="pol_btn_launch" data-i18n-tip="tip_pol_launch">
            🚀 Politico
          </button>
        </div>
        <div style="font-size:11.5px; color:#9bc0e0; line-height:1.38;" data-i18n-html="pol_guarantee_html">
          🛡️ <b>Gwarancja Politico:</b> Oświadczenia majątkowe są pomijane, każda niepewna liczba jest zakrywana jako <code>[?]</code>, a numery PESEL/telefony są anonimizowane przed zapisem w <code>radar_sejm.db</code>.
        </div>
      </div>

      <!-- TAB 4: PLAN I JAKOSC -->
      <div class="tab-panel" id="panel-plan">
        <div class="plan-grid" data-i18n-tip="tip_plan_cards">
          <div class="plan-card" data-i18n-html="plan_card1_html"><b>✅ Etap I — Wiarygodność kwot i audyt obrazu</b>Twarda weryfikacja znaków liczbowych (<code>-</code>, <code>,</code>, <code>.</code>), usuwanie czarnych brzegów skanera, wyrównywanie cienia grzbietu i kontrola sum <code>Decimal</code> w tabelach.</div>
          <div class="plan-card" data-i18n-html="plan_card2_html"><b>✅ Etap II — Wieloformatowość i Tryb Książka</b>Jednoczesny eksport do <b>Word (.docx)</b>, <b>EPUB 3</b>, <b>PDF</b>, <b>HTML5</b>, <b>Markdown (.md)</b> i <b>TXT</b>; żywa pagina, rozkładówki, spis treści i ilustracje.</div>
          <div class="plan-card" data-i18n-html="plan_card3_html"><b>✅ Etap III — HUD Aquarius Codex Pro &amp; Korekta</b>Futurystyczny interfejs HUD z podglądem wycinków żółtych słów i natychmiastową przebudową wszystkich formatów po zatwierdzeniu poprawek.</div>
          <div class="plan-card" data-i18n-html="plan_card4_html"><b>✅ Etap IV — Lekkie Portable EXE + Most Politico</b>Samodzielny, lekki plik <code>AC_AIOCR_Book_Reader.exe</code> bez wymagania Pythona, dwukierunkowo połączony z bazą <code>radar_sejm.db</code> programu Politico.</div>
        </div>
        <div style="display:flex; justify-content:space-between; align-items:center; margin-top:auto; padding:7px 10px; border-radius:9px; background:rgba(6,19,34,0.85); border:1px solid rgba(56,189,248,0.3); font-size:12px;">
          <span id="bench-summary-lbl" data-i18n-tip="tip_bench">📏 Miernik jakości (zmierz.py): gotowy · ochrona znaków liczbowych i kontrola sum Decimal aktywne</span>
          <button class="btn-mini" onclick="openPlanFile()" data-i18n="btn_open_plan" data-i18n-tip="tip_open_plan">📄 Otwórz PLAN_ROZBUDOWY.md</button>
        </div>
      </div>
    </div>
  </div>

  <!-- 4 GLOWNE PRZYCISKI AKCJI -->
  <div class="actions" style="grid-template-columns: 1.25fr 0.72fr 0.85fr 0.98fr;">
    <button class="pill-btn btn-start" id="btn-start" onclick="startConversion()" data-i18n="btn_start" data-i18n-tip="tip_btn_start">▶ ROZPOCZNIJ ODCZYT I EKSPORT</button>
    <button class="pill-btn btn-stop" id="btn-stop" onclick="stopConversion()" disabled data-i18n="btn_stop" data-i18n-tip="tip_btn_stop">⏹ STOP</button>
    <button class="pill-btn btn-folder" id="btn-open-out" onclick="openOutputFolder()" data-i18n="btn_open_out" data-i18n-tip="tip_btn_open_out">📂 Folder wyników</button>
    <button class="pill-btn btn-start" id="btn-send-translator" style="border-color:#f5c754; background:linear-gradient(180deg, #9a6b12 0%, #684507 100%);" data-i18n="btn_send_translator" data-i18n-tip="tip_btn_translator" onclick="launchTranslatorApp()">🌐 Tłumacz w AC PRO</button>
  </div>

  <!-- PASEK POSTEPU -->
  <div class="progress-wrap" data-i18n-tip="tip_progress">
    <div class="progress-track"><div class="progress-fill" id="progress-fill"></div></div>
    <div class="progress-label" id="progress-label">Gotowy · 0%</div>
  </div>

  <!-- KONSOLA LOGOW NA ZYWO + ZWIJANY PANEL WSKAZOWEK -->
  <div class="log-row" id="log-row">
    <div class="log-box">
      <div class="log-header">
        <div class="log-title" onclick="toggleLogsCollapse()" data-i18n-tip="tip_toggle_logs">
          <span class="btn-mini" id="log-collapse-ico" style="padding:1px 6px;">▾</span>
          <span data-i18n="log_title">📋 Postęp i telemetria (logi na żywo)</span>
        </div>
        <div style="display:flex; gap:6px;">
          <button class="btn-mini" id="btn-copy-logs" onclick="copyLogs()" data-i18n="btn_copy_logs" data-i18n-tip="tip_copy_logs">📋 Kopiuj</button>
          <button class="btn-mini" onclick="openLogsFolder()" data-i18n="btn_open_logs" data-i18n-tip="tip_open_logs">📂 Logi</button>
          <button class="btn-mini" onclick="clearLogs()" data-i18n="btn_clear_logs" data-i18n-tip="tip_clear_logs">🗑 Wyczyść</button>
        </div>
      </div>
      <div class="log-content" id="log-content"></div>
    </div>

    <div class="notes-box" id="notes-box">
      <div class="notes-header" onclick="toggleNotesBox()" data-i18n-tip="tip_toggle_notes">
        <span class="notes-title" data-i18n="notes_title">💡 Uwagi i wskazówki</span>
        <span style="color:#f5c754; font-weight:800;" id="notes-toggle-ico">▸</span>
      </div>
      <div class="notes-content" id="notes-content" data-i18n-html="notes_html"><b>🚀 SKAN PDF → EDYCJA I TŁUMACZENIE (v__APP_VERSION__):</b>
1) Upuść skan PDF w lewym panelu (albo kliknij <b>➕ Pliki</b>).
2) Włącz <b>📚 Książka / Do tłumaczenia</b> — program rozetnie rozkładówki, usunie żywą paginę, sklei rozdzielone wyrazy/akapity i wytnie ilustracje ze skanu.
3) Otrzymasz edytowalny <b>📘 Word (.docx)</b>, czytnikowy <b>📚 EPUB 3</b>, <b>PDF</b>, <b>HTML</b> i <b>MD</b>.
4) Kliknij <b>🌐 Tłumacz w AC PRO</b>, aby od razu przekazać książkę do tłumaczenia na 29 języków!
5) Potrzebujesz innego języka skanu? Kliknij <b>➕ Język</b> przy wyborze języka OCR.</div>
    </div>
  </div>

  <div class="footer">
    <span data-i18n="footer_left">AC AIOCR Book Reader v__APP_VERSION__ · Tesseract + PyMuPDF · 0 chmury, 0 zgadywania kwot</span>
    <span data-i18n="footer_right">Ekosystem Aquarius Codex · kompatybilny z Aquarius Codex Pro &amp; Politico</span>
  </div>
</div>

<!-- SZKLANY DYMEK HUD -->
<div id="hud-tooltip"></div>

<!-- MODAL POBIERANIA JEZYKA OCR -->
<div class="modal-overlay" id="lang-modal" onclick="if(event.target===this)closeLangModal()">
  <div class="modal-card" style="width:480px;">
    <div class="modal-head"><span data-i18n="dl_modal_title">🌐 Pobierz dodatkowy język skanu (tessdata)</span><button class="btn-mini" onclick="closeLangModal()">✕</button></div>
    <div class="modal-body" style="white-space:normal; display:flex; flex-direction:column; gap:10px;">
      <div data-i18n-html="dl_modal_desc_html">Wybierz język oryginału skanowanej książki (oficjalny słownik <code>tessdata_fast</code>, Apache 2.0, zapisywany lokalnie w folderze <code>tessdata\</code>):</div>
      <select id="dl-lang-sel" class="hud-input" style="font-family:'Segoe UI',sans-serif; padding:7px;" data-i18n-tip="tip_dl_select"></select>
      <div id="dl-lang-status" style="font-size:12px; color:#9bc0e0; min-height:18px;" data-i18n="dl_modal_offline">Po pobraniu odczyt działa w 100% offline.</div>
    </div>
    <div class="modal-foot">
      <button class="btn-mini" id="btn-dl-lang-go" style="border-color:#4ade80; color:#bbf7d0;" onclick="downloadSelectedLang()" data-i18n="dl_btn_go" data-i18n-tip="tip_dl_go">⬇ Pobierz słownik</button>
      <button class="btn-mini" onclick="closeLangModal()" data-i18n="btn_close">Zamknij</button>
    </div>
  </div>
</div>

<!-- MODAL INFORMACYJNY -->
<div class="modal-overlay" id="info-modal" onclick="if(event.target===this)closeInfoModal()">
  <div class="modal-card">
    <div class="modal-head"><span id="modal-title">Informacje</span><button class="btn-mini" onclick="closeInfoModal()">✕</button></div>
    <div class="modal-body" id="modal-body"></div>
    <div class="modal-foot"><button class="btn-mini" onclick="closeInfoModal()" data-i18n="btn_close">Zamknij</button></div>
  </div>
</div>

<script>
const APP_VERSION = "__APP_VERSION__";
const SUPPORTED_UI_LANGS = ["en", "pl", "ru", "zh"];

let state = {
  uiLang: "pl",
  uiPacks: {},
  installedLanguages: ["pol", "eng", "pol+eng"],
  queue: [],
  outDir: "",
  coverName: "",
  coverPath: "",
  workMode: "doc",
  busy: false,
  lastLogIdx: 0,
  polling: false,
  reviewWords: [],
  reviewIdx: -1,
  langLabels: {},
  downloadableLangs: [],
  translatorStatus: null,
  politicoStatus: null,
  lastSurePct: null,
  sumMismatches: 0,
  hasBenchJson: false,
  openModalKey: null,
};

const ALL_FORMAT_KEYS = ["docx", "epub", "przeszukiwalny", "czytelny", "html", "md", "txt", "xlsx"];

function curPack() {
  return state.uiPacks[state.uiLang] || state.uiPacks["pl"] || {ui: {}, tips: {}, ocr_langs: {}};
}

function fmtVars(str, vars) {
  let out = String(str ?? "").replaceAll("__APP_" + "VERSION__", APP_VERSION);
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      out = out.replaceAll("{" + k + "}", String(v ?? ""));
    }
  }
  return out;
}

function t(key, vars = null) {
  const p = curPack();
  const fb = state.uiPacks["pl"] || {ui: {}};
  const raw = (p.ui && p.ui[key] !== undefined) ? p.ui[key] : ((fb.ui && fb.ui[key] !== undefined) ? fb.ui[key] : key);
  return fmtVars(raw, vars);
}

function tTip(key) {
  const p = curPack();
  const fb = state.uiPacks["pl"] || {tips: {}};
  const raw = (p.tips && p.tips[key] !== undefined) ? p.tips[key] : ((fb.tips && fb.tips[key] !== undefined) ? fb.tips[key] : "");
  return fmtVars(raw, null);
}

function tOcrLang(code) {
  const p = curPack();
  if (p.ocr_langs && p.ocr_langs[code]) return p.ocr_langs[code];
  if (code && code.includes("+")) {
    const parts = code.split("+").map(s => s.trim()).filter(Boolean);
    if (p.ocr_langs && parts.every(pt => p.ocr_langs[pt])) {
      const names = parts.map(pt => p.ocr_langs[pt].split(" (")[0]);
      return `${names.join(" + ")} (${code})`;
    }
  }
  return (state.langLabels && state.langLabels[code]) || code;
}

function tPlural(n, k1, kFew, kMany) {
  const num = Math.abs(Number(n) || 0);
  if (state.uiLang === "pl") {
    if (num === 1) return t(k1, {n});
    if (num % 10 >= 2 && num % 10 <= 4 && (num % 100 < 12 || num % 100 > 14)) return t(kFew, {n});
    return t(kMany, {n});
  }
  if (state.uiLang === "ru") {
    if (num % 10 === 1 && num % 100 !== 11) return t(k1, {n});
    if (num % 10 >= 2 && num % 10 <= 4 && (num % 100 < 12 || num % 100 > 14)) return t(kFew, {n});
    return t(kMany, {n});
  }
  if (state.uiLang === "en") {
    return t(num === 1 ? k1 : kMany, {n});
  }
  return t(kMany, {n});
}

function localeTag() {
  return {pl: "pl-PL", en: "en-US", ru: "ru-RU", zh: "zh-CN"}[state.uiLang] || "pl-PL";
}

function applyI18nToDom() {
  document.documentElement.lang = state.uiLang;
  for (const code of SUPPORTED_UI_LANGS) {
    const b = document.getElementById("btn-ui-lang-" + code);
    if (b) b.classList.toggle("active", code === state.uiLang);
    const m = document.getElementById("menu-lang-" + code);
    if (m) m.classList.toggle("active-lang", code === state.uiLang);
  }
  document.querySelectorAll("[data-i18n]").forEach(el => {
    const k = el.getAttribute("data-i18n");
    if (k) el.textContent = t(k);
  });
  document.querySelectorAll("[data-i18n-html]").forEach(el => {
    const k = el.getAttribute("data-i18n-html");
    if (k) el.innerHTML = t(k);
  });
  document.querySelectorAll("[data-i18n-ph]").forEach(el => {
    const k = el.getAttribute("data-i18n-ph");
    if (k) el.setAttribute("placeholder", t(k));
  });
  document.querySelectorAll("[data-i18n-tip]").forEach(el => {
    const k = el.getAttribute("data-i18n-tip");
    if (k) el.dataset.hudTip = tTip(k);
  });

  // Dynamiczne etykiety zalezace od stanu
  document.getElementById("out-dir-lbl").textContent = state.outDir
    ? t("out_dir_custom", {path: state.outDir})
    : t("out_dir_default");
  document.getElementById("cover-lbl").textContent = state.coverPath
    ? t("cover_custom", {name: state.coverName})
    : t("cover_default");

  populateLanguages(state.installedLanguages);
  onWorkersChanged(document.getElementById("workers-range").value);
  applyTranslatorBadge(state.translatorStatus);
  renderQueue(state.queue);
  refreshHexCards();
  if (state.lastSurePct != null) {
    document.getElementById("hex-qual-badge").textContent = t("hex2_badge_pct", {pct: state.lastSurePct});
    document.getElementById("hex-qual-lbl").textContent = t("hex2_model_sums", {n: state.sumMismatches || 0});
  } else {
    document.getElementById("hex-qual-badge").textContent = t("hex2_badge_ready");
    document.getElementById("hex-qual-lbl").textContent = t("hex2_model_init");
  }
  if (!state.busy) {
    document.getElementById("progress-label").textContent = t("stage_ready");
  }
  if (!state.hasBenchJson) {
    document.getElementById("bench-summary-lbl").textContent = t("bench_default");
  }
  if (state.politicoStatus) {
    renderPoliticoStatusUI(state.politicoStatus);
  } else {
    document.getElementById("hex-pol-badge").textContent = t("hex4_badge_searching");
    document.getElementById("hex-pol-lbl").textContent = t("hex4_lbl_checking");
  }
  if (document.getElementById("panel-review").classList.contains("active")) {
    refreshReviewDocs();
  } else {
    document.getElementById("review-left-lbl").textContent = t("rev_left_lbl", {
      n: state.reviewWords.filter(w => !w.fixed).length
    });
  }
  if (state.openModalKey && document.getElementById("info-modal").classList.contains("open")) {
    openInfoModal(state.openModalKey);
  }
}

async function setUiLanguage(code, silent = false) {
  const norm = SUPPORTED_UI_LANGS.includes(code) ? code : "pl";
  if (!state.uiPacks[norm]) {
    try {
      const res = await fetch(`/lang/${norm}.json`);
      if (res.ok) state.uiPacks[norm] = await res.json();
    } catch (e) {}
  }
  state.uiLang = norm;
  try { localStorage.setItem("ac_book_reader_ui_lang", norm); } catch (e) {}
  applyI18nToDom();
  try {
    const r = await api("/api/ui_lang", {lang: norm});
    if (r && r.bench_text) {
      state.hasBenchJson = Boolean(r.has_bench_json);
      document.getElementById("bench-summary-lbl").textContent = r.bench_text;
    }
  } catch (e) {}
  if (!silent) {
    addLog(t("log_lang_switched"), "log-info");
  }
}

async function api(path, body = null) {
  const opts = body !== null
    ? { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body) }
    : { method: "GET" };
  const res = await fetch(path, opts);
  return await res.json();
}

function addLog(msg, cls = "") {
  const box = document.getElementById("log-content");
  const row = document.createElement("div");
  if (!cls) {
    if (msg.includes("❌") || msg.includes("BŁĄD") || msg.includes("Błąd") || msg.includes("ERROR") || msg.includes("ОШИБКА") || msg.includes("错误")) cls = "log-err";
    else if (msg.includes("✅") || msg.includes("Gotowe") || msg.includes("Done") || msg.includes("Готово") || msg.includes("已完成")) cls = "log-ok";
    else if (msg.includes("🟨") || msg.includes("⚠️")) cls = "log-warn";
    else if (msg.includes("🏛️") || msg.includes("📚") || msg.includes("🌐")) cls = "log-info";
  }
  row.className = "log-line " + cls;
  const tm = document.createElement("span");
  tm.className = "log-time";
  tm.textContent = new Date().toLocaleTimeString(localeTag());
  const tx = document.createElement("span");
  tx.className = "log-msg";
  tx.textContent = msg;
  row.appendChild(tm);
  row.appendChild(tx);
  box.appendChild(row);
  box.scrollTop = box.scrollHeight;
}

function clearLogs() { document.getElementById("log-content").innerHTML = ""; }
async function openLogsFolder() { await api("/api/open_folder", {kind: "logs"}); }
async function openOutputFolder() { await api("/api/open_folder", {kind: "output"}); }
async function openPlanFile() { await api("/api/open_folder", {kind: "plan"}); }

async function copyLogs() {
  const lines = Array.from(document.querySelectorAll("#log-content .log-line")).map(
    r => (r.querySelector(".log-time")?.textContent || "") + " " + (r.querySelector(".log-msg")?.textContent || "")
  ).join("\n");
  if (!lines.trim()) return;
  try { await navigator.clipboard.writeText(lines); } catch (e) { await api("/api/clipboard", {text: lines}); }
  const b = document.getElementById("btn-copy-logs");
  b.textContent = t("btn_copied_logs");
  setTimeout(() => b.textContent = t("btn_copy_logs"), 1300);
}

function toggleLogsCollapse() {
  const row = document.getElementById("log-row");
  const collapsed = row.classList.toggle("collapsed");
  document.getElementById("log-collapse-ico").textContent = collapsed ? "▸" : "▾";
}

function toggleNotesBox() {
  const box = document.getElementById("notes-box");
  const col = box.classList.toggle("side-collapsed");
  document.getElementById("notes-toggle-ico").textContent = col ? "◂" : "▸";
}

function switchTab(name) {
  for (const k of ["engine", "review", "politico", "plan"]) {
    document.getElementById("tab-btn-" + k).classList.toggle("active", k === name);
    document.getElementById("panel-" + k).classList.toggle("active", k === name);
  }
  if (name === "politico") refreshPoliticoStatus();
  if (name === "review") refreshReviewDocs();
}

function openInfoModal(key) {
  state.openModalKey = key;
  document.getElementById("modal-title").textContent = key === "license" ? t("modal_license_title") : t("modal_guide_title");
  document.getElementById("modal-body").textContent = key === "license" ? t("modal_license_body") : t("modal_guide_body");
  document.getElementById("info-modal").classList.add("open");
}
function closeInfoModal() {
  state.openModalKey = null;
  document.getElementById("info-modal").classList.remove("open");
}

function onWorkersChanged(v) {
  document.getElementById("workers-val").textContent = tPlural(Number(v), "workers_1", "workers_few", "workers_many");
}

function selectedFormats() {
  return ALL_FORMAT_KEYS.filter(k => document.getElementById("fmt-" + k)?.checked);
}

function syncPills() {
  for (const k of ALL_FORMAT_KEYS) {
    const el = document.getElementById("fmt-" + k);
    const pill = document.getElementById("pill-fmt-" + k);
    if (el && pill) pill.classList.toggle("active", el.checked);
  }
  for (const [id, pill] of [
    ["opt-enhance", "pill-opt-enhance"],
    ["opt-yellow", "pill-opt-yellow"],
    ["opt-sums", "pill-opt-sums"],
    ["opt-sure-nums", "pill-opt-sure-nums"],
  ]) {
    document.getElementById(pill).classList.toggle("active", document.getElementById(id).checked);
  }
  refreshHexCards();
}

function setWorkMode(mode) {
  state.workMode = mode;
  for (const m of ["doc", "book", "politico"]) {
    document.getElementById("mode-" + m).classList.toggle("active", m === mode);
  }
  if (mode === "book") {
    document.getElementById("fmt-docx").checked = true;
    document.getElementById("fmt-epub").checked = true;
    document.getElementById("fmt-md").checked = true;
    document.getElementById("fmt-czytelny").checked = true;
    document.getElementById("opt-sure-nums").checked = false;
  } else if (mode === "politico") {
    document.getElementById("opt-sure-nums").checked = true;
    document.getElementById("opt-yellow").checked = true;
    document.getElementById("fmt-txt").checked = true;
  }
  syncPills();
}

function refreshHexCards() {
  const lang = document.getElementById("ocr-lang").value || "pol";
  document.getElementById("hex-lang-lbl").textContent = lang + " · 200–400 DPI";
  const fmts = selectedFormats();
  document.getElementById("hex-fmt-badge").textContent = tPlural(fmts.length, "hex3_fmt_1", "hex3_fmt_few", "hex3_fmt_many");
  const labels = {docx: "DOCX", epub: "EPUB3", przeszukiwalny: "PDF-S", czytelny: "PDF", html: "HTML", md: "MD", txt: "TXT", xlsx: "XLSX"};
  document.getElementById("hex-fmt-lbl").textContent = fmts.map(f => labels[f]).join(" · ") || t("hex3_pick_fmt");
  const mKeys = {doc: "hex3_mode_doc", book: "hex3_mode_book", politico: "hex3_mode_politico"};
  document.getElementById("hex-mode-lbl").textContent = t(mKeys[state.workMode] || "hex3_mode_doc");
}

function formatQueueNote(it) {
  if (it.note_kind === "waiting") return t("q_note_waiting");
  if (it.note_kind === "reading") return t("q_note_reading");
  if (it.note_kind === "page") return t("q_note_page", {done: it.page_done, total: it.page_total});
  if (it.note_kind === "sure") return t("q_note_sure", {pct: it.sure_pct});
  if (it.note_kind === "digital") return t("q_note_digital");
  if (it.note_kind === "error") return t("q_note_error");
  if (!it.note || it.note === "czeka") return t("q_note_waiting");
  if (it.note === "czytam...") return t("q_note_reading");
  if (it.note === "tekst cyfrowy") return t("q_note_digital");
  if (it.note === "błąd") return t("q_note_error");
  return it.note;
}

function renderQueue(items) {
  state.queue = items || [];
  const box = document.getElementById("queue-list");
  const cnt = document.getElementById("file-count-lbl");
  cnt.textContent = tPlural(state.queue.length, "files_cnt_1", "files_cnt_few", "files_cnt_many");
  cnt.classList.toggle("has-files", state.queue.length > 0);
  if (!state.queue.length) {
    box.innerHTML = `<div class="queue-empty">${t("queue_empty")}</div>`;
    document.getElementById("unsure-tab-badge").textContent = "0";
    return;
  }
  box.innerHTML = "";
  const rmTip = tTip("tip_queue_rm").replaceAll('"', "&quot;");
  for (const it of state.queue) {
    const row = document.createElement("div");
    const stCls = it.status === "running" ? "q-running" : (it.status === "done" ? "q-done" : (it.status === "error" ? "q-err" : ""));
    row.className = "queue-row " + stCls;
    const ico = it.status === "done" ? "✅" : (it.status === "running" ? "⏳" : (it.status === "error" ? "❌" : "📄"));
    const safePath = String(it.path || "").replaceAll('"', "&quot;");
    row.innerHTML = `
      <span>${ico}</span>
      <span class="queue-name" data-hud-tip="${safePath}">${it.name}</span>
      <span class="queue-badge-sm">${formatQueueNote(it)}</span>
      <button class="btn-rm" data-hud-tip="${rmTip}" onclick="event.stopPropagation(); removeQueueItem('${encodeURIComponent(it.path)}')">✕</button>
    `;
    row.onclick = () => {
      if (it.status === "done") {
        switchTab("review");
        const sel = document.getElementById("review-doc-sel");
        sel.value = it.path;
        loadReviewWords();
      }
    };
    box.appendChild(row);
  }
  const totalUnsure = state.queue.reduce((acc, x) => acc + (x.unsure || 0), 0);
  document.getElementById("unsure-tab-badge").textContent = totalUnsure;
}

async function pickFiles() {
  if (state.busy) return;
  const r = await api("/api/dialog/files", {});
  if (r.queue) renderQueue(r.queue);
}
async function pickFolder() {
  if (state.busy) return;
  const r = await api("/api/dialog/folder", {purpose: "input"});
  if (r.queue) renderQueue(r.queue);
}
async function removeQueueItem(encPath) {
  if (state.busy) return;
  const r = await api("/api/queue/remove", {path: decodeURIComponent(encPath)});
  if (r.queue) renderQueue(r.queue);
}
async function clearQueue() {
  if (state.busy) return;
  const r = await api("/api/queue/clear", {});
  renderQueue(r.queue || []);
}

async function pickOutDir() {
  const r = await api("/api/dialog/folder", {purpose: "output"});
  if (r.path) {
    state.outDir = r.path;
    document.getElementById("out-dir-lbl").textContent = t("out_dir_custom", {path: r.path});
    document.getElementById("out-dir-strip").classList.add("active-gold");
    document.getElementById("btn-reset-outdir").style.display = "inline";
  }
}
function resetOutDir() {
  state.outDir = "";
  document.getElementById("out-dir-lbl").textContent = t("out_dir_default");
  document.getElementById("out-dir-strip").classList.remove("active-gold");
  document.getElementById("btn-reset-outdir").style.display = "none";
  api("/api/set_outdir", {path: ""});
}

async function pickCover() {
  const r = await api("/api/dialog/cover", {});
  if (r.path) {
    state.coverPath = r.path;
    state.coverName = r.name;
    document.getElementById("cover-lbl").textContent = t("cover_custom", {name: r.name});
    document.getElementById("cover-strip").classList.add("active-gold");
    document.getElementById("btn-reset-cover").style.display = "inline";
  }
}
function resetCover() {
  state.coverPath = "";
  state.coverName = "";
  document.getElementById("cover-lbl").textContent = t("cover_default");
  document.getElementById("cover-strip").classList.remove("active-gold");
  document.getElementById("btn-reset-cover").style.display = "none";
}

/* === DRAG & DROP HTML5 === */
const dz = document.getElementById("drop-zone");
["dragenter", "dragover"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); e.stopPropagation(); dz.classList.add("dragover"); }));
["dragleave", "drop"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); e.stopPropagation(); dz.classList.remove("dragover"); }));
dz.addEventListener("drop", async e => {
  if (state.busy) return;
  const files = Array.from(e.dataTransfer.files || []);
  if (!files.length) return;
  addLog(t("log_drop_loading", {n: files.length}));
  for (const f of files) {
    const buf = await f.arrayBuffer();
    const res = await fetch("/api/drop_upload?name=" + encodeURIComponent(f.name), {
      method: "POST",
      headers: {"Content-Type": "application/octet-stream"},
      body: buf,
    });
    const data = await res.json();
    if (data.queue) renderQueue(data.queue);
  }
});

/* === START / STOP CONVERSION === */
async function startConversion() {
  const fmts = selectedFormats();
  if (!fmts.length) {
    addLog(t("log_pick_one_fmt"), "log-warn");
    return;
  }
  const payload = {
    lang: document.getElementById("ocr-lang").value,
    workers: Number(document.getElementById("workers-range").value),
    formats: fmts,
    book_mode: state.workMode === "book",
    enhance: document.getElementById("opt-enhance").checked ? "auto" : "off",
    highlight_unsure: document.getElementById("opt-yellow").checked,
    only_sure_numbers: document.getElementById("opt-sure-nums").checked || state.workMode === "politico",
    out_dir: state.outDir,
    cover_path: state.coverPath,
  };
  const r = await api("/api/start", payload);
  if (!r.ok) {
    addLog("❌ " + (r.error || t("log_cannot_start")), "log-err");
    return;
  }
  setBusyUI(true);
}

async function stopConversion() {
  document.getElementById("btn-stop").disabled = true;
  await api("/api/stop", {});
}

function setBusyUI(on) {
  state.busy = on;
  document.getElementById("btn-start").disabled = on;
  document.getElementById("btn-stop").disabled = !on;
  document.getElementById("btn-add-files").disabled = on;
  document.getElementById("btn-add-dir").disabled = on;
  document.getElementById("btn-clear-q").disabled = on;
  document.getElementById("btn-pol-scan").disabled = on;
  const retryBtn = document.getElementById("btn-pol-retry-tables");
  if (retryBtn) retryBtn.disabled = on;
  const offBtn = document.getElementById("btn-pol-office");
  if (offBtn) offBtn.disabled = on;
}

/* === STUDIO KOREKTY SLOW === */
function refreshReviewDocs() {
  const sel = document.getElementById("review-doc-sel");
  const prev = sel.value;
  const doneDocs = state.queue.filter(x => x.status === "done");
  sel.innerHTML = "";
  if (!doneDocs.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = t("rev_no_docs");
    sel.appendChild(opt);
    document.getElementById("orig-page-head").textContent = t("rev_orig_head_empty");
    document.getElementById("review-word-list").innerHTML = `<div class="queue-empty">${t("rev_list_empty_init")}</div>`;
    return;
  }
  for (const d of doneDocs) {
    const opt = document.createElement("option");
    opt.value = d.path;
    opt.textContent = t("rev_doc_opt", {name: d.name, n: d.unsure ?? 0});
    sel.appendChild(opt);
  }
  if (prev && doneDocs.some(d => d.path === prev)) sel.value = prev;
  loadReviewWords();
}

async function loadReviewWords() {
  const path = document.getElementById("review-doc-sel").value;
  const box = document.getElementById("review-word-list");
  if (!path) {
    box.innerHTML = `<div class="queue-empty">${t("rev_list_pick_doc")}</div>`;
    return;
  }
  const r = await api("/api/review/words", {path});
  state.reviewWords = r.words || [];
  document.getElementById("review-left-lbl").textContent = t("rev_left_lbl", {
    n: state.reviewWords.filter(w => !w.fixed).length
  });
  if (!state.reviewWords.length) {
    box.innerHTML = `<div class="queue-empty">${t("rev_list_all_sure")}</div>`;
    document.getElementById("crop-img-wrap").innerHTML = `<span style="color:#4ade80;font-size:12.5px;">${t("rev_all_sure_crop")}</span>`;
    return;
  }
  renderReviewList();
  selectReviewWord(0);
}

function renderReviewList() {
  const box = document.getElementById("review-word-list");
  box.innerHTML = "";
  state.reviewWords.forEach((w, idx) => {
    const el = document.createElement("div");
    el.className = "word-item" + (idx === state.reviewIdx ? " active" : "") + (w.fixed ? " fixed" : "");
    const label = w.deleted ? `<s>${t("rev_deleted_tag")}</s>` : w.text;
    el.innerHTML = `<span>${label}</span><span style="font-size:10.5px;opacity:0.75;">${t("rev_page_short", {p: w.page + 1})}</span>`;
    el.onclick = () => selectReviewWord(idx);
    box.appendChild(el);
  });
}

function selectReviewWord(idx) {
  if (idx < 0 || idx >= state.reviewWords.length) return;
  state.reviewIdx = idx;
  renderReviewList();
  const w = state.reviewWords[idx];
  const path = document.getElementById("review-doc-sel").value;
  document.getElementById("crop-meta-lbl").textContent = t("rev_meta_word", {
    p: w.page + 1,
    i: idx + 1,
    total: state.reviewWords.length
  });
  document.getElementById("orig-page-head").textContent = t("rev_orig_head_page", {p: w.page + 1});
  document.getElementById("orig-page-wrap").innerHTML = `<img src="/api/review/page_preview?path=${encodeURIComponent(path)}&page=${w.page}" alt="Page">`;
  const inp = document.getElementById("review-word-inp");
  inp.value = w.text;
  inp.focus();
  inp.select();
  const url = `/api/review/crop?path=${encodeURIComponent(path)}&page=${w.page}&x0=${w.bbox[0]}&y0=${w.bbox[1]}&x1=${w.bbox[2]}&y1=${w.bbox[3]}&t=${Date.now()}`;
  document.getElementById("crop-img-wrap").innerHTML = `<img src="${url}" alt="Crop">`;

  const vBox = document.getElementById("variants-strip");
  const vars = w.variants || [w.orig];
  vBox.innerHTML = `<span>${t("rev_variants_lbl")}</span>`;
  for (const v of vars) {
    const ch = document.createElement("button");
    ch.type = "button";
    ch.className = "var-chip";
    ch.textContent = v;
    ch.onclick = () => { inp.value = v; inp.focus(); };
    vBox.appendChild(ch);
  }
  const hints = w.spell_hints || [];
  if (hints.length) {
    const lbl = document.createElement("span");
    lbl.style.marginLeft = "6px";
    lbl.style.color = "#86efac";
    lbl.textContent = t("rev_dict_pl_lbl");
    vBox.appendChild(lbl);
    for (const h of hints) {
      const ch = document.createElement("button");
      ch.type = "button";
      ch.className = "var-chip";
      ch.style.borderColor = "#4ade80";
      ch.style.color = "#bbf7d0";
      ch.textContent = h;
      ch.onclick = () => { inp.value = h; inp.focus(); };
      vBox.appendChild(ch);
    }
  }
  const hBox = document.getElementById("vlm-hint-box");
  hBox.style.display = "none";
  hBox.textContent = "";
}

function toggleVlmSwitch(on) {
  document.getElementById("pill-opt-vlm").classList.toggle("active", on);
  document.getElementById("btn-ask-vlm").style.display = on ? "inline-flex" : "none";
  if (!on) document.getElementById("vlm-hint-box").style.display = "none";
}

async function askVlmHint() {
  const path = document.getElementById("review-doc-sel").value;
  if (!path || state.reviewIdx < 0 || state.reviewIdx >= state.reviewWords.length) return;
  const w = state.reviewWords[state.reviewIdx];
  const hBox = document.getElementById("vlm-hint-box");
  hBox.style.display = "block";
  hBox.textContent = t("rev_vlm_asking");
  const lang = document.getElementById("ocr-lang").value;
  const r = await api("/api/review/vlm_hint", {path, page: w.page, bbox: w.bbox, lang});
  if (r.ok) {
    hBox.textContent = t("rev_vlm_hint", {model: r.model, hint: r.hint});
  } else {
    hBox.textContent = "⚠️ " + (r.error || t("rev_vlm_no_reply"));
  }
}

document.addEventListener("keydown", e => {
  if (e.altKey && (e.key === "n" || e.key === "N")) {
    e.preventDefault();
    nextUnsureWord();
  }
});

/* === SZKLANE DYMKI HUD (4 WERSJE JEZYKOWE EN / PL / RU / ZH) === */
(function bindHudTooltips() {
  const tt = document.getElementById("hud-tooltip");
  function hideTip() { tt.classList.remove("visible"); }

  function resolveTipText(el) {
    if (!el) return "";
    if (el.dataset && el.dataset.i18nTip) {
      return tTip(el.dataset.i18nTip);
    }
    if (el.dataset && el.dataset.hudTip) {
      return el.dataset.hudTip;
    }
    return "";
  }

  document.addEventListener("mouseover", e => {
    const titled = e.target.closest("[title]");
    if (titled && titled.getAttribute("title")) {
      titled.dataset.hudTip = titled.getAttribute("title");
      titled.removeAttribute("title");
    }
  });

  document.addEventListener("mousemove", e => {
    const el = e.target.closest("[data-i18n-tip],[data-hud-tip]");
    const txt = resolveTipText(el);
    if (!txt) {
      hideTip();
      return;
    }
    tt.textContent = txt;
    tt.classList.add("visible");
    const pad = 14;
    const rect = tt.getBoundingClientRect();
    const w = rect.width || 320;
    const h = rect.height || 48;
    const x = Math.max(8, Math.min(window.innerWidth - w - 12, e.clientX + pad));
    const y = Math.max(8, (e.clientY + 18 + h > window.innerHeight - 8) ? (e.clientY - h - 10) : (e.clientY + 18));
    tt.style.left = x + "px";
    tt.style.top = y + "px";
  });

  document.addEventListener("mouseout", e => {
    if (!e.relatedTarget || !e.relatedTarget.closest || !e.relatedTarget.closest("[data-i18n-tip],[data-hud-tip]")) {
      hideTip();
    }
  });
  document.addEventListener("mousedown", hideTip);
  document.addEventListener("wheel", hideTip, {passive: true});
  window.addEventListener("blur", hideTip);
})();

async function saveCurrentWordFix(deleted) {
  const path = document.getElementById("review-doc-sel").value;
  if (!path || state.reviewIdx < 0 || state.reviewIdx >= state.reviewWords.length) return;
  const w = state.reviewWords[state.reviewIdx];
  const newText = document.getElementById("review-word-inp").value.trim();
  const r = await api("/api/review/fix", {
    path,
    fix_id: w.fix_id,
    text: newText,
    deleted: Boolean(deleted || !newText),
  });
  if (r.ok) {
    w.text = deleted ? w.text : newText;
    w.deleted = Boolean(deleted || !newText);
    w.fixed = true;
    document.getElementById("review-left-lbl").textContent = t("rev_left_lbl", {
      n: state.reviewWords.filter(x => !x.fixed).length
    });
    nextUnsureWord();
  }
}

function nextUnsureWord() {
  if (!state.reviewWords.length) return;
  for (let step = 1; step <= state.reviewWords.length; step++) {
    const idx = (state.reviewIdx + step) % state.reviewWords.length;
    if (!state.reviewWords[idx].fixed) {
      selectReviewWord(idx);
      return;
    }
  }
  renderReviewList();
}

async function rebuildReviewedDoc() {
  const path = document.getElementById("review-doc-sel").value;
  if (!path) return;
  addLog(t("log_rebuilding"));
  const r = await api("/api/review/rebuild", {
    path,
    lang: document.getElementById("ocr-lang").value,
    formats: selectedFormats(),
    book_mode: state.workMode === "book",
    highlight_unsure: document.getElementById("opt-yellow").checked,
    only_sure_numbers: document.getElementById("opt-sure-nums").checked || state.workMode === "politico",
    out_dir: state.outDir,
    cover_path: state.coverPath,
  });
  if (r.ok) {
    addLog(t("log_rebuilt_ok", {files: Object.keys(r.files).join(", "), unsure: r.unsure}), "log-ok");
    if (r.queue) renderQueue(r.queue);
    loadReviewWords();
  } else {
    addLog("❌ " + (r.error || t("log_rebuild_err")), "log-err");
  }
}

/* === INTEGRACJA POLITICO === */
function applyPoliticoScopeCounts() {
  const s = state.politicoStatus;
  if (!s || !s.found) return;
  const loc = localeTag();
  const scope = document.getElementById("pol-scope-sel")?.value || "weak";
  const pendCount = scope === "weak" ? (s.pending_weak ?? s.pending_scans) : s.pending_scans;
  document.getElementById("top-politico-txt").textContent = t("top_politico_scans", {n: pendCount});
  document.getElementById("pol-kpi-pending").textContent = Number(pendCount || 0).toLocaleString(loc);
  document.getElementById("hex-pol-lbl").textContent = t("hex4_lbl_pending", {n: pendCount});
  const retryBtn = document.getElementById("btn-pol-retry-tables");
  if (retryBtn) {
    const rCnt = s.weak_tables_retry ?? 0;
    retryBtn.textContent = t("pol_btn_retry_cnt", {n: rCnt});
  }
  const offBtn = document.getElementById("btn-pol-office");
  if (offBtn) {
    const oCnt = s.pending_office ?? 0;
    offBtn.textContent = t("pol_btn_office_cnt", {n: oCnt});
  }
  const sel = document.getElementById("pol-unit-sel");
  const cur = sel.value;
  sel.innerHTML = `<option value="">${t("pol_unit_all_cnt", {n: pendCount})}</option>`;
  for (const u of (s.units || [])) {
    const uPend = scope === "weak" ? (u.pending_weak ?? u.pending) : u.pending;
    const opt = document.createElement("option");
    opt.value = u.id;
    opt.textContent = t("pol_unit_opt", {
      name: u.name,
      pending: uPend,
      weak: u.weak_tables ?? 0,
      read: u.read
    });
    sel.appendChild(opt);
  }
  if (cur) sel.value = cur;
}

function renderPoliticoStatusUI(s) {
  const topLed = document.getElementById("top-politico-led");
  const topTxt = document.getElementById("top-politico-txt");
  const loc = localeTag();
  if (s && s.found) {
    topLed.className = "led ok";
    document.getElementById("pol-kpi-units").textContent = s.units_count;
    document.getElementById("pol-kpi-docs").textContent = Number(s.docs_count || 0).toLocaleString(loc);
    document.getElementById("pol-kpi-read").textContent = Number(s.scans_read || 0).toLocaleString(loc);
    document.getElementById("hex-pol-badge").textContent = t("hex4_badge_connected");
    applyPoliticoScopeCounts();
  } else {
    topLed.className = "led";
    topTxt.textContent = t("top_politico_missing");
    document.getElementById("hex-pol-badge").textContent = t("hex4_badge_missing");
    document.getElementById("hex-pol-lbl").textContent = t("hex4_lbl_manual");
    const retryBtn = document.getElementById("btn-pol-retry-tables");
    if (retryBtn) retryBtn.textContent = t("pol_btn_retry");
    const offBtn = document.getElementById("btn-pol-office");
    if (offBtn) offBtn.textContent = t("pol_btn_office");
  }
}

async function refreshPoliticoStatus() {
  const custom = document.getElementById("politico-dir-inp").value.trim();
  const s = await api("/api/politico/status", {path: custom});
  state.politicoStatus = s;
  if (s && s.found && !custom && s.dir) {
    document.getElementById("politico-dir-inp").value = s.dir;
  }
  renderPoliticoStatusUI(s);
}

async function pickPoliticoDir() {
  const r = await api("/api/dialog/folder", {purpose: "politico"});
  if (r.path) {
    document.getElementById("politico-dir-inp").value = r.path;
    refreshPoliticoStatus();
  }
}

async function startPoliticoScans(overrideScope = null) {
  if (state.busy) return;
  const scope = overrideScope || (document.getElementById("pol-scope-sel")?.value || "weak");
  const r = await api("/api/politico/read_scans", {
    path: document.getElementById("politico-dir-inp").value.trim(),
    unit_id: document.getElementById("pol-unit-sel").value ? Number(document.getElementById("pol-unit-sel").value) : null,
    limit: Number(document.getElementById("pol-limit-inp").value) || 100,
    workers: Number(document.getElementById("workers-range").value) || 2,
    scope,
  });
  if (r.ok) setBusyUI(true);
  else addLog("❌ " + (r.error || t("log_pol_scan_err")), "log-err");
}

async function startPoliticoOffice() {
  if (state.busy) return;
  const r = await api("/api/politico/read_office", {
    path: document.getElementById("politico-dir-inp").value.trim(),
    unit_id: document.getElementById("pol-unit-sel").value ? Number(document.getElementById("pol-unit-sel").value) : null,
    limit: Math.max(200, Number(document.getElementById("pol-limit-inp").value) || 500),
  });
  if (r.ok) setBusyUI(true);
  else addLog("❌ " + (r.error || t("log_pol_office_err")), "log-err");
}

async function launchPoliticoApp() {
  const r = await api("/api/politico/launch", {path: document.getElementById("politico-dir-inp").value.trim()});
  if (r.ok) addLog(t("log_pol_launched", {launched: r.launched}), "log-info");
  else addLog("❌ " + (r.error || t("log_pol_launch_err")), "log-err");
}

async function exitApp() {
  try { navigator.sendBeacon("/api/close", "{}"); } catch (e) {}
  window.close();
}

/* === POLLING STANU I HEARTBEAT === */
async function pollStatus() {
  if (state.polling) return;
  state.polling = true;
  const reqSince = state.lastLogIdx;
  try {
    const s = await api(`/api/status?since=${reqSince}`);
    if (s.logs && s.logs.length && typeof s.log_next === "number" && s.log_next > state.lastLogIdx) {
      const skip = Math.max(0, state.lastLogIdx - reqSince);
      for (const ln of s.logs.slice(skip)) addLog(ln);
      state.lastLogIdx = s.log_next;
    } else if (typeof s.log_next === "number" && s.log_next > state.lastLogIdx) {
      state.lastLogIdx = s.log_next;
    }
    if (s.queue) renderQueue(s.queue);
    if (typeof s.busy === "boolean" && s.busy !== state.busy) {
      setBusyUI(s.busy);
      if (!s.busy) refreshPoliticoStatus();
    }
    document.getElementById("progress-fill").style.width = (s.pct || 0) + "%";
    document.getElementById("progress-label").textContent = s.stage || t("stage_ready_short");
    if (s.eta_text) {
      const etaEl = document.getElementById("pol-eta-lbl");
      if (etaEl) etaEl.textContent = s.eta_text;
    }
    if (s.last_sure_pct != null) {
      state.lastSurePct = s.last_sure_pct;
      state.sumMismatches = s.sum_mismatches || 0;
      document.getElementById("hex-qual-badge").textContent = t("hex2_badge_pct", {pct: s.last_sure_pct});
      document.getElementById("hex-qual-lbl").textContent = t("hex2_model_sums", {n: state.sumMismatches});
    }
    if (s.bench_text) {
      state.hasBenchJson = Boolean(s.has_bench_json);
      document.getElementById("bench-summary-lbl").textContent = s.bench_text;
    }
  } catch (e) {
  } finally {
    state.polling = false;
  }
}

window.addEventListener("pagehide", () => {
  try { navigator.sendBeacon("/api/close", "{}"); } catch (e) {}
});

function populateLanguages(langs) {
  if (langs && langs.length) state.installedLanguages = langs;
  const sel = document.getElementById("ocr-lang");
  const prev = sel.value;
  sel.innerHTML = "";
  for (const code of (state.installedLanguages || [])) {
    const o = document.createElement("option");
    o.value = code;
    o.textContent = tOcrLang(code);
    sel.appendChild(o);
  }
  if (prev && (state.installedLanguages || []).includes(prev)) sel.value = prev;
  refreshHexCards();
}

function openLangDownloadModal() {
  const sel = document.getElementById("dl-lang-sel");
  const installed = new Set(Array.from(document.getElementById("ocr-lang").options).map(o => o.value));
  sel.innerHTML = "";
  const list = state.downloadableLangs.length ? state.downloadableLangs : ["deu", "fra", "spa", "ita", "ukr", "rus", "chi_sim", "chi_tra", "ces", "por", "nld", "lat"];
  for (const code of list) {
    const o = document.createElement("option");
    o.value = code;
    const lbl = tOcrLang(code);
    o.textContent = installed.has(code) ? `✓ ${lbl} ${t("dl_installed_suffix")}` : lbl;
    sel.appendChild(o);
  }
  document.getElementById("dl-lang-status").textContent = t("dl_modal_offline");
  document.getElementById("lang-modal").classList.add("open");
}

function closeLangModal() {
  document.getElementById("lang-modal").classList.remove("open");
}

async function downloadSelectedLang() {
  const code = document.getElementById("dl-lang-sel").value;
  const st = document.getElementById("dl-lang-status");
  const btn = document.getElementById("btn-dl-lang-go");
  if (!code) return;
  btn.disabled = true;
  st.textContent = t("dl_downloading", {code});
  try {
    const r = await api("/api/lang/download", {code});
    if (r.ok) {
      st.textContent = t("dl_downloaded", {code});
      if (r.languages) {
        populateLanguages(r.languages);
        document.getElementById("ocr-lang").value = code;
        refreshHexCards();
      }
    } else {
      st.textContent = "❌ " + (r.error || t("dl_err_default"));
    }
  } catch (e) {
    st.textContent = t("dl_err_net");
  } finally {
    btn.disabled = false;
  }
}

function applyTranslatorBadge(tr) {
  state.translatorStatus = tr;
  const led = document.getElementById("top-translator-led");
  const txt = document.getElementById("top-translator-txt");
  if (!led || !txt) return;
  if (tr && tr.found) {
    led.className = "led gold";
    txt.textContent = tr.aiocr_found ? t("top_translator_ready_both") : t("top_translator_ready");
  } else if (tr) {
    led.className = "led";
    txt.textContent = t("top_translator_missing");
  } else {
    led.className = "led";
    txt.textContent = t("top_translator_checking");
  }
}

async function launchTranslatorApp() {
  const r = await api("/api/translator/launch", {});
  if (r.ok) {
    const cnt = (r.files || []).length;
    addLog(
      cnt ? t("log_tr_launched_files", {n: cnt}) : t("log_tr_launched"),
      "log-info"
    );
  } else {
    addLog("⚠️ " + (r.error || t("log_tr_missing")), "log-warn");
  }
}

(async function init() {
  const boot = await api("/api/init");
  if (boot.ui_packs) state.uiPacks = boot.ui_packs;
  if (boot.lang_labels) state.langLabels = boot.lang_labels;
  if (boot.downloadable_langs) state.downloadableLangs = boot.downloadable_langs;
  if (boot.languages && boot.languages.length) state.installedLanguages = boot.languages;
  if (boot.translator) state.translatorStatus = boot.translator;
  if (boot.queue) state.queue = boot.queue;

  let chosenLang = boot.ui_lang || "pl";
  try {
    const savedLocal = localStorage.getItem("ac_book_reader_ui_lang");
    if (savedLocal && SUPPORTED_UI_LANGS.includes(savedLocal) && !boot.ui_lang_saved) {
      chosenLang = savedLocal;
    }
  } catch (e) {}
  await setUiLanguage(chosenLang, true);

  addLog(t("log_boot_ready"), "log-info");
  await refreshPoliticoStatus();
  setInterval(pollStatus, 700);
})();
</script>
</body>
</html>
"""
