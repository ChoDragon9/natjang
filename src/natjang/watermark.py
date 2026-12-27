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

# Gemini's large outputs (S53 size catalog). A copy scaled down from one keeps its star in proportion.
LARGE_OUTPUTS = ((2048, 2048), (1696, 2528), (2528, 1696), (1792, 2400), (2400, 1792), (1856, 2304), (2304, 1856),
                 (1536, 2752), (2752, 1536), (2816, 1536), (3168, 1344))
# the smaller outputs as they come (S53): these are not scaled-down copies
SMALL_OUTPUTS = frozenset({(1024, 1024), (848, 1264), (1264, 848), (896, 1200), (1200, 896), (928, 1152), (1152, 928),
                           (768, 1376), (1376, 768), (1408, 768), (1584, 672), (832, 1248), (1248, 832), (864, 1184),
                           (1184, 864), (896, 1152), (1152, 896), (768, 1344), (1344, 768), (1536, 672), (1152, 864),
                           (1344, 756)})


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


def _leaves_no_star(out: np.ndarray, mark: Mark) -> bool:
    """Whether taking the star off left nothing star-like behind. On white cloth or cream art the
    colour match has a floor of its own (folds and shading follow the star's shape: 0.30~0.46 on the
    other frames of a sheet, S78), so the absolute colour residual says nothing there. The outline step
    left over the model's does: about 0 after a clean removal, about 1 with one star still there."""
    if abs(colour_score(out, mark)) <= limits.MARK_LEFT.value:
        return True
    return limits.MARK_MOVED_DUG.value <= strength(out, mark) <= limits.MARK_RESIZED_LEFT.value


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


# the moved-star measure: outline pixels of the alpha map, the step each colour must make there as a
# multiple of what a white overlay would make, and the colour headroom a channel needs to be asked
_OUTLINE = 0.025
_STEP_SHARE = (0.5, 1.6)
_HEADROOM = 30.0


def _art(rgba: np.ndarray, key: np.ndarray | None) -> np.ndarray:
    """Pixels that can still hold a star: opaque, and not the key colour a cut background was filled with."""
    art = rgba[..., 3] >= limits.OPAQUE_ALPHA.value
    if key is None:
        return art
    return art & (np.linalg.norm(rgba[..., :3].astype(np.float32) - key, axis=2) > limits.KEY_TOLERANCE.value)


def _outline_share(rgba: np.ndarray, key: np.ndarray | None, x0: int, y0: int,
                   reach: int, profile: str = "v2", size: int = 48) -> tuple[np.ndarray, np.ndarray]:
    """For every place within reach of (x0, y0): the share of a star's outline on art where all
    colours step up as a white overlay would make them, less the share doing the opposite, and the
    share of the outline that is on art."""
    edge = 2
    left, top = x0 - reach - edge, y0 - reach - edge
    if left < 0 or top < 0 or y0 + size + reach + edge > rgba.shape[0] or x0 + size + reach + edge > rgba.shape[1]:
        return np.full((2 * reach + 1,) * 2, -1.0), np.zeros((2 * reach + 1,) * 2)
    window = rgba[top:y0 + size + reach + edge, left:x0 + size + reach + edge]
    art = ndimage.binary_erosion(_art(window, key))
    rgb = window[..., :3].astype(np.float32)
    slopes = [np.gradient(rgb[..., c]) for c in range(3)]
    alpha = alpha_map(profile, size)
    ay, ax = np.gradient(alpha)
    outline = np.argwhere(np.hypot(ax, ay) > _OUTLINE * 48 / size)
    side = 2 * reach + 1
    seen = np.zeros((side, side), np.int32)
    balance = np.zeros((side, side), np.int32)
    low, high = _STEP_SHARE
    for j, i in outline:
        at = np.s_[j + edge:j + edge + side, i + edge:i + edge + side]
        a, tx, ty = alpha[j, i], ax[j, i], ay[j, i]
        up = np.ones((side, side), bool)
        down = np.ones((side, side), bool)
        asked = np.zeros((side, side), bool)
        for c in range(3):
            headroom = 255.0 - np.clip((rgb[..., c][at] - 255.0 * a) / (1.0 - a), 0.0, 255.0)
            on = headroom > _HEADROOM
            step = slopes[c][1][at] * tx + slopes[c][0][at] * ty
            unit = (tx * tx + ty * ty) * np.maximum(headroom, _HEADROOM)
            up &= ~on | ((step > low * unit) & (step < high * unit))
            down &= ~on | ((step < -low * unit) & (step > -high * unit))
            asked |= on
        visible = art[at] & asked
        seen += visible
        balance += up & visible
        balance -= down & visible
    return balance / np.maximum(seen, 1), seen / len(outline)


