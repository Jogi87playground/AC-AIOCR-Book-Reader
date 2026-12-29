# AC AIOCR Book Reader v2.2

Lokalny czytnik skanów dokumentów i książek (PDF oraz zdjęcia `.png`, `.jpg`, `.tif`, `.bmp`, `.webp`) konwertujący zeskanowane PDF-y na **pliki w pełni edytowalne i gotowe do dalszego tłumaczenia na inne języki** (**Word `.docx`**, **EPUB 3 `.epub`**, **HTML5 `.html`**, **Markdown `.md`**, **PDF**, **TXT**, **Excel `.xlsx`**). Posiada futurystyczny interfejs HUD w stylu **Aquarius Codex Pro** z **4 wersjami językowymi (`en`, `pl`, `ru`, `zh`) oraz opisami w szklanych dymkach HUD** ładowanymi z katalogu `lang/`, bezpośredni most do **AC PRO - Hybrid AI Book Translator** (oraz wbudowanego **AIOCR Translator**) i dwukierunkową integrację z **Aquarius Codex Politico**. Działa w 100% na tym komputerze — bez chmury i bez halucynacji modelu językowego.

## Uruchomienie i instalacja
- **Instalator Windows 10/11 (`installer\AC_AIOCR_Book_Reader_Setup_v2.2.1.exe`):** graficzny instalator HUD w 4 językach (`EN`, `PL`, `RU`, `ZH`) z opisami w dymkach, tworzeniem skrótów na Pulpicie, w Menu Start i w menu kontekstowym **„Wyślij do”** oraz rejestracją deinstalatora `Uninstall.exe` w systemie Windows (budowany skryptem `build_installer.ps1`, obsługuje też tryb cichy `/S /DIR="..." /LANG=pl`).
- **Wersja Portable / EXE (bez instalacji Pythona):** uruchom `AC_AIOCR_Book_Reader.exe` (możesz też przeciągnąć pliki bezpośrednio na ikonę `.exe`).
- **Ze źródeł:** uruchom `AC AIOCR Book Reader.bat` lub `python okno.py`.
- **Wiersz poleceń (CLI):**
  ```powershell
  # Konwersja skanu PDF pod edycję i dalsze tłumaczenie na inne języki:
  AC_AIOCR_Book_Reader.exe skan_ksiazki.pdf --do-tlumaczenia

  # Wybrane formaty i język skanu:
  AC_AIOCR_Book_Reader.exe skan.pdf --jezyk eng --formaty docx,epub,pdf,html,md,txt --ksiazka

  # Pobranie dodatkowego języka OCR (np. niemiecki, francuski, ukraiński):
  AC_AIOCR_Book_Reader.exe --pobierz-jezyk deu,fra,ukr
  ```

## Tworzone formaty wyjściowe (pod edycję i tłumaczenie)
- **`*.docx` (Word / LibreOffice)** — w pełni edytowalny dokument OpenXML ze stylami nagłówków (`Heading 1/2`), sklejonymi akapitami, natywnymi tabelami i osadzonymi ilustracjami (gotowy do edycji w Wordzie/LibreOffice oraz tłumaczenia w DeepL, Word Translate i narzędziach CAT),
- **`*.epub` (EPUB 3)** — pełny e-book czytnikowy z podziałem na rozdziały, interaktywnym spisem treści, okładką, tabelami, przypisami i wyodrębnionymi ilustracjami (najlepszy format wejściowy dla **AC PRO - Hybrid AI Book Translator**, z walidacją XML `expat` i sanitacją znaków sterujących OCR),
- **`*_przeszukiwalny.pdf`** — oryginalny obraz skanu z niewidoczną warstwą tekstu i zakładkami PDF (TOC),
- **`*_czytelny.pdf`** — dokument lub książka złożona na nowo czystą czcionką (w trybie urzędowym słowa niepewne mają żółte tło),
- **`*.html` (HTML5)** — samodzielny, semantyczny dokument HTML5 ze spisem treści i ilustracjami (pod edycję i narzędzia CAT),
- **`*.md` (Markdown)** — ustrukturyzowany tekst z nagłówkami, sklejonymi akapitami, ilustracjami (`<nazwa>_media/`) i tabelami GFM (`| --- |`),
- **`*.txt` i `*_tabele.xlsx`** — czysty tekst UTF-8 (z opcjonalnym maskowaniem niepewnych kwot `[?]` dla *Politico*) oraz arkusz Excel z wykrytymi tabelami.

