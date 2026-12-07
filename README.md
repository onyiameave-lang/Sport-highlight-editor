# Sports Highlight Editor

A command-line editor for creating draft highlight videos from a video file you provide or a source you are authorized to download and edit. It supports basketball, volleyball, cricket, tennis, soccer, baseball, hockey and American football.

The editor uses captions, audio peaks and sampled visual motion to find candidate moments, then cuts and joins selected clips with FFmpeg. It can also create a thumbnail and a YouTube title/description draft. It does not identify plays with human-level understanding: always review the selected moments and the finished video yourself.

## What it creates

Each video gets its own folder under `output/<sport>/` containing:

```text
<video-name>/
  source/                 # downloaded or supplied source and captions
  clips/                  # selected segments
  final_highlight.mp4
  thumbnail.jpg
  upload_pack.txt         # title ideas, description and tags
  metadata.json
  windows_used.json
  selection_report.json   # combined-mode scores, when available
```

## Requirements

- Python 3.11 or 3.12 (recommended for broad package compatibility)
- FFmpeg and ffprobe
- Node.js 22+ or Deno for YouTube extraction through yt-dlp
- An internet connection to retrieve YouTube sources/captions or install packages

For sources you own or are licensed to edit, a local video file can be used instead of downloading from YouTube. FFmpeg and yt-dlp do not grant permission to reuse footage. A public replay may still be copyrighted or claimed; verify the footage, music, logos, and other assets before publishing or monetizing.

## Easy setup for Windows

This is a computer program, not a website. You only need to set it up once on each Windows computer:

1. Open the GitHub project page, choose **Code**, then **Download ZIP**. Extract the ZIP to a normal folder, such as Documents. You do not need to install Git.
2. Install [Python 3.12](https://www.python.org/downloads/windows/) and [Node.js 22 or newer](https://nodejs.org/). During Python setup, include the Python Launcher or add Python to PATH. Download a Windows build of [FFmpeg](https://ffmpeg.org/download.html) that includes both `ffmpeg.exe` and `ffprobe.exe`. Either add FFmpeg to Windows PATH, or extract it and copy everything inside its `bin` folder into `tools\ffmpeg\bin` inside this project folder.
3. Double-click `setup_windows.bat`. It checks for the required tools and installs the project packages. If it reports a missing tool, follow the link it prints, install the tool, then run setup again.
4. Double-click `Run Basketball Highlights.bat`. Paste a YouTube URL or the full path to a local video file you have permission to edit. For local files, paste the path without quotation marks.
5. Wait for processing to finish, then open `output\basketball` inside the project folder. The default run looks across the source video for candidate moments and targets about 20 minutes of highlights. Review the full result; automated selection can miss good plays or include poor cuts.

Keep the black setup or run window open while it is working. Full games can take a long time to download and process. The program does not upload videos automatically. Only use footage and other assets you have permission to edit and share.

## Install

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e .
```

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e .
```

Install FFmpeg using your operating system's package manager or the official FFmpeg download page, then make sure both `ffmpeg` and `ffprobe` are on `PATH`. For YouTube extraction, install a supported JavaScript runtime. See the [yt-dlp installation guide](https://github.com/yt-dlp/yt-dlp/wiki/Installation) and its [JavaScript runtime guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS).

Optional local transcription (needed when usable English captions are not available):

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[transcription]"
```

On macOS/Linux, replace the interpreter path with `.venv/bin/python`. Local transcription downloads a speech-recognition model the first time it runs and can be slow on long games. Some platforms/Python versions may not have a compatible `faster-whisper` dependency wheel; use Python 3.11/3.12 in that case.

## Run a sport launcher

Replace `VIDEO_URL` with a source you are authorized to use:

```powershell
python basketball_highlights.py "VIDEO_URL" --minutes 10 --quality high --selection-mode combined
python volleyball_highlights.py "VIDEO_URL" --minutes 10 --quality high --selection-mode combined
python cricket_highlights.py "VIDEO_URL" --minutes 10 --quality high --selection-mode combined
python tennis_highlights.py "VIDEO_URL" --minutes 10 --quality high --selection-mode combined
```

Other launchers are `soccer_highlights.py`, `baseball_highlights.py`, `hockey_highlights.py`, and `american_football_highlights.py`.

To process a local video instead of downloading it:

```powershell
python basketball_highlights.py --source-video ".\path\to\your_video.mp4" --minutes 10 --quality high --selection-mode combined
```

If FFmpeg is not on `PATH`, specify it with `--ffmpeg "C:\path\to\ffmpeg.exe"`.

### Common options

- `--minutes 10` sets the approximate output duration.
- `--quality low|standard|high|maximum` controls encoding quality and speed.
- `--selection-mode combined` combines transcript matches, audio energy and visual-motion checks. Some launchers use this by default.
- `--selection-mode captions` selects using sport-related caption text.
- `--whisper-model tiny|base|small|medium|large-v3` selects local transcription size if transcription is needed.
- `--windows-file reviewed_windows.json` supplies manually reviewed `[start_seconds, duration_seconds]` clip ranges.
- `--no-watermark` disables the configured channel logo. `--watermark path.png` selects a different transparent logo.
- `--music path.mp3` adds a music bed. Use audio you have permission to use.
- `--voiceover path.wav` mixes narration with the source audio.
- `--mute` removes source audio.

Run `python basketball_highlights.py --help` for the complete option list.

## YouTube and publication

The generated `upload_pack.txt` is a draft. Review the title and description, watch the whole output, correct any bad cuts, check claims/attributions, and confirm you have the required rights before uploading. Automated moment selection is a convenience, not a guarantee that every selected segment is a highlight or that a video is copyright-safe. This software does not bypass Content ID or remove a rights holder's watermark.

## Project files

- `sports_highlights.py`: shared processing and command-line engine
- `*_highlights.py`: sport-specific launchers
- `tests/`: automated checks
- `pyproject.toml` and `requirements.txt`: Python package dependencies

The default basketball launcher refers to the original creator's watermark file, which is intentionally not included. Add your own transparent logo and pass it with `--watermark path.png`, or use `--no-watermark`. Optional NBA play-by-play data is also not included; NBA selection can run without it.

Private source videos, generated output, media assets, virtual environments, caches and FFmpeg binaries are excluded from Git by `.gitignore`. Keep API keys and credentials in environment variables; never commit them. Android/Termux use is experimental and may require device-specific FFmpeg and Python setup; local transcription package support varies by device.
