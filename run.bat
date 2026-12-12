@echo off
cd /d "%~dp0"

if not exist venv\Scripts\python.exe (
    echo Creating virtual environment...
    py -3.12 -m venv venv 2>nul || python -m venv venv
)

if not exist venv\.installed (
    echo Installing libraries, please wait...
    venv\Scripts\python.exe -m pip install -r requirements.txt && echo done> venv\.installed
)

echo.
echo Open http://127.0.0.1:8000 for the original local SQLite prototype. Press Ctrl+C to stop.
echo.
venv\Scripts\python.exe -m uvicorn legacy.main:app --reload
pause