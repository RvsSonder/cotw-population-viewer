@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PYTHON%" set "PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%PYTHON%" set "PYTHON=python.exe"
"%PYTHON%" -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
  where py.exe >nul 2>nul
  if not errorlevel 1 py -3 -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>&1
  if not errorlevel 1 (
    echo Starting COTW Population Viewer. Leave this window open while the app runs.
    py -3 "%~dp0cotw_viewer.py"
    if errorlevel 1 echo The viewer exited with an error. Check viewer_error.log in this folder.
    pause
    exit /b
  )
  echo Python 3.10 or newer was not found.
  echo Install Python from python.org, then run this file again.
  pause
  exit /b 1
)
echo Starting COTW Population Viewer. Leave this window open while the app runs.
"%PYTHON%" "%~dp0cotw_viewer.py"
if errorlevel 1 echo The viewer exited with an error. Check viewer_error.log in this folder.
if not errorlevel 1 echo The viewer has closed.
pause
