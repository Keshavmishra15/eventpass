@echo off
cd /d "%~dp0"
venv\Scripts\python.exe tools\make_qr.py
pause