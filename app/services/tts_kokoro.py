from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


def synthesize_to_file(text: str, output_path: str, voice: str | None = None) -> str:
    """Generate speech using the Kokoro TTS library if available.

    Notes:
    - This function requires the kokoro-tts library to be installed and configured.
    - If unavailable, it raises a RuntimeError so the caller can fallback.
    """
    try:
        import kokoro  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("kokoro-tts is not installed or unavailable") from exc

    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    try:
        # Placeholder invocation, as kokoro setup varies by installation/version.
        # Adjust as necessary for the local environment.
        # For example: audio_bytes = kokoro.tts(text=text, voice=voice or "neutral")
        audio_bytes: bytes = kokoro.tts(text=text, voice=voice or "neutral")  # type: ignore[attr-defined]
        with open(output_path, "wb") as f:
            f.write(audio_bytes)
        return output_path
    except Exception as exc:  # noqa: BLE001
        logger.exception("Kokoro TTS failed: %s", exc)
        raise
