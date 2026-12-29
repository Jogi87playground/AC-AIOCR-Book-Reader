# AC AIOCR Book Reader v2.2 — Plan Rozbudowy i Architektura

## 1. Cel i nadrzędne zasady projektu

**AC AIOCR Book Reader** zamienia skany dokumentów urzędowych, tabel budżetowych oraz całych książek (pliki PDF i zdjęcia `.png`, `.jpg`, `.tif`, `.bmp`, `.webp`) w **pełnowartościowe, edytowalne publikacje cyfrowe gotowe do edycji i dalszego tłumaczenia na inne języki**:
- **`Word (.docx)`** (`*.docx`) — w pełni edytowalny dokument OpenXML (style `Heading 1/2`, ciągłe przebiegi zdań `<w:r>` dla DeepL/Word/CAT, tabele i osadzone ilustracje),
- **`EPUB 3`** (`*.epub`) — pełny e-book czytnikowy (spis treści `nav.xhtml` + `toc.ncx`, podział na rozdziały `chapter_NNN.xhtml`, okładka automatyczna lub własna, tabele HTML, ilustracje i przypisy, z sanitacją znaków sterujących OCR i walidacją XML `expat` — najlepszy format wejściowy dla **AC PRO - Hybrid AI Book Translator**),
- **`PDF przeszukiwalny`** (`*_przeszukiwalny.pdf`) — oryginalny obraz skanu z niewidoczną, precyzyjnie spozycjonowaną warstwą tekstu oraz zakładkami PDF (TOC),
- **`PDF czytelny`** (`*_czytelny.pdf`) — dokument lub książka złożona na nowo czystą typografią (z zachowaniem układu tabel, ilustracji, rozdziałów oraz opcjonalnym żółtym wyróżnieniem słów niepewnych),
- **`HTML5`** (`*.html`) — semantyczny, samodzielny dokument HTML5 ze spisem treści i ilustracjami pod edycję i narzędzia CAT,
- **`Markdown`** (`*.md`) — ustrukturyzowany dokument Markdown z nagłówkami `#`/`##`, sklejonymi akapitami między stronami, tabelami GFM (`| --- |`) i odnośnikami do wyodrębnionych ilustracji,
- **`TXT` i `XLSX`** (`*.txt`, `*_tabele.xlsx`) — czysty tekst UTF-8 (z wyrównaniem kolumn tabel oraz opcjonalnym trybem bezpieczeństwa liczbowego `[?]` dla **Aquarius Codex Politico**) oraz arkusz Excel wykrytych tabel.

### Nadrzędna zasada wiarygodności (Zero Halucynacji)
1. **100% lokalnie (offline)** — odczyt oparty o wieloprzebiegowy silnik Tesseract wbudowany w PyMuPDF, bez wysyłania dokumentów do chmury i bez zgadywania słów przez modele LLM.
2. **Lepiej oznaczyć słowo jako niepewne niż podać błędną kwotę jako pewną** — słowo uzyskuje status `pewne = 1` wyłącznie przy zgodności niezależnych odczytów (z twardą weryfikacją znaków `-`, `,`, `.`, `%`, `§` przy liczbach i kwotach).
3. **Pełna kompatybilność API wstecz** z `Aquarius Codex Politico`:
   - niezmienione sygnatury `read_document`, `plain_text(..., only_sure_numbers=...)`, `quality`, `default_workers`, `ReaderError`,
   - zachowany kształt słownika strony: `ocr`, `words` (`[x0, y0, x1, y1, tekst, pewne]`), `size`, `matrix`, `angle` (nowe klucze `tables`, `audit`, `images`, `spread_part` są wyłącznie addytywne).

---

## 2. Etapy rozbudowy (Plan wdrożenia v1.1 → v2.0 i dalsza mapa drogowa)

### Etap I — Jakość odczytu, ochrona kwot i audyt obrazu (Wdrożone w v2.0)
1. **Twarde porównywanie liczb i kwot (`_same_word`)**:
   - Naprawa błędu z v1.1.0: dla tokenów zawierających cyfry znaki minus (`-`, `–`, `−`), plus, przecinek dziesiętny, kropka tysięczna, ukośnik, dwukropek, `%` i `§` muszą być identyczne między przebiegami (`-1000,00` ≠ `1000,00`, `32350` ≠ `323,50`, `1.250` ≠ `1,250`).
