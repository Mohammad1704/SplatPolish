@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo The app's Python environment is missing. Run setup_app.cmd once, then start again.
  pause
  exit /b 2
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0app\main.py" %*
