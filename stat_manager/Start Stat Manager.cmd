@echo off
cd /d "%~dp0.."
where py >nul 2>&1
if errorlevel 1 (
  python -m stat_manager.stat_manager_ui
) else (
  py -3 -m stat_manager.stat_manager_ui
)
if errorlevel 1 pause
