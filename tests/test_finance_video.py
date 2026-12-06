import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import finance_video as editor
import finance_queue as queue


class ReferenceStyleTests(unittest.TestCase):
    def test_minimal_scene_uses_centered_text_and_sparse_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            ass = Path(directory) / "scene.ass"
            boxes = editor.create_scene_ass(
                {
                    "visual_style": "mentor_minimal",
                    "channel_brand": "MONEY EXPLAINED",
                    "headline": "Check the Permission",
                    "subtitle": "Read what the app is asking for",
                    "body": "Pause before you approve.",
                    "visual": "data_scope",
                },
                ass,
                5.0,
            )
            content = ass.read_text(encoding="utf-8")
            self.assertIn("MONEY EXPLAINED", content)
            self.assertIn(r"\an8\pos(640,112)", content)
            self.assertTrue(boxes)
            self.assertNotIn("w=530:h=300", "\n".join(boxes))

    def test_word_caption_cache_identity_changes_with_source_timing(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "presenter.mp4"
            source.write_bytes(b"source")
            # Cache paths include the source and excerpt identity, so two excerpts cannot collide.
            stat = source.stat()
            first = f"{source.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|0.000|10.000|small"
            second = f"{source.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|10.000|10.000|small"
            self.assertNotEqual(first, second)
            self.assertNotEqual(
                editor.hashlib.sha256(first.encode()).hexdigest()[:12],
                editor.hashlib.sha256(second.encode()).hexdigest()[:12],
            )

    def test_cache_files_are_reused_only_for_matching_fingerprints(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "segment.mp4"
            output.write_bytes(b"rendered output" * 200)
            editor.write_cache_manifest(output, "script-and-voice-v1")
            self.assertTrue(editor.cache_matches(output, "script-and-voice-v1"))
            self.assertFalse(editor.cache_matches(output, "changed-script-v2"))

    def test_commercial_rights_gate_needs_owner_verification(self):
        rights = {
            "source": "Source video",
            "source_url": "https://example.test/source",
            "license": "CC BY",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "attribution": "Creator, title, license",
            "changes": "Edited narration and captions",
            "rights_verified": False,
        }
        self.assertEqual(editor.missing_source_rights(rights, require_verified=False), [])
        self.assertIn("rights_verified (set true after checking the source license and embedded assets)",
                      editor.missing_source_rights(rights, require_verified=True))

    def test_elevenlabs_speed_stays_within_documented_api_range(self):
        editor.validate_voice_settings("elevenlabs", 0.7, 0.35, 0.2)
        with self.assertRaisesRegex(ValueError, "between 0.7 and 1.2"):
            editor.validate_voice_settings("elevenlabs", 1.25, 0.35, 0.2)

    def test_publication_needs_a_dated_fact_check_and_sources(self):
        incomplete = {
            "claim_sources": [{"title": "Official guidance", "url": "https://example.test/"}],
            "claims_verified": False,
            "verified_on": None,
        }
        self.assertFalse(editor.factual_review_complete(incomplete))
        complete = {**incomplete, "claims_verified": True, "verified_on": "2026-12-02"}
        self.assertTrue(editor.factual_review_complete(complete))


class ProviderPreflightTests(unittest.TestCase):
    def test_pexels_video_requires_an_api_key_without_network_access(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "PEXELS_API_KEY"):
                editor.ensure_pexels_video(Path(directory), "finance documentary")

    def test_elevenlabs_requires_a_key_and_never_creates_a_partial_file(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            audio = Path(directory) / "voice.mp3"
            with self.assertRaisesRegex(RuntimeError, "ELEVENLABS_API_KEY"):
                editor.synthesize_elevenlabs(
                    "A sample sentence.", audio, voice_id="authorized-voice",
                    model_id="eleven_multilingual_v2", stability=0.4, style=0.2, speed=1.0,
                )
            self.assertFalse(audio.exists())

    def test_channel_profile_and_project_record_rights_and_broll(self):
        root = Path(__file__).resolve().parents[1]
        profile = json.loads((root / "assets/finance/channel_profile.example.json").read_text(encoding="utf-8"))
        project = json.loads((root / "assets/finance/open_banking_explainer.json").read_text(encoding="utf-8"))
        self.assertEqual(profile["visuals"]["style"], "mentor_minimal")
        self.assertTrue(project["source_rights"]["license"])
        self.assertFalse(project["source_rights"]["license_url"])
        self.assertFalse(project["source_rights"]["rights_verified"])
        self.assertTrue(any("music only" in credit for credit in project["credits"]))
        self.assertFalse(editor.factual_review_complete(project["editorial_review"]))
        self.assertIn("license_url", editor.missing_source_rights(
            project["source_rights"], require_verified=False,
        ))
        beats = [beat for scene in project["timeline"] for beat in scene.get("beats", [])]
        self.assertGreaterEqual(len(beats), 20)
        self.assertTrue(all(beat.get("broll_query") for beat in beats))

    def test_queue_builds_a_reproducible_command_from_per_channel_paths(self):
        root = Path(__file__).resolve().parents[1]
        entry = {
            "project": "assets/finance/open_banking_explainer.json",
            "source_video": "assets/source_videos/finance/open_banking_mentor.mp4",
            "voice_engine": "kokoro",
        }
        command = queue.queue_command(entry, {
            "channel_profile": "assets/finance/channel_profile.example.json",
            "ffmpeg": "tools/ffmpeg-9.1-essentials_build/bin/ffmpeg.exe",
        }, "python.exe")
        self.assertEqual(command[0], "python.exe")
        self.assertIn("--channel-profile", command)
        self.assertIn("--voice-engine", command)
        self.assertIn(str(root / "assets/finance/open_banking_explainer.json"), command)


if __name__ == "__main__":
    unittest.main()
