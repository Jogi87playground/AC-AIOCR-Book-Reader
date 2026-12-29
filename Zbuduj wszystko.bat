@echo off
chcp 65001 >nul
title Budowanie AC AIOCR Book Reader
cd /d "%~dp0"
echo [1/2] Program i wersja portable. To potrwa kilka minut...
powershell -NoProfile -ExecutionPolicy Bypass -Command "& '.\build_portable.ps1' -RebuildExe; if (-not $?) { exit 1 }"
if errorlevel 1 goto blad
echo.
echo [2/2] Instalator...
powershell -NoProfile -ExecutionPolicy Bypass -Command "& '.\build_installer.ps1'; if (-not $?) { exit 1 }"
if errorlevel 1 goto blad
echo.
echo GOTOWE. Instalator jest w folderze installer, wersja portable w folderze portable.
pause
exit /b 0
:blad
echo.
echo NIE UDALO SIE. Skopiuj tekst z tego okna i wyslij go do sprawdzenia.
pause
exit /b 1
