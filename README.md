# AC AIOCR Book Reader

**[PL](#polski) | [EN](#english) | [RU](#русский) | [中文](#中文)**

Strona / Website: https://www.aquariuscodex.com/aiocr-book-reader/

## Polski

![Okno programu po polsku](docs/screenshots/pl.jpg)

Czyta skany książek i dokumentów (PDF i zdjęcia) i zamienia je na pliki do edycji lub tłumaczenia: Word, EPUB, HTML, Markdown, PDF, TXT i Excel. Odczyt odbywa się na Twoim komputerze, bez chmury. Interfejs jest po polsku, angielsku, rosyjsku i chińsku.

**Gotowy program:** [pobierz z GitHuba](https://github.com/Jogi87playground/AC-AIOCR-Book-Reader/releases/latest) albo z [Chomikuj.pl](https://chomikuj.pl/dev.jogin87/AC+AIOCR+Book+Reader)

**Uruchomienie z kodu (Windows, Python 3.12):** pobierz repozytorium i kliknij dwukrotnie `AC AIOCR Book Reader.bat`. Za pierwszym razem skrypt zainstaluje biblioteki. Słowniki polski i angielski są w folderze `tessdata`.

**Drugi silnik (opcjonalnie):** `Dodaj drugi silnik.bat` pobiera PP-OCRv6, który sprawdza słowa odczytane przez Tesseract.

**Wiersz poleceń:** `python book_reader.py skan.pdf --do-tlumaczenia`

Pełny opis: [CZYTAJ.md](CZYTAJ.md)

## English

![App window in English](docs/screenshots/en.jpg)

Reads scanned books and documents (PDF and images) and turns them into files you can edit or translate: Word, EPUB, HTML, Markdown, PDF, TXT and Excel. Recognition runs on your computer, with no cloud. The interface is in English, Polish, Russian and Chinese.

**Ready-made app:** [download from GitHub](https://github.com/Jogi87playground/AC-AIOCR-Book-Reader/releases/latest) or from [Chomikuj.pl](https://chomikuj.pl/dev.jogin87/AC+AIOCR+Book+Reader)

**Run from source (Windows, Python 3.12):** download the repository and double-click `AC AIOCR Book Reader.bat`. The first run installs the libraries. Polish and English dictionaries are in `tessdata`.

**Second engine (optional):** `Dodaj drugi silnik.bat` downloads PP-OCRv6, which cross-checks the words read by Tesseract.

**Command line:** `python book_reader.py scan.pdf --jezyk eng --do-tlumaczenia`

## Русский

![Окно программы на русском](docs/screenshots/ru.jpg)

Читает сканы книг и документов (PDF и изображения) и превращает их в Word, EPUB, HTML, Markdown, PDF, TXT и Excel. Распознавание идёт на вашем компьютере, без облака. **Запуск (Windows, Python 3.12):** дважды щёлкните `AC AIOCR Book Reader.bat`.

## 中文

![中文界面](docs/screenshots/zh.jpg)

读取扫描的图书和文档（PDF 与图片），转换为 Word、EPUB、HTML、Markdown、PDF、TXT 和 Excel。识别在本机完成，无需云端。**运行（Windows，Python 3.12）：** 双击 `AC AIOCR Book Reader.bat`。

## Testy / Tests

```
pip install -r requirements.txt pytest
python -m pytest -q
```

## Składniki / Third-party components

Szczegóły / Details: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

## Licencja / License

Copyright (C) 2026 Michał Chałupczak (@jogin87)

**PL:** Program jest wolnym oprogramowaniem na licencji **GNU AGPL-3.0** ([LICENSE](LICENSE)). Możesz go używać, zmieniać i rozpowszechniać, także komercyjnie. Jeśli przekazujesz komuś program lub zmienioną wersję albo udostępniasz zmienioną wersję przez sieć, musisz dać odbiorcom kod źródłowy na tej samej licencji. Program jest bez gwarancji.

**EN:** This is free software under the **GNU AGPL-3.0** ([LICENSE](LICENSE)). You may use, change and share it, also commercially. If you pass on the program or a modified version, or offer a modified version over a network, you must give its users the source code under the same license. There is no warranty.

Kontakt / Contact: contact@aquariuscodex.com
