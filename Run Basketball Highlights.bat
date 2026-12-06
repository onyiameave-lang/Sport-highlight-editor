@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Setup has not been run yet. Double-click setup_windows.bat first.
    echo.
    pause
    exit /b 1
)

echo Basketball Highlights
echo Paste a YouTube URL or the full path to a local video you have permission to edit.
echo For a local file, do not wrap the path in quotation marks.
echo.
set /p "VIDEO_SOURCE=Video URL or file path: "
if not defined VIDEO_SOURCE (
    echo No video was entered.
    echo.
    pause
    exit /b 1
)

echo.
echo Finding candidate highlights across the source video.
echo The reel will target about 20 minutes and will be saved under output\basketball.
echo This can take a while for a full game. Keep this window open.
echo.

set "FFMPEG_ARGS="
if exist "tools\ffmpeg\bin\ffmpeg.exe" set "FFMPEG_ARGS=--ffmpeg tools\ffmpeg\bin\ffmpeg.exe"

if /i "%VIDEO_SOURCE:~0,4%"=="http" (
    ".venv\Scripts\python.exe" basketball_highlights.py "%VIDEO_SOURCE%" --minutes 20 --quality high --selection-mode combined --no-watermark %FFMPEG_ARGS%
) else (
    ".venv\Scripts\python.exe" basketball_highlights.py --source-video "%VIDEO_SOURCE%" --minutes 20 --quality high --selection-mode combined --no-watermark %FFMPEG_ARGS%
)

if errorlevel 1 goto :failed
echo.
echo Finished. Open the output\basketball folder to review the video.
echo Watch the whole reel before sharing or publishing it.
echo.
pause
exit /b 0

:failed
echo.
echo The run did not finish. Read the error above. If it mentions missing captions,
echo install the optional transcription package as described in README.md.
echo.
pause
exit /b 1
