# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Michał Chałupczak (@jogin87)
# Kod źródłowy / Source: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
"""Pobiera drugi silnik OCR do folderu silnik2. Potrzebny jest internet, tylko ten jeden raz. Dokumenty nigdzie nie sa wysylane."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE / "silnik2"
MODEL = "PP-OCRv6_rec_small.onnx"
MODEL_SHA256 = "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884"
RAPIDOCR = "rapidocr==3.10.1"  # Apache 2.0, bierzemy z niego tylko plik modelu
ONNXRUNTIME = "onnxruntime==1.32.0"  # MIT


def works() -> bool:
    code = "import sys; sys.path.insert(0, sys.argv[1]); import drugi_silnik as d; print(d.status()); sys.exit(0 if d.available() else 1)"
    return subprocess.run([sys.executable, "-c", code, str(HERE)], cwd=HERE, check=False).returncode == 0


def main() -> int:
    stamp = TARGET / "wersja.txt"
    wanted = f"{ONNXRUNTIME} {MODEL_SHA256} python{sys.version_info.major}.{sys.version_info.minor}"
    if stamp.is_file() and stamp.read_text(encoding="utf-8").strip() == wanted and works():
        print("Drugi silnik jest juz przygotowany.")
        return 0
    print("Pobieram drugi silnik OCR...")
    pip = [sys.executable, "-m", "pip", "--disable-pip-version-check", "-q"]
    with tempfile.TemporaryDirectory() as tmp:
        new = Path(tmp) / "silnik2"
        subprocess.run([*pip, "download", "--no-deps", "-d", tmp, RAPIDOCR], check=True)
        wheel = next(Path(tmp).glob("rapidocr-*.whl"))
        new.mkdir()
        with zipfile.ZipFile(wheel) as zf:
            data = zf.read(f"rapidocr/models/{MODEL}")
        if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
            print("Pobrany model ma inna sume kontrolna, niz powinien. Nie uzywam go.")
            return 1
        (new / MODEL).write_bytes(data)
        subprocess.run([*pip, "install", "--no-deps", "--target", str(new / "lib"), ONNXRUNTIME], check=True)
        for extra in ("tools", "transformers", "quantization", "datasets", "backend"):  # niepotrzebne do samego czytania
            shutil.rmtree(new / "lib" / "onnxruntime" / extra, ignore_errors=True)
        (new / "wersja.txt").write_text(wanted, encoding="utf-8")
        if TARGET.exists():
            shutil.rmtree(TARGET)
        shutil.copytree(new, TARGET)
    return 0 if works() else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (subprocess.CalledProcessError, OSError, StopIteration, KeyError) as exc:
        print(f"Nie udalo sie: {exc}")
        raise SystemExit(1) from exc
