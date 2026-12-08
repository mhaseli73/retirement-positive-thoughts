"""Professional YouTube thumbnails.

Design (what the best educational channels do):
- ONE big, simple picture with an expressive character on the right and a calm area on the left
  (made by the image step, see styles.build_thumb_prompt). The text is drawn here with Pillow, never by the image AI,
  because image AI writes letters badly.
- 2 to 4 punchy words (from titles.py, they do NOT repeat the title), very large, in a bold rounded font,
  white with ONE highlighted word in yellow, thick black outline and a soft shadow.
- Colour grading (more colour and contrast, sharper), a soft vignette and a dark gradient behind the text so the words
  are readable on a phone, even when the picture is bright.
- The text stays on the left. The bottom-right corner stays free because YouTube puts the video length there.
- JPEG under 2 MB (YouTube limit).
Set THUMB_BRAND="My Channel" to add a small channel tag in the bottom-left corner.
"""
import os
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from common import find_display_font, headline, load_json

MAX_BYTES = 1_900_000
YELLOW = (255, 214, 10)
WHITE = (255, 255, 255)
NAVY = (8, 10, 28)
BRAND = os.getenv("THUMB_BRAND", "").strip()
_LANCZOS = getattr(getattr(Image, "Resampling", Image), "LANCZOS")


def grade(img):
    """Make the picture pop: more colour, a little more contrast, sharper."""
    img = ImageEnhance.Color(img).enhance(1.25)
    img = ImageEnhance.Contrast(img).enhance(1.12)
    img = ImageEnhance.Brightness(img).enhance(1.04)
    return ImageEnhance.Sharpness(img).enhance(1.35)


def vignette(size, strength=0.42):
    w, h = size
    ys, xs = np.mgrid[0:h, 0:w]
    d = np.sqrt(((xs - w / 2) / (w / 2)) ** 2 + ((ys - h / 2) / (h / 2)) ** 2) / 1.414
    alpha = (np.clip(d - 0.45, 0, 1) / 0.55) ** 1.6 * 255 * strength
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., 3] = alpha.astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def text_gradient(size, vertical, reach=0.66, max_alpha=225):
    """Dark gradient behind the text: from the left edge (or the top edge for tall pictures)."""
    w, h = size
    axis = np.linspace(0, 1, h if vertical else w)
    alpha = (np.clip(1 - axis / reach, 0, 1) ** 1.25) * max_alpha
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = NAVY
    arr[..., 3] = (alpha[:, None] if vertical else alpha[None, :]).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def _clean(word):
    return re.sub(r"[^A-Za-z0-9$%]", "", word).upper()


def layout(draw, words, max_w, max_h, start, vertical):
    """Biggest font size where the words fit in at most 3 lines."""
    size = start
    while size >= 56:
        font = find_display_font(size)
        stroke = max(6, int(size * 0.075))
        space = draw.textlength(" ", font=font)
        lines, current, width = [], [], 0
        for word in words:
            w = draw.textlength(word, font=font)
            if current and width + space + w > max_w:
                lines.append(current)
                current, width = [], 0
            width += (space if current else 0) + w
            current.append(word)
        if current:
            lines.append(current)
        widest = max(sum(draw.textlength(x, font=font) for x in line) + space * (len(line) - 1) for line in lines)
        line_h = int(size * 1.02)
        if len(lines) <= 3 and widest <= max_w and line_h * len(lines) <= max_h:
            return font, lines, line_h, stroke, space
        size -= 6
    font = find_display_font(56)
    return font, [words], 58, 6, draw.textlength(" ", font=font)


