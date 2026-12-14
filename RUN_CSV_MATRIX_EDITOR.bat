@echo off
setlocal
cd /d "%~dp0"

REM Large CSV Matrix Editor v0.23.1 launcher
REM Core editing uses the standard library. Signal processing needs numpy and scipy.

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw -3 "%~dp0csv_matrix_editor.py" %*
    exit /b 0
)

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0csv_matrix_editor.py" %*
    exit /b 0
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 "%~dp0csv_matrix_editor.py" %*
    exit /b %errorlevel%
)

where python >nul 2>nul
if %errorlevel%==0 (
    python "%~dp0csv_matrix_editor.py" %*
    exit /b %errorlevel%
)

echo.
echo Python 3 was not found.
echo Install Python 3.11 or newer from python.org, then run this BAT again.
echo During installation, enable "Add Python to PATH".
echo.
pause
exit /b 1
