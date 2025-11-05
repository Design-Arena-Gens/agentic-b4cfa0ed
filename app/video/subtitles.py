from __future__ import annotations

import logging
import os
import subprocess

logger = logging.getLogger(__name__)


def burn_subtitles(input_video_path: str, srt_path: str, output_video_path: str) -> bool:
    """Burn SRT subtitles into a video using ffmpeg.

    Requires ffmpeg with libass support. Returns True on success.
    """
    os.makedirs(os.path.dirname(output_video_path), exist_ok=True)

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        input_video_path,
        "-vf",
        f"subtitles={srt_path}",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        output_video_path,
    ]

    try:
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return True
    except subprocess.CalledProcessError as exc:  # noqa: PERF203
        logger.exception("ffmpeg burn subtitles failed: %s", exc)
        return False
