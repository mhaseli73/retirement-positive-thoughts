"""Deterministic, local cartoon scene renderer built with Pillow.

Renders at 2x supersampling and downsamples with LANCZOS for anti-aliased
edges. The character is a cartoon stickman with a filled shirt, hair,
expressions, a ground shadow, and round-capped limbs. No network calls.
"""
import hashlib
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
INK = (35, 42, 52)
PAPER = (248, 246, 239)
PALETTE = [(241, 179, 83), (112, 174, 174), (226, 128, 112),
           (137, 151, 202), (163, 185, 130)]
SUPERSAMPLE = 2


def _seed(package_id, video_type, scene_id):
    raw = f"{package_id}|{video_type}|{scene_id}".encode()
    return int(hashlib.sha256(raw).hexdigest()[:8], 16)


def _line(draw, points, fill=INK, width=9):
    """Legacy polyline helper kept for compatibility (flat or tuple sequences)."""
    flat = []
    for point in points:
        flat.extend(point if isinstance(point, (tuple, list)) else [point])
    pairs = list(zip(flat[0::2], flat[1::2]))
    draw.line(pairs, fill=fill, width=width, joint="curve")


def _rounded_line(draw, p1, p2, width, fill):
    """Line segment with round caps (Pillow has no capstyle argument)."""
    draw.line((p1, p2), fill=fill, width=width)
    r = max(1, width // 2)
    for x, y in (p1, p2):
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def _vertical_gradient(size, top_color, bottom_color):
    w, h = size
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        c = tuple(int(top_color[i] * (1 - t) + bottom_color[i] * t) for i in range(3))
        d.line((0, y, w, y), fill=c)
    return img


def _draw_stickman(draw, x, y, scale, pose, color=INK, expression="neutral",
                   accent=(241, 179, 83)):
    """Cartoon stickman: ground shadow, filled shirt, hair, expressive face."""
    # Ground shadow
    sw = int(60 * scale)
    sh = int(9 * scale)
    draw.ellipse((x - sw, y - sh, x + sw, y + sh), fill=(212, 204, 190))

    head_r = int(34 * scale)
    head_cy = y - int(180 * scale)

    # Head
    draw.ellipse((x - head_r, head_cy - head_r, x + head_r, head_cy + head_r),
                 fill=(255, 251, 242), outline=color,
                 width=max(3, int(5 * scale)))

    # Hair tufts
    for offset in (-int(12 * scale), 0, int(12 * scale)):
        draw.arc((x + offset - int(11 * scale), head_cy - head_r - int(6 * scale),
                  x + offset + int(11 * scale), head_cy - head_r + int(8 * scale)),
                 200, 340, fill=color, width=max(2, int(4 * scale)))

    # Eyes with catchlight
    eye_dx = int(10 * scale)
    eye_r = max(2, int(4 * scale))
    for sign in (-1, 1):
        ex = x + sign * eye_dx
        ey = head_cy - int(5 * scale)
        draw.ellipse((ex - eye_r, ey - eye_r, ex + eye_r, ey + eye_r), fill=color)
        hr = max(1, eye_r // 2)
        draw.ellipse((ex - eye_r + hr, ey - eye_r + hr,
                      ex - eye_r + 3 * hr, ey - eye_r + 3 * hr), fill=(255, 255, 255))

    # Mouth
    mx, my = x, head_cy + int(16 * scale)
    mw, mh = int(13 * scale), int(8 * scale)
    mouth_w = max(2, int(4 * scale))
    if expression in ("worried", "shocked", "sad", "surprised"):
        draw.arc((mx - mw, my - mh, mx + mw, my + mh), 200, 340,
                 fill=color, width=mouth_w)
    elif expression == "confused":
        draw.arc((mx - mw, my - mh, mx, my + mh), 200, 340, fill=color, width=mouth_w)
        draw.arc((mx, my - mh, mx + mw, my + mh), 20, 160, fill=color, width=mouth_w)
    elif expression == "happy":
        draw.arc((mx - mw, my - mh, mx + mw, my + mh), 10, 170,
                 fill=color, width=mouth_w)
    else:
        draw.line((mx - int(8 * scale), my, mx + int(8 * scale), my),
                  fill=color, width=mouth_w)

    # Blush
    for sign in (-1, 1):
        bx = x + sign * int(22 * scale)
        by = head_cy + int(10 * scale)
        br = max(2, int(5 * scale))
        draw.ellipse((bx - br, by - br, bx + br, by + br), fill=(250, 214, 204))

    # Torso — filled shirt instead of a stick
    shoulder_y = y - int(120 * scale)
    hip_y = y - int(55 * scale)
    torso_w = int(22 * scale)
    draw.rounded_rectangle((x - torso_w, shoulder_y, x + torso_w, hip_y),
                           radius=max(2, int(10 * scale)),
                           fill=accent, outline=color,
                           width=max(3, int(4 * scale)))

    # Arms
    arm_w = max(4, int(9 * scale))
    if pose in ("holding", "shopping"):
        _rounded_line(draw, (x, shoulder_y),
                      (x + int(48 * scale), shoulder_y - int(22 * scale)), arm_w, color)
        _rounded_line(draw, (x, shoulder_y),
                      (x - int(44 * scale), shoulder_y + int(20 * scale)), arm_w, color)
    elif pose in ("pointing", "explaining"):
        _rounded_line(draw, (x, shoulder_y),
                      (x + int(52 * scale), shoulder_y - int(40 * scale)), arm_w, color)
        _rounded_line(draw, (x, shoulder_y),
                      (x - int(44 * scale), shoulder_y + int(22 * scale)), arm_w, color)
    elif pose == "thinking":
        _rounded_line(draw, (x, shoulder_y),
                      (x + int(36 * scale), shoulder_y - int(38 * scale)), arm_w, color)
        _rounded_line(draw, (x + int(36 * scale), shoulder_y - int(38 * scale)),
                      (x + int(18 * scale), shoulder_y - int(58 * scale)), arm_w, color)
        _rounded_line(draw, (x, shoulder_y),
                      (x - int(44 * scale), shoulder_y + int(22 * scale)), arm_w, color)
    elif pose == "sitting":
        _rounded_line(draw, (x, shoulder_y),
                      (x + int(46 * scale), shoulder_y + int(6 * scale)), arm_w, color)
        _rounded_line(draw, (x, shoulder_y),
                      (x - int(42 * scale), shoulder_y + int(6 * scale)), arm_w, color)
    else:  # standing
        _rounded_line(draw, (x, shoulder_y),
                      (x + int(44 * scale), shoulder_y + int(28 * scale)), arm_w, color)
        _rounded_line(draw, (x, shoulder_y),
                      (x - int(44 * scale), shoulder_y + int(28 * scale)), arm_w, color)

    # Legs
    leg_w = max(4, int(10 * scale))
    if pose == "sitting":
        _rounded_line(draw, (x, hip_y),
                      (x + int(44 * scale), hip_y + int(10 * scale)), leg_w, color)
        _rounded_line(draw, (x + int(44 * scale), hip_y + int(10 * scale)),
                      (x + int(44 * scale), y), leg_w, color)
        _rounded_line(draw, (x, hip_y),
                      (x - int(44 * scale), hip_y + int(10 * scale)), leg_w, color)
        _rounded_line(draw, (x - int(44 * scale), hip_y + int(10 * scale)),
                      (x - int(44 * scale), y), leg_w, color)
    else:
        _rounded_line(draw, (x, hip_y), (x - int(30 * scale), y), leg_w, color)
        _rounded_line(draw, (x, hip_y), (x + int(30 * scale), y), leg_w, color)


def _label(draw, xy, text, size=24, fill=INK):
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
    except OSError:
        font = ImageFont.load_default()
    draw.text(xy, text, font=font, fill=fill)


def _object(draw, name, cx, cy, s, accent):
    """Draw an object. Both dimensions AND stroke widths scale with `s`."""
    name = str(name).lower().replace(" ", "_")
    x, y = int(cx), int(cy)

    def sw(base):
        return max(1, int(round(base * s)))

    if name in {"phone", "smartphone", "mobile"}:
        w, h = int(72 * s), int(125 * s)
        draw.rounded_rectangle((x - w // 2, y - h // 2, x + w // 2, y + h // 2),
                               radius=int(10 * s), fill=(55, 63, 76),
                               outline=INK, width=sw(4))
        draw.rounded_rectangle((x - w // 2 + int(7 * s), y - h // 2 + int(9 * s),
                                x + w // 2 - int(7 * s), y + h // 2 - int(12 * s)),
                               radius=int(5 * s), fill=(188, 219, 222))
        draw.ellipse((x - sw(4), y + h // 2 - sw(8), x + sw(4), y + h // 2),
                     fill=(240, 240, 240))
    elif name in {"wallet", "purse"}:
        draw.rounded_rectangle((x - 65 * s, y - 42 * s, x + 65 * s, y + 42 * s),
                               radius=int(14 * s), fill=(135, 83, 58),
                               outline=INK, width=sw(5))
        draw.rounded_rectangle((x + 15 * s, y - 16 * s, x + 75 * s, y + 18 * s),
                               radius=int(8 * s), fill=(177, 117, 75),
                               outline=INK, width=sw(4))
    elif name in {"credit_card", "card", "bank_card"}:
        draw.rounded_rectangle((x - 78 * s, y - 48 * s, x + 78 * s, y + 48 * s),
                               radius=int(10 * s), fill=accent,
                               outline=INK, width=sw(5))
        draw.rectangle((x - 72 * s, y - 18 * s, x + 72 * s, y - 2 * s),
                       fill=(245, 235, 210))
        draw.rectangle((x - 52 * s, y + 20 * s, x - 8 * s, y + 27 * s),
                       fill=(245, 235, 210))
    elif name in {"coin", "coins", "money", "cash"}:
        for i in range(3):
            yy = y + i * int(14 * s)
            draw.ellipse((x - 45 * s, yy - 18 * s, x + 45 * s, yy + 18 * s),
                         fill=(242, 190, 65), outline=INK, width=sw(4))
    elif name in {"piggy_bank", "piggybank"}:
        draw.ellipse((x - 76 * s, y - 48 * s, x + 76 * s, y + 48 * s),
                     fill=(235, 143, 145), outline=INK, width=sw(5))
        draw.ellipse((x + 45 * s, y - 18 * s, x + 95 * s, y + 18 * s),
                     fill=(235, 143, 145), outline=INK, width=sw(5))
        draw.polygon([(x - 45 * s, y - 40 * s), (x - 25 * s, y - 85 * s),
                      (x + 2 * s, y - 42 * s)], fill=(235, 143, 145), outline=INK)
        draw.ellipse((x + 25 * s, y - 22 * s, x + 35 * s, y - 12 * s), fill=INK)
        draw.line((x - 12 * s, y - 48 * s, x + 20 * s, y - 48 * s),
                  fill=INK, width=sw(5))
    elif name in {"shopping_bag", "bag", "shopping"}:
        draw.polygon([(x - 55 * s, y - 35 * s), (x + 55 * s, y - 35 * s),
                      (x + 43 * s, y + 65 * s), (x - 43 * s, y + 65 * s)],
                     fill=accent, outline=INK)
        draw.arc((x - 30 * s, y - 78 * s, x + 30 * s, y + 5 * s),
                 180, 360, fill=INK, width=sw(6))
    elif name in {"house", "home"}:
        draw.rectangle((x - 65 * s, y - 15 * s, x + 65 * s, y + 70 * s),
                       fill=(224, 194, 151), outline=INK, width=sw(5))
        draw.polygon([(x - 82 * s, y - 15 * s), (x, y - 85 * s),
                      (x + 82 * s, y - 15 * s)], fill=accent, outline=INK)
        draw.rectangle((x - 15 * s, y + 25 * s, x + 18 * s, y + 70 * s),
                       fill=(125, 89, 65), outline=INK, width=sw(3))
    elif name in {"chart", "bar_chart", "graph"}:
        base = y + 58 * s
        draw.line((x - 90 * s, base, x + 90 * s, base), fill=INK, width=sw(5))
        for i, ht in enumerate((55, 95, 140)):
            xx = x - 65 * s + i * 58 * s
            draw.rectangle((xx, base - ht * s, xx + 35 * s, base),
                           fill=PALETTE[i], outline=INK, width=sw(3))
        draw.line((x - 75 * s, y - 5 * s, x - 5 * s, y - 55 * s,
                   x + 70 * s, y - 105 * s), fill=(55, 145, 105), width=sw(8))
    elif name in {"calculator", "receipt", "bill", "document"}:
        draw.rounded_rectangle((x - 55 * s, y - 80 * s, x + 55 * s, y + 80 * s),
                               radius=int(8 * s), fill=(255, 255, 250),
                               outline=INK, width=sw(5))
        for i in range(4):
            yy = y - 45 * s + i * 30 * s
            draw.line((x - 32 * s, yy, x + 32 * s, yy),
                      fill=(135, 145, 150), width=sw(4))
    elif name in {"clock", "time"}:
        draw.ellipse((x - 65 * s, y - 65 * s, x + 65 * s, y + 65 * s),
                     fill=(255, 255, 250), outline=INK, width=sw(6))
        draw.line((x, y, x, y - 40 * s), fill=INK, width=sw(6))
        draw.line((x, y, x + 34 * s, y + 18 * s), fill=INK, width=sw(6))
    elif name in {"laptop", "computer"}:
        draw.rounded_rectangle((x - 75 * s, y - 60 * s, x + 75 * s, y + 35 * s),
                               radius=int(8 * s), fill=(75, 88, 105),
                               outline=INK, width=sw(5))
        draw.rectangle((x - 62 * s, y - 48 * s, x + 62 * s, y + 22 * s),
                       fill=(190, 220, 224))
        draw.polygon([(x - 90 * s, y + 40 * s), (x + 90 * s, y + 40 * s),
                      (x + 70 * s, y + 58 * s), (x - 70 * s, y + 58 * s)],
                     fill=(150, 160, 170), outline=INK)
    elif name in {"car", "vehicle"}:
        draw.rounded_rectangle((x - 100 * s, y - 28 * s, x + 100 * s, y + 35 * s),
                               radius=int(22 * s), fill=accent,
                               outline=INK, width=sw(5))
        draw.polygon([(x - 55 * s, y - 28 * s), (x - 25 * s, y - 72 * s),
                      (x + 45 * s, y - 72 * s), (x + 78 * s, y - 28 * s)],
                     fill=(170, 210, 220), outline=INK)
        for wx in (x - 60 * s, x + 60 * s):
            draw.ellipse((wx - 18 * s, y + 18 * s, wx + 18 * s, y + 55 * s),
                         fill=(55, 60, 68), outline=INK, width=sw(3))
    elif name in {"stairs", "steps"}:
        for i in range(4):
            xx = x - 85 * s + i * 42 * s
            yy = y + 50 * s - i * 34 * s
            draw.rectangle((xx, yy, xx + 44 * s, y + 70 * s),
                           fill=PALETTE[i], outline=INK, width=sw(3))
    elif name in {"bank", "building", "office"}:
        draw.rectangle((x - 85 * s, y - 35 * s, x + 85 * s, y + 75 * s),
                       fill=(229, 224, 208), outline=INK, width=sw(5))
        draw.polygon([(x - 100 * s, y - 35 * s), (x, y - 95 * s),
                      (x + 100 * s, y - 35 * s)], fill=accent, outline=INK)
        for dx in (-48, 0, 48):
            draw.rectangle((x + dx * s - 12 * s, y - 15 * s,
                            x + dx * s + 12 * s, y + 45 * s),
                           fill=(170, 194, 200), outline=INK, width=sw(2))
    else:
        draw.rounded_rectangle((x - 55 * s, y - 42 * s, x + 55 * s, y + 42 * s),
                               radius=int(12 * s), fill=accent,
                               outline=INK, width=sw(5))


def draw_scene(visual, output_path, package_id="package", video_type="long",
               scene_id=1, size=(W, H)):
    rng = random.Random(_seed(package_id, video_type, scene_id))
    orig_w, orig_h = size
    w, h = orig_w * SUPERSAMPLE, orig_h * SUPERSAMPLE
    is_vertical = orig_h > orig_w

    accent = rng.choice(PALETTE)
    bg_name = str(visual.get("background", "plain")).lower()
    is_plain = bg_name in ("plain", "white", "studio")
    top = (252, 250, 244) if is_plain else (245, 240, 230)
    bottom = (238, 234, 224) if is_plain else (216, 208, 194)
    img = _vertical_gradient((w, h), top, bottom)
    d = ImageDraw.Draw(img)

    # Floor with tiles
    floor_y = int(h * 0.82)
    d.rectangle((0, floor_y, w, h), fill=(216, 208, 194))
    tile = max(60 * SUPERSAMPLE, w // 12)
    for tx in range(0, w + tile, tile):
        d.line((tx, floor_y, tx, h), fill=(200, 192, 180), width=SUPERSAMPLE)
    d.line((0, floor_y, w, floor_y), fill=(180, 172, 160), width=3 * SUPERSAMPLE)

    # Window for room-like backgrounds
    if bg_name in ("room", "home", "office", "desk", "store", "bank", "street"):
        ww = int(w * 0.22)
        wh = int(h * 0.34)
        wx, wy = int(w * 0.07), int(h * 0.11)
        d.rectangle((wx, wy, wx + ww, wy + wh), fill=(200, 225, 235),
                    outline=(120, 140, 150), width=5 * SUPERSAMPLE)
        d.line((wx + ww // 2, wy, wx + ww // 2, wy + wh),
               fill=(120, 140, 150), width=4 * SUPERSAMPLE)
        d.line((wx, wy + wh // 2, wx + ww, wy + wh // 2),
               fill=(120, 140, 150), width=4 * SUPERSAMPLE)

    # Character scale: relative to reference 1280x720 / 1080x1920 canvases
    if is_vertical:
        scale = min(w / 1080, h / 1920) * 3.2
    else:
        scale = min(w / 1280, h / 720) * 1.3
    person_x = int(w * 0.30)
    person_y = int(h * 0.84)

    objects = visual.get("objects", [])
    if isinstance(objects, str):
        objects = [objects]
    objects = [str(x) for x in objects][:4]

    # Pose keyword mapping (expanded to reduce "always standing" scenes)
    action = str(visual.get("action", "standing")).lower()
    if any(k in action for k in ("think", "wonder", "consider", "compare", "choose")):
        pose = "thinking"
    elif any(k in action for k in ("shop", "buy", "carry")):
        pose = "shopping"
    elif any(k in action for k in ("point", "show", "explain")):
        pose = "pointing"
    elif any(k in action for k in ("sit", "desk", "work", "write", "check")):
        pose = "sitting"
    elif any(k in action for k in ("hold", "pay", "save", "put", "take", "add", "look")):
        pose = "holding"
    else:
        pose = "standing"

    expression = str(visual.get("expression", "neutral"))
    character = str(visual.get("character", "stickman")).lower()
    show_person = (character not in ("none", "object_only", "no_character")
                   and visual.get("person", True))

    # Faint background dots (drawn behind everything)
    for _ in range(4):
        dx = rng.randint(int(w * 0.55), int(w * 0.92))
        dy = rng.randint(int(h * 0.10), int(h * 0.55))
        dr = rng.randint(5, 9) * SUPERSAMPLE
        d.ellipse((dx - dr, dy - dr, dx + dr, dy + dr), fill=accent)

    if show_person:
        _draw_stickman(d, person_x, person_y, scale, pose,
                       expression=expression, accent=accent)

    # Objects
    positions = ([(0.72, 0.42), (0.84, 0.56), (0.66, 0.66), (0.88, 0.34)]
                 if is_vertical else
                 [(0.70, 0.60), (0.84, 0.46), (0.63, 0.40), (0.87, 0.72)])
    rng.shuffle(positions)
    obj_scale = scale * 0.75
    for idx, name in enumerate(objects):
        px, py = positions[idx]
        _object(d, name, int(w * px), int(h * py), obj_scale,
                accent if idx % 2 == 0 else PALETTE[(idx + 1) % len(PALETTE)])

    # Optional metaphor arrows
    metaphor = str(visual.get("metaphor", "")).lower()
    if metaphor in {"growth", "increase", "rising"}:
        d.line((int(w * 0.55), int(h * 0.40), int(w * 0.68), int(h * 0.30),
                int(w * 0.78), int(h * 0.34), int(w * 0.91), int(h * 0.18)),
               fill=(55, 145, 105), width=12 * SUPERSAMPLE)
        d.polygon([(int(w * 0.91), int(h * 0.18)),
                   (int(w * 0.87), int(h * 0.19)),
                   (int(w * 0.90), int(h * 0.25))], fill=(55, 145, 105))
    elif metaphor in {"loss", "decline", "falling"}:
        d.line((int(w * 0.55), int(h * 0.25), int(w * 0.68), int(h * 0.35),
                int(w * 0.78), int(h * 0.32), int(w * 0.91), int(h * 0.52)),
               fill=(190, 80, 70), width=12 * SUPERSAMPLE)

    # Downsample for anti-aliasing
    final = img.resize((orig_w, orig_h), Image.LANCZOS)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    final.save(output_path, "JPEG", quality=92, optimize=True)
    return output_path
