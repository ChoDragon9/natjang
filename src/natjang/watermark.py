"""Find the visible 4-point Gemini mark and, on request, undo its blend.

The mark captures in assets/ and the blend model
``seen = a * 255 + (1 - a) * original`` come from GeminiWatermarkTool
(https://github.com/allenk/GeminiWatermarkTool), MIT License,
Copyright (c) 2024 AllenK. See THIRD_PARTY_NOTICES.md.

This only concerns the visible star. Invisible marks such as SynthID stay.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

import numpy as np
from PIL import Image
from scipy.signal import fftconvolve

from . import limits

TEMPLATES = (("v2", 36), ("v2", 48), ("v2", 96), ("v1", 48), ("v1", 96))
NOISE_ALPHA = 6 / 255  # capture noise floor: median of the captures is 2..4


@dataclass
class Mark:
    x: int
    y: int
    size: int
    profile: str
    score: float
    expected_position: bool

    @property
    def box(self) -> list[int]:
        return [self.x, self.y, self.size, self.size]


@lru_cache(maxsize=None)
def alpha_map(profile: str, size: int) -> np.ndarray:
    native = 36 if (profile, size) == ("v2", 36) else (96 if size > 48 else (48 if profile == "v1" else 96))
    name = f"mark_{profile}_{native}.png"
    with resources.files("natjang").joinpath("assets", name).open("rb") as handle:
        image = Image.open(handle).convert("RGB")
    if image.width != size:
        image = image.resize((size, size), Image.BOX)
    alpha = np.asarray(image).max(axis=2).astype(np.float32) / 255.0
    alpha[alpha <= NOISE_ALPHA] = 0.0
    alpha.setflags(write=False)
    return alpha


# A 48 px star of the v2 look, by exact image size: margin to the right and bottom edges (S55).
# Only these sizes are confirmed there, so only these can raise a warning on their own.
MEDIUM_MARGINS = {
    (2048, 2048): 96, (2400, 1792): 96,  # v1.0.41
    (2752, 1536): 89,                    # v1.0.42
    (768, 1376): 73, (1376, 768): 73,    # v1.0.46, v1.0.47
}


def expected_positions(width: int, height: int) -> list[tuple[str, int, int, int]]:
    """(profile, size, x, y) where the Gemini app is reported to put the mark (S25, S53, S55)."""
    large = width > 1024 and height > 1024
    spots = []
    if large:
        spots += [("v2", 96, 192), ("v1", 96, 64)]
    else:
        spots += [("v1", 48, 32)]
        scale = max(width, height) / 2752
        size = 36 if round(96 * scale) <= 40 else 48
        spots += [("v2", size, round(192 * scale))]
    return _at_corner(spots, width, height)


def _at_corner(spots: list[tuple[str, int, int]], width: int, height: int) -> list[tuple[str, int, int, int]]:
    return [(p, s, width - m - s, height - m - s) for p, s, m in spots if width - m - s >= 0 and height - m - s >= 0]


def _ncc(region: np.ndarray, template: np.ndarray) -> np.ndarray:
    """Normalised cross-correlation of the template at every position inside region."""
    t = template - template.mean()
    n = t.size
    ones = np.ones_like(t)
    numerator = fftconvolve(region, t[::-1, ::-1], mode="valid")
    total = fftconvolve(region, ones, mode="valid")
    squares = fftconvolve(region * region, ones, mode="valid")
    variance = np.maximum(squares - total * total / n, 0.0)
    denominator = np.sqrt(variance * float((t * t).sum()))
    # flat regions (variance below 1 grey level^2 per pixel) match nothing
    return np.where(variance > n, numerator / np.maximum(denominator, 1e-9), 0.0)


def _grey(rgba: np.ndarray) -> np.ndarray:
    weight = rgba[..., 3:].astype(np.float32) / 255.0
    return (rgba[..., :3].astype(np.float32) * weight).mean(axis=2)


def _best_at(grey: np.ndarray, spots: list[tuple[str, int, int, int]], floor: float) -> Mark | None:
    best: Mark | None = None
    for profile, size, x, y in spots:
        y0, x0 = max(0, y - 3), max(0, x - 3)
        region = grey[y0:y + size + 3, x0:x + size + 3]
        if min(region.shape) < size:
            continue
        scores = _ncc(region, alpha_map(profile, size))
        row, col = np.unravel_index(int(np.argmax(scores)), scores.shape)
        score, at_x, at_y = float(scores[row, col]), int(x0 + col), int(y0 + row)
        if score < limits.MARK_SNAP.value:
            # art under the mark can pull a weak match off: trust the reported position instead
            score, at_x, at_y = float(scores[y - y0, x - x0]), x, y
        if score >= floor and (best is None or score > best.score):
            best = Mark(at_x, at_y, size, profile, score, True)
    return best


def find(rgba: np.ndarray) -> Mark | None:
    """A mark at a position the Gemini app is reported to use (S25, S53, S55). This one may warn."""
    height, width = rgba.shape[:2]
    grey = _grey(rgba)
    best = _best_at(grey, expected_positions(width, height), limits.MARK_SCORE.value)
    if (width, height) in MEDIUM_MARGINS:
        # an added spot must reach the higher confidence: real stars there score near 1, shapes do not
        spot = _at_corner([("v2", 48, MEDIUM_MARGINS[width, height])], width, height)
        added = _best_at(grey, spot, limits.MARK_SNAP.value)
        if added is not None and (best is None or added.score > best.score):
            best = added
    if best is not None and width > 1024 and height > 1024:
        # A 48 px star with a 96 or 89 px margin sits inside the 96 px box and reads there as a weak
        # 96 px one, and each of the two reads at the other's spot too. Name the better fit, whatever
        # the image size. Something was found already, so this never adds a warning.
        inside = _at_corner([("v2", 48, 96), ("v2", 48, 89)], width, height)
        best = _best_at(grey, inside, best.score) or best
    return best


def find_elsewhere(rgba: np.ndarray) -> Mark | None:
    """Best star-like shape anywhere in the bottom-right part. No sourced score limit exists
    for a free search, so this is reported only: it never warns and is never removed."""
    height, width = rgba.shape[:2]
    window = int(min(max(width, height) * 0.25, 640))
    left, top = max(0, width - window), max(0, height - window)
    region = _grey(rgba)[top:, left:]
    best: Mark | None = None
    for profile, size in TEMPLATES:
        if min(region.shape) < size:
            continue
        scores = _ncc(region, alpha_map(profile, size))
        row, col = np.unravel_index(int(np.argmax(scores)), scores.shape)
        score = float(scores[row, col])
        if score >= limits.MARK_CANDIDATE.value and (best is None or score > best.score):
            best = Mark(int(left + col), int(top + row), size, profile, score, False)
    return best


def footprint(mark: Mark, shape: tuple[int, int]) -> np.ndarray:
    """Pixels the mark touches."""
    mask = np.zeros(shape, bool)
    alpha = alpha_map(mark.profile, mark.size)
    mask[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size] = alpha > 0
    return mask


def unblend(rgba: np.ndarray, mark: Mark) -> np.ndarray:
    """original = (seen - a*255) / (1 - a). Exact only on an untouched original (S25, S45)."""
    out = rgba.copy()
    alpha = np.minimum(alpha_map(mark.profile, mark.size), 0.99)[..., None]
    patch = out[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size, :3].astype(np.float32)
    restored = (patch - alpha * 255.0) / (1.0 - alpha)
    out[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size, :3] = np.clip(np.round(restored), 0, 255)
    return out
