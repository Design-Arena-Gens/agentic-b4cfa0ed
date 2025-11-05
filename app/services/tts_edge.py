from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

import edge_tts

logger = logging.getLogger(__name__)


async def _synthesize_async(text: str, voice: str, output_path: str) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice)
    await communicate.save(output_path)


def synthesize_to_file(text: str, output_path: str, voice: str = "en-US-AriaNeural") -> str:
    """Generate speech with Microsoft Edge TTS and save to a file."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    try:
        asyncio.run(_synthesize_async(text=text, voice=voice, output_path=output_path))
    except RuntimeError:
        # If we're already in an event loop (rare in Tkinter), use a new loop
        loop = asyncio.new_event_loop()
        loop.run_until_complete(_synthesize_async(text=text, voice=voice, output_path=output_path))
        loop.close()
    return output_path
