"""Anchors (ground contact), alignment, and the single per-sheet scale."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

from . import limits
from .segment import Frame

ALIGNED_MOTIONS = ("walk", "idle")
ALIGNMENTS = ("bottom", "row", "center", "sheet")


def alignment(motion: str, chosen: str | None = None) -> str:
    """bottom: every frame on its own ground line. row: a row shares one anchor, so lunges and jumps
    stay. sheet: one anchor for the whole sheet, so a jump that runs across rows stays whole. center: the middle of every frame's bounding box on one point (effects without feet)."""
    return chosen or ("bottom" if motion in ALIGNED_MOTIONS else "row")


@dataclass
class Anchored:
    frame: Frame
    ax: float  # relative to the cell's top-left, source pixels
    by: float
    height: int
    centre: tuple[float, float] = (0.0, 0.0)  # of the artwork's bounding box
    zoom: tuple[float, float, float] = (1.0, 0.0, 0.0)  # --match-height: factor and the point it kept


@dataclass
class Placement:
    out_cell: tuple[int, int]
    scale: float
    ax: float  # anchor inside every output cell
    by: float
    cells: dict  # (row, col) -> RGBA array of out_cell size
    bounce: dict  # (row, col) -> output px above the row's ground line (<= 0)
    moves: dict  # (row, col) -> function from a source box (cell-relative) to output-cell px
    drift: float  # worst alpha-centroid error introduced by the resize, output px


def measure(frame: Frame, anchor_x: str, cell_width: int, ignore: np.ndarray | None = None) -> Anchored:
    """Ground line from the lowest solid pixel; x from the head (or feet, or cell centre)."""
    alpha = frame.rgba[..., 3]
    mask = frame.mask if ignore is None else frame.mask & ~ignore
    if not mask.any():
        mask = frame.mask
    solid = mask & (alpha >= limits.SOLID_ALPHA.value)
    if not solid.any():
        solid = mask if mask.any() else alpha > 0
    ys, xs = np.nonzero(solid)
    top, bottom = ys.min(), ys.max() + 1
    height = int(bottom - top)
    if anchor_x == "cell":
        ax = cell_width / 2
    else:
        band = (ys < top + limits.HEAD_FRACTION.value * height) if anchor_x == "head" \
            else (ys >= bottom - max(1.0, limits.FEET_FRACTION.value * height))
        weight = alpha[ys[band], xs[band]].astype(np.float64)
        ax = frame.x + float(((xs[band] + 0.5) * weight).sum() / weight.sum())
    my, mx = np.nonzero(mask if mask.any() else alpha > 0)
    centre = (frame.x + float(mx.min() + mx.max() + 1) / 2, frame.y + float(my.min() + my.max() + 1) / 2)
    return Anchored(frame, float(ax), float(frame.y + bottom), height, centre)


def match_height(items: list[Anchored], column: int, anchor_x: str, cell_width: int) -> list[Anchored]:
    """Opt-in: rescale the frames of one column to the height of the first frame in their row."""
    reference = {}
    for item in sorted(items, key=lambda a: a.frame.col):
        reference.setdefault(item.frame.row, item.height)
    result = []
    for item in items:
        if item.frame.col != column or item.height == reference[item.frame.row]:
            result.append(item)
            continue
        factor = reference[item.frame.row] / item.height
        frame = item.frame
        size = (max(1, round(frame.rgba.shape[1] * factor)), max(1, round(frame.rgba.shape[0] * factor)))
        rgba = np.array(Image.fromarray(frame.rgba).resize(size, Image.LANCZOS))
        rgba[rgba[..., 3] == 0] = 0
        scaled = replace(frame, rgba=rgba, mask=rgba[..., 3] >= limits.EMPTY_ALPHA.value,
                         x=round(item.ax + (frame.x - item.ax) * factor),
                         y=round(item.by + (frame.y - item.by) * factor))
        result.append(replace(measure(scaled, anchor_x, cell_width), zoom=(factor, item.ax, item.by)))
    return result


