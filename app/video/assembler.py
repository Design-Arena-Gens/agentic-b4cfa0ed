from __future__ import annotations

import logging
import math
import os
import tempfile
from dataclasses import dataclass
from typing import List, Optional, Tuple

import requests
from moviepy.editor import (  # type: ignore
    AudioFileClip,
    CompositeAudioClip,
    ImageClip,
    VideoFileClip,
    concatenate_videoclips,
)

logger = logging.getLogger(__name__)

TARGET_SIZE = (1280, 720)


@dataclass
class SceneSpec:
    narration: str
    media_source: str  # "pexels" or "ai"
    query: str
    media_type: str  # "photo" or "video"
    selected_asset_url: Optional[str] = None
    duration: Optional[float] = None  # seconds


def download_to_temp(url: str, suffix: str) -> str:
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    with requests.get(url, stream=True, timeout=180) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
    return path


def _fit_clip_to_target(clip):
    # Resize clip to fit inside TARGET_SIZE, letterbox with black bars
    w, h = clip.size
    target_w, target_h = TARGET_SIZE
    scale = min(target_w / w, target_h / h)
    new_w, new_h = int(w * scale), int(h * scale)
    clip = clip.resize(newsize=(new_w, new_h))
    clip = clip.on_color(size=TARGET_SIZE, color=(0, 0, 0), pos="center")
    return clip


def _loop_to_duration(clip, duration: float):
    if clip.duration >= duration:
        return clip.subclip(0, duration)
    parts = []
    remaining = duration
    while remaining > 0:
        seg = min(clip.duration, remaining)
        parts.append(clip.subclip(0, seg))
        remaining -= seg
    return concatenate_videoclips(parts, method="compose")


def concatenate_audios(audio_paths: List[str], output_path: str, gap_s: float = 0.2) -> Tuple[str, List[float]]:
    """Concatenate a sequence of audio files with small gaps.

    Returns tuple of (output_path, durations_per_segment)
    """
    audio_clips = []
    durations: List[float] = []
    for idx, path in enumerate(audio_paths):
        a = AudioFileClip(path)
        audio_clips.append(a)
        durations.append(a.duration)
        if gap_s and idx < len(audio_paths) - 1:
            # add silence gap using a zero-length audio segment approximated by setting start times later
            # We'll handle gap by inserting a blank AudioFileClip of length gap_s
            silent = a.fx(lambda c: c.volumex(0)).subclip(a.duration - min(0.01, a.duration))
            # Workaround: moviepy lacks simple silent clip; keep track externally
            audio_clips.append(silent.set_duration(gap_s))
    final = CompositeAudioClip(audio_clips)
    final.write_audiofile(output_path, fps=44100, nbytes=2)
    final.close()
    for a in audio_clips:
        try:
            a.close()
        except Exception:  # noqa: BLE001
            pass
    return output_path, durations


def assemble_video(
    scenes: List[SceneSpec],
    output_video_path: str,
    combined_audio_path: Optional[str] = None,
    subtitles_srt_path: Optional[str] = None,
) -> str:
    """Build the final video from scenes, optional combined audio, and optional subtitles.

    - Downloads necessary media assets
    - Creates video clips sized to 1280x720
    - For images, uses ImageClip with specified duration
    - For videos, trims or loops to match duration
    - If combined_audio_path is provided, attaches it to the final video
    - Note: Subtitles burning should be done in a separate ffmpeg step
    """
    os.makedirs(os.path.dirname(output_video_path), exist_ok=True)

    clips = []
    temp_files: List[str] = []
    try:
        for scene in scenes:
            if not scene.selected_asset_url:
                raise ValueError(f"Scene missing selected asset: {scene}")
            if scene.media_type.lower() == "photo":
                img_path = download_to_temp(scene.selected_asset_url, suffix=".jpg")
                temp_files.append(img_path)
                duration = float(scene.duration or 3.0)
                clip = ImageClip(img_path).set_duration(duration)
                clip = _fit_clip_to_target(clip)
            elif scene.media_type.lower() == "video":
                vid_path = download_to_temp(scene.selected_asset_url, suffix=".mp4")
                temp_files.append(vid_path)
                target_duration = float(scene.duration or 3.0)
                base = VideoFileClip(vid_path)
                base = _fit_clip_to_target(base)
                clip = _loop_to_duration(base, target_duration)
            else:
                raise ValueError(f"Unsupported media_type: {scene.media_type}")
            clips.append(clip)

        final = concatenate_videoclips(clips, method="compose")

        if combined_audio_path:
            audio = AudioFileClip(combined_audio_path)
            final = final.set_audio(audio)

        final.write_videofile(
            output_video_path,
            codec="libx264",
            audio_codec="aac",
            fps=30,
            threads=4,
            preset="medium",
            bitrate="4000k",
        )
        final.close()
        for c in clips:
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass
        return output_video_path
    finally:
        for path in temp_files:
            try:
                os.remove(path)
            except Exception:  # noqa: BLE001
                pass
