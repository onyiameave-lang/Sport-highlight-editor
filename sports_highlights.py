"""Create a review-ready basketball highlight reel from a YouTube video.

Requires yt-dlp, FFmpeg (with libx264), and optionally the Google API client
packages if YouTube upload is enabled. The script never uploads automatically.
"""

from __future__ import annotations

import argparse
import gc
import json
import logging
import math
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Sequence
from urllib.parse import parse_qs, urlparse

LOG = logging.getLogger("sports_highlights")
DEFAULT_WORK_DIR = Path.cwd() / "output"
DEFAULT_FFMPEG = Path(shutil.which("ffmpeg") or "ffmpeg")
DEFAULT_WATERMARK = None
DEFAULT_BASKETBALL_WATERMARK = Path(__file__).resolve().parent / "assets" / "images" / "harwood_lab_watermark.png"
DEFAULT_FORMAT = (
    "bv*[height<=720][ext=mp4]+ba[ext=m4a]/"
    "b[height<=720][ext=mp4]/"
    "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[ext=mp4]"
)
SPORT_PROFILES = {
    "basketball": {"keywords": ("three", "triple", "dunk", "slam", "block", "steal", "layup", "foul", "free throw", "putback", "buzzer", "turnover", "rebound", "fast break"), "tags": ("basketball highlights", "basketball plays", "basketball game")},
    "volleyball": {"keywords": ("spike", "kill", "block", "ace", "service ace", "dig", "rally", "set point", "match point", "save", "stuff block"), "tags": ("volleyball highlights", "volleyball rallies", "volleyball game")},
    "cricket": {"keywords": ("six", "sixes", "four", "wicket", "bowled", "caught", "run out", "stumping", "boundary", "century", "hat trick", "wide", "no ball"), "tags": ("cricket highlights", "cricket wickets", "cricket match")},
    "tennis": {"keywords": ("ace", "break point", "set point", "match point", "rally", "winner", "backhand", "forehand", "volley", "tiebreak", "double fault"), "tags": ("tennis highlights", "tennis rallies", "tennis match")},
    "soccer": {"keywords": ("goal", "scores", "penalty", "free kick", "header", "save", "red card", "yellow card", "equalizer", "hat trick", "offside"), "tags": ("soccer highlights", "football goals", "soccer match")},
    "baseball": {"keywords": ("home run", "strikeout", "grand slam", "double play", "steals", "walk-off", "caught stealing", "diving catch", "triple play"), "tags": ("baseball highlights", "home runs", "baseball game")},
    "american-football": {"keywords": ("touchdown", "interception", "sack", "fumble", "field goal", "two-point conversion", "pick six", "kick return"), "tags": ("American football highlights", "football touchdowns", "football game")},
    "hockey": {"keywords": ("goal", "power play", "short-handed", "save", "hat trick", "breakaway", "penalty shot", "overtime"), "tags": ("hockey highlights", "hockey goals", "hockey game")},
}
TIMESTAMP_RE = re.compile(
    r"(?m)^(\d{2,}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*"
    r"(\d{2,}:\d{2}:\d{2}[,.]\d{3})"
)


def run(
    command: Sequence[str],
    timeout_seconds: float | None = None,
    *,
    live: bool = False,
    capture_stdout: bool = True,
) -> str:
    """Run a child process and include its output in useful failure logs."""
    LOG.debug("Running: %s", shlex.join([str(arg) for arg in command]))
    common = {
        "check": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout_seconds,
    }
    if live:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE if capture_stdout else None,
            stderr=None,
            **common,
        )
        return (result.stdout or "").strip()
    result = subprocess.run(command, capture_output=True, **common)
    return (result.stdout or "").strip()


def require_file(path: Path, label: str) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"{label} not found: {path}")


def resolve_ffmpeg(path: Path) -> Path:
    """Resolve an explicit executable path or a command available on PATH."""
    found = shutil.which(str(path))
    if found:
        return Path(found)
    if path.is_file():
        return path.resolve()
    raise FileNotFoundError(
        f"FFmpeg executable not found: {path}. Install FFmpeg and add it to PATH, "
        "or pass --ffmpeg with the executable path."
    )


def yt_dlp_runtime_args() -> list[str]:
    """Choose an installed yt-dlp JavaScript runtime when Deno is absent."""
    if shutil.which("deno"):
        return []  # yt-dlp enables Deno by default
    if shutil.which("node"):
        return ["--js-runtimes", "node"]
    if shutil.which("quickjs") or shutil.which("qjs"):
        return ["--js-runtimes", "quickjs"]
    return []


def source_title(video_path: Path) -> str:
    """Use yt-dlp's source title metadata when it exists; otherwise use the file name."""
    info_path = video_path.with_suffix(".info.json")
    if info_path.is_file():
        try:
            payload = json.loads(info_path.read_text(encoding="utf-8"))
            title = payload.get("title")
            if isinstance(title, str) and title.strip():
                return title.strip()
        except (OSError, json.JSONDecodeError):
            LOG.warning("Could not read source title metadata: %s", info_path)
    return video_path.stem.replace("_", " ").strip()


def source_description(video_path: Path) -> str:
    """Read the source description from yt-dlp metadata when available."""
    info_path = video_path.with_suffix(".info.json")
    if not info_path.is_file():
        return ""
    try:
        payload = json.loads(info_path.read_text(encoding="utf-8"))
        value = payload.get("description", "")
        return value.strip() if isinstance(value, str) else ""
    except (OSError, json.JSONDecodeError):
        LOG.warning("Could not read source description metadata: %s", info_path)
        return ""


NBA_TEAM_NAMES = {
    "ATL": "Atlanta Hawks", "BOS": "Boston Celtics", "BKN": "Brooklyn Nets",
    "CHA": "Charlotte Hornets", "CHI": "Chicago Bulls", "CLE": "Cleveland Cavaliers",
    "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets", "DET": "Detroit Pistons",
    "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers",
    "LAC": "Los Angeles Clippers", "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies",
    "MIA": "Miami Heat", "MIL": "Milwaukee Bucks", "MIN": "Minnesota Timberwolves",
    "NOP": "New Orleans Pelicans", "NYK": "New York Knicks", "OKC": "Oklahoma City Thunder",
    "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers", "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs",
    "TOR": "Toronto Raptors", "UTA": "Utah Jazz", "WAS": "Washington Wizards",
}


