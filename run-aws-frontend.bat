@echo off
cd /d "%~dp0"
echo Serving the AWS-connected frontend at http://127.0.0.1:5500
 echo Ensure web\config.js has your deployed API URL and Cognito settings.
python -m http.server 5500 --directory web
pause
