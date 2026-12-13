@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto fallback
py -3.11 "%~dp0gui.py"
goto done
:fallback
python "%~dp0gui.py"
:done
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
exit /b %rc%
