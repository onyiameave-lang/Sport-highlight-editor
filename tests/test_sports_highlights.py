import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import sports_highlights as editor


class TimestampTests(unittest.TestCase):
    def test_parses_srt_timestamp(self):
        self.assertEqual(editor.parse_timestamp("01:02:03,500"), 3723.5)

    def test_parses_vtt_timestamp(self):
        self.assertEqual(editor.parse_timestamp("01:02:03.250"), 3723.25)


class UploadPackTests(unittest.TestCase):
    def test_builds_clean_title_options_from_source_metadata(self):
        metadata = editor.build_upload_metadata(
            "[FULL GAME] Cleveland Cavaliers vs. Golden State Warriors | 2016 NBA Finals Game 7 | NBA on ESPN",
            "basketball",
            "The Hardwood Lab",
            "combined selection",
        )
        self.assertEqual(
            metadata["title_options"][0],
            "2016 NBA Finals Game 7 Highlights | Cavaliers vs. Warriors",
        )
        self.assertTrue(all(len(title) <= 100 for title in metadata["title_options"]))
        self.assertNotIn("ESPN", metadata["title_options"][0])
        self.assertIn("The Hardwood Lab", metadata["description"])


class ThumbnailTests(unittest.TestCase):
    def test_custom_background_image_replaces_video_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            background = root / "ai-thumbnail.png"
            background.write_bytes(b"image")
            output = root / "thumbnail.jpg"

            def fake_run(command, **_kwargs):
                Path(command[-1]).write_bytes(b"thumbnail")

            with patch.object(editor, "resolve_ffmpeg", return_value=Path("ffmpeg")), \
                    patch.object(editor, "run", side_effect=fake_run) as run:
                result = editor.generate_thumbnail(
                    Path("game.mp4"), output, [], [],
                    {"thumbnail_headline": "Game 7", "thumbnail_subtitle": "Finals"},
                    Path("ffmpeg"), background_image=background,
                )

            command = run.call_args.args[0]
            self.assertEqual(result, output)
            self.assertIn("-loop", command)
            self.assertIn(str(background), command)
            self.assertNotIn("-ss", command)

    def test_thumbnail_only_updates_saved_metadata_without_game_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            background = root / "ai-thumbnail.png"
            background.write_bytes(b"image")
            (root / "metadata.json").write_text(
                json.dumps({"thumbnail_headline": "Finals Game 7", "thumbnail_subtitle": "Cavaliers vs. Warriors"}),
                encoding="utf-8",
            )
            pack = root / "upload_pack.txt"
            pack.write_text("TITLE OPTIONS\n1. Game 7\n\nTHUMBNAIL\nold.jpg\n", encoding="utf-8")
            thumbnail = root / "thumbnail.jpg"

            def fake_thumbnail(_video, output, *_args, **_kwargs):
                output.write_bytes(b"thumbnail")
                return output

            with patch.object(sys, "argv", [
                "basketball_highlights.py", "--thumbnail-only", "--work-dir", str(root),
                "--thumbnail-image", str(background), "--no-watermark",
            ]), patch.object(editor, "generate_thumbnail", side_effect=fake_thumbnail):
                self.assertEqual(editor.main(), 0)

            metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["thumbnail"], "thumbnail.jpg")
            self.assertEqual(Path(metadata["thumbnail_background"]).resolve(), background.resolve())
            self.assertIn("THUMBNAIL\nthumbnail.jpg", pack.read_text(encoding="utf-8"))

    def test_builds_useful_titles_when_source_has_only_a_matchup(self):
        metadata = editor.build_upload_metadata(
            "Golden State Warriors vs. Oklahoma City Thunder",
            "basketball",
            "The Hardwood Lab",
            "combined selection",
        )
        self.assertEqual(
            metadata["title_options"][0],
            "Warriors vs. Thunder | Basketball Highlights",
        )
        self.assertTrue(all("Highlights Highlights" not in title for title in metadata["title_options"]))

    def test_adds_a_story_hook_from_source_description_and_nba_context(self):
        metadata = editor.build_upload_metadata(
            "Stephen Curry Delivers One of the Greatest Games Ever | NBA Classic",
            "basketball",
            "The Hardwood Lab",
            "combined selection",
            nba_context={
                "matchup": "Golden State Warriors vs. Oklahoma City Thunder",
                "game_date": "2016-02-27",
            },
            source_summary=(
                "Steph Curry knocks down 12 threes, including the deep game-winner, "
                "as the Golden State Warriors visit the Oklahoma City Thunder."
            ),
        )
        self.assertEqual(
            metadata["title_options"][0],
            "Steph Curry: 12 Threes & Game-Winner | Warriors vs. Thunder",
        )
        self.assertIn("12 Threes & Game-Winner", metadata["thumbnail_headline"])
        self.assertIn("Golden State Warriors and Oklahoma City Thunder", metadata["description"])


