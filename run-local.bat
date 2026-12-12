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
echo ================================================================
echo  EventPass LOCAL (no AWS needed)
echo  Laptop: http://localhost:8000   (phone links are printed below)
echo  Press Ctrl+C to stop
echo  To wipe data and start fresh:  run-local.bat reset
echo ================================================================
echo.
if /I "%1"=="reset" (
    del /q data\local_db.json data\local_users.json 2>nul
    echo Local data reset.
)
venv\Scripts\python.exe -m localdev.run
pause
