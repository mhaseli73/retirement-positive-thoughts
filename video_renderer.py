"""Turns the static illustrations + the narration into the final video.

The pictures are NOT animated. Each picture is a still illustration with a slow, smooth camera move
(zoom in, zoom out, pan left/right, pan up/down), and neighbouring pictures blend with a soft crossfade.
The camera move is calculated with sub-pixel precision for every frame, so slow pans do not jitter.
Timing: each picture is shown while its part of the narration is spoken (the share of the real audio length
is calculated from the text length and pauses).
"""
import math
import os
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from moviepy.editor import (
    AudioFileClip, CompositeAudioClip, CompositeVideoClip, ImageClip, VideoClip,
    concatenate_audioclips, vfx,
)

from common import draw_centered_lines, fit_text_block, headline, load_json
from styles import CAMERAS, STYLES, get_style

FPS = 24
TAIL_SECONDS = 1.0        # small pause at the end so the voice is not cut
FADE_LONG, FADE_SHORT = 0.7, 0.45   # crossfade between two pictures (seconds)
ZOOM = 0.12               # how much a zoom move zooms (12 %)
PAN_ZOOM = 1.16           # a pan crops to 1/1.16 of the picture, so the camera has room to move
INTRO_TITLE = os.getenv("INTRO_TITLE", "0") == "1"   # big title text over the first picture (off by default)
TITLE_SECONDS = 4

_AFFINE = getattr(getattr(Image, "Transform", Image), "AFFINE")
_BICUBIC = getattr(getattr(Image, "Resampling", Image), "BICUBIC")
_LANCZOS = getattr(getattr(Image, "Resampling", Image), "LANCZOS")


def smooth(u):
    u = min(max(u, 0.0), 1.0)
    return u * u * (3 - 2 * u)


def camera_window(motion, t, duration):
    """Camera position for time t as (zoom, center_x, center_y) in a W x H picture (center as 0..1 fractions)."""
    e = smooth(t / duration)
    if motion == "zoom_in":
        return 1 + ZOOM * e, 0.5, 0.5
    if motion == "zoom_out":
        return 1 + ZOOM * (1 - e), 0.5, 0.5
    z = PAN_ZOOM
    half = 0.5 / z                       # half of the visible part, as a fraction
    span = 1 - 2 * half                  # how far the center can travel
    if motion == "pan_right":
        return z, half + span * e, 0.5
    if motion == "pan_left":
        return z, 1 - half - span * e, 0.5
    if motion == "pan_down":
        return z, 0.5, half + span * e
    return z, 0.5, 1 - half - span * e   # pan_up


def create_motion_clip(image_path, duration, is_vertical, motion):
    """One still picture with a smooth camera move. Frame by frame an affine transform with sub-pixel precision."""
    W, H = (1080, 1920) if is_vertical else (1920, 1080)
    img = ImageOps.fit(Image.open(image_path).convert("RGB"), (W, H), _LANCZOS)

    def make_frame(t):
        z, fx, fy = camera_window(motion, t, duration)
        cw, ch = W / z, H / z
        x0, y0 = fx * W - cw / 2, fy * H - ch / 2
        frame = img.transform((W, H), _AFFINE, (cw / W, 0, x0, 0, ch / H, y0), resample=_BICUBIC)
        return np.asarray(frame)

    return VideoClip(make_frame, duration=duration)


def choose_motion(wanted, previous, index):
    """Use the camera move that the scene planner chose, but never the same move twice in a row."""
    motion = wanted if wanted in CAMERAS else CAMERAS[index % len(CAMERAS)]
    if motion == previous:
        motion = CAMERAS[(CAMERAS.index(motion) + 2) % len(CAMERAS)]
    return motion


def scene_weight(text):
    """Speaking time is about proportional to the text length, plus pauses at punctuation."""
    return len(text) + 14 * len(re.findall(r"[.!?]", text)) + 6 * len(re.findall(r"[,;:]", text))


def scene_durations(scenes, total):
    weights = [max(1, scene_weight(s.get("narration", ""))) for s in scenes]
    return [total * w / sum(weights) for w in weights]


def build_title_clip(text, is_vertical, color=(255, 235, 0), y_frac=0.5):
    """Optional intro title drawn with Pillow (INTRO_TITLE=1)."""
    w, h = (1080, 1920) if is_vertical else (1920, 1080)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font, lines, line_h = fit_text_block(draw, text.upper(), int(w * 0.85), int(h * 0.5),
                                         start_size=110 if not is_vertical else 96, max_lines=4)
    draw_centered_lines(draw, lines, font, w / 2, h * y_frac, line_h, fill=(*color, 255),
                        stroke_width=8, stroke_fill=(0, 0, 0, 255))
    clip = ImageClip(np.array(img)).set_duration(TITLE_SECONDS)
    return clip.crossfadein(0.5).crossfadeout(1)


# ==================== MUSIC SELECTION ====================
# Cycles through every bgm*.mp3 in NUMERIC order, keyed by the package's number.
# Adding a new bgm file to output/ automatically extends the cycle. No code change needed.

def _package_number(package_id):
    """Extract the numeric suffix from 'finance_003' → 3. Returns 1 if no number found."""
    match = re.search(r"(\d+)$", package_id or "")
    return int(match.group(1)) if match else 1


