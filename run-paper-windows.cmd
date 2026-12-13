@echo off
setlocal
cd /d "%~dp0"
set "DHM_PAPER_SOURCE_ASSETS=%LOCALAPPDATA%\Programs\Deadlock HUD Manager"
if not "%~1"=="" set "DHM_PAPER_SOURCE_ASSETS=%~f1"
if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.95\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.94\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.93\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.92\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.91\normal.vpk" (
  echo HUD Manager 0.4.91-0.4.95 packs not found. Using the source cache if available.
  echo For a custom install, drag the installed program folder onto this file.
)
call run-windows.cmd
exit /b %errorlevel%
