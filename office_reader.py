# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
AC AIOCR Book Reader v2.0 — Odczyt dokumentow biurowych (.doc, .docx, .rtf, .xls, .xlsx) bez OCR (Prompt 7).

Zasady:
  1. Rozpoznawanie rzeczywistego formatu po pierwszych bajtach (czesc plikow .doc w BIP to tak naprawde RTF, HTML/XML albo .docx!).
  2. Pliki .docx, .xlsx, RTF oraz HTML/XML sa odczytywane natychmiast natywnym parserem w bibliotece standardowej Pythona.
  3. Stare binarne pliki OLE2 (.doc, .xls) sa konwertowane w katalogu tymczasowym (oryginal nietkniety, limit 60 s):
     - najpierw przez LibreOffice (soffice --headless --convert-to),
     - a gdy go brak — przez zainstalowany Microsoft Word / Excel przez COM (bez makr: AutomationSecurity=3, tylko do odczytu),
     - bez zadnego z nich: czytelny wyjatek ReaderError.
  4. Udostepnia funkcje office_text(path) -> str dla Aquarius Codex Politico.
"""

from __future__ import annotations

from html.parser import HTMLParser
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

from komunikaty import kom

OFFICE_EXTS = (".doc", ".docx", ".rtf", ".xls", ".xlsx")
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _reader_error(msg: str, *, no_converter: bool = False) -> RuntimeError:
    import book_reader as br

    exc = br.ReaderError(msg)
    exc.no_converter = no_converter  # type: ignore[attr-defined]  # brak LibreOffice / MS Office na tym komputerze
    return exc


def find_soffice() -> str | None:
    """Szuka LibreOffice (soffice.exe) w PATH oraz standardowych katalogach Windows."""
    candidates = [
        shutil.which("soffice") or "",
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def sniff_office_format(path: str | Path) -> str:
    """Rozpoznaje prawdziwy format pliku biurowego po pierwszych bajtach (niezaleznie od rozszerzenia .doc/.xls)."""
    p = Path(path)
    if not p.is_file():
        raise _reader_error(kom("Plik nie istnieje: {path}", path=p))
    try:
        with p.open("rb") as fh:
            head = fh.read(2048)
    except OSError as exc:
        raise _reader_error(kom("Nie mogę odczytać pliku {name}: {exc}", name=p.name, exc=exc)) from exc

    if not head:
        return "empty"

    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(p, "r") as zf:
                names = set(zf.namelist())
                if "word/document.xml" in names:
                    return "docx"
                if "xl/workbook.xml" in names:
                    return "xlsx"
                if "content.xml" in names:
                    return "odf"
        except zipfile.BadZipFile:
            pass

    trimmed = head.lstrip(b"\xef\xbb\xbf\xff\xfe\xfe\xff \t\r\n")
    if trimmed.startswith(b"{\\rtf"):
        return "rtf"

    low = trimmed[:512].lower()
    if (
        low.startswith((b"<!doctype html", b"<html", b"<head", b"<body", b"<meta", b"<table", b"<div", b"<p>"))
        or (low.startswith(b"<?xml") and (b"word" in low or b"workbook" in low or b"office" in low))
        or b"<w:worddocument" in low
    ):
        return "html_xml"

    if head.startswith(_OLE2_MAGIC):
        ext = p.suffix.lower()
        if ext == ".xls":
            return "ole_xls"
        if ext == ".doc":
            return "ole_doc"
        # Gdy brak rozszerzenia — sprawdzamy nazwy strumieni w pliku OLE2
        raw_chunk = p.read_bytes()[:65536]
        if b"W\x00o\x00r\x00k\x00b\x00o\x00o\x00k" in raw_chunk or b"B\x00o\x00o\x00k" in raw_chunk:
            return "ole_xls"
        return "ole_doc"

    if b"\x00" not in head[:512]:
        return "plain"

    raise _reader_error(kom("Nieznany lub uszkodzony format pliku biurowego: {name}", name=p.name))


# ============================================================ PARSERY NATYWNE (0 ZALEZNOSCI, <10 MS)
def _parse_docx(path: Path) -> str:
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    blocks: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    body = root.find("w:body", ns)
    if body is None:
        return ""

    def para_text(p_el: ET.Element) -> str:
        parts: list[str] = []
        for node in p_el.iter():
            tag = node.tag.rsplit("}", 1)[-1]
            if tag == "t" and node.text:
                parts.append(node.text)
            elif tag == "tab":
                parts.append("    ")
            elif tag in ("br", "cr"):
                parts.append("\n")
        return "".join(parts).strip()

    for child in body:
        ctag = child.tag.rsplit("}", 1)[-1]
        if ctag == "p":
            txt = para_text(child)
            if txt:
                blocks.append(txt)
        elif ctag == "tbl":
            t_rows: list[str] = []
            for tr in child.findall(".//w:tr", ns):
                cells: list[str] = []
                for tc in tr.findall("./w:tc", ns):
                    c_paras = [para_text(p) for p in tc.findall(".//w:p", ns)]
                    cells.append(" ".join(x for x in c_paras if x))
                if any(cells):
                    t_rows.append("    ".join(cells).rstrip())
            if t_rows:
                blocks.append("\n".join(t_rows))
    return "\n\n".join(blocks).strip()


def _col_letters_to_idx(cell_ref: str) -> int:
    idx = 0
    for ch in cell_ref:
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
        elif "a" <= ch <= "z":
            idx = idx * 26 + (ord(ch) - ord("a") + 1)
        else:
            break
    return max(0, idx - 1)


def _parse_xlsx(path: Path) -> str:
    with zipfile.ZipFile(path, "r") as zf:
        names = set(zf.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.rsplit("}", 1)[-1] == "si":
                    txt = "".join((t.text or "") for t in si.iter() if t.tag.rsplit("}", 1)[-1] == "t")
                    shared.append(txt)

        sheet_files = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        sheets_out: list[str] = []
        for s_file in sheet_files:
            s_root = ET.fromstring(zf.read(s_file))
            rows_txt: list[str] = []
            for row_el in s_root.iter():
                if row_el.tag.rsplit("}", 1)[-1] != "row":
                    continue
                row_cells: dict[int, str] = {}
                next_col = 0
                for c_el in row_el:
                    if c_el.tag.rsplit("}", 1)[-1] != "c":
                        continue
                    ref = c_el.attrib.get("r", "")
                    col_i = _col_letters_to_idx(ref) if ref else next_col
                    next_col = col_i + 1
                    c_type = c_el.attrib.get("t", "")
                    val_txt = ""
                    if c_type == "inlineStr":
                        val_txt = "".join((t.text or "") for t in c_el.iter() if t.tag.rsplit("}", 1)[-1] == "t")
                    else:
                        v_el = next((ch for ch in c_el if ch.tag.rsplit("}", 1)[-1] == "v"), None)
                        raw_v = (v_el.text or "") if v_el is not None else ""
                        if c_type == "s" and raw_v.isdigit():
                            s_idx = int(raw_v)
                            val_txt = shared[s_idx] if 0 <= s_idx < len(shared) else raw_v
                        else:
                            val_txt = raw_v
                    row_cells[col_i] = val_txt.strip()
                if any(row_cells.values()):
                    max_c = max(row_cells)
                    ordered = [row_cells.get(i, "") for i in range(max_c + 1)]
                    rows_txt.append("    ".join(ordered).rstrip())
            if rows_txt:
                sheets_out.append("\n".join(rows_txt))
    return "\n\n".join(sheets_out).strip()


class _HTMLTableTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_cell = False
        self._cur_cell: list[str] = []
        self._cur_row: list[str] = []
        self.lines: list[str] = []
        self._cur_para: list[str] = []

    def _flush_para(self) -> None:
        txt = re.sub(r"[ \t]+", " ", "".join(self._cur_para)).strip()
        if txt:
            self.lines.append(txt)
        self._cur_para.clear()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("style", "script", "head", "xml"):
            self._skip_depth += 1
        elif t in ("td", "th"):
            self._flush_para()
            self._in_cell = True
            self._cur_cell.clear()
        elif t == "br":
            (self._cur_cell if self._in_cell else self._cur_para).append(" ")
        elif t in ("p", "div", "h1", "h2", "h3", "h4", "li") and not self._in_cell:
            self._flush_para()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("style", "script", "head", "xml") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t in ("td", "th") and self._in_cell:
            cell_txt = re.sub(r"\s+", " ", "".join(self._cur_cell)).strip()
            self._cur_row.append(cell_txt)
            self._cur_cell.clear()
            self._in_cell = False
        elif t == "tr":
            if any(self._cur_row):
                self.lines.append("    ".join(self._cur_row).rstrip())
            self._cur_row.clear()
        elif t in ("p", "div", "h1", "h2", "h3", "h4", "li") and not self._in_cell:
            self._flush_para()

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        (self._cur_cell if self._in_cell else self._cur_para).append(data)


def _parse_html_or_xml(path: Path) -> str:
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp1250", "iso-8859-2", "latin1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return ""
    parser = _HTMLTableTextParser()
    parser.feed(text)
    parser._flush_para()
    return "\n".join(parser.lines).strip()


def _parse_rtf_native(path: Path) -> str:
    """Dekoder RTF ze wsparciem polskich znakow Windows-1250 (\\'xx) oraz Unicode (\\uN)."""
    data = path.read_bytes().decode("latin1", errors="ignore")
    out: list[str] = []
    stack: list[tuple[int, bool]] = []
    uc_skip = 1
    ignorable = False
    skip_groups = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer"}

    i, n = 0, len(data)
    skip_chars = 0
    while i < n:
        ch = data[i]
        if ch == "{":
            stack.append((uc_skip, ignorable))
            if data[i + 1 : i + 3] == "\\*":
                ignorable = True
                i += 3
                continue
            i += 1
            continue
        if ch == "}":
            if stack:
                uc_skip, ignorable = stack.pop()
            i += 1
            continue
        if ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = data[i]
            if nxt in ("\\", "{", "}"):
                if not ignorable and skip_chars == 0:
                    out.append(nxt)
                elif skip_chars > 0:
                    skip_chars -= 1
                i += 1
                continue
            if nxt == "'":
                hex_code = data[i + 1 : i + 3]
                i += 3
                if skip_chars > 0:
                    skip_chars -= 1
                    continue
                if not ignorable and len(hex_code) == 2:
                    try:
                        out.append(bytes.fromhex(hex_code).decode("cp1250", errors="replace"))
                    except ValueError:
                        pass
                continue
            if nxt in ("\r", "\n"):
                if not ignorable:
                    out.append("\n")
                i += 1
                continue
            m = re.match(r"([a-zA-Z]+)(-?\d+)? ?", data[i:])
            if m:
                word, arg = m.group(1), m.group(2)
                i += m.end()
                if word in skip_groups:
                    ignorable = True
                elif word == "uc" and arg is not None:
                    uc_skip = max(0, int(arg))
                elif word == "u" and arg is not None:
                    if not ignorable:
                        code = int(arg)
                        if code < 0:
                            code += 65536
                        out.append(chr(code))
                        skip_chars = uc_skip
                elif not ignorable:
                    if word in ("par", "line", "row"):
                        out.append("\n")
                    elif word in ("tab", "cell"):
                        out.append("    ")
                    elif word == "emdash":
                        out.append("—")
                    elif word == "endash":
                        out.append("–")
                continue
            i += 1
            continue

        if ch in ("\r", "\n"):
            i += 1
            continue
        if skip_chars > 0:
            skip_chars -= 1
        elif not ignorable:
            out.append(ch)
        i += 1

    txt = "".join(out)
    lines = [re.sub(r"[ \t]{5,}", "    ", ln).strip() for ln in txt.splitlines()]
    return "\n".join(ln for ln in lines if ln).strip()


# ============================================================ KONWERSJA LIBREOFFICE / COM (DLA STARYCH OLE2 .DOC / .XLS)
def _convert_via_soffice(src: Path, target_ext: str, timeout_sec: int = 60) -> str | None:
    soffice = find_soffice()
    if not soffice:
        return None
    with tempfile.TemporaryDirectory(prefix="aiocr_lo_") as tmp_str:
        tmp_dir = Path(tmp_str)
        # Kopiujemy oryginal do katalogu tymczasowego, aby nigdy nie dotknac pliku zrodlowego
        work_in = tmp_dir / f"input{src.suffix.lower() or '.doc'}"
        shutil.copy2(src, work_in)
        profile_uri = (tmp_dir / "lo_profile").as_uri()
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            subprocess.run(
                [
                    soffice,
                    f"-env:UserInstallation={profile_uri}",
                    "--headless",
                    "--norestore",
                    "--nolockcheck",
                    "--nodefault",
                    "--nofirststartwizard",
                    "--convert-to",
                    target_ext,
                    "--outdir",
                    str(tmp_dir),
                    str(work_in),
                ],
                capture_output=True,
                timeout=timeout_sec,
                creationflags=flags,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise _reader_error(kom("Przekroczono limit {s} s podczas konwersji pliku {name} w LibreOffice.", s=timeout_sec, name=src.name)) from exc

        out_file = tmp_dir / f"input.{target_ext}"
        if not out_file.is_file():
            return None
        if target_ext == "docx":
            return _parse_docx(out_file)
        if target_ext == "xlsx":
            return _parse_xlsx(out_file)
        return out_file.read_text(encoding="utf-8", errors="replace").strip()


def _convert_via_ms_com(src: Path, kind: str, timeout_sec: int = 60) -> str | None:
    """Awaryjna konwersja przez zainstalowany MS Word / Excel COM (tylko do odczytu, bez makr: AutomationSecurity=3)."""
    if sys.platform != "win32":
        return None
    with tempfile.TemporaryDirectory(prefix="aiocr_com_") as tmp_str:
        tmp_dir = Path(tmp_str)
        work_in = tmp_dir / f"input{src.suffix.lower()}"
        shutil.copy2(src, work_in)
        if kind == "ole_xls":
            work_out = tmp_dir / "output.xlsx"
            # 51 = xlOpenXMLWorkbook (.xlsx), AutomationSecurity = 3 (msoAutomationSecurityForceDisable)
            ps_script = (
                "$ErrorActionPreference='Stop'; "
                "$app = New-Object -ComObject Excel.Application; "
                "try { $app.Visible = $false; $app.DisplayAlerts = $false; $app.AutomationSecurity = 3; "
                f"$wb = $app.Workbooks.Open('{str(work_in).replace(chr(39), chr(39)*2)}', 0, $true); "
                f"$wb.SaveAs('{str(work_out).replace(chr(39), chr(39)*2)}', 51); $wb.Close($false) }} "
                "finally { $app.Quit() }"
            )
        else:
            work_out = tmp_dir / "output.docx"
            # 12 = wdFormatXMLDocument (.docx), AutomationSecurity = 3 (ForceDisable macros), ReadOnly = $true
            ps_script = (
                "$ErrorActionPreference='Stop'; "
                "$app = New-Object -ComObject Word.Application; "
                "try { $app.Visible = $false; $app.DisplayAlerts = 0; $app.AutomationSecurity = 3; "
                f"$doc = $app.Documents.Open('{str(work_in).replace(chr(39), chr(39)*2)}', $false, $true, $false); "
                f"$doc.SaveAs([ref]'{str(work_out).replace(chr(39), chr(39)*2)}', [ref]12); $doc.Close($false) }} "
                "finally { $app.Quit() }"
            )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                timeout=timeout_sec,
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise _reader_error(kom("Przekroczono limit {s} s podczas odczytu COM pliku {name}.", s=timeout_sec, name=src.name)) from exc

        if proc.returncode != 0 or not work_out.is_file():
            return None
        return _parse_xlsx(work_out) if kind == "ole_xls" else _parse_docx(work_out)


def office_text(path: str | Path, *, timeout_sec: int = 60) -> str:
    """
    Zwraca czysty tekst (z zachowaniem kolumn tabel oddzielonych 4 spacjami) z plikow
    .doc, .docx, .rtf, .xls, .xlsx — bez OCR i bez modyfikacji oryginalu.
    """
    src = Path(path)
    kind = sniff_office_format(src)
    if kind == "empty":
        return ""
    if kind == "docx":
        return _parse_docx(src)
    if kind == "xlsx":
        return _parse_xlsx(src)
    if kind == "html_xml":
        return _parse_html_or_xml(src)
    if kind == "plain":
        raw = src.read_bytes()
        for enc in ("utf-8-sig", "cp1250", "latin1"):
            try:
                return raw.decode(enc).strip()
            except UnicodeDecodeError:
                continue
        return ""
    if kind == "rtf":
        # Jesli jest LibreOffice, daje idealna obsluge tabel RTF; w przeciwnym razie szybki dekoder natywny
        via_lo = _convert_via_soffice(src, "docx", timeout_sec=timeout_sec)
        if via_lo is not None:
            return via_lo
        return _parse_rtf_native(src)
    if kind == "odf":
        via_lo = _convert_via_soffice(src, "docx", timeout_sec=timeout_sec)
        if via_lo is not None:
            return via_lo
        raise _reader_error(kom("Plik OpenDocument wymaga zainstalowanego programu LibreOffice."), no_converter=True)

    # Stary binarny format OLE2 (.doc lub .xls): 1) LibreOffice -> 2) Word/Excel COM -> 3) czytelny komunikat
    target_ext = "xlsx" if kind == "ole_xls" else "docx"
    via_lo = _convert_via_soffice(src, target_ext, timeout_sec=timeout_sec)
    if via_lo is not None:
        return via_lo

    via_com = _convert_via_ms_com(src, kind, timeout_sec=timeout_sec)
    if via_com is not None:
        return via_com

    raise _reader_error(
        kom(
            "Nie można otworzyć starego pliku binarnego {name}: zainstaluj darmowy pakiet LibreOffice albo Microsoft Office (Word/Excel).",
            name=src.name,
        ),
        no_converter=True,
    )


def office_to_pages(path: str | Path, *, timeout_sec: int = 60) -> list[dict[str, Any]]:
    """Zamienia dokument biurowy na strukture stron Book Readera (ocr=False, wszystkie slowa pewne=1)."""
    import book_reader as br

    txt = office_text(path, timeout_sec=timeout_sec)
    lines = txt.splitlines()
    if not lines:
        return [{"ocr": False, "words": [], "size": (595.0, 842.0), "matrix": [1, 0, 0, 1, 0, 0], "angle": 0}]

    pages: list[dict[str, Any]] = []
    lines_per_page = 46
    for chunk_start in range(0, len(lines), lines_per_page):
        chunk = lines[chunk_start : chunk_start + lines_per_page]
        words: list[list[Any]] = []
        y = 54.0
        for ln in chunk:
            if not ln.strip():
                y += 10.0
                continue
            cols = re.split(r" {4,}|\t", ln.strip())
            x = 54.0
            for c_idx, col_txt in enumerate(cols):
                if c_idx > 0:
                    x = max(x + 28.0, 54.0 + c_idx * 135.0)
                for tok in col_txt.split():
                    w_pt = max(8.0, len(tok) * 5.6)
                    words.append([round(x, 1), round(y, 1), round(x + w_pt, 1), round(y + 11.0, 1), tok, 1])
                    x += w_pt + 4.0
            y += 15.5
        page_dict: dict[str, Any] = {
            "ocr": False,
            "words": words,
            "size": (595.0, max(842.0, y + 40.0)),
            "matrix": [1, 0, 0, 1, 0, 0],
            "angle": 0,
        }
        tables = br.extract_page_tables(words)
        if tables:
            page_dict["tables"] = tables
        pages.append(page_dict)
    return pages
