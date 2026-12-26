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
from scipy import ndimage
from scipy.signal import fftconvolve

from . import limits

TEMPLATES = (("v2", 36), ("v2", 48), ("v2", 96), ("v1", 48), ("v1", 96))
FIT_SAME_SIZE = 2  # a listed size this close to the best match is kept
FIT_REACH = 5  # how far fit() looks around a box, in position and side length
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


# A 48 px star with a 96 px margin, measured on real Gemini outputs of these exact sizes (S60). The
# spot is taken as it is: searching a few pixels around it moved the match off the star on art.
MEASURED_SPOTS = {(1248, 832): 96, (1152, 864): 96, (1344, 756): 96}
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


def measured(rgba: np.ndarray) -> Mark | None:
    """The mark at the measured spot of this exact size, whatever it scores there. None for another
    size, or where the pixels are too dark to hold a star."""
    height, width = rgba.shape[:2]
    margin = MEASURED_SPOTS.get((width, height))
    if margin is None:
        return None
    x, y = width - margin - 48, height - margin - 48
    score = float(_ncc(_grey(rgba)[y:y + 48, x:x + 48], alpha_map("v2", 48))[0, 0])
    mark = Mark(x, y, 48, "v2", score, True)
    return mark if carries(rgba, mark) else None


def at_measured(rgba: np.ndarray, mark: Mark) -> bool:
    height, width = rgba.shape[:2]
    margin = MEASURED_SPOTS.get((width, height))
    return margin is not None and mark.box == [width - margin - 48, height - margin - 48, 48, 48]


def _edges(patch: np.ndarray, alpha: np.ndarray) -> float:
    """Mean brightness step across the outline of the star: positive where the inside is lighter."""
    ty, tx = np.gradient(alpha)
    steep = np.hypot(tx, ty)
    outline = steep > 0.02
    py, px = np.gradient(patch)
    step = (px * tx + py * ty)[outline] / steep[outline]
    return float(np.clip(step, -40.0, 40.0).mean())


def comes_off(rgba: np.ndarray, mark: Mark) -> bool:
    """Whether there is a lighter star outline there that undoing the blend makes weaker. Flat or
    unrelated art has none, and taking a star off it would burn a dark one in."""
    alpha = alpha_map(mark.profile, mark.size)
    box = np.s_[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size]
    before = _edges(_grey(rgba)[box], alpha)
    after = _edges(_grey(unblend(rgba, mark))[box], alpha)
    return before > limits.MARK_EDGE_STEP.value and abs(after) < before


def left_over(rgba: np.ndarray, mark: Mark) -> float:
    """How much the patch still correlates with the star, signed: high means a star is still there,
    below zero that more was taken off than was there."""
    patch = _grey(rgba)[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size]
    return float(_ncc(patch, alpha_map(mark.profile, mark.size))[0, 0])


def removal_checked(rgba: np.ndarray, restored: np.ndarray, mark: Mark, passes: int = 1) -> bool:
    """Whether a removal shows no sign of having gone wrong: nothing dug out, no further star that
    could be there, and no box a pixel off (or two smaller) leaving less behind.
    Signs only: a resized or re-compressed file can pass, so ask only for a file said to be untouched."""
    left = left_over(restored, mark)
    if left < -limits.MARK_LEFT.value:
        return False
    if carries(restored, mark) and (left > limits.MARK_LEFT.value or comes_off(restored, mark)):
        return False
    height, width = rgba.shape[:2]
    near = [(mark.x + dx, mark.y + dy, mark.size) for dy in (0, -1, 1) for dx in (0, -1, 1)]
    near.append((mark.x + 1, mark.y + 1, mark.size - 2))
    boxes = [Mark(x, y, side, mark.profile, 0.0, True) for x, y, side in near
             if 0 <= x <= width - side and 0 <= y <= height - side]
    return _calmest(rgba, boxes, passes).box == mark.box


def too_dark(rgba: np.ndarray, mark: Mark, times: int = 1) -> float:
    """Share of the star's pixels that are too dark to hold that many stars. Blending white at alpha a
    leaves no channel below a*255, so a patch that is darker there cannot have them on it."""
    alpha = alpha_map(mark.profile, mark.size)
    inside = alpha > float(limits.MARK_FLOOR_ALPHA.value)
    floor = (1.0 - (1.0 - alpha[inside]) ** times) * 255.0 - limits.MARK_FLOOR_SLACK.value
    low = rgba[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size, :3].min(axis=2)[inside]
    return float((low < floor).mean())


def carries(rgba: np.ndarray, mark: Mark, times: int = 1) -> bool:
    return too_dark(rgba, mark, times) <= limits.MARK_FLOOR_SHARE.value


def remove(rgba: np.ndarray, mark: Mark, recorded: int = 1) -> tuple[np.ndarray, int]:
    """Undo the blend once, or more often when the file's own record counts more marks: an output made
    from an earlier output can carry both. The earlier star may also have been redrawn away, so only
    counts the pixels can hold are tried, and of those the one leaving the least star-like patch."""
    tries = {1: unblend(rgba, mark)}
    for times in range(2, min(recorded, int(limits.MARK_PASSES.value)) + 1):
        if not carries(rgba, mark, times):
            break
        tries[times] = unblend(tries[times - 1], mark)
    passes = min(tries, key=lambda times: abs(left_over(tries[times], mark)))
    return tries[passes], passes


