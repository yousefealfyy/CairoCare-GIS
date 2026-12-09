@echo off
REM ------------------------------------------------------------------
REM  CairoCare GIS - one-click launcher for Windows
REM  Creates a virtual environment on first run, installs Flask,
REM  starts the server and opens the browser.
REM ------------------------------------------------------------------
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv || (echo Python 3.10+ is required: https://www.python.org/downloads/ & pause & exit /b 1)
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
start "" http://127.0.0.1:5000
".venv\Scripts\python.exe" run.py --no-debug
pause
