@echo off
setlocal
cd /d "%~dp0"

where py.exe >nul 2>nul
if not errorlevel 1 (
  set "PY=py -3"
) else (
  set "PY=python"
)

%PY% -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
  echo Python 3.10 or newer is required.
  pause
  exit /b 1
)

%PY% -m pip install --upgrade --target .build_tools pyinstaller
if errorlevel 1 goto failed

set "PYTHONPATH=%CD%\.build_tools;%PYTHONPATH%"
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name "COTW Population Viewer" --add-data "fur_tables.json;." --add-data "diamond_thresholds.json;." cotw_viewer.py
if errorlevel 1 goto failed

if exist "COTW-Population-Viewer-Windows.zip" del "COTW-Population-Viewer-Windows.zip"
powershell -NoProfile -Command "Compress-Archive -Path 'dist\COTW Population Viewer.exe','README.md' -DestinationPath 'COTW-Population-Viewer-Windows.zip' -Force"
if errorlevel 1 goto failed

echo Build complete: dist\COTW Population Viewer.exe
echo Release package: COTW-Population-Viewer-Windows.zip
pause
exit /b 0

:failed
echo Build failed. Check the error above.
pause
exit /b 1
