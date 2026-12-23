"""Generate narration with Microsoft Edge TTS.

Channel voice: a warm, mature American female storyteller.
Override with the TTS_VOICE environment variable if needed.
Note: daily.yml currently sets TTS_VOICE=en-GB-RyanNeural (male British),
which overrides this default — remove that line or change it there too.
"""
import asyncio
import os
import time
from pathlib import Path

import edge_tts

from common import clean_for_speech, load_json

# Warm, mature American female narrator — the channel's default identity.
DEFAULT_VOICE = "en-US-AvaNeural"

# Alternative warm American female voices (all en-US, all female).
VOICES = [
    "en-US-AvaNeural",       # warm, expressive (default)
    "en-US-AriaNeural",      # warm, natural conversational
    "en-US-EmmaNeural",      # warm, emotionally expressive
    "en-US-JennyNeural",     # warm, friendly, familiar
    "en-US-MichelleNeural",  # mature, calm
    "en-US-MonicaNeural",    # warm, calm
    "en-US-NancyNeural",     # gentle, mature
    "en-US-SaraNeural",      # soft, soothing
]

# Slight slowing reads better for storytelling and keeps ~8s/scene pacing natural.
DEFAULT_RATE = "-4%"
DEFAULT_PITCH = "+0Hz"
DEFAULT_VOLUME = "+0%"


async def generate_audio(text, output_file, voice,
                         rate=DEFAULT_RATE, pitch=DEFAULT_PITCH, volume=DEFAULT_VOLUME):
    try:
        communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume)
    except TypeError:
        # Older edge-tts versions do not accept rate/pitch/volume.
        communicate = edge_tts.Communicate(text, voice)
    await communicate.save(output_file)


def generate_with_retry(text, output_file, voice, tries=4,
                        rate=DEFAULT_RATE, pitch=DEFAULT_PITCH, volume=DEFAULT_VOLUME):
    """edge-tts sometimes fails for a moment (no audio received). Try again."""
    for attempt in range(1, tries + 1):
        try:
            asyncio.run(generate_audio(text, output_file, voice,
                                       rate=rate, pitch=pitch, volume=volume))
            if Path(output_file).exists() and Path(output_file).stat().st_size > 0:
                return
            raise RuntimeError("audio file is empty")
        except Exception as error:  # noqa: BLE001
            print(f"  TTS attempt {attempt}/{tries} failed: {error}", flush=True)
            if attempt == tries:
                raise
            time.sleep(5 * attempt)


def main():
    output_dir = Path("output")
    scene_plans_dir = output_dir / "scene_plans"
    scripts_dir = output_dir / "scripts"
    audio_dir = output_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    plan_files = sorted(scene_plans_dir.glob("*_scene_plan.json"))
    if not plan_files:
        raise FileNotFoundError("No scene plan files found in output/scene_plans/")

    # One voice for the whole run, so the Short and the long video sound like the same channel.
    voice = os.getenv("TTS_VOICE") or DEFAULT_VOICE
    rate = os.getenv("TTS_RATE", DEFAULT_RATE)
    pitch = os.getenv("TTS_PITCH", DEFAULT_PITCH)
    volume = os.getenv("TTS_VOLUME", DEFAULT_VOLUME)

    print(f"Selected voice for this run: {voice}", flush=True)
    if voice not in VOICES:
        print(f"Note: '{voice}' is not in the built-in female voice list; using it anyway.", flush=True)

    for plan_file in plan_files:
        video_type = plan_file.name.replace("_scene_plan.json", "")

        # The approved script is the source of truth for what is spoken.
        script_path = scripts_dir / f"{video_type}_script.json"
        text = load_json(script_path).get("narration", "") if script_path.exists() else ""
        if not text.strip():
            text = " ".join(s.get("narration", "") for s in load_json(plan_file).get("scenes", []))
        text = clean_for_speech(text)
        if not text:
            raise RuntimeError(f"No narration text for {video_type}")

        output_audio_path = audio_dir / f"{video_type}_narration.mp3"
        generate_with_retry(text, str(output_audio_path), voice,
                            rate=rate, pitch=pitch, volume=volume)
        print(f"Successfully created {output_audio_path}", flush=True)

    print("Voiceover generation complete!", flush=True)


if __name__ == "__main__":
    main()