def _settle(rgba: np.ndarray, found: Mark, spot: Mark) -> Mark:
    """The place within a pixel of the found one (or the measured spot, when that close) from which
    taking the star off leaves the fewest edges: two stars on one place can read a pixel off."""
    height, width = rgba.shape[:2]
    places = [found] + [Mark(found.x + dx, found.y + dy, 48, "v2", found.score, False)
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy]
    places = [m for m in places if 0 <= m.x <= width - 48 and 0 <= m.y <= height - 48]
    if max(abs(found.x - spot.x), abs(found.y - spot.y)) <= 2:
        places = [spot] + [m for m in places if m.box != spot.box]
    pad = 3
    left, top = max(min(m.x for m in places) - pad, 0), max(min(m.y for m in places) - pad, 0)
    crop = rgba[top:max(m.y for m in places) + 48 + pad, left:max(m.x for m in places) + 48 + pad]

    # only along the outlines the candidates have, where a right removal leaves nothing
    ay, ax = np.gradient(alpha_map("v2", 48))
    outline = ndimage.binary_dilation(np.hypot(ax, ay) > _OUTLINE)
    band = np.zeros(crop.shape[:2], bool)
    for m in places:
        band[m.y - top:m.y - top + 48, m.x - left:m.x - left + 48] |= outline

    def edges(mark: Mark) -> float:
        out = unblend(crop, Mark(mark.x - left, mark.y - top, 48, "v2", 0.0, False))
        dy, dx = np.gradient(out[..., :3].astype(np.float32), axis=(0, 1))
        # capped, so that the art's own strong lines do not decide
        return float(np.minimum(np.hypot(dx, dy), 30.0)[band].sum())

    calmest = min(places, key=edges)
    # the measured spot keeps a near tie: a star really a pixel off leaves clearly more edges there
    if places[0].box == spot.box and edges(spot) <= edges(calmest) * limits.MARK_SPOT_TIE.value:
        return spot
    return calmest


