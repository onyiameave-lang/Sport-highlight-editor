"""Align the three user-recorded Buffett narration parts to the scene script."""
from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import textwrap
from pathlib import Path

from build_finance_voice_project import align, norm

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROJECT = ROOT / "assets" / "finance" / "buffett_investing_lessons_project.json"
DEFAULT_OUTPUT = ROOT / "output" / "finance" / "warren-buffett-investing-lessons"
TOKEN_RE = re.compile(r"[\w’']+", re.UNICODE)
PART_RANGES = ((0, 9), (9, 18), (18, 26))


def duration_of(ffprobe: Path, media: Path) -> float:
    result = subprocess.run(
        [str(ffprobe), "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(media)],
        check=True, capture_output=True, text=True,
    )
    return float(result.stdout.strip())


def srt_time(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    secs, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{milliseconds:03}"


def render_clip(ffmpeg: Path, source: Path, start: float, end: float, destination: Path) -> None:
    length = max(0.2, end - start)
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.4f}", "-i", str(source), "-t", f"{length:.4f}",
        "-af", f"atrim=duration={length:.4f},asetpts=PTS-STARTPTS,aresample=48000",
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(destination),
    ], check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=DEFAULT_PROJECT)
    parser.add_argument("--audio-dir", type=Path, default=DEFAULT_OUTPUT / "voiceover" / "source")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--ffmpeg", type=Path, default=ROOT / "tools" / "ffmpeg-9.1-essentials_build" / "bin" / "ffmpeg.exe")
    parser.add_argument("--ffprobe", type=Path)
    args = parser.parse_args()

    ffmpeg = args.ffmpeg.resolve()
    ffprobe = (args.ffprobe or ffmpeg.with_name("ffprobe.exe" if ffmpeg.suffix.lower() == ".exe" else "ffprobe")).resolve()
    if not ffmpeg.is_file() or not ffprobe.is_file():
        raise FileNotFoundError("FFmpeg and FFprobe must both exist")
    project_path = args.project.resolve()
    output_dir = args.output_dir.resolve()
    audio_dir = args.audio_dir.resolve()
    payload = json.loads(project_path.read_text(encoding="utf-8"))
    beats = payload["timeline"][0]["beats"]
    if len(beats) != PART_RANGES[-1][1]:
        raise ValueError(f"Expected {PART_RANGES[-1][1]} scene beats, found {len(beats)}")

    clips_dir = output_dir / "voiceover" / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    caption_events: list[tuple[float, float, str]] = []
    project_copy = copy.deepcopy(payload)
    project_beats = project_copy["timeline"][0]["beats"]
    elapsed = 0.0
    clip_index = 0

    for part_number, (beat_start, beat_end) in enumerate(PART_RANGES, start=1):
        audio_path = audio_dir / f"part{part_number}.mp3"
        timing_path = audio_dir / f"part{part_number}.words.json"
        if not audio_path.is_file() or not timing_path.is_file():
            raise FileNotFoundError(f"Need both {audio_path.name} and {timing_path.name}")
        timing = json.loads(timing_path.read_text(encoding="utf-8"))
        words = timing.get("words", [])
        part_beats = beats[beat_start:beat_end]
        token_records: list[tuple[int, int, int, int]] = []
        script_tokens: list[str] = []
        for local_beat, beat in enumerate(part_beats):
            matches = list(TOKEN_RE.finditer(beat["narration"]))
            token_start = len(script_tokens)
            script_tokens.extend(norm(match.group()) for match in matches)
            token_records.append((local_beat, token_start, len(script_tokens), len(matches)))
        mapping = align(script_tokens, words)

        boundaries: list[list[float]] = []
        for local_beat, token_start, token_end, token_count in token_records:
            if not token_count:
                raise ValueError(f"Scene {beat_start + local_beat + 1} has no narration tokens")
            first_word = words[mapping[token_start]]
            last_word = words[mapping[token_end - 1]]
            start = max(0.0, float(first_word["start"]) - 0.045)
            end = min(float(timing["duration"]), float(last_word["end"]) + 0.09)
            boundaries.append([start, end])
        for i in range(1, len(boundaries)):
            seam = (boundaries[i - 1][1] + boundaries[i][0]) / 2
            boundaries[i - 1][1] = seam
            boundaries[i][0] = seam
        if part_number == 1:
            boundaries[0][0] = 0.0
        if part_number == 3:
            boundaries[-1][1] = float(timing["duration"])

        for local_beat, (start, end) in enumerate(boundaries):
            global_beat = beat_start + local_beat
            clip_index += 1
            beat = project_beats[global_beat]
            clip_path = clips_dir / f"beat_{clip_index:02}.wav"
            render_clip(ffmpeg, audio_path, start, end, clip_path)
            clip_length = duration_of(ffprobe, clip_path)
            beat["voiceover"] = clip_path.relative_to(ROOT).as_posix()
            beat["subtitle"] = ""
            beat["visual_style"] = "stickman"
            beat.pop("narration", None)

            matches = list(TOKEN_RE.finditer(beats[global_beat]["narration"]))
            beat_asr = [mapping[token_records[local_beat][1] + i] for i in range(len(matches))]
            cursor = 0
            while cursor < len(matches):
                stop = min(len(matches), cursor + 7)
                # Keep natural sentence endings at the end of a caption cue where possible.
                for probe in range(cursor + 1, stop + 1):
                    if probe == len(matches) or beats[global_beat]["narration"][matches[probe - 1].end():matches[probe].start()].strip().endswith((".", "?", "!")):
                        stop = probe
                        break
                first_match, last_match = matches[cursor], matches[stop - 1]
                first_timed = words[beat_asr[cursor]]
                last_timed = words[beat_asr[stop - 1]]
                cue_start = elapsed + max(0.0, float(first_timed["start"]) - start)
                cue_end = elapsed + min(clip_length, float(last_timed["end"]) - start)
                caption_text = beats[global_beat]["narration"][first_match.start():last_match.end()].strip()
                caption_text = "\n".join(textwrap.wrap(caption_text, width=42, break_long_words=False))
                caption_events.append((cue_start, max(cue_start + 0.3, cue_end), caption_text))
                cursor = stop
            elapsed += clip_length + 0.18
            print(f"Aligned scene {clip_index}/{len(beats)} ({clip_length:.2f}s) to part {part_number}", flush=True)

    project_out = output_dir / "project_with_voiceover.json"
    project_out.write_text(json.dumps(project_copy, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    srt_path = output_dir / "captions.srt"
    with srt_path.open("w", encoding="utf-8-sig", newline="\n") as handle:
        for index, (start, end, text) in enumerate(caption_events, start=1):
            handle.write(f"{index}\n{srt_time(start)} --> {srt_time(end)}\n{text}\n\n")
    print(f"Voice project: {project_out}")
    print(f"Captions: {srt_path} ({len(caption_events)} cues)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
