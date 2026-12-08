"""Select a pre-written video package and prepare the files consumed by the renderer.

No topic-generation, research, script-generation or scene-planning API is used here.
Each package in library/videos is written and reviewed before a scheduled run.
"""
import json
from pathlib import Path

from common import save_json

ROOT = Path(__file__).resolve().parent
LIBRARY = ROOT / "library" / "videos"
USED_FILE = ROOT / "library" / "used_videos.json"
OUTPUT = ROOT / "output"


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _validate_package(package, path):
    if not isinstance(package, dict):
        raise ValueError(f"{path.name}: package must be a JSON object")
    for key in ("id", "title", "long", "short"):
        if key not in package:
            raise ValueError(f"{path.name}: missing required key '{key}'")
    for video_type in ("long", "short"):
        item = package[video_type]
        if not isinstance(item, dict) or not item.get("narration"):
            raise ValueError(f"{path.name}: {video_type}.narration is required")
        scenes = item.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            raise ValueError(f"{path.name}: {video_type}.scenes must be a non-empty list")
        for index, scene in enumerate(scenes, 1):
            if not isinstance(scene, dict) or not scene.get("visual"):
                raise ValueError(f"{path.name}: {video_type}.scenes[{index}] needs a visual object")
            if not str(scene.get("narration", "")).strip():
                raise ValueError(f"{path.name}: {video_type}.scenes[{index}] needs its narration segment")
            if not isinstance(scene.get("visual"), dict):
                raise ValueError(f"{path.name}: {video_type}.scenes[{index}].visual must be an object")

        # Narration-consistency guard: catches packages where long.narration /
        # short.narration is not exactly the concatenation of its scene narrations.
        # Without this, TTS audio and picture sequence drift out of sync mid-video.
        full = " ".join(" ".join(s["narration"].split()) for s in scenes)
        declared = " ".join(str(item["narration"]).split())
        if full != declared:
            raise ValueError(
                f"{path.name}: {video_type}.narration doesn't match the "
                f"concatenation of its {len(scenes)} scene narrations "
                f"({len(declared)} vs {len(full)} chars)"
            )


def select_package():
    LIBRARY.mkdir(parents=True, exist_ok=True)
    used_data = read_json(USED_FILE, {"used": []})
    used = set(used_data.get("used", [])) if isinstance(used_data, dict) else set()
    candidates = sorted(LIBRARY.glob("*.json"))
    for path in candidates:
        package = read_json(path, None)
        if package is None:
            raise ValueError(f"Invalid JSON in {path}")
        _validate_package(package, path)
        if package["id"] not in used and package.get("enabled", True):
            return package, path
    raise RuntimeError(
        "No unused, enabled video packages were found in library/videos/. "
        "Add reviewed JSON packages before enabling the daily workflow."
    )


def _script_payload(package, video_type):
    item = package[video_type]
    return {
        "title": item.get("title") or package["title"],
        "narration": item["narration"],
        "description": item.get("description", f"An educational explanation of {package['title']}.") ,
        "tags": item.get("tags", ["finance", "money", "financial education"]),
        "thumb_text": item.get("thumb_text") or package.get("thumb_text") or package["title"],
        "thumb_highlight": item.get("thumb_highlight") or package.get("thumb_highlight", "MONEY"),
        "destination": package["title"],
        "package_id": package["id"],
    }


def main():
    package, path = select_package()
    print(f"Selected prepared package: {package['id']} — {package['title']}", flush=True)
    (OUTPUT / "scripts").mkdir(parents=True, exist_ok=True)
    (OUTPUT / "scene_plans").mkdir(parents=True, exist_ok=True)
    (OUTPUT / "images").mkdir(parents=True, exist_ok=True)

    plans = []
    for video_type in ("long", "short"):
        script = _script_payload(package, video_type)
        save_json(OUTPUT / "scripts" / f"{video_type}_script.json", script)
        item = package[video_type]
        scenes = []
        for index, scene in enumerate(item["scenes"], 1):
            scenes.append({
                "scene_id": index,
                "narration": scene.get("narration", "").strip(),
                "camera_movement": scene.get("camera", "zoom_in"),
                "visual": scene["visual"],
            })
        save_json(OUTPUT / "scene_plans" / f"{video_type}_scene_plan.json", {
            "package_id": package["id"], "destination": package["title"], "scenes": scenes,
            "thumbnail_visual": item.get("thumbnail_visual") or package.get("thumbnail_visual") or scenes[0]["visual"],
        })
        plans.append({
            "destination": package["title"], "country": "Global", "theme": package.get("theme", "Personal finance"),
            "topic_angle": package.get("topic_angle", package["title"]), "style": package.get("style", "problem_solution"),
            "video_type": video_type, "duration": item.get("target_seconds", 60 if video_type == "short" else 300),
            "package_id": package["id"], "status": "prepared",
        })

    save_json(OUTPUT / "video_plan.json", plans)
    save_json(OUTPUT / "selected_package.json", {"id": package["id"], "source": path.name})
    print(f"Prepared long and short scripts with {len(package['long']['scenes'])} and "
          f"{len(package['short']['scenes'])} scenes.", flush=True)


def record_used():
    selected = read_json(OUTPUT / "selected_package.json", {})
    package_id = selected.get("id")
    if not package_id:
        raise RuntimeError("No selected package ID to record.")
    data = read_json(USED_FILE, {"used": []})
    used = data.setdefault("used", [])
    if package_id not in used:
        used.append(package_id)
    save_json(USED_FILE, data)
    print(f"Recorded package as used: {package_id}", flush=True)


if __name__ == "__main__":
    main()
