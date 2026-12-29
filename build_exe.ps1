# ==============================================================================
# Budowanie lekkiego, samodzielnego pliku AC_AIOCR_Book_Reader.exe (PyInstaller)
# - Zero ciezkich bibliotek AI/GUI (brak onnxruntime, cv2, PIL, pythonnet, Tcl/Tk)
# - Zawiera silnik PyMuPDF+Tesseract, NumPy, eksportery PDF/EPUB3/MD/TXT,
#   futurystyczny interfejs HUD (Aquarius Codex Pro) oraz most Politico.
# ==============================================================================
param(
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

# Wybor interpretera Python posiadajacego PyInstaller + pymupdf + numpy
$SysSite = "$env:LOCALAPPDATA\Programs\Python\Python312\Lib\site-packages"
$Candidates = @(
    (Join-Path $Root ".venv\Scripts\python.exe"),
    (Join-Path (Split-Path $Root -Parent) "Aquarius Codex Politico\.venv\Scripts\python.exe"),
    "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
)
$Py = $null
foreach ($useSysSite in @($false, $true)) {
    if ($useSysSite) {
        $env:PYTHONPATH = if ($env:PYTHONPATH) { "$env:PYTHONPATH;$SysSite" } else { $SysSite }
    }
    foreach ($c in $Candidates) {
        $exists = $false
        try { $exists = Test-Path $c -ErrorAction Stop } catch { $exists = $false }
        if ($exists) {
            & $c -c "import importlib.util, sys; sys.exit(0 if all(importlib.util.find_spec(m) for m in ('PyInstaller', 'pymupdf', 'numpy')) else 1)"
            if ($LASTEXITCODE -eq 0) {
                $Py = $c
                break
            }
        }
    }
    if ($Py) { break }
}
if (-not $Py) {
    throw "Nie znaleziono interpretera Python z zainstalowanymi pakietami PyInstaller, pymupdf i numpy."
}
Write-Host "=== Interpreter budowania: $Py ===" -ForegroundColor Cyan

Write-Host "[1/4] Kontrola skladni wszystkich modulow..." -ForegroundColor Cyan
& $Py -m py_compile book_reader.py book_exporter.py drugi_silnik.py komunikaty.py dodaj_silnik2.py office_reader.py politico_bridge.py translator_bridge.py ui_assets.py gui_pro.py okno.py launcher_exe.py make_icon.py
if ($LASTEXITCODE -ne 0) { throw "Blad skladni Python!" }

if (-not $SkipTests) {
    Write-Host "[2/4] Uruchamianie testow jakosci (pytest)..." -ForegroundColor Cyan
    & $Py -m pytest -q -p no:cacheprovider --basetemp="_cache\pytest_build" test_book_reader.py test_zmierz.py
    if ($LASTEXITCODE -ne 0) { throw "Testy jednostkowe nie przeszly — przerywam budowanie EXE." }
}

Write-Host "[3/4] Generowanie ikony wektorowej assets\book_reader.ico..." -ForegroundColor Cyan
& $Py make_icon.py
if ($LASTEXITCODE -ne 0) { throw "Blad generowania ikony." }
$IconPath = Join-Path $Root "assets\book_reader.ico"

Write-Host "[4/4] Budowanie lekkiego pliku AC_AIOCR_Book_Reader.exe..." -ForegroundColor Cyan
& $Py -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --optimize 1 `
    --name "AC_AIOCR_Book_Reader" `
    --icon "$IconPath" `
    --add-data "tessdata\pol.traineddata;tessdata" `
    --add-data "tessdata\eng.traineddata;tessdata" `
    --add-data "lang\*.json;lang" `
    --add-data "LICENSE;." `
    --add-data "THIRD_PARTY_LICENSES.md;." `
    --add-data "licenses\*.txt;licenses" `
    --hidden-import "book_reader" `
    --hidden-import "book_exporter" `
    --hidden-import "drugi_silnik" `
    --hidden-import "komunikaty" `
    --hidden-import "argparse" `
    --hidden-import "contextlib" `
    --hidden-import "enum" `
    --hidden-import "linecache" `
    --hidden-import "platform" `
    --hidden-import "weakref" `
    --hidden-import "importlib.metadata" `
    --hidden-import "office_reader" `
    --hidden-import "politico_bridge" `
    --hidden-import "translator_bridge" `
    --hidden-import "ui_assets" `
    --hidden-import "gui_pro" `
    --exclude-module "tkinter" `
    --exclude-module "_tkinter" `
    --exclude-module "pytest" `
    --exclude-module "onnxruntime" `
    --exclude-module "rapidocr_onnxruntime" `
    --exclude-module "cv2" `
    --exclude-module "PIL" `
    --exclude-module "pymupdf_layout" `
    --exclude-module "pymupdf4llm" `
    --exclude-module "networkx" `
    --exclude-module "scipy" `
    --exclude-module "pandas" `
    --exclude-module "matplotlib" `
    --exclude-module "fastapi" `
    --exclude-module "uvicorn" `
    --exclude-module "pydantic" `
    --exclude-module "httpx" `
    --exclude-module "requests" `
    --exclude-module "numpy.f2py" `
    --exclude-module "numpy.testing" `
    --exclude-module "unittest" `
    --exclude-module "pydoc" `
    --exclude-module "doctest" `
    --exclude-module "turtle" `
    --exclude-module "venv" `
    --exclude-module "pip" `
    --exclude-module "setuptools" `
    launcher_exe.py

if ($LASTEXITCODE -ne 0) {
    throw "Budowanie PyInstaller zakonczone bledem (exit $LASTEXITCODE)."
}

$BuiltExe = Join-Path $Root "dist\AC_AIOCR_Book_Reader.exe"
$RootExe = Join-Path $Root "AC_AIOCR_Book_Reader.exe"
if (-not (Test-Path $BuiltExe)) {
    throw "Brak oczekiwanego pliku $BuiltExe!"
}

$SizeMb = [math]::Round(((Get-Item $BuiltExe).Length / 1MB), 2)

# Drugi silnik OCR lezy obok programu w folderze silnik2, dzieki czemu sam plik EXE zostaje lekki.
# Musi byc przygotowany tym samym Pythonem, ktory budowal EXE.
& $Py dodaj_silnik2.py
if ($LASTEXITCODE -ne 0) { Write-Host "UWAGA: nie udalo sie przygotowac folderu silnik2. Program bedzie dzialal na samym Tesseract." -ForegroundColor Yellow }

try {
    Copy-Item $BuiltExe $RootExe -Force
    if (Test-Path (Join-Path $Root "silnik2")) {
        $Check = Start-Process -FilePath $RootExe -ArgumentList "--silnik2-test" -Wait -PassThru
        if ($Check.ExitCode -eq 0) { Write-Host "Drugi silnik OCR: EXE go widzi i uruchamia." -ForegroundColor Green }
        else { Write-Host "UWAGA: EXE nie uruchamia drugiego silnika (kod $($Check.ExitCode)). Program bedzie dzialal na samym Tesseract." -ForegroundColor Yellow }
    }
    Write-Host "=== GOTOWE! Plik EXE: $RootExe ($SizeMb MB) ===" -ForegroundColor Green
} catch {
    Write-Host "=== GOTOWE! Plik EXE: $BuiltExe ($SizeMb MB) ===" -ForegroundColor Yellow
}
