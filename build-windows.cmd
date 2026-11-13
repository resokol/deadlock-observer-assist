@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto build
call setup-windows.cmd
if errorlevel 1 exit /b 1
:build
".venv\Scripts\python.exe" -m pip install ".[dev]"
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pytest -q
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --windowed --collect-data observer_assist --name DeadlockObserverAssist launcher.py
if errorlevel 1 goto failed
echo Готово: dist\DeadlockObserverAssist\DeadlockObserverAssist.exe
echo Переносите папку DeadlockObserverAssist целиком.
exit /b 0
:failed
echo Сборка не завершена. Проверьте сообщение выше.
pause
exit /b 1
