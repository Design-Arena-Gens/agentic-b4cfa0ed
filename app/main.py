from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk  # type: ignore

from app.services import pexels_service
from app.services.pollinations_service import (
    fetch_image_to_file,
    search_ai_media,
    tts_generate_to_file as pollinations_tts,
)
from app.services.tts_edge import synthesize_to_file as edge_tts
from app.services.tts_kokoro import synthesize_to_file as kokoro_tts
from app.services.whisperx_service import transcribe_to_srt, is_whisperx_available
from app.video.assembler import SceneSpec, assemble_video, concatenate_audios
from app.video.subtitles import burn_subtitles

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("AgenticVideoCreator")

CONFIG_DIR = os.path.join(Path.home(), ".agentic_video_creator")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
THUMB_CACHE_DIR = os.path.join(CONFIG_DIR, "thumbs")
OUTPUT_DIR = os.path.join(CONFIG_DIR, "output")

os.makedirs(CONFIG_DIR, exist_ok=True)
os.makedirs(THUMB_CACHE_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)


class AppState:
    def __init__(self) -> None:
        self.pexels_api_key: str = ""
        self.scenes: List[Dict[str, Any]] = []
        # scene_index -> selected asset URL
        self.selected_assets: Dict[int, str] = {}
        # thumbnails cache: scene_index -> PhotoImage
        self.thumbnails: Dict[int, ImageTk.PhotoImage] = {}
        # per-scene audio paths
        self.scene_audio_paths: Dict[int, str] = {}
        self.combined_audio_path: Optional[str] = None
        self.scene_durations: Dict[int, float] = {}
        self.tts_provider: str = "edge_tts"

    def load_config(self) -> None:
        if os.path.exists(CONFIG_PATH):
            try:
                cfg = json.load(open(CONFIG_PATH, "r"))
                self.pexels_api_key = cfg.get("pexels_api_key", "")
            except Exception:
                pass

    def save_config(self) -> None:
        with open(CONFIG_PATH, "w") as f:
            json.dump({"pexels_api_key": self.pexels_api_key}, f, indent=2)


class AgenticVideoCreatorApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Agentic Video Creator")
        self.geometry("1100x720")
        self.state = AppState()
        self.state.load_config()

        style = ttk.Style(self)
        try:
            self.call("tk", "scaling", 1.2)
        except Exception:
            pass
        style.theme_use("clam")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        self.tab_settings = ttk.Frame(self.notebook)
        self.tab_scenes = ttk.Frame(self.notebook)
        self.tab_preview = ttk.Frame(self.notebook)
        self.tab_audio = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_settings, text="API Settings")
        self.notebook.add(self.tab_scenes, text="Scenes")
        self.notebook.add(self.tab_preview, text="Preview")
        self.notebook.add(self.tab_audio, text="Audio & Render")

        self._build_tab_settings()
        self._build_tab_scenes()
        self._build_tab_preview()
        self._build_tab_audio()

        self.log_text = tk.Text(self, height=6, bg="#0f172a", fg="#e2e8f0")
        self.log_text.pack(fill=tk.X, padx=8, pady=(0, 8))

    # ----------------- Utils -----------------
    def log(self, msg: str) -> None:
        self.log_text.insert(tk.END, msg + "\n")
        self.log_text.see(tk.END)
        logger.info(msg)

    def run_in_thread(self, target, *args, **kwargs):
        t = threading.Thread(target=target, args=args, kwargs=kwargs, daemon=True)
        t.start()

    # ----------------- Tab 1: Settings -----------------
    def _build_tab_settings(self) -> None:
        frame = self.tab_settings
        pad = {"padx": 12, "pady": 12}

        ttk.Label(frame, text="Pexels API Key:").grid(row=0, column=0, sticky="w", **pad)
        self.entry_pexels = ttk.Entry(frame, width=50)
        self.entry_pexels.grid(row=0, column=1, sticky="w", **pad)
        self.entry_pexels.insert(0, self.state.pexels_api_key or "")

        def on_save():
            self.state.pexels_api_key = self.entry_pexels.get().strip()
            self.state.save_config()
            self.log("Saved Pexels API key.")

        ttk.Button(frame, text="Save", command=on_save).grid(row=0, column=2, **pad)

        ttk.Label(
            frame,
            text="The key is stored locally at ~/.agentic_video_creator/config.json",
            foreground="#64748b",
        ).grid(row=1, column=0, columnspan=3, sticky="w", **pad)

    # ----------------- Tab 2: Scenes -----------------
    def _build_tab_scenes(self) -> None:
        frame = self.tab_scenes
        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(1, weight=1)

        ttk.Label(frame, text="Scenes JSON:").grid(row=0, column=0, sticky="w", padx=10, pady=(10, 0))
        self.scenes_text = tk.Text(frame, wrap=tk.WORD, height=12)
        self.scenes_text.grid(row=1, column=0, sticky="nsew", padx=10, pady=10)

        example = [
            {
                "narration": "A calm view of mountains at sunrise.",
                "media_source": "pexels",
                "query": "mountain sunrise",
                "media_type": "photo",
            },
            {
                "narration": "A city timelapse at night.",
                "media_source": "pexels",
                "query": "city night timelapse",
                "media_type": "video",
            },
            {
                "narration": "An abstract AI-generated art of waves.",
                "media_source": "ai",
                "query": "abstract colorful waves, vibrant, cinematic",
                "media_type": "photo",
            },
        ]
        self.scenes_text.insert("1.0", json.dumps(example, indent=2))

        right = ttk.Frame(frame)
        right.grid(row=1, column=1, sticky="nsew", padx=10, pady=10)
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)

        ttk.Label(right, text="Parsed Scenes:").grid(row=0, column=0, sticky="w")

        self.tree = ttk.Treeview(right, columns=("source", "type", "query"), show="headings", height=10)
        self.tree.heading("source", text="Source")
        self.tree.heading("type", text="Type")
        self.tree.heading("query", text="Query")
        self.tree.grid(row=1, column=0, sticky="nsew")

        btns = ttk.Frame(right)
        btns.grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Button(btns, text="Load Scenes", command=self.on_load_scenes).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btns, text="Search All", command=lambda: self.run_in_thread(self.search_all_scenes)).pack(side=tk.LEFT)

    def on_load_scenes(self) -> None:
        try:
            scenes = json.loads(self.scenes_text.get("1.0", tk.END))
            assert isinstance(scenes, list)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Invalid JSON", f"Failed to parse scenes: {exc}")
            return

        self.state.scenes = []
        self.state.selected_assets.clear()
        self.state.scene_audio_paths.clear()
        self.state.scene_durations.clear()
        self.tree.delete(*self.tree.get_children())

        for s in scenes:
            # Normalize keys
            scene = {
                "narration": s.get("narration", ""),
                "media_source": s.get("media_source", "pexels"),
                "query": s.get("query", ""),
                "media_type": s.get("media_type", "photo"),
            }
            self.state.scenes.append(scene)

        for idx, scene in enumerate(self.state.scenes):
            self.tree.insert("", tk.END, iid=str(idx), values=(scene["media_source"], scene["media_type"], scene["query"]))
        self.log(f"Loaded {len(self.state.scenes)} scenes.")

    def search_all_scenes(self) -> None:
        if not self.state.scenes:
            self.log("No scenes loaded.")
            return
        for idx, scene in enumerate(self.state.scenes):
            try:
                asset_url = self._search_single_scene(scene)
                if asset_url:
                    self.state.selected_assets[idx] = asset_url
                    self._load_thumbnail_async(idx, asset_url)
                    self.log(f"Scene {idx+1}: selected asset")
                else:
                    self.log(f"Scene {idx+1}: no results")
            except Exception as exc:  # noqa: BLE001
                self.log(f"Scene {idx+1}: search failed - {exc}")

        self._refresh_preview()

    def _search_single_scene(self, scene: Dict[str, Any]) -> Optional[str]:
        src = (scene.get("media_source") or "").lower()
        media_type = (scene.get("media_type") or "").lower()
        query = scene.get("query") or ""
        if src == "pexels":
            api_key = self.state.pexels_api_key.strip()
            if not api_key:
                raise RuntimeError("Pexels API key not set in Settings tab")
            results = pexels_service.search(api_key, query=query, media_type=media_type, per_page=5)
            return results[0]["url"] if results else None
        elif src == "ai":
            results = search_ai_media(query, media_type=media_type)
            return results[0]["url"] if results else None
        else:
            raise ValueError(f"Unknown media_source: {src}")

    # ----------------- Tab 3: Preview -----------------
    def _build_tab_preview(self) -> None:
        frame = self.tab_preview
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        self.preview_container = ttk.Frame(frame)
        self.preview_container.grid(row=1, column=0, sticky="nsew", padx=10, pady=10)
        self.preview_container.columnconfigure(0, weight=1)

        ctrl = ttk.Frame(frame)
        ctrl.grid(row=0, column=0, sticky="w", padx=10, pady=(10, 0))
        ttk.Button(ctrl, text="Refresh", command=self._refresh_preview).pack(side=tk.LEFT)

    def _refresh_preview(self) -> None:
        for child in self.preview_container.winfo_children():
            child.destroy()
        if not self.state.scenes:
            ttk.Label(self.preview_container, text="No scenes loaded.").grid(row=0, column=0, sticky="w")
            return
        for idx, scene in enumerate(self.state.scenes):
            row = ttk.Frame(self.preview_container)
            row.grid(row=idx, column=0, sticky="nsew", pady=6)
            row.columnconfigure(2, weight=1)

            # Thumbnail placeholder
            thumb_label = ttk.Label(row)
            thumb_label.grid(row=0, column=0, padx=8)
            if idx in self.state.thumbnails:
                thumb_label.configure(image=self.state.thumbnails[idx])
                thumb_label.image = self.state.thumbnails[idx]
            else:
                ttk.Label(row, text="(no preview)").grid(row=0, column=0, padx=8)

            info = ttk.Frame(row)
            info.grid(row=0, column=1, sticky="w")
            ttk.Label(info, text=f"Scene {idx+1}").grid(row=0, column=0, sticky="w")
            ttk.Label(info, text=f"source: {scene.get('media_source')} | type: {scene.get('media_type')}").grid(row=1, column=0, sticky="w")
            ttk.Label(info, text=f"query: {scene.get('query')}").grid(row=2, column=0, sticky="w")
            ttk.Label(info, text=f"narration: {scene.get('narration')[:60]}...").grid(row=3, column=0, sticky="w")

            actions = ttk.Frame(row)
            actions.grid(row=0, column=2, sticky="e", padx=8)
            ttk.Button(actions, text="Retry", command=lambda i=idx: self.run_in_thread(self.retry_scene, i)).pack(side=tk.LEFT, padx=4)
            ttk.Button(actions, text="Edit", command=lambda i=idx: self.edit_scene_dialog(i)).pack(side=tk.LEFT, padx=4)

    def _load_thumbnail_async(self, idx: int, url: str) -> None:
        def worker():
            try:
                # Save a small thumbnail to cache and load it
                fd, tmp = tempfile.mkstemp(suffix=".jpg")
                os.close(fd)
                fetch_image_to_file(url, tmp, width=400, height=225) if url.startswith("http") and "pollinations" in url else None
                # For non-pollinations (pexels), just use the URL content directly
                if not (url.startswith("http") and "pollinations" in url):
                    import requests

                    r = requests.get(url, timeout=60)
                    r.raise_for_status()
                    with open(tmp, "wb") as f:
                        f.write(r.content)
                im = Image.open(tmp)
                im.thumbnail((320, 180))
                photo = ImageTk.PhotoImage(im)
                os.remove(tmp)
                self.after(0, lambda: self._set_thumbnail(idx, photo))
            except Exception as exc:  # noqa: BLE001
                self.log(f"Thumbnail load failed for scene {idx+1}: {exc}")
        self.run_in_thread(worker)

    def _set_thumbnail(self, idx: int, photo: ImageTk.PhotoImage) -> None:
        self.state.thumbnails[idx] = photo
        self._refresh_preview()

    def retry_scene(self, idx: int) -> None:
        if idx < 0 or idx >= len(self.state.scenes):
            return
        scene = self.state.scenes[idx]
        try:
            asset_url = self._search_single_scene(scene)
            if asset_url:
                self.state.selected_assets[idx] = asset_url
                self._load_thumbnail_async(idx, asset_url)
                self.log(f"Scene {idx+1}: updated asset")
            else:
                self.log(f"Scene {idx+1}: no results on retry")
        except Exception as exc:  # noqa: BLE001
            self.log(f"Scene {idx+1}: retry failed - {exc}")

    def edit_scene_dialog(self, idx: int) -> None:
        scene = self.state.scenes[idx]
        d = tk.Toplevel(self)
        d.title(f"Edit Scene {idx+1}")
        d.geometry("480x280")
        pad = {"padx": 10, "pady": 6}
        ttk.Label(d, text="Media Source (pexels/ai)").grid(row=0, column=0, sticky="w", **pad)
        e_source = ttk.Entry(d, width=40)
        e_source.grid(row=0, column=1, **pad)
        e_source.insert(0, scene.get("media_source", ""))

        ttk.Label(d, text="Media Type (photo/video)").grid(row=1, column=0, sticky="w", **pad)
        e_type = ttk.Entry(d, width=40)
        e_type.grid(row=1, column=1, **pad)
        e_type.insert(0, scene.get("media_type", ""))

        ttk.Label(d, text="Query / Prompt").grid(row=2, column=0, sticky="w", **pad)
        e_query = ttk.Entry(d, width=40)
        e_query.grid(row=2, column=1, **pad)
        e_query.insert(0, scene.get("query", ""))

        ttk.Label(d, text="Narration").grid(row=3, column=0, sticky="w", **pad)
        e_narr = ttk.Entry(d, width=40)
        e_narr.grid(row=3, column=1, **pad)
        e_narr.insert(0, scene.get("narration", ""))

        def on_ok():
            scene["media_source"] = e_source.get().strip() or scene.get("media_source")
            scene["media_type"] = e_type.get().strip() or scene.get("media_type")
            scene["query"] = e_query.get().strip() or scene.get("query")
            scene["narration"] = e_narr.get().strip() or scene.get("narration")
            self.retry_scene(idx)
            d.destroy()

        ttk.Button(d, text="Save & Retry", command=on_ok).grid(row=4, column=1, sticky="e", padx=10, pady=10)

    # ----------------- Tab 4: Audio & Render -----------------
    def _build_tab_audio(self) -> None:
        frame = self.tab_audio
        frame.columnconfigure(0, weight=1)
        pad = {"padx": 10, "pady": 6}

        top = ttk.Frame(frame)
        top.grid(row=0, column=0, sticky="ew", **pad)

        ttk.Label(top, text="TTS Provider:").pack(side=tk.LEFT)
        self.tts_var = tk.StringVar(value=self.state.tts_provider)
        provider_menu = ttk.OptionMenu(top, self.tts_var, self.state.tts_provider, "edge_tts", "pollinations", "kokoro")
        provider_menu.pack(side=tk.LEFT, padx=(8, 16))

        self.subs_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Generate subtitles with WhisperX and burn in", variable=self.subs_var).pack(side=tk.LEFT)

        btns = ttk.Frame(frame)
        btns.grid(row=1, column=0, sticky="w", **pad)
        ttk.Button(btns, text="Generate All Audio", command=lambda: self.run_in_thread(self.generate_all_audio)).pack(side=tk.LEFT)
        ttk.Button(btns, text="Render Video", command=lambda: self.run_in_thread(self.render_video)).pack(side=tk.LEFT, padx=(8, 0))

        # Scene durations + narration editor
        self.audio_list = ttk.Frame(frame)
        self.audio_list.grid(row=2, column=0, sticky="nsew", **pad)
        self._refresh_audio_list()

    def _refresh_audio_list(self) -> None:
        for w in self.audio_list.winfo_children():
            w.destroy()
        if not self.state.scenes:
            ttk.Label(self.audio_list, text="No scenes loaded.").grid(row=0, column=0, sticky="w")
            return
        ttk.Label(self.audio_list, text="Durations & Narrations").grid(row=0, column=0, sticky="w")
        for idx, s in enumerate(self.state.scenes, start=1):
            row = ttk.Frame(self.audio_list)
            row.grid(row=idx, column=0, sticky="ew", pady=4)
            ttk.Label(row, text=f"Scene {idx}").pack(side=tk.LEFT)
            ttk.Label(row, text="Duration (s):").pack(side=tk.LEFT, padx=(12, 4))
            dur_var = tk.StringVar(value=str(self.state.scene_durations.get(idx - 1, s.get("duration", "")) or ""))
            e = ttk.Entry(row, width=6, textvariable=dur_var)
            e.pack(side=tk.LEFT)

            def save_duration(i=idx - 1, var=dur_var):
                try:
                    self.state.scene_durations[i] = float(var.get())
                except Exception:
                    pass

            e.bind("<FocusOut>", lambda _e=None, fn=save_duration: fn())

            narr_var = tk.StringVar(value=s.get("narration", ""))
            en = ttk.Entry(row, width=80, textvariable=narr_var)
            en.pack(side=tk.LEFT, padx=(12, 4))

            def save_narr(i=idx - 1, var=narr_var):
                self.state.scenes[i]["narration"] = var.get()

            en.bind("<FocusOut>", lambda _e=None, fn=save_narr: fn())

    def generate_all_audio(self) -> None:
        if not self.state.scenes:
            self.log("No scenes loaded.")
            return
        provider = self.tts_var.get()
        self.state.tts_provider = provider
        tmp_audio_paths: List[str] = []
        for idx, s in enumerate(self.state.scenes):
            text = s.get("narration", "").strip()
            if not text:
                self.log(f"Scene {idx+1}: narration is empty; skipping.")
                continue
            fd, out_path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
            try:
                if provider == "edge_tts":
                    edge_tts(text, out_path)
                elif provider == "pollinations":
                    pollinations_tts(text, out_path)
                elif provider == "kokoro":
                    kokoro_tts(text, out_path)
                else:
                    raise ValueError("Unknown TTS provider")
                self.state.scene_audio_paths[idx] = out_path
                tmp_audio_paths.append(out_path)
                self.log(f"Scene {idx+1}: audio generated")
            except Exception as exc:  # noqa: BLE001
                self.log(f"Scene {idx+1}: TTS failed - {exc}")

        if not tmp_audio_paths:
            self.log("No audio generated.")
            return

        # Concatenate into a single track and record per-segment durations
        fd, combined = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        combined, durations = concatenate_audios(tmp_audio_paths, combined)
        self.state.combined_audio_path = combined
        for i, d in enumerate(durations):
            if d and d > 0:
                self.state.scene_durations[i] = float(d)
        self._refresh_audio_list()
        self.log("Combined audio created.")

    def render_video(self) -> None:
        if not self.state.scenes:
            self.log("No scenes loaded.")
            return
        if any(i not in self.state.selected_assets for i in range(len(self.state.scenes))):
            self.log("Some scenes have no selected media. Run Search All and retry scenes as needed.")
            return

        output_path = filedialog.asksaveasfilename(
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4")],
            initialdir=OUTPUT_DIR,
            initialfile="render.mp4",
            title="Save output video",
        )
        if not output_path:
            return

        scenes: List[SceneSpec] = []
        for idx, s in enumerate(self.state.scenes):
            dur = self.state.scene_durations.get(idx)
            if not dur:
                try:
                    dur = float(s.get("duration") or 3.0)
                except Exception:
                    dur = 3.0
            scenes.append(
                SceneSpec(
                    narration=s.get("narration", ""),
                    media_source=s.get("media_source", ""),
                    query=s.get("query", ""),
                    media_type=s.get("media_type", "photo"),
                    selected_asset_url=self.state.selected_assets.get(idx),
                    duration=dur,
                )
            )

        try:
            vid_no_subs = output_path
            subs_checked = bool(self.subs_var.get())
            combined_audio = self.state.combined_audio_path

            assemble_video(
                scenes=scenes,
                output_video_path=vid_no_subs,
                combined_audio_path=combined_audio,
            )
            self.log(f"Video rendered: {vid_no_subs}")

            if subs_checked:
                if not combined_audio:
                    self.log("Subtitles requested but no combined audio. Generate audio first.")
                    return
                if not is_whisperx_available():
                    self.log("WhisperX not found; cannot generate subtitles.")
                    return
                srt_path = os.path.splitext(vid_no_subs)[0] + ".srt"
                if transcribe_to_srt(combined_audio, srt_path, language=None):
                    out_with_subs = os.path.splitext(vid_no_subs)[0] + "_subs.mp4"
                    if burn_subtitles(vid_no_subs, srt_path, out_with_subs):
                        self.log(f"Subtitles burned: {out_with_subs}")
                    else:
                        self.log("Failed to burn subtitles.")
                else:
                    self.log("WhisperX transcription failed.")

        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Render failed", str(exc))
            self.log(f"Render failed: {exc}")


if __name__ == "__main__":
    app = AgenticVideoCreatorApp()
    app.mainloop()
