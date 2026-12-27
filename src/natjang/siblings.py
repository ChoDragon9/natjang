"""Find a cut-off star by comparing its frame with the sheet's other frames.

When the cells of a finished sheet are keyed again and lined up, the star goes with its cell, tens of
pixels away, and only the scrap that lay on the figure is left: a sleeve, the tip of a rod. That scrap
has too little outline for find_moved. But the other frames of the sheet show nearly the same art
without the star, and the star's blend is known exactly:

    seen - art = alpha * (255 - art)

so the difference from a sibling frame is searched for that pattern with a matched filter: slide the
known shape, read its strength g = (d . s) / (s . s), keep the place where one star at its known
strength takes most of the difference away (S74, S75, S76). A place found that way is judged against
the siblings most like this frame over the whole cell, and against those most like it right around the
star: an arm that moved elsewhere says nothing about the star.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy import ndimage
from scipy.signal import fftconvolve

from . import limits, segment, watermark
from .watermark import Mark

SIZE = 48  # the star of every size in MEASURED_SPOTS
_SHIFT = 16  # how far a sibling's figure may stand from this one's, in px
_NEAR_SHIFT = 5  # how much further a part of it (an arm, a tray) may have moved
_USED = 3  # siblings the clean copy is the median of
_TRIED = 8  # siblings worth lining up, the most alike as they stand first: keeps big grids quick
_CAP = 120.0  # colour difference (three channels summed) beyond which a pixel counts as simply different
_AROUND = 12  # px around the star's box that decide which siblings fit there
_RING = (2, 6)  # the band outside the star, in px from its outline, that must not have changed


@dataclass
class Match:
    """One place in one cell, with what speaks for a star there."""
    x: int  # in the cell
    y: int
    explained: float  # share of the difference under the star that one star takes away
    gain: float  # strength over the known star's: 1 is one star
    spread: float  # gap between the colours' strengths
    pixels: int  # art pixels under the visible part of the star
    outside: float  # share of the art just outside the star that got lighter as if it lay under it too
    rival: float  # what another white shape explains at most, over what this star does

    def is_star(self) -> bool:
        return (self.explained >= limits.MARK_FRAMES_SHARE.value
                and abs(self.gain - 1.0) <= limits.MARK_FRAMES_GAIN.value
                and self.spread <= limits.MARK_COLOUR_SPREAD.value
                and self.pixels >= limits.MARK_FRAMES_PIXELS.value
                and self.outside <= limits.MARK_FRAMES_OUTSIDE.value
                and self.rival <= limits.MARK_FRAMES_RIVAL.value)


def _shifted(plane: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """The cell moved by (dx, dy), emptied where nothing moves in."""
    out = np.zeros_like(plane)
    height, width = plane.shape[:2]
    if abs(dy) < height and abs(dx) < width:
        out[max(dy, 0):height + min(dy, 0), max(dx, 0):width + min(dx, 0)] = \
            plane[max(-dy, 0):height - max(dy, 0), max(-dx, 0):width - max(dx, 0)]
    return out


class _Cell:
    def __init__(self, rgba: np.ndarray, key: np.ndarray | None):
        self.art = watermark._art(rgba, key)
        self.rgb = rgba[..., :3].astype(np.float32)
        # for lining up: colours as steps from mid-grey, so that empty background counts as nothing
        self.flat = np.where(self.art[..., None], self.rgb - 128.0, 0.0).astype(np.float32)
        self.small = self.flat[::4, ::4]


def _gap(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    return np.minimum(np.abs(one - other).sum(axis=-1), _CAP)


def _line_up(cell: _Cell, other: _Cell) -> tuple[float, int, int]:
    """(difference left, dx, dy) of the best shift of the other figure onto this one: least squares over
    all shifts at once, then the capped difference around it, which an arm or a blink cannot dominate."""
    height, width = cell.art.shape
    reach_y, reach_x = min(_SHIFT, height // 4), min(_SHIFT, width // 4)
    match = np.zeros((2 * height - 1, 2 * width - 1), np.float32)
    for c in range(3):
        match += fftconvolve(cell.flat[..., c], other.flat[::-1, ::-1, c], mode="full")
    near = match[height - 1 - reach_y:height + reach_y, width - 1 - reach_x:width + reach_x]
    row, col = np.unravel_index(int(np.argmax(near)), near.shape)
    return min((float(_gap(cell.flat[::2, ::2], _shifted(other.flat, dx, dy)[::2, ::2]).mean()), dx, dy)
               for dy in range(int(row) - reach_y - 1, int(row) - reach_y + 2)
               for dx in range(int(col) - reach_x - 1, int(col) - reach_x + 2))


def _lined_up(cells: list[_Cell], index: int) -> list[tuple[float, int, int, int]]:
    """(difference left, dx, dy, cell number) of the siblings most like this frame, best first."""
    cell = cells[index]
    others = [i for i, other in enumerate(cells) if i != index and other.art.any()]
    others.sort(key=lambda i: float(_gap(cell.small, cells[i].small).sum()))
    return sorted((*_line_up(cell, cells[i]), i) for i in others[:_TRIED])


def _lined_up_near(cells: list[_Cell], index: int, lined: list, x: int, y: int) -> list[tuple[float, int, int, int]]:
    """The same siblings lined up again on what lies around a star at (x, y), the star itself left out."""
    cell = cells[index]
    height, width = cell.art.shape
    top, left = max(y - _AROUND, 0), max(x - _AROUND, 0)
    low, right = min(y + SIZE + _AROUND, height), min(x + SIZE + _AROUND, width)
    box = np.s_[top:low, left:right]
    clear = np.ones((height, width), bool)
    clear[y:y + SIZE, x:x + SIZE] = watermark.alpha_map("v2", SIZE) <= 0
    clear = clear[box]
    if (cell.art[box] & clear).sum() < 4 * limits.MARK_FRAMES_PIXELS.value:  # too little to line up on
        return lined
    mine = cell.flat[box][clear]
    again, pad = [], _SHIFT + _NEAR_SHIFT + 2
    steps = range(-_NEAR_SHIFT, _NEAR_SHIFT + 1)
    for _, dx, dy, i in lined:
        theirs = np.pad(cells[i].flat, ((pad, pad), (pad, pad), (0, 0)))
        again.append(min(
            (float(_gap(mine, theirs[top - dy - my + pad:low - dy - my + pad,
                                     left - dx - mx + pad:right - dx - mx + pad][clear]).mean()), dx + mx, dy + my, i)
            for my in steps for mx in steps))
    return sorted(again)


class _Difference:
    """What this frame has over the clean copy its siblings make: the median of the best three."""

    def __init__(self, cells: list[_Cell], index: int, lined: list):
        cell = cells[index]
        used = lined[:_USED] if len(lined) >= _USED else lined[:1]  # the mean of two would be a ghost of both
        art = np.array([_shifted(cells[i].art, dx, dy) for _, dx, dy, i in used])
        copy = np.median(np.array([_shifted(cells[i].rgb, dx, dy) for _, dx, dy, i in used]), axis=0)
        self.use = cell.art & art.all(axis=0)
        self.room = np.where(self.use[..., None], 255.0 - copy, 0.0).astype(np.float32)  # what white could add
        self.step = np.where(self.use[..., None], cell.rgb - copy, 0.0).astype(np.float32)
        most = 255.0 * float(watermark.alpha_map("v2", SIZE).max())  # no star changes a colour by more
        self.capped = np.clip(self.step, -most, most)

    def slide(self, alpha: np.ndarray, box=np.s_[:, :]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """For the star at every place in the box: (squared difference it takes away, share of the
        difference under it that is, its strength, art pixels under it)."""
        step, room, use = self.capped[box], self.room[box], self.use[box]
        product = _over((step * room).sum(axis=2), alpha)
        power = _over((room ** 2).sum(axis=2), alpha ** 2)
        energy = _over((step ** 2).sum(axis=2), (alpha > 0).astype(np.float32))
        pixels = np.round(_over(use.astype(np.float32), (alpha > limits.MARK_FLOOR_ALPHA.value).astype(np.float32)))
        taken = 2 * product - power
        return taken, taken / np.maximum(energy, 1.0), product / np.maximum(power, 1.0), pixels


def _over(plane: np.ndarray, shape: np.ndarray) -> np.ndarray:
    return fftconvolve(plane, shape[::-1, ::-1], mode="valid")


def _candidates(difference: _Difference, most: int = 3) -> list[tuple[int, int]]:
    """Places worth a closer look: loose limits, since the judging comes after."""
    taken, explained, gain, pixels = difference.slide(watermark.alpha_map("v2", SIZE))
    left = np.where((explained >= limits.MARK_FRAMES_LOOK.value) & (pixels >= limits.MARK_FRAMES_PIXELS.value)
                    & (np.abs(gain - 1.0) <= 2 * limits.MARK_FRAMES_GAIN.value), taken, 0.0)
    places = []
    while len(places) < most and left.max() > 0:
        y, x = (int(v) for v in np.unravel_index(int(np.argmax(left)), left.shape))
        places.append((x, y))
        left[max(y - 6, 0):y + 7, max(x - 6, 0):x + 7] = 0.0
    return places


def _judge(difference: _Difference, x: int, y: int) -> Match | None:
    """The best place within 2 px of (x, y), with everything is_star asks about it."""
    height, width = difference.use.shape
    top, left = max(y - 2, 0), max(x - 2, 0)
    star = watermark.alpha_map("v2", SIZE)
    taken, explained, _, pixels = difference.slide(
        star, np.s_[top:min(y + 2 + SIZE, height), left:min(x + 2 + SIZE, width)])
    row, col = np.unravel_index(int(np.argmax(taken)), taken.shape)
    if taken[row, col] <= 0:
        return None
    x, y = int(left + col), int(top + row)
    placed = np.zeros((height, width), np.float32)
    placed[y:y + SIZE, x:x + SIZE] = star
    use, room, step = difference.use, difference.room, difference.step
    strengths = []
    for c in range(3):
        on = use & (placed > 0) & (room[..., c] > watermark._HEADROOM)
        if on.sum() >= limits.MARK_FRAMES_PIXELS.value:
            under = placed[on] * room[..., c][on]
            strengths.append(float((under * step[..., c][on]).sum() / (under ** 2).sum()))
    # the ring: a pixel lighter by more than half of what the star's white would add is nearer to lying
    # under white than not, so a flash or a larger sparkle fills it and a star leaves it alone
    away = ndimage.distance_transform_edt(placed <= 0)
    ring = use & (away >= _RING[0]) & (away <= _RING[1]) & ((room ** 2).mean(axis=2) > watermark._HEADROOM ** 2)
    lifted = (step[ring] * room[ring]).sum(axis=1) / (room[ring] ** 2).sum(axis=1)
    outside = float((lifted > placed.max() / 2).mean()) if len(lifted) else 0.0
    gain = float(np.mean(strengths)) if strengths else 0.0
    return Match(x, y, float(explained[row, col]), gain, max(strengths, default=0) - min(strengths, default=0),
                 int(pixels[row, col]), outside, _rival(difference, x, y) / float(taken[row, col]))


@lru_cache(maxsize=None)
def _rivals() -> tuple[np.ndarray, ...]:
    """White shapes a sheet could draw instead: the star at other sizes, diamonds, discs, squares and
    crosses of the star's strength, and round glows, soft ones being what an artist adds most."""
    shapes = [watermark.alpha_map("v2", size) for size in (32, 36, 40, 44, 52, 56, 60, 72)]
    most = float(watermark.alpha_map("v2", SIZE).max())
    down, across = np.abs(np.mgrid[:SIZE, :SIZE] - (SIZE - 1) / 2)
    for r in (10, 14, 18, 22):
        shapes += [most * (m <= r) for m in (down + across, np.hypot(down, across), np.maximum(down, across))]
    shapes += [most * (np.minimum(down, across) <= r) for r in (3, 5, 8)]
    away = np.hypot(*(np.mgrid[:SIZE + 24, :SIZE + 24] - (SIZE + 23) / 2))
    shapes += [peak * np.exp(-(away / wide) ** 2 / 2) for wide in (6, 8, 10, 12, 15, 18) for peak in (0.25, 0.35, 0.45)]
    return tuple(shape.astype(np.float32) for shape in shapes)


