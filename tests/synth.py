"""Synthetic sheets only: no generated or third-party art is kept in this repository."""

import io

import numpy as np
from PIL import Image, ImageDraw

from natjang import watermark

GREEN = (0, 255, 0)
MAGENTA = (255, 0, 255)
SS = 4  # supersampling for soft edges

NEAR, FAR = (150, 90, 50), (60, 35, 20)


def character(lead, size=256, *, dx=0, dy=0, lift=0, near=NEAR, far=FAR, body=(60, 90, 180)):
    """lead +1: near leg forward, -1: far leg forward, 0: passing. Feet stand on y = 0.82 * size."""
    k = size * SS / 256
    image = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(x0, y0, x1, y1):
        return [(x0 + dx) * k, (y0 + dy) * k, (x1 + dx) * k, (y1 + dy) * k]

    ground, cx = 210, 128
    top = 60 - lift
    hip = top + 100
    for sign, colour in ((-1, far), (1, near)):
        foot = cx + sign * lead * 34 if lead else cx + sign * 5
        end = ground if lead or sign > 0 else ground - 16
        draw.line(box(cx, hip, foot, end - 7), fill=colour + (255,), width=int(15 * k))
        draw.ellipse(box(foot - 11, end - 14, foot + 11, end), fill=colour + (255,))
    draw.rectangle(box(cx - 24, top + 48, cx + 24, hip), fill=body + (255,))
    draw.ellipse(box(cx - 28, top, cx + 28, top + 56), fill=(230, 180, 140, 255))
    arm = lead * 20
    draw.line(box(cx, top + 62, cx + arm, top + 104), fill=(230, 180, 140, 255), width=int(11 * k))
    return image.resize((size, size), Image.LANCZOS)


def walk_cycle(size=256, **kwargs):
    """Contact-first: contact, passing, other contact, passing."""
    return [character(1, size, **kwargs), character(0, size, lift=4, **kwargs),
            character(-1, size, **kwargs), character(0, size, lift=4, near=kwargs.get("far", FAR),
                                                     far=kwargs.get("near", NEAR),
                                                     **{k: v for k, v in kwargs.items() if k not in ("near", "far")})]


def sheet(rows, background=GREEN, size=256):
    """rows: list of lists of RGBA cells (None = empty). background None keeps transparency."""
    cols = max(len(r) for r in rows)
    image = Image.new("RGBA", (cols * size, len(rows) * size),
                      (0, 0, 0, 0) if background is None else background + (255,))
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            if cell is not None:
                image.alpha_composite(cell, (c * size, r * size))
    return image


def add_mark(image, profile="v1", size=48, x=None, y=None):
    """Blend the captured star the way the reported model does: a*255 + (1-a)*original."""
    if x is None:
        _, size, x, y = next(p for p in watermark.expected_positions(*image.size) if p[0] == profile)
    pixels = np.array(image.convert("RGBA")).astype(np.float32)
    alpha = watermark.alpha_map(profile, size)[..., None]
    patch = pixels[y:y + size, x:x + size, :3]
    pixels[y:y + size, x:x + size, :3] = np.round(alpha * 255 + (1 - alpha) * patch)
    return Image.fromarray(pixels.astype(np.uint8), "RGBA"), (x, y, size)


def save(image, path, **kwargs):
    if str(path).lower().endswith((".jpg", ".jpeg")):
        image = image.convert("RGB")
    image.save(path, **kwargs)
    return path


def png_bytes(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
