@echo off
title 3D-Me processing server
cd /d "%~dp0"
if not exist .venv (
  echo Creating Python environment...
  py -3 -m venv .venv || python -m venv .venv
  call .venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
)
echo.
echo In the phone app, set the server URL to http://THIS-PC-IP:8000
ipconfig | findstr /c:"IPv4"
echo.
python -m threedme.server --config config.yaml
pause
