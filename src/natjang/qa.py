"""Animation checks on aligned frames. Only sourced limits decide a warning.

The near-duplicate rule (best-shift silhouette IoU and 512-bin colour histogram L1)
follows agent-sprite-forge sheet_qc.py, MIT License, Copyright (c) 2026 0x0funky.
"""

from __future__ import annotations

import numpy as np
from PIL import Image

from . import limits
from .report import finding

DPR = 2  # output pixels per game pixel


def game_view(cell: np.ndarray) -> np.ndarray:
    """An output cell at game size (1 px = 1 game px)."""
    size = (max(1, cell.shape[1] // DPR), max(1, cell.shape[0] // DPR))
    return np.array(Image.fromarray(cell).resize(size, Image.BOX))


def _shift(image: np.ndarray, dx: int, dy: int) -> np.ndarray:
    pad = int(limits.DUP_SHIFT_GAME_PX.value)
    padded = np.pad(image, ((pad, pad), (pad, pad)) + ((0, 0),) * (image.ndim - 2))
    height, width = image.shape[:2]
    return padded[pad - dy:pad - dy + height, pad - dx:pad - dx + width]


def best_shift(first: np.ndarray, second: np.ndarray) -> tuple[float, int, int]:
    """Best silhouette IoU of two game views over shifts of +-3 px."""
    limit = int(limits.DUP_SHIFT_GAME_PX.value)
    a = first[..., 3] >= 128
    b = second[..., 3] >= 128
    best = (-1.0, 0, 0)
    for dy in range(-limit, limit + 1):
        for dx in range(-limit, limit + 1):
            moved = _shift(b, dx, dy)
            union = int((a | moved).sum())
            iou = int((a & moved).sum()) / union if union else 1.0
            if iou > best[0]:
                best = (iou, dx, dy)
    return best


def colour_histogram(view: np.ndarray) -> np.ndarray:
    pixels = view[view[..., 3] >= 128][:, :3].astype(np.int64) // 32
    counts = np.bincount(pixels[:, 0] * 64 + pixels[:, 1] * 8 + pixels[:, 2], minlength=512).astype(np.float64)
    return counts / max(1.0, counts.sum())


def change_rate(first: np.ndarray, second: np.ndarray, dx: int, dy: int) -> float:
    """% of the two figures' union whose pixels differ by more than 25. Reported, never judged."""
    moved = _shift(second, dx, dy)
    union = (first[..., 3] >= limits.EMPTY_ALPHA.value) | (moved[..., 3] >= limits.EMPTY_ALPHA.value)
    if not union.any():
        return 0.0
    differs = (np.abs(first.astype(np.int16) - moved.astype(np.int16)) > limits.PLAN_DIFF_PIXEL.value).any(axis=2)
    return round(float(differs[union].mean()) * 100, 1)


def pairs_for(count: int, motion: str, cadence: str) -> list[tuple[int, int]]:
    """Frame pairs that should differ: neighbours (with the loop) and the two strides."""
    if motion == "idle" or count < 2:
        return []
    pairs = {(i, i + 1) for i in range(count - 1)}
    if motion == "walk" and count > 2:
        pairs.add((0, count - 1))
    if motion == "walk" and count >= 4 and count % 2 == 0:
        pairs.add(stride_pair(count, cadence))
    return sorted(pairs)


def stride_pair(count: int, cadence: str) -> tuple[int, int]:
    """contact-first: 0 and half. neutral-first: quarter and three quarters."""
    half = count // 2
    start = 0 if cadence == "contact" else count // 4
    return (start, start + half)


def colour_to_median(by_col: dict[int, np.ndarray]) -> dict[str, float]:
    """For each frame of a row, the colour L1 distance (0 to 2) to the row's median histogram.

    The measure is agent-sprite-forge's ``colour_l1_to_median``, which has no cut-off, so the
    values are reported and never judged. Below three drawn frames there is no majority to
    compare with, and nothing is reported.
    """
    histograms = {col: colour_histogram(view) for col, view in sorted(by_col.items())}
    histograms = {col: h for col, h in histograms.items() if h.any()}  # no solid pixel, no colour
    if len(histograms) < 3:
        return {}
    median = np.median(np.stack(list(histograms.values())), axis=0)
    if not median.any():  # no colour that most frames share: nothing to measure from
        return {}
    median /= float(median.sum())
    return {str(col): round(float(np.abs(h - median).sum()), 4) for col, h in histograms.items()}


def check_row(name: str, views: list[np.ndarray], cols: list[int], motion: str, cadence: str) -> tuple[dict, list[dict]]:
    """``views[i]`` is the frame of column ``cols[i]``."""
    by_col = dict(zip(cols, views))
    count = max(cols) + 1 if cols else 0
    findings: list[dict] = []
    row: dict = {"warn": False}
    apart = colour_to_median(by_col)
    if apart:
        row["colour_l1_to_median"] = apart  # keyed by column, so a gap stays a gap

    for label, pair in (("diff_0_1", (0, 1)), ("diff_0_2", (0, 2))):
        if pair[0] in by_col and pair[1] in by_col:
            _, dx, dy = best_shift(by_col[pair[0]], by_col[pair[1]])
            row[label] = change_rate(by_col[pair[0]], by_col[pair[1]], dx, dy)

    strides = stride_pair(count, cadence) if motion == "walk" and count >= 4 and count % 2 == 0 else None
    for i, j in pairs_for(count, motion, cadence):
        if i not in by_col or j not in by_col:
            continue
        iou, dx, dy = best_shift(by_col[i], by_col[j])
        colour = float(np.abs(colour_histogram(by_col[i]) - colour_histogram(by_col[j])).sum())
        alike = iou >= limits.DUP_IOU.value and colour <= limits.DUP_COLOUR_L1.value
        value = {"row": name, "pair": [i, j], "iou": round(iou, 4), "colour_l1": round(colour, 4)}
        if (i, j) == strides:
            # A correct left/right swap has the same outline and the same colours, so the
            # near-duplicate rule cannot judge it. Only an exact copy is certain.
            moved = _shift(by_col[j], dx, dy)
            if np.array_equal(by_col[i], moved):
                row["stride_check"] = "same"
                findings.append(finding(
                    "stride_same",
                    f"{name}행: {i}번과 {j}번(양발 접지)이 완전히 같습니다. 같은 자세이거나 두 다리 색이 같습니다.",
                    value=value, next_action="strip.png에서 앞다리가 바뀌는지 확인하고, 아니면 그 행을 다시 생성하세요."))
            else:
                row["stride_check"] = "undetermined" if alike else "differs"
        elif alike:
            findings.append(finding("near_duplicate", f"{name}행: {i}번과 {j}번 프레임이 거의 같습니다.",
                                    value=value, limit=limits.DUP_IOU, next_action="그 행을 다시 생성하세요."))
    row["warn"] = bool(findings)
    return row, findings
