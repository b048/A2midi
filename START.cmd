@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto fallback
py -3.11 "%~dp0start_windows.py" %*
goto done
:fallback
python "%~dp0start_windows.py" %*
:done
set "rc=%errorlevel%"
if "%~1"=="" pause
exit /b %rc%
