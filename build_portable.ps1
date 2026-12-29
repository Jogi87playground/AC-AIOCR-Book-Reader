# ==============================================================================
# Budowanie gotowej paczki PORTABLE dla AC AIOCR Book Reader v2.0 (Windows 10/11)
# - Bez instalacji Pythona, 100% offline, gotowe do przeniesienia na pendrive
#   oraz automatycznie wykrywane przez Aquarius Codex Politico!
# ==============================================================================
param(
    [switch]$RebuildExe,
    [switch]$SkipZip
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

$ExeSource = Join-Path $Root "dist\AC_AIOCR_Book_Reader.exe"
if ($RebuildExe -or -not (Test-Path $ExeSource)) {
    & (Join-Path $Root "build_exe.ps1")
    if ($LASTEXITCODE -ne 0) { throw "Blad budowania EXE." }
}

$Candidates = @(
    (Join-Path $Root ".venv\Scripts\python.exe"),
    (Join-Path (Split-Path $Root -Parent) "Aquarius Codex Politico\.venv\Scripts\python.exe"),
    "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
)
$Py = $null
foreach ($c in $Candidates) {
    try { if (Test-Path $c -ErrorAction Stop) { $Py = $c; break } } catch {}
}

$OutBase = Join-Path $Root "portable"
$PackFolderName = "AC AIOCR Book Reader"
$PackDir = Join-Path $OutBase $PackFolderName
$ZipPath = Join-Path $OutBase "AC_AIOCR_Book_Reader_Portable.zip"

Write-Host "=== Tworzenie paczki PORTABLE: $PackDir ===" -ForegroundColor Cyan
if (Test-Path $PackDir) {
    Remove-Item $PackDir -Recurse -Force
}
New-Item -ItemType Directory -Path $PackDir -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $PackDir "tessdata") -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $PackDir "lang") -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $PackDir "logs") -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $PackDir "Wyniki") -Force | Out-Null

# 1. Lekki plik wykonywalny EXE
Copy-Item $ExeSource (Join-Path $PackDir "AC_AIOCR_Book_Reader.exe") -Force

# 2. Slowniki jezykowe tessdata oraz wersje jezykowe interfejsu lang/ obok EXE
Copy-Item (Join-Path $Root "tessdata\*.traineddata") (Join-Path $PackDir "tessdata") -Force
Copy-Item (Join-Path $Root "lang\*.json") (Join-Path $PackDir "lang") -Force
# Licencja AGPL-3.0 i licencje skladnikow musza byc w kazdej paczce
foreach ($f in @("LICENSE", "THIRD_PARTY_LICENSES.md")) { Copy-Item (Join-Path $Root $f) (Join-Path $PackDir $f) -Force }
New-Item -ItemType Directory -Path (Join-Path $PackDir "licenses") -Force | Out-Null
Copy-Item (Join-Path $Root "licenses\*.txt") (Join-Path $PackDir "licenses") -Force

# 3. Moduly Python dla bezposredniego, szybkiego importu z Aquarius Codex Politico / AC PRO
foreach ($mod in @("book_reader.py", "book_exporter.py", "drugi_silnik.py", "komunikaty.py", "office_reader.py", "politico_bridge.py", "translator_bridge.py", "PLAN_ROZBUDOWY.md", "CZYTAJ.md")) {
    $srcMod = Join-Path $Root $mod
    if (Test-Path $srcMod) {
        Copy-Item $srcMod (Join-Path $PackDir $mod) -Force
    }
}

# 3b. Drugi silnik OCR (dodatek obok EXE)
if (Test-Path (Join-Path $Root "silnik2")) {
    Copy-Item (Join-Path $Root "silnik2") (Join-Path $PackDir "silnik2") -Recurse -Force
} else {
    Write-Host "UWAGA: brak folderu silnik2, paczka bedzie dzialac na samym Tesseract." -ForegroundColor Yellow
}