def find_moved(rgba: np.ndarray, key: np.ndarray | None) -> Mark | None:
    """A 48 px star that was carried away from its measured spot, or partly cut off, when the cells
    of a finished sheet were keyed again and lined up (S72). Looked for only on a measured size.

    Template matching fails here: the figure's own outlines outweigh the star. A white overlay has a
    property the art lacks. At each pixel of its outline, every colour steps up by the outline's alpha
    step times that colour's distance from white. The score is the share of outline pixels on art
    where all colours do so, less the share doing the opposite. Where that share is too small to read
    (two stars stacked on one place step by about twice the band it takes), the star's shape is looked
    for by its colours instead (_moved_by_colour)."""
    height, width = rgba.shape[:2]
    margin = MEASURED_SPOTS.get((width, height))
    if margin is None:
        return None
    reach = int(limits.MARK_MOVED_REACH.value)
    x0, y0 = width - margin - 48, height - margin - 48
    share, cover = _outline_share(rgba, key, x0, y0, reach)
    share = np.where(cover >= limits.MARK_MOVED_COVER.value, share, -1.0)
    y, x = np.unravel_index(int(np.argmax(share)), share.shape)
    best = float(share[y, x])
    if best < limits.MARK_MOVED_SHARE.value:
        return _moved_by_colour(rgba, x0, y0, reach)
    others = share.copy()
    others[max(y - 6, 0):y + 7, max(x - 6, 0):x + 7] = -1.0
    most = limits.MARK_MOVED_RATIO if best >= limits.MARK_MOVED_WEAK.value else limits.MARK_MOVED_WEAK_RATIO
    if float(others.max()) > most.value * best:  # as good a match elsewhere: chance
        return None
    spot = Mark(x0, y0, 48, "v2", best, True)
    mark = _settle(rgba, Mark(int(x0 + x - reach), int(y0 + y - reach), 48, "v2", best, False), spot)
    # a drawn sparkle of another size or strength fits the outline but not the whole blend: art under
    # a star is never darker than the star's own white, and taking it off leaves no dark outline
    alpha = alpha_map("v2", 48)
    box = np.s_[mark.y:mark.y + 48, mark.x:mark.x + 48]
    inside = _art(rgba[box], key) & (alpha > limits.MARK_FLOOR_ALPHA.value)
    dark = rgba[box][..., :3].min(axis=2) < alpha * 255.0 - limits.MARK_FLOOR_SLACK.value
    if inside.any() and float(dark[inside].mean()) > limits.MARK_FLOOR_SHARE.value:
        return None
    dug, _ = _outline_share(unblend_art(rgba, mark, key), key, mark.x, mark.y, 0)
    if float(dug[0, 0]) < limits.MARK_MOVED_DUG.value:
        return None
    return mark


def _moved_by_colour(rgba: np.ndarray, x0: int, y0: int, reach: int) -> Mark | None:
    """A star a few pixels off its measured spot whose outline step find_moved cannot read: two stars
    stacked on one place step by about twice the 0.5~1.6 band it takes, and the share fell to 0.115 on
    a 1152x864 sheet where the other five of its batch, one star each, read 0.29~0.71 (S78). The star's
    shape still shows once the colours are weighted (S66). Taken only where the measured spot itself
    shows no outline to lift, the shape scores like a star (the snap score), a star's outline is there
    to lift, and taking it off leaves none behind."""
    spot = Mark(x0, y0, 48, "v2", 0.0, True)
    if comes_off(rgba, spot):
        return None  # a star that shows at the measured spot goes the usual way
    near = _colour_near(rgba, "v2", 48, x0, y0, reach)
    if near is None:
        return None
    mark = fit(rgba, near)
    mark.score = colour_score(rgba, mark)
    if mark.score < limits.MARK_SNAP.value or not carries(rgba, mark) or not comes_off(rgba, mark):
        return None
    out, _ = remove_trusted(rgba, mark)
    if not _leaves_no_star(out, mark):
        return None
    mark.expected_position = False
    return mark


def clipped(rgba: np.ndarray, mark: Mark, key: np.ndarray | None) -> bool:
    """Whether the key colour sits untinted where the star would have tinted it: the background under
    this star was filled in again after the star was added."""
    if key is None:
        return False
    box = rgba[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size]
    flat = np.linalg.norm(box[..., :3].astype(np.float32) - key, axis=2) <= 1.0
    return int((flat & (alpha_map(mark.profile, mark.size) > limits.MARK_FLOOR_ALPHA.value)).sum()) >= 20


def unblend_art(rgba: np.ndarray, mark: Mark, key: np.ndarray | None) -> np.ndarray:
    """Undo the blend on the art only, leaving a refilled background as it is, then even out the thin
    ring along the star's outline where it differs only a little from the pixels beside it."""
    box = np.s_[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size]
    art = rgba[box][..., 3] >= limits.OPAQUE_ALPHA.value
    if key is not None:
        art &= np.linalg.norm(rgba[box][..., :3].astype(np.float32) - key, axis=2) > 6.0
    out = rgba.copy()
    out[box][art] = unblend(rgba, mark)[box][art]
    alpha = alpha_map(mark.profile, mark.size)
    ty, tx = np.gradient(alpha)
    ring = ndimage.binary_dilation(np.hypot(tx, ty) > 0.03)
    before = np.pad(out[box][..., :3].astype(np.float32), ((2, 2), (2, 2), (0, 0)))
    usable = np.pad(art & ~ring, 2)
    for j, i in np.argwhere(ring & art):
        near = before[j:j + 5, i:i + 5][usable[j:j + 5, i:i + 5]]
        if len(near) < 4:
            continue
        middle = np.median(near, axis=0)
        flat = (near.max(axis=0) - near.min(axis=0)).max() <= limits.MARK_RING_FLAT.value  # texture stays
        if flat and np.abs(before[j + 2, i + 2] - middle).max() <= limits.MARK_RING_STEP.value:
            out[mark.y + j, mark.x + i, :3] = np.round(middle)
    return out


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


