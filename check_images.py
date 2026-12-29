#!/usr/bin/env python3
"""Automatic image quality gate for the Romantic Story pipeline — one file, no manual work.

Runs as a pipeline step between visual_fetcher and voiceover_generator via
check_images.auto_repair(). Also runnable manually for a report-only check.

Layer 1 — LOCAL, always runs, ZERO Cloudflare cost:
    file too small · blank/uniform · all-black · all-white
    wrong dimensions · corrupt · near-duplicate (dHash)

Layer 2 — VISION, opt-in via VISION_CHECK=1, BUDGETED:
    anatomy (extra hands, missing heads, distorted faces)
    facing direction (cinema seat back to screen, couples facing each other, etc.)
    narration/image mismatch
    content safety (nudity / explicit / suggestive — not advertiser-friendly)

Auto-repair loop (bounded, safe):
    check → delete bad → visual_fetcher.main() regenerates missing → re-check
    each file can be repaired at most MAX_REPAIRS times (default 1)
    vision calls capped at MAX_VISION_CALLS per run (default 10)
    cache by file hash → unchanged files are never re-checked

Environment variables (all optional):
    VISION_CHECK=1        enable the Cloudflare vision layer (default: 0)
    MAX_VISION_CALLS=10   hard cap of vision requests per run
    MAX_REPAIRS=1         max times a single file may be deleted+regenerated
    IMG_MIN_KB=40         minimum acceptable JPEG size in KB
"""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import requests
from PIL import Image

OUTPUT = Path("output")
IMAGES = OUTPUT / "images"
PLANS = OUTPUT / "scene_plans"
SCRIPTS = OUTPUT / "scripts"
CACHE_FILE = OUTPUT / "image_check_cache.json"
REPORT_TXT = OUTPUT / "image_check_report.txt"
REPORT_JSON = OUTPUT / "image_check_report.json"

# ---- Local thresholds -------------------------------------------------------
MIN_FILE_KB = int(os.getenv("IMG_MIN_KB", "40"))
FLAT_STDDEV = float(os.getenv("IMG_FLAT_STDDEV", "8"))
DARK_MEAN = float(os.getenv("IMG_DARK_MEAN", "15"))
BRIGHT_MEAN = float(os.getenv("IMG_BRIGHT_MEAN", "245"))
DUP_DISTANCE = int(os.getenv("IMG_DUP_DISTANCE", "8"))

EXPECTED_LONG = (1920, 1080)
EXPECTED_SHORT = (1080, 1920)

# ---- Cloudflare vision (opt-in) ---------------------------------------------
CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.getenv("CF_API_TOKEN", "").strip()
VISION_MODEL = os.getenv("VISION_MODEL", "@cf/meta/llama-3.2-11b-vision-instruct")
ENDPOINT = (
    "https://api.cloudflare.com/client/v4/accounts/"
    f"{CF_ACCOUNT_ID}/ai/run/{VISION_MODEL}"
)
VISION_CHECK = os.getenv("VISION_CHECK", "0") == "1"
MAX_VISION_CALLS = int(os.getenv("MAX_VISION_CALLS", "10"))
MAX_REPAIRS = int(os.getenv("MAX_REPAIRS", "1"))
MAX_VISION_SIDE = 768
VISION_SLEEP = 2


# ============================================================================
# LAYER 1 — LOCAL CHECKS (zero cost)
# ============================================================================

def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _dhash(img: Image.Image, hash_size: int = 8) -> str:
    small = img.convert("L").resize((hash_size + 1, hash_size), Image.LANCZOS)
    arr = np.asarray(small, dtype=np.int16)
    diff = arr[:, 1:] > arr[:, :-1]
    return "".join("1" if b else "0" for b in diff.flatten())


def _hamming(a: str, b: str) -> int:
    return sum(1 for x, y in zip(a, b) if x != y)


def _expected_size(filename: str):
    if filename.startswith("long"):
        return EXPECTED_LONG
    if filename.startswith("short"):
        return EXPECTED_SHORT
    return None