def remove_trusted(rgba: np.ndarray, mark: Mark) -> tuple[np.ndarray, int]:
    """Without a record the number of stars is unknown. Undo another only while the result so far can
    still hold one and still has an outline that lifts off: choosing by how star-like the patch looks
    takes a second star off star-shaped art and burns a dark one into it."""
    out, passes = unblend(rgba, mark), 1
    while passes < int(limits.MARK_PASSES.value) and carries(out, mark) and comes_off(out, mark):
        out, passes = unblend(out, mark), passes + 1
    return out, passes


def find(rgba: np.ndarray) -> Mark | None:
    """A mark at a position the Gemini app is reported to use (S25, S53, S55, S60). This one may warn."""
    height, width = rgba.shape[:2]
    grey = _grey(rgba)
    spots = expected_positions(width, height)
    exact = measured(rgba)
    if exact is not None and exact.score < limits.MARK_SCORE.value:
        exact = None
    if exact is not None:  # the scaled guesses that lie on the measured spot would only shift it
        spots = [s for s in spots if abs(s[2] - exact.x) >= 48 or abs(s[3] - exact.y) >= 48]
    best = _best_at(grey, spots, limits.MARK_SCORE.value)
    if exact is not None and (best is None or exact.score >= best.score):
        best = exact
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


def colour_score(rgba: np.ndarray, mark: Mark) -> float:
    """The match on the colour that separates a white star from what lies under it, instead of grey.
    A white overlay adds alpha * (white - background), and the matched filter for a known signal in
    correlated clutter weights the channels by K^-1 b (S66). On cream or sand the grey step is small
    while blue moves a lot, and texture that moves all channels together cancels out."""
    box = np.s_[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size]
    weights = _colour_weights(rgba[box])
    if weights is None:
        return 0.0
    plane = (rgba[box][..., :3].astype(np.float32) @ weights).astype(np.float32)
    return float(_ncc(plane, alpha_map(mark.profile, mark.size))[0, 0])


def _colour_weights(window: np.ndarray) -> np.ndarray | None:
    """K^-1 (white - mean colour) over the opaque pixels, scaled so the plane stays in grey levels."""
    pixels = window[..., :3][window[..., 3] >= limits.OPAQUE_ALPHA.value].astype(np.float64)
    if len(pixels) < window.shape[0] * window.shape[1] // 2:  # mostly see-through: nothing to weigh
        return None
    cov = np.cov(pixels, rowvar=False) + np.eye(3) * limits.MARK_COLOUR_NOISE.value
    weights = np.linalg.solve(cov, 255.0 - pixels.mean(axis=0))
    total = np.abs(weights).sum()
    return None if total <= 0 else (weights / total).astype(np.float32)


def _colour_near(rgba: np.ndarray, profile: str, size: int, x: int, y: int, reach: int) -> Mark | None:
    """Best colour match within reach pixels of (x, y), weighted by the window at (x, y)."""
    height, width = rgba.shape[:2]
    if x < 0 or y < 0 or x + size > width or y + size > height:
        return None
    weights = _colour_weights(rgba[y:y + size, x:x + size])
    if weights is None:
        return None
    x0, y0 = max(0, x - reach), max(0, y - reach)
    plane = (rgba[y0:y + size + reach, x0:x + size + reach, :3].astype(np.float32) @ weights).astype(np.float32)
    scores = _ncc(plane, alpha_map(profile, size))
    row, col = np.unravel_index(int(np.argmax(scores)), scores.shape)
    col, row = int(x0 + col), int(y0 + row)
    # the weights came from the window at (x, y): settle the last pixel with each window's own
    near = [Mark(c, r, size, profile, 0.0, True) for r in range(row - 1, row + 2) for c in range(col - 1, col + 2)
            if reach and 0 <= c <= width - size and 0 <= r <= height - size] or [Mark(col, row, size, profile, 0.0, True)]
    for at in near:
        at.score = colour_score(rgba, at)
    return max(near, key=lambda at: at.score)


def _unblends_clean(rgba: np.ndarray, mark: Mark) -> bool:
    """Taking one star off leaves next to nothing star-like. A shape in the art stays or turns dark."""
    return carries(rgba, mark) and abs(colour_score(unblend(rgba, mark), mark)) <= limits.MARK_LEFT.value


def _steps(plane: np.ndarray) -> np.ndarray:
    return np.hypot(ndimage.sobel(plane, 0), ndimage.sobel(plane, 1)).astype(np.float32)