def draw_headline(img, text, highlight, vertical):
    W, H = img.size
    words = text.upper().split()
    probe = ImageDraw.Draw(img)
    max_w = int(W * (0.86 if vertical else 0.56))
    max_h = int(H * (0.42 if vertical else 0.78))
    font, lines, line_h, stroke, space = layout(probe, words, max_w, max_h, 230 if not vertical else 200, vertical)

    block_h = line_h * len(lines)
    left = int(W * 0.05)
    top = int(H * (0.12 if vertical else 0.5) - (0 if vertical else block_h / 2))
    hl = _clean(highlight or "")

    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    main = Image.new("RGBA", img.size, (0, 0, 0, 0))
    mdraw = ImageDraw.Draw(main)

    last_bottom = top
    for row, line in enumerate(lines):
        widths = [mdraw.textlength(w, font=font) for w in line]
        line_w = sum(widths) + space * (len(line) - 1)
        x = (W - line_w) / 2 if vertical else left
        y = top + row * line_h
        for word, w in zip(line, widths):
            color = YELLOW if hl and _clean(word) == hl else WHITE
            sdraw.text((x + stroke * 0.5, y + stroke * 0.9), word, font=font, fill=(0, 0, 0, 200),
                       stroke_width=stroke, stroke_fill=(0, 0, 0, 200))
            mdraw.text((x, y), word, font=font, fill=color + (255,), stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
            x += w + space
        last_bottom = y + line_h

    shadow = shadow.filter(ImageFilter.GaussianBlur(max(4, stroke)))
    img = Image.alpha_composite(img, shadow)
    img = Image.alpha_composite(img, main)

    # accent bar under the words
    bar_w = int(min(max_w * 0.5, W * 0.3))
    bar_x = (W - bar_w) // 2 if vertical else left
    bar_y = int(last_bottom + stroke * 0.8)
    ImageDraw.Draw(img).rounded_rectangle([bar_x, bar_y, bar_x + bar_w, bar_y + max(10, int(H * 0.016))],
                                          radius=8, fill=YELLOW + (255,))
    return img


def generate_thumbnail(text, highlight, art_path, output_path, is_vertical=False):
    print(f"Generating thumbnail for {output_path.name}...")
    size = (1080, 1920) if is_vertical else (1280, 720)

    try:
        img = Image.open(art_path).convert("RGB")
        # The character is on the right in the artwork, so keep the right side when cropping.
        img = ImageOps.fit(img, size, _LANCZOS, centering=(0.65, 0.5))
    except Exception as error:  # noqa: BLE001
        print(f"Error opening image: {error}")
        img = Image.new("RGB", size, (30, 60, 120))

    img = grade(img).convert("RGBA")
    img = Image.alpha_composite(img, vignette(size))
    img = Image.alpha_composite(img, text_gradient(size, is_vertical, reach=0.6 if is_vertical else 0.68))
    img = draw_headline(img, text, highlight, is_vertical)

    if BRAND:
        d = ImageDraw.Draw(img)
        font = find_display_font(max(26, size[1] // 26))
        tw = d.textlength(BRAND.upper(), font=font)
        pad = 14
        x, y = int(size[0] * 0.05), size[1] - int(size[1] * 0.1)
        d.rounded_rectangle([x - pad, y - pad // 2, x + tw + pad, y + font.size + pad // 2], radius=12, fill=(0, 0, 0, 170))
        d.text((x, y), BRAND.upper(), font=font, fill=WHITE + (255,))

    img = img.convert("RGB")
    for quality in (94, 88, 80, 70):
        img.save(output_path, "JPEG", quality=quality, optimize=True)
        if output_path.stat().st_size <= MAX_BYTES:
            break
    print(f"Saved: {output_path} ({output_path.stat().st_size // 1024} KB)")


def _script(output_dir, video_type):
    path = output_dir / "scripts" / f"{video_type}_script.json"
    return load_json(path) if path.exists() else {}


def main():
    output_dir = Path("output")
    plans = load_json(output_dir / "video_plan.json")
    topic = plans[0]["destination"]

    image_paths = []
    assets_file = output_dir / "video_assets.json"
    if assets_file.exists():
        image_paths = load_json(assets_file)

    for video_type, vertical in (("long", False), ("short", True)):
        script = _script(output_dir, video_type)
        text = script.get("thumb_text") or headline(topic, max_chars=30)
        highlight = script.get("thumb_highlight") or max(text.split(), key=len)

        art = output_dir / "images" / f"{video_type}_thumb_art.jpg"
        if not art.exists():   # no special artwork: use the first picture of the video
            art = next((Path(p) for p in image_paths if Path(p).name.startswith(f"{video_type}_")), None)
        if art:
            generate_thumbnail(text, highlight, art, output_dir / f"{video_type}_thumbnail.jpg", vertical)


if __name__ == "__main__":
    main()
