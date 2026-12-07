@echo off
setlocal
cd /d "%~dp0"

echo Sports Highlight Editor - Windows setup
echo.

set "PYTHON_CMD="
py -3.12 --version >nul 2>&1
if not errorlevel 1 set "PYTHON_CMD=py -3.12"
if not defined PYTHON_CMD (
    py -3.11 --version >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=py -3.11"
)
if not defined PYTHON_CMD set "PYTHON_VERSION="
if not defined PYTHON_CMD for /f "tokens=2" %%V in ('python --version 2^>nul') do set "PYTHON_VERSION=%%V"
if "%PYTHON_VERSION:~0,4%"=="3.12" set "PYTHON_CMD=python"
if "%PYTHON_VERSION:~0,4%"=="3.11" set "PYTHON_CMD=python"
if not defined PYTHON_CMD (
    echo Python 3.11 or 3.12 was not found.
    echo Install it from https://www.python.org/downloads/windows/
    echo Include the Python Launcher or add Python to PATH, then reopen this folder and try again.
    goto :failed
)

set "FFMPEG_EXE="
if exist "tools\ffmpeg\bin\ffmpeg.exe" set "FFMPEG_EXE=%CD%\tools\ffmpeg\bin\ffmpeg.exe"
if not defined FFMPEG_EXE (
    for /f "delims=" %%F in ('where ffmpeg.exe 2^>nul') do if not defined FFMPEG_EXE set "FFMPEG_EXE=%%F"
)
if not defined FFMPEG_EXE (
    echo FFmpeg was not found. Setup will download and install it automatically.
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "tools\install_ffmpeg.ps1"
    if errorlevel 1 (
        echo Automatic FFmpeg setup failed. Check your internet connection and try again.
        goto :failed
    )
    set "FFMPEG_EXE=%CD%\tools\ffmpeg\bin\ffmpeg.exe"
)

for %%F in ("%FFMPEG_EXE%") do set "FFPROBE_EXE=%%~dpFffprobe.exe"
if not exist "%FFPROBE_EXE%" (
    echo ffprobe was not found.
    echo Use a Windows FFmpeg build that includes both ffmpeg.exe and ffprobe.exe.
    goto :failed
)

set "NODE_MAJOR="
for /f "tokens=1 delims=v." %%A in ('node --version 2^>nul') do set "NODE_MAJOR=%%A"
if not defined NODE_MAJOR (
    echo Node.js was not found.
    echo Install Node.js 22 or newer from https://nodejs.org/
    goto :failed
)
if %NODE_MAJOR% LSS 22 (
    echo Node.js 22 or newer is required. Found version %NODE_MAJOR%.
    echo Update Node.js from https://nodejs.org/
    goto :failed
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating the project environment...
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 goto :failed
)

echo Installing project packages. This can take a few minutes...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -m pip install -e .
if errorlevel 1 goto :failed

echo.
echo Setup is complete.
echo Double-click "Run Basketball Highlights.bat" to create a reel.
echo.
pause
exit /b 0

:failed
echo.
echo Setup could not finish. Install or fix the item shown above, then run this file again.
echo.
pause
exit /b 1
