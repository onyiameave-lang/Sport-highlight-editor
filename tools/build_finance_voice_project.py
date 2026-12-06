"""Align supplied finance narration, prepare scene audio, and build its project JSON."""
from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FINANCE = ROOT / "assets" / "finance"
AUDIO_DIR = FINANCE / "audio"
OUT = ROOT / "output" / "finance" / "financial_stability_mike_mills_voice"
SPEED = 0.98

STOCK = [
    {"local_file": "assets/finance/stock/payment_checkout.mp4", "creator": "Kampus Production", "source_url": "https://www.pexels.com/video/person-paying-groceries-via-credit-card-8421648/"},
    {"local_file": "assets/finance/stock/household_bills.mp4", "creator": "Mikhail Nilov", "source_url": "https://www.pexels.com/video/couple-looking-at-bill-invoice-and-payments-6962708/"},
    {"local_file": "assets/finance/stock/market_charts.mp4", "creator": "Rafael Minguet Delgado", "source_url": "https://www.pexels.com/video/dynamic-stock-market-charts-displayed-on-screens-38698437/"},
    {"local_file": "assets/finance/stock/finance_meeting.mp4", "creator": "Tiger Lily", "source_url": "https://www.pexels.com/video/hands-people-woman-office-7148575/"},
    {"local_file": "assets/finance/stock/local_market.mp4", "creator": "Airam Dato-on", "source_url": "https://www.pexels.com/video/shoppers-at-a-bustling-filipino-market-36066748/"},
    {"local_file": "assets/finance/stock/cash_budget.mp4", "creator": "Tima Miroshnichenko", "source_url": "https://www.pexels.com/video/man-counting-money-in-the-office-6699594/"},
]

WORD_RE = re.compile(r"[\w’']+", re.UNICODE)
SENTENCE_RE = re.compile(r"[^.!?]+(?:[.!?]+|$)", re.S)


def norm(value: str) -> str:
    return re.sub(r"[^a-z0-9']", "", value.lower().replace("’", "'"))


def sentences_and_tokens(text: str) -> tuple[list[dict], list[str]]:
    tokens = list(WORD_RE.finditer(text))
    result = []
    for match in SENTENCE_RE.finditer(text):
        sentence = match.group().strip()
        if not sentence:
            continue
        indices = [i for i, token in enumerate(tokens) if match.start() <= token.start() < match.end()]
        if indices:
            result.append({"text": sentence, "token_start": indices[0], "token_end": indices[-1] + 1})
    return result, [norm(token.group()) for token in tokens]


def align(script_tokens: list[str], timed_words: list[dict]) -> list[int]:
    asr_tokens = [norm(str(w["word"])) for w in timed_words]
    matcher = difflib.SequenceMatcher(None, asr_tokens, script_tokens, autojunk=False)
    mapped = [-1] * len(script_tokens)
    for tag, ai, aj, si, sj in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(sj - si):
                mapped[si + offset] = ai + offset
        elif tag == "replace":
            count = sj - si
            for offset in range(count):
                mapped[si + offset] = min(aj - 1, ai + int(offset * max(1, aj - ai) / max(1, count)))
        elif tag == "insert":
            for si_index in range(si, sj):
                mapped[si_index] = max(0, min(len(asr_tokens) - 1, ai - 1))
    if any(index < 0 for index in mapped):
        raise ValueError("Could not align every script word to the narration transcript")
    return mapped


def clip_category(sentence: str, number: int) -> tuple[str, str | None, str]:
    s = sentence.lower()
    if any(k in s for k in ("card", "payment", "paid", "pay ", "salary", "transaction", "invoice", "cash register")):
        return "Everyday payments", STOCK[0 if number % 2 == 0 else 4]["local_file"], "payment"
    if any(k in s for k in ("household", "rent", "mortgage", "family", "small business", "supplier", "hiring", "café", "business owner")):
        return "Households and businesses", STOCK[1 if number % 2 == 0 else 3]["local_file"], "bank_auth"
    if any(k in s for k in ("market", "investor", "investors", "asset", "bond", "price", "sell", "fund", "shares", "debt", "borrow")):
        return "Markets and risk", STOCK[2 if number % 2 == 0 else 5]["local_file"], "warning"
    if any(k in s for k in ("connected", "connection", "system", "infrastructure", "network", "institutions", "intermediaries")):
        return "Connections under pressure", STOCK[3]["local_file"], "data_scope"
    if any(k in s for k in ("liquidity", "cash shortage", "withdraw", "withdrawal", "deposit", "solvency", "capital")):
        return "Liquidity and resilience", None, "liquidity"
    if any(k in s for k in ("stability", "stable", "resilience", "buffer", "supervisor", "supervision")):
        return "Resilience", None, "buffer"
    if any(k in s for k in ("shock", "loss", "sell", "fall", "spread", "echo", "reaction", "stress")):
        return "How stress can spread", None, "feedback"
    if any(k in s for k in ("connection", "network", "infrastructure", "system", "route", "links")):
        return "The connections", None, "network"
    return ("How the system works", None, ("flow", "feedback", "network", "buffer")[number % 4])


def caption_for(sentence: str) -> str:
    words = sentence.split()
    if len(sentence) > 190:
        return " ".join(words[:23]).rstrip(" ,;:") + "…"
    return sentence


