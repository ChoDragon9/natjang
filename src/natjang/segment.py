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


def pose_blobs(mask: np.ndarray) -> list[list[int]]:
    """[x, y, w, h] of each connected piece big enough to be a pose of its own (S52), largest first."""
    labels, count = ndimage.label(mask, structure=EIGHT)
    if not count:
        return []
    sizes = np.bincount(labels.ravel())[1:]
    seed = max(limits.POSE_BLOB_MIN.value, limits.POSE_BLOB_SHARE.value * sizes.max())
    spots = ndimage.find_objects(labels)
    return [[int(xs.start), int(ys.start), int(xs.stop - xs.start), int(ys.stop - ys.start)]
            for ys, xs in (spots[i] for i in np.argsort(-sizes, kind="stable") if sizes[i] >= seed)]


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

    faint = (rgba[..., 3] > 0) & ~claimed
    if ignore is not None:
        faint &= ~ignore
    drawn = {f.row * cols + f.col for f in frames}
    for index in range(min(expected, cells)):
        left_out = rgba[..., 3][faint & (cell_of == index)] if index not in drawn else []
        if len(left_out):  # there was something, and nothing of it reaches the output
            findings.append(finding(
                "faint_frame_dropped",
                f"r{index // cols}c{index % cols}: 입력에 아주 흐린 화소(최대 알파 {int(left_out.max())})가 있었지만 "
                "전부 빈 것으로 보아 결과 칸이 비었습니다.",
                value={"pixels": len(left_out), "max_alpha": int(left_out.max())},
                next_action="이펙트의 마지막 장이면 더 진하게 다시 만드세요. 얼룩이면 빈 칸이 맞는지만 확인하세요."))

    lost = int(mask.sum()) - sum(int(f.mask.sum()) for f in frames)
    if lost:
        findings.append(finding("pixel_loss", f"분리 과정에서 그림 화소 {lost}개가 빠졌습니다.", level="fail",
                                value=lost, next_action="natjang 버그입니다. 입력과 함께 알려 주세요."))
    return frames, findings


def recut(frame: Frame, rgba: np.ndarray, left: int, top: int) -> Frame | None:
    """The same frame taken from a changed picture: it keeps the pixels it owned, so a piece that lost
    its link does not move to the next cell. None if nothing of it is left."""
    height, width = frame.mask.shape
    part = rgba[top:top + height, left:left + width]
    mask = frame.mask & art_mask(part)
    if not mask.any():
        return None
    pixels = (frame.rgba[..., 3] > 0) & (part[..., 3] > 0)
    ys, xs = np.nonzero(pixels)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    crop = np.where(pixels[y0:y1, x0:x1, None], part[y0:y1, x0:x1], 0).astype(np.uint8)
    return Frame(frame.row, frame.col, crop, int(frame.x + x0), int(frame.y + y0), mask[y0:y1, x0:x1].copy())


def drop_specks(frame: Frame, smallest: int) -> tuple[Frame, int, int]:
    """Without the connected pieces below ``smallest`` px; the largest piece always stays.
    Returns (frame, pieces dropped, pixels dropped)."""
    labels, count = ndimage.label(frame.mask, structure=EIGHT)
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    sizes[0] = 0
    small = sizes < smallest
    small[0] = False
    small[int(sizes.argmax())] = False
    if not small.any():
        return frame, 0, 0
    mask = frame.mask & ~small[labels]
    # the faint rim (alpha 1..15) goes with the piece it surrounded
    pixels = mask | (~frame.mask & ndimage.binary_dilation(mask, structure=EIGHT, iterations=2)
                     & (frame.rgba[..., 3] > 0))
    ys, xs = np.nonzero(pixels)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    crop = np.where(pixels[y0:y1, x0:x1, None], frame.rgba[y0:y1, x0:x1], 0).astype(np.uint8)
    kept = Frame(frame.row, frame.col, crop, int(frame.x + x0), int(frame.y + y0), mask[y0:y1, x0:x1].copy())
    return kept, int(small.sum()), int(sizes[small].sum())
