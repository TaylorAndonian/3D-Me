@echo off
title 3D-Me processing server
cd /d "%~dp0"

rem Find a real Python 3 (the Microsoft Store "python" alias is not one)
set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info[0]==3 else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo.
  echo  Python 3 is not installed.
  echo  1. Install Python 3.12 from https://www.python.org/downloads/windows/
  echo     and TICK "Add python.exe to PATH" on the first installer screen.
  echo  2. Then double-click start_server.bat again.
  echo.
  pause
  exit /b 1
)

if not exist .venv\Scripts\python.exe (
  echo Creating Python environment...
  %PY% -m venv .venv || goto :fail
)
call .venv\Scripts\activate.bat

rem Install / update packages (marker is versioned: a new release re-installs)
if not exist .venv\installed-0.5.ok (
  echo Installing packages - the first time takes a few minutes...
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt || goto :fail
  echo ok> .venv\installed-0.5.ok
)

echo.
echo  Dashboard on this PC:  http://localhost:8000
echo  In the phone app set the server URL to http://THIS-PC-IP:8000 using:
ipconfig | findstr /c:"IPv4"
echo.
python -m threedme.server --config config.yaml
pause
exit /b 0

:fail
echo.
echo  Setup failed - see the messages above.
pause
exit /b 1
