"""Grid detection and connected-component frame separation (8-connectivity, S15)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from . import limits
from .chroma import EIGHT
from .report import finding

@dataclass
class Frame:
    row: int
    col: int
    rgba: np.ndarray   # crop holding only this frame's pixels
    x: int             # crop origin relative to the cell's top-left (may be negative)
    y: int
    mask: np.ndarray   # pixels that count as artwork (alpha >= 16) inside the crop


def art_mask(rgba: np.ndarray) -> np.ndarray:
    return rgba[..., 3] >= limits.EMPTY_ALPHA.value


def pose_blobs(mask: np.ndarray) -> int:
    """How many connected pieces are big enough to be a pose of their own (S52)."""
    labels, count = ndimage.label(mask, structure=EIGHT)
    if not count:
        return 0
    sizes = np.bincount(labels.ravel())[1:]
    seed = max(limits.POSE_BLOB_MIN.value, limits.POSE_BLOB_SHARE.value * sizes.max())
    return int((sizes >= seed).sum())


def edges(length: int, parts: int) -> list[int]:
    """Cell boundaries; a size that does not divide evenly spreads the remainder."""
    return [round(i * length / parts) for i in range(parts + 1)]


def detect_axis(profile: np.ndarray) -> int:
    """Largest cell count whose inner grid lines cross no artwork. A count that leaves some bands
    empty is taken only if more are filled than not and the artwork sits mid-band, so a blank
    column is reported as empty cells and is not read as a smaller grid."""
    length = len(profile)
    for parts in range(min(int(limits.MAX_GRID.value), length), 1, -1):
        bounds = edges(length, parts)
        if not all(not profile[b - 1:b + 1].any() for b in bounds[1:-1]):
            continue
        offsets = []  # where each filled band's artwork sits: 0.5 is the middle
        for a, b in zip(bounds, bounds[1:]):
            used = np.flatnonzero(profile[a:b])
            if len(used):
                offsets.append((used[0] + used[-1] + 1) / 2 / (b - a))
        empty = parts - len(offsets)
        if empty == 0:
            return parts
        if len(offsets) > empty and all(abs(o - 0.5) < limits.GRID_CENTRE.value for o in offsets):
            return parts
    return 1


def detect_grid(mask: np.ndarray) -> tuple[int, int]:
    labels, count = ndimage.label(mask, structure=EIGHT)
    if count:
        sizes = np.bincount(labels.ravel())
        sizes[0] = 0
        mask = sizes[labels] >= limits.TINY_CELL_PIXELS.value
    return detect_axis(mask.any(axis=0)), detect_axis(mask.any(axis=1))


def split(rgba: np.ndarray, cols: int, rows: int, *, expected: int | None = None,
          ignore: np.ndarray | None = None) -> tuple[list[Frame], list[dict]]:
    """Give every art pixel to exactly one cell. ``ignore`` marks pixels that must not
    make an otherwise empty cell count as filled (the watermark)."""
    height, width = rgba.shape[:2]
    mask = art_mask(rgba)
    xs, ys = edges(width, cols), edges(height, rows)
    cells = cols * rows
    cell_of = np.zeros((height, width), np.int32)
    for r in range(rows):
        for c in range(cols):
            cell_of[ys[r]:ys[r + 1], xs[c]:xs[c + 1]] = r * cols + c

    labels, count = ndimage.label(mask, structure=EIGHT)
    table = np.bincount(labels.ravel() * cells + cell_of.ravel(),
                        minlength=(count + 1) * cells).reshape(count + 1, cells)
    table[0] = 0
    owner = table.argmax(axis=1)

    own_pixels = np.zeros(cells, np.int64)
    for label in range(1, count + 1):
        own_pixels[owner[label]] += table[label].sum()

    findings: list[dict] = []
    assigned = owner[labels]
    assigned[labels == 0] = -1
    for label in range(1, count + 1):
        others = [i for i in np.flatnonzero(table[label] >= limits.TINY_CELL_PIXELS.value)
                  if i != owner[label] and own_pixels[i] < limits.TINY_CELL_PIXELS.value]
        if others:  # one blob is the only art of two cells: two frames touch, cut on the grid line
            part = labels == label
            assigned[part] = cell_of[part]
            names = ", ".join(f"r{i // cols}c{i % cols}" for i in [owner[label], *others])
            findings.append(finding("merged_frames", f"프레임이 서로 붙어 있어 격자선에서 잘랐습니다: {names}",
                                    limit=limits.TINY_CELL_PIXELS,
                                    next_action="strip.png에서 잘린 부분을 확인하고, 필요하면 시트를 다시 만드세요."))

    counted = mask if ignore is None else mask & ~ignore
    filled = np.bincount(assigned[counted], minlength=cells) if counted.any() else np.zeros(cells, int)
    if expected is not None and expected > cells:
        findings.append(finding("frame_count", f"--frames {expected}인데 칸은 {cells}개뿐입니다.", value=cells,
                                next_action="--grid 와 시트를 확인하세요."))
    expected = cells if expected is None else expected
    for index in range(cells):
        name = f"r{index // cols}c{index % cols}"
        has_art = filled[index] >= limits.TINY_CELL_PIXELS.value
        if index < expected and not has_art:
            findings.append(finding("empty_cell", f"빈 칸: {name}", value=int(filled[index]),
                                    limit=limits.TINY_CELL_PIXELS, next_action="그 칸을 다시 생성하세요."))
        elif index >= expected and has_art:
            findings.append(finding("extra_frame", f"비어야 할 칸에 그림이 있습니다: {name}",
                                    limit=limits.TINY_CELL_PIXELS, next_action="--frames 값과 시트를 확인하세요."))

    frames = []
    claimed = assigned >= 0
    for index in range(cells):
        part = assigned == index
        if not part.any():
            continue
        # keep the faint rim (alpha 1..15) that sits right next to this frame
        rim = ndimage.binary_dilation(part, structure=EIGHT, iterations=2) & ~claimed & (rgba[..., 3] > 0)
        pixels = part | rim
        claimed |= rim
        py, px = np.nonzero(pixels)
        y0, y1, x0, x1 = py.min(), py.max() + 1, px.min(), px.max() + 1
        crop = np.where(pixels[y0:y1, x0:x1, None], rgba[y0:y1, x0:x1], 0).astype(np.uint8)
        r, c = divmod(index, cols)
        frames.append(Frame(r, c, crop, int(x0 - xs[c]), int(y0 - ys[r]), part[y0:y1, x0:x1].copy()))

    lost = int(mask.sum()) - sum(int(f.mask.sum()) for f in frames)
    if lost:
        findings.append(finding("pixel_loss", f"분리 과정에서 그림 화소 {lost}개가 빠졌습니다.", level="fail",
                                value=lost, next_action="natjang 버그입니다. 입력과 함께 알려 주세요."))
    return frames, findings
