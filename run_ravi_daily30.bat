@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found on PATH.
  echo Install Python 3 and make sure the python command works in Command Prompt.
  pause
  exit /b 1
)

echo Running Ravi daily job shortlist generator...
python ravi_auto_apply_daily30.py --verbose

echo.
echo Done.
echo Output folder: %~dp0output
pause