def fit_scale(items: list[Anchored], cell: tuple[int, int], out_cell: tuple[int, int],
              motion: str, padding: int, align: str | None = None) -> tuple[float, dict]:
    """One scale for the sheet and each frame's offset on a shared source canvas."""
    cw, ch = cell
    align = alignment(motion, align)
    row_ground = {}
    for item in items:
        level = item.centre[1] if align == "center" else item.by
        row_ground[item.frame.row] = max(level, row_ground.get(item.frame.row, level))
    if align == "sheet" and row_ground:  # every row stands on the lowest ground of the sheet
        row_ground = dict.fromkeys(row_ground, max(row_ground.values()))
    anchors = {}
    for item in items:
        if align == "center":
            anchors[id(item)] = item.centre
        elif align == "bottom":
            anchors[id(item)] = (item.ax, item.by)
        else:  # keep lunges and jumps: every frame of a row shares one anchor
            anchors[id(item)] = (cw / 2, row_ground[item.frame.row])
    left = right = top = bottom = 0.0
    for item in items:
        ax, by = anchors[id(item)]
        height, width = item.frame.rgba.shape[:2]
        left = max(left, ax - item.frame.x)
        right = max(right, item.frame.x + width - ax)
        top = max(top, by - item.frame.y)
        bottom = max(bottom, item.frame.y + height - by)
    ground = float(np.median(list(row_ground.values()))) if row_ground else ch
    canvas_w = int(np.ceil(max(cw, 2 * max(left, right) + 2)))
    anchor_y = int(np.ceil(max(top, ground) + 1))
    canvas_h = int(np.ceil(max(ch, anchor_y + bottom + 1)))
    out_w, out_h = out_cell
    scale = min((out_w - 2 * padding) / canvas_w, (out_h - 2 * padding) / canvas_h)
    return scale, {"canvas": (canvas_w, canvas_h), "anchor": (canvas_w / 2, anchor_y),
                   "anchors": anchors, "row_ground": row_ground, "align": align}


def _centroid(alpha: np.ndarray) -> np.ndarray:
    weight = alpha.astype(np.float64)
    total = weight.sum()
    if total == 0:
        return np.zeros(2)
    ys, xs = np.indices(alpha.shape)
    return np.array([((xs + 0.5) * weight).sum(), ((ys + 0.5) * weight).sum()]) / total


def _mover(zoom: tuple, shift: tuple, scale: tuple, off: tuple):
    """Where a source box [x, y, w, h], relative to its cell, lands in the output cell."""
    factor, *kept = zoom

    def move(box: list) -> tuple[float, float, float, float]:
        ends = []
        for value, axis in ((box[0], 0), (box[1], 1), (box[0] + box[2], 0), (box[1] + box[3], 1)):
            value = kept[axis] + (value - kept[axis]) * factor
            ends.append(off[axis] + (value + shift[axis]) * scale[axis])
        return tuple(ends)
    return move


def place(items: list[Anchored], cell: tuple[int, int], out_cell: tuple[int, int],
          motion: str, padding: int, align: str | None = None) -> Placement:
    scale, layout = fit_scale(items, cell, out_cell, motion, padding, align)
    canvas_w, canvas_h = layout["canvas"]
    canvas_ax, canvas_by = layout["anchor"]
    size = (max(1, round(canvas_w * scale)), max(1, round(canvas_h * scale)))
    sx, sy = size[0] / canvas_w, size[1] / canvas_h
    off = ((out_cell[0] - size[0]) // 2, (out_cell[1] - size[1]) // 2)
    cells, bounce, moves, drift = {}, {}, {}, 0.0
    for item in items:
        ax, by = layout["anchors"][id(item)]
        height, width = item.frame.rgba.shape[:2]
        x = round(canvas_ax - ax + item.frame.x)
        y = round(canvas_by - by + item.frame.y)
        canvas = np.zeros((canvas_h, canvas_w, 4), np.uint8)
        canvas[y:y + height, x:x + width] = item.frame.rgba
        # Pillow premultiplies RGBA itself (S13): do not premultiply again.
        small = np.array(Image.fromarray(canvas).resize(size, Image.LANCZOS))
        small[small[..., 3] == 0] = 0
        out = np.zeros((out_cell[1], out_cell[0], 4), np.uint8)
        out[off[1]:off[1] + size[1], off[0]:off[0] + size[0]] = small
        key = (item.frame.row, item.frame.col)
        cells[key] = out
        moves[key] = _mover(item.zoom, (x - item.frame.x, y - item.frame.y), (sx, sy), off)
        level = item.centre[1] if layout["align"] == "center" else item.by
        bounce[key] = round((level - layout["row_ground"][item.frame.row]) * sy, 2)
        expected = _centroid(canvas[..., 3]) * (sx, sy)
        drift = max(drift, float(np.abs(_centroid(small[..., 3]) - expected).max()))
    return Placement(out_cell, scale, round(off[0] + canvas_ax * sx, 2), round(off[1] + canvas_by * sy, 2),
                     cells, bounce, moves, round(drift, 4))
