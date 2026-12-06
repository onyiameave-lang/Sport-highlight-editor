"""Create word-level timing JSON for user-provided narration files."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from faster_whisper import WhisperModel


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("audio", nargs="+", type=Path)
    parser.add_argument("--model", default="small")
    args = parser.parse_args()

    model = WhisperModel(args.model, device="cpu", compute_type="int8")
    for audio in args.audio:
        print(f"Transcribing {audio.name}…", flush=True)
        segments, info = model.transcribe(
            str(audio), language="en", word_timestamps=True,
            vad_filter=False, beam_size=3,
        )
        words: list[dict[str, float | str]] = []
        segment_text: list[str] = []
        for segment in segments:
            segment_text.append(segment.text.strip())
            for word in segment.words or []:
                token = word.word.strip()
                if token:
                    words.append({"word": token, "start": float(word.start), "end": float(word.end)})
        output = audio.with_suffix(".words.json")
        output.write_text(json.dumps({
            "audio": str(audio), "duration": float(info.duration),
            "language": info.language, "text": " ".join(segment_text),
            "words": words,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Saved {len(words)} word timings to {output}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