def _rival(difference: _Difference, x: int, y: int) -> float:
    """The most any other shape about the same centre takes away."""
    height, width = difference.use.shape
    # 3 px either way: at 4 a smaller star's tip lands on this one's, and tips are all alike
    pad, reach = 16, 3
    top, left = y + SIZE // 2 + pad, x + SIZE // 2 + pad
    lift = np.pad((difference.step * difference.room).sum(axis=2), pad)
    power = np.pad((difference.room ** 2).sum(axis=2), pad)
    best = 0.0
    for shape in _rivals():
        half = len(shape) // 2
        box = np.s_[max(top - half - reach, 0):top + half + reach, max(left - half - reach, 0):left + half + reach]
        if min(lift[box].shape) >= len(shape):
            best = max(best, float((2 * _over(lift[box], shape) - _over(power[box], shape ** 2)).max()))
    return best


def _match(cells: list[_Cell], index: int) -> Match | None:
    """The star in this cell, or the most star-like place in it."""
    if not cells[index].art.any() or min(cells[index].art.shape) < SIZE:
        return None
    lined = _lined_up(cells, index)
    if not lined:
        return None
    judged = []
    whole = _Difference(cells, index, lined)
    for x, y in _candidates(whole):
        near = _Difference(cells, index, _lined_up_near(cells, index, lined, x, y))
        judged += [_judge(whole, x, y), _judge(near, x, y)]  # either may be the closer copy
    return max((m for m in judged if m is not None), key=lambda m: (m.is_star(), m.explained), default=None)