def _natural_music_sort_key(path):
    """Numeric-aware sort key for bgm files.

    Guarantees bgm1.mp3 < bgm2.mp3 < bgm3.mp3 < ... < bgm10.mp3 < bgm11.mp3
    Files with no number (bgm.mp3) sort AFTER numbered files.
    """
    parts = re.split(r"(\d+)", path.stem)
    numbers = [int(p) for p in parts if p.isdigit()]
    if numbers:
        return (0, numbers[0], path.name)   # numbered: sort by first number, then filename
    return (1, 0, path.name)                # unnumbered: always after numbered


def pick_music(output_dir, package_id=""):
    """Cycle through every bgm*.mp3 in numeric order.

    finance_001 → bgm1.mp3
    finance_002 → bgm2.mp3
    ...
    finance_NNN → bgm[((NNN-1) mod track_count) + 1].mp3
    """
    tracks = sorted(output_dir.glob("bgm*.mp3"), key=_natural_music_sort_key)
    if not tracks:
        return []
    start = (_package_number(package_id) - 1) % len(tracks)
    return tracks[start:] + tracks[:start]


def load_music(output_dir, package_id=""):
    """Pick the track for this package; fall back to the next if unreadable."""
    for path in pick_music(output_dir, package_id):
        try:
            clip = AudioFileClip(str(path))
            if clip.duration and clip.duration > 1:
                print(f"  Background music: {path.name}", flush=True)
                return clip
            clip.close()
        except Exception as error:  # noqa: BLE001
            print(f"  WARNING: music file {path.name} can not be read, skipping it ({str(error)[:60]}...).", flush=True)
    return None


def build_audio(narration, output_dir, total, package_id=""):
    music = load_music(output_dir, package_id)
    if music is None:
        print("  No usable music file. Rendering with the voice only.", flush=True)
        return CompositeAudioClip([narration]).set_duration(total)

    bgm = music.volumex(0.1)
    loops = math.ceil(total / music.duration)
    bgm = concatenate_audioclips([bgm] * loops).subclip(0, total).audio_fadeout(1.5)
    return CompositeAudioClip([narration, bgm]).set_duration(total)
# ========================================================


def main():
    output_dir = Path("output")
    audio_dir = output_dir / "audio"
    images_dir = output_dir / "images"

    plans = load_json(output_dir / "video_plan.json")
    topic_name = headline(plans[0].get("destination", "Retirement Living"), max_chars=60)
    style_id = plans[0].get("style", "")
    package_id = plans[0].get("package_id", "")
    style = get_style(style_id)

    audio_files = sorted(audio_dir.glob("*_narration.mp3"))
    if not audio_files:
        raise FileNotFoundError("No narration audio found in output/audio/")

    for audio_path in audio_files:
        video_type = audio_path.stem.replace("_narration", "")
        is_vertical = video_type == "short"
        W, H = (1080, 1920) if is_vertical else (1920, 1080)
        fade = FADE_SHORT if is_vertical else FADE_LONG
        print(f"\nRendering {video_type} video...", flush=True)

        scenes = load_json(output_dir / "scene_plans" / f"{video_type}_scene_plan.json")["scenes"]
        narration = AudioFileClip(str(audio_path))
        total = narration.duration + TAIL_SECONDS
        durations = scene_durations(scenes, total)
        fade = min(fade, 0.5 * min(durations))

        clips, last_image, previous_motion, start = [], None, None, 0.0
        for index, (scene, duration) in enumerate(zip(scenes, durations)):
            image = images_dir / f"{video_type}_scene_{scene['scene_id']}.jpg"
            if not image.exists():
                if last_image is None:
                    raise FileNotFoundError(f"Missing image: {image}")
                image = last_image  # reuse the previous picture instead of a black gap
            last_image = image

            motion = choose_motion(scene.get("camera_movement"), previous_motion, index)
            previous_motion = motion
            # The picture is on screen from half a crossfade before its sentence until half a crossfade after it.
            length = duration + (fade / 2 if index > 0 else 0) + (fade / 2 if index < len(scenes) - 1 else 0)
            clip = create_motion_clip(image, length, is_vertical, motion)
            if index > 0:
                clip = clip.crossfadein(fade)
            clips.append(clip.set_start(max(0.0, start - fade / 2) if index > 0 else 0.0))
            start += duration

        visual_track = CompositeVideoClip(clips, size=(W, H)).set_duration(total)
        visual_track = visual_track.fx(vfx.fadein, 0.4).fx(vfx.fadeout, 0.8)
        if INTRO_TITLE:
            title = build_title_clip(topic_name, is_vertical, style["title_color"], style["title_y"]).set_start(0)
            visual_track = CompositeVideoClip([visual_track, title]).set_duration(total)

        # CHANGED: pass package_id instead of style_id
        final_video = visual_track.set_audio(build_audio(narration, output_dir, total, package_id))
        output_video_path = output_dir / f"{video_type}_final_video.mp4"

        final_video.write_videofile(
            str(output_video_path), fps=FPS, codec="libx264", audio_codec="aac",
            preset="veryfast", threads=4,
            # yuv420p = plays everywhere. faststart = quick web start.
            ffmpeg_params=["-pix_fmt", "yuv420p", "-movflags", "+faststart"],
            temp_audiofile=str(output_dir / f"{video_type}_temp_audio.m4a"),
            remove_temp=True, logger="bar",
        )

        final_video.close()
        for clip in clips:
            clip.close()
        narration.close()
        print(f"Saved: {output_video_path}", flush=True)


if __name__ == "__main__":
    main()
