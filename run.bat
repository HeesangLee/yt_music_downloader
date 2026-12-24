@echo off
chcp 65001 > nul
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto install

echo [setup] Creating virtual environment (.venv)...
py -3 -m venv .venv 2> nul
if exist ".venv\Scripts\python.exe" goto install
python -m venv .venv
if exist ".venv\Scripts\python.exe" goto install
echo [error] Python 3.10+ not found. Install from https://www.python.org (check "Add to PATH").
pause
exit /b 1

:install
echo [setup] Installing/checking packages...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 echo [warn] Package install failed. Continuing anyway.

rem Parsed as one block: the app may replace this file while it runs.
(
  ".venv\Scripts\python.exe" app.py %*
  if errorlevel 1 pause
  exit /b
)
