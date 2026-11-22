@echo off
rem Git checks out this script with Windows line endings.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>nul
if errorlevel 1 goto python_fallback
py -3 -m venv .venv
if errorlevel 1 goto failed
goto install
:python_fallback
python -m venv .venv
if errorlevel 1 goto failed
:install
".venv\Scripts\python.exe" -m pip install .
if errorlevel 1 goto failed
echo Установка завершена. Запустите run-windows.cmd.
exit /b 0
:failed
echo Не удалось установить программу. Нужны Python 3.11 или новее и доступ к PyPI.
pause
exit /b 1
