@echo off
setlocal
pushd "%~dp0app"
py -3 -B preview.py
set "EXITCODE=%ERRORLEVEL%"
popd
if not "%EXITCODE%"=="0" (
  echo.
  echo FACS Lab Workbench failed to start. Error code: %EXITCODE%
  echo Run: py -3 --version
  pause
)
exit /b %EXITCODE%
