"""Prepared-library video pipeline. No Gemini, Pollinations or Wikimedia calls."""
import json
import shutil
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import library_runner
import visual_fetcher
import check_images
import voiceover_generator
import video_renderer
import thumbnail_generator
import youtube_uploader

OUTPUT = Path("output")
STATE_FILE = OUTPUT / "run_state.json"
KEEP = {"decision_history.json", "bgm.mp3", "bgm1.mp3", "bgm2.mp3", "bgm3.mp3"}
RESUME_HOURS = 12
STEPS = [
    ("Select prepared video package", library_runner.main),
    ("Generate scene illustrations", visual_fetcher.main),
    ("Check and repair images", check_images.auto_repair),
    ("Generate voiceover", voiceover_generator.main),
    ("Render videos", video_renderer.main),
    ("Generate thumbnails", thumbnail_generator.main),
    ("Upload to YouTube", youtube_uploader.main),
    ("Record used package", library_runner.record_used),
]


def run_step(name, function):
    print(f"\n{'=' * 50}\nSTARTING: {name}", flush=True)
    start = time.time()
    try:
        function()
        print(f"COMPLETED: {name} ({round(time.time()-start, 2)} seconds)", flush=True)
    except Exception as error:
        print(f"FAILED: {name}: {error}", flush=True)
        traceback.print_exc()
        raise


def load_state():
    if not STATE_FILE.exists():
        return None
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        started = datetime.fromisoformat(state["started"])
        age = (datetime.now(timezone.utc)-started).total_seconds()/3600
        return state if age < RESUME_HOURS else None
    except (ValueError, KeyError, OSError, json.JSONDecodeError):
        return None


def clean_generated_files():
    OUTPUT.mkdir(exist_ok=True)
    for item in OUTPUT.iterdir():
        # Preserve background music (any .mp3 under output/) and the history file,
        # so tracked files under output/ are never touched by the cleanup pass.
        if item.suffix.lower() == ".mp3" or item.name in KEEP:
            continue
        shutil.rmtree(item) if item.is_dir() else item.unlink()


def run_pipeline():
    print("Starting prepared-library Romantic Story pipeline (Cloudflare FLUX illustrations).", flush=True)
    state = load_state()
    if state:
        print(f"Resuming unfinished run. Completed: {state['done']}", flush=True)
    else:
        clean_generated_files()
        state = {"started": datetime.now(timezone.utc).isoformat(), "done": []}
        STATE_FILE.parent.mkdir(exist_ok=True)
        STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    for name, function in STEPS:
        if name in state["done"]:
            print(f"Skipping completed step: {name}", flush=True)
            continue
        run_step(name, function)
        state["done"].append(name)
        STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    STATE_FILE.unlink(missing_ok=True)
    youtube_uploader.STATE_FILE.unlink(missing_ok=True)
    print("Pipeline completed successfully.", flush=True)


if __name__ == "__main__":
    run_pipeline()
