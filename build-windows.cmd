@echo off
rem Git checks out this script with Windows line endings.
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -File release\windows\build.ps1 %*
exit /b %errorlevel%