2. **Audyt strony i adaptacyjne ulepszanie obrazu przed OCR (`enhance_mode="auto"`)**:
   - Czysta matematyka `numpy` (0 MB dodatkowych bibliotek):
     - pomiar kontrastu, nierównomierności oświetlenia (cienia grzbietu / zdjęcia z telefonu) i ciemnych ramek skanera,
     - usuwanie czarnych brzegów i śladów po dziurkaczu na krawędziach skanu (`clean_margins`),
     - wyrównywanie cienia i szarego tła przez lokalną normalizację tła blokowego (`flatten_shadow`),
     - rozciąganie kontrastu bladych kserokopii (`_stretch`) oraz automatyczne podbijanie skali dla stron niskiej rozdzielczości (< 150 DPI).
3. **Siatka tabel i kontrola rachunkowa `Decimal` (`tables` + `verify_table_sums`)**:
   - Wyodrębnianie wierszy i kolumn tabel (budżety, załączniki uchwał, zestawienia),
   - Weryfikacja wierszy sumujących (`Razem`, `Ogółem`, `Suma`, `Łącznie`) na arytmetyce `decimal.Decimal` — wykrywanie rozbieżności kolumn liczbowych bez cichego zmieniania cyfr.
4. **Izolacja szumu pieczątek i nieczytelnych dopisków**:
   - Odrzucanie pojedynczych artefaktów graficznych i oznaczanie obszarów niskiej pewności.

### Etap II — Tryb „Książka” i wieloformatowy eksport PDF / EPUB 3 / MD / TXT (Wdrożone w v2.0)
1. **Tryb Książka (`book_mode=True`)** — na bazie sprawdzonych wzorców `Aquarius Codex Pro`:
   - **Dzielenie rozkładówek (`split_spreads`)**: automatyczne wykrywanie podwójnych stron zeskanowanych poziomo (`szerokość > 1.28 × wysokość` z doliną jasności/druku w grzbiecie) i podział na lewą oraz prawą stronę,
   - **Usuwanie żywej paginy i numerów stron (`strip_running_headers`)**: wykrywanie powtarzalnych nagłówków/stopek i samotnych numerów stron na skrajach góry/dołu strony,
   - **Wykrywanie rozdziałów i budowa spisu treści (TOC)**: rozpoznawanie nagłówków (`Rozdział`, `Część`, `Księga`, `Art.`, numeracja rzymska, wyeksponowany stopień pisma) → zakładki PDF Outline oraz nawigacja EPUB 3 (`nav.xhtml` + `toc.ncx`),
   - **Zachowanie ilustracji i wykresów w miejscu**: wycinanie niepełnostronicowych ilustracji ze skanu i osadzanie ich w plikach `EPUB 3`, `PDF czytelny` oraz `Markdown` (`<nazwa>_media/`),
   - **Przypisy dolne**: rozpoznawanie drobnego druku przypisów u dołu strony i formatowanie ich jako bloków przypisów.
2. **Cztery natywne generatory wyjściowe (`book_exporter.py`)**:
   - `PDF przeszukiwalny` + zakładki TOC,
   - `PDF czytelny` (skład książkowy lub urzędowy, tabele, ilustracje, zakładki TOC, opcjonalne żółte tło słów niepewnych),
   - `EPUB 3` (pełny standard IDPF EPUB 3.0 z podziałem na pliki XHTML rozdziałów i okładką),
   - `Markdown (.md)` (nagłówki, sklejone akapity, tabele GFM, ilustracje),
   - `TXT (.txt)` (układ kolumnowy tabel / czyste akapity / maskowanie `[?]` dla niepewnych liczb).

### Etap III — Futurystyczny interfejs HUD w stylu Aquarius Codex Pro + Studio Korekty Słów (Wdrożone w v2.0)
1. **Stylistyka HUD Aquarius Codex Pro**:
   - Głęboki granatowy gradient tła (`#061221` → `#133252`), świecące obramowania cyan (`#38bdf8`) i złote akcenty (`#f5c754`),
   - Strefa **Drag & Drop** ze skrzydlatym emblematem książki SVG, kolejka plików i wybór okładki EPUB,
   - Pigułki wyboru formatów (`PDF Przeszukiwalny`, `PDF Czytelny`, `EPUB 3`, `Markdown`, `TXT`) oraz opcji przetwarzania,
   - Przełącznik 3 trybów z diodami LED (`📄 Dokument / Urząd`, `📚 Tryb Książka`, `🏛️ Tryb Politico`),
   - **4 sześciokątne karty telemetrii HUD** (`Silnik OCR`, `Audyt i Tabele`, `Skład i Eksport`, `Most Politico`),
   - Segmentowy pasek postępu HUD, konsola logów na żywo z kopiowaniem do schowka i zwijany panel wskazówek.
