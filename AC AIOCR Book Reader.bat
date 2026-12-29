@echo off
chcp 65001 >nul
title AC AIOCR Book Reader v2.0
cd /d "%~dp0"
if exist "AC_AIOCR_Book_Reader.exe" (
  start "" "AC_AIOCR_Book_Reader.exe" %*
  exit /b 0
)
if exist ".venv\gotowe.txt" goto start
echo Pierwsze uruchomienie: przygotowuje program. Potrzebny jest internet, potrwa to okolo minuty.
if not exist ".venv\Scripts\python.exe" (py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv || python -m venv .venv)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo.
  echo Nie udalo sie przygotowac programu. Sprawdz internet i uruchom ponownie.
  pause
  exit /b 1
)
echo ok> ".venv\gotowe.txt"
:start
start "" ".venv\Scripts\pythonw.exe" okno.py %*
