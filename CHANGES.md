# Prepared-library conversion — 2026-12-03

The repository has been changed from a Gemini/Pollinations-driven workflow to a prepared-content workflow.

## Removed from the active pipeline

- Gemini topic selection and script generation.
- Gemini research and AI scene planning.
- Pollinations image generation and Gemini image checking.
- Wikimedia image search is not used by this finance repository.

## Added

- `library_runner.py`: selects the next prepared package from `library/videos/`, creates renderer input files, and records completed package IDs.
- `local_drawer.py`: draws simple stick-figure scenes and financial objects locally with Pillow.
- `PACKAGE_FORMAT.md`: documents the JSON format for each long-video/Short package.
- `library/used_videos.json`: tracks completed packages to prevent repeat selection.

## Updated

- `pipeline.py`: uses prepared scripts, local illustrations, existing voiceover/rendering/thumbnail/upload modules.
- `visual_fetcher.py`: now calls the local drawing engine; it makes one distinct composition for each scene.
- `styles.py`: retains only the rendering style values needed by the existing renderer.
- `.github/workflows/daily.yml`: no longer passes Gemini or Pollinations API secrets; commits the used-package ledger after a successful run.
- `README.md`: explains the new workflow and current limitations.

## Preserved

- Existing video renderer, including slow zoom/pan and crossfades.
- Existing thumbnail generator.
- Existing YouTube uploader and OAuth authentication.
- Existing Edge TTS voiceover component.
- Existing daily schedule (09:00 UTC / 12:30 Iran time) and manual workflow trigger.
- Existing background music files and output history file.

## Current limitation

The 30 prepared video packages have not yet been written. The workflow intentionally stops with a clear message until valid packages are added to `library/videos/`. Edge TTS remains an online Microsoft speech service; the image drawing and script selection stages do not call generative AI APIs.

## Checks performed

- Python syntax compilation passed for all retained Python modules.
- Local drawing test passed for both 16:9 and 9:16 canvases.
- A temporary test package passed package selection, scene drawing, and thumbnail generation.
- A complete YouTube upload was not attempted.