def fit(rgba: np.ndarray, mark: Mark, listed: bool = False) -> Mark:
    """The size and place near a match where the star's shape and its edges agree best (the two
    weights are GeminiWatermarkTool's, S69). Taking a star off at the wrong size leaves its rim, and a
    resized picture need not have 36, 48 or 96. The box given is left unless removing the new one
    leaves fewer edges behind. listed: the size comes from the table of known spots, so a match only a
    pixel or two smaller or larger is taken for the art's doing and only the place is moved."""
    first = _by_size(rgba, mark)
    if not first:
        return mark
    best = max(first, key=lambda pair: pair[0])[1]
    found = first + _by_size(rgba, best)  # again from there: a start at the edge of reach arrives
    best = max(found, key=lambda pair: pair[0])[1]
    if listed and abs(best.size - mark.size) <= FIT_SAME_SIZE:
        same = [pair for pair in found if pair[1].size == mark.size]
        best = max(same, key=lambda pair: pair[0])[1] if same else mark
    return _calmer(rgba, mark, best)


def _by_size(rgba: np.ndarray, mark: Mark) -> list[tuple[float, Mark]]:
    """For each side length near the mark's, the best place for it and how good that is."""
    height, width = rgba.shape[:2]
    shape_weight, edge_weight = limits.MARK_SHAPE_WEIGHT.value, limits.MARK_EDGE_WEIGHT.value
    found = []
    for side in range(max(16, mark.size - FIT_REACH), mark.size + FIT_REACH + 1):
        x, y = mark.x + (mark.size - side) // 2, mark.y + (mark.size - side) // 2
        x, y = min(max(x, 0), width - side), min(max(y, 0), height - side)
        weights = _colour_weights(rgba[y:y + side, x:x + side]) if x >= 0 and y >= 0 else None
        if weights is None:
            continue
        x0, y0 = max(0, x - FIT_REACH), max(0, y - FIT_REACH)
        plane = (rgba[y0:y + side + FIT_REACH, x0:x + side + FIT_REACH, :3].astype(np.float32) @ weights).astype(np.float32)
        alpha = alpha_map(mark.profile, side)
        value = shape_weight * _ncc(plane, alpha) + edge_weight * _ncc(_steps(plane), _steps(alpha))
        row, col = np.unravel_index(int(np.argmax(value)), value.shape)
        found.append((float(value[row, col]),
                      Mark(int(x0 + col), int(y0 + row), side, mark.profile, mark.score, mark.expected_position)))
    return found


def _calmest(rgba: np.ndarray, marks: list[Mark], passes: int = 1) -> Mark:
    """The box whose removal leaves the fewest edges behind: the right one takes the star's outline
    away, a wrong one leaves a rim or digs a dark one. The first of equals is kept."""
    pad = 3
    left, top = max(min(m.x for m in marks) - pad, 0), max(min(m.y for m in marks) - pad, 0)
    crop = rgba[top:max(m.y + m.size for m in marks) + pad, left:max(m.x + m.size for m in marks) + pad]

    def edges(mark: Mark) -> float:
        out = crop
        for _ in range(passes):
            out = unblend(out, Mark(mark.x - left, mark.y - top, mark.size, mark.profile, 0.0, False))
        colour = out[..., :3].astype(np.float32)
        return float(np.abs(np.diff(colour, axis=0)).sum() + np.abs(np.diff(colour, axis=1)).sum())

    return min(marks, key=edges)


def _calmer(rgba: np.ndarray, given: Mark, other: Mark) -> Mark:
    return given if given.box == other.box else _calmest(rgba, [given, other])


def find_colour(rgba: np.ndarray) -> Mark | None:
    """A star that grey matching misses, only where a star is expected. Its score is the colour one."""
    height, width = rgba.shape[:2]
    margin = MEASURED_SPOTS.get((width, height))
    if margin is not None:
        spots, reach = [("v2", 48, width - margin - 48, height - margin - 48)], 0
    else:
        spots, reach = expected_positions(width, height), 3
        if (width, height) in MEDIUM_MARGINS:
            spots += _at_corner([("v2", 48, MEDIUM_MARGINS[width, height])], width, height)
    found = [m for m in (_colour_near(rgba, *spot, reach) for spot in spots)
             if m is not None and m.score >= limits.MARK_COLOUR.value]
    if margin is None:  # the size of a spot nobody measured is a guess
        found = [fit(rgba, m) for m in found]
        for m in found:
            m.score = colour_score(rgba, m)
    found = [m for m in found if _unblends_clean(rgba, m)]
    return max(found, key=lambda m: m.score, default=None)


def at_given(rgba: np.ndarray, x: int, y: int, size: int) -> Mark | None:
    """The star the user points at, for a resized or cropped picture where no spot is expected. Sizes
    and places close to what was said are searched (as GeminiWatermarkTool --snap does, S67), and it is
    taken only if it matches and comes off clean; otherwise None. The newer v2 look comes first: on
    two stacked v2 stars the v1 shape also matches but takes off too little."""
    height, width = rgba.shape[:2]
    if x < 0 or y < 0 or x + size > width or y + size > height:
        return None
    for profile in ("v2", "v1"):
        best = fit(rgba, Mark(x, y, size, profile, 0.0, False))
        best.score = colour_score(rgba, best)
        if best.score < limits.MARK_SNAP.value or not carries(rgba, best):
            continue
        out, _ = remove_trusted(rgba, best)
        if abs(colour_score(out, best)) <= limits.MARK_LEFT.value:
            return best
    return None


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