class WindowSelectionTests(unittest.TestCase):
    def test_selects_sport_specific_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "captions.srt"
            subtitle.write_text(
                "1\n00:01:00,000 --> 00:01:02,000\nWhat a huge spike!\n",
                encoding="utf-8",
            )
            windows = editor.detect_windows_from_subs(
                subtitle, sport="volleyball", target_seconds=20
            )
        self.assertEqual(windows, [(56.0, 14.0)])

    def test_no_captions_fails_instead_of_inventing_timestamps(self):
        with self.assertRaisesRegex(ValueError, "No English captions"):
            editor.detect_windows_from_subs(None, sport="cricket")

    def test_unmatched_sport_fails_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            subtitle = Path(tmp) / "captions.srt"
            subtitle.write_text(
                "1\n00:01:00,000 --> 00:01:02,000\nGood evening everyone.\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "No tennis event keywords"):
                editor.detect_windows_from_subs(subtitle, sport="tennis")

    def test_combined_selector_fuses_transcript_audio_and_visual_evidence(self):
        with patch.object(editor, "detect_windows_from_subs", return_value=[(10, 20), (60, 20)]), \
                patch.object(editor, "detect_windows_from_audio", return_value=[(12, 20), (90, 20)]), \
                patch.object(editor, "visual_motion_score", return_value=12.0) as visual:
            windows, report = editor.detect_windows_combined(
                Path("match.mp4"), Path("match.srt"), "tennis", Path("ffmpeg"), 40
            )
        self.assertEqual(windows, [(10.0, 22.0), (60.0, 18.0)])
        self.assertEqual(len(report), 3)
        self.assertTrue(report[0]["transcript_match"])
        self.assertTrue(report[0]["audio_peak_candidate"])
        self.assertEqual(report[0]["visual_motion_score"], 12.0)
        self.assertTrue(report[0]["selected"])
        self.assertEqual(visual.call_count, 3)


class WindowsFileTests(unittest.TestCase):
    def test_loads_valid_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "windows.json"
            path.write_text(json.dumps([[12, 8], [45.25, 10]]), encoding="utf-8")
            self.assertEqual(editor.load_windows_file(path), [(12.0, 8.0), (45.25, 10.0)])

    def test_rejects_negative_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "windows.json"
            path.write_text(json.dumps([[-1, 8]]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "start >= 0"):
                editor.load_windows_file(path)


class NbaPlayByPlayTests(unittest.TestCase):
    def test_matches_game_action_to_transcript_without_game_clock_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pbp = root / "play-by-play.jsonl"
            pbp.write_text(json.dumps({
                "period": 4,
                "clock": "PT53.00S",
                "playerName": "Irving",
                "playerNameI": "K. Irving",
                "actionType": "Made Shot",
                "shotResult": "Made",
                "shotValue": 3,
                "scoreHome": "92",
                "scoreAway": "89",
                "description": "Irving 3PT Jump Shot",
            }) + "\n", encoding="utf-8")
            subtitle = root / "game.srt"
            subtitle.write_text(
                "1\n00:01:40,000 --> 00:01:42,000\nIrving hits a three from deep!\n",
                encoding="utf-8",
            )
            events = editor.match_nba_events_to_captions(pbp, subtitle)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["start"], 93.0)
        self.assertEqual(events[0]["video_seconds"], 100.0)
        self.assertEqual(events[0]["alignment_method"], "transcript player/action match")

    def test_maps_high_impact_event_with_clock_anchors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pbp = root / "play-by-play.jsonl"
            pbp.write_text(json.dumps({
                "period": 4,
                "clock": "PT15.00S",
                "actionType": "Made Shot",
                "shotResult": "Made",
                "shotValue": 2,
                "scoreHome": "98",
                "scoreAway": "96",
                "description": "James 2' Layup",
            }) + "\n", encoding="utf-8")
            clock_map = root / "clock-map.json"
            clock_map.write_text(json.dumps({"anchors": [
                {"period": 4, "clock": "PT1M00S", "video_seconds": 500},
                {"period": 4, "clock": "PT0S", "video_seconds": 560},
            ]}), encoding="utf-8")
            events = editor.load_nba_play_by_play(pbp, clock_map)
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0]["video_seconds"], 545)
        self.assertAlmostEqual(events[0]["start"], 538)
        self.assertIn("James", events[0]["description"])

    def test_requires_two_anchors_for_a_period(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pbp = root / "play-by-play.jsonl"
            pbp.write_text("{}\n", encoding="utf-8")
            clock_map = root / "clock-map.json"
            clock_map.write_text(json.dumps({"anchors": [
                {"period": 1, "clock": "PT12M00S", "video_seconds": 10},
            ]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "at least two distinct"):
                editor.load_nba_play_by_play(pbp, clock_map)

    def test_combined_selector_reports_nba_event_evidence(self):
        event = {
            "start": 100.0,
            "end": 125.0,
            "weight": 3.0,
            "description": "Irving 3PT Jump Shot",
            "period": 4,
            "game_clock": "PT0M53.00S",
        }
        with patch.object(editor, "detect_windows_from_audio", return_value=[]), \
                patch.object(editor, "visual_motion_score", return_value=10.0):
            windows, report = editor.detect_windows_combined(
                Path("match.mp4"), None, "basketball", Path("ffmpeg"), 20,
                nba_events=[event],
            )
        self.assertEqual(windows, [(100.0, 20.0)])
        self.assertTrue(report[0]["nba_play_by_play_match"])
        self.assertEqual(report[0]["nba_event_description"], "Irving 3PT Jump Shot")


class TranscriptionTests(unittest.TestCase):
    def test_chunked_transcription_resumes_partial_srt_and_offsets_cues(self):
        class FakeModel:
            def __init__(self, *_args, **_kwargs):
                self.calls = 0

            def transcribe(self, _audio, **_kwargs):
                self.calls += 1
                if self.calls == 1:
                    items = [(0, 2, "already saved"), (3, 4, "resumed cue")]
                else:
                    items = [(0, 2, "next chunk")]
                return iter([types.SimpleNamespace(start=a, end=b, text=text) for a, b, text in items]), None

        fake_numpy = types.SimpleNamespace(
            float32="float32",
            frombuffer=lambda *_args, **_kwargs: types.SimpleNamespace(size=1),
        )
        fake_whisper = types.SimpleNamespace(WhisperModel=FakeModel)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_dir = root / "source"
            source_dir.mkdir()
            subtitle = source_dir / "game_source.transcribed.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\nalready saved\n\n",
                encoding="utf-8",
            )
            with patch.dict(sys.modules, {"numpy": fake_numpy, "faster_whisper": fake_whisper}), \
                    patch.object(editor, "media_duration_seconds", return_value=600), \
                    patch.object(editor, "resolve_ffmpeg", return_value=Path("ffmpeg")), \
                    patch.object(editor.subprocess, "run", return_value=types.SimpleNamespace(stdout=b"audio")) as run:
                result = editor.transcribe_subtitles(Path("source.mp4"), root, "base", Path("ffmpeg"), 300)
            content = result.read_text(encoding="utf-8")
            self.assertEqual(run.call_count, 2)
            self.assertIn("00:05:00,000 --> 00:05:02,000", content)
            self.assertEqual(content.count("already saved"), 1)
            self.assertTrue(result.with_suffix(".done").is_file())


class PlatformTests(unittest.TestCase):
    def test_resolves_ffmpeg_from_path(self):
        with patch.object(editor.shutil, "which", return_value="/usr/bin/ffmpeg"):
            self.assertEqual(editor.resolve_ffmpeg(Path("ffmpeg")), Path("/usr/bin/ffmpeg"))

    def test_default_output_is_isolated_by_sport_and_video_id(self):
        output = editor.default_work_dir(
            "cricket",
            "https://www.youtube.com/watch?v=abc123&list=playlist",
            None,
        )
        self.assertEqual(output.parts[-3:], ("output", "cricket", "abc123"))


if __name__ == "__main__":
    unittest.main()