def nba_pbp_context(play_by_play_path: Path | None) -> dict[str, str]:
    """Read matchup/date labels from the NBA annotation rows for upload metadata."""
    if play_by_play_path is None:
        return {}
    require_file(play_by_play_path, "NBA play-by-play JSONL")
    teams: dict[str, str] = {}
    game_date = ""
    with play_by_play_path.open(encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            game_date = game_date or str(row.get("game_date", ""))
            tricode = str(row.get("teamTricode", "")).upper()
            location = str(row.get("location", "")).lower()
            if tricode in NBA_TEAM_NAMES and location in {"h", "v"}:
                teams[location] = NBA_TEAM_NAMES[tricode]
            if len(teams) == 2 and game_date:
                break
    context: dict[str, str] = {}
    if "v" in teams and "h" in teams:
        context["matchup"] = f"{teams['v']} vs. {teams['h']}"
    if game_date:
        context["game_date"] = game_date
    return context


def build_upload_metadata(
    input_title: str,
    sport: str,
    channel_name: str,
    selection_method: str,
    *,
    custom_title: str | None = None,
    custom_description: str | None = None,
    nba_context: dict[str, str] | None = None,
    source_summary: str = "",
) -> dict[str, object]:
    """Create editable title choices, a description, and tags for the upload pack."""
    parts = [part.strip() for part in input_title.split("|") if part.strip()]
    cleaned_parts = [re.sub(r"^\s*\[[^]]+\]\s*", "", part).strip() for part in parts]
    cleaned_parts = [re.sub(r"\b(full game|full match|full replay)\b", "", part, flags=re.I).strip(" -|") for part in cleaned_parts]
    cleaned_parts = [part for part in cleaned_parts if part and not re.search(r"\b(ESPN|NBA on|live stream)\b", part, re.I)]
    matchup = next((part for part in cleaned_parts if re.search(r"\bvs\.?\b", part, re.I)), "")
    if not matchup and nba_context:
        matchup = nba_context.get("matchup", "")
    event = next((part for part in cleaned_parts if part != matchup and (re.search(r"\b(19|20)\d{2}\b", part) or re.search(r"\b(finals|playoffs|game|match|championship|classic)\b", part, re.I))), "")
    if event and nba_context and nba_context.get("game_date") and not re.search(r"\b(19|20)\d{2}\b", event):
        event = f"{nba_context['game_date'][:4]} {event}"
    short_matchup = matchup
    if matchup:
        short_matchup = re.sub(r"\b(?:Cleveland|Golden State|Oklahoma City|Los Angeles|New York|San Antonio|New Orleans|Oklahoma|Philadelphia|Portland|Toronto|Milwaukee|Minnesota|Indiana|Washington|Charlotte|Memphis|Sacramento|Phoenix|Orlando|Brooklyn|Atlanta|Detroit|Houston|Dallas|Denver|Utah|Chicago|Miami|Boston)\s+(?=(?:Cavaliers|Warriors|Thunder|Lakers|Clippers|Knicks|Spurs|Pelicans|76ers|Trail Blazers|Raptors|Bucks|Timberwolves|Pacers|Wizards|Hornets|Grizzlies|Kings|Suns|Magic|Nets|Hawks|Pistons|Rockets|Mavericks|Nuggets|Jazz|Bulls|Heat|Celtics)\b)", "", matchup, flags=re.I)
    sport_name = sport.replace("-", " ").title()
    clean_source_title = " | ".join(cleaned_parts) or input_title
    clean_source = clean_source_title
    if nba_context and nba_context.get("matchup") and nba_context["matchup"].casefold() not in clean_source.casefold():
        clean_source += f" | {nba_context['matchup']}"
        if nba_context.get("game_date"):
            clean_source += f" ({nba_context['game_date']})"
    matchup_label = short_matchup or matchup or input_title

    def trim(value: str, limit: int = 100) -> str:
        value = re.sub(r"\s+", " ", value).strip(" |:-")
        if len(value) <= limit:
            return value
        shortened = value[: limit + 1].rsplit(" ", 1)[0]
        return shortened.rstrip(" |:-")

    story_hook = ""
    if sport == "basketball" and source_summary:
        stat_match = re.search(
            r"\b([A-Z][a-zA-Z.'-]*(?:\s+[A-Z][a-zA-Z.'-]*)?)\s+(?:knocks? down|hits|drains|makes|scores)\s+(\d+)\s+(threes?|three-pointers?|points|rebounds|assists)\b",
            source_summary,
        )
        if stat_match:
            story_hook = f"{stat_match.group(1)}: {stat_match.group(2)} {stat_match.group(3).title()}"
            if re.search(r"game[- ]winner", source_summary, re.I):
                story_hook += " & Game-Winner"
    if story_hook and matchup_label:
        title_options = [
            trim(f"{story_hook} | {matchup_label}"),
            trim(f"{event or 'NBA'} Highlights | {matchup_label}"),
            trim(clean_source_title),
        ]
    elif event:
        title_options = [
            trim(f"{event} Highlights | {matchup_label}"),
            trim(f"{matchup or matchup_label} | {event} Highlights"),
            trim(f"{matchup_label} | Best {sport_name} Plays"),
        ]
    else:
        title_options = [
            trim(f"{matchup_label} | {sport_name} Highlights"),
            trim(f"{matchup or matchup_label} | Best {sport_name} Plays"),
            trim(f"{matchup_label} | Key Moments"),
        ]
    if custom_title and custom_title.strip():
        title_options.insert(0, trim(custom_title.strip()))
    title_options = list(dict.fromkeys(title_options))[:3]
    title = title_options[0]
    if story_hook and matchup and nba_context and nba_context.get("game_date"):
        description_matchup = re.sub(r"\s+vs\.?\s+", " and ", matchup, flags=re.I)
        description_intro = (
            f"A highlight edit from the {event or nba_context['game_date'][:4] + ' NBA game'} "
            f"between {description_matchup}, featuring {story_hook}."
        )
    else:
        description_intro = f"A {sport_name.lower()} highlight edit from {clean_source}."
        if story_hook:
            description_intro += f" Key story: {story_hook}."
    description = (custom_description.strip() if custom_description and custom_description.strip() else
        f"{description_intro}\n\n"
        f"Follow {channel_name} for more {sport_name.lower()} highlights and breakdowns.")
    return {
        "title": title,
        "title_options": title_options,
        "description": description,
        "tags": [channel_name, *SPORT_PROFILES[sport]["tags"]],
        "selection_method": selection_method,
        "source_title": input_title,
        "thumbnail_headline": (story_hook or matchup_label)[:48],
        "thumbnail_subtitle": (matchup_label if story_hook else event or f"{sport_name} Highlights")[:48],
    }


def _ffmpeg_filter_path(path: Path) -> str:
    value = path.resolve().as_posix().replace(":", r"\:").replace("'", r"\'")
    return f"'{value}'"


def generate_thumbnail(
    video_path: Path,
    output_path: Path,
    windows: list[tuple[float, float]],
    selection_report: list[dict[str, object]],
    metadata: dict[str, object],
    ffmpeg: Path,
    watermark: Path | None = None,
    background_image: Path | None = None,
) -> Path:
    """Save a 1280x720 title card from a selected frame or custom image background."""
    if not windows and background_image is None:
        raise ValueError("Cannot generate a thumbnail without selected clips")
    if background_image is None:
        selected_rows = [row for row in selection_report if row.get("selected")]
        pbp_rows = [row for row in selected_rows if row.get("nba_play_by_play_match")]
        chosen = max(
            (pbp_rows or selected_rows),
            key=lambda row: float(row.get("combined_score", 0.0)),
            default=None,
        )
        chosen_start = float(chosen["start_seconds"]) if chosen else float(windows[0][0])
        index = min(range(len(windows)), key=lambda i: abs(windows[i][0] - chosen_start))
        timestamp = sum(duration for _start, duration in windows[:index]) + windows[index][1] * 0.45
    headline = str(metadata.get("thumbnail_headline") or metadata.get("title") or "Sports Highlights")
    subtitle = str(metadata.get("thumbnail_subtitle") or "")
    text_path = output_path.with_name("thumbnail_text.txt")
    text_path.write_text("\n".join(part.upper() for part in (headline, subtitle) if part), encoding="utf-8")
    fonts = (
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/data/data/com.termux/files/usr/share/fonts/DejaVuSans-Bold.ttf"),
    )
    font = next((path for path in fonts if path.is_file()), None)
    filters = [
        "scale=1280:720:force_original_aspect_ratio=increase",
        "crop=1280:720",
        "drawbox=x=0:y=ih-202:w=iw:h=202:color=black@0.62:t=fill",
        "drawbox=x=54:y=ih-202:w=10:h=202:color=0xF28C28@1:t=fill",
    ]
    if font is not None:
        filters.append(
            f"drawtext=fontfile={_ffmpeg_filter_path(font)}:textfile={_ffmpeg_filter_path(text_path)}:"
            "x=84:y=h-188:fontsize=54:line_spacing=8:fontcolor=white:borderw=3:bordercolor=black"
        )
    if background_image is not None:
        command = [str(resolve_ffmpeg(ffmpeg)), "-hide_banner", "-y", "-loop", "1", "-i", str(background_image)]
    else:
        command = [str(resolve_ffmpeg(ffmpeg)), "-hide_banner", "-y", "-ss", f"{timestamp:.3f}", "-i", str(video_path)]
    if watermark is not None and watermark.is_file():
        command += ["-i", str(watermark), "-filter_complex", f"[0:v]{','.join(filters)}[base];[1:v]scale=138:-1[logo];[base][logo]overlay=W-w-30:28[vout]", "-map", "[vout]"]
    else:
        command += ["-vf", ",".join(filters)]
    command += ["-frames:v", "1", "-update", "1", "-q:v", "2", str(output_path)]
    run(command, live=True, capture_stdout=False)
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("FFmpeg did not produce the thumbnail image")
    text_path.unlink(missing_ok=True)
    return output_path


def video_id_from_url(url: str | None) -> str:
    if not url:
        return "run"
    parsed = urlparse(url)
    return (parse_qs(parsed.query).get("v") or [""])[0] or parsed.path.rstrip("/").split("/")[-1]


def folder_slug(value: str, limit: int = 64) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._-")
    return (clean[:limit].rstrip("._-") or "video")


def default_work_dir(
    sport: str,
    url: str | None,
    source_video: Path | None,
    output_root: Path | None = None,
) -> Path:
    """Choose or reuse an isolated per-video folder under the output root."""
    root = output_root or (Path.cwd() / "output")
    sport_root = root / sport
    if source_video is not None:
        return sport_root / folder_slug(source_video.stem)

    video_id = folder_slug(video_id_from_url(url))
    existing_named = sorted(sport_root.glob(f"*--{video_id}")) if sport_root.exists() else []
    if existing_named:
        return existing_named[0]
    staging_dir = sport_root / video_id
    if staging_dir.exists():
        return staging_dir
    return staging_dir


def parse_timestamp(value: str) -> float:
    parts = re.split(r"[:,.]", value)
    return (
        int(parts[0]) * 3600
        + int(parts[1]) * 60
        + int(parts[2])
        + int(parts[3]) / 1000
    )


def download_with_subs(
    url: str,
    out_dir: Path,
    ffmpeg: Path,
) -> tuple[Path, Path | None]:
    """Download video and (best-effort) subtitles without failing on subtitle 429s."""
    ffmpeg = resolve_ffmpeg(ffmpeg)
    out_dir.mkdir(parents=True, exist_ok=True)

    download_dir = out_dir / "source"
    download_dir.mkdir(parents=True, exist_ok=True)

    existing_mp4s = [
        p for p in sorted(download_dir.glob("game_source*.mp4"))
        if p.is_file() and ".f" not in p.stem and not p.name.endswith(".part")
    ]

    base_cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        *yt_dlp_runtime_args(),
        "--no-update",
        "--ffmpeg-location",
        str(ffmpeg.parent),
        "--retries",
        "10",
        "--fragment-retries",
        "10",
        "--sleep-requests",
        "1.5",
        "-P",
        str(download_dir),
        "--write-info-json",
        "-o",
        "game_source.%(ext)s",
    ]

    cached_subtitles = sorted(download_dir.glob("game_source*.srt")) + sorted(download_dir.glob("game_source*.vtt"))
    if cached_subtitles:
        LOG.info("Using cached subtitles: %s", cached_subtitles[0].name)
    else:
        LOG.info("Requesting English subtitles from YouTube (manual and auto-generated)…")
    sub_cmd = base_cmd + [
        "--skip-download",
        "--socket-timeout",
        "15",
        "--retries",
        "3",
        "--fragment-retries",
        "3",
        "--sleep-requests",
        "3",
        "--sleep-subtitles",
        "5",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        "en.*",
        "--sub-format",
        "srt/vtt/best",
        url,
    ]
    if not cached_subtitles:
        try:
            run(sub_cmd, timeout_seconds=75, live=True, capture_stdout=False)
        except subprocess.TimeoutExpired:
            LOG.warning("Subtitle request exceeded 75 seconds; continuing with video download")
        except subprocess.CalledProcessError as exc:
            LOG.warning("Subtitle download hit an issue (continuing with video): %s", exc)

    subtitles = sorted(download_dir.glob("game_source*.srt"))
    subtitles += sorted(download_dir.glob("game_source*.vtt"))
    if existing_mp4s:
        LOG.info("Reusing existing source video: %s", existing_mp4s[0])
        return existing_mp4s[0].resolve(), subtitles[0].resolve() if subtitles else None

    LOG.info("Downloading source video; this may take a while for full games…")
    video_cmd = base_cmd + [
        "--newline",
        "-f",
        DEFAULT_FORMAT,
        "--merge-output-format",
        "mp4",
        "--print",
        "after_move:filepath",
        url,
    ]
    # yt-dlp progress is streamed in the terminal; the finished path is also
    # discovered from the source folder, so stdout does not need capturing.
    run(video_cmd, live=True, capture_stdout=False)
    printed_paths: list[str] = []
    candidates = [Path(printed_paths[-1])] if printed_paths else []
    candidates += sorted(download_dir.glob("game_source*.mp4"))

    video = next(
        (
            path
            for path in candidates
            if path.is_file() and path.suffix.lower() == ".mp4" and ".f" not in path.stem
        ),
        None,
    )
    if video is None:
        raise FileNotFoundError(
            f"yt-dlp finished but no MP4 was found in {download_dir}"
        )

    LOG.info("Source video ready: %s", video)

    return video.resolve(), subtitles[0].resolve() if subtitles else None

