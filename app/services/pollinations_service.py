from __future__ import annotations

import io
import logging
import os
from typing import Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

# Pollinations image endpoint returns the image bytes directly
IMAGE_ENDPOINT = "https://image.pollinations.ai/prompt/"
# Unofficial TTS endpoint used by community projects
TTS_ENDPOINT = "https://api.pollinations.ai/tts"


def build_image_url(prompt: str, width: int = 1280, height: int = 720, seed: Optional[int] = None) -> str:
    from urllib.parse import quote

    base = IMAGE_ENDPOINT + quote(prompt)
    params = []
    if width:
        params.append(f"width={width}")
    if height:
        params.append(f"height={height}")
    if seed is not None:
        params.append(f"seed={seed}")
    suffix = ("?" + "&".join(params)) if params else ""
    return base + suffix


def fetch_image_to_file(prompt: str, dest_path: str, width: int = 1280, height: int = 720) -> str:
    url = build_image_url(prompt, width, height)
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with open(dest_path, "wb") as f:
        f.write(r.content)
    return dest_path


def search_ai_media(query: str, media_type: str) -> List[Dict]:
    """Return a single AI-generated image result for either photo or video request.
    For video requests, returns an image placeholder result (still image)."""
    url = build_image_url(query)
    return [
        {
            "type": "photo",
            "provider": "pollinations",
            "id": None,
            "url": url,
            "thumbnail_url": url,
            "width": 1280,
            "height": 720,
            "ai_placeholder": media_type.lower() == "video",
        }
    ]


def tts_generate_to_file(text: str, dest_path: str, voice: str = "alloy") -> str:
    """Generate TTS using Pollinations community endpoint and save as MP3.
    This endpoint is unofficial and subject to change."""
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    try:
        resp = requests.post(TTS_ENDPOINT, json={"voice": voice, "input": text}, timeout=180)
        resp.raise_for_status()
        with open(dest_path, "wb") as f:
            f.write(resp.content)
        return dest_path
    except Exception as exc:  # noqa: BLE001
        logger.exception("Pollinations TTS failed: %s", exc)
        raise