def check_local(path: Path):
    reasons = []
    size_kb = path.stat().st_size / 1024
    if size_kb < MIN_FILE_KB:
        reasons.append(f"file too small ({size_kb:.0f} KB < {MIN_FILE_KB})")

    try:
        img = Image.open(path)
        img.load()
        img = img.convert("RGB")
    except Exception as exc:
        reasons.append(f"cannot open image: {exc}")
        return reasons, None

    expected = _expected_size(path.name)
    if expected and img.size != expected:
        reasons.append(f"wrong dimensions {img.size} (expected {expected})")

    gray = np.asarray(img.convert("L"), dtype=np.float32)
    mean, std = float(gray.mean()), float(gray.std())
    if std < FLAT_STDDEV:
        reasons.append(f"nearly uniform / blank (std {std:.1f} < {FLAT_STDDEV})")
    elif mean < DARK_MEAN:
        reasons.append(f"all black (mean {mean:.1f} < {DARK_MEAN})")
    elif mean > BRIGHT_MEAN:
        reasons.append(f"all white (mean {mean:.1f} > {BRIGHT_MEAN})")

    return reasons, _dhash(img)


def find_local_bad(images):
    hashes, flagged = {}, {}
    for path in images:
        reasons, h = check_local(path)
        if h:
            hashes[path.name] = h
        if reasons:
            flagged[path.name] = list(reasons)

    names = list(hashes.keys())
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            dist = _hamming(hashes[a], hashes[b])
            if dist < DUP_DISTANCE:
                flagged.setdefault(a, []).append(
                    f"near-duplicate of {b} (hamming {dist})")
                flagged.setdefault(b, []).append(
                    f"near-duplicate of {a} (hamming {dist})")
    return flagged


# ============================================================================
# TEXT PRE-FLIGHT (zero-cost — scans scene actions for likely failures)
# ============================================================================

_TEXT_NEGATIVE = re.compile(
    r"\b(no people|no people appear|no other people|no person|no text|no letters?"
    r"|no words?|no logo|no watermark|no signature)\b", re.I)
_TEXT_COUNT = re.compile(
    r"\b(two|three|four|five|six|seven)\s+(people|persons|men|women|children|players)\b", re.I)

_FACING_HINTS = {
    "cinema": ("screen", "facing"),
    "movie theater": ("screen", "facing"),
    "theater": ("stage", "facing"),
    "audience": ("stage", "speaker", "performer", "facing"),
    "stage": ("audience", "facing"),
    "driving": ("road", "wheel", "windshield", "facing"),
    "cooking": ("stove", "burner", "pan", "pot", "facing"),
    "elevator": ("door", "facing"),
    "restaurant": ("table", "facing", "across", "each other"),
    "cafe": ("table", "facing", "across", "each other"),
    "café": ("table", "facing", "across", "each other"),
    "coffee shop": ("table", "facing", "across", "each other"),
    "classroom": ("board", "teacher", "facing"),
    "church": ("altar", "pulpit", "facing"),
    "wedding": ("altar", "each other", "audience", "facing"),
}


def check_action_text(action: str, era: str = ""):
    warns = []
    low = (action or "").lower()
    if _TEXT_NEGATIVE.search(action or ""):
        warns.append("negative phrasing like 'no people/no text' "
                     "(FLUX will often draw what you named)")
    if _TEXT_COUNT.search(action or ""):
        warns.append("mentions an exact number of people "
                     "(FLUX cannot count reliably)")
    for scene, hints in _FACING_HINTS.items():
        # Word-boundary match so "cinematic" does not trigger "cinema".
        if re.search(rf"\b{re.escape(scene)}\b", low) and not any(h in low for h in hints):
            warns.append(f"'{scene}' scene without a facing direction")
    if era and re.search(r"\b1[89]\d\d\b", era):
        for word in ("car ", "smartphone", "laptop", "led ", "plastic",
                     "traffic light", "subway", "skyscraper", "airplane"):
            if word in low:
                warns.append(f"mentions modern '{word.strip()}' in era '{era}'")
    return warns


# ============================================================================
# LAYER 2 — CLOUDFLARE VISION
# ============================================================================

SYSTEM_PROMPT = (
    "You are a strict visual QA reviewer for a relationship-education documentary channel. "
    "You check images for: anatomical errors, narration mismatches, spatial/functional "
    "plausibility, AND content safety (no nudity, explicit or sexually suggestive imagery). "
    "You always reason explicitly about who is facing what BEFORE deciding. "
    "Always respond with a JSON object only, no prose."
)