def resized_spots(width: int, height: int) -> list[tuple[str, int, int, int]]:
    """(profile, side, x, y) where the star of a scaled-down large output would sit: the aspect within 2 %
    of the output's and the two scales within 12 % of each other (S53). Empty for a size at which the star
    is measured or listed, and for small pictures."""
    if (width, height) in SMALL_OUTPUTS or (width, height) in MEDIUM_MARGINS or min(width, height) < limits.MARK_MIN_SIDE.value:
        return []
    spots: list[tuple[str, int, int, int]] = []
    for wide, high in LARGE_OUTPUTS:
        sx, sy = width / wide, height / high
        if width >= wide or abs(width / height - wide / high) > 0.02 * wide / high or abs(sx - sy) > 0.12 * max(sx, sy):
            continue
        looks = [("v2", 48, 96), ("v1", 96, 64), ("v2", 96, 64)] + ([("v2", 48, 89)] if (wide, high) == (2752, 1536) else [])
        for profile, size, margin in looks:
            side = round(size * (sx + sy) / 2)
            x, y = width - round(margin * sx) - side, height - round(margin * sy) - side
            if side >= 20 and (profile, side, x, y) not in spots:
                spots.append((profile, side, x, y))
    return spots


def _steps_by_colour(rgba: np.ndarray, mark: Mark) -> list[np.ndarray]:
    """For each colour, the step the pixels take along the star's outline over the model's step."""
    pad = 2
    if not (pad <= mark.x <= rgba.shape[1] - mark.size - pad and pad <= mark.y <= rgba.shape[0] - mark.size - pad):
        return []
    window = rgba[mark.y - pad:mark.y + mark.size + pad, mark.x - pad:mark.x + mark.size + pad, :3].astype(np.float32)
    alpha = np.pad(alpha_map(mark.profile, mark.size), pad)
    ay, ax = np.gradient(alpha)
    steep = ax * ax + ay * ay
    outline = np.sqrt(steep) > _OUTLINE * 48 / mark.size
    ratios = []
    for c in range(3):
        gy, gx = np.gradient(window[..., c])
        headroom = 255.0 - np.clip((window[..., c] - 255.0 * alpha) / np.maximum(1.0 - alpha, 0.01), 0.0, 255.0)
        on = outline & (headroom > _HEADROOM)
        ratios.append((gx * ax + gy * ay)[on] / (steep[on] * headroom[on]))
    return ratios


def strength(rgba: np.ndarray, mark: Mark) -> float:
    """How much of the model's step the pixels take along the star's outline: about 1 with one star there,
    2 or more with stars on top of each other, about 0 with none and below 0 where too much was taken off.
    The median over the outline and the colours, so that the art's own lines do not decide."""
    ratios = _steps_by_colour(rgba, mark)
    joined = np.concatenate(ratios) if ratios else np.zeros(0)
    return float(np.median(joined)) if len(joined) > 20 else 0.0


def _is_white(rgba: np.ndarray, mark: Mark) -> bool:
    """Whether every colour that has room to step up does so by about the same share: white does, a gold or
    blue shape of the same outline does not."""
    medians = [float(np.median(r)) for r in _steps_by_colour(rgba, mark) if len(r) > 20]
    return len(medians) < 2 or max(medians) - min(medians) <= limits.MARK_COLOUR_SPREAD.value * max(strength(rgba, mark), 0.1)


