@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=C:\Users\zhouweitian\AppData\Local\Programs\Python\Python312\python.exe"

if exist "%PYTHON_EXE%" (
  "%PYTHON_EXE%" .\run_player.py
  goto :after_run
)

where python >nul 2>nul
if not errorlevel 1 (
  python .\run_player.py
  goto :after_run
)

where py >nul 2>nul
if not errorlevel 1 (
  py -3 .\run_player.py
  goto :after_run
)

echo Python was not found.
echo Tried:
echo   %PYTHON_EXE%
echo   python
echo   py -3
exit /b 1

:after_run
if errorlevel 1 (
  echo.
  echo Player failed to start. See data\logs\player_error.log if it exists.
  pause
)
