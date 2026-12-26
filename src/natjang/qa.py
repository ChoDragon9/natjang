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


def has_solid(rgba: np.ndarray) -> bool:
    """False for a faint frame, such as the last step of an effect fading out."""
    return bool((rgba[..., 3] >= limits.SOLID_ALPHA.value).any())


def best_shift(first: np.ndarray, second: np.ndarray) -> tuple[float, int, int]:
    """Best silhouette IoU of two game views over shifts of +-3 px.

    A frame with no solid pixel would have an empty silhouette, which matches any other empty
    one. Such a pair is lined up on everything that is not empty instead.
    """
    limit = int(limits.DUP_SHIFT_GAME_PX.value)
    cut = limits.SOLID_ALPHA.value if has_solid(first) and has_solid(second) else limits.EMPTY_ALPHA.value
    a = first[..., 3] >= cut
    b = second[..., 3] >= cut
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
    pixels = view[view[..., 3] >= limits.SOLID_ALPHA.value][:, :3].astype(np.int64) // 32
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


def sharpness(rgba: np.ndarray) -> float | None:
    """Variance of the 4-neighbour Laplacian of luma over the figure's interior.

    Laplacian-based measures did best under normal conditions in Pertuz et al. 2013, and are the
    most sensitive to noise. The silhouette edge is left out, so only detail inside counts.
    """
    padded = np.pad(rgba, ((1, 1), (1, 1), (0, 0)))
    solid = padded[..., 3] >= 128
    inner = solid.copy()
    for dy, dx in np.ndindex(3, 3):
        inner &= np.roll(solid, (dy - 1, dx - 1), axis=(0, 1))
    if int(inner.sum()) < limits.TINY_CELL_PIXELS.value:
        return None
    luma = padded[..., :3].astype(np.float64) @ np.array([0.299, 0.587, 0.114])  # ITU-R BT.601
    laplacian = sum(np.roll(luma, shift, axis) for shift in (1, -1) for axis in (0, 1)) - 4 * luma
    return float(laplacian[inner].var())


def sharpness_to_median(by_col: dict[int, np.ndarray]) -> dict[str, float]:
    """Each frame's sharpness over the middle value of its row. 1.0 is the row's usual."""
    values = {col: sharpness(frame) for col, frame in sorted(by_col.items())}
    values = {col: value for col, value in values.items() if value is not None}
    if len(values) < 3:
        return {}
    middle = float(np.median(list(values.values())))
    if middle <= 0:  # flat art: there is no detail to lose
        return {}
    return {str(col): round(value / middle, 3) for col, value in values.items()}