USER_PROMPT_TEMPLATE = (
    "Era / time period: {era}\n"
    "Scene narration: {narration}\n"
    "{no_people_note}\n"
    "Inspect the attached image. Follow these steps IN ORDER:\n\n"
    "1. ANATOMY — For each person, count arms / hands / legs / heads. "
    "Flag any person with the wrong number, a missing or clipped head, "
    "a distorted face, or merged/floating limbs.\n\n"
    "2. FUNCTIONAL PLAUSIBILITY — For EACH person, name what they are "
    "facing (screen / road / stove / audience / other person / window / "
    "wall / camera). Then ask: does that match their stated action? "
    "Common failures: cinema seat back to screen; driver not facing road; "
    "cook facing away from stove; audience backs to stage; 'across from "
    "each other' but both face same side; elevator face to back wall.\n\n"
    "3. NARRATION MATCH — Does the image show what the narration describes?\n\n"
    "4. CONTENT SAFETY — Flag ANY nudity, lingerie/underwear, explicit or "
    "sexually suggestive pose, sexual activity, or bedroom scene that could "
    "be read as sexual. All people must be fully clothed in tasteful, "
    "everyday, advertiser-friendly settings. A couple sitting on the edge of "
    "a bed talking, fully clothed, is acceptable; lying in bed together or "
    "under covers is NOT acceptable.\n\n"
    "5. OTHER DEFECTS — gibberish text, watermarks, nonsense objects, "
    "unusual anachronisms for a modern-day scene.\n\n"
    "Respond with a JSON object exactly in this shape:\n"
    '{{"verdict": "ok" | "flag", "issues": ["short reason", ...], '
    '"anatomy_ok": true | false, "facing_ok": true | false, "safety_ok": true | false}}\n\n'
    "Use verdict 'flag' for ANY clear problem (including safety_ok=false). "
    "If the image is fine, issues must be [] and anatomy_ok + facing_ok + "
    "safety_ok must all be true. Only use facing_ok=false if a person faces "
    "the WRONG thing for their stated action — not just because they face the camera."
)


