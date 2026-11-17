@echo off
setlocal
py -3 -V >nul 2>&1
if not errorlevel 1 (
    py -3 -B "%~dp0app\workbench.py"
) else (
    python -B "%~dp0app\workbench.py"
)
if errorlevel 1 pause
