from __future__ import annotations

import logging
from typing import Dict, List, Optional
import requests

logger = logging.getLogger(__name__)

API_PHOTOS = "https://api.pexels.com/v1/search"
API_VIDEOS = "https://api.pexels.com/videos/search"


def _headers(api_key: str) -> Dict[str, str]:
    return {"Authorization": api_key}


def search_photos(api_key: str, query: str, per_page: int = 5) -> List[Dict]:
    """Search Pexels for photos and return normalized results."""
    resp = requests.get(API_PHOTOS, headers=_headers(api_key), params={"query": query, "per_page": per_page})
    resp.raise_for_status()
    data = resp.json()
    results: List[Dict] = []
    for p in data.get("photos", []):
        src = p.get("src", {})
        original = src.get("original") or src.get("large2x") or src.get("large") or src.get("medium")
        thumb = src.get("medium") or src.get("small") or src.get("tiny")
        if not original:
            continue
        results.append(
            {
                "type": "photo",
                "provider": "pexels",
                "id": p.get("id"),
                "url": original,
                "thumbnail_url": thumb or original,
                "width": p.get("width"),
                "height": p.get("height"),
            }
        )
    return results


def _choose_video_file(video_files: List[Dict]) -> Optional[Dict]:
    if not video_files:
        return None
    # Prefer width near 1280, else highest bitrate
    def score(f: Dict) -> int:
        w = f.get("width") or 0
        return -abs(1280 - w)

    return sorted(video_files, key=score)[0]


def search_videos(api_key: str, query: str, per_page: int = 5) -> List[Dict]:
    """Search Pexels for videos and return normalized results."""
    resp = requests.get(API_VIDEOS, headers=_headers(api_key), params={"query": query, "per_page": per_page})
    resp.raise_for_status()
    data = resp.json()
    results: List[Dict] = []
    for v in data.get("videos", []):
        chosen = _choose_video_file(v.get("video_files", []))
        pic = v.get("image")
        if not chosen:
            continue
        results.append(
            {
                "type": "video",
                "provider": "pexels",
                "id": v.get("id"),
                "url": chosen.get("link"),
                "thumbnail_url": pic,
                "width": chosen.get("width"),
                "height": chosen.get("height"),
                "duration": v.get("duration"),
            }
        )
    return results


def search(api_key: str, query: str, media_type: str, per_page: int = 5) -> List[Dict]:
    media_type = media_type.lower().strip()
    if media_type == "photo":
        return search_photos(api_key, query, per_page)
    if media_type == "video":
        return search_videos(api_key, query, per_page)
    raise ValueError(f"Unsupported media_type: {media_type}")
