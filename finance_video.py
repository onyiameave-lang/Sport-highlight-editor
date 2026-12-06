"""Build a finance explainer from presenter footage and motion-graphic scenes.

Each timeline entry is either a presenter excerpt or authored narration. Narration
can use a supplied recording, local Kokoro, or a higher-quality hosted voice service.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urlencode, quote
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DEFAULT_FFMPEG = Path(shutil.which("ffmpeg") or "ffmpeg")
WIDTH, HEIGHT, FPS = 1280, 720, 30
KOKORO_DIR = ROOT / "tools" / "models" / "kokoro"
KOKORO_MODEL = KOKORO_DIR / "kokoro-v1.0.int8.onnx"
KOKORO_VOICES = KOKORO_DIR / "voices-v1.0.bin"
KOKORO_BASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"
KOKORO_SHA256 = {
    "kokoro-v1.0.int8.onnx": "ae315a79b623f244700e4afb9246c46a26066782e049ba174bf3ba433970ee9c",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
_KOKORO_ENGINE = None
_WHISPER_ENGINES: dict[str, Any] = {}
_WARNED_MISSING_PEXELS_KEY = False
_ANNOUNCED_PEXELS = False
STOCK_SOURCES = {
    "phone_user": {
        "filename": "phone_user.jpg",
        "url": "https://images.pexels.com/photos/6927533/pexels-photo-6927533.jpeg?auto=compress&cs=tinysrgb&w=2560",
        "credit": "Polina Tankilevitch, ‘A Person Holding a Smartphone’ (Pexels), https://www.pexels.com/photo/a-person-holding-a-smartphone-6927533/",
    },
    "finance_data": {
        "filename": "finance_data.jpg",
        "url": "https://images.pexels.com/photos/6347733/pexels-photo-6347733.jpeg?auto=compress&cs=tinysrgb&w=2560",
        "credit": "Liza Summer, ‘Person using smartphone in daytime’ (Pexels), https://www.pexels.com/photo/person-using-smartphone-in-daytime-6347733/",
    },
    "wallet_app": {
        "filename": "wallet_app.jpg",
        "url": "https://images.pexels.com/photos/6406691/pexels-photo-6406691.jpeg?auto=compress&cs=tinysrgb&w=2560",
        "credit": "Tranmautritam, ‘Digital Wallet App on Smartphone’ (Pexels), https://www.pexels.com/photo/digital-wallet-app-on-smartphone-6406691/",
    },
    "payment": {
        "filename": "payment.jpg",
        "url": "https://images.pexels.com/photos/7621140/pexels-photo-7621140.jpeg?auto=compress&cs=tinysrgb&w=2560",
        "credit": "Ivan S, ‘A Person Paying using a Smartphone’ (Pexels), https://www.pexels.com/photo/a-person-paying-using-a-smartphone-7621140/",
    },
    "cyber_security": {
        "filename": "cyber_security.jpg",
        "url": "https://images.pexels.com/photos/5475814/pexels-photo-5475814.jpeg?auto=compress&cs=tinysrgb&w=2560",
        "credit": "Antoni Shkraba, ‘Person Holding Black Tablet Computer’ (Pexels), https://www.pexels.com/photo/person-holding-black-tablet-computer-5475814/",
    },
    "phone_laptop": {
        "filename": "phone_laptop.jpg",
        "url": "https://images.pexels.com/photos/9577225/pexels-photo-9577225.jpeg?auto=compress&cs=tinysrgb&w=2560",
        "credit": "Morthy Jameson, ‘Person Holding Blue and White Digital Device’ (Pexels), https://www.pexels.com/photo/person-holding-blue-and-white-digital-device-9577225/",
    },
    "online_payment": {
        "filename": "online_payment.jpg",
        "url": "https://images.pexels.com/photos/22046261/pexels-photo-22046261.jpeg?auto=compress&cs=tinysrgb&w=2560",
        "credit": "Vitaly Gariev, ‘Woman Sitting in an Office and Holding a Smartphone and a Credit Card’ (Pexels), https://www.pexels.com/photo/woman-sitting-in-an-office-and-holding-a-smartphone-and-a-credit-card-in-her-hands-22046261/",
    },
    "bank_building": {
        "filename": "bank_building.jpg",
        "url": "https://images.pexels.com/photos/7260951/pexels-photo-7260951.jpeg?auto=compress&cs=tinysrgb&w=2560",
        "credit": "Erik Mclean, ‘Exterior of modern bank building with arched passages’ (Pexels), https://www.pexels.com/photo/exterior-of-modern-bank-building-with-arched-passages-7260951/",
    },
}


def run(command: list[str], *, cwd: Path | None = None) -> str:
    try:
        result = subprocess.run(
            command, cwd=cwd, check=True, text=True, encoding="utf-8", errors="replace",
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    except subprocess.CalledProcessError as error:
        output = error.stdout or f"Command failed: {command[0]}"
        tail = "\n".join(output.splitlines()[-60:])
        raise RuntimeError(tail) from error
    return result.stdout


def run_ffmpeg_progress(command: list[str], *, duration: float, label: str, cwd: Path | None = None) -> None:
    """Show periodic FFmpeg progress for longer video renders."""
    progress_command = command[:-1] + ["-progress", "pipe:1", "-nostats", command[-1]]
    output: list[str] = []
    last_bucket = -1
    with subprocess.Popen(
        progress_command, cwd=cwd, text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1,
    ) as process:
        assert process.stdout is not None
        for raw in process.stdout:
            line = raw.rstrip()
            output.append(line)
            output = output[-80:]
            if line.startswith("out_time_us="):
                try:
                    seconds = int(line.partition("=")[2]) / 1_000_000
                    percent = min(100, int(seconds * 100 / max(duration, 0.1)))
                    bucket = percent // 10
                    if bucket > last_bucket:
                        last_bucket = bucket
                        print(f"  {label}: {percent}% ({seconds:.0f}s / {duration:.0f}s)", flush=True)
                except ValueError:
                    pass
        code = process.wait()
    if code:
        raise RuntimeError("\n".join(output[-60:]) or f"FFmpeg exited with code {code}")


def probe_duration(ffprobe: Path, video: Path) -> float:
    raw = run([
        str(ffprobe), "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(video),
    ]).strip()
    return float(raw)


def resolve_tool(value: Path, name: str) -> Path:
    found = shutil.which(str(value))
    if found:
        return Path(found).resolve()
    if value.is_file():
        return value.resolve()
    raise FileNotFoundError(f"{name} not found: {value}")


def wrap_text(text: str, limit: int = 48) -> list[str]:
    words = str(text).split()
    lines: list[str] = []
    line = ""
    for word in words:
        if len(line) + len(word) + bool(line) > limit:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        lines.append(line)
    return lines


def ass_escape(text: str) -> str:
    """Escape supplied text so it cannot inject ASS subtitle formatting."""
    return (str(text).replace("{", "〔").replace("}", "〕")
            .replace("\\", "／").replace("\n", " ").replace("\r", " "))


def ass_time(seconds: float) -> str:
    whole = int(seconds)
    centiseconds = int(round((seconds - whole) * 100))
    if centiseconds == 100:
        whole, centiseconds = whole + 1, 0
    return f"{whole // 3600}:{(whole % 3600) // 60:02d}:{whole % 60:02d}.{centiseconds:02d}"


def cache_fingerprint(value: Any) -> str:
    """Create a stable cache identity from user-visible inputs and settings."""
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def cache_matches(path: Path, fingerprint: str) -> bool:
    manifest = path.with_suffix(path.suffix + ".cache.json")
    if not path.is_file() or path.stat().st_size <= 1024 or not manifest.is_file():
        return False
    try:
        metadata = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return metadata.get("fingerprint") == fingerprint


def write_cache_manifest(path: Path, fingerprint: str) -> None:
    manifest = path.with_suffix(path.suffix + ".cache.json")
    manifest.write_text(json.dumps({"fingerprint": fingerprint}, indent=2), encoding="utf-8")


def missing_source_rights(rights: dict[str, Any], *, require_verified: bool) -> list[str]:
    required = ["source", "source_url", "license", "license_url", "attribution", "changes"]
    missing = [key for key in required if not rights.get(key)]
    if require_verified and rights.get("rights_verified") is not True:
        missing.append("rights_verified (set true after checking the source license and embedded assets)")
    return missing


def validate_voice_settings(engine: str, speed: float, stability: float, style: float) -> None:
    speed_limits = (0.7, 1.2) if engine == "elevenlabs" else (0.75, 1.25)
    if not speed_limits[0] <= speed <= speed_limits[1]:
        raise ValueError(f"--voice-speed must be between {speed_limits[0]} and {speed_limits[1]} for {engine}")
    if not 0 <= stability <= 1 or not 0 <= style <= 1:
        raise ValueError("ElevenLabs stability and style must be between 0 and 1")


def factual_review_complete(review: dict[str, Any]) -> bool:
    sources = review.get("claim_sources")
    has_source = isinstance(sources, list) and any(
        isinstance(item, dict) and item.get("title") and item.get("url")
        for item in sources
    )
    return review.get("claims_verified") is True and bool(review.get("verified_on")) and has_source


def create_scene_ass(scene: dict[str, Any], destination: Path, duration: float) -> list[str]:
    """Create positioned text and card backgrounds for an infographic scene."""
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,26,&H00FFFFFF,&H000000FF,&H00111B2C,&H00111B2C,0,0,0,0,100,100,0,0,1,1,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []

    def add(text: str, x: int, y: int, size: int, color: str = "&H00FFFFFF", bold: bool = False, align: int = 7) -> None:
        tag = f"{{\\an{align}\\pos({x},{y})\\fs{size}\\c{color}\\b{1 if bold else 0}}}"
        events.append(f"Dialogue: 0,{ass_time(0)},{ass_time(duration)},Default,,0,0,0,,{tag}{ass_escape(text)}")

    if scene.get("visual_style") == "stickman":
        if scene.get("subtitle"):
            for line_index, line in enumerate(wrap_text(str(scene["subtitle"]), 76)[:3]):
                add(line, 640, 625 + line_index * 24, 20, "&H00FFFFFF", False, 8)
        destination.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
        return [
            f"drawbox=x=0:y=600:w={WIDTH}:h=120:color=0x081321@0.66:t=fill",
            f"drawbox=x=0:y=600:w={WIDTH}:h=4:color=0x59e1be@0.90:t=fill",
            f"drawbox=x=0:y=696:w='min({WIDTH},{WIDTH}*t/{max(duration, 1):.4f})':h=4:color=0x59e1be@1:t=fill",
        ]

    if scene.get("visual_style") == "documentary":
        add(str(scene.get("channel_brand", "MONEY EXPLAINED")), 58, 44, 15, "&H00FFFFFF", True)
        if scene.get("headline"):
            add(str(scene["headline"]), 62, 520, 24, "&H00FFFFFF", True)
        if scene.get("subtitle"):
            for line_index, line in enumerate(wrap_text(str(scene["subtitle"]), 72)[:3]):
                add(line, 62, 562 + line_index * 24, 18, "&H00F1F1F1", False)
        destination.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
        return [
            f"drawbox=x=0:y=0:w={WIDTH}:h=110:color=black@0.16:t=fill",
            f"drawbox=x=0:y=492:w={WIDTH}:h=228:color=black@0.53:t=fill",
            f"drawbox=x=62:y=510:w=5:h=168:color=0xfa8b38@1:t=fill",
        ]

    if scene.get("visual_style") == "mentor_minimal":
        brand = str(scene.get("channel_brand", "FINANCE EXPLAINER"))
        add(brand, 58, 48, 16, "&H00FFFFFF", True)
        if scene.get("headline"):
            add(str(scene["headline"]), 640, 112, 30, "&H00FFFFFF", True, 8)
        if scene.get("subtitle"):
            add(str(scene["subtitle"]), 640, 166, 19, "&H00E6E6E6", False, 8)
        if scene.get("body"):
            add(str(scene["body"]), 640, 574, 29, "&H00FFFFFF", True, 2)
        visual = str(scene.get("visual", ""))
        if visual == "data_scope":
            boxes = [
                "drawbox=x=720:y=300:w=365:h=2:color=0xffffff@0.9:t=fill",
                "drawbox=x=720:y=341:w=260:h=2:color=0xffffff@0.7:t=fill",
                "drawbox=x=720:y=382:w=320:h=2:color=0xffffff@0.5:t=fill",
                "drawbox=x='720+mod(t*70,340)':y=291:w=12:h=100:color=0xffffff@1:t=fill",
            ]
        elif visual in {"shield", "warning"}:
            boxes = [
                "drawbox=x=869:y=280:w=74:h=3:color=0xffffff@1:t=fill",
                "drawbox=x=869:y=280:w=3:h=68:color=0xffffff@1:t=fill",
                "drawbox=x=940:y=280:w=3:h=68:color=0xffffff@1:t=fill",
                "drawbox=x=869:y=345:w=3:h=35:color=0xffffff@1:t=fill",
                "drawbox=x=940:y=345:w=3:h=35:color=0xffffff@1:t=fill",
                "drawbox=x=871:y=377:w=70:h=3:color=0xffffff@1:t=fill",
                "drawbox=x=885:y=330:w=42:h=3:color=0xffffff@1:t=fill",
                "drawbox=x=885:y=330:w=3:h=28:color=0xffffff@1:t=fill",
                "drawbox=x=924:y=330:w=3:h=28:color=0xffffff@1:t=fill",
                "drawbox=x=885:y=355:w=42:h=3:color=0xffffff@1:t=fill",
            ]
        elif visual in {"disconnect", "phone", "bank_auth", "payment"}:
            boxes = [
                "drawbox=x=778:y=288:w=238:h=2:color=0xffffff@0.8:t=fill",
                "drawbox=x=778:y=288:w=2:h=115:color=0xffffff@0.8:t=fill",
                "drawbox=x=1014:y=288:w=2:h=115:color=0xffffff@0.8:t=fill",
                "drawbox=x=778:y=401:w=238:h=2:color=0xffffff@0.8:t=fill",
                "drawbox=x='800+mod(t*78,170)':y=348:w=42:h=42:color=0xffffff@1:t=fill",
            ]
        else:
            boxes = []
        destination.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
        return boxes

    add(str(scene.get("channel_brand", "FINANCE EXPLAINER")), 94, 72, 17, "&H00C5E07F", True)
    add(str(scene.get("headline", "Money, Made Clear")), 92, 120, 38, bold=True)
    if scene.get("subtitle"):
        add(str(scene["subtitle"]), 94, 174, 23, "&H00D9C5B7")
    for i, line in enumerate(wrap_text(str(scene.get("body", "")), 39)[:5]):
        add(line, 94, 226 + i * 45, 22)
    add("Educational explainer  •  Check current rules for your country", 94, 640, 16, "&H00D9C5B7")

    boxes = [
        "drawbox=x=63:y=65:w=9:h=590:color=0x58d6b3@1:t=fill",
        "drawbox=x=690:y=248:w=530:h=300:color=0x192b40@0.88:t=fill",
        "drawbox=x=690:y=248:w=530:h=300:color=0x38516c@1:t=4",
        f"drawbox=x=94:y=675:w='min(1090,1090*t/{max(duration, 1):.4f})':h=4:color=0x58d6b3@1:t=fill",
    ]
    visual = str(scene.get("visual", "flow"))
    # Use a distinct, simple visual metaphor per narration beat. Moving accents,
    # changing details and short scenes keep the explainer from holding one card.
    accent = "0x58d6b3"
    if visual == "phone":
        boxes.extend([
            "drawbox=x=756:y=286:w=146:h=222:color=0x101b29@1:t=fill",
            "drawbox=x=765:y=296:w=128:h=200:color=0x24384f@1:t=fill",
            "drawbox=x=799:y=305:w=60:h=4:color=0x8ba2ba@1:t=fill",
            "drawbox=x=779:y=350:w=100:h=34:color=0x58d6b3@0.9:t=fill",
            "drawbox=x=779:y=397:w=100:h=34:color=0xf2b966@0.9:t=fill",
            "drawbox=x=779:y=444:w=100:h=34:color=0x5889e8@0.9:t=fill",
            "drawbox=x=772:y='343+mod(t*48,125)':w=114:h=3:color=0xffffff@0.9:t=fill",
        ])
        add("YOUR CHOICE", 1020, 324, 20, "&H00C5E07F", True, 8)
        add("Pick a useful service", 1020, 370, 20, bold=True, align=8)
        add("Read its request", 1020, 416, 17, "&H00D9C5B7", align=8)
    elif visual == "bank_auth":
        boxes.extend([
            "drawbox=x=754:y=335:w=146:h=152:color=0x26394f@1:t=fill",
            "drawbox=x=738:y=330:w=178:h=8:color=0xf2b966@1:t=fill",
            "drawbox=x=764:y=304:w=126:h=24:color=0xf2b966@1:t=fill",
            "drawbox=x=773:y=365:w=18:h=104:color=0x58d6b3@1:t=fill",
            "drawbox=x=818:y=365:w=18:h=104:color=0x58d6b3@1:t=fill",
            "drawbox=x=863:y=365:w=18:h=104:color=0x58d6b3@1:t=fill",
            "drawbox=x='930+mod(t*50,130)':y=404:w=12:h=12:color=0x58d6b3@1:t=fill",
            "drawbox=x=1070:y=340:w=96:h=138:color=0x26394f@1:t=fill",
        ])
        add("YOUR BANK", 827, 514, 18, "&H00D9C5B7", True, 8)
        add("SECURE REDIRECT", 1118, 514, 15, "&H00D9C5B7", True, 8)
        add("Sign in there", 1118, 411, 18, bold=True, align=8)
    elif visual == "data_scope":
        for i, (label, color) in enumerate((("Balance", "0x58d6b3"), ("Payments", "0xf2b966"), ("History", "0x5889e8"))):
            y = 300 + i * 67
            boxes.extend([
                f"drawbox=x=744:y={y}:w=444:h=48:color=0x26394f@1:t=fill",
                f"drawbox=x=744:y={y}:w='min(290,100+mod(t*35+{i*83},190))':h=48:color={color}@0.8:t=fill",
            ])
            add(label, 768, y + 12, 17, bold=True)
        add("ONLY WHAT YOU ALLOW", 966, 526, 18, "&H00C5E07F", True, 8)
    elif visual == "disconnect":
        boxes.extend([
            "drawbox=x=752:y=330:w=436:h=156:color=0x26394f@1:t=fill",
            "drawbox=x=790:y=392:w=330:h=20:color=0x101b29@1:t=fill",
            "drawbox=x='790+mod(t*105,280)':y=379:w=46:h=46:color=0x58d6b3@1:t=fill",
            "drawbox=x=1140:y=370:w=18:h=62:color=0x5889e8@1:t=fill",
        ])
        add("ACCESS ACTIVE", 970, 354, 20, "&H00C5E07F", True, 8)
        add("You can switch it off", 970, 448, 18, "&H00D9C5B7", bold=True, align=8)
    elif visual in {"shield", "warning"}:
        shield_color = "0xf2b966" if visual == "warning" else accent
        boxes.extend([
            "drawbox=x=822:y=300:w=142:h=142:color=0x26394f@1:t=fill",
            f"drawbox=x=870:y=324:w=48:h=92:color={shield_color}@1:t=fill",
            "drawbox=x=847:y=346:w=94:h=36:color=0x26394f@1:t=fill",
            "drawbox=x=878:y=351:w=32:h=25:color=0x26394f@1:t=fill",
            "drawbox=x=1070:y=302:w=106:h=202:color=0x26394f@1:t=fill",
            "drawbox=x=1083:y=330:w=80:h=6:color=0x58d6b3@1:t=fill",
            "drawbox=x=1083:y=355:w=80:h=6:color=0x58d6b3@1:t=fill",
            "drawbox=x=1083:y=380:w=80:h=6:color=0x58d6b3@1:t=fill",
            "drawbox=x=1083:y=405:w=80:h=6:color=0x58d6b3@1:t=fill",
        ])
        msg = {"shield": "PROTECT YOUR SIGN-IN", "warning": "PAUSE AND VERIFY"}[visual]
        add(msg, 996, 530, 18, "&H00C5E07F", True, 8)
    elif visual == "payment":
        boxes.extend([
            "drawbox=x=746:y=298:w=442:h=210:color=0x26394f@1:t=fill",
            "drawbox=x=746:y=298:w=442:h=48:color=0x58d6b3@1:t=fill",
            "drawbox=x=777:y=374:w=154:h=8:color=0xd9c5b7@0.9:t=fill",
            "drawbox=x=777:y=410:w=280:h=8:color=0xd9c5b7@0.6:t=fill",
            "drawbox=x=777:y=447:w=204:h=8:color=0xd9c5b7@0.6:t=fill",
            "drawbox=x='1056+mod(t*55,90)':y=430:w=36:h=36:color=0xf2b966@1:t=fill",
        ])
        add("CHECK THE DETAILS", 966, 324, 19, "&H00111B2C", True, 8)
        add("Amount  ·  Recipient  ·  Repeat?", 966, 536, 16, "&H00D9C5B7", True, 8)
    elif visual == "flow":
        labels = (("HOUSEHOLD", 752), ("BANK", 855), ("NETWORK", 958), ("SHOP", 1061))
        for i, (label, x) in enumerate(labels):
            boxes.append(f"drawbox=x={x}:y=365:w=82:h=70:color=0x26394f@1:t=fill")
            boxes.append(f"drawbox=x={x}:y=365:w=82:h=5:color={'0x58d6b3' if i < 3 else '0xf2b966'}@1:t=fill")
            add(label, x + 41, 394, 13, "&H00FFFFFF", True, 8)
            if i < len(labels) - 1:
                add("›", x + 93, 382, 25, "&H00C5E07F", True, 5)
        boxes.append("drawbox=x='752+mod(t*150,395)':y=458:w=12:h=12:color=0xf2b966@1:t=fill")
        add("A PAYMENT IN MOTION", 970, 520, 17, "&H00C5E07F", True, 8)
    elif visual == "feedback":
        labels = (("PRICE FALLS", 752), ("FORCED SALES", 902), ("PRICE FALLS FURTHER", 1052))
        for i, (label, x) in enumerate(labels):
            boxes.append(f"drawbox=x={x}:y=356:w=124:h=92:color=0x26394f@1:t=fill")
            boxes.append(f"drawbox=x={x}:y=356:w=124:h=5:color={'0xf2b966' if i == 0 else '0xfa8b38'}@1:t=fill")
            add(label, x + 62, 392, 14, "&H00FFFFFF", True, 8)
            if i < len(labels) - 1:
                add("›", x + 135, 382, 25, "&H00C5E07F", True, 5)
        boxes.append("drawbox=x='752+mod(t*125,420)':y=472:w=10:h=10:color=0xfa8b38@1:t=fill")
        add("A FEEDBACK LOOP", 970, 520, 18, "&H00F2B966", True, 8)
    elif visual == "liquidity":
        boxes.extend([
            "drawbox=x=752:y=340:w=422:h=142:color=0x26394f@1:t=fill",
            "drawbox=x=774:y=372:w=150:h=48:color=0x58d6b3@0.9:t=fill",
            "drawbox=x=1002:y=372:w=150:h=48:color=0x5889e8@0.9:t=fill",
            "drawbox=x=924:y=392:w=78:h=5:color=0xf2b966@1:t=fill",
            "drawbox=x='774+mod(t*80,340)':y=441:w=14:h=14:color=0xf2b966@1:t=fill",
        ])
        add("CASH NOW", 849, 389, 14, "&H00111B2C", True, 8)
        add("ASSETS LATER", 1077, 389, 13, "&H00111B2C", True, 8)
        add("TIMING GAP", 962, 520, 18, "&H00C5E07F", True, 8)
    elif visual == "network":
        edges = ((790, 370, 190, 0), (880, 385, 0, 92), (980, 385, 0, 92), (1000, 370, 150, 0), (880, 477, 190, 0))
        for x, y, w, h in edges:
            boxes.append(f"drawbox=x={x}:y={y}:w={max(w, 5)}:h={max(h, 5)}:color=0x5889e8@0.8:t=fill")
        nodes = ((752, 340, "BANK"), (858, 340, "FUND"), (964, 340, "MARKET"), (1070, 340, "BUSINESS"), (858, 454, "PAYMENTS"), (964, 454, "HOUSEHOLD"))
        for x, y, label in nodes:
            boxes.append(f"drawbox=x={x}:y={y}:w=94:h=42:color=0x26394f@1:t=fill")
            boxes.append(f"drawbox=x={x}:y={y}:w=94:h=4:color=0x58d6b3@1:t=fill")
            add(label, x + 47, y + 16, 12, "&H00FFFFFF", True, 8)
        boxes.append("drawbox=x='752+mod(t*110,400)':y=502:w=11:h=11:color=0xf2b966@1:t=fill")
        add("EXPOSURES CROSS CONNECT", 970, 536, 16, "&H00C5E07F", True, 8)
    elif visual == "buffer":
        for i, (label, color) in enumerate((("CAPITAL", "0x58d6b3"), ("LIQUIDITY", "0x5889e8"), ("OPERATIONS", "0xf2b966"))):
            y = 338 + i * 54
            boxes.extend([
                f"drawbox=x=770:y={y}:w=370:h=34:color=0x26394f@1:t=fill",
                f"drawbox=x=770:y={y}:w='min(310,105+mod(t*27+{i*71},205))':h=34:color={color}@0.9:t=fill",
            ])
            add(label, 794, y + 8, 14, "&H00111B2C", True)
        add("ROOM TO ABSORB A SHOCK", 970, 526, 16, "&H00C5E07F", True, 8)
    steps = scene.get("steps", [])
    if isinstance(steps, list) and steps:
        steps = steps[:3]
        card_w, gap, x0 = 145, 22, 718
        for i, item in enumerate(steps):
            if isinstance(item, dict):
                label, detail = str(item.get("label", "")), str(item.get("detail", ""))
            else:
                label, detail = str(item), ""
            x = x0 + i * (card_w + gap)
            boxes.extend([
                f"drawbox=x={x}:y=326:w={card_w}:h=156:color=0x26394f@1:t=fill",
                f"drawbox=x={x}:y=326:w={card_w}:h=5:color=0x58d6b3@1:t=fill",
            ])
            add(f"0{i+1}", x + 15, 354, 17, "&H00C5E07F", True)
            add(label, x + card_w // 2, 392, 18, bold=True, align=8)
            for j, line in enumerate(wrap_text(detail, 15)[:2]):
                add(line, x + card_w // 2, 425 + 22 * j, 15, "&H00D9C5B7", align=8)
            if i < len(steps) - 1:
                add("›", x + card_w + gap // 2, 378, 28, "&H00388BFA", True, 5)
    elif visual not in {"phone", "bank_auth", "data_scope", "shield", "warning", "disconnect", "payment", "flow", "feedback", "liquidity", "network", "buffer"}:
        boxes.extend([
            "drawbox=x=770:y=330:w=130:h=130:color=0x26394f@1:t=fill",
            "drawbox=x=1005:y=330:w=130:h=130:color=0x26394f@1:t=fill",
        ])
        add("BANK", 835, 390, 18, bold=True, align=8)
        add("APP", 1070, 390, 18, bold=True, align=8)
        add("›", 955, 385, 32, "&H00388BFA", True, 5)

    destination.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return boxes


def synthesize_sapi(text_file: Path, wav_file: Path) -> None:
    pwsh = shutil.which("pwsh")
    if not pwsh:
        raise RuntimeError(
            "Automatic narration needs PowerShell 7 with System.Speech. "
            "On other systems, add a 'voiceover' WAV path to each narration scene."
        )
    ps_script = text_file.with_suffix(".synthesize.ps1")
    ps_script.write_text(
        "Add-Type -AssemblyName System.Speech\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "$s.Rate = 0\n"
        f"$s.SetOutputToWaveFile('{wav_file.as_posix()}')\n"
        f"$text = Get-Content -LiteralPath '{text_file.as_posix()}' -Raw -Encoding UTF8\n"
        "$s.Speak($text)\n"
        "$s.Dispose()\n",
        encoding="utf-8",
    )
    run([pwsh, "-NoProfile", "-File", str(ps_script)])
    if not wav_file.is_file() or wav_file.stat().st_size < 1024:
        raise RuntimeError(f"Narration audio was not created: {wav_file}")


def ensure_kokoro_models() -> tuple[Path, Path]:
    """Fetch the quantized Kokoro model and bundled voice styles once."""
    KOKORO_DIR.mkdir(parents=True, exist_ok=True)
    for path in (KOKORO_MODEL, KOKORO_VOICES):
        if path.is_file() and path.stat().st_size > 1024 * 1024:
            with path.open("rb") as existing:
                if hashlib.file_digest(existing, "sha256").hexdigest() == KOKORO_SHA256[path.name]:
                    continue
            print(f"  Existing voice asset failed its checksum; replacing {path.name}", flush=True)
            path.unlink()
        url = f"{KOKORO_BASE_URL}/{path.name}"
        temporary = path.with_suffix(path.suffix + ".download")
        print(f"  Downloading neural voice asset: {path.name}", flush=True)
        request = urllib.request.Request(url, headers={"User-Agent": "finance-video/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as target:
                total = int(response.headers.get("Content-Length", "0"))
                read = 0
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    target.write(chunk)
                    read += len(chunk)
                    if total:
                        print(f"\r  {path.name}: {read * 100 // total}%", end="", flush=True)
            if total and read != total:
                raise RuntimeError(f"Incomplete download for {path.name}: {read} of {total} bytes")
            with temporary.open("rb") as downloaded:
                digest = hashlib.file_digest(downloaded, "sha256").hexdigest()
            expected = KOKORO_SHA256[path.name]
            if digest != expected:
                raise RuntimeError(f"SHA-256 check failed for {path.name}; refusing to use the downloaded file")
            temporary.replace(path)
            print(f"\r  Ready: {path.name} ({path.stat().st_size // (1024*1024)} MB)      ", flush=True)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
    return KOKORO_MODEL, KOKORO_VOICES


def ensure_stock_image(work_dir: Path, key: str) -> Path:
    """Cache a Pexels still in the video work folder for this edit."""
    if key not in STOCK_SOURCES:
        raise ValueError(f"Unknown stock image key: {key}")
    entry = STOCK_SOURCES[key]
    directory = work_dir / "stock"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / entry["filename"]
    if destination.is_file() and destination.stat().st_size > 20_000:
        return destination
    temporary = destination.with_suffix(".download")
    request = urllib.request.Request(entry["url"], headers={"User-Agent": "finance-video/1.0"})
    print(f"  Fetching licensed visual: {destination.name}", flush=True)
    try:
        with urllib.request.urlopen(request, timeout=45) as response, temporary.open("wb") as target:
            shutil.copyfileobj(response, target)
        if temporary.stat().st_size < 20_000:
            raise RuntimeError(f"Downloaded stock visual looks incomplete: {destination.name}")
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def ensure_pexels_video(work_dir: Path, query: str, *, max_duration: float = 24.0) -> tuple[Path, dict[str, Any]]:
    """Find and cache a landscape Pexels B-roll clip for an authored scene query."""
    global _ANNOUNCED_PEXELS
    api_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Set PEXELS_API_KEY to search licensed Pexels video; falling back to the scene photo/graphics.")
    query = " ".join(query.split())[:120]
    if not query:
        raise ValueError("broll_query cannot be empty")
    if not _ANNOUNCED_PEXELS:
        print("Stock video search by Pexels: https://www.pexels.com/api/", flush=True)
        _ANNOUNCED_PEXELS = True
    directory = work_dir / "stock" / "videos"
    directory.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", query.casefold()).strip("-")[:48] or "broll"
    digest = hashlib.sha256(query.encode("utf-8")).hexdigest()[:10]
    destination = directory / f"{slug}-{digest}.mp4"
    metadata_path = destination.with_suffix(".json")
    if destination.is_file() and destination.stat().st_size > 100_000 and metadata_path.is_file():
        return destination, json.loads(metadata_path.read_text(encoding="utf-8"))

    endpoint = "https://api.pexels.com/v1/videos/search?" + urlencode({
        "query": query, "per_page": 8, "orientation": "landscape",
    })
    request = urllib.request.Request(endpoint, headers={
        "Authorization": api_key, "User-Agent": "finance-video/1.0",
    })
    with urllib.request.urlopen(request, timeout=45) as response:
        results = json.load(response).get("videos", [])
    candidates: list[tuple[tuple[int, int, float, int], dict[str, Any], dict[str, Any]]] = []
    for video in results:
        files = [f for f in video.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("link")]
        if not files:
            continue
        video_duration = float(video.get("duration", 0))
        if video_duration and video_duration < 4:
            continue
        target_files = [f for f in files if WIDTH <= int(f.get("width", 0)) <= 1920]
        pool = target_files or files
        selected = max(pool, key=lambda f: (
            f.get("quality") == "hd",
            -abs(int(f.get("width", 0)) - 1920),
            int(f.get("width", 0)) * int(f.get("height", 0)),
        ))
        target_duration = min(15.0, max_duration * 0.65)
        score = (
            int(selected.get("width", 0)) >= WIDTH,
            int(selected.get("width", 0)) * int(selected.get("height", 0)),
            -abs(video_duration - target_duration),
            -int(video_duration),
        )
        candidates.append((score, video, selected))
    if not candidates:
        raise RuntimeError(f"Pexels returned no usable landscape video for: {query}")
    _, chosen, media = max(candidates, key=lambda item: item[0])
    temporary = destination.with_suffix(".download")
    download = urllib.request.Request(media["link"], headers={"User-Agent": "finance-video/1.0"})
    print(f"  Downloading licensed B-roll: {query}", flush=True)
    try:
        with urllib.request.urlopen(download, timeout=90) as response, temporary.open("wb") as target:
            total = int(response.headers.get("Content-Length", "0"))
            read = 0
            next_report = 10
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                target.write(chunk)
                read += len(chunk)
                if read > 250 * 1024 * 1024:
                    raise RuntimeError("Selected B-roll exceeds the 250 MB per-clip download limit")
                if total:
                    percent = min(100, read * 100 // total)
                    if percent >= next_report:
                        print(f"  B-roll download: {percent}%", flush=True)
                        next_report = (percent // 10 + 1) * 10
        if temporary.stat().st_size < 100_000:
            raise RuntimeError(f"Downloaded Pexels video is incomplete for query: {query}")
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    metadata = {
        "query": query,
        "provider": "Pexels",
        "video_id": chosen.get("id"),
        "creator": chosen.get("user", {}).get("name"),
        "creator_url": chosen.get("user", {}).get("url"),
        "source_url": chosen.get("url"),
        "license_url": "https://www.pexels.com/license/",
        "duration_seconds": chosen.get("duration"),
        "local_file": destination.name,
        "rights_review_status": "needs_review",
        "review_note": "Check identifiable people, trademarks, property, and implied endorsement for this specific edit.",
    }
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return destination, metadata


def synthesize_kokoro(text: str, wav_file: Path, *, voice: str, speed: float) -> None:
    """Use Kokoro ONNX for a natural-sounding offline neural voice."""
    global _KOKORO_ENGINE
    try:
        import soundfile as sf
        from kokoro_onnx import Kokoro
    except ImportError as error:
        raise RuntimeError(
            "Install the natural local voice packages with: "
            "& .\\.venv-win\\Scripts\\python.exe -m pip install -e \".[finance-voice]\""
        ) from error
    if _KOKORO_ENGINE is None:
        model, voices = ensure_kokoro_models()
        _KOKORO_ENGINE = Kokoro(str(model), str(voices))
    started = time.monotonic()
    print(f"  Synthesizing neural narration ({len(text.split())} words)…", flush=True)
    samples, sample_rate = _KOKORO_ENGINE.create(text, voice=voice, speed=speed, lang="en-us")
    sf.write(str(wav_file), samples, sample_rate)
    if not wav_file.is_file() or wav_file.stat().st_size < 1024:
        raise RuntimeError(f"Neural narration audio was not created: {wav_file}")
    print(f"  Narration ready in {time.monotonic()-started:.1f}s", flush=True)


def synthesize_elevenlabs(
    text: str,
    audio_file: Path,
    *,
    voice_id: str,
    model_id: str,
    stability: float,
    style: float,
    speed: float,
) -> None:
    """Generate narration through the paid ElevenLabs API; keys stay in the environment."""
    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Set ELEVENLABS_API_KEY to use ElevenLabs narration. Commercial use requires an eligible paid plan.")
    if not voice_id:
        raise RuntimeError("Set --voice-id to the ElevenLabs voice ID you have permission to use.")
    endpoint = f"https://api.elevenlabs.io/v1/text-to-speech/{quote(voice_id, safe='')}?output_format=mp3_44100_128"
    body = json.dumps({
        "text": text,
        "model_id": model_id,
        "voice_settings": {
            "stability": stability,
            "similarity_boost": 0.75,
            "style": style,
            "use_speaker_boost": True,
            "speed": speed,
        },
    }).encode("utf-8")
    request = urllib.request.Request(endpoint, data=body, headers={
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
        "User-Agent": "finance-video/1.0",
    })
    print(f"  Generating studio-style neural narration ({len(text.split())} words)…", flush=True)
    try:
        with urllib.request.urlopen(request, timeout=120) as response, audio_file.open("wb") as target:
            shutil.copyfileobj(response, target)
    except Exception as error:
        audio_file.unlink(missing_ok=True)
        details = ""
        if isinstance(error, urllib.error.HTTPError):
            details = error.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"ElevenLabs speech request failed: {details or error}") from error
    if not audio_file.is_file() or audio_file.stat().st_size < 1024:
        raise RuntimeError("ElevenLabs returned an empty or incomplete audio file")


def render_narration(
    ffmpeg: Path,
    ffprobe: Path,
    scene: dict[str, Any],
    index: int,
    work_dir: Path,
    *,
    voice_engine: str = "kokoro",
    voice: str = "af_heart",
    voice_speed: float = 0.96,
    voice_id: str = "",
    voice_model: str = "eleven_multilingual_v2",
    voice_stability: float = 0.42,
    voice_style: float = 0.20,
    reuse_audio: bool = False,
    reuse_scene: bool = False,
) -> Path:
    global _WARNED_MISSING_PEXELS_KEY
    voice_path = scene.get("voiceover")
    audio_fingerprint = ""
    if voice_path:
        audio = Path(voice_path)
        if not audio.is_absolute():
            audio = (ROOT / audio).resolve()
        if not audio.is_file():
            raise FileNotFoundError(f"Narration audio not found: {audio}")
        stat = audio.stat()
        audio_fingerprint = cache_fingerprint({"voiceover": str(audio.resolve()), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns})
        expected_scene = cache_fingerprint({"scene": scene, "audio": audio_fingerprint, "renderer": 2})
        cached_segment = work_dir / f"segment_{index:02d}.mp4"
        if reuse_scene and cache_matches(cached_segment, expected_scene):
            print(f"  Reusing verified narration scene {cached_segment.name}", flush=True)
            return cached_segment
    else:
        narration = str(scene.get("narration", "")).strip()
        if not narration:
            raise ValueError(f"Narration scene {index} needs 'narration' text or 'voiceover' WAV")
        text_path = work_dir / f"narration_{index:02d}.txt"
        audio_suffix = ".mp3" if voice_engine == "elevenlabs" else ".wav"
        audio = work_dir / f"narration_{index:02d}{audio_suffix}"
        audio_fingerprint = cache_fingerprint({
            "text": narration, "engine": voice_engine, "voice": voice,
            "voice_id": voice_id, "model": voice_model, "speed": voice_speed,
            "stability": voice_stability, "style": voice_style,
        })
        expected_scene = cache_fingerprint({"scene": scene, "audio": audio_fingerprint, "renderer": 2})
        cached_segment = work_dir / f"segment_{index:02d}.mp4"
        if reuse_scene and cache_matches(cached_segment, expected_scene):
            print(f"  Reusing verified narration scene {cached_segment.name}", flush=True)
            return cached_segment
        if not (reuse_audio and cache_matches(audio, audio_fingerprint)):
            if reuse_audio and audio.is_file():
                print(f"  Cached narration {index} is stale or unverified; generating current voice.", flush=True)
            text_path.write_text(narration, encoding="utf-8")
            if voice_engine == "kokoro":
                synthesize_kokoro(narration, audio, voice=voice, speed=voice_speed)
            elif voice_engine == "elevenlabs":
                synthesize_elevenlabs(narration, audio, voice_id=voice_id, model_id=voice_model,
                    stability=voice_stability, style=voice_style, speed=voice_speed)
            else:
                synthesize_sapi(text_path, audio)
            write_cache_manifest(audio, audio_fingerprint)

    # A short tail pause keeps adjacent spoken beats from running together.
    duration = probe_duration(ffprobe, audio) + 0.18
    scene_fingerprint = cache_fingerprint({"scene": scene, "audio": audio_fingerprint, "renderer": 2})
    ass_path = work_dir / f"scene_{index:02d}.ass"
    boxes = create_scene_ass(scene, ass_path, duration)
    segment = work_dir / f"segment_{index:02d}.mp4"
    image_path = None
    broll_path = None
    local_video = scene.get("broll_path")
    broll_query = scene.get("broll_query")
    if local_video:
        broll_path = Path(str(local_video))
        if not broll_path.is_absolute():
            broll_path = (ROOT / broll_path).resolve()
        if not broll_path.is_file():
            raise FileNotFoundError(f"Local B-roll file not found: {broll_path}")
    elif broll_query and os.environ.get("PEXELS_API_KEY", "").strip():
        try:
            broll_path, _ = ensure_pexels_video(
                work_dir, str(broll_query),
                max_duration=float(scene.get("broll_max_duration_seconds", 24.0)),
            )
        except Exception as error:
            print(f"  WARNING: Moving B-roll unavailable ({error})", flush=True)
    elif broll_query and not _WARNED_MISSING_PEXELS_KEY:
        print("  Pexels video search is off; set PEXELS_API_KEY to fetch moving B-roll. Using the local visual fallback.", flush=True)
        _WARNED_MISSING_PEXELS_KEY = True
    illustration = scene.get("illustration_path")
    if illustration and broll_path is None:
        image_path = Path(str(illustration))
        if not image_path.is_absolute():
            image_path = (ROOT / image_path).resolve()
        if not image_path.is_file():
            raise FileNotFoundError(f"Original illustration not found: {image_path}")
    image_key = scene.get("image_key")
    if not illustration and image_key and broll_path is None and scene.get("visual_style") != "mentor_minimal":
        try:
            image_path = ensure_stock_image(work_dir, str(image_key))
        except Exception as error:
            print(f"  WARNING: Stock visual unavailable ({error}); using animated graphic instead.", flush=True)
    background_filters = []
    if image_path or broll_path:
        background_filters = [
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase",
            f"crop={WIDTH}:{HEIGHT}", "setsar=1",
            f"drawbox=x=0:y=0:w={WIDTH}:h={HEIGHT}:color=0x07111e@{float(scene.get('dark_overlay', 0.54)):.2f}:t=fill",
        ]
    vf = (
        ",".join(background_filters + boxes)
        + f",subtitles=filename=scene_{index:02d}.ass,"
        + f"scale=1280:720,zoompan=z='1+0.026*(0.5-0.5*cos(2*PI*on/{max(1.0,duration*FPS):.3f}))':"
        + f"x='iw/2-(iw/zoom/2)+10*sin(2*PI*on/{max(1.0,duration*FPS):.3f})':"
        + f"y='ih/2-(ih/zoom/2)+6*cos(2*PI*on/{max(1.0,duration*FPS):.3f})':d=1:s=1280x720:fps=30,"
        + "format=yuv420p"
    )
    command = [str(ffmpeg), "-y", "-hide_banner", "-loglevel", "warning"]
    if broll_path:
        command.extend(["-stream_loop", "-1", "-i", str(broll_path)])
    elif image_path:
        command.extend(["-loop", "1", "-framerate", str(FPS), "-i", str(image_path)])
    else:
        background_color = "black" if scene.get("visual_style") == "mentor_minimal" else "0x111b2c"
        command.extend(["-f", "lavfi", "-i", f"color=c={background_color}:s={WIDTH}x{HEIGHT}:r={FPS}:d={duration:.3f}"])
    command.extend([
        "-i", str(audio), "-t", f"{duration:.3f}", "-vf", vf,
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,apad=pad_dur=0.18",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        "-shortest", str(segment),
    ])
    run_ffmpeg_progress(command, duration=duration, label=f"Animated scene {index}", cwd=work_dir)
    write_cache_manifest(segment, scene_fingerprint)
    return segment


def render_presenter(
    ffmpeg: Path,
    ffprobe: Path,
    source: Path,
    scene: dict[str, Any],
    index: int,
    work_dir: Path,
    *,
    caption_style: str = "words",
    whisper_model: str = "small",
    visual_style: str = "mentor_minimal",
    reuse_segment: bool = False,
) -> Path:
    start = float(scene.get("start", 0))
    duration = float(scene.get("duration", 0))
    if duration <= 0:
        raise ValueError(f"Presenter scene {index} needs a positive duration")
    source_duration = probe_duration(ffprobe, source)
    if start < 0 or start + duration > source_duration + 0.1:
        raise ValueError(
            f"Presenter scene {index} requests {start:.1f}–{start+duration:.1f}s, "
            f"but the source is {source_duration:.1f}s"
        )
    segment = work_dir / f"segment_{index:02d}.mp4"
    source_stat = source.stat()
    segment_fingerprint = cache_fingerprint({
        "source": str(source.resolve()),
        "source_size": source_stat.st_size,
        "source_mtime_ns": source_stat.st_mtime_ns,
        "scene": scene,
        "caption_style": caption_style,
        "caption_model": whisper_model,
        "visual_style": visual_style,
        "renderer": 2,
    })
    if reuse_segment and cache_matches(segment, segment_fingerprint):
        print(f"  Reusing verified presenter segment {segment.name}", flush=True)
        return segment
    caption_filter = ""
    if caption_style != "off":
        caption_path = create_word_captions(ffmpeg, source, start, duration, index, work_dir, whisper_model)
        if caption_path:
            caption_filter = f",subtitles=filename={caption_path.name}"
    grade = ",hue=s=0,eq=contrast=1.04:brightness=-0.015" if visual_style == "mentor_minimal" else ""
    vf = (
        f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,fps={FPS}{grade}{caption_filter},format=yuv420p"
    )
    run_ffmpeg_progress([
        str(ffmpeg), "-y", "-hide_banner", "-loglevel", "warning",
        "-ss", f"{start:.3f}", "-i", str(source), "-t", f"{duration:.3f}",
        "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.4,afade=t=out:st=" + f"{max(0,duration-0.4):.3f}:d=0.4",
        "-movflags", "+faststart", str(segment),
    ], duration=duration, label=f"Presenter scene {index}", cwd=work_dir)
    write_cache_manifest(segment, segment_fingerprint)
    return segment


def create_word_captions(
    ffmpeg: Path,
    source: Path,
    start: float,
    duration: float,
    index: int,
    work_dir: Path,
    model_name: str,
) -> Path:
    """Transcribe a presenter excerpt and create center-weighted karaoke captions."""
    source_stat = source.stat()
    cache_identity = f"{source.resolve()}|{source_stat.st_size}|{source_stat.st_mtime_ns}|{start:.3f}|{duration:.3f}|{model_name}"
    cache_key = hashlib.sha256(cache_identity.encode("utf-8")).hexdigest()[:12]
    subtitle_path = work_dir / f"presenter_{index}_{cache_key}.ass"
    if subtitle_path.is_file() and subtitle_path.stat().st_size > 100:
        return subtitle_path
    try:
        from faster_whisper import WhisperModel
    except ImportError as error:
        raise RuntimeError(
            "Word-timed presenter captions need the transcription extra. Install with: "
            "& .\\.venv-win\\Scripts\\python.exe -m pip install -e \".[transcription]\""
        ) from error

    audio_path = work_dir / f"presenter_{index}_{cache_key}.wav"
    if not audio_path.is_file() or audio_path.stat().st_size < 1024:
        print(f"  Extracting presenter audio for captions ({duration:.0f}s)…", flush=True)
        run([
            str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{start:.3f}", "-i", str(source), "-t", f"{duration:.3f}",
            "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(audio_path),
        ])
    if model_name not in _WHISPER_ENGINES:
        print(f"  Loading caption model ({model_name}, CPU int8)…", flush=True)
        _WHISPER_ENGINES[model_name] = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=min(4, max(1, (os.cpu_count() or 2) // 2)))
    model = _WHISPER_ENGINES[model_name]
    segments, _info = model.transcribe(str(audio_path), language="en", word_timestamps=True, vad_filter=True)
    words: list[tuple[float, float, str]] = []
    for segment_number, segment in enumerate(segments, start=1):
        if segment_number % 20 == 0:
            print(f"  Caption transcription: {segment_number} speech segments", flush=True)
        for word in (segment.words or []):
            clean = str(word.word).strip()
            if clean and word.end > word.start:
                words.append((max(0.0, float(word.start)), min(duration, float(word.end)), clean))
    if not words:
        raise RuntimeError(f"No speech was detected in presenter excerpt {index}")

    ass_header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,48,&H00FFFFFF,&H0000D7FF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,4,2,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    phrase: list[tuple[float, float, str]] = []
    def flush_phrase() -> None:
        if not phrase:
            return
        start_time, end_time = phrase[0][0], phrase[-1][1]
        parts = []
        for word_start, word_end, token in phrase:
            centiseconds = max(1, int(round((word_end - word_start) * 100)))
            parts.append(f"{{\\k{centiseconds}}}{ass_escape(token)}")
        text_line = " ".join(parts)
        text_line = "{\\an5\\pos(640,500)\\fs48\\b1}" + text_line
        events.append(f"Dialogue: 0,{ass_time(start_time)},{ass_time(max(end_time, start_time + 0.25))},Default,,0,0,0,,{text_line}")
        phrase.clear()

    for item in words:
        phrase.append(item)
        token = item[2]
        sentence_stop = bool(re.search(r"[.!?][\"'’)]?$", token))
        if sentence_stop or len(phrase) >= 4 or item[0] - phrase[0][0] >= 2.4:
            flush_phrase()
    flush_phrase()
    subtitle_path.write_text(ass_header + "\n".join(events) + "\n", encoding="utf-8")
    print(f"  Timed captions ready: {len(words)} words", flush=True)
    return subtitle_path


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")
    return slug or "finance-video"


def generate_thumbnail(
    ffmpeg: Path,
    video: Path,
    work_dir: Path,
    output_dir: Path,
    at_seconds: float,
    *,
    title: str = "Finance Explained",
    brand: str = "FINANCE EXPLAINER",
) -> Path:
    all_title_lines = wrap_text(title, 22)
    title_lines = all_title_lines[:2]
    if len(all_title_lines) > 2 and title_lines:
        title_lines[-1] = title_lines[-1].rstrip(" .") + "…"
    ass_path = work_dir / "thumbnail.ass"
    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,32,&H00FFFFFF,&H000000FF,&H00111B2C,&H00111B2C,1,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = [
        f"Dialogue: 0,0:00:00.00,0:00:02.00,Default,,0,0,0,,{{\\an7\\pos(64,46)\\fs20\\b1}}{ass_escape(brand.upper())}"
    ]
    for index, line in enumerate(title_lines):
        events.append(
            f"Dialogue: 0,0:00:00.00,0:00:02.00,Default,,0,0,0,,{{\\an7\\pos(64,{92 + index * 58})\\fs46\\b1}}{ass_escape(line.upper())}"
        )
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    thumbnail = output_dir / "thumbnail.jpg"
    run([
        str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{at_seconds:.2f}", "-i", str(video), "-frames:v", "1",
        "-vf", "drawbox=x=32:y=32:w=640:h=284:color=0x111b2c@1:t=fill,"
        "drawbox=x=64:y=196:w=220:h=5:color=0xfa8b38@1:t=fill,subtitles=filename=thumbnail.ass",
        "-q:v", "2", str(thumbnail),
    ], cwd=work_dir)
    return thumbnail


def mix_background_music(ffmpeg: Path, input_video: Path, music: Path, output_video: Path, duration: float) -> None:
    """Mix a licensed music bed under program audio with automatic ducking."""
    fade_out_start = max(0.0, duration - 3.0)
    run([
        str(ffmpeg), "-y", "-hide_banner", "-loglevel", "warning",
        "-i", str(input_video), "-stream_loop", "-1", "-i", str(music),
        "-filter_complex",
        "[1:a]volume=0.20,afade=t=in:st=0:d=2,"
        f"afade=t=out:st={fade_out_start:.3f}:d=3[bed];"
        "[bed][0:a]sidechaincompress=threshold=0.025:ratio=8:attack=25:release=450[ducked];"
        "[0:a][ducked]amix=inputs=2:duration=first:dropout_transition=2:weights='1 0.7',"
        "alimiter=limit=0.95[mix]",
        "-map", "0:v:0", "-map", "[mix]", "-t", f"{duration:.3f}",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(output_video),
    ])
    if not output_video.is_file() or output_video.stat().st_size <= 1024:
        raise RuntimeError("Background music mix did not create a usable output video")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Combine presenter footage with authored, narrated finance graphics."
    )
    parser.add_argument("--project", type=Path, required=True, help="Timeline JSON file")
    parser.add_argument("--source-video", type=Path, help="Presenter clip used by presenter timeline entries")
    parser.add_argument("--ffmpeg", type=Path, default=DEFAULT_FFMPEG)
    parser.add_argument("--ffprobe", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--channel-profile", type=Path, help="Reusable channel branding and voice/caption defaults JSON")
    parser.add_argument("--voice-engine", choices=("kokoro", "sapi", "elevenlabs"), help="Use local Kokoro, Windows SAPI, or natural hosted ElevenLabs speech")
    parser.add_argument("--voice", help="Kokoro voice name (for example af_heart, af_bella, am_michael)")
    parser.add_argument("--voice-speed", type=float, help="Narration pace (ElevenLabs: 0.7–1.2; Kokoro: 0.75–1.25)")
    parser.add_argument("--voice-id", help="ElevenLabs voice ID (use a voice you have permission to use)")
    parser.add_argument("--voice-model", help="ElevenLabs model ID; defaults to eleven_multilingual_v2")
    parser.add_argument("--voice-stability", type=float, help="ElevenLabs stability setting (0–1)")
    parser.add_argument("--voice-style", type=float, help="ElevenLabs style setting (0–1)")
    parser.add_argument("--caption-style", choices=("words", "off"), help="Word-timed captions for presenter clips, or off")
    parser.add_argument("--caption-model", help="Faster-Whisper model for presenter captions (default small)")
    parser.add_argument("--music", type=Path, help="Optional music bed with a documented commercial license")
    parser.add_argument("--reuse-narration-audio", action="store_true", help="Reuse existing narration WAV files and rerender the graphics")
    parser.add_argument("--reuse-presenter-segments", action="store_true", help="Reuse already rendered presenter clips")
    parser.add_argument("--thumbnail-only", action="store_true", help="Create a thumbnail for an existing final_video.mp4")
    parser.add_argument("--reuse-narration-scenes", action="store_true", help="Reuse existing rendered narration segments when revising the presenter clip")
    args = parser.parse_args()

    ffmpeg = resolve_tool(args.ffmpeg, "FFmpeg")
    ffprobe_default = ffmpeg.with_name("ffprobe.exe" if ffmpeg.suffix.lower() == ".exe" else "ffprobe")
    ffprobe = resolve_tool(args.ffprobe or ffprobe_default, "FFprobe")
    project = args.project.resolve()
    payload = json.loads(project.read_text(encoding="utf-8"))
    profile: dict[str, Any] = {}
    if args.channel_profile:
        profile_path = args.channel_profile.resolve()
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        print(f"Using channel profile: {profile.get('channel_name', profile_path.stem)}", flush=True)
    voice_profile = profile.get("voice", {})
    caption_profile = profile.get("captions", {})
    visual_profile = profile.get("visuals", {})
    voice_engine = args.voice_engine or voice_profile.get("engine", "kokoro")
    voice = args.voice or voice_profile.get("voice", "af_heart")
    voice_speed = args.voice_speed if args.voice_speed is not None else float(voice_profile.get("speed", 0.96))
    voice_id = args.voice_id or voice_profile.get("voice_id", "")
    voice_model = args.voice_model or voice_profile.get("model", "eleven_multilingual_v2")
    voice_stability = args.voice_stability if args.voice_stability is not None else float(voice_profile.get("stability", 0.42))
    voice_style = args.voice_style if args.voice_style is not None else float(voice_profile.get("style", 0.20))
    caption_style = args.caption_style or caption_profile.get("style", "words")
    caption_model = args.caption_model or caption_profile.get("model", "small")
    channel_brand = str(profile.get("brand_line", profile.get("channel_name", "FINANCE EXPLAINER")))
    visual_style = str(visual_profile.get("style", "mentor_minimal"))
    dark_overlay = float(visual_profile.get("broll_dark_overlay", 0.18))
    broll_max_duration = float(visual_profile.get("broll_max_duration_seconds", 24.0))
    if visual_style not in {"mentor_minimal", "classic_card", "documentary", "stickman"}:
        raise ValueError("Channel profile visuals.style must be 'mentor_minimal', 'classic_card', 'documentary' or 'stickman'")
    title = str(payload.get("title", "Finance Explainer")).strip()
    thumbnail_title = str(payload.get("thumbnail_title", title)).strip()
    source = args.source_video.resolve() if args.source_video else None
    if source and not source.is_file():
        raise FileNotFoundError(f"Source video not found: {source}")
    if any(s.get("type") == "presenter" for s in payload.get("timeline", [])) and source is None:
        raise ValueError("This timeline needs --source-video for its presenter entry")
    has_presenter = any(s.get("type") == "presenter" for s in payload.get("timeline", []))
    rights_required = bool(profile.get("rights_workflow", {}).get("require_source_license_record", False))
    source_rights = payload.get("source_rights") if isinstance(payload.get("source_rights"), dict) else {}
    if has_presenter:
        missing_rights = missing_source_rights(source_rights, require_verified=rights_required)
        if missing_rights:
            message = f"Presenter footage needs a structured rights record; missing: {', '.join(missing_rights)}"
            if rights_required:
                raise ValueError(message)
            print(f"WARNING: {message}", flush=True)
    music_record = payload.get("music") if isinstance(payload.get("music"), dict) else {}
    music_path = args.music or (Path(str(music_record["path"])) if music_record.get("path") else None)
    if music_path and not music_path.is_absolute():
        music_path = (project.parent / music_path).resolve()
    if music_path and not music_path.is_file():
        raise FileNotFoundError(f"Music file not found: {music_path}")
    if music_path and profile.get("rights_workflow", {}).get("require_source_license_record", False):
        missing_music_fields = [key for key in ("license", "license_url", "attribution") if not music_record.get(key)]
        if music_record.get("rights_verified") is not True:
            missing_music_fields.append("rights_verified (set true after checking the music license)")
        if missing_music_fields:
            raise ValueError("Commercial workflow requires music license and attribution in the project 'music' record")
    validate_voice_settings(voice_engine, voice_speed, voice_stability, voice_style)

    output_dir = args.output_dir or (ROOT / "output" / "finance" / slugify(title))
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir = output_dir / "work"
    work_dir.mkdir(exist_ok=True)
    final_video = output_dir / "final_video.mp4"
    if args.thumbnail_only:
        if not final_video.is_file():
            raise FileNotFoundError(f"Final video not found: {final_video}")
        duration = probe_duration(ffprobe, final_video)
        metadata_path = output_dir / "metadata.json"
        saved_time = None
        if metadata_path.is_file():
            try:
                saved_time = float(json.loads(metadata_path.read_text(encoding="utf-8")).get("thumbnail_time_seconds"))
            except (TypeError, ValueError, json.JSONDecodeError):
                saved_time = None
        sample_time = saved_time if saved_time is not None else min(duration * 0.65, max(0.0, duration - 1.0))
        thumbnail = generate_thumbnail(ffmpeg, final_video, work_dir, output_dir,
            min(sample_time, max(0.0, duration - 0.5)), title=thumbnail_title, brand=channel_brand)
        if metadata_path.is_file():
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            metadata["thumbnail"] = str(thumbnail)
            metadata["thumbnail_time_seconds"] = round(sample_time, 3)
            metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        upload_path = output_dir / "upload_pack.txt"
        if upload_path.is_file():
            current = upload_path.read_text(encoding="utf-8")
            if "THUMBNAIL\n" not in current:
                upload_path.write_text(current + f"\nTHUMBNAIL\n{thumbnail.name}\n", encoding="utf-8")
        print(f"Thumbnail created: {thumbnail}", flush=True)
        return 0
    segments: list[Path] = []
    segment_roles: list[str] = []
    timeline = payload.get("timeline", [])
    if not timeline:
        raise ValueError("Timeline must contain at least one scene")

    for index, scene in enumerate(timeline, start=1):
        kind = scene.get("type")
        beats = scene.get("beats") if kind == "narration" else None
        if isinstance(beats, list) and beats:
            print(f"[{index}/{len(timeline)}] Preparing narration scene with {len(beats)} visual beats…", flush=True)
            for beat_index, beat in enumerate(beats, start=1):
                beat_scene = {**scene, **beat}
                beat_scene.pop("beats", None)
                beat_scene["channel_brand"] = channel_brand
                beat_scene.setdefault("visual_style", visual_style)
                beat_scene.setdefault("dark_overlay", dark_overlay)
                beat_scene.setdefault("broll_max_duration_seconds", broll_max_duration)
                unit_index = index * 100 + beat_index
                print(f"  [{beat_index}/{len(beats)}] {beat_scene.get('headline', 'Narration')}…", flush=True)
                segments.append(render_narration(ffmpeg, ffprobe, beat_scene, unit_index, work_dir,
                    voice_engine=voice_engine, voice=voice, voice_speed=voice_speed,
                    voice_id=voice_id, voice_model=voice_model,
                    voice_stability=voice_stability, voice_style=voice_style,
                    reuse_audio=args.reuse_narration_audio, reuse_scene=args.reuse_narration_scenes))
                segment_roles.append("narration")
            continue
        print(f"[{index}/{len(timeline)}] Preparing {kind} scene…", flush=True)
        if kind == "narration":
            scene["channel_brand"] = channel_brand
            scene.setdefault("visual_style", visual_style)
            scene.setdefault("dark_overlay", dark_overlay)
            scene.setdefault("broll_max_duration_seconds", broll_max_duration)
            segments.append(render_narration(ffmpeg, ffprobe, scene, index, work_dir,
                voice_engine=voice_engine, voice=voice, voice_speed=voice_speed,
                voice_id=voice_id, voice_model=voice_model,
                voice_stability=voice_stability, voice_style=voice_style,
                reuse_audio=args.reuse_narration_audio, reuse_scene=args.reuse_narration_scenes))
            segment_roles.append("narration")
        elif kind == "presenter":
            assert source is not None
            cached = work_dir / f"segment_{index:02d}.mp4"
            segments.append(render_presenter(ffmpeg, ffprobe, source, scene, index, work_dir,
                caption_style=caption_style, whisper_model=caption_model, visual_style=visual_style,
                reuse_segment=args.reuse_presenter_segments))
            segment_roles.append("presenter")
        else:
            raise ValueError(f"Unknown timeline scene type at #{index}: {kind!r}")

    manifest = work_dir / "segments.txt"
    manifest.write_text("\n".join(f"file '{p.as_posix()}'" for p in segments) + "\n", encoding="utf-8")
    print("Joining scenes and encoding the final video…", flush=True)
    program_video = work_dir / "program_audio.mp4" if music_path else final_video
    run([
        str(ffmpeg), "-y", "-hide_banner", "-loglevel", "warning",
        "-f", "concat", "-safe", "0", "-i", str(manifest),
        "-map", "0:v:0", "-map", "0:a:0", "-dn", "-write_tmcd", "0",
        "-metadata:s:v:0", "timecode=", "-c", "copy", "-movflags", "+faststart", str(program_video),
    ])
    duration = probe_duration(ffprobe, program_video)
    if music_path:
        print("Mixing the licensed music bed under dialogue…", flush=True)
        mix_background_music(ffmpeg, program_video, music_path, final_video, duration)
    else:
        final_video = program_video
    minimum = float(payload.get("min_duration_seconds", 0))
    maximum = float(payload.get("max_duration_seconds", 0))
    if minimum and duration < minimum:
        raise ValueError(f"Output is {duration:.1f}s; project requires at least {minimum:.1f}s")
    if maximum and duration > maximum:
        raise ValueError(f"Output is {duration:.1f}s; project allows at most {maximum:.1f}s")
    thumbnail_time = None
    elapsed = 0.0
    presenter_seen = False
    first_narration_time = None
    for segment, role in zip(segments, segment_roles):
        segment_duration = probe_duration(ffprobe, segment)
        if role == "presenter":
            presenter_seen = True
        elif role == "narration":
            if first_narration_time is None:
                first_narration_time = elapsed + min(max(segment_duration * 0.40, 1.0), max(segment_duration - 1.0, 1.0))
            if presenter_seen:
                thumbnail_time = elapsed + min(max(segment_duration * 0.40, 1.0), max(segment_duration - 1.0, 1.0))
                break
        elapsed += segment_duration
    if thumbnail_time is None:
        thumbnail_time = first_narration_time if first_narration_time is not None else min(4.0, max(0.0, duration - 1.0))
    thumbnail = generate_thumbnail(ffmpeg, final_video, work_dir, output_dir,
        min(thumbnail_time, max(0.0, duration - 0.5)), title=thumbnail_title, brand=channel_brand)
    voice_sample = None
    first_narration = next((s for s in timeline if s.get("type") == "narration"), None)
    if first_narration:
        sample_beats = first_narration.get("beats") or [first_narration]
        sample_suffix = ".mp3" if voice_engine == "elevenlabs" else ".wav"
        sample_files = [work_dir / f"narration_{100 + i:02d}{sample_suffix}" for i in range(1, len(sample_beats) + 1)]
        sample_files = [p for p in sample_files if p.is_file()]
        if sample_files:
            sample_manifest = work_dir / "voice_sample_segments.txt"
            sample_manifest.write_text("\n".join(f"file '{p.as_posix()}'" for p in sample_files) + "\n", encoding="utf-8")
            voice_sample = output_dir / "voice_sample.wav"
            run([
                str(ffmpeg), "-y", "-hide_banner", "-loglevel", "warning",
                "-f", "concat", "-safe", "0", "-i", str(sample_manifest),
                "-c:a", "pcm_s16le", str(voice_sample),
            ], cwd=work_dir)
    credits = list(payload.get("credits", []))
    if has_presenter:
        source_title = str(source_rights.get("source", "source not specified")).rstrip(" .")
        source_title = re.sub(r"^European Central Bank,\s*", "", source_title, flags=re.IGNORECASE)
        source_page = source_rights.get("source_page_url") or source_rights.get("source_url", "")
        credits.append(
            f"Historical interview excerpt: European Central Bank, {source_title}, 00:23–01:00. "
            f"Source page: {source_page}. License: {source_rights.get('license', 'license unverified')} "
            f"{source_rights.get('license_url', '')}. The excerpt is edited and captioned; no endorsement is implied."
        )
    used_beats = [
        beat for scene in timeline
        for beat in ([scene] + (scene.get("beats", []) or []))
        if isinstance(beat, dict)
    ]
    cached_video_queries: set[str] = set()
    video_directory = work_dir / "stock" / "videos"
    if video_directory.is_dir():
        for metadata_file in video_directory.glob("*.json"):
            try:
                existing_video = json.loads(metadata_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            local_file = video_directory / str(existing_video.get("local_file", ""))
            if existing_video.get("query") and local_file.is_file():
                cached_video_queries.add(str(existing_video["query"]))
    used_stock_keys: set[str] = set()
    if visual_style != "mentor_minimal":
        for beat in used_beats:
            image_key = beat.get("image_key")
            query = str(beat.get("broll_query", "")).strip()
            if query and query in cached_video_queries:
                continue
            if image_key in STOCK_SOURCES and (work_dir / "stock" / STOCK_SOURCES[str(image_key)]["filename"]).is_file():
                used_stock_keys.add(str(image_key))
    for key in sorted(used_stock_keys):
        credits.append(f"Stock photo: {STOCK_SOURCES[key]['credit']}. Pexels License: https://www.pexels.com/license/ (free commercial use; attribution appreciated).")
    used_video_queries = {
        str(beat["broll_query"]).strip()
        for beat in used_beats if str(beat.get("broll_query", "")).strip()
    }
    stock_video_credits: list[str] = []
    asset_ledger: list[dict[str, Any]] = [
        {
            "asset_type": "photo",
            "provider": "Pexels",
            "creator_credit": STOCK_SOURCES[key]["credit"],
            "license_url": "https://www.pexels.com/license/",
            "local_file": STOCK_SOURCES[key]["filename"],
            "rights_review_status": "needs_review",
            "review_note": "Check identifiable people, trademarks, property, and implied endorsement for this specific edit.",
        }
        for key in sorted(used_stock_keys)
    ]
    for metadata_file in sorted(video_directory.glob("*.json")) if video_directory.is_dir() else []:
        video_meta = json.loads(metadata_file.read_text(encoding="utf-8"))
        media_file = video_directory / str(video_meta.get("local_file", ""))
        if video_meta.get("query") not in used_video_queries or not media_file.is_file():
            continue
        asset_ledger.append({"asset_type": "video", **video_meta})
        stock_video_credits.append(
            f"Stock video: {video_meta.get('creator') or 'creator'} via Pexels, "
            f"{video_meta.get('source_url') or ''}. License: {video_meta.get('license_url')}. "
            "Check for separate model, property, and trademark rights before commercial publication."
        )
    for stock_asset in payload.get("stock_assets", []):
        if not isinstance(stock_asset, dict):
            continue
        local_file = str(stock_asset.get("local_file", ""))
        local_path = Path(local_file)
        if not local_path.is_absolute():
            local_path = (ROOT / local_path).resolve()
        if not local_path.is_file():
            raise FileNotFoundError(f"Project stock asset not found: {local_path}")
        ledger_entry = {
            "asset_type": "video",
            "provider": stock_asset.get("provider", "Pexels"),
            "creator_credit": stock_asset.get("creator", ""),
            "source_url": stock_asset.get("source_url", ""),
            "license_url": stock_asset.get("license_url", "https://www.pexels.com/license/"),
            "local_file": local_file,
            "rights_review_status": stock_asset.get("rights_review_status", "needs_review"),
            "review_note": stock_asset.get("review_note", "Review visible people, marks, and implied endorsement."),
        }
        asset_ledger.append(ledger_entry)
        stock_video_credits.append(
            f"Stock video: {ledger_entry['creator_credit'] or 'creator'} via {ledger_entry['provider']}, "
            f"{ledger_entry['source_url']}. License: {ledger_entry['license_url']}. "
            "Review visible people, logos and implied endorsement before commercial publication."
        )
    credits.extend(stock_video_credits)
    if music_path:
        attribution = music_record.get("attribution", music_path.name)
        license_name = music_record.get("license", "unrecorded; review before publication")
        license_url = music_record.get("license_url", "")
        credits.append(f"Background music: {attribution}. License: {license_name}. {license_url}".strip())
    rights_verified = (not has_presenter) or source_rights.get("rights_verified") is True
    music_verified = (not music_path) or music_record.get("rights_verified") is True
    assets_verified = all(asset.get("rights_review_status") == "approved" for asset in asset_ledger)
    editorial_review = payload.get("editorial_review") if isinstance(payload.get("editorial_review"), dict) else {}
    facts_verified = factual_review_complete(editorial_review)
    publication_ready = rights_verified and music_verified and assets_verified and facts_verified
    review_items = []
    if not rights_verified:
        review_items.append("Verify the presenter source license and embedded audio/graphics, then set source_rights.rights_verified=true.")
    if not music_verified:
        review_items.append("Verify the music license and attribution, then set music.rights_verified=true.")
    if not assets_verified:
        review_items.append("Review media in assets_used.json for likeness, property, trademark and endorsement rights; mark cleared entries approved.")
    if not facts_verified:
        review_items.append("Verify factual claims against the project's primary sources, then set editorial_review.claims_verified=true and record verified_on.")
    if asset_ledger:
        (output_dir / "assets_used.json").write_text(json.dumps(asset_ledger, indent=2), encoding="utf-8")
        if any(asset.get("rights_review_status") != "approved" for asset in asset_ledger):
            credits.append("PUBLICATION REVIEW REQUIRED: Review each entry in assets_used.json for third-party likeness, property, trademark and endorsement rights before commercial release.")
    else:
        (output_dir / "assets_used.json").unlink(missing_ok=True)
    upload = [
        f"TITLE\n{title}\n",
        "DESCRIPTION\n" + str(payload.get("description", "")) + "\n",
        "CREDITS / RIGHTS NOTES\n" + "\n".join(str(c) for c in credits) + "\n",
        f"THUMBNAIL\n{thumbnail.name}\n",
        f"VOICE SAMPLE\n{voice_sample.name if voice_sample else 'not available'}\n",
        f"DURATION\n{duration:.1f} seconds ({duration/60:.2f} minutes)\n",
        f"PUBLICATION RIGHTS STATUS\n{'Review fields marked complete; conduct final legal/platform review.' if publication_ready else 'DRAFT ONLY — not cleared for commercial publication.'}\n",
        "REQUIRED REVIEW\n" + ("No outstanding media review flags recorded.\n" if not review_items else "\n".join(f"- {item}" for item in review_items) + "\n"),
    ]
    (output_dir / "upload_pack.txt").write_text("\n".join(upload), encoding="utf-8")
    (output_dir / "metadata.json").write_text(json.dumps({
        "title": title,
        "duration_seconds": round(duration, 3),
        "source_video": str(source) if source else None,
        "timeline": timeline,
        "credits": credits,
        "output": str(final_video),
        "thumbnail": str(thumbnail),
        "thumbnail_time_seconds": round(thumbnail_time, 3),
        "voice_sample": str(voice_sample) if voice_sample else None,
        "channel_profile": profile,
        "voice_settings": {
            "engine": voice_engine, "voice": voice, "voice_id": voice_id or None,
            "model": voice_model, "speed": voice_speed,
        },
        "caption_settings": {"style": caption_style, "model": caption_model},
        "visual_settings": {"style": visual_style, "broll_dark_overlay": dark_overlay},
        "source_rights": source_rights or None,
        "editorial_review": editorial_review or None,
        "facts_verified": facts_verified,
        "stock_videos": asset_ledger,
        "music": ({**music_record, "path": str(music_path)} if music_path else None),
        "publication_ready": publication_ready,
        "publication_review_items": review_items,
    }, indent=2), encoding="utf-8")
    print(f"Done: {final_video}", flush=True)
    print(f"Length: {duration/60:.2f} minutes", flush=True)
    print(f"Credit notes: {output_dir / 'upload_pack.txt'}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError, RuntimeError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