def check_row(name: str, views: list[np.ndarray], cols: list[int], motion: str, cadence: str,
              sources: dict[int, np.ndarray], fade_warn: float | None = None) -> tuple[dict, list[dict]]:
    """``views[i]`` is the frame of column ``cols[i]``; ``sources`` holds the frames before resizing."""
    by_col = dict(zip(cols, views))
    count = max(cols) + 1 if cols else 0
    findings: list[dict] = []
    row: dict = {"warn": False}
    apart = colour_to_median(by_col)
    if apart:
        row["colour_l1_to_median"] = apart  # keyed by column, so a gap stays a gap

    # taken from the frame before resizing: thin solid art can turn soft at game size
    soft = {str(col): peak for col in cols
            if 0 < (peak := int(sources.get(col, by_col[col])[..., 3].max())) < limits.SOLID_ALPHA.value}
    if soft:
        findings.append(finding(
            "soft_alpha_only",
            f"{name}행: {', '.join(soft)}번 열(0부터)은 반투명한 화소뿐입니다. 사라지는 이펙트 프레임이면 정상이고, 오류가 아닙니다.",
            level="note", value={"row": name, "max_alpha": soft}, limit=limits.SOLID_ALPHA,
            next_action="몸이 있어야 할 프레임이면 strip.png에서 흐려진 것이 아닌지 확인하세요."))

    for label, pair in (("diff_0_1", (0, 1)), ("diff_0_2", (0, 2))):
        if pair[0] in by_col and pair[1] in by_col:
            _, dx, dy = best_shift(by_col[pair[0]], by_col[pair[1]])
            row[label] = change_rate(by_col[pair[0]], by_col[pair[1]], dx, dy)

    strides = stride_pair(count, cadence) if motion == "walk" and count >= 4 and count % 2 == 0 else None
    unjudged: list[list[int]] = []
    for i, j in pairs_for(count, motion, cadence):
        if i not in by_col or j not in by_col:
            continue
        iou, dx, dy = best_shift(by_col[i], by_col[j])
        colour = float(np.abs(colour_histogram(by_col[i]) - colour_histogram(by_col[j])).sum())
        solid = has_solid(by_col[i]), has_solid(by_col[j])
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
                row["stride_check"] = "undetermined" if alike or not all(solid) else "differs"
        elif not any(solid):
            # The sourced rule only looks at solid pixels. Without any, only an exact copy is certain.
            seen = bool((by_col[i][..., 3] >= limits.EMPTY_ALPHA.value).any())
            if seen and np.array_equal(by_col[i], _shift(by_col[j], dx, dy)):
                findings.append(finding("near_duplicate", f"{name}행: 반투명한 {i}번과 {j}번 프레임이 완전히 같습니다.",
                                        value=value, next_action="그 행을 다시 생성하세요."))
            else:
                unjudged.append([i, j])
        elif alike:
            findings.append(finding("near_duplicate", f"{name}행: {i}번과 {j}번 프레임이 거의 같습니다.",
                                    value=value, limit=limits.DUP_IOU, next_action="그 행을 다시 생성하세요."))
    if unjudged:
        listed = ", ".join(f"{i}-{j}" for i, j in unjudged)
        findings.append(finding(
            "duplicate_unjudged",
            f"{name}행: {listed}번 프레임 쌍은 불투명한 화소가 없어 같은 그림인지 판정하지 않았습니다.",
            level="note", value={"row": name, "pairs": unjudged}, next_action="strip.png를 눈으로 확인하세요."))
    turn = motion == "turn"  # each column is another view, with its own amount of detail
    sharp = {} if turn else sharpness_to_median(sources)
    if sharp:
        row["sharpness_to_median"] = sharp
    if fade_warn is not None and turn:
        findings.append(finding(
            "fade_unjudged", f"{name}행: 열마다 방향이 다른 시트(--motion turn)라 흐림을 비교하지 않았습니다. 흐린 장이 있어도 경고하지 않습니다.",
            level="note", value={"row": name}, next_action="strip.png를 눈으로 확인하세요."))
    elif fade_warn is not None:
        low = {col: value for col, value in sharp.items() if value < fade_warn}
        skipped = [str(col) for col in sorted(sources) if str(col) not in sharp]
        if skipped:
            findings.append(finding(
                "fade_unjudged",
                f"{name}행: {', '.join(skipped)}번 열(0부터)은 흐림을 재지 못했습니다. 잴 수 있는 프레임이 3장 미만이거나, "
                "불투명한 안쪽 화소가 64개 미만이거나, 그림에 무늬가 없는 경우입니다.",
                level="note", value={"row": name, "frames": skipped}, next_action="strip.png를 눈으로 확인하세요."))
        if low:
            findings.append(finding(
                "faded_frame", f"{name}행: {', '.join(low)}번 열(0부터)이 --fade-warn {fade_warn} 보다 흐립니다.",
                value={"row": name, "frames": low, "fade_warn": fade_warn},
                next_action="strip.png에서 그 프레임이 뭉개졌는지 확인하고, 그렇다면 그 행을 다시 만드세요."))
    row["warn"] = any(item["level"] != "note" for item in findings)
    return row, findings