2. **Zakładka `🔍 Korekta słów` (Interaktywna weryfikacja żółtych słów)**:
   - Podgląd powiększonego wycinka oryginalnego skanu wokół każdego niepewnego słowa,
   - Zatwierdzanie klawiszem `Enter` lub wpisanie poprawki → zapis w pamięci korekt (`_cache/*.fixes.json`) → natychmiastowa przebudowa `PDF`, `EPUB`, `MD` i `TXT` ze słowem oznaczonym jako `pewne = 1`.
3. **Zero ciężkich zależności GUI**:
   - Interfejs działa na lokalnym wielowątkowym serwerze `127.0.0.1` w bezramkowym oknie aplikacji Microsoft Edge (`--app`, silnik Chromium/WebView2 wbudowany w Windows 10/11) z natywnymi oknami wyboru plików/folderów Win32 (`ctypes` — 0 MB narzutu w `.exe`, brak ciężkiego `pythonnet`, `Qt` i `Tcl/Tk`!).

### Etap IV — Lekki plik `.exe`, paczka Portable i dwukierunkowa integracja z Politico (Wdrożone w v2.0)
1. **Lekki `AC_AIOCR_Book_Reader.exe` + paczka `portable\AC AIOCR Book Reader`**:
   - Wykluczenie ciężkich modułów (`onnxruntime`, `cv2`, `PIL`, `tkinter`, `scipy`, `pytest`, `pymupdf4llm`, `networkx`), dzięki czemu samodzielny `.exe` waży ułamek typowych paczek OCR i nie wymaga instalacji Pythona,
   - Obsługa zarówno trybu okienkowego GUI (dwuklik / przeciągnięcie plików na `.exe`), pełnego CLI (`--formaty pdf,epub,md,txt --ksiazka`), jak i mostu JSON (`--politico-json`) dla zewnętrznych programów,
   - Zewnętrzny folder `tessdata\` obok `.exe` (z automatycznym fallbackiem do wbudowanych słowników `pol` i `eng`), pozwalający użytkownikowi dorzucić dowolny język `.traineddata`.
2. **Dwukierunkowa integracja z `Aquarius Codex Politico`**:
   - **Politico → Book Reader**: `scans.py` automatycznie wykrywa zarówno folder źródłowy, jak i paczkę Portable (`AC AIOCR Book Reader`, `AC AIOCR Book Reader Portable`, obok Politico lub wewnątrz folderu Politico) — korzystając bezpośrednio z `book_reader.py` lub z mostu `AC_AIOCR_Book_Reader.exe --politico-json`, a Launcher Politico posiada przycisk bezpośredniego otwarcia Book Readera,
   - **Book Reader → Politico**: zakładka `🏛️ Integracja Politico` w GUI wykrywa bazę `radar_sejm.db`, pokazuje liczbę samorządów, odczytanych dokumentów i oczekujących skanów (`BEZ_TEKSTU`), umożliwiając ich bezpieczne odczytanie jednym kliknięciem (z maskowaniem niepewnych kwot `[?]` i pomijaniem oświadczeń majątkowych).

### Etap V — Rozszerzenia v2.1–v2.2 (Wdrożone: drugi silnik OCR, edytowalny DOCX/HTML, wycinanie rycin ze skanów PDF i most AC PRO Translator)
1. **Drugi silnik `PP-OCRv6 (ONNX)` (`drugi_silnik.py`, `silnik2\`)** — niezależna weryfikacja każdego słowa i kwoty bez obciążania bazowego `.exe`.
2. **Konwerter plików biurowych (`.doc`, `.docx`, `.rtf`, `.xls`, `.xlsx`)** — bez OCR (`office_reader.py`) oraz natywny eksporter edytowalnego Worda **`.docx`** i **`.html`**.
3. **Wyodrębnianie ilustracji z pełnostronicowych skanów PDF** — detekcja obszarów graficznych poza tekstem i tabelami w czystym `numpy` oraz osadzanie rycin w `.docx`, `.epub`, `.html`, `.md` i `_czytelny.pdf`.
4. **Synchronizacja z `AIOCR Translator v2.13` i `AC PRO - Hybrid AI Book Translator v2.2` (`translator_bridge.py`)** — walidacja XML `expat` i usuwanie znaków sterujących OCR, słownik podpowiedzi `PolishSpellchecker` (Hunspell `pl_PL`) w oknie korekty słów, pobieranie języków `tessdata_fast` na żądanie, ochrona portu `9379` (AC Alex) w podpowiedziach VLM oraz przekazanie książki jednym kliknięciem do tłumaczenia na 29 języków w **AC PRO**.
