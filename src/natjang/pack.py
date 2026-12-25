"""Assemble the output sheet and encode it as WebP."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image

from . import limits
from .report import finding

PRESETS = {  # name: (default, lowest, highest) cell size in px, from the plan
    "icon": (128, 128, 256),
    "char": (256, 256, 256),
    "tile": (256, 256, 256),
    "boss": (384, 256, 384),
}
Q_RANGE = (82, 86)


def out_cell(cell: tuple[int, int], long_side: int) -> tuple[int, int]:
    """Keep the source cell's aspect; the longer side gets the preset size."""
    scale = long_side / max(cell)
    return max(1, round(cell[0] * scale)), max(1, round(cell[1] * scale))


def assemble(cells: dict, cols: int, rows: int, size: tuple[int, int]) -> np.ndarray:
    sheet = np.zeros((rows * size[1], cols * size[0], 4), np.uint8)
    for (r, c), cell in cells.items():
        sheet[r * size[1]:(r + 1) * size[1], c * size[0]:(c + 1) * size[0]] = cell
    return sheet


def size_findings(width: int, height: int) -> list[dict]:
    side = max(width, height)
    if side > limits.WEBP_MAX_SIDE.value:
        return [finding("webp_too_large", f"한 변 {side}px는 WebP 한계를 넘습니다.", level="fail", value=side,
                        limit=limits.WEBP_MAX_SIDE, next_action="시트를 나누거나 작은 프리셋을 쓰세요.")]
    if side > limits.TEXTURE_WARN_SIDE.value:
        return [finding("texture_large", f"한 변 {side}px는 일부 기기의 텍스처 한계를 넘습니다.", value=side,
                        limit=limits.TEXTURE_WARN_SIDE, next_action="시트를 나누는 것을 검토하세요.")]
    return []


def encode(sheet: np.ndarray, quality: int, lossless: bool) -> tuple[bytes, dict]:
    buffer = io.BytesIO()
    image = Image.fromarray(sheet)
    if lossless:
        image.save(buffer, "WEBP", lossless=True, exact=True, method=4)
    else:
        image.save(buffer, "WEBP", quality=quality, method=4)
    data = buffer.getvalue()
    decoded = np.array(Image.open(io.BytesIO(data)).convert("RGBA"))
    clear = decoded[..., 3] == 0
    stats = {
        "lossless": lossless,
        "quality": None if lossless else quality,
        "alpha0_rgb_nonzero": int((decoded[..., :3][clear] != 0).any(axis=1).sum()),
        "edge_error": _edge_error(sheet, decoded),
    }
    return data, stats


def _edge_error(before: np.ndarray, after: np.ndarray) -> float:
    """Mean colour error of soft edge pixels composited on black, grey and white. Reported only."""
    edge = (before[..., 3] > 0) & (before[..., 3] < 255)
    if not edge.any():
        return 0.0
    errors = []
    for back in (0.0, 128.0, 255.0):
        composite = []
        for image in (before, after):
            a = image[..., 3][edge].astype(np.float32)[:, None] / 255.0
            composite.append(image[..., :3][edge].astype(np.float32) * a + back * (1 - a))
        errors.append(float(np.abs(composite[0] - composite[1]).mean()))
    return round(max(errors), 3)


def memory_report(width: int, height: int) -> dict:
    """Decoded size of one sheet texture (S20, S22); mipmaps add about a third."""
    base = width * height * 4
    return {"decoded_ram_bytes": base, "decoded_ram_with_mipmaps_bytes": base * 4 // 3}
