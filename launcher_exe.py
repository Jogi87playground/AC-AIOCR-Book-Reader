# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""
Punkt wejscia dla samodzielnego, lekkiego pliku AC_AIOCR_Book_Reader.exe oraz uruchomienia zrodlowego.

Tryby pracy:
  1. Dwuklik na AC_AIOCR_Book_Reader.exe (bez argumentow) albo przeciagniecie plikow na ikone .exe:
     otwiera futurystyczny interfejs HUD w stylu Aquarius Codex Pro (z zaladowanymi plikami!).
  2. Flagi CLI (--cli, --formaty, --wynik, --ksiazka, --jezyk, --politico-json, --help):
     dziala jako wsadowy program konsolowy / most JSON dla Aquarius Codex Politico.
"""

from __future__ import annotations

import io
import multiprocessing
import sys


CLI_FLAGS = {
    "-h",
    "--help",
    "--cli",
    "--wynik",
    "--jezyk",
    "--pobierz-jezyk",
    "--formaty",
    "--ksiazka",
    "--do-tlumaczenia",
    "--ulepsz",
    "--bez-zoltych",
    "--tylko-pewne-liczby",
    "--okladka",
    "--politico-json",
    "--silnik2-test",
}


def _ensure_cli_stdio() -> None:
    """W trybie --windowed podlacza konsole rodzica (CMD/PowerShell) lub bezpieczny bufor, gdy sys.stdout jest None."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    if sys.platform == "win32":
        try:
            import ctypes

            if ctypes.windll.kernel32.AttachConsole(-1):
                if sys.stdout is None:
                    sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")  # noqa: SIM115
                if sys.stderr is None:
                    sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace")  # noqa: SIM115
        except OSError:
            pass
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--gui"] or not any(a.split("=", 1)[0] in CLI_FLAGS for a in args):
        clean_paths = [a for a in args if a != "--gui"]
        from gui_pro import run_gui

        return run_gui(clean_paths)

    _ensure_cli_stdio()
    if "--silnik2-test" in args:
        import drugi_silnik as ds

        print(ds.status())
        return 0 if ds.available() else 3
    cli_args = [a for a in args if a != "--cli"]
    import book_reader as br

    return br.main(cli_args)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