def _near_a_spot(rgba: np.ndarray, mark: Mark) -> bool:
    """Whether the size and place are those of a star of a scaled-down output. The large second star is
    drawn smaller than its box and less exactly placed."""
    spots = resized_spots(rgba.shape[1], rgba.shape[0])
    if not spots:
        return True
    least = min(side for _, side, _, _ in spots)
    centre = mark.x + mark.size / 2, mark.y + mark.size / 2

    def fits(side: int, x: int, y: int) -> bool:
        away = max(abs(centre[0] - x - side / 2), abs(centre[1] - y - side / 2))
        if side > 1.3 * least:
            return 1 - limits.MARK_SPOT_SIZE.value - 0.02 <= mark.size / side <= 1 + limits.MARK_SPOT_SIZE.value / 2 \
                and away <= (limits.MARK_SPOT_PLACE.value + 0.05) * side
        return abs(mark.size - side) <= limits.MARK_SPOT_SIZE.value * side and away <= limits.MARK_SPOT_PLACE.value * side

    return any(fits(side, x, y) for _, side, x, y in spots)


def _best_shape(grey: np.ndarray, profile: str, sizes, x: int, y: int, side: int, margin: int) -> Mark | None:
    """The best match of the shape among these sizes, within margin of the place a star of that side has."""
    height, width = grey.shape
    best = None
    for size in sizes:
        x0, y0 = x + (side - size) // 2 - margin, y + (side - size) // 2 - margin
        if x0 < 0 or y0 < 0 or x0 + size + 2 * margin > width or y0 + size + 2 * margin > height:
            continue
        scores = _ncc(grey[y0:y0 + size + 2 * margin, x0:x0 + size + 2 * margin], alpha_map(profile, size))
        row, col = np.unravel_index(int(np.argmax(scores)), scores.shape)
        if best is None or scores[row, col] > best.score:
            best = Mark(int(x0 + col), int(y0 + row), size, profile, float(scores[row, col]), True)
    return best


def _resized_candidates(rgba: np.ndarray) -> list[Mark]:
    """Places a star could be at, near the spots of a scaled-down output: where the shape matches, that
    place refitted, and where the outline steps up as a white overlay's would, which busy art does not hide."""
    height, width = rgba.shape[:2]
    grey = _grey(rgba)
    found: list[Mark] = []
    for profile, side, x, y in resized_spots(width, height):
        best = _best_shape(grey, profile, (side - 1, side, side + 1), x, y, side, 3)
        if best is not None and best.score >= limits.MARK_SNAP.value:
            found += [best, fit(rgba, best)]
        if profile == "v1":  # the second, large star is drawn smaller than its box and less exactly placed (S73)
            big = _best_shape(grey, profile, range(round(side * 0.82), side + 4), x + 2, y + 2, side,
                              int(side * 0.24) + 2)
            if big is not None and big.score >= limits.MARK_SNAP.value:
                found.append(big)
            continue
        for size in (side - 1, side, side + 1):
            x0, y0 = x + (side - size) // 2, y + (side - size) // 2
            if x0 < 6 or y0 < 6 or x0 + size + 6 > width or y0 + size + 6 > height:
                continue
            share, cover = _outline_share(rgba, None, x0, y0, 4, profile, size)
            share = np.where(cover >= limits.MARK_MOVED_COVER.value, share, -1.0)
            row, col = np.unravel_index(int(np.argmax(share)), share.shape)
            if share[row, col] >= limits.MARK_MOVED_SHARE.value:
                at = Mark(int(x0 + col - 4), int(y0 + row - 4), size, profile, 0.0, True)
                score = float(_ncc(grey[at.y:at.y + size, at.x:at.x + size], alpha_map(profile, size))[0, 0])
                if score >= limits.MARK_RESIZED_SHAPE.value:  # an outline with no star shape in it is art
                    found.append(Mark(at.x, at.y, size, profile, score, True))
    return found


