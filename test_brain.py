"""Phase 1 CLI test runner for Clerka's Hausa/English audio-to-JSON brain.

Usage:
    # 1. Test ALL audio files in voice_notes/
    python test_brain.py

    # 2. Test a single voice note
    python test_brain.py voice_notes/note1.ogg

    # 3. Quick text dry-run (no audio needed yet)
    python test_brain.py --text "Na sayar da shinkafa buhu biyu a dubu dari da sittin, Malam Bala ya biya dubu dari"

    # 4. Run the 5 built-in Hausa/English text smoke tests
    python test_brain.py --demo
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from clerka.brain import ClerkaBrain, SUPPORTED_AUDIO_MIME_TYPES
from clerka.formatter import format_whatsapp_reply
from clerka.schema import LedgerEntry

VOICE_NOTES_DIR = Path(__file__).parent / "voice_notes"

DEMO_MESSAGES = [
    (
        "Note 1 (Pure Hausa sale + bashi)",
        "Na sayar da shinkafa buhu biyu a dubu dari da sittin, Malam Bala ya biya dubu dari, ya rage bashi dubu sittin.",
    ),
    (
        "Note 2 (English cash sale)",
        "I sold 3 cartons of Indomie for 24,000 naira cash.",
    ),
    (
        "Note 3 (Hausa expense)",
        "Na sayi man fetur na naira dubu goma sha biyar.",
    ),
    (
        "Note 4 (Hausa debt repayment)",
        "Malam Bala ya kawo naira dubu talatin daga cikin bashin sa.",
    ),
    (
        "Note 5 (Hausa summary query)",
        "Yau nawa na samu?",
    ),
]


def print_result(label: str, entry: LedgerEntry, elapsed_s: float) -> None:
    print("=" * 72)
    print(f"INPUT:  {label}  ({elapsed_s:.2f}s)")
    print("-" * 72)
    print(json.dumps(entry.model_dump(), indent=2, ensure_ascii=False))
    print("-" * 72)
    print(f"WHATSAPP REPLY PREVIEW:\n  {format_whatsapp_reply(entry)}")
    print("=" * 72)
    print(flush=True)


def collect_audio_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(
            p
            for p in target.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_AUDIO_MIME_TYPES
        )
    raise FileNotFoundError(f"Path not found: {target}")


def main() -> int:
    # Ensure UTF-8 printing on Windows terminals for ₦ and emojis
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Test Clerka's Hausa/English voice-to-JSON brain (Phase 1)."
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=str(VOICE_NOTES_DIR),
        help="Path to a single audio file or folder of voice notes (default: voice_notes/).",
    )
    parser.add_argument(
        "--text",
        type=str,
        help="Test a single text message instead of audio.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run the 5 built-in Hausa/English trader test sentences.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Override Gemini model (default: CLERKA_MODEL env or gemini-helium).",
    )
    args = parser.parse_args()

    try:
        brain = ClerkaBrain(model=args.model)
    except RuntimeError as exc:
        print(f"\n[SETUP NEEDED] {exc}\n")
        return 1

    print(f"\nClerka Phase 1 Brain — Model: {brain.model}\n")

    if args.text:
        t0 = time.perf_counter()
        entry = brain.parse_text(args.text)
        print_result(args.text, entry, time.perf_counter() - t0)
        return 0

    if args.demo:
        for label, msg in DEMO_MESSAGES:
            t0 = time.perf_counter()
            entry = brain.parse_text(msg)
            print_result(f"{label} — \"{msg}\"", entry, time.perf_counter() - t0)
        return 0

    audio_files = collect_audio_files(Path(args.path))
    if not audio_files:
        print(f"No audio files found in: {Path(args.path).resolve()}")
        print("Drop your .ogg, .m4a, .mp3, or .wav voice notes into voice_notes/ and run:")
        print("  python test_brain.py")
        print("\nOr test right now with text:")
        print("  python test_brain.py --demo")
        return 0

    print(f"Found {len(audio_files)} audio file(s). Processing...\n")
    for audio_file in audio_files:
        t0 = time.perf_counter()
        try:
            entry = brain.parse_audio(audio_file)
            print_result(audio_file.name, entry, time.perf_counter() - t0)
        except Exception as exc:
            print(f"[ERROR] {audio_file.name}: {exc}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
