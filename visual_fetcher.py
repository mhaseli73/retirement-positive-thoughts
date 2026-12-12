"""Generate scene illustrations via Cloudflare Workers AI (FLUX.1 Schnell).

Reads output/scene_plans/*.json (created by library_runner), calls Cloudflare's
FLUX.1 Schnell endpoint for each scene, and saves JPEGs at the exact sizes the
video renderer expects. Images already on disk are skipped (cached) unless
FORCE_REGENERATE=1 is set, so retries don't waste Neurons.
"""
import base64
import os
import time
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

from common import load_json, save_json

CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.getenv("CF_API_TOKEN", "").strip()
MODEL = "@cf/black-forest-labs/flux-1-schnell"
ENDPOINT = (
    "https://api.cloudflare.com/client/v4/accounts/"
    f"{CF_ACCOUNT_ID}/ai/run/{MODEL}"
)
FORCE = os.getenv("FORCE_REGENERATE", "0") == "1"

# Retirement Channel Style: Serious, realistic, dignified.
# UPDATED: Forces medium/wide shots to show the environment instead of tight close-ups.
STYLE_PREFIX = (
    "Cinematic documentary photography, ultra-realistic, "
    "medium shot, wide environmental shot, showing the background and surroundings, "
    "natural dramatic lighting, 35mm lens, "
    "dignified, emotional, raw and authentic, "
)
STYLE_SUFFIX = (
    ", clear emotional focal point, "
    "absolutely no text, no letters, no numbers, no words, "
    "no signature, no watermark, no logo"
)


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def build_prompt(visual: dict, for_thumbnail: bool = False) -> str:
    """Convert a scene's visual dict into a natural-language image prompt."""
    character = str(visual.get("character", "senior_person")).lower()
    action = str(visual.get("action", "")).strip()
    expression = str(visual.get("expression", "neutral")).strip()
    background = str(visual.get("background", "plain")).strip()
    objects = _as_list(visual.get("objects"))

    parts = [STYLE_PREFIX]

    if for_thumbnail:
        parts.append(
            "Wide cinematic composition. Main subject positioned on the RIGHT third "
            "of the frame, filling roughly 45% of the frame height. "
            "The LEFT two-thirds is mostly open, uncluttered background. "
            "Strong, emotional, serious expression. Dramatic cinematic lighting. "
        )

    if character in ("none", "object_only", "no_character"):
        if action:
            parts.append(f"Still-life composition: {action}. ")
        if objects:
            parts.append(f"Showing {', '.join(objects)}. ")
    else:
        subject = action or "standing"
        
        # UPDATED: Handle specific genders based on the JSON
        if character == "senior_man":
            parts.append(f"A photorealistic elderly man {subject}. ")
        elif character == "senior_woman":
            parts.append(f"A photorealistic elderly woman {subject}. ")
        else:
            parts.append(f"A photorealistic elderly person {subject}. ")
            
        parts.append(f"The person has a {expression} expression. ")
        if objects:
            parts.append(f"Including {', '.join(objects)}. ")

    parts.append(f"Setting: {background}. ")
    parts.append(STYLE_SUFFIX)
    return "".join(parts)


def generate_image(prompt: str) -> bytes:
    """POST to Cloudflare and return raw image bytes.

    Handles 429 Rate Limiting and specific Error 4006 (Daily Quota Exhausted).
    """
    payload = {"prompt": prompt, "steps": 4}
    headers = {"Authorization": f"Bearer {CF_API_TOKEN}"}

    max_attempts = 5
    for attempt in range(1, max_attempts + 1):
        try:
            r = requests.post(ENDPOINT, headers=headers, json=payload, timeout=90)

            if r.status_code == 200:
                data = r.json()
                if not data.get("success"):
                    raise RuntimeError(f"API error: {data.get('errors')}")
                result = data.get("result") or {}
                b64 = result.get("image") if isinstance(result, dict) else None
                if not b64:
                    raise RuntimeError(f"No image in response: {str(data)[:300]}")
                
                time.sleep(2)  # Prevents rapid-fire Cloudflare blocks
                return base64.b64decode(b64)

            if r.status_code == 429:
                # Check if this is the "Daily Quota Exhausted" error (Code 4006)
                try:
                    error_code = r.json().get("errors", [{}])[0].get("code")
                    if error_code == 4006:
                        raise RuntimeError(
                            "Cloudflare Daily Quota Exhausted (Error 4006). "
                            "Wait for the quota to reset at 00:00 UTC (03:30 Iran time)."
                        )
                except (ValueError, IndexError, KeyError):
                    pass  # Not the specific 4006 error, treat as normal rate limit

                # Standard rate limit backoff
                wait = 30 * attempt  # Wait 30s, 60s, 90s, 120s, 150s
                print(f"  Rate limited (429). Waiting {wait}s before retry {attempt}/{max_attempts}...")
                time.sleep(wait)
                continue

            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")

        except (requests.RequestException, RuntimeError) as error:
            print(f"  Attempt {attempt}/{max_attempts} failed: {error}")
            if attempt == max_attempts:
                # CRITICAL: This prevents the script from returning None and crashing PIL
                raise RuntimeError(f"Failed to generate image after {max_attempts} attempts.")
            time.sleep(10 * attempt)