def _fitting(rgba: np.ndarray, candidates: list[Mark]) -> list[Mark]:
    """The candidates where a star shows: the outline steps up by a believable strength. A large one over
    busy art can read weak; there the shape and the share of its outline that steps up like a star speak."""
    low, high = limits.MARK_STRENGTH_MIN.value, limits.MARK_STRENGTH_MAX.value
    small = min((m.size for m in candidates), default=0)

    def shows(m: Mark) -> bool:
        if not (_near_a_spot(rgba, m) and _is_white(rgba, m)):
            return False
        if low <= strength(rgba, m) <= high:
            return True
        if not (m.score >= limits.MARK_SNAP.value and (m.size > 1.5 * small or m.profile == "v1")):
            return False
        if not (1 <= m.x <= rgba.shape[1] - m.size - 1 and 1 <= m.y <= rgba.shape[0] - m.size - 1):
            return False
        share, cover = _outline_share(rgba, None, m.x, m.y, 1, m.profile, m.size)
        share = share[cover >= limits.MARK_MOVED_COVER.value]
        return bool(share.size) and float(share.max()) >= limits.MARK_MOVED_SHARE.value

    return [m for m in candidates if shows(m)]


def detect_resized(rgba: np.ndarray) -> Mark | None:
    """The clearest star of a scaled-down output, if one shows."""
    return max(_fitting(rgba, _resized_candidates(rgba)), key=lambda m: m.score, default=None)


def _scaled_alpha(mark: Mark, gain: float, times: int) -> np.ndarray:
    return 1.0 - (1.0 - np.minimum(alpha_map(mark.profile, mark.size) * gain, 0.99)) ** times


def _unblend_scaled(rgba: np.ndarray, mark: Mark, gain: float, times: int) -> np.ndarray:
    """unblend with the star's strength read from the pixels: a resized star is not the captured one."""
    out = rgba.copy()
    alpha = np.minimum(_scaled_alpha(mark, gain, times), 0.99)[..., None]
    box = np.s_[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size]
    restored = (out[box][..., :3].astype(np.float32) - alpha * 255.0) / (1.0 - alpha)
    out[box][..., :3] = np.clip(np.round(restored), 0, 255)
    return out


def _even_rim(rgba: np.ndarray, mark: Mark) -> np.ndarray:
    """Even out the line a resized removal leaves along the outline, only where the ground around is flat."""
    pad = 4
    left, top = max(mark.x - pad, 0), max(mark.y - pad, 0)
    window = rgba[top:mark.y + mark.size + pad, left:mark.x + mark.size + pad, :3].astype(np.float32)
    alpha = np.zeros(window.shape[:2], np.float32)
    inside = alpha[mark.y - top:mark.y - top + mark.size, mark.x - left:mark.x - left + mark.size]
    inside[:] = alpha_map(mark.profile, mark.size)[:inside.shape[0], :inside.shape[1]]
    ty, tx = np.gradient(alpha)
    ring = ndimage.binary_dilation(np.hypot(tx, ty) > 0.02)
    out = rgba.copy()
    for j, i in np.argwhere(ring):
        rows, columns = slice(max(j - 4, 0), j + 5), slice(max(i - 4, 0), i + 5)
        near = window[rows, columns][~ring[rows, columns]]
        if len(near) < 6:
            continue
        middle = np.median(near, axis=0)
        flat = (np.percentile(near, 95, axis=0) - np.percentile(near, 5, axis=0)).max() <= limits.MARK_RING_FLAT.value
        if flat and np.abs(window[j, i] - middle).max() <= limits.MARK_SCALED_RING_STEP.value:  # details stay
            out[top + j, left + i, :3] = np.round(middle)
    return out


