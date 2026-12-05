@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [YAllamaUI] Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo [Error] Python 3 not found. Please install Python 3.10+ and add it to PATH.
        pause
        exit /b 1
    )
    echo [YAllamaUI] Installing dependencies...
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\python.exe -m pip install -r requirements.txt
)

.venv\Scripts\python.exe main.py
pause