def save_jpeg(raw: bytes, path: Path, target_size: tuple[int, int]) -> None:
    """Decode, crop to the target aspect ratio, resize with LANCZOS, save as JPEG."""
    img = Image.open(BytesIO(raw)).convert("RGB")
    target_w, target_h = target_size
    target_ratio = target_w / target_h
    src_w, src_h = img.size
    src_ratio = src_w / src_h

    if abs(src_ratio - target_ratio) > 0.01:
        # Center-crop to the target aspect ratio before resizing.
        if src_ratio > target_ratio:
            new_w = int(src_h * target_ratio)
            left = (src_w - new_w) // 2
            img = img.crop((left, 0, left + new_w, src_h))
        else:
            new_h = int(src_w / target_ratio)
            top = (src_h - new_h) // 2
            img = img.crop((0, top, src_w, top + new_h))

    if img.size != target_size:
        img = img.resize(target_size, Image.LANCZOS)

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=92, optimize=True)


def _already_ok(path: Path) -> bool:
    return (not FORCE) and path.exists() and path.stat().st_size > 1000


def main():
    if not CF_ACCOUNT_ID or not CF_API_TOKEN:
        raise RuntimeError(
            "CF_ACCOUNT_ID and CF_API_TOKEN must be set. "
            "Locally: export both. In GitHub Actions: add them as repository secrets."
        )

    output = Path("output")
    plans_dir = output / "scene_plans"
    images_dir = output / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    plan_files = sorted(plans_dir.glob("*_scene_plan.json"))
    if not plan_files:
        raise FileNotFoundError("No prepared scene plans found in output/scene_plans/")

    assets = []
    generated = 0
    cached = 0

    for plan_file in plan_files:
        video_type = plan_file.name.replace("_scene_plan.json", "")
        data = load_json(plan_file)
        is_short = video_type == "short"
        final_size = (1080, 1920) if is_short else (1920, 1080)

        scenes = data.get("scenes", [])
        for scene in scenes:
            path = images_dir / f"{video_type}_scene_{scene['scene_id']}.jpg"
            assets.append(str(path))

            if _already_ok(path):
                print(f"  [cached] {path.name}")
                cached += 1
                continue

            prompt = build_prompt(scene.get("visual", {}))
            print(f"  [{video_type} scene {scene['scene_id']}] generating...")
            raw = generate_image(prompt)
            save_jpeg(raw, path, final_size)
            print(f"    -> {path.name}")
            generated += 1

        # Thumbnail art — same fixed-size approach.
        thumb_path = images_dir / f"{video_type}_thumb_art.jpg"
        assets.append(str(thumb_path))
        if _already_ok(thumb_path):
            print(f"  [cached] {thumb_path.name}")
            cached += 1
        else:
            prompt = build_prompt(data.get("thumbnail_visual", {}), for_thumbnail=True)
            print(f"  [{video_type} thumbnail] generating...")
            raw = generate_image(prompt)
            save_jpeg(raw, thumb_path, final_size)
            print(f"    -> {thumb_path.name}")
            generated += 1

    save_json(output / "video_assets.json", assets)
    print(f"\nDone. {generated} generated, {cached} cached, {len(assets)} total images.")


if __name__ == "__main__":
    main()