# 4. Instrukcja uzytkownika wersji Portable
$PortableReadme = @"
========================================================================
  AC AIOCR BOOK READER v2.0 — WERSJA PORTABLE (Windows 10/11 64-bit)
========================================================================

JAK URUCHOMIC:
1. Rozpakuj folder "AC AIOCR Book Reader" w dowolne miejsce (np. na dysk D:\,
   pulpit, pendrive albo bezposrednio obok folderu Aquarius Codex Politico).
2. Kliknij dwukrotnie: AC_AIOCR_Book_Reader.exe
   - Nie wymaga instalacji Pythona ani polaczenia z internetem.
   - Otwiera futurystyczny interfejs HUD w stylu Aquarius Codex Pro.
   - Mozesz tez przeciagnac pliki PDF lub zdjecia bezposrednio na ikone
     AC_AIOCR_Book_Reader.exe!

TWORZONE FORMATY ZE SKANOW (POD EDYCJE I DALSZE TLUMACZENIE):
- Word (.docx)               : w pelni edytowalny dokument Word / LibreOffice (naglowki, tabele, ilustracje)
- EPUB 3 (*.epub)            : e-book z rozdzialami, spisem tresci, okladka i ilustracjami (dla AC PRO Translator)
- PDF Przeszukiwalny (*_przeszukiwalny.pdf) : oryginalny skan + warstwa tekstu i zakladki
- PDF Czytelny       (*_czytelny.pdf)       : czysty sklad tekstu/tabel (niepewne slowa na zolto)
- HTML5              (*.html)               : edytowalny dokument HTML5 pod narzedzia CAT i WWW
- Markdown           (*.md)                 : naglowki, akapity, ilustracje i tabele GFM
- Tekst / Excel      (*.txt / *_tabele.xlsx): czysty tekst UTF-8 oraz arkusz wykrytych tabel

INTEGRACJA Z AQUARIUS CODEX POLITICO:
- Poloz folder "AC AIOCR Book Reader" obok folderu "Aquarius Codex Politico"
  (albo wewnatrz niego).
- Oba programy wykryja sie automatycznie:
  * W Launcherze Politico status zmieni sie na "AIOCR: gotowy", a przycisk
    [Book Reader] otworzy okno Book Readera.
  * W zakladce [Integracja Politico] w Book Readerze zobaczysz baze radar_sejm.db
    i jednym kliknieciem odczytasz oczekujace skany BIP (z twardym maskowaniem
    niepewnych kwot jako [?]).

DODATKOWE JEZYKI OCR:
- W folderze tessdata\ znajduja sie slowniki polski (pol) i angielski (eng).
- Aby dodac kolejny jezyk, wrzuc plik <kod>.traineddata do folderu tessdata\.
"@
Set-Content -Path (Join-Path $PackDir "CZYTAJ_TO_PORTABLE.txt") -Value $PortableReadme -Encoding UTF8

if (-not $SkipZip) {
    if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
    Write-Host "Pakowanie archiwum ZIP64: $ZipPath ..." -ForegroundColor Cyan
    & $Py -c "import pathlib, sys, zipfile
src = pathlib.Path(sys.argv[1])
dst = pathlib.Path(sys.argv[2])
with zipfile.ZipFile(dst, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zf:
    for f in sorted(src.rglob('*')):
        if f.is_file():
            zf.write(f, pathlib.Path(src.name) / f.relative_to(src))
" $PackDir $ZipPath
    if ($LASTEXITCODE -ne 0) { throw "Blad pakowania ZIP." }
    $ZipMb = [math]::Round(((Get-Item $ZipPath).Length / 1MB), 2)
    Write-Host "=== GOTOWE! Paczka Portable ZIP: $ZipPath ($ZipMb MB) ===" -ForegroundColor Green
} else {
    Write-Host "=== GOTOWE! Katalog Portable: $PackDir ===" -ForegroundColor Green
}
