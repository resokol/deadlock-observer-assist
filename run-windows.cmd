@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto run
call setup-windows.cmd
if errorlevel 1 exit /b 1
:run
".venv\Scripts\python.exe" -m observer_assist %*
if errorlevel 1 goto failed
exit /b 0
:failed
echo Программа завершилась с ошибкой. Подробности выше.
pause
exit /b 1
