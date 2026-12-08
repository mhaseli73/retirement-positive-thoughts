# Financial-video-automation — prepared library edition

This repository is being converted from a Gemini/Pollinations-driven workflow to a **prepared-content workflow**.
The goal is to create original finance scripts and scene instructions in advance, then render each package using
local Python stick-figure illustrations. The production run does not call Gemini, Pollinations, or Wikimedia.

## Current status

- The local stick-figure drawing engine is included (`local_drawer.py`).
- The package selector and output preparation are included (`library_runner.py`).
- The pipeline uses prepared packages and local drawings (`pipeline.py`, `visual_fetcher.py`).
- Existing voiceover, video rendering, thumbnail, and YouTube upload components are retained.
- The 30 scripts and their scene-specific instructions are **not included yet**. They will be created after
  approving the topic list and visual scenarios.
- Until at least one valid package is added to `library/videos/`, the workflow will stop safely without uploading.

## How it works

1. `library_runner.py` selects the next unused JSON package from `library/videos/`.
2. `visual_fetcher.py` draws a distinct scene image locally with Pillow for every scene.
3. `voiceover_generator.py` creates narration audio with Edge TTS (an online Microsoft voice service).
4. `video_renderer.py` applies pan/zoom, transitions, narration and optional background music.
5. `thumbnail_generator.py` creates thumbnails from locally drawn art.
6. `youtube_uploader.py` uploads the long video and Short.
7. `library_runner.py` records the package as used only after upload completes.

## Important: what is and is not offline

- **Text and image generation:** no generative AI API is used during production. Scripts and scene directions are prepared beforehand.
- **Illustrations:** generated locally by Pillow from stickman poses, objects and backgrounds.
- **Voice:** Edge TTS still requires internet access and uses Microsoft's online speech service. This is retained from
the supplied project for now; it is not an offline voice engine.
- **YouTube upload:** requires internet access and the YouTube OAuth secret.

## Add video packages

Follow `PACKAGE_FORMAT.md`. One JSON file contains the long narration, Short narration, scene-by-scene visual
instructions, titles, descriptions, tags and thumbnail visual. The workflow selects packages alphabetically by
filename, skipping IDs already in `library/used_videos.json`.

## GitHub Actions secrets

Required:
- `YT_TOKEN_JSON`

No `GEMINI_API_KEY` or `POLLINATIONS_API_KEY` is required by this prepared-library pipeline.

## Schedule

`.github/workflows/daily.yml` retains the existing daily schedule (09:00 UTC / 12:30 Iran time) and manual
`workflow_dispatch`. The default YouTube privacy setting remains private unless `YT_PRIVACY_STATUS` is set.

## Test locally

Install Python dependencies and FFmpeg, then run:

```bash
python -m pip install -r requirements.txt
python pipeline.py
```

The pipeline will correctly stop if no prepared package is available. Test the drawing engine independently:

```bash
python -c "from local_drawer import draw_scene; draw_scene({'character':'stickman','action':'holding a credit card','expression':'worried','background':'home','objects':['credit_card','wallet']}, 'test_scene.jpg')"
```