def call_ffmpeg(ffmpeg: Path, source: Path, start: float, end: float, destination: Path, speed: float) -> None:
    duration = max(0.25, end - start)
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.3f}", "-i", str(source), "-t", f"{duration / speed + 0.1:.3f}",
        "-af", f"atrim=duration={duration:.3f},asetpts=PTS-STARTPTS,atempo={speed},aresample=48000", "-ar", "48000", "-ac", "2",
        "-c:a", "pcm_s16le", str(destination),
    ], check=True)


def build_beats(part: int, ffmpeg: Path) -> list[dict]:
    script_path = FINANCE / f"financial_stability_voice_part{part}.txt"
    source = AUDIO_DIR / f"financial_stability_part{part}.mp3"
    words_path = source.with_suffix(".words.json")
    if not all(path.is_file() for path in (script_path, source, words_path)):
        raise FileNotFoundError(f"Missing audio, script, or word timing for part {part}")
    text = script_path.read_text(encoding="utf-8")
    sentence_list, script_tokens = sentences_and_tokens(text)
    timed = json.loads(words_path.read_text(encoding="utf-8"))["words"]
    mapping = align(script_tokens, timed)
    clips = []
    for i, sentence in enumerate(sentence_list):
        a0, a1 = mapping[sentence["token_start"]], mapping[sentence["token_end"] - 1]
        first = timed[a0]
        last = timed[a1]
        raw_start = max(0.0, float(first["start"]) - 0.045)
        raw_end = float(last["end"]) + 0.08
        if i:
            prev = clips[-1]
            boundary = (prev["raw_end"] + raw_start) / 2
            prev["raw_end"] = boundary
            raw_start = boundary
        clips.append({"text": sentence["text"], "raw_start": raw_start, "raw_end": raw_end})
    if clips:
        full_duration = float(json.loads(words_path.read_text(encoding="utf-8"))["duration"])
        clips[-1]["raw_end"] = min(full_duration, clips[-1]["raw_end"] + 0.12)

    beats = []
    for i, clip in enumerate(clips, start=1):
        headline, broll, visual = clip_category(clip["text"], i)
        audio_rel = f"output/finance/financial_stability_mike_mills_voice/work/voice/part{part}_{i:02d}.wav"
        call_ffmpeg(ffmpeg, source, clip["raw_start"], clip["raw_end"], ROOT / audio_rel, SPEED)
        beats.append({
            "headline": headline,
            "subtitle": caption_for(clip["text"]),
            "voiceover": audio_rel,
            "visual_style": "documentary" if broll else "classic_card",
            "visual": visual,
            "broll_path": broll,
            "dark_overlay": 0.18,
            "channel_brand": "MONEY EXPLAINED  /  PRACTICAL FINANCE",
        })
    for index in range(1, len(beats)):
        previous, current = beats[index - 1], beats[index]
        if current.get("broll_path") and current.get("broll_path") == previous.get("broll_path"):
            current_asset = next(i for i, item in enumerate(STOCK) if item["local_file"] == current["broll_path"])
            current["broll_path"] = STOCK[(current_asset + 1) % len(STOCK)]["local_file"]
    print(f"Part {part}: aligned {len(script_tokens)} script words to {len(timed)} timed words; made {len(beats)} sentence scenes.")
    return beats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ffmpeg", type=Path, default=ROOT / "tools" / "ffmpeg-9.1-essentials_build" / "bin" / "ffmpeg.exe")
    args = parser.parse_args()
    ffmpeg = args.ffmpeg.resolve()
    if not ffmpeg.is_file():
        raise FileNotFoundError(f"FFmpeg not found: {ffmpeg}")
    for asset in STOCK:
        if not (ROOT / asset["local_file"]).is_file():
            raise FileNotFoundError(f"Curated Pexels clip missing: {asset['local_file']}")

    part1 = build_beats(1, ffmpeg)
    part2 = build_beats(2, ffmpeg)
    prior = json.loads((FINANCE / "financial_stability_explainer.json").read_text(encoding="utf-8"))
    source_rights = dict(prior.get("source_rights", {}))
    source_rights["source_page_url"] = "https://commons.wikimedia.org/wiki/File:Financial_Stability_Review,_May_2017_-_Interview_V%C3%ADtor_Const%C3%A2ncio.webm"
    payload = {
        "title": "Why Your Money Depends on Financial Stability",
        "thumbnail_title": "Why Money Needs Stability",
        "description": (
            "What does financial stability mean in everyday life? This independently narrated explainer follows how "
            "payments, lending and markets connect households and businesses, and how stress can travel through those links. "
            "It includes a clearly dated 2017 European Central Bank interview excerpt with Vítor Constâncio. "
            "Educational content only; not investment or personal financial advice.\n\n"
            "Stock footage courtesy of Pexels creators Kampus Production, Mikhail Nilov, Rafael Minguet Delgado, "
            "Tiger Lily, Airam Dato-on and Tima Miroshnichenko. Each clip is identified in assets_used.json."
        ),
        "min_duration_seconds": 470,
        "max_duration_seconds": 600,
        "timeline": [
            {"type": "narration", "beats": part1},
            {"type": "presenter", "start": 23, "duration": 37, "historical_date": "May 2017"},
            {"type": "narration", "beats": part2},
        ],
        "stock_assets": [
            {"provider": "Pexels", **item, "license_url": "https://www.pexels.com/license/", "rights_review_status": "needs_review", "review_note": "Review visible people, logos, property context and any implied endorsement before commercial publication."}
            for item in STOCK
        ],
        "editorial_review": prior.get("editorial_review", {}),
        "source_rights": source_rights,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    project = OUT / "project.json"
    project.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Project ready: {project}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
