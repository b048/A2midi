@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
  py -3.11 "%~dp0start_windows.py" %*
  exit /b %errorlevel%
)
python "%~dp0start_windows.py" %*
exit /b %errorlevel%
