"""Run a set of finance video projects using per-channel production profiles."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent


def resolve_project_path(
    value: str | None,
    *,
    label: str,
    base_dir: Path = ROOT,
    required: bool = False,
) -> Path | None:
    if not value:
        if required:
            raise ValueError(f"Queue entry is missing {label}")
        return None
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = (base_dir / candidate).resolve()
    if not candidate.is_file():
        raise FileNotFoundError(f"{label} not found: {candidate}")
    return candidate


def queue_command(entry: dict[str, Any], common: dict[str, Any], python: str, *, base_dir: Path = ROOT) -> list[str]:
    project = resolve_project_path(entry.get("project"), label="project", base_dir=base_dir, required=True)
    assert project is not None
    command = [python, str(ROOT / "finance_video.py"), "--project", str(project)]
    source = resolve_project_path(entry.get("source_video"), label="source_video", base_dir=base_dir)
    profile = resolve_project_path(entry.get("channel_profile", common.get("channel_profile")), label="channel_profile", base_dir=base_dir)
    ffmpeg = resolve_project_path(entry.get("ffmpeg", common.get("ffmpeg")), label="ffmpeg", base_dir=base_dir)
    ffprobe = resolve_project_path(entry.get("ffprobe", common.get("ffprobe")), label="ffprobe", base_dir=base_dir)
    music = resolve_project_path(entry.get("music"), label="music", base_dir=base_dir)
    output_dir = entry.get("output_dir")
    if source:
        command.extend(["--source-video", str(source)])
    if profile:
        command.extend(["--channel-profile", str(profile)])
    if ffmpeg:
        command.extend(["--ffmpeg", str(ffmpeg)])
    if ffprobe:
        command.extend(["--ffprobe", str(ffprobe)])
    if music:
        command.extend(["--music", str(music)])
    if output_dir:
        output = Path(output_dir).expanduser()
        if not output.is_absolute():
            output = (base_dir / output).resolve()
        command.extend(["--output-dir", str(output)])
    for option, flag in (
        ("voice_engine", "--voice-engine"),
        ("voice", "--voice"),
        ("voice_id", "--voice-id"),
        ("voice_model", "--voice-model"),
        ("voice_speed", "--voice-speed"),
        ("voice_stability", "--voice-stability"),
        ("voice_style", "--voice-style"),
        ("caption_style", "--caption-style"),
        ("caption_model", "--caption-model"),
    ):
        if option in entry:
            command.extend([flag, str(entry[option])])
    return command


def main() -> int:
    parser = argparse.ArgumentParser(description="Build multiple finance videos from a queue file.")
    parser.add_argument("--queue", type=Path, required=True, help="Queue JSON with projects and channel profiles")
    parser.add_argument("--dry-run", action="store_true", help="Print each command without running it")
    parser.add_argument("--stop-on-error", action="store_true", help="Stop after the first failed project")
    args = parser.parse_args()
    queue_path = args.queue.expanduser()
    if not queue_path.is_absolute():
        queue_path = (ROOT / queue_path).resolve()
    payload = json.loads(queue_path.read_text(encoding="utf-8"))
    entries = payload.get("videos")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Queue must contain a non-empty 'videos' list")

    common = payload.get("defaults", {})
    base_value = payload.get("base_dir")
    base_dir = Path(base_value).expanduser() if base_value else ROOT
    if not base_dir.is_absolute():
        base_dir = (queue_path.parent / base_dir).resolve() if base_value else ROOT
    if not base_dir.is_dir():
        raise NotADirectoryError(f"Queue base_dir is not a directory: {base_dir}")
    failures: list[str] = []
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            failures.append(f"Entry {index}: expected an object")
            if args.stop_on_error:
                break
            continue
        label = entry.get("name") or Path(str(entry.get("project", "video"))).stem
        try:
            command = queue_command(entry, common, sys.executable, base_dir=base_dir)
        except Exception as error:
            failures.append(f"{label}: {error}")
            print(f"[{index}/{len(entries)}] ERROR {label}: {error}", flush=True)
            if args.stop_on_error:
                break
            continue

        print(f"[{index}/{len(entries)}] {label}", flush=True)
        print("  " + subprocess.list2cmdline(command), flush=True)
        if args.dry_run:
            continue
        try:
            process = subprocess.Popen(
                command,
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except OSError as error:
            failures.append(f"{label}: could not launch finance_video: {error}")
            print(f"  FAILED to launch: {error}", flush=True)
            if args.stop_on_error:
                break
            continue
        assert process.stdout is not None
        for line in process.stdout:
            print("  " + line.rstrip(), flush=True)
        code = process.wait()
        if code:
            failures.append(f"{label}: finance_video exited with code {code}")
            print(f"  FAILED ({code})", flush=True)
            if args.stop_on_error:
                break
        else:
            print("  Finished", flush=True)

    if failures:
        print("Queue finished with errors:", flush=True)
        for failure in failures:
            print(f"  - {failure}", flush=True)
        return 1
    if not args.dry_run:
        print(f"Queue complete: {len(entries)} project(s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
