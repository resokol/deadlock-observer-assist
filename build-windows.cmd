@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -File release\windows\build.ps1 %*
exit /b %errorlevel%