def detect_windows_from_subs(
    subtitle_path: Path | None,
    sport: str = "basketball",
    target_seconds: float = 600,
    pad_before: float = 4,
    pad_after: float = 8,
    max_clip_seconds: float = 25,
) -> list[tuple[float, float]]:
    """Return (start, duration) windows, merging events that are close together."""
    if sport not in SPORT_PROFILES:
        raise ValueError(f"Unsupported sport profile: {sport}")
    if (
        target_seconds <= 0
        or pad_before < 0
        or pad_after < 0
        or max_clip_seconds <= 0
    ):
        raise ValueError(
            "Target duration and max clip duration must be positive; "
            "padding cannot be negative"
        )

    if subtitle_path is None or not subtitle_path.is_file():
        raise ValueError("No English captions were available. Supply reviewed [start, duration] entries with --windows-file.")

    keyword_pattern = re.compile(
        r"\b(?:" + "|".join(map(re.escape, SPORT_PROFILES[sport]["keywords"])) + r")\b",
        re.IGNORECASE,
    )
    content = (
        subtitle_path.read_text(encoding="utf-8-sig", errors="replace")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )

    raw_windows: list[tuple[float, float]] = []
    for match in TIMESTAMP_RE.finditer(content):
        block_end = content.find("\n\n", match.end())
        caption = content[
            match.end(): block_end if block_end >= 0 else len(content)
        ]
        if keyword_pattern.search(caption):
            start = max(0.0, parse_timestamp(match.group(1)) - pad_before)
            end = parse_timestamp(match.group(2)) + pad_after
            raw_windows.append((start, max(start, end)))

    merged: list[list[float]] = []
    for start, end in sorted(raw_windows):
        if merged and start <= merged[-1][1] + 2:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    windows: list[tuple[float, float]] = []
    remaining = target_seconds

    for start, end in merged:
        duration = min(max_clip_seconds, end - start, remaining)
        if duration >= 4:
            windows.append((round(start, 2), round(duration, 2)))
            remaining -= duration
        if remaining < 4:
            break

    if not windows:
        raise ValueError(f"No {sport} event keywords matched the captions. Supply reviewed timestamps with --windows-file.")

    return windows


