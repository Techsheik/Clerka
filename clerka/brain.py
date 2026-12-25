"""Clerka AI Brain — turns Hausa/English voice notes and text into 1+ structured LedgerEntry objects."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from google import genai

from clerka.prompts import SYSTEM_INSTRUCTION
from clerka.schema import LedgerBatch, LedgerEntry

load_dotenv()

DEFAULT_MODEL = os.getenv("CLERKA_MODEL", "gemini-3.5-flash-lite")
FALLBACK_MODEL = os.getenv("CLERKA_FALLBACK_MODEL", "gemini-helium")

SUPPORTED_AUDIO_MIME_TYPES: dict[str, str] = {
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".m4a": "audio/m4a",
    ".mp3": "audio/mp3",
    ".mpeg": "audio/mpeg",
    ".wav": "audio/wav",
    ".aac": "audio/aac",
    ".webm": "audio/webm",
    ".flac": "audio/flac",
}


def detect_audio_mime_type(file_path: Path) -> str:
    """Map a local voice-note extension to a Gemini-supported audio MIME type."""
    ext = file_path.suffix.lower()
    if ext not in SUPPORTED_AUDIO_MIME_TYPES:
        supported = ", ".join(sorted(SUPPORTED_AUDIO_MIME_TYPES))
        raise ValueError(
            f"Unsupported audio format '{ext}' for {file_path.name}. Supported: {supported}"
        )
    return SUPPORTED_AUDIO_MIME_TYPES[ext]


class ClerkaBrain:
    """Stateless multimodal bookkeeping extractor powered by the Gemini Interactions API."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        fallback_model: Optional[str] = None,
    ) -> None:
        key = api_key or os.getenv("GEMINI_API_KEY")
        if not key or key == "your_gemini_api_key_here":
            raise RuntimeError(
                "GEMINI_API_KEY is missing. Copy .env.example to .env and paste your key from https://aistudio.google.com"
            )
        # Fail fast on 429 quota limits or slow responses instead of hanging.
        self.client = genai.Client(
            api_key=key,
            http_options={
                "timeout": 25_000,
                "retry_options": {
                    "attempts": 1,
                    "http_status_codes": [500, 502, 503, 504],
                },
            },
        )
        self.model = model or DEFAULT_MODEL
        if fallback_model:
            self.fallback_model = fallback_model
        elif self.model == "gemini-helium":
            self.fallback_model = "gemini-3.5-flash-lite"
        else:
            self.fallback_model = FALLBACK_MODEL if self.model != FALLBACK_MODEL else None

    def _run_batch_interaction(self, input_payload: str | list[dict]) -> LedgerBatch:
        models_to_try = [self.model]
        if self.fallback_model and self.fallback_model not in models_to_try:
            models_to_try.append(self.fallback_model)

        last_error: Optional[Exception] = None
        for idx, model_name in enumerate(models_to_try):
            try:
                interaction = self.client.interactions.create(
                    model=model_name,
                    system_instruction=SYSTEM_INSTRUCTION,
                    input=input_payload,
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": LedgerBatch.model_json_schema(),
                    },
                    store=False,
                )
                if not interaction.output_text:
                    raise RuntimeError(f"Model '{model_name}' returned an empty response.")
                return LedgerBatch.model_validate_json(interaction.output_text)
            except Exception as exc:
                last_error = exc
                err_str = f"{type(exc).__name__}: {exc}"
                should_fallback = any(
                    k in err_str
                    for k in ("429", "RESOURCE_EXHAUSTED", "Timeout", "timed out", "503", "504")
                )
                if should_fallback and idx + 1 < len(models_to_try):
                    continue
                raise

        raise RuntimeError(f"All models failed: {last_error}")

    def parse_audio_batch_result(
        self,
        audio_bytes: bytes,
        mime_type: str = "audio/ogg",
        context_hint: Optional[str] = None,
    ) -> LedgerBatch:
        """Transcribe and extract a LedgerBatch (entries + optional incomplete_note) from audio."""
        clean_mime = mime_type.split(";")[0].strip().lower() or "audio/ogg"
        if clean_mime == "audio/opus":
            clean_mime = "audio/ogg"
        audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")

        prompt_text = (
            "Listen to this trader's voice note and extract all distinct bookkeeping entries in JSON."
        )
        if context_hint:
            prompt_text = f"{context_hint}\n\n{prompt_text}"

        return self._run_batch_interaction(
            [
                {
                    "type": "text",
                    "text": prompt_text,
                },
                {
                    "type": "audio",
                    "data": audio_b64,
                    "mime_type": clean_mime,
                },
            ]
        )

    def parse_text_batch_result(self, message: str) -> LedgerBatch:
        """Extract a LedgerBatch (entries + optional incomplete_note) from plain text."""
        return self._run_batch_interaction(f"Trader message: {message}")

    def parse_audio_batch(self, audio_bytes: bytes, mime_type: str = "audio/ogg") -> list[LedgerEntry]:
        return self.parse_audio_batch_result(audio_bytes, mime_type=mime_type).entries

    def parse_text_batch(self, message: str) -> list[LedgerEntry]:
        return self.parse_text_batch_result(message).entries

    # Backwards-compatible single-entry helpers
    def parse_audio_bytes(self, audio_bytes: bytes, mime_type: str = "audio/ogg") -> LedgerEntry:
        return self.parse_audio_batch(audio_bytes, mime_type=mime_type)[0]

    def parse_audio(self, audio_path: str | Path) -> LedgerEntry:
        path = Path(audio_path)
        if not path.exists():
            raise FileNotFoundError(f"Audio file not found: {path}")
        mime_type = detect_audio_mime_type(path)
        return self.parse_audio_bytes(path.read_bytes(), mime_type=mime_type)

    def parse_text(self, message: str) -> LedgerEntry:
        return self.parse_text_batch(message)[0]
