@echo off
setlocal EnableExtensions DisableDelayedExpansion
title SplatMend - Gaussian Repair Studio
cd /d "%~dp0"

echo Starting SplatMend on http://127.0.0.1:8766/
echo The browser will open automatically. Keep this window open while using the tool.
echo Press Ctrl+C here when you want to stop SplatMend.
echo.

call "%~dp0run_studio.cmd" --port 8766
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo.
  echo SplatMend could not start. See the message above for the exact cause.
  pause
)
exit /b %EXIT_CODE%
