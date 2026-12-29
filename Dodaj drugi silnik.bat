@echo off
chcp 65001 >nul
title Drugi silnik OCR
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (".venv\Scripts\python.exe" dodaj_silnik2.py) else (py -3.12 dodaj_silnik2.py)
echo.
if errorlevel 1 (echo Nie udalo sie. Program dziala dalej na samym Tesseract.) else (echo Gotowe.)
pause