def load_windows_file(windows_path: Path) -> list[tuple[float, float]]:
    """Load a JSON list of [start, duration] pairs for review-and-re-edit runs."""
    require_file(windows_path, "Windows JSON")
    data = json.loads(windows_path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("Windows JSON must be a non-empty list of [start, duration] pairs")

    windows: list[tuple[float, float]] = []
    for item in data:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("Each window entry must have exactly 2 elements: [start, duration]")
        start = float(item[0])
        duration = float(item[1])
        if start < 0 or duration <= 0:
            raise ValueError("Each window must have start >= 0 and duration > 0")
        windows.append((round(start, 3), round(duration, 3)))
    return windows


def _nba_clock_seconds(value: str) -> float:
    """Parse NBA play-by-play clocks such as PT11M39.00S."""
    match = re.fullmatch(r"PT(?:(\d+)M)?([\d.]+)S", value.strip())
    if not match:
        raise ValueError(f"Invalid NBA game clock: {value!r}")
    return int(match.group(1) or 0) * 60 + float(match.group(2))


def load_nba_play_by_play(
    play_by_play_path: Path,
    clock_map_path: Path,
    *,
    clip_before: float = 7.0,
    clip_after: float = 18.0,
) -> list[dict[str, object]]:
    """Map high-impact NBA actions to source-video time using reviewed clock anchors.

    NBA PBP contains period/game-clock values, not broadcast offsets. The clock map
    must contain at least two reviewed anchors in each period to be interpolated.
    """
    require_file(play_by_play_path, "NBA play-by-play JSONL")
    require_file(clock_map_path, "NBA clock alignment JSON")
    if clip_before < 0 or clip_after <= 0:
        raise ValueError("NBA clip padding must be non-negative with clip-after > 0")

    mapping = json.loads(clock_map_path.read_text(encoding="utf-8"))
    anchors_data = mapping.get("anchors") if isinstance(mapping, dict) else None
    if not isinstance(anchors_data, list):
        raise ValueError('NBA clock map must be an object with an "anchors" list')
    anchors: dict[int, list[tuple[float, float]]] = {}
    for item in anchors_data:
        try:
            period = int(item["period"])
            game_clock = _nba_clock_seconds(str(item["clock"]))
            video_seconds = float(item["video_seconds"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Each NBA clock anchor needs period, clock, and video_seconds") from exc
        if period < 1 or video_seconds < 0 or not math.isfinite(video_seconds):
            raise ValueError("NBA clock anchors require period >= 1 and finite video_seconds >= 0")
        anchors.setdefault(period, []).append((game_clock, video_seconds))
    for period, points in anchors.items():
        points.sort(reverse=True)
        if len(points) < 2 or len({clock for clock, _ in points}) != len(points):
            raise ValueError(f"Period {period} needs at least two distinct game-clock anchors")
        if any(points[i][1] > points[i + 1][1] for i in range(len(points) - 1)):
            raise ValueError(f"Video seconds must increase as the game clock counts down in period {period}")

    def map_clock(period: int, clock: float) -> float | None:
        points = anchors.get(period, [])
        for (clock_a, video_a), (clock_b, video_b) in zip(points, points[1:]):
            if clock_a >= clock >= clock_b:
                fraction = (clock_a - clock) / (clock_a - clock_b)
                return video_a + fraction * (video_b - video_a)
        return None

    def event_weight(row: dict[str, object], margin: int | None, previous_margin: int | None) -> float:
        action = str(row.get("actionType", "")).casefold()
        description = str(row.get("description", "")).casefold()
        shot_result = str(row.get("shotResult", "")).casefold()
        weight = 0.0
        if "made shot" in action or shot_result == "made":
            weight = 1.0 + 0.35 * int(row.get("shotValue") or 0)
        if any(term in description for term in ("dunk", "slam", "alley-oop")):
            weight += 1.0
        if "block" in action or "block" in description:
            weight = max(weight, 1.5)
        if "steal" in action or "steal" in description:
            weight = max(weight, 1.3)
        if "turnover" in action or "turnover" in description:
            weight = max(weight, 0.8)
        if previous_margin is not None and margin is not None and previous_margin * margin < 0:
            weight += 1.0
        if margin is not None and abs(margin) <= 5 and int(row.get("period") or 0) >= 4:
            try:
                if _nba_clock_seconds(str(row.get("clock", ""))) <= 120:
                    weight += 0.8
            except ValueError:
                pass
        return weight

    rows: list[dict[str, object]] = []
    unmapped_periods: set[int] = set()
    previous_margin: int | None = None
    for line_number, line in enumerate(play_by_play_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            period = int(row.get("period") or 0)
            clock = _nba_clock_seconds(str(row.get("clock", "")))
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid NBA play-by-play row {line_number}: {exc}") from exc
        if period < 1:
            continue
        home, away = row.get("scoreHome"), row.get("scoreAway")
        margin = None
        try:
            if home not in (None, "") and away not in (None, ""):
                margin = int(home) - int(away)
        except (TypeError, ValueError):
            pass
        weight = event_weight(row, margin, previous_margin)
        if margin is not None:
            previous_margin = margin
        if weight < 0.8:
            continue
        video_time = map_clock(period, clock)
        if video_time is None:
            unmapped_periods.add(period)
            continue
        start = max(0.0, video_time - clip_before)
        rows.append({
            "start": start,
            "end": video_time + clip_after,
            "weight": weight,
            "description": str(row.get("description", "")).strip(),
            "period": period,
            "game_clock": str(row.get("clock", "")),
            "video_seconds": video_time,
        })
    if unmapped_periods:
        periods = ", ".join(str(period) for period in sorted(unmapped_periods))
        raise ValueError(f"Clock-map anchors do not cover high-impact actions in period(s): {periods}")
    if not rows:
        raise ValueError("No impactful NBA events could be mapped; check clock-map anchors cover the play-by-play periods")
    LOG.info("Mapped %d high-impact NBA actions to the source timeline.", len(rows))
    return rows


def match_nba_events_to_captions(
    play_by_play_path: Path,
    subtitle_path: Path,
    *,
    clip_before: float = 7.0,
    clip_after: float = 18.0,
) -> list[dict[str, object]]:
    """Align important NBA events to transcript mentions in chronological order.

    This avoids assuming NBA game-clock values are broadcast offsets. It is a
    best-effort name/action text match; unmatched events are left for the
    transcript, audio, and visual candidate sources to cover.
    """
    require_file(play_by_play_path, "NBA play-by-play JSONL")
    require_file(subtitle_path, "Transcript")
    if clip_before < 0 or clip_after <= 0:
        raise ValueError("NBA clip padding must be non-negative with clip-after > 0")

    content = subtitle_path.read_text(encoding="utf-8-sig", errors="replace")
    cues: list[dict[str, object]] = []
    for match in TIMESTAMP_RE.finditer(content):
        block_end = content.find("\n\n", match.end())
        raw_text = content[match.end(): block_end if block_end >= 0 else len(content)]
        text = re.sub(r"<[^>]+>", " ", raw_text)
        text = re.sub(r"\s+", " ", text).strip().casefold()
        if text:
            cues.append({"start": parse_timestamp(match.group(1)), "end": parse_timestamp(match.group(2)), "text": text})

    def action_terms(row: dict[str, object]) -> tuple[str, ...]:
        action = str(row.get("actionType", "")).casefold()
        description = str(row.get("description", "")).casefold()
        if "block" in action or "block" in description:
            return ("block", "blocked", "rejected", "swatted", "rejection")
        if "steal" in action or "steal" in description:
            return ("steal", "stole", "stolen", "takes it away", "picked his pocket")
        if "turnover" in action or "turnover" in description:
            return ("turnover", "turns it over", "bad pass", "lost the ball", "loses the ball")
        if "rebound" in action or "rebound" in description:
            return ("rebound", "boards", "gets the rebound")
        try:
            shot_value = int(row.get("shotValue") or 0)
        except (TypeError, ValueError):
            shot_value = 0
        if shot_value == 3:
            return ("three", "3-pointer", "three-pointer", "from deep", "from way outside", "triple")
        return ("dunk", "layup", "jumper", "jump shot", "scores", "puts it in", "gets it to go", "good")

    mapped: list[dict[str, object]] = []
    used_cues: set[int] = set()
    last_cue_index = -1
    previous_margin: int | None = None
    for line_number, line in enumerate(play_by_play_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid NBA play-by-play row {line_number}: {exc}") from exc
        action = str(row.get("actionType", "")).casefold()
        description = str(row.get("description", ""))
        shot_result = str(row.get("shotResult", "")).casefold()
        weight = 0.0
        if "made shot" in action or shot_result == "made":
            try:
                weight = 1.0 + 0.35 * int(row.get("shotValue") or 0)
            except (TypeError, ValueError):
                weight = 1.0
        if any(term in description.casefold() for term in ("dunk", "slam", "alley-oop")):
            weight += 1.0
        if "block" in action or "block" in description.casefold():
            weight = max(weight, 1.5)
        if "steal" in action or "steal" in description.casefold():
            weight = max(weight, 1.3)
        if "turnover" in action or "turnover" in description.casefold():
            weight = max(weight, 0.8)
        try:
            home, away = row.get("scoreHome"), row.get("scoreAway")
            margin = int(home) - int(away) if home not in (None, "") and away not in (None, "") else None
        except (TypeError, ValueError):
            margin = None
        if margin is not None and previous_margin is not None and margin * previous_margin < 0:
            weight += 1.0
        if margin is not None:
            previous_margin = margin
        if weight < 0.8:
            continue

        name = str(row.get("playerName") or "").strip().casefold()
        if not name or len(name) < 4:
            name = str(row.get("playerNameI") or "").split()[-1].strip(".,").casefold() if row.get("playerNameI") else ""
        if not name or len(name) < 4:
            continue
        name_pattern = re.compile(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])")
        terms = action_terms(row)
        candidates: list[tuple[int, int, str]] = []
        for index in range(max(0, last_cue_index), len(cues)):
            joined = str(cues[index]["text"])
            # Captions often split one sentence across two or three SRT cues.
            for next_index in range(index + 1, min(index + 3, len(cues))):
                if float(cues[next_index]["start"]) - float(cues[next_index - 1]["end"]) > 2.5:
                    break
                joined += " " + str(cues[next_index]["text"])
            if name_pattern.search(joined):
                action_hits = sum(1 for term in terms if term in joined)
                if action_hits:
                    candidates.append((index, action_hits, joined))
        if not candidates:
            continue
        cue_index, action_hits, _joined = min(candidates, key=lambda item: (item[0], -item[1]))
        if cue_index in used_cues:
            continue
        used_cues.add(cue_index)
        last_cue_index = cue_index + 1
        cue = cues[cue_index]
        center = float(cue["start"])
        mapped.append({
            "start": max(0.0, center - clip_before),
            "end": float(cue["end"]) + clip_after,
            "weight": weight + 0.5 * action_hits,
            "description": description,
            "period": int(row.get("period") or 0),
            "game_clock": str(row.get("clock", "")),
            "video_seconds": center,
            "alignment_method": "transcript player/action match",
        })
    if not mapped:
        raise ValueError("No NBA events matched transcript player names and play terms; use a clock-map JSON or check transcript quality")
    LOG.info("Matched %d high-impact NBA events to transcript mentions.", len(mapped))
    return mapped


def _concat_quote(path: Path) -> str:
    """Quote a path for an FFmpeg concat demuxer list."""
    return (
        "'"
        + str(path.resolve()).replace("\\", "/").replace("'", "'\\''")
        + "'"
    )


def has_audio_stream(video_path: Path, ffmpeg: Path) -> bool:
    """Check whether the input has an audio stream when ffprobe is available."""
    ffprobe = resolve_ffprobe(ffmpeg)
    if not ffprobe:
        # Most game footage includes audio. Let FFmpeg report a useful error if not.
        return True
    result = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=codec_type", "-of", "csv=p=0", str(video_path)],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return bool(result.stdout.strip())


def resolve_ffprobe(ffmpeg: Path) -> str | None:
    ffprobe_name = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
    found = shutil.which(ffprobe_name)
    if found:
        return found
    sibling = ffmpeg.with_name(ffprobe_name)
    return str(sibling) if sibling.is_file() else None


def media_duration_seconds(video_path: Path, ffmpeg: Path) -> float:
    ffprobe = resolve_ffprobe(ffmpeg)
    if not ffprobe:
        raise FileNotFoundError("ffprobe is required for chunked transcription; install it beside FFmpeg")
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
         "default=noprint_wrappers=1:nokey=1", str(video_path)],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    duration = float(result.stdout.strip())
    if duration <= 0:
        raise ValueError("ffprobe returned a non-positive media duration")
    return duration


def detect_windows_from_audio(
    video_path: Path,
    ffmpeg: Path,
    target_seconds: float = 600,
    max_clip_seconds: float = 25,
    pad_before: float = 4,
    pad_after: float = 8,
) -> list[tuple[float, float]]:
    """Rank moments by one-second audio energy when captions cannot be used."""
    if target_seconds <= 0 or max_clip_seconds <= 0:
        raise ValueError("Target duration and max clip duration must be positive")
    if pad_before < 0 or pad_after < 0:
        raise ValueError("Audio-selection padding cannot be negative")
    if not has_audio_stream(video_path, ffmpeg):
        raise ValueError("Audio fallback cannot run because the source has no audio stream")

    command = [
        str(ffmpeg), "-hide_banner", "-nostats", "-i", str(video_path), "-vn",
        "-ac", "1", "-ar", "8000", "-af",
        "aresample=8000,asetnsamples=n=8000:p=1,astats=metadata=1:reset=1,"
        "ametadata=print:key=lavfi.astats.Overall.RMS_level",
        "-f", "null", "-",
    ]
    LOG.info("Scanning audio levels for candidate moments; this may take a minute…")
    timestamp: float | None = None
    levels: list[float] = []
    next_notice = 60
    with subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    ) as process:
        assert process.stderr is not None
        for line in process.stderr:
            time_match = re.search(r"pts_time:([0-9.]+)", line)
            if time_match:
                timestamp = float(time_match.group(1))
                if timestamp >= next_notice:
                    LOG.info("Audio scan: %d:%02d processed", int(timestamp // 60), int(timestamp % 60))
                    next_notice = int(timestamp // 60 + 1) * 60
            level_match = re.search(r"lavfi\.astats\.Overall\.RMS_level=(-?[0-9.]+)", line)
            if level_match:
                level = float(level_match.group(1))
                if math.isfinite(level):
                    levels.append(level)
        return_code = process.wait()
    if return_code:
        raise subprocess.CalledProcessError(return_code, command)
    if not levels:
        raise ValueError("FFmpeg did not return usable audio levels for the source")

    clip_seconds = min(max_clip_seconds, target_seconds)
    core_seconds = max(1.0, clip_seconds - pad_before - pad_after)
    sample_count = len(levels)
    target_clip_count = max(1, math.ceil(target_seconds / clip_seconds))
    candidates: list[tuple[float, float]] = []
    core_samples = max(1, int(core_seconds))
    before_samples = int(pad_before)
    for core_start in range(0, max(0, sample_count - core_samples + 1)):
        core_end = min(sample_count, core_start + core_samples)
        # Average linear power makes brief loud commentary less dominant than
        # sustained crowd/player reactions.
        score = sum(10 ** (db / 10) for db in levels[core_start:core_end]) / (core_end - core_start)
        start = max(0.0, float(core_start - before_samples))
        duration = min(clip_seconds, sample_count - start)
        if duration >= 4:
            candidates.append((score, start))

    selected: list[tuple[float, float]] = []
    minimum_gap = max(clip_seconds, 12)
    for _, start in sorted(candidates, reverse=True):
        if all(abs(start - prior_start) >= minimum_gap for prior_start, _ in selected):
            selected.append((start, min(clip_seconds, sample_count - start)))
            if sum(duration for _, duration in selected) >= target_seconds:
                break
            if len(selected) >= target_clip_count:
                break
    if not selected:
        raise ValueError("Audio analysis did not find usable candidate windows")
    return sorted((round(start, 2), round(duration, 2)) for start, duration in selected)


def visual_motion_score(
    video_path: Path,
    ffmpeg: Path,
    start: float,
    duration: float,
    probe_seconds: float = 4.0,
) -> float:
    """Estimate visible motion in a short candidate sample (not semantic play recognition)."""
    probe_start = max(0.0, start + max(0.0, (duration - probe_seconds) / 2))
    command = [
        str(ffmpeg), "-hide_banner", "-nostats", "-ss", f"{probe_start:.3f}",
        "-i", str(video_path), "-t", f"{probe_seconds:.3f}", "-an", "-vf",
        "fps=2,scale=96:54:flags=fast_bilinear,format=yuv420p,"
        "tblend=all_mode=difference,signalstats,"
        "metadata=print:key=lavfi.signalstats.YAVG",
        "-f", "null", "-",
    ]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, command, result.stdout, result.stderr)
    values = [float(value) for value in re.findall(r"lavfi\.signalstats\.YAVG=([0-9.]+)", result.stderr)]
    return sum(values) / len(values) if values else 0.0


def detect_windows_combined(
    video_path: Path,
    subtitle_path: Path | None,
    sport: str,
    ffmpeg: Path,
    target_seconds: float,
    max_clip_seconds: float = 25.0,
    nba_events: list[dict[str, object]] | None = None,
) -> tuple[list[tuple[float, float]], list[dict[str, object]]]:
    """Fuse transcript hits, audio-energy peaks, and short visual-motion checks."""
    transcript_windows: list[tuple[float, float]] = []
    if subtitle_path is not None:
        try:
            transcript_windows = detect_windows_from_subs(
                subtitle_path, sport=sport, target_seconds=target_seconds * 1.5,
                max_clip_seconds=max_clip_seconds,
            )
        except ValueError as exc:
            LOG.warning("No sport keywords found in transcript (%s). Audio and visual evidence will still be used.", exc)
    else:
        LOG.warning("No transcript is available; combining audio and visual activity only.")

    audio_windows: list[tuple[float, float]] = []
    try:
        audio_windows = detect_windows_from_audio(
            video_path, ffmpeg, target_seconds=target_seconds * 1.5,
            max_clip_seconds=max_clip_seconds,
        )
    except ValueError as exc:
        LOG.warning("Audio candidate scan unavailable (%s).", exc)

    events = [
        {"start": start, "end": start + duration, "transcript": True, "audio": False, "nba_pbp": False}
        for start, duration in transcript_windows
    ] + [
        {"start": start, "end": start + duration, "transcript": False, "audio": True, "nba_pbp": False}
        for start, duration in audio_windows
    ]
    events.extend(
        {
            "start": float(event["start"]),
            "end": float(event["end"]),
            "transcript": False,
            "audio": False,
            "nba_pbp": True,
            "nba_weight": float(event["weight"]),
            "nba_description": str(event["description"]),
            "nba_period": int(event["period"]),
            "nba_game_clock": str(event["game_clock"]),
        }
        for event in (nba_events or [])
    )
    if not events:
        raise ValueError("Combined selection found no transcript or audio candidates")

    grouped: list[dict[str, object]] = []
    for event in sorted(events, key=lambda item: float(item["start"])):
        if grouped and float(event["start"]) <= float(grouped[-1]["end"]) + 2:
            grouped[-1]["end"] = max(float(grouped[-1]["end"]), float(event["end"]))
            grouped[-1]["transcript"] = bool(grouped[-1]["transcript"]) or bool(event["transcript"])
            grouped[-1]["audio"] = bool(grouped[-1]["audio"]) or bool(event["audio"])
            grouped[-1]["nba_pbp"] = bool(grouped[-1].get("nba_pbp")) or bool(event.get("nba_pbp"))
            if float(event.get("nba_weight", 0.0)) > float(grouped[-1].get("nba_weight", 0.0)):
                for key in ("nba_weight", "nba_description", "nba_period", "nba_game_clock"):
                    if key in event:
                        grouped[-1][key] = event[key]
        else:
            grouped.append(dict(event))

    LOG.info("Checking visible motion in %d shortlisted candidate moments…", len(grouped))
    for index, candidate in enumerate(grouped, start=1):
        start = float(candidate["start"])
        duration = min(max_clip_seconds, float(candidate["end"]) - start)
        motion = visual_motion_score(video_path, ffmpeg, start, duration)
        candidate["duration"] = duration
        candidate["visual_motion"] = round(motion, 3)
        evidence_score = (
            0.4 * bool(candidate["transcript"])
            + 0.4 * bool(candidate["audio"])
            + 0.2 * min(1.0, motion / 20.0)
        )
        if candidate.get("nba_pbp"):
            evidence_score = 0.7 * evidence_score + 0.3 * min(1.0, float(candidate.get("nba_weight", 0.0)) / 3.0)
        candidate["score"] = round(evidence_score, 4)
        if index % 5 == 0 or index == len(grouped):
            LOG.info("Visual check: %d/%d candidates", index, len(grouped))

    selected: list[tuple[float, float]] = []
    remaining = target_seconds
    for candidate in sorted(grouped, key=lambda item: float(item["score"]), reverse=True):
        start = float(candidate["start"])
        if any(abs(start - prior_start) < max_clip_seconds for prior_start, _ in selected):
            continue
        duration = min(max_clip_seconds, float(candidate["duration"]), remaining)
        if duration >= 4:
            selected.append((round(start, 2), round(duration, 2)))
            candidate["selected"] = True
            remaining -= duration
        else:
            candidate["selected"] = False
        if remaining < 4:
            break
    selected_starts = {start for start, _ in selected}
    for candidate in grouped:
        candidate.setdefault("selected", round(float(candidate["start"]), 2) in selected_starts)
    report = [
        {
            "start_seconds": round(float(candidate["start"]), 2),
            "duration_seconds": round(float(candidate["duration"]), 2),
            "transcript_match": bool(candidate["transcript"]),
            "audio_peak_candidate": bool(candidate["audio"]),
            "visual_motion_score": candidate["visual_motion"],
            "nba_play_by_play_match": bool(candidate.get("nba_pbp", False)),
            "nba_event_weight": round(float(candidate.get("nba_weight", 0.0)), 3),
            "nba_event_description": str(candidate.get("nba_description", "")),
            "nba_period": candidate.get("nba_period"),
            "nba_game_clock": candidate.get("nba_game_clock"),
            "combined_score": candidate["score"],
            "selected": bool(candidate["selected"]),
        }
        for candidate in grouped
    ]
    selected.sort()
    return selected, report


def transcribe_subtitles(
    video_path: Path,
    out_dir: Path,
    model_size: str = "base",
    ffmpeg: Path = DEFAULT_FFMPEG,
    chunk_seconds: float = 300.0,
) -> Path | None:
    """Create timed captions in bounded audio chunks, resuming a partial SRT when present."""
    try:
        from faster_whisper import WhisperModel
        import numpy as np
    except ImportError:
        LOG.warning("No captions available and local transcription is not installed. Install with: python -m pip install -e \".[transcription]\"")
        return None
    ffmpeg = resolve_ffmpeg(ffmpeg)
    duration = media_duration_seconds(video_path, ffmpeg)
    LOG.info(
        "Transcribing %.1f minutes with faster-whisper (%s), in %.0f-minute chunks using 2 CPU threads…",
        duration / 60, model_size, chunk_seconds / 60,
    )
    model = WhisperModel(model_size, device="cpu", compute_type="int8", cpu_threads=2, num_workers=1)
    subtitle_path = out_dir / "source" / "game_source.transcribed.srt"
    subtitle_path.parent.mkdir(parents=True, exist_ok=True)

    def stamp(seconds: float) -> str:
        total_ms = max(0, round(seconds * 1000))
        hours, rem = divmod(total_ms, 3_600_000)
        minutes, rem = divmod(rem, 60_000)
        secs, millis = divmod(rem, 1000)
        return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"

    # A previous unchunked attempt may have left a partial SRT. Resume at the
    # beginning of the chunk containing its last cue, skipping duplicate cues.
    existing_text = subtitle_path.read_text(encoding="utf-8-sig", errors="replace") if subtitle_path.is_file() else ""
    existing_cues = list(TIMESTAMP_RE.finditer(existing_text))
    count = len(existing_cues)
    last_end = parse_timestamp(existing_cues[-1].group(2)) if existing_cues else -1.0
    resume_start = max(0.0, math.floor(max(0.0, last_end) / chunk_seconds) * chunk_seconds) if existing_cues else 0.0
    if existing_cues:
        LOG.info("Resuming partial transcript after %.1f minutes (%d saved caption segments)…", last_end / 60, count)

    total_chunks = math.ceil((duration - resume_start) / chunk_seconds)
    wrote_any = False
    with subtitle_path.open("a" if existing_cues else "w", encoding="utf-8") as output:
        for chunk_index, chunk_start in enumerate(
            (resume_start + index * chunk_seconds for index in range(total_chunks)), start=1
        ):
            chunk_duration = min(chunk_seconds, duration - chunk_start)
            LOG.info(
                "Transcribing audio chunk %d/%d (%.1f–%.1f min)…",
                chunk_index, total_chunks, chunk_start / 60, (chunk_start + chunk_duration) / 60,
            )
            command = [
                str(ffmpeg), "-hide_banner", "-loglevel", "error", "-ss", f"{chunk_start:.3f}",
                "-i", str(video_path), "-t", f"{chunk_duration:.3f}", "-vn", "-ac", "1",
                "-ar", "16000", "-acodec", "pcm_f32le", "-f", "f32le", "pipe:1",
            ]
            decoded = subprocess.run(command, check=True, capture_output=True)
            audio = np.frombuffer(decoded.stdout, dtype=np.float32)
            if audio.size == 0:
                continue
            chunk_segments, _chunk_info = model.transcribe(
                audio,
                language="en",
                vad_filter=True,
                condition_on_previous_text=False,
            )
            chunk_count = 0
            for segment in chunk_segments:
                start = chunk_start + float(segment.start)
                end = chunk_start + float(segment.end)
                if existing_cues and end <= last_end + 0.1:
                    continue
                count += 1
                chunk_count += 1
                output.write(f"{count}\n{stamp(start)} --> {stamp(end)}\n{segment.text.strip()}\n\n")
                wrote_any = True
                if count % 20 == 0:
                    LOG.info("Transcription progress: %d caption segments saved", count)
            output.flush()
            del chunk_segments, audio, decoded
            gc.collect()
            LOG.info("Chunk %d/%d complete (%d new caption segments).", chunk_index, total_chunks, chunk_count)

    if count == 0:
        LOG.warning("Transcription produced no caption segments")
        subtitle_path.unlink(missing_ok=True)
        return None
    completion_path = subtitle_path.with_suffix(".done")
    completion_path.write_text(json.dumps({"model": model_size, "duration_seconds": duration, "segments": count}, indent=2), encoding="utf-8")
    LOG.info("Transcription saved: %s (%d caption segments)%s", subtitle_path, count, "" if wrote_any else " (resumed transcript was already complete)")
    return subtitle_path


def build_final_edit(
    src_video: Path,
    windows: list[tuple[float, float]],
    out_file: Path,
    ffmpeg: Path,
    watermark: Path | None = None,
    mute_audio: bool = False,
    music: Path | None = None,
    voiceover: Path | None = None,
    music_volume: float = 0.16,
    quality: str = "standard",
) -> Path:
    require_file(src_video, "Source video")
    ffmpeg = resolve_ffmpeg(ffmpeg)

    if not windows:
        raise ValueError("At least one highlight window is required")
    if any(start < 0 or duration <= 0 for start, duration in windows):
        raise ValueError(
            "Each window must have a non-negative start and positive duration"
        )
    for audio_path, label in ((music, "Music"), (voiceover, "Voice-over")):
        if audio_path is not None:
            require_file(audio_path, label)
    if not 0 <= music_volume <= 1:
        raise ValueError("Music volume must be between 0 and 1")
    quality_profiles = {"low": (28, "veryfast"), "standard": (22, "veryfast"), "high": (19, "medium"), "maximum": (16, "slow")}
    if quality not in quality_profiles:
        raise ValueError("Quality must be low, standard, high, or maximum")
    crf, preset = quality_profiles[quality]

    out_file.parent.mkdir(parents=True, exist_ok=True)
    clips_dir = out_file.parent / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    concat_list = out_file.parent / "concat.txt"
    temp_merged = out_file.with_name(f"{out_file.stem}.merged.tmp.mp4")
    clip_paths: list[Path] = []

    try:
        for index, (start, duration) in enumerate(windows, start=1):
            LOG.info("Cutting clip %d/%d (%.1fs at %.1fs)…", index, len(windows), duration, start)
            clip = clips_dir / f"seg_{index:03d}.mp4"
            command = [
                str(ffmpeg),
                "-hide_banner",
                "-y",
                "-ss",
                f"{start:.3f}",
                "-i",
                str(src_video),
                "-t",
                f"{duration:.3f}",
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c:v",
                "libx264",
                "-preset",
                preset,
                "-crf",
                str(crf),
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
            ]
            if mute_audio:
                command.append("-an")
            command.append(str(clip))

            run(command, live=True, capture_stdout=False)
            clip_paths.append(clip)

        concat_list.write_text(
            "\n".join(f"file {_concat_quote(path)}" for path in clip_paths) + "\n",
            encoding="utf-8",
        )

        LOG.info("Joining clips…")
        run(
            [
                str(ffmpeg),
                "-hide_banner",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(temp_merged),
            ],
            live=True,
            capture_stdout=False,
        )
        if music is not None or voiceover is not None:
            inputs = [str(temp_merged)]
            filters: list[str] = []
            labels: list[str] = []
            next_input = 1
            if has_audio_stream(temp_merged, ffmpeg):
                source_volume = 0.65 if voiceover is not None else 1.0
                filters.append(f"[0:a:0]volume={source_volume}[source]")
                labels.append("[source]")
            if music is not None:
                inputs += ["-stream_loop", "-1", "-i", str(music)]
                filters.append(f"[{next_input}:a:0]volume={music_volume},afade=t=in:st=0:d=1[music]")
                labels.append("[music]")
                next_input += 1
            if voiceover is not None:
                inputs += ["-i", str(voiceover)]
                voice_filter = f"[{next_input}:a:0]volume=1"
                if music is None:
                    voice_filter += ",apad"
                filters.append(voice_filter + "[voice]")
                labels.append("[voice]")
            if len(labels) > 1:
                labels_in = "".join(labels)
                filters.append(f"{labels_in}amix=inputs={len(labels)}:duration=longest:dropout_transition=2,alimiter=limit=0.95[aout]")
            else:
                filters.append(f"{labels[0]}anull[aout]")
            audio_mixed = out_file.with_name(f"{out_file.stem}.audio.tmp.mp4")
            run([str(ffmpeg), "-hide_banner", "-y", *inputs, "-filter_complex", ";".join(filters),
                 "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                 "-shortest", "-movflags", "+faststart", str(audio_mixed)], live=True, capture_stdout=False)
            shutil.move(str(audio_mixed), str(temp_merged))

        if watermark is not None and watermark.is_file():
            run(
                [
                    str(ffmpeg),
                    "-hide_banner",
                    "-y",
                    "-i",
                    str(temp_merged),
                    "-i",
                    str(watermark),
                    "-filter_complex",
                    "[1:v]scale=120:-1[wm];[0:v][wm]overlay=W-w-24:24",
                    "-c:v",
                    "libx264",
                    "-preset",
                    preset,
                    "-crf",
                    str(crf),
                    "-c:a",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(out_file),
                ],
                live=True,
                capture_stdout=False,
            )
        else:
            if watermark is not None:
                LOG.warning("Watermark not found; exporting without it: %s", watermark)
            shutil.move(str(temp_merged), str(out_file))
    finally:
        temp_merged.unlink(missing_ok=True)

    return out_file


def upload_unlisted_if_approved(
    video_path: Path,
    meta_path: Path,
    client_secret: Path,
) -> None:
    """Upload only after explicit confirmation; the video stays unlisted."""
    require_file(video_path, "Video")
    require_file(meta_path, "Metadata JSON")
    require_file(client_secret, "Google OAuth client secret")

    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise RuntimeError(
            "Install google-api-python-client and google-auth-oauthlib to upload"
        ) from exc

    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    if not metadata.get("title"):
        raise ValueError("Metadata must include a non-empty title")

    print("\n--- REVIEW BEFORE UPLOAD ---")
    print(f"Video: {video_path}")
    print(f"Title: {metadata['title']}")
    print("Privacy: unlisted")

    answer = input("Type 'yes' to upload as UNLISTED: ").strip().casefold()
    if answer != "yes":
        LOG.info("Upload skipped")
        return

    flow = InstalledAppFlow.from_client_secrets_file(
        str(client_secret),
        ["https://www.googleapis.com/auth/youtube.upload"],
    )
    credentials = flow.run_local_server(port=0)
    youtube = build("youtube", "v3", credentials=credentials)

    body = {
        "snippet": {
            "title": metadata["title"][:100],
            "description": metadata.get("description", ""),
            "tags": metadata.get("tags", []),
            "categoryId": "17",
        },
        "status": {
            "privacyStatus": "unlisted",
            "selfDeclaredMadeForKids": False,
        },
    }
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=MediaFileUpload(
            str(video_path),
            chunksize=4 * 1024 * 1024,
            resumable=True,
        ),
    )

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            LOG.info("Upload progress: %.0f%%", status.progress() * 100)

    LOG.info("Uploaded unlisted video: %s", response.get("id"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a sports highlight edit with FFmpeg.")
    parser.add_argument("url", nargs="?", help="YouTube game URL (prompted if omitted)")
    parser.add_argument("--work-dir", type=Path, default=None)
    parser.add_argument("--output-root", type=Path, default=None, help="Parent folder for per-video output folders")
    parser.add_argument("--ffmpeg", type=Path, default=DEFAULT_FFMPEG)
    parser.add_argument("--watermark", type=Path, default=DEFAULT_WATERMARK, help="Transparent logo PNG overlaid at the upper-right")
    parser.add_argument("--no-watermark", action="store_true", help="Disable watermark overlay")
    parser.add_argument(
        "--thumbnail-image",
        type=Path,
        help="Optional custom 16:9 thumbnail background image (AI-created or licensed; must match the video's story)",
    )
    parser.add_argument(
        "--thumbnail-only",
        action="store_true",
        help="Regenerate thumbnail.jpg and update metadata without downloading or rerendering the game video",
    )
    parser.add_argument(
        "--source-video",
        type=Path,
        default=None,
        help="Existing source MP4 to skip downloading",
    )
    parser.add_argument(
        "--subtitles",
        type=Path,
        default=None,
        help="Existing .srt/.vtt subtitle file when using --source-video",
    )
    parser.add_argument(
        "--windows-file",
        type=Path,
        default=None,
        help="JSON file of [start, duration] pairs to skip subtitle detection",
    )
    parser.add_argument("--nba-play-by-play", type=Path, help="NBA game play-by-play JSONL for basketball selection")
    parser.add_argument("--nba-clock-map", type=Path, help="Reviewed JSON mapping NBA period clocks to source video seconds")
    parser.add_argument("--minutes", type=float, default=10, help="Approximate target highlight length in minutes (default: 10)")
    parser.add_argument("--target-seconds", type=float, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--quality", choices=("low", "standard", "high", "maximum"), default="standard", help="Output quality/encoding speed tradeoff")
    parser.add_argument("--selection-mode", choices=("captions", "combined"), default="captions", help="Choose transcript keywords only, or combine transcript, audio peaks, and visual-motion checks")
    parser.add_argument("--transcribe", action=argparse.BooleanOptionalAction, default=True, help="Use optional local faster-whisper transcription when captions are unavailable (default: on)")
    parser.add_argument("--whisper-model", choices=("tiny", "base", "small", "medium", "large-v3"), default="base", help="Local transcription model size")
    parser.add_argument("--sport", choices=sorted(SPORT_PROFILES), default="basketball", help="Sport profile used to find candidate moments in captions")
    parser.add_argument("--channel-name", default="The Hardwood Lab", help="Channel name used in generated metadata")
    parser.add_argument("--title", type=str, default=None, help="Custom video title")
    parser.add_argument(
        "--description",
        type=str,
        default=None,
        help="Custom video description",
    )
    parser.add_argument("--mute", action="store_true", help="Remove source audio")
    parser.add_argument("--music", type=Path, help="Optional licensed music track, looped and mixed")
    parser.add_argument("--voiceover", type=Path, help="Optional narration audio mixed over the source")
    parser.add_argument("--music-volume", type=float, default=0.16, help="Music gain from 0 to 1")
    parser.add_argument(
        "--upload-unlisted",
        action="store_true",
        help="Offer an explicit unlisted upload prompt",
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    if args.watermark is None and args.sport == "basketball":
        args.watermark = DEFAULT_BASKETBALL_WATERMARK
    target_seconds = args.target_seconds if args.target_seconds is not None else args.minutes * 60
    if target_seconds <= 0:
        parser.error("--minutes must be greater than zero")
    work_dir_was_explicit = args.work_dir is not None
    args.output_root = (args.output_root or (Path.cwd() / "output")).resolve()
    if args.work_dir is not None:
        args.work_dir = args.work_dir.resolve()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    if args.thumbnail_image is not None:
        args.thumbnail_image = args.thumbnail_image.resolve()
        if not args.thumbnail_image.is_file():
            parser.error(f"--thumbnail-image file not found: {args.thumbnail_image}")
    if args.thumbnail_only:
        if args.work_dir is None:
            parser.error("--thumbnail-only requires --work-dir pointing to an existing video folder")
        if args.thumbnail_image is None:
            parser.error("--thumbnail-only requires --thumbnail-image")
        metadata_path = args.work_dir / "metadata.json"
        if not metadata_path.is_file():
            parser.error(f"Existing video metadata not found: {metadata_path}")
        args.work_dir.mkdir(parents=True, exist_ok=True)
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        thumbnail_path = generate_thumbnail(
            Path("unused"), args.work_dir / "thumbnail.jpg", [], [], metadata,
            args.ffmpeg, None if args.no_watermark else args.watermark,
            background_image=args.thumbnail_image,
        )
        metadata["thumbnail"] = thumbnail_path.name
        metadata["thumbnail_background"] = str(args.thumbnail_image)
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        upload_pack_path = args.work_dir / "upload_pack.txt"
        if upload_pack_path.is_file():
            text = upload_pack_path.read_text(encoding="utf-8")
            if "\n\nTHUMBNAIL\n" in text:
                text = text.split("\n\nTHUMBNAIL\n", 1)[0] + f"\n\nTHUMBNAIL\n{thumbnail_path.name}\n"
            else:
                text = text.rstrip() + f"\n\nTHUMBNAIL\n{thumbnail_path.name}\n"
            upload_pack_path.write_text(text, encoding="utf-8")
        LOG.info("Custom thumbnail ready: %s", thumbnail_path)
        return 0

    url: str | None = args.url.strip() if args.url else None
    if args.source_video is None and not url:
        url = input("Paste YouTube game URL: ").strip()
    if args.source_video is None and not url:
        parser.error("A YouTube URL (or --source-video) is required")
    if args.work_dir is None:
        args.work_dir = default_work_dir(args.sport, url, args.source_video, args.output_root)
    if args.source_video is not None:
        args.source_video = args.source_video.resolve()
    if args.subtitles is not None:
        args.subtitles = args.subtitles.resolve()
    if args.nba_play_by_play is not None:
        args.nba_play_by_play = args.nba_play_by_play.resolve()
    if args.nba_clock_map is not None:
        args.nba_clock_map = args.nba_clock_map.resolve()
    if args.nba_clock_map and not args.nba_play_by_play:
        parser.error("--nba-clock-map requires --nba-play-by-play")
    if args.nba_play_by_play and args.sport != "basketball":
        parser.error("NBA play-by-play selection is available only with --sport basketball")

    try:
        args.work_dir.mkdir(parents=True, exist_ok=True)
        LOG.info("Working folder: %s", args.work_dir)
        if args.source_video is not None:
            require_file(args.source_video, "Source video")
            source = args.source_video
            subtitles = args.subtitles
            if subtitles is not None:
                require_file(subtitles, "Subtitle file")
        else:
            assert url is not None
            source, subtitles = download_with_subs(
                url,
                args.work_dir,
                args.ffmpeg,
            )
        input_title = source_title(source)
        input_description = source_description(source)
        transcription_attempted = subtitles is None and args.transcribe and args.windows_file is None
        if transcription_attempted:
            cached_transcript = args.work_dir / "source" / "game_source.transcribed.srt"
            if cached_transcript.is_file() and cached_transcript.with_suffix(".done").is_file():
                subtitles = cached_transcript
                LOG.info("Using cached local transcript: %s", subtitles)
            else:
                subtitles = transcribe_subtitles(source, args.work_dir, args.whisper_model, args.ffmpeg)
        nba_events = None
        nba_context = nba_pbp_context(args.nba_play_by_play)
        if args.nba_play_by_play:
            if args.nba_clock_map:
                LOG.info("Loading NBA play-by-play and aligning it with reviewed clock anchors…")
                nba_events = load_nba_play_by_play(args.nba_play_by_play, args.nba_clock_map)
            elif subtitles is not None and subtitles.is_file():
                LOG.info("Matching NBA play-by-play actions to player and play mentions in the transcript…")
                nba_events = match_nba_events_to_captions(args.nba_play_by_play, subtitles)
            else:
                raise ValueError("NBA play-by-play needs a transcript for automatic matching; install transcription or pass --subtitles, or supply --nba-clock-map")
        titled_dir: Path | None = None
        if not work_dir_was_explicit and args.source_video is None:
            video_id = folder_slug(video_id_from_url(url))
            titled_dir = args.output_root / args.sport / f"{folder_slug(input_title)}--{video_id}"

        selection_method = "reviewed timestamps"
        selection_report_path: Path | None = None
        selection_report: list[dict[str, object]] = []
        if args.windows_file is not None:
            windows = load_windows_file(args.windows_file)
        elif args.selection_mode == "combined" or nba_events is not None:
            LOG.info("Selecting candidate moments using combined evidence…")
            windows, selection_report = detect_windows_combined(
                source,
                subtitles,
                args.sport,
                args.ffmpeg,
                target_seconds,
                nba_events=nba_events,
            )
            selection_method = "combined transcript, audio, and visual-motion evidence"
            if nba_events is not None:
                selection_method += " with NBA play-by-play weighting"
            selection_report_path = args.work_dir / "selection_report.json"
            selection_report_path.write_text(json.dumps(selection_report, indent=2), encoding="utf-8")
        else:
            LOG.info("Selecting candidate moments from %s captions…", args.sport)
            try:
                windows = detect_windows_from_subs(
                    subtitles,
                    sport=args.sport,
                    target_seconds=target_seconds,
                )
                selection_method = "commentary captions"
            except ValueError as exc:
                reason = str(exc)
                if "captions" not in reason.casefold() and "event keywords" not in reason.casefold():
                    raise
                LOG.warning("Caption selection unavailable (%s); falling back to audio-energy candidates.", reason)
                if subtitles is not None and not transcription_attempted and "captions" not in reason.casefold() and "event keywords" in reason.casefold() and args.transcribe:
                    generated = transcribe_subtitles(source, args.work_dir, args.whisper_model, args.ffmpeg)
                    if generated is not None:
                        try:
                            windows = detect_windows_from_subs(generated, sport=args.sport, target_seconds=target_seconds)
                            subtitles = generated
                            selection_method = "local transcription captions"
                        except ValueError:
                            windows = detect_windows_from_audio(source, args.ffmpeg, target_seconds=target_seconds)
                            selection_method = "audio energy"
                else:
                    windows = detect_windows_from_audio(
                    source,
                    args.ffmpeg,
                    target_seconds=target_seconds,
                    )
                    selection_method = "audio energy"
        LOG.info("Selected %d candidate clips (%s total target seconds).", len(windows), sum(duration for _, duration in windows))

        windows_path = args.work_dir / "windows_used.json"
        windows_path.write_text(
            json.dumps(windows, indent=2),
            encoding="utf-8",
        )

        metadata = build_upload_metadata(
            input_title,
            args.sport,
            args.channel_name,
            selection_method,
            custom_title=args.title,
            custom_description=args.description,
            nba_context=nba_context,
            source_summary=input_description,
        )
        metadata_path = args.work_dir / "metadata.json"

        watermark = None if args.no_watermark else args.watermark
        final_video = build_final_edit(
            source,
            windows,
            args.work_dir / "final_highlight.mp4",
            args.ffmpeg,
            watermark,
            mute_audio=args.mute,
            music=args.music,
            voiceover=args.voiceover,
            music_volume=args.music_volume,
            quality=args.quality,
        )
        thumbnail_path = generate_thumbnail(
            final_video,
            args.work_dir / "thumbnail.jpg",
            windows,
            selection_report,
            metadata,
            args.ffmpeg,
            watermark,
            background_image=args.thumbnail_image,
        )
        metadata["thumbnail"] = thumbnail_path.name
        if args.thumbnail_image is not None:
            metadata["thumbnail_background"] = str(args.thumbnail_image)
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        upload_pack_path = args.work_dir / "upload_pack.txt"
        upload_pack_path.write_text(
            "TITLE OPTIONS\n"
            + "\n".join(f"{i}. {title}" for i, title in enumerate(metadata["title_options"], start=1))
            + "\n\nDESCRIPTION\n" + str(metadata["description"])
            + "\n\nTAGS\n" + ", ".join(str(tag) for tag in metadata["tags"])
            + f"\n\nTHUMBNAIL\n{thumbnail_path.name}\n",
            encoding="utf-8",
        )

        if titled_dir is not None and titled_dir != args.work_dir:
            if titled_dir.exists():
                LOG.warning("Named video folder already exists; keeping this run in %s", args.work_dir)
            else:
                old_dir = args.work_dir
                try:
                    old_dir.rename(titled_dir)
                except OSError as exc:
                    LOG.warning("Could not rename the video folder (%s); keeping its ID-based folder name.", exc)
                else:
                    final_video = titled_dir / final_video.relative_to(old_dir)
                    metadata_path = titled_dir / metadata_path.relative_to(old_dir)
                    windows_path = titled_dir / windows_path.relative_to(old_dir)
                    thumbnail_path = titled_dir / thumbnail_path.relative_to(old_dir)
                    upload_pack_path = titled_dir / upload_pack_path.relative_to(old_dir)
                    if selection_report_path is not None:
                        selection_report_path = titled_dir / selection_report_path.relative_to(old_dir)
                    args.work_dir = titled_dir
                    LOG.info("Video workspace: %s", args.work_dir)

        LOG.info("Ready for review: %s", final_video)
        LOG.info("Upload title, description, tags: %s", upload_pack_path)
        LOG.info("Thumbnail: %s", thumbnail_path)
        LOG.info("Selected windows: %s", windows_path)
        if selection_report_path is not None:
            LOG.info("Combined evidence report: %s", selection_report_path)

        if args.upload_unlisted:
            upload_unlisted_if_approved(
                final_video,
                metadata_path,
                args.work_dir / "client_secret.json",
            )
    except (
        OSError,
        ValueError,
        subprocess.CalledProcessError,
        RuntimeError,
    ) as exc:
        LOG.error("%s", exc)
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            LOG.error("Child process output: %s", exc.stderr.strip())
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

