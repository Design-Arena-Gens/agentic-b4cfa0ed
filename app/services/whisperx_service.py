from __future__ import annotations

import logging
import os
import shutil
import subprocess
from typing import Optional

logger = logging.getLogger(__name__)


def is_whisperx_available() -> bool:
    return shutil.which("whisperx") is not None


def transcribe_to_srt(audio_path: str, output_srt_path: str, language: Optional[str] = None) -> bool:
    """Transcribe and align using WhisperX CLI, saving SRT subtitles.

    Returns True on success, False otherwise.
    """
    if not is_whisperx_available():
        logger.warning("WhisperX CLI not found in PATH")
        return False

    os.makedirs(os.path.dirname(output_srt_path), exist_ok=True)
    out_dir = os.path.dirname(output_srt_path)

    cmd = [
        "whisperx",
        audio_path,
        "--output_format",
        "srt",
        "--output_dir",
        out_dir,
    ]
    if language:
        cmd += ["--language", language]

    try:
        subprocess.run(cmd, check=True)
        # WhisperX names file based on input; find produced .srt
        base = os.path.splitext(os.path.basename(audio_path))[0]
        produced = os.path.join(out_dir, f"{base}.srt")
        if os.path.exists(produced):
            if produced != output_srt_path:
                os.replace(produced, output_srt_path)
            return True
        return False
    except subprocess.CalledProcessError as exc:
        logger.exception("WhisperX failed: %s", exc)
        return False
