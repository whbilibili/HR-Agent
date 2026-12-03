@echo off
setlocal
cd /d "%~dp0"

py -3.12 --version >nul 2>&1
if not errorlevel 1 (
    py -3.12 server.py --open
    goto finished
)

python -c "import sys; sys.exit(sys.version_info.major != 3)" >nul 2>&1
if not errorlevel 1 (
    python server.py --open
    goto finished
)

py -3 --version >nul 2>&1
if not errorlevel 1 (
    py -3 server.py --open
    goto finished
)

echo Python 3 is required to start Onboard.
pause
exit /b 1

:finished
if errorlevel 1 pause
