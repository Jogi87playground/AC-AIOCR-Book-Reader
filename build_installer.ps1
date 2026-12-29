# ==============================================================================
# Budowanie natywnego instalatora Windows (64-bit) dla AC AIOCR Book Reader v2.2.0
# - Stylistyka HUD Aquarius Codex Pro + 4 wersje językowe (EN / PL / RU / ZH) i dymki
# - Skróty: Pulpit, Menu Start, "Wyślij do" (PPM) + pełny Uninstall.exe w Windows
# - Zero zewnętrznych zależności (kompilacja wbudowanym w Windows .NET csc.exe)
# ==============================================================================
param(
    [switch]$RebuildExe
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

$Version = "2.2.0"
$Csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $Csc)) {
    throw "Brak kompilatora systemowego .NET Framework 64-bit: $Csc"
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
if (-not $Py) {
    throw "Nie znaleziono interpretera Python do przygotowania archiwum payloadu ZIP64."
}

$PackDir = Join-Path $Root "portable\AC AIOCR Book Reader"
if ($RebuildExe -or -not (Test-Path (Join-Path $PackDir "AC_AIOCR_Book_Reader.exe"))) {
    & (Join-Path $Root "build_portable.ps1") -RebuildExe:$RebuildExe -SkipZip
    if ($LASTEXITCODE -ne 0) { throw "Blad przygotowania katalogu portable." }
} else {
    # Upewnij sie, ze najnowsze pliki lang/*.json oraz EXE sa zsynchronizowane w PackDir
    New-Item -ItemType Directory -Path (Join-Path $PackDir "lang") -Force | Out-Null
    Copy-Item (Join-Path $Root "lang\*.json") (Join-Path $PackDir "lang") -Force
    if (Test-Path (Join-Path $Root "dist\AC_AIOCR_Book_Reader.exe")) {
        Copy-Item (Join-Path $Root "dist\AC_AIOCR_Book_Reader.exe") (Join-Path $PackDir "AC_AIOCR_Book_Reader.exe") -Force
    }
}

# Licencja AGPL-3.0 i licencje skladnikow musza byc w kazdej paczce
foreach ($f in @("LICENSE", "THIRD_PARTY_LICENSES.md")) { Copy-Item (Join-Path $Root $f) (Join-Path $PackDir $f) -Force }
New-Item -ItemType Directory -Path (Join-Path $PackDir "licenses") -Force | Out-Null
Copy-Item (Join-Path $Root "licenses\*.txt") (Join-Path $PackDir "licenses") -Force

$IconPath = Join-Path $Root "assets\book_reader.ico"
if (-not (Test-Path $IconPath)) {
    & $Py (Join-Path $Root "make_icon.py")
}

$SrcDir = Join-Path $Root "installer\src"
$ManifestPath = Join-Path $SrcDir "app.manifest"
$WorkDir = Join-Path $Root "_cache\installer_build"
New-Item -ItemType Directory -Path $WorkDir -Force | Out-Null

$UninstallExe = Join-Path $PackDir "Uninstall.exe"
Write-Host "[1/4] Kompilacja natywnego deinstalatora Uninstall.exe (EN/PL/RU/ZH)..." -ForegroundColor Cyan
& $Csc /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ `
    /win32icon:"$IconPath" `
    /win32manifest:"$ManifestPath" `
    /r:System.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll `
    /out:"$UninstallExe" `
    (Join-Path $SrcDir "Uninstaller.cs")
if ($LASTEXITCODE -ne 0) { throw "Blad kompilacji Uninstaller.cs!" }

$StubExe = Join-Path $WorkDir "SetupStub.exe"
Write-Host "[2/4] Kompilacja wielojezycznego instalatora HUD SetupStub.exe..." -ForegroundColor Cyan
& $Csc /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ `
    /win32icon:"$IconPath" `
    /win32manifest:"$ManifestPath" `
    /r:System.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll `
    /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll `
    /out:"$StubExe" `
    (Join-Path $SrcDir "SetupStub.cs")
if ($LASTEXITCODE -ne 0) { throw "Blad kompilacji SetupStub.cs!" }

$PayloadZip = Join-Path $WorkDir "payload.zip"
if (Test-Path $PayloadZip) { Remove-Item $PayloadZip -Force }
Write-Host "[3/4] Pakowanie zawartosci instalacyjnej (EXE + lang/ + tessdata/ + silnik2/ + Uninstall.exe)..." -ForegroundColor Cyan
& $Py -c "import pathlib, sys, zipfile
src = pathlib.Path(sys.argv[1])
dst = pathlib.Path(sys.argv[2])
with zipfile.ZipFile(dst, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zf:
    for f in sorted(src.rglob('*')):
        if f.is_file():
            zf.write(f, f.relative_to(src))
" $PackDir $PayloadZip
if ($LASTEXITCODE -ne 0) { throw "Blad pakowania payload.zip!" }

$OutDir = Join-Path $Root "installer"
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
$SetupOut = Join-Path $OutDir "AC_AIOCR_Book_Reader_Setup_v$Version.exe"

Write-Host "[4/4] Sklejanie pojedynczego pliku instalacyjnego: $SetupOut ..." -ForegroundColor Cyan
& $Py -c "import pathlib, struct, sys
stub_p, zip_p, out_p = (pathlib.Path(x) for x in sys.argv[1:4])
stub_bytes = stub_p.read_bytes()
offset = len(stub_bytes)
length = zip_p.stat().st_size
trailer = struct.pack('<qq8s', offset, length, b'ACBRSET2')
with out_p.open('wb') as out_f:
    out_f.write(stub_bytes)
    with zip_p.open('rb') as zf:
        while chunk := zf.read(4 * 1024 * 1024):
            out_f.write(chunk)
    out_f.write(trailer)
" $StubExe $PayloadZip $SetupOut
if ($LASTEXITCODE -ne 0) { throw "Blad laczenia instalatora Setup EXE!" }

Remove-Item $PayloadZip -Force -ErrorAction SilentlyContinue
$SetupMb = [math]::Round(((Get-Item $SetupOut).Length / 1MB), 2)
Write-Host "=== GOTOWE! Instalator Windows: $SetupOut ($SetupMb MB) ===" -ForegroundColor Green