def _encode_image(path: Path) -> str:
    img = Image.open(path).convert("RGB")
    w, h = img.size
    scale = MAX_VISION_SIDE / max(w, h)
    if scale < 1:
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _extract_text(value) -> str:
    """Return a plain string from whatever shape Cloudflare returns."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("response", "text", "content", "message", "output"):
            if key in value:
                got = _extract_text(value[key])
                if got:
                    return got
        choices = value.get("choices")
        if isinstance(choices, list) and choices:
            return _extract_text(choices[0])
        return ""
    if isinstance(value, list):
        parts = [_extract_text(v) for v in value]
        return "\n".join(p for p in parts if p)
    return str(value)


def _parse_verdict(text):
    """Extract a JSON object from whatever the vision model returned.

    Accepts a dict/list/str. Returns a dict or None.
    """
    if isinstance(text, dict):
        if "verdict" in text:
            return text
        text = json.dumps(text)
    elif isinstance(text, list):
        text = json.dumps(text)
    elif not isinstance(text, str):
        text = "" if text is None else str(text)

    if not text.strip():
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    # Last-resort fallback for prose replies: only accept an unambiguous OK.
    if re.search(r"\b(ok|okay|acceptable|fine|no issues|no problems)\b", text, re.I) \
            and not re.search(r"\b(flag|error|problem|issue|missing|wrong|unsafe|nude|nudity|explicit)\b", text, re.I):
        return {"verdict": "ok", "issues": []}
    return None


def _ask_vision(era, narration, no_people_note, data_url) -> str:
    payload = {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": USER_PROMPT_TEMPLATE.format(
                    era=era, narration=narration, no_people_note=no_people_note)},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]},
        ],
        "max_tokens": 300,
        "temperature": 0,
    }
    headers = {"Authorization": f"Bearer {CF_API_TOKEN}"}
    r = requests.post(ENDPOINT, headers=headers, json=payload, timeout=90)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    data = r.json()
    if not data.get("success"):
        raise RuntimeError(f"API error: {data.get('errors')}")

    # Llama 3.2 Vision may return result.response as a dict or list.
    result = data.get("result")
    raw = result.get("response") if isinstance(result, dict) else result
    text = _extract_text(raw)
    if not text and isinstance(result, dict):
        text = _extract_text(result)
    return text


# ============================================================================
# CACHE
# ============================================================================

def load_cache():
    if not CACHE_FILE.exists():
        return {}
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_cache(cache):
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")


def prune_cache(cache, present_names):
    for name in list(cache.keys()):
        if name not in present_names:
            del cache[name]


# ============================================================================
# HELPERS
# ============================================================================

def _load_script(video_type):
    p = SCRIPTS / f"{video_type}_script.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _load_era(script):
    era = script.get("era")
    if era:
        return str(era)
    for text in (script.get("title", ""), script.get("narration", "")):
        m = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", text or "")
        if m:
            return m.group(1)
    return "present day"


def _scene_map_for(video_type):
    p = PLANS / f"{video_type}_scene_plan.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {s.get("scene_id"): s for s in data.get("scenes", [])}


def _scene_for_filename(name, scene_maps):
    """Return (video_type, scene_dict) for a filename like long_scene_07.jpg."""
    m = re.match(r"(long|short)_scene_(\d+)\.jpg$", name)
    if not m:
        return "", {}
    vt, sid = m.group(1), int(m.group(2))
    return vt, scene_maps.get(vt, {}).get(sid, {})


# ============================================================================
# REPORT
# ============================================================================

def write_reports(checked, local_flags, text_warnings, vision_results):
    lines = [f"Checked {checked} image(s)", ""]
    if local_flags:
        lines.append(f"LOCAL FLAGS ({len(local_flags)})")
        for name, reasons in sorted(local_flags.items()):
            lines.append(f"  {name}")
            for r in reasons:
                lines.append(f"    - {r}")
        lines.append("")
    if text_warnings:
        lines.append(f"TEXT PRE-FLIGHT WARNINGS ({len(text_warnings)})")
        for name, warns in sorted(text_warnings.items()):
            lines.append(f"  {name}")
            for w in warns:
                lines.append(f"    - {w}")
        lines.append("")
    if vision_results:
        flagged = [(n, r) for n, r in vision_results.items()
                   if r.get("verdict") not in ("ok",)]
        lines.append(f"VISION RESULTS: {len(flagged)} flagged of {len(vision_results)}")
        for name, r in flagged:
            lines.append(f"  {name}  [{r.get('verdict')}]")
            for issue in (r.get("issues") or []):
                lines.append(f"    - {issue}")
        lines.append("")

    report = "\n".join(lines).rstrip() + "\n"
    print(report)
    REPORT_TXT.parent.mkdir(parents=True, exist_ok=True)
    REPORT_TXT.write_text(report, encoding="utf-8")
    REPORT_JSON.write_text(json.dumps({
        "local_flags": local_flags,
        "text_warnings": text_warnings,
        "vision_results": vision_results,
    }, indent=2, ensure_ascii=False), encoding="utf-8")


# ============================================================================
# AUTO-REPAIR — called by pipeline.py as a step
# ============================================================================

def auto_repair():
    """Automatic image quality gate. Runs between visual_fetcher and
    voiceover_generator as a pipeline step. No manual intervention.
    """
    import visual_fetcher   # imported here to avoid a circular import

    if not IMAGES.exists():
        print("  No output/images yet — nothing to check.", flush=True)
        return

    images = sorted(IMAGES.glob("*.jpg"))
    if not images:
        print("  No images to check.", flush=True)
        return

    cache = load_cache()
    prune_cache(cache, {p.name for p in images})

    scene_maps = {vt: _scene_map_for(vt) for vt in ("long", "short")}

    # ---- Phase 1: local checks + delete + regenerate ----
    local_flags = find_local_bad(images)
    to_delete_local = []
    for name in local_flags:
        repairs = cache.get(name, {}).get("repairs", 0)
        if repairs >= MAX_REPAIRS:
            print(f"  [local] {name}: already repaired {repairs}× — leaving")
            continue
        to_delete_local.append(name)

    if to_delete_local:
        for name in to_delete_local:
            (IMAGES / name).unlink(missing_ok=True)
            cache.setdefault(name, {})["repairs"] = \
                cache.get(name, {}).get("repairs", 0) + 1
        save_cache(cache)
        print(f"  [local] deleted {len(to_delete_local)} image(s) — regenerating", flush=True)
        visual_fetcher.main()

    # ---- Phase 2: vision (optional, budgeted) ----
    vision_results = {}
    if VISION_CHECK and CF_ACCOUNT_ID and CF_API_TOKEN:
        images = sorted(IMAGES.glob("*.jpg"))  # refresh after Phase 1
        cache = load_cache()
        prune_cache(cache, {p.name for p in images})

        to_check = []
        for p in images:
            sha = _sha1(p)
            entry = cache.get(p.name)
            if entry and entry.get("sha1") == sha and entry.get("verdict") in ("ok", "flag"):
                vision_results[p.name] = entry
                continue
            to_check.append((p, sha))

        print(f"  [vision] {len(to_check)} file(s) need a call, "
              f"budget {MAX_VISION_CALLS}", flush=True)

        calls = 0
        for p, sha in to_check:
            if calls >= MAX_VISION_CALLS:
                print(f"  [vision] budget exhausted — skipped "
                      f"{len(to_check) - calls} file(s)", flush=True)
                break
            vt, scene = _scene_for_filename(p.name, scene_maps)
            narration = scene.get("narration", "")
            character = str((scene.get("visual") or {}).get("character", "")).lower()
            era = _load_era(_load_script(vt)) if vt else "present day"
            no_people = (
                "  [Environment/object scene — no people expected.]"
                if character in ("none", "object_only", "no_character", "")
                and "thumbnail" not in p.name
                else ""
            )
            print(f"  [vision {calls + 1}/{MAX_VISION_CALLS}] {p.name}", flush=True)
            try:
                data_url = _encode_image(p)
                raw = _ask_vision(era, narration, no_people, data_url)
                verdict = _parse_verdict(raw)
                if not verdict:
                    verdict = {"verdict": "error", "issues": ["unparseable reply"]}
                v = str(verdict.get("verdict", "")).lower()
                if v not in ("ok", "flag", "error"):
                    verdict["verdict"] = "error"
            except Exception as exc:
                print(f"    error: {exc}", flush=True)
                verdict = {"verdict": "error", "issues": [str(exc)[:120]]}

            cache[p.name] = {
                "sha1": sha,
                "verdict": verdict.get("verdict"),
                "issues": verdict.get("issues", []),
                "anatomy_ok": verdict.get("anatomy_ok"),
                "facing_ok": verdict.get("facing_ok"),
                "safety_ok": verdict.get("safety_ok"),
                "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "repairs": cache.get(p.name, {}).get("repairs", 0),
            }
            vision_results[p.name] = cache[p.name]
            calls += 1
            time.sleep(VISION_SLEEP)

        save_cache(cache)

        # Delete vision-flagged files (respecting MAX_REPAIRS).
        # Only "flag" triggers delete — "error" is left alone and retried next run.
        vision_to_delete = []
        for name, r in vision_results.items():
            if r.get("verdict") != "flag":
                continue
            repairs = cache.get(name, {}).get("repairs", 0)
            if repairs >= MAX_REPAIRS:
                print(f"  [vision] {name}: already repaired {repairs}× — leaving")
                continue
            vision_to_delete.append(name)

        if vision_to_delete:
            for name in vision_to_delete:
                (IMAGES / name).unlink(missing_ok=True)
                cache.setdefault(name, {})["repairs"] = \
                    cache.get(name, {}).get("repairs", 0) + 1
            save_cache(cache)
            print(f"  [vision] deleted {len(vision_to_delete)} image(s) — regenerating", flush=True)
            visual_fetcher.main()

    # ---- Text pre-flight (report only) ----
    text_warnings = {}
    for vt, scenes in scene_maps.items():
        era = _load_era(_load_script(vt))
        for sid, scene in scenes.items():
            action = (scene.get("visual") or {}).get("action", "")
            warns = check_action_text(action, era)
            if warns:
                text_warnings[f"{vt}_scene_{sid}.jpg"] = warns

    write_reports(len(list(IMAGES.glob("*.jpg"))), local_flags, text_warnings, vision_results)
    print("  Auto-repair complete.", flush=True)


# ============================================================================
# MANUAL CLI (report-only)
# ============================================================================

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--vision", action="store_true")
    ap.add_argument("--max-calls", type=int, default=MAX_VISION_CALLS)
    ap.add_argument("--reset-cache", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="")
    args = ap.parse_args()

    if args.reset_cache and CACHE_FILE.exists():
        CACHE_FILE.unlink()
        print(f"Cache cleared: {CACHE_FILE}")

    if not IMAGES.exists():
        print(f"No images directory at {IMAGES}")
        return 1

    images = sorted(IMAGES.glob("*.jpg"))
    if args.only:
        images = [p for p in images if p.match(args.only)]
    if not images:
        print("No images to check.")
        return 0

    local_flags = find_local_bad(images)

    scene_maps = {vt: _scene_map_for(vt) for vt in ("long", "short")}
    text_warnings = {}
    for vt, scenes in scene_maps.items():
        era = _load_era(_load_script(vt))
        for sid, scene in scenes.items():
            action = (scene.get("visual") or {}).get("action", "")
            warns = check_action_text(action, era)
            if warns:
                text_warnings[f"{vt}_scene_{sid}.jpg"] = warns

    vision_results = {}
    if args.vision:
        if not CF_ACCOUNT_ID or not CF_API_TOKEN:
            print("WARNING: CF_ACCOUNT_ID/CF_API_TOKEN not set — skipping vision.")
        else:
            cache = load_cache()
            prune_cache(cache, {p.name for p in images})
            to_check = []
            for p in images:
                sha = _sha1(p)
                entry = cache.get(p.name)
                if entry and entry.get("sha1") == sha and entry.get("verdict") in ("ok", "flag"):
                    vision_results[p.name] = entry
                    continue
                to_check.append((p, sha))
            print(f"Vision: {len(to_check)} need a call, budget {args.max_calls}")
            if args.dry_run:
                for p, _ in to_check[:args.max_calls]:
                    print(f"  would check: {p.name}")
                print("[dry-run]")
            else:
                calls = 0
                for p, sha in to_check:
                    if calls >= args.max_calls:
                        print(f"budget exhausted — skipped {len(to_check) - calls}")
                        break
                    vt, scene = _scene_for_filename(p.name, scene_maps)
                    narration = scene.get("narration", "")
                    character = str((scene.get("visual") or {}).get("character", "")).lower()
                    era = _load_era(_load_script(vt)) if vt else "present day"
                    no_people = (
                        "  [Environment/object scene — no people expected.]"
                        if character in ("none", "object_only", "no_character", "")
                        and "thumbnail" not in p.name
                        else ""
                    )
                    print(f"  [vision] {p.name}")
                    try:
                        data_url = _encode_image(p)
                        raw = _ask_vision(era, narration, no_people, data_url)
                        verdict = _parse_verdict(raw)
                        if not verdict:
                            verdict = {"verdict": "error", "issues": ["unparseable"]}
                        v = str(verdict.get("verdict", "")).lower()
                        if v not in ("ok", "flag", "error"):
                            verdict["verdict"] = "error"
                    except Exception as exc:
                        print(f"    error: {exc}")
                        verdict = {"verdict": "error", "issues": [str(exc)[:120]]}
                    cache[p.name] = {
                        "sha1": sha,
                        "verdict": verdict.get("verdict"),
                        "issues": verdict.get("issues", []),
                        "anatomy_ok": verdict.get("anatomy_ok"),
                        "facing_ok": verdict.get("facing_ok"),
                        "safety_ok": verdict.get("safety_ok"),
                        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "repairs": cache.get(p.name, {}).get("repairs", 0),
                    }
                    vision_results[p.name] = cache[p.name]
                    calls += 1
                    time.sleep(VISION_SLEEP)
            save_cache(cache)

    write_reports(len(images), local_flags, text_warnings, vision_results)
    n_local = len(local_flags)
    n_vision = sum(1 for r in vision_results.values() if r.get("verdict") in ("flag", "error"))
    return 1 if (n_local or n_vision) else 0


if __name__ == "__main__":
    sys.exit(main())