## Jak czytany jest każdy plik (v2.2)
1. **Rozpoznanie strony:** zwykły tekst zostaje bez zmian. Z obrazu czytane są skany, skany z podpisem elektronicznym lub pieczęcią wpływu, strony z uszkodzonym tekstem i skany z niewidocznym tekstem z obcego programu OCR.
2. **Tesseract** czyta stronę dwa razy, trudniejszą trzeci, a słabą czwarty raz z odchudzonym drukiem. Obsługuje wiele języków (`pol`, `eng`, `deu`, `fra`, `spa`, `ita`, `ukr`, `rus`, `ces` itd. — przycisk **➕ Język** w oknie pobiera oficjalne słowniki `tessdata_fast` Apache 2.0).
3. **Drugi silnik (PP-OCRv6)** czyta każde słowo osobno. Liczby i słowa wielką literą są pewne tylko wtedy, gdy oba silniki się zgadzają. Na słabej stronie dotyczy to każdego słowa.
4. **Kontrola:** kwoty na kropkowanym tle i zapisy typu `871.96` są niepewne, a tabele z sumami są przeliczane na liczbach `Decimal`.
5. **Wyodrębnianie ilustracji z pełnostronicowych skanów PDF:** w trybie *Książka / Do tłumaczenia* program wykrywa ryciny, wykresy i zdjęcia także na jednolitych skanach stron PDF i osadza je w plikach `.docx`, `.epub`, `.html`, `.md` oraz `_czytelny.pdf`.

**Drugi silnik to dodatek w folderze `silnik2` obok programu.** Dodaje go skrypt `build_exe.ps1` albo dwuklik na `Dodaj drugi silnik.bat` (raz potrzebny jest internet). Bez folderu program czyta samym Tesseractem.

## Integracja z ekosystemem Aquarius Codex
- **🌐 AC PRO - Hybrid AI Book Translator & AIOCR Translator:** przycisk **🌐 Tłumacz w AC PRO** przekazuje wygenerowany ze skanu plik `.epub` / `.pdf` bezpośrednio do kolejki tłumaczenia na **29 języków**; w *Studiu Korekty Słów* zintegrowano podpowiedzi polskiego słownika Hunspell `pl_PL` (z *AIOCR Translator v2.12*) oraz automatyczne wykrywanie lokalnego serwera VLM (z ochroną portu `9379` *AC Alex* wg *AIOCR v2.13*).
- **🏛️ Aquarius Codex Politico:** automatyczne wykrywanie bazy `radar_sejm.db` i bezpieczne czytanie skanów samorządowych BIP oraz starych plików Office (`.doc`, `.xls`).

Szczegółowa architektura i mapa rozwoju: `PLAN_ROZBUDOWY.md`.
Odczyt: Tesseract wbudowany w PyMuPDF (AGPL-3.0), słowniki `tessdata` (Apache 2.0), PP-OCRv6 z pakietu RapidOCR (Apache 2.0), ONNX Runtime (MIT), słownik polski `sjp.pl` (Apache 2.0), obliczenia NumPy (BSD).

## Licencja
Copyright (C) 2026 Michał Chałupczak (@jogin87). Program jest na licencji GNU AGPL-3.0 (plik `LICENSE`). Kod źródłowy: https://github.com/Jogi87playground/AC-AIOCR-Book-Reader
