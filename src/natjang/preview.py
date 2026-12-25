"""strip.png (what to judge by) and per-row GIFs (motion feel only, S51)."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw

BACK = (128, 128, 128)


def _on_grey(cell: np.ndarray) -> Image.Image:
    image = Image.new("RGBA", (cell.shape[1], cell.shape[0]), BACK + (255,))
    image.alpha_composite(Image.fromarray(cell))
    return image.convert("RGB")


def strip(cells: dict, cols: int, rows: int, size: tuple[int, int], anchor: tuple[float, float]) -> bytes:
    """Every frame with its cell border and ground/anchor lines; empty cells are crossed out."""
    w, h = size
    sheet = Image.new("RGB", (cols * w, rows * h), BACK)
    draw = ImageDraw.Draw(sheet)
    for r in range(rows):
        for c in range(cols):
            x, y = c * w, r * h
            if (r, c) in cells:
                sheet.paste(_on_grey(cells[(r, c)]), (x, y))
                draw.line([x, y + anchor[1], x + w, y + anchor[1]], fill=(255, 220, 0))
                draw.line([x + anchor[0], y + anchor[1] - 6, x + anchor[0], y + anchor[1] + 6], fill=(255, 220, 0))
            else:
                draw.line([x, y, x + w, y + h], fill=(220, 40, 40), width=3)
                draw.line([x + w, y, x, y + h], fill=(220, 40, 40), width=3)
            draw.rectangle([x, y, x + w - 1, y + h - 1], outline=(90, 90, 90))
    buffer = io.BytesIO()
    sheet.save(buffer, "PNG")
    return buffer.getvalue()


def gif(frames: list[np.ndarray], fps: float) -> tuple[bytes, int]:
    """Return the GIF and how many frames it really holds (identical neighbours get merged)."""
    images = [_on_grey(frame) for frame in frames]
    buffer = io.BytesIO()
    images[0].save(buffer, "GIF", save_all=True, append_images=images[1:],
                   duration=round(1000 / fps / 10) * 10, loop=0, disposal=2)
    data = buffer.getvalue()
    return data, getattr(Image.open(io.BytesIO(data)), "n_frames", 1)