def _fit_removal(crop: np.ndarray, start: Mark, band: np.ndarray, large: bool) -> tuple[float, Mark, float, int]:
    """Move and resize from start while taking the star off there leaves fewer edges. Returns the edges
    left, the place, the strength factor and how many stars lie on top of each other."""
    height, width = crop.shape[:2]

    def cost(at: tuple[int, int, int]) -> tuple[float, float, int]:
        x, y, size = at
        if x < 2 or y < 2 or x + size > width - 2 or y + size > height - 2:
            return float("inf"), 1.0, 1
        mark = Mark(x, y, size, start.profile, 0.0, True)
        read = strength(crop, mark)
        if read < 0.3 and not large:
            return float("inf"), 1.0, 1
        times = int(min(max(round(read), 1), 3)) if read >= 1.6 else 1
        best = (float("inf"), 1.0, 1)
        for gain in (float(np.clip(read / times, 0.6, 1.5)), 0.9, 1.0):
            for count in {times, times + 1 if read >= 2 else times}:
                dy, dx = np.gradient(_grey(_unblend_scaled(crop, mark, gain, count)))
                left = float(np.minimum(np.hypot(dx, dy), 30.0)[band].mean())  # capped: art lines stay
                if left < best[0]:
                    best = (left, gain, count)
        return best

    best = (start.x, start.y, start.size)
    value, seen = cost(best), {best}
    for _ in range(16):
        moves = [(best[0] + dx - ds // 2, best[1] + dy - ds // 2, best[2] + ds)
                 for ds in (-2, -1, 0, 1, 2) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
        moves = [at for at in moves if at not in seen and at[2] >= 20]
        if not moves:
            break
        seen.update(moves)
        found, at = min((cost(at), at) for at in moves)
        if found[0] >= value[0] - 1e-3:
            break
        value, best = found, at
    return value[0], Mark(*best, start.profile, start.score, True), value[1], value[2]


def _undersized(rgba: np.ndarray, mark: Mark) -> bool:
    """A large star drawn well under its box: seen only as the companion of a small one (S73)."""
    spots = resized_spots(rgba.shape[1], rgba.shape[0])
    least = min((side for _, side, _, _ in spots), default=0)
    boxes = [side for _, side, _, _ in spots if side > 1.3 * least]
    return bool(boxes) and mark.size > 1.3 * least and mark.size < 0.9 * min(boxes)


def _lift_resized(rgba: np.ndarray, trust: bool, companion: bool = False,
                  only: list[int] | None = None) -> tuple[np.ndarray, Mark, int] | None:
    """Take off the one star of a scaled-down output whose removal cleans up most: (pixels, place, count).
    None where no removal is believable."""
    candidates = _resized_candidates(rgba)
    fitting = _fitting(rgba, candidates)
    if only is not None:  # --mark-at: stars centred in the pointed box and not bigger than it, no other
        fitting = [m for m in fitting if m.size <= limits.MARK_AT_SIZE.value * only[2]
                   and all(abs(m.box[i] + m.box[i + 2] / 2 - only[i] - only[i + 2] / 2) < only[i + 2] / 2
                           for i in (0, 1))]
    if not fitting:
        return None
    small = min(m.size for m in candidates)
    plans = []
    for large in (False, True):
        group = [m for m in fitting if (m.size > 1.5 * small) == large]
        if not group:
            continue
        lead = max(group, key=lambda m: m.score)
        pad = 10
        left = max(min(m.x for m in group) - pad, 0)
        top = max(min(m.y for m in group) - pad, 0)
        crop = rgba[top:max(m.y + m.size for m in group) + pad, left:max(m.x + m.size for m in group) + pad]
        band = np.zeros(crop.shape[:2], bool)
        shape = ndimage.binary_dilation(alpha_map(lead.profile, lead.size) > 0.02)
        band[lead.y - top:lead.y - top + lead.size, lead.x - left:lead.x - left + lead.size] |= shape
        band = ndimage.binary_dilation(band, iterations=3)
        dy, dx = np.gradient(_grey(crop))
        before = float(np.minimum(np.hypot(dx, dy), 30.0)[band].mean())
        for profile in ("v2", "v1"):
            start = Mark(lead.x - left, lead.y - top, lead.size, profile, lead.score, True)
            edges, mark, gain, count = _fit_removal(crop, start, band, large and lead.score >= limits.MARK_SNAP.value)
            if np.isfinite(edges):
                placed = Mark(mark.x + left, mark.y + top, mark.size, mark.profile, mark.score, True)
                plans.append((edges / max(before, 1e-6), placed, gain, count))
    for ratio, mark, gain, count in sorted(plans, key=lambda plan: plan[0]):
        box = np.s_[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size]
        alpha = _scaled_alpha(mark, gain, count)
        # the core only: resizing blurs the outline, where the captured shape says more than the pixels hold
        inside = ndimage.binary_erosion(alpha > limits.MARK_FLOOR_ALPHA.value, iterations=3)
        too_low = rgba[box][..., :3].min(axis=2)[inside] < alpha[inside] * 255.0 - limits.MARK_FLOOR_SLACK.value
        if ratio > 1.0 or float(too_low.mean()) > limits.MARK_SCALED_FLOOR_SHARE.value:
            continue
        if not (_near_a_spot(rgba, mark) and _is_white(rgba, mark)):
            continue
        if _undersized(rgba, mark) and not (companion or any(m.size <= 1.3 * small for m in fitting)):
            continue
        if not trust and not (count == 1 and _plain(rgba, mark)):
            continue
        out = _even_rim(_unblend_scaled(rgba, mark, gain, count), mark)
        if limits.MARK_MOVED_DUG.value <= strength(out, mark) <= limits.MARK_RESIZED_LEFT.value:
            return out, mark, count
    return None


def _plain(rgba: np.ndarray, mark: Mark) -> bool:
    """Whether one star at its own strength sits there, its shape matching closely: the only case taken off
    on a --remove-mark alone, which says nothing of where the picture came from."""
    score = float(_ncc(_grey(rgba)[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size],
                       alpha_map(mark.profile, mark.size))[0, 0])
    spots = resized_spots(rgba.shape[1], rgba.shape[0])
    large = bool(spots) and mark.size > 1.3 * min(side for _, side, _, _ in spots)
    # how opaque the shape is at its most: a Gemini star's small one is about a third, its large one a half
    peak = strength(rgba, mark) * float(alpha_map(mark.profile, mark.size).max())
    low, high = (limits.MARK_LARGE_PEAK_MIN, limits.MARK_LARGE_PEAK_MAX) if large \
        else (limits.MARK_PLAIN_PEAK_MIN, limits.MARK_PLAIN_PEAK_MAX)
    return score >= limits.MARK_PLAIN_SHAPE.value and low.value <= peak <= high.value


def large_left(rgba: np.ndarray) -> Mark | None:
    """The large second star still showing after a removal: busy art can hide it from the usual checks,
    while its outline still steps up like a white overlay's."""
    height, width = rgba.shape[:2]
    grey = _grey(rgba)
    for profile, side, x, y in resized_spots(width, height):
        if profile != "v1":
            continue
        found = _best_shape(grey, profile, range(round(side * 0.82), side + 4), x + 2, y + 2, side,
                            int(side * 0.24) + 2)
        if found is None:
            continue
        share, cover = _outline_share(rgba, None, found.x, found.y, 2, profile, found.size)
        share = share[cover >= limits.MARK_MOVED_COVER.value]
        if share.size and float(share.max()) >= limits.MARK_LARGE_LEFT.value:
            return found
    return None


def remove_resized(rgba: np.ndarray, trust: bool = False,
                   only: list[int] | None = None) -> tuple[np.ndarray, list[tuple[Mark, int]]]:
    """Take off the stars of a scaled-down output one place at a time. With the user's word that it is a
    Gemini output (trust), stacked stars, second stars and stars on busy art are included."""
    out, taken = rgba, []
    while sum(count for _, count in taken) < int(limits.MARK_PASSES.value):
        spots = resized_spots(rgba.shape[1], rgba.shape[0])
        least = min((side for _, side, _, _ in spots), default=0)
        lifted = _lift_resized(out, trust, any(m.size <= 1.3 * least for m, _ in taken), only)
        if lifted is None or sum(count for _, count in taken) + lifted[2] > int(limits.MARK_PASSES.value):
            break
        out = lifted[0]
        taken.append(lifted[1:])
    return out, taken
