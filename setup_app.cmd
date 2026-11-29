@echo off
rem Creates ScanMerge's own small Python environment (.venv) with the Qt user interface (PySide6).
rem The processing scripts run in a separate Python (set in the app's Preferences), which is not changed.
rem Uses the first Python it finds: SCANMERGE_PYTHON, the goris Miniforge environment, "py -3", "python".
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
set "BASE_PY="
if defined SCANMERGE_PYTHON if exist "%SCANMERGE_PYTHON%" set "BASE_PY=%SCANMERGE_PYTHON%"
if not defined BASE_PY if exist "%USERPROFILE%\AppData\Local\miniforge3\envs\goris\python.exe" set "BASE_PY=%USERPROFILE%\AppData\Local\miniforge3\envs\goris\python.exe"
if not defined BASE_PY for /f "delims=" %%P in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do set "BASE_PY=%%P"
if not defined BASE_PY for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)" 2^>nul') do set "BASE_PY=%%P"
if not defined BASE_PY (
  echo No Python found. Install Python 3.10 or newer ^(python.org or Miniforge^), then run this again.
  pause
  exit /b 2
)
echo Using "%BASE_PY%"
"%BASE_PY%" -m venv .venv
if errorlevel 1 (
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check PySide6-Essentials
if errorlevel 1 (
  pause
  exit /b 1
)
echo.
echo Done. Start the app with "START SCANMERGE.cmd".
pause
