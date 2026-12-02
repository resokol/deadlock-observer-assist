@echo off
setlocal
cd /d "%~dp0"
where node.exe >nul 2>&1 || (
  echo Node.js is not installed or not in PATH.
  choice /C YN /M "Install official Node.js LTS using winget"
  if errorlevel 2 goto end
  winget install --id OpenJS.NodeJS.LTS --exact --source winget --accept-package-agreements --accept-source-agreements
  if errorlevel 1 goto fail
  echo If Node.js is still not found, reopen START.cmd.
)
if exist "%ProgramFiles%\nodejs\node.exe" set "PATH=%ProgramFiles%\nodejs;%PATH%"
node.exe wizard.cjs
if errorlevel 1 goto fail
goto end
:fail
echo Setup did not finish. See build.log if present.
:end
pause
