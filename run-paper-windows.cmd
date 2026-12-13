@echo off
setlocal
cd /d "%~dp0"
set "DHM_PAPER_SOURCE_ASSETS=%LOCALAPPDATA%\Programs\Deadlock HUD Manager"
if not "%~1"=="" set "DHM_PAPER_SOURCE_ASSETS=%~f1"
if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.103\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.102\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.101\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.100\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.99\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.98\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.97\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.96\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.95\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.94\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.93\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.92\normal.vpk" if not exist "%DHM_PAPER_SOURCE_ASSETS%\Panorama\0.4.91\normal.vpk" (
  echo HUD Manager 0.4.91-0.4.103 packs not found. Using the source cache if available.
  echo For a custom install, drag the installed program folder onto this file.
)
rem Use the new decoder with the installed runtime, without changing the installation.
set "DHM_TV=%DHM_PAPER_SOURCE_ASSETS%\_internal\observer_assist\source_tv"
if exist "%DHM_TV%\node.exe" set "PATH=%DHM_TV%;%PATH%"
if not exist "observer_assist\source_tv\node_modules" if exist "%DHM_TV%\node_modules\@deademx\deadlock" (
  xcopy "%DHM_TV%\node_modules" "observer_assist\source_tv\node_modules" /E /I /Q >nul
  if errorlevel 1 exit /b 1
)
call run-windows.cmd
exit /b %errorlevel%
