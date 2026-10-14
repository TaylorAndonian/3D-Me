@echo off
title 3D-Me public site
cd /d "%~dp0"
set "CF="
where cloudflared >nul 2>nul && set "CF=cloudflared"
if not defined CF if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\cloudflared.exe" set "CF=%LOCALAPPDATA%\Microsoft\WinGet\Links\cloudflared.exe"
if not defined CF if exist "%ProgramFiles(x86)%\cloudflared\cloudflared.exe" set "CF=%ProgramFiles(x86)%\cloudflared\cloudflared.exe"
if not defined CF if exist "%ProgramFiles%\cloudflared\cloudflared.exe" set "CF=%ProgramFiles%\cloudflared\cloudflared.exe"
if not defined CF (
  echo Installing cloudflared with winget...
  winget install --id Cloudflare.cloudflared -e
  if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\cloudflared.exe" set "CF=%LOCALAPPDATA%\Microsoft\WinGet\Links\cloudflared.exe"
  if exist "%ProgramFiles(x86)%\cloudflared\cloudflared.exe" set "CF=%ProgramFiles(x86)%\cloudflared\cloudflared.exe"
  if exist "%ProgramFiles%\cloudflared\cloudflared.exe" set "CF=%ProgramFiles%\cloudflared\cloudflared.exe"
)
if not defined CF ( echo cloudflared not found. Close this window and run it again. & pause & exit /b 1 )
echo Starting local web server on port 8080 (serves only the site folder)...
start "3D-Me web server" /min powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0serve-site.ps1"
timeout /t 2 >nul
if exist tunnel.log del tunnel.log
echo.
echo Opening public tunnel. Look for the https://....trycloudflare.com link below.
echo Keep this window open. Close it (and the minimized server window) to take the site offline.
echo.
"%CF%" tunnel --url http://127.0.0.1:8080 --logfile "%~dp0tunnel.log"
pause