def _cells(rgba: np.ndarray, cols: int, rows: int, key: np.ndarray | None) -> tuple[list[_Cell], list[int], list[int]]:
    xs, ys = segment.edges(rgba.shape[1], cols), segment.edges(rgba.shape[0], rows)
    high, wide = min(np.diff(ys)), min(np.diff(xs))
    return [_Cell(rgba[y:y + high, x:x + wide], key) for y in ys[:-1] for x in xs[:-1]], xs, ys


def find(rgba: np.ndarray, cols: int, rows: int, key: np.ndarray | None) -> tuple[Mark, Match] | None:
    """The star in the cell that holds the measured spot, wherever in that cell it now is. Only for the
    sizes whose star is known, and only if no other frame shows the same: the star is put on the finished
    picture, in one place, so one that is in other cells too is an effect the sheet draws."""
    height, width = rgba.shape[:2]
    margin = watermark.MEASURED_SPOTS.get((width, height))
    if margin is None or cols * rows < 2:
        return None
    cells, xs, ys = _cells(rgba, cols, rows, key)
    col = int(np.searchsorted(xs, width - margin - SIZE // 2, side="right")) - 1
    row = int(np.searchsorted(ys, height - margin - SIZE // 2, side="right")) - 1
    home = row * cols + col
    match = _match(cells, home)
    if match is None or not match.is_star():
        return None
    mark = Mark(xs[col] + match.x, ys[row] + match.y, SIZE, "v2", match.explained, False)
    if _too_dark(rgba, mark, key):
        return None
    if any(m is not None and m.is_star() for m in (_match(cells, i) for i in range(len(cells)) if i != home)):
        return None
    return mark, match


def _too_dark(rgba: np.ndarray, mark: Mark, key: np.ndarray | None) -> bool:
    """Art under a star is never darker than the star's own white."""
    box = np.s_[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size]
    alpha = watermark.alpha_map(mark.profile, mark.size)
    inside = watermark._art(rgba[box], key) & (alpha > limits.MARK_FLOOR_ALPHA.value)
    dark = rgba[box][..., :3].min(axis=2) < alpha * 255.0 - limits.MARK_FLOOR_SLACK.value
    return bool(inside.any()) and float(dark[inside].mean()) > limits.MARK_FLOOR_SHARE.value
