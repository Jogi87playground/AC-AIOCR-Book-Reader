# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
AC AIOCR Book Reader v2.2 — Most do edycji i dalszego tłumaczenia książek (AC PRO - Hybrid AI Book Translator
oraz wbudowany AIOCR Translator), katalog języków Tesseract OCR i offline'owy słownik podpowiedzi PL (z AIOCR v2.12).

Moduł używa wyłącznie biblioteki standardowej Pythona (0 dodatkowych zależności w pliku .exe).
"""

from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from komunikaty import kom

# ============================================================ MAPOWANIE JĘZYKÓW TESSERACT <-> ISO 639-1
TESS_TO_ISO: dict[str, str] = {
    "pol": "pl",
    "eng": "en",
    "deu": "de",
    "fra": "fr",
    "spa": "es",
    "ita": "it",
    "por": "pt",
    "nld": "nl",
    "ces": "cs",
    "slk": "sk",
    "ukr": "uk",
    "rus": "ru",
    "swe": "sv",
    "nor": "no",
    "dan": "da",
    "fin": "fi",
    "hun": "hu",
    "ron": "ro",
    "bul": "bg",
    "hrv": "hr",
    "srp": "sr",
    "slv": "sl",
    "lit": "lt",
    "lav": "lv",
    "est": "et",
    "ell": "el",
    "tur": "tr",
    "lat": "la",
    "ara": "ar",
    "heb": "he",
    "chi_sim": "zh",
    "chi_tra": "zh-TW",
    "jpn": "ja",
    "kor": "ko",
}

LANGUAGE_LABELS: dict[str, str] = {
    "pol": "Polski (pol)",
    "eng": "Angielski (eng)",
    "pol+eng": "Polski + Angielski (pol+eng)",
    "deu": "Niemiecki (deu)",
    "fra": "Francuski (fra)",
    "spa": "Hiszpański (spa)",
    "ita": "Włoski (ita)",
    "ukr": "Ukraiński (ukr)",
    "rus": "Rosyjski (rus)",
    "ces": "Czeski (ces)",
    "slk": "Słowacki (slk)",
    "por": "Portugalski (por)",
    "nld": "Niderlandzki (nld)",
    "swe": "Szwedzki (swe)",
    "hun": "Węgierski (hun)",
    "ron": "Rumuński (ron)",
    "lit": "Litewski (lit)",
    "lat": "Łacina (lat)",
    "tur": "Turecki (tur)",
    "ell": "Grecki (ell)",
    "ara": "Arabski (ara)",
    "chi_sim": "Chiński uproszczony (chi_sim)",
    "chi_tra": "Chiński tradycyjny (chi_tra)",
    "jpn": "Japoński (jpn)",
    "kor": "Koreański (kor)",
}

# Oficjalne repozytorium tessdata_fast (licencja Apache-2.0) — pobieranie wyłącznie na wyraźne żądanie użytkownika
TESSDATA_FAST_BASE_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main"
DOWNLOADABLE_LANGS: tuple[str, ...] = (
    "pol",
    "eng",
    "deu",
    "fra",
    "spa",
    "ita",
    "ukr",
    "rus",
    "ces",
    "slk",
    "por",
    "nld",
    "swe",
    "hun",
    "ron",
    "lit",
    "lat",
    "tur",
    "ell",
    "ara",
    "chi_sim",
    "chi_tra",
    "jpn",
    "kor",
)


def lang_to_iso(tess_lang: str) -> str:
    """Zamienia kod języka Tesseract ('pol', 'eng', 'deu+eng') na kod ISO 639-1 ('pl', 'en', 'de')."""
    primary = (tess_lang or "pol").split("+", 1)[0].strip().lower()
    if not primary:
        return "pl"
    return TESS_TO_ISO.get(primary, primary[:2])


def language_display_name(code: str) -> str:
    c = (code or "").strip()
    if c in LANGUAGE_LABELS:
        return LANGUAGE_LABELS[c]
    if "+" in c:
        parts = [p.strip() for p in c.split("+") if p.strip()]
        names = [LANGUAGE_LABELS.get(p, p).split(" (", 1)[0] for p in parts]
        return f"{' + '.join(names)} ({c})"
    return f"{c}"


def download_tessdata_lang(
    code: str,
    target_dir: str | Path,
    *,
    base_url: str = TESSDATA_FAST_BASE_URL,
    timeout_sec: float = 45.0,
) -> Path:
    """
    Pobiera pojedynczy plik <kod>.traineddata (Apache-2.0) do folderu tessdata.
    Używane wyłącznie na życzenie użytkownika (przycisk w GUI lub flaga --pobierz-jezyk).
    """
    clean = re.sub(r"[^a-z_]", "", (code or "").strip().lower())
    if not clean or clean not in DOWNLOADABLE_LANGS:
        raise ValueError(kom("Nieobsługiwany kod języka do pobrania: {code}. Dostępne: {codes}", code=repr(code), codes=", ".join(DOWNLOADABLE_LANGS)))

    dest_dir = Path(target_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_file = dest_dir / f"{clean}.traineddata"
    url = f"{base_url.rstrip('/')}/{clean}.traineddata"

    req = urllib.request.Request(url, headers={"User-Agent": "AC-AIOCR-Book-Reader/2.2"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(kom("Nie udało się pobrać słownika {code}.traineddata: {exc}", code=clean, exc=exc)) from exc

    if len(data) < 64_000:
        raise RuntimeError(kom("Pobrany plik {code}.traineddata jest niekompletny ({n} B).", code=clean, n=len(data)))

    fd, tmp_str = tempfile.mkstemp(prefix=f"_{clean}_", suffix=".tmp", dir=str(dest_dir))
    tmp_path = Path(tmp_str)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, dest_file)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
    return dest_file


# ============================================================ WYKRYWANIE AC PRO - HYBRID AI BOOK TRANSLATOR & AIOCR
TRANSLATOR_FOLDER_NAMES: tuple[str, ...] = (
    "AC PRO Hybrid AI Book Translator",
    "AC PRO - Hybrid AI Book Translator",
    "Aquarius Codex PRO",
    "Aquarius Codex Pro",
    "Hybrid AI Book Translator",
)

AIOCR_STANDALONE_NAMES: tuple[str, ...] = (
    "AIOCR Translator",
    "Aquarius Codex AIOCR",
    "AIOCR",
)


def _here_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _is_pro_translator_dir(p: Path) -> bool:
    if not p.is_dir():
        return False
    return (
        (p / "gui_launcher.py").is_file()
        or (p / "aquarius_translator.py").is_file()
        or (p / "AC PRO - Hybrid AI Book Translator.exe").is_file()
        or (p / "AC PRO - Hybrid AI Book Translator.vbs").is_file()
    )


def _is_aiocr_translator_dir(p: Path) -> bool:
    if not p.is_dir():
        return False
    return (p / "aiocr_api.py").is_file() or (p / "aiocr_translate.py").is_file()


def find_translator_dir(custom_path: str | Path | None = None) -> Path | None:
    """Szuka instalacji AC PRO - Hybrid AI Book Translator obok Book Readera lub ze zmiennej środowiskowej."""
    candidates: list[Path] = []
    if custom_path:
        candidates.append(Path(custom_path))
    for env_key in ("AQUARIUS_PRO_DIR", "ACX_PRO_DIR"):
        if val := os.environ.get(env_key, "").strip():
            candidates.append(Path(val))

    here = _here_dir()
    roots = [here, here.parent, here.parent.parent, Path(__file__).resolve().parent.parent]
    for r in roots:
        if _is_pro_translator_dir(r) and r.resolve() != here.resolve():
            candidates.append(r)
        for name in TRANSLATOR_FOLDER_NAMES:
            candidates.append(r / name)

    seen: set[Path] = set()
    for c in candidates:
        try:
            rc = c.resolve()
        except OSError:
            continue
        if rc in seen or rc == here.resolve():
            continue
        seen.add(rc)
        if _is_pro_translator_dir(rc):
            return rc
    return None


def find_aiocr_translator_dir(custom_pro_path: str | Path | None = None) -> Path | None:
    """Szuka modułu AIOCR Translator (wbudowanego w AC PRO v2.2.0+ lub sąsiedniego)."""
    candidates: list[Path] = []
    for env_key in ("AQUARIUS_AIOCR_DIR", "AIOCR_DIR"):
        if val := os.environ.get(env_key, "").strip():
            candidates.append(Path(val))

    pro_dir = find_translator_dir(custom_pro_path)
    if pro_dir is not None:
        candidates.append(pro_dir / "AIOCR Translator")

    here = _here_dir()
    for r in (here, here.parent, here.parent.parent):
        for name in AIOCR_STANDALONE_NAMES:
            candidates.append(r / name)

    seen: set[Path] = set()
    for c in candidates:
        try:
            rc = c.resolve()
        except OSError:
            continue
        if rc in seen or rc == here.resolve():
            continue
        seen.add(rc)
        if _is_aiocr_translator_dir(rc):
            return rc
    return None


def _resolve_pro_launcher(pro_dir: Path) -> tuple[list[str], str] | None:
    """Zwraca komendę uruchomienia GUI AC PRO - Hybrid AI Book Translator (obsługującą przekazanie ścieżek plików)."""
    for py_rel in ("python\\pythonw.exe", "venv\\Scripts\\pythonw.exe", ".venv\\Scripts\\pythonw.exe",
                   "python\\python.exe", "venv\\Scripts\\python.exe", ".venv\\Scripts\\python.exe"):
        py_bin = pro_dir / py_rel
        gui_py = pro_dir / "gui_launcher.py"
        if py_bin.is_file() and gui_py.is_file():
            return [str(py_bin), str(gui_py)], str(gui_py)

    for exe_name in (
        "AC PRO - Hybrid AI Book Translator.exe",
        "AC PRO - Hybrid AI Book Translator.vbs",
        "AC PRO - Hybrid AI Book Translator GUI.bat",
        "START.bat",
    ):
        cand = pro_dir / exe_name
        if cand.is_file():
            if cand.suffix.lower() == ".vbs":
                return ["wscript.exe", str(cand)], str(cand)
            if cand.suffix.lower() == ".bat":
                return ["cmd.exe", "/c", str(cand)], str(cand)
            return [str(cand)], str(cand)

    gui_py = pro_dir / "gui_launcher.py"
    if gui_py.is_file():
        return [sys.executable, str(gui_py)], str(gui_py)
    return None


def translator_status(custom_path: str | Path | None = None) -> dict[str, Any]:
    """Zwraca status integracji z AC PRO - Hybrid AI Book Translator, AIOCR Translator i słownikiem PL."""
    pro_dir = find_translator_dir(custom_path)
    aiocr_dir = find_aiocr_translator_dir(pro_dir or custom_path)
    spell = get_polish_spellchecker()
    launcher_info = _resolve_pro_launcher(pro_dir) if pro_dir else None
    return {
        "found": pro_dir is not None and launcher_info is not None,
        "dir": str(pro_dir) if pro_dir else "",
        "launcher": launcher_info[1] if launcher_info else "",
        "aiocr_found": aiocr_dir is not None,
        "aiocr_dir": str(aiocr_dir) if aiocr_dir else "",
        "spell_available": spell.available,
        "spell_backend": spell.backend,
    }


def pick_best_files_for_translation(written_files: dict[str, str] | list[str]) -> list[str]:
    """
    Wybiera najlepszy wygenerowany plik do dalszego tłumaczenia książki w AC PRO - Hybrid AI Book Translator:
    1) EPUB 3 (.epub) — czysty tekst bez żywej paginy, ze sklejonymi akapitami, rozdziałami TOC i wyodrębnionymi ilustracjami,
    2) PDF Czytelny (*_czytelny.pdf) lub PDF Przeszukiwalny (*_przeszukiwalny.pdf), gdy EPUB nie był wybrany.
    """
    if isinstance(written_files, dict):
        for key in ("epub", "przeszukiwalny", "czytelny"):
            p = written_files.get(key)
            if p and os.path.isfile(p):
                return [os.path.abspath(p)]
        return [os.path.abspath(v) for v in written_files.values() if v and os.path.isfile(v)]
    return [os.path.abspath(p) for p in written_files if p and os.path.isfile(p)]


def launch_book_translator(
    files: list[str] | None = None,
    custom_path: str | Path | None = None,
) -> dict[str, Any]:
    """Uruchamia AC PRO - Hybrid AI Book Translator i automatycznie ładuje wskazane pliki (.epub / .pdf) do kolejki."""
    pro_dir = find_translator_dir(custom_path)
    if pro_dir is None:
        return {
            "ok": False,
            "error": kom("Nie znaleziono folderu AC PRO - Hybrid AI Book Translator obok programu."),
        }
    launcher = _resolve_pro_launcher(pro_dir)
    if launcher is None:
        return {
            "ok": False,
            "error": kom("W folderze {dir} nie znaleziono pliku startowego gui_launcher.py ani .exe/.vbs.", dir=pro_dir),
        }
    cmd_base, label = launcher
    valid_files = [os.path.abspath(f) for f in (files or []) if f and os.path.isfile(f)]
    cmd = [*cmd_base, *valid_files]
    flags = subprocess.CREATE_NO_WINDOW if (sys.platform == "win32" and cmd[0].lower().endswith(("python.exe", "cmd.exe"))) else 0
    try:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        subprocess.Popen(cmd, cwd=str(pro_dir), env=env, creationflags=flags)
        return {"ok": True, "launched": label, "files": valid_files, "dir": str(pro_dir)}
    except OSError as exc:
        return {"ok": False, "error": kom("Nie udało się uruchomić Tłumacza: {exc}", exc=exc)}


def launch_aiocr_illustrations(
    custom_pro_path: str | Path | None = None,
) -> dict[str, Any]:
    """Otwiera samodzielne okno AIOCR Translator (tłumaczenie napisów na wyodrębnionych ilustracjach)."""
    aiocr_dir = find_aiocr_translator_dir(custom_pro_path)
    if aiocr_dir is None:
        return {"ok": False, "error": kom("Nie znaleziono modułu AIOCR Translator.")}

    pro_dir = aiocr_dir.parent
    gui_script = aiocr_dir / "image_text_GUI.py"
    vbs_launcher = aiocr_dir / "AC AIOCR.vbs"

    cmd: list[str] | None = None
    label = ""
    if gui_script.is_file():
        for py_cand in (
            pro_dir / "venv" / "Scripts" / "pythonw.exe",
            pro_dir / ".venv" / "Scripts" / "pythonw.exe",
            pro_dir / "venv" / "Scripts" / "python.exe",
            aiocr_dir / ".venv" / "Scripts" / "pythonw.exe",
        ):
            if py_cand.is_file():
                cmd = [str(py_cand), str(gui_script)]
                label = str(gui_script)
                break
    if cmd is None and vbs_launcher.is_file() and sys.platform == "win32":
        cmd = ["wscript.exe", str(vbs_launcher)]
        label = str(vbs_launcher)
    if cmd is None and gui_script.is_file():
        cmd = [sys.executable, str(gui_script)]
        label = str(gui_script)
    if cmd is None:
        return {"ok": False, "error": kom("Brak image_text_GUI.py w {dir}.", dir=aiocr_dir)}

    flags = subprocess.CREATE_NO_WINDOW if (sys.platform == "win32" and cmd[0].lower().endswith("python.exe")) else 0
    try:
        subprocess.Popen(cmd, cwd=str(aiocr_dir), creationflags=flags)
        return {"ok": True, "launched": label, "dir": str(aiocr_dir)}
    except OSError as exc:
        return {"ok": False, "error": kom("Nie udało się uruchomić AIOCR Translator: {exc}", exc=exc)}


# ============================================================ OFFLINE'OWY SŁOWNIK POLSKI HUNSPELL (Z AIOCR v2.12.0)
def _pl_dict_candidates() -> list[str]:
    """Szuka lokalnego słownika Hunspell pl_PL (.aff + .dic) w folderze programu, AIOCR Translator lub LibreOffice."""
    here = _here_dir()
    cands: list[str] = []
    if env_d := (os.environ.get("AIOCR_PL_DICT_DIR") or "").strip():
        cands.append(os.path.join(env_d, "pl_PL"))
    cands.append(str(here / "slownik_pl" / "pl_PL"))
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        cands.append(os.path.join(meipass, "slownik_pl", "pl_PL"))
    aiocr_dir = find_aiocr_translator_dir()
    if aiocr_dir is not None:
        cands.append(str(aiocr_dir / "slownik_pl" / "pl_PL"))
    cands.extend([
        r"C:\Program Files\LibreOffice\share\extensions\dict-pl\pl_PL",
        r"C:\Program Files (x86)\LibreOffice\share\extensions\dict-pl\pl_PL",
        "/usr/share/hunspell/pl_PL",
        "/usr/share/myspell/dicts/pl_PL",
    ])
    return cands


class PolishSpellchecker:
    """
    Czysty, lokalny korektor pisowni polskiej Hunspell pl_PL przeniesiony z AIOCR Translator v2.12.0 (Plan 7H.2).
    W Book Readerze służy WYŁĄCZNIE do podpowiadania polskich znaków diakrytycznych i korekty literówek
    w oknie Korekty Słów (nigdy nie zmienia po cichu słów ani kwot w odczycie OCR).
    """

    def __init__(self, dict_base: str | None = None) -> None:
        self.available = False
        self.backend = "none"
        self.dict_base = ""
        self._stems: dict[str, str] = {}
        self._sfx_by_end: dict[str, list[tuple[str, bool, str, re.Pattern[str] | None]]] = {}
        self._pfx_list: list[tuple[str, bool, str, str, re.Pattern[str] | None]] = []
        self._max_sfx = 0
        self._cache: dict[str, bool] = {}

        bases = [dict_base] if dict_base is not None else _pl_dict_candidates()
        chosen = ""
        for b in bases:
            if b and os.path.isfile(b + ".aff") and os.path.isfile(b + ".dic"):
                chosen = b
                break
        if not chosen:
            return
        self.dict_base = chosen
        try:
            self._load_hunspell_files(chosen + ".aff", chosen + ".dic")
            self.available = bool(self._stems)
            if self.available:
                self.backend = "hunspell_native"
        except Exception:
            self.available = False
            self.backend = "none"

    def _load_hunspell_files(self, aff_path: str, dic_path: str) -> None:
        enc = "iso-8859-2"
        with open(aff_path, "rb") as fb:
            head = fb.read(512).decode("ascii", errors="ignore")
        m_enc = re.search(r"^\s*SET\s+([A-Za-z0-9_-]+)", head, re.M)
        if m_enc:
            raw_e = m_enc.group(1).strip().upper()
            enc = "iso-8859-2" if raw_e in ("ISO8859-2", "ISO-8859-2") else raw_e.lower()

        pfx_rules: dict[str, tuple[bool, list[tuple[str, str, re.Pattern[str] | None]]]] = {}
        sfx_by_end: dict[str, list[tuple[str, bool, str, re.Pattern[str] | None]]] = {}
        cur: tuple[str, str, bool] | None = None
        with open(aff_path, encoding=enc, errors="replace") as f:
            for ln in f:
                parts = ln.strip().split()
                if len(parts) == 4 and parts[0] in ("PFX", "SFX") and parts[2] in ("Y", "N") and parts[3].isdigit():
                    cur = (parts[0], parts[1], parts[2] == "Y")
                    if parts[0] == "PFX":
                        pfx_rules[parts[1]] = (parts[2] == "Y", [])
                elif len(parts) >= 5 and parts[0] in ("PFX", "SFX") and cur and parts[1] == cur[1]:
                    kind, flg, cross = cur
                    strip = "" if parts[2] == "0" else parts[2]
                    add = "" if parts[3] == "0" else parts[3]
                    cond = parts[4]
                    if kind == "PFX":
                        rx = None if cond == "." else re.compile("^" + cond)
                        pfx_rules[flg][1].append((strip, add, rx))
                    else:
                        rx = None if cond == "." else re.compile(cond + "$")
                        sfx_by_end.setdefault(add, []).append((flg, cross, strip, rx))

        stems: dict[str, str] = {}
        with open(dic_path, encoding=enc, errors="replace") as f:
            first = f.readline()
            if first and not first.strip().isdigit():
                s0 = first.rstrip("\r\n")
                if s0:
                    w0, fl0 = s0.split("/", 1) if "/" in s0 else (s0, "")
                    stems[w0] = fl0
            for ln in f:
                s = ln.rstrip("\r\n")
                if not s:
                    continue
                w, fl = s.split("/", 1) if "/" in s else (s, "")
                prev = stems.get(w)
                stems[w] = (prev + fl) if prev is not None else fl

        self._stems = stems
        self._sfx_by_end = sfx_by_end
        self._max_sfx = max((len(k) for k in sfx_by_end), default=0)
        self._pfx_list = [
            (flg, cross, strip, add, rx)
            for flg, (cross, rules) in pfx_rules.items()
            for (strip, add, rx) in rules
        ]

    def _check_exact_native(self, word: str) -> bool:
        stems = self._stems
        if word in stems:
            return True
        wl = len(word)
        sfx_by_end = self._sfx_by_end
        max_sfx = self._max_sfx
        for k in range(min(max_sfx, wl) + 1):
            end = word[wl - k :] if k else ""
            for flg, _cross, strip, rx in sfx_by_end.get(end, ()):
                stem = word[: wl - k] + strip
                fl = stems.get(stem)
                if fl is not None and flg in fl and (rx is None or rx.search(stem)):
                    return True
        for pflg, pcross, pstrip, padd, prx in self._pfx_list:
            if padd and not word.startswith(padd):
                continue
            rem = pstrip + word[len(padd) :]
            fl = stems.get(rem)
            if fl is not None and pflg in fl and (prx is None or prx.match(rem)):
                return True
            if pcross:
                rl = len(rem)
                for k in range(min(max_sfx, rl) + 1):
                    end = rem[rl - k :] if k else ""
                    for sflg, scross, sstrip, srx in sfx_by_end.get(end, ()):
                        if not scross:
                            continue
                        stem = rem[: rl - k] + sstrip
                        fl2 = stems.get(stem)
                        if fl2 is not None and pflg in fl2 and sflg in fl2:
                            if (prx is None or prx.match(stem)) and (srx is None or srx.search(stem)):
                                return True
        return False

    def check(self, word: str) -> bool:
        if not self.available:
            return True
        w = (word or "").strip()
        if not w:
            return True
        cached = self._cache.get(w)
        if cached is not None:
            return cached
        wl = w.lower()
        wc = wl.capitalize()
        ok = (
            self._check_exact_native(w)
            or (wl != w and self._check_exact_native(wl))
            or (wc != w and wc != wl and self._check_exact_native(wc))
        )
        if len(self._cache) < 25000:
            self._cache[w] = ok
        return ok

    def suggest(self, word: str, limit: int = 4) -> list[str]:
        """Podpowiedzi dla niepewnych słów OCR (brakujące polskie ogonki + typowe pomyłki OCR 1 znaku)."""
        if not self.available:
            return []
        raw = (word or "").strip()
        if not raw or any(ch.isdigit() for ch in raw):
            return []
        m = re.match(r"^([^\w]*)([\w]+)([^\w]*)$", raw, re.UNICODE)
        if not m:
            return []
        lead, core, tail = m.group(1), m.group(2), m.group(3)
        if len(core) < 3 or self.check(core):
            return []

        is_up = core.isupper()
        is_cap = core[0].isupper() and not is_up
        wl = core.lower()
        out: list[str] = []

        def _fmt(c: str) -> str:
            styled = c.upper() if is_up else (c.capitalize() if is_cap else c)
            return f"{lead}{styled}{tail}"

        diac_map = {
            "a": ("a", "ą"), "ą": ("ą", "a"),
            "c": ("c", "ć"), "ć": ("ć", "c"),
            "e": ("e", "ę"), "ę": ("ę", "e"),
            "l": ("l", "ł"), "ł": ("ł", "l"),
            "n": ("n", "ń"), "ń": ("ń", "n"),
            "o": ("o", "ó"), "ó": ("ó", "o"),
            "s": ("s", "ś"), "ś": ("ś", "s"),
            "z": ("z", "ż", "ź"), "ż": ("ż", "z", "ź"), "ź": ("ź", "z", "ż"),
        }
        pos_idxs = [idx for idx, ch in enumerate(wl) if ch in diac_map]
        opts = [diac_map.get(ch, (ch,)) for ch in wl]
        comb_count = 1
        for o in opts:
            comb_count *= len(o)
        if pos_idxs and comb_count <= 1536:
            for tup in itertools.product(*opts):
                cand = "".join(tup)
                if cand != wl and self.check(cand):
                    fc = _fmt(cand)
                    if fc not in out:
                        out.append(fc)
                    if len(out) >= limit:
                        return out
        elif pos_idxs:
            for idx in pos_idxs:
                for alt in diac_map[wl[idx]]:
                    if alt == wl[idx]:
                        continue
                    cand = wl[:idx] + alt + wl[idx + 1 :]
                    if self.check(cand):
                        fc = _fmt(cand)
                        if fc not in out:
                            out.append(fc)
                        if len(out) >= limit:
                            return out

        if len(wl) <= 15:
            alpha = "aąbcćdeęfghijklłmnńoóprsśtuwyzźż"
            for i in range(len(wl)):
                orig_ch = wl[i]
                for ch in alpha:
                    if ch == orig_ch:
                        continue
                    cand_rep = wl[:i] + ch + wl[i + 1 :]
                    if self.check(cand_rep):
                        fc = _fmt(cand_rep)
                        if fc not in out:
                            out.append(fc)
                        if len(out) >= limit:
                            return out
        return out[:limit]


_SPELL_SINGLETON: PolishSpellchecker | None = None


def get_polish_spellchecker() -> PolishSpellchecker:
    global _SPELL_SINGLETON
    if _SPELL_SINGLETON is None:
        _SPELL_SINGLETON = PolishSpellchecker()
    return _SPELL_SINGLETON


def spell_suggestions_for_word(word: str, limit: int = 4) -> list[str]:
    return get_polish_spellchecker().suggest(word, limit=limit)


# ============================================================ WYKRYWANIE LOKALNEGO SERWERA VLM (Z AIOCR v2.7.6 / v2.13)
ALEX_RESERVED_PORT = 9379


def discover_vlm_endpoints(preferred_url: str = "") -> list[str]:
    """
    Zwraca uporządkowaną listę kandydatów lokalnego serwera OpenAI-compatible (LM Studio / Ollama)
    wg wzorca AIOCR Translator v2.7.6–v2.13.1. Nigdy nie używa portu 9379 (zarezerwowanego dla AC Alex).
    """
    raw_cands: list[str] = []
    if preferred_url:
        raw_cands.append(preferred_url.strip())
    if env_u := os.environ.get("AQUARIUS_AIOCR_API_URL", "").strip():
        raw_cands.append(env_u)
    if extra_u := os.environ.get("AQUARIUS_AIOCR_EXTRA_URLS", "").strip():
        raw_cands.extend(x.strip() for x in re.split(r"[,;]", extra_u) if x.strip())

    # Opcjonalny plik aiocr_local.json obok Book Readera lub w AIOCR Translator
    for folder in (_here_dir(), find_aiocr_translator_dir()):
        if folder is None:
            continue
        local_cfg = Path(folder) / "aiocr_local.json"
        if local_cfg.is_file():
            try:
                d = json.loads(local_cfg.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    if u := str(d.get("api_url") or "").strip():
                        raw_cands.append(u)
                    for u in d.get("extra_urls") or ():
                        if str(u).strip():
                            raw_cands.append(str(u).strip())
            except Exception:
                pass

    raw_cands.extend(["http://127.0.0.1:1234/v1", "http://localhost:1234/v1"])

    out: list[str] = []
    for u in raw_cands:
        clean = u.rstrip("/")
        if not clean:
            continue
        # Ochrona portu 9379 (AC Alex — zgodnie z AGENTS.md AIOCR v2.13)
        if f":{ALEX_RESERVED_PORT}" in clean:
            continue
        if clean not in out:
            out.append(clean)
    return out
