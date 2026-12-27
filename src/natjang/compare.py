"""natjang compare: motion frames beside one still of the same character.

The motion comes as a packed natjang atlas, a sheet, one file per frame, or boxes on one picture (given
one by one or as a list). The still is a picture of its own, a box, or one of the frames.

A report for a person or an agent: a picture and values, never a verdict. Whether a frame is "too
different" is for the eye, as when drawings are held against a model sheet; the exit code does not change.

The head match follows agent-sprite-forge sheet_qc.py (``head_ratios``), MIT License,
Copyright (c) 2026 0x0funky. See THIRD_PARTY_NOTICES.md. Differences: the scale found is given against
the still itself, not against the median of the frames, and it is searched over a wider range.

Everything drawn counts, weapons and effects included: "head" means the top 35% of what is there.
"""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from PIL import Image, ImageDraw
from scipy import ndimage

from . import atlas, atlas_preview, chroma, inputs, limits, manifest, qa, rects, report, segment, watermark
from .chroma import EIGHT
from .report import NatjangError, finding

SCALES = tuple(round(0.50 + 0.02 * step, 2) for step in range(76))  # sheet_qc searches 0.90..1.10
HEAD_PIXELS = 32.0  # sheet_qc reduces until the head band is about this tall
HEAD_WIDTH = 96     # reduced pixels matched at most, around the crown: a bound on memory, not a threshold
PER_LINE = 12       # frames on one line of the picture
TILE_MIN, TEXT = 104, 12  # room for the values under a picture
VALUES = ("head_scale", "head_residual", "height_ratio", "width_ratio", "colour_l1")
IDLE = re.compile(r"(^|[_\- ])(idle|stand|still)$", re.IGNORECASE)


# ---------------------------------------------------------------- measuring

def _solid(rgba: np.ndarray) -> np.ndarray:
    """The solid pixels, without specks: one stray pixel would set the height and width of a figure."""
    solid = rgba[..., 3] >= limits.SOLID_ALPHA.value
    labels, count = ndimage.label(solid, structure=EIGHT)
    if count < 2:
        return solid
    big = np.bincount(labels.ravel()) >= limits.TINY_CELL_PIXELS.value
    big[0] = False
    return big[labels] if big.any() else solid


def _extent(rgba: np.ndarray) -> tuple[int, int, int, int] | None:
    """(left, top, right, bottom) of the solid pixels."""
    solid = _solid(rgba)
    rows, columns = np.flatnonzero(solid.any(axis=1)), np.flatnonzero(solid.any(axis=0))
    if not rows.size:
        return None
    return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


def _head(rgba: np.ndarray) -> dict:
    """The top of the body (HEAD_FRACTION of its height) and the middle of its crown."""
    solid = _solid(rgba)
    rows = np.flatnonzero(solid.any(axis=1))
    top, bottom = int(rows[0]), int(rows[-1]) + 1
    last = top + max(1, int((bottom - top) * limits.HEAD_FRACTION.value + 0.5))
    band = solid[top:last]
    columns = np.flatnonzero(band.any(axis=0))
    xs = np.nonzero(band[:max(1, int(round(0.3 * (last - top))))])[1]
    return {"box": (int(columns[0]), top, int(columns[-1]) + 1, last),
            "crown": float(xs.mean()) + 0.5 if xs.size else (columns[0] + columns[-1] + 1) / 2}


def _reduce(rgba: np.ndarray, factor: int) -> np.ndarray:
    """Box-average by factor, padding the far edges so that nothing is lost."""
    if factor <= 1:
        return rgba.astype(np.float32)
    height, width = -(-rgba.shape[0] // factor), -(-rgba.shape[1] // factor)
    full = np.zeros((height * factor, width * factor, 4), np.uint8)
    full[:rgba.shape[0], :rgba.shape[1]] = rgba
    return np.asarray(Image.fromarray(full).resize((width, height), Image.BOX), dtype=np.float32)


def _premultiplied(pixels: np.ndarray) -> np.ndarray:
    return pixels[..., :3] * (pixels[..., 3:4] / 255.0)


def _histogram(view: np.ndarray) -> np.ndarray:
    """sheet_qc's 8 levels a channel, with each pixel shared between the two nearest levels, so that one
    step of colour does not move it from one bin to another."""
    pixels = view[view[..., 3] >= limits.SOLID_ALPHA.value][:, :3].astype(np.float64)
    place = np.clip(pixels / 32.0 - 0.5, 0, 7)
    low = np.minimum(place.astype(np.int64), 6)
    part = place - low
    counts = np.zeros(512)
    for corner in range(8):
        step = np.array([corner >> 2 & 1, corner >> 1 & 1, corner & 1])
        index = low + step
        weight = np.where(step, part, 1 - part).prod(axis=1)
        counts += np.bincount(index[:, 0] * 64 + index[:, 1] * 8 + index[:, 2], weights=weight, minlength=512)
    return counts / max(1.0, counts.sum())


def _best(padded: np.ndarray, solid: np.ndarray, pad: int, template: np.ndarray, mask: np.ndarray,
          top: int, left: int, reach: int) -> tuple[float, int, int]:
    """(mean colour difference, top, left) of the best placement within reach of (top, left)."""
    height, width = mask.shape
    ry, rx = top - reach + pad, left - reach + pad
    if ry < 0 or rx < 0 or ry + height + 2 * reach > solid.shape[0] or rx + width + 2 * reach > solid.shape[1]:
        return np.inf, top, left
    around = np.s_[ry:ry + height + 2 * reach, rx:rx + width + 2 * reach]
    windows = sliding_window_view(padded[around], (height, width), axis=(0, 1))
    union = sliding_window_view(solid[around], (height, width), axis=(0, 1))
    wanted = template.transpose(2, 0, 1)
    best = (np.inf, top, left)
    for row in range(windows.shape[0]):  # a row at a time, to hold memory down
        difference = np.abs(windows[row] - wanted[None]).mean(axis=1)
        both = union[row] | mask
        score = (difference * both).sum(axis=(-1, -2)) / np.maximum(both.sum(axis=(-1, -2)), 1)
        column = int(np.argmin(score))
        if score[column] < best[0]:
            best = (float(score[column]), top - reach + row, left - reach + column)
    return best


class Still:
    """The head of the still picture, ready to be looked for in frames. ``resize`` brings a still drawn
    for another cell size to the frames' size first; its scale then says nothing and is not given."""

    def __init__(self, rgba: np.ndarray, resize: float = 1.0):
        self.templates = []
        if resize != 1.0:
            size = tuple(max(1, round(side * resize)) for side in (rgba.shape[1], rgba.shape[0]))
            rgba = np.array(Image.fromarray(np.ascontiguousarray(rgba)).resize(size, Image.LANCZOS))
        if _extent(rgba) is None:
            return
        head = _head(rgba)
        x0, y0, x1, y1 = head["box"]
        f = self.factor = max(1, int(round((y1 - y0) / HEAD_PIXELS)))
        width, height = (x1 - x0) // f, (y1 - y0) // f
        if min(width, height) < 4:  # too small a head to match
            return
        if width > HEAD_WIDTH:  # a lying or very wide figure: keep the part around the crown
            x0 = int(min(max(x0, head["crown"] - HEAD_WIDTH * f / 2), x1 - HEAD_WIDTH * f))
            width = HEAD_WIDTH
        cut = _reduce(rgba[y0:y0 + height * f, x0:x0 + width * f], f)  # the head's own corner is the grid
        cut = np.clip(cut + 0.5, 0, 255).astype(np.uint8)
        self.offset = x0 - head["crown"]
        for scale in SCALES:
            size = (max(4, round(cut.shape[1] * scale)), max(4, round(cut.shape[0] * scale)))
            scaled = np.asarray(Image.fromarray(cut).resize(size, Image.BOX), dtype=np.float32)
            self.templates.append((scale, _premultiplied(scaled), scaled[..., 3] >= limits.SOLID_ALPHA.value))

    def match(self, rgba: np.ndarray) -> tuple[float, float] | None:
        """(head scale, mean colour difference of the best match), or None where it cannot be matched."""
        if not self.templates:
            return None
        unit = self.templates[SCALES.index(1.0)]
        search = max(3, int(round(0.15 * max(unit[2].shape))))
        pad = search + 3 + max(max(item[2].shape) for item in self.templates)
        head, f = _head(rgba), self.factor
        expected_left, expected_top = int(np.floor(head["crown"] + self.offset + 0.5)), head["box"][1]
        best_place = None
        # the grid of the reduction is laid where the head is expected, and half a step off it
        for shift_y, shift_x in sorted({(y, x) for y in (0, f // 2) for x in (0, f // 2)}):
            oy, ox = (expected_top + shift_y) % f, (expected_left + shift_x) % f
            reduced = _reduce(rgba[oy:, ox:], f)
            padded = np.pad(_premultiplied(reduced), ((pad, pad), (pad, pad), (0, 0)))
            solid = np.pad(reduced[..., 3] >= limits.SOLID_ALPHA.value, pad)
            top, left = (expected_top - oy) // f, (expected_left - ox) // f
            score, found_top, found_left = _best(padded, solid, pad, unit[1], unit[2], top, left, search)
            if np.isfinite(score) and (best_place is None or score < best_place[0]):
                best_place = (score, padded, solid, found_top, found_left, left, ox)
        if best_place is None:
            return None
        _, padded, solid, found_top, found_left, left, ox = best_place
        best = (np.inf, 1.0)
        for scale, template, mask in self.templates:
            at = int(np.floor((head["crown"] - ox + self.offset * scale) / f + 0.5)) + found_left - left
            score = _best(padded, solid, pad, template, mask, found_top, at, 3)[0]
            if score < best[0] or score == best[0] and abs(scale - 1) < abs(best[1] - 1):
                best = (score, scale)
        return (best[1], round(best[0], 3)) if np.isfinite(best[0]) else None


def values_of(still: np.ndarray, frames: list[np.ndarray], same: list[bool]) -> list[dict]:
    """The values of every frame against the still. ``same`` says, per frame, that both have one pixel
    scale; without it the values of size are left empty."""
    empty = {**dict.fromkeys(VALUES), "head_scale_at_limit": False}
    base = _extent(still)
    extents = [_extent(frame) for frame in frames]
    tall = [e[3] - e[1] for e in extents if e]
    if base is None or not tall:
        return [dict(empty) for _ in frames]
    matchers: dict[bool, Still] = {}
    histogram = _histogram(still)
    result = []
    for frame, here, like in zip(frames, extents, same):
        entry = dict(empty)
        if here:
            entry["colour_l1"] = round(float(np.abs(_histogram(frame) - histogram).sum()), 4)
            if like:
                entry["height_ratio"] = round((here[3] - here[1]) / (base[3] - base[1]), 3)
                entry["width_ratio"] = round((here[2] - here[0]) / (base[2] - base[0]), 3)
            if like not in matchers:
                matchers[like] = Still(still, 1.0 if like else float(np.median(tall)) / (base[3] - base[1]))
            if matched := matchers[like].match(frame):
                entry["head_residual"] = matched[1]
                if like:
                    entry["head_scale"] = matched[0]
                    entry["head_scale_at_limit"] = matched[0] in (SCALES[0], SCALES[-1])
        result.append(entry)
    return result


# ---------------------------------------------------------------- reading the atlas

def cell_of(pages: list[np.ndarray], sprite: dict) -> np.ndarray:
    """The sprite put back into the cell it was cut from."""
    cell = np.zeros((sprite["oh"], sprite["ow"], 4), np.uint8)
    drawn = atlas_preview._cut(pages, sprite)
    x, y = sprite["ox"], sprite["oy"]
    left, top = max(0, -x), max(0, -y)
    w, h = min(sprite["w"], sprite["ow"] - x) - left, min(sprite["h"], sprite["oh"] - y) - top
    if w > 0 and h > 0:
        cell[y + top:y + top + h, x + left:x + left + w] = drawn[top:top + h, left:left + w]
    return cell


# ---------------------------------------------------------------- which still for which motion

def _stem(label: str) -> str:
    return label.split("/")[0]


def _side(label: str) -> str:
    return label.split("/")[1] if "/" in label else ""


def _under(label: str, name: str) -> bool:
    return label == name or label.startswith(tuple(name + mark for mark in "_-/ "))


def _named(still: str, motion: str) -> int:
    """How much of a motion's name a single picture's name stands for; -1 if none. "hero" stands for
    "hero_walk", as do "hero_idle"; "idle" alone stands for every motion."""
    name = _stem(still)
    for candidate in (name, IDLE.sub("", name)):
        if candidate and _under(_stem(motion), candidate):
            return len(candidate)
    return 0 if not IDLE.sub("", name) else -1


def _meant(label: str, name: str) -> bool:
    return _under(label, name) or label.split("/")[-1] == name


def choose(groups: dict[str, list[str]], base: str | None, focus: list[str] | None,
           outside: bool) -> list[tuple[str, str | None, str]]:
    """(motion, frame used as its still, how it was chosen) for each motion to show. ``groups`` maps a
    motion to its frame names; ``outside`` means the still was handed over on its own."""
    for name in focus or []:
        if not any(_meant(label, name) for label in groups):
            raise NatjangError("focus_not_found", f"--focus {name}: 그런 동작이 없습니다.",
                               f"있는 동작: {', '.join(list(groups)[:12])}")
    shown = [g for g in groups if not focus or any(_meant(g, f) for f in focus)]
    if outside:
        return [(g, None, "given") for g in shown]
    motions = [g for g in shown if len(groups[g]) > 1]
    if base is not None:
        frames = [f for listed in groups.values() for f in listed]
        exact = [f for f in frames if f == base] or [f for f in frames if Path(f).stem == base]
        named = [g for g in groups if g == base] or [g for g in groups if _stem(g) == base] \
            or [g for g in groups if _meant(g, base)]
        if len(exact) > 1 or not (exact or named):
            raise NatjangError("base_not_found",
                               f"--base {base}: 그런 프레임이나 동작이 {'여럿' if exact else '없'}습니다.",
                               f"있는 동작: {', '.join(list(groups)[:12])}. 프레임: {', '.join(frames[:12])}")
        chosen = []
        for g in motions or shown:
            still = exact[0] if exact else groups[next((n for n in named if _side(n) == _side(g)), named[0])][0]
            if groups[g] != [still]:
                chosen.append((g, still, "given"))
        return chosen
    stills = [g for g in groups if len(groups[g]) == 1]
    chosen = []
    for g in motions:
        found = [s for s in stills if _named(s, g) >= 0]
        if found:
            best = max(found, key=lambda s: (_named(s, g), _side(s) == _side(g)))
            chosen.append((g, groups[best][0], "same_name"))
        else:
            chosen.append((g, groups[g][0], "first_frame"))
    return chosen


# ---------------------------------------------------------------- picture

def _short(name: str, entry: dict) -> list[str]:
    def number(key, form="{:.2f}"):
        return "-" if entry[key] is None else form.format(entry[key])
    limit = "!" if entry["head_scale_at_limit"] else ""
    label = name.encode("ascii", "replace").decode()
    return [label if len(label) <= 16 else "~" + label[-15:],
            f"head {number('head_scale')}{limit} d{number('head_residual', '{:.0f}')}",
            f"h {number('height_ratio')} c{number('colour_l1')}"]


def picture(rows: list[dict], bg: str) -> tuple[bytes, int]:
    """For each motion: the still, a line, then the frames, all on one ground line. Each picture of a row
    is (art, x of its anchor, y of its anchor)."""
    plans = []
    for row in rows:
        arts = [art for art, _, _ in row["pictures"]]
        anchors = [(ax, by) for _, ax, by in row["pictures"]]
        if not row["same_scale"]:  # drawn at the frames' height, so that the two can be looked at
            factor = float(np.median([a.height for a in arts[1:]])) / max(1, arts[0].height)
            arts[0] = arts[0].resize((max(1, round(arts[0].width * factor)), max(1, round(arts[0].height * factor))),
                                     Image.LANCZOS)
            anchors[0] = (anchors[0][0] * factor, anchors[0][1] * factor)
        places = [(-round(ax), -round(by), art) for (ax, by), art in zip(anchors, arts)]
        left = min(x for x, _, _ in places)
        right = max(x + art.width for x, _, art in places)
        top = min(y for _, y, _ in places)
        bottom = max(0, *(y + art.height for _, y, art in places))
        tile = max(TILE_MIN, right - left + atlas_preview.SPACE)
        labels = [_short(n, v) for n, v in zip(row["names"], row["values"])]
        for start in range(0, len(labels), PER_LINE):
            here = [places[0]] + places[1 + start:1 + start + PER_LINE]
            size = (tile * len(here) + atlas_preview.SPACE, atlas_preview.LABEL + bottom - top + 3 * TEXT + 4)
            plans.append((row, here, labels[start:start + PER_LINE], left, top, right, tile, size))

    def one(i):
        row, places, labels, left, top, right, tile, size = plans[i]
        layer = Image.new("RGBA", size)
        for k, (x, y, art) in enumerate(places):
            start = k * tile + (atlas_preview.SPACE if k else 0) + (tile - (right - left)) // 2
            layer.alpha_composite(art, (start + x - left, atlas_preview.LABEL + y - top))
        image = atlas_preview._over(np.asarray(layer), bg)
        draw = ImageDraw.Draw(image)
        ground = atlas_preview.LABEL - top
        draw.line([0, ground, size[0], ground], fill=atlas_preview.LINE)
        draw.line([tile + 4, 0, tile + 4, size[1]], fill=atlas_preview.OUTLINE, width=2)  # after the still
        how = "" if row["same_scale"] else " (still resized)"
        atlas_preview._text(draw, (2, 1), f"{row['label']}  still: {row['still']}{how}")
        for k, lines in enumerate(labels, start=1):
            for n, text in enumerate(lines):
                atlas_preview._text(draw, (k * tile + atlas_preview.SPACE, size[1] - (3 - n) * TEXT - 2), text)
        return image

    return atlas_preview._stack([p[-1] for p in plans], one)


# ---------------------------------------------------------------- reading what was handed over

def _note(findings: list[dict], code: str, message: str, **extra) -> None:
    findings.append(finding(code, message, level="note", **extra))


def _some(names: list[str]) -> str:
    return ", ".join(names[:8]) + (f" 외 {len(names) - 8}개" if len(names) > 8 else "")


def _natural(name: str) -> list:
    return [int(v) if v.isdigit() else v for v in re.split(r"(\d+)", name)]


def _fresh(name: str, used) -> str:
    result, i = name, 2
    while result in used:
        result, i = f"{name} ({i})", i + 1
    return result


def _keyed(source: inputs.Source, key: str, findings: list[dict]) -> np.ndarray:
    """One picture with its backdrop cut."""
    from . import pipeline  # here: pipeline is not needed for an atlas

    rgba = inputs.decode(source).rgba
    background = pipeline._background(rgba, key)
    if background.kind == "unknown":
        raise NatjangError("background_unknown", f"{source.name}: 배경이 초록, 마젠타, 투명 중 무엇인지 알 수 없습니다.",
                           "배경 없는 그림이나 단색 초록/마젠타 배경 그림을 주세요. --key 로 지정할 수도 있습니다.")
    mark = watermark.find(rgba)
    if mark is not None and mark.score >= limits.MARK_SNAP.value:
        _note(findings, "compare_mark_seen", "별 마크가 보입니다. 지우지 않고 재므로 값에 섞일 수 있습니다.",
              file=source.name, next_action="먼저 process --remove-mark --keyed-png 로 지운 그림을 주세요.")
    return chroma.cut(rgba, background, chroma.Keying()).rgba


def _box(picture_: np.ndarray, box: tuple[int, int, int, int], option: str) -> np.ndarray:
    x, y, w, h = box
    if x + w > picture_.shape[1] or y + h > picture_.shape[0]:
        raise NatjangError("box_outside", f"{option} {x},{y},{w},{h}: 그림 {picture_.shape[1]}x{picture_.shape[0]} 밖입니다.",
                           "x,y,너비,높이를 그림 안으로 적으세요.")
    return picture_[y:y + h, x:x + w]


def _art(cell: np.ndarray, ground: float | None = None) -> tuple[Image.Image, float, float]:
    """A cell picture cut to what is drawn, anchored on its middle and on the ground line (its own lowest
    solid pixel unless one is given)."""
    ys, xs = np.nonzero(cell[..., 3])
    if not ys.size:
        return Image.new("RGBA", (1, 1)), 0, 0
    left, top, right, bottom = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    x0, _, x1, own = _extent(cell) or (left, top, right, bottom)
    ground = own if ground is None else ground
    return Image.fromarray(np.ascontiguousarray(cell[top:bottom, left:right])), (x0 + x1) / 2 - left, ground - top


def _sheet_groups(rgba: np.ndarray, name: str, grid, findings: list[dict]) -> list[tuple[str, list]]:
    """(label, [(frame name, cell picture)]) for each row of a sheet."""
    cols, rows = grid or segment.detect_grid(segment.art_mask(rgba))
    if not grid:
        _note(findings, "grid_guessed", f"{name}: 격자를 {cols}x{rows}로 추정했습니다.", file=name,
              next_action="격자를 알면 --grid 열x행 으로 주세요.")
    if cols > rgba.shape[1] or rows > rgba.shape[0]:
        raise NatjangError("bad_grid", f"격자 {cols}x{rows}가 이미지보다 큽니다.", "--grid 를 확인하세요.")
    xs, ys = segment.edges(rgba.shape[1], cols), segment.edges(rgba.shape[0], rows)
    frames, found = segment.split(rgba, cols, rows)
    findings += [{**f, "level": "note", "file": name} for f in found if f["code"] == "merged_frames"]
    result, empty = [], []
    for r in range(rows):
        cells = []
        for frame in sorted((f for f in frames if f.row == r), key=lambda f: f.col):
            cell = np.zeros((ys[r + 1] - ys[r], xs[frame.col + 1] - xs[frame.col], 4), np.uint8)
            h, w = frame.rgba.shape[:2]
            x0, y0 = max(0, frame.x), max(0, frame.y)
            x1, y1 = min(cell.shape[1], frame.x + w), min(cell.shape[0], frame.y + h)
            if x1 > x0 and y1 > y0:
                cell[y0:y1, x0:x1] = np.where(frame.mask[..., None], frame.rgba, 0)[y0 - frame.y:y1 - frame.y,
                                                                                    x0 - frame.x:x1 - frame.x]
            cells.append((f"r{r}c{frame.col}", cell))
        empty += [f"r{r}c{c}" for c in range(cols) if not any(n == f"r{r}c{c}" and a[..., 3].any() for n, a in cells)]
        result.append((Path(name).stem if rows == 1 else f"{Path(name).stem}/row{r}", cells))
    if empty:
        _note(findings, "compare_frames_empty", f"{name}: 그림이 없는 칸은 뺐습니다: {_some(empty)}", file=name)
    return result


def _listed_groups(rgba: np.ndarray, listed: list) -> list[tuple[str, list]]:
    """Frames named by a rectangle list, grouped by the name without its frame number. Where that leaves
    every frame on its own, the list is one motion."""
    rects.inside(listed, rgba.shape[1], rgba.shape[0])
    groups: dict[str, list] = {}
    for part in listed:
        name = re.sub(r"\.(png|jpe?g|webp|aseprite|ase)$", "", part.name, flags=re.IGNORECASE)
        label = re.sub(r"[\s_\-./#]*\(?\d+\)?$", "", name).strip() or "frames"
        groups.setdefault(label, []).append((part.name, rgba[part.area]))
    if len(groups) > 1 and all(len(cells) == 1 for cells in groups.values()):
        groups = {"frames": [cells[0] for cells in groups.values()]}
    return [(label, sorted(cells, key=lambda item: _natural(item[0]))) for label, cells in groups.items()]


def _recorded_cell(path: Path) -> tuple[int, int] | None:
    """(ow, oh) the natjang --frames-png listing beside a frame file records for it, or None. Frames
    written for the same output cell share one pixel scale however their tight crops measure, though
    the crop sizes alone (differing by more than a pixel) would say otherwise (S79)."""
    folder = path.parent
    if not folder.name.endswith("_frames"):
        return None
    listing = folder.parent / f"{folder.name[:-len('_frames')]}.frames.json"
    try:
        data = json.loads(listing.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.get("generator") != manifest.GENERATOR \
            or data.get("kind") != "frames" or data.get("schema") != 1:
        return None
    frames = data.get("frames")
    for frame in frames if isinstance(frames, list) else []:
        recorded = frame.get("file") if isinstance(frame, dict) else None
        if not isinstance(recorded, str):
            continue
        named = PurePosixPath(recorded.replace("\\", "/"))
        if named.name == path.name and named.parent.name == folder.name \
                and manifest.is_int(frame.get("ow")) and manifest.is_int(frame.get("oh")) \
                and frame["ow"] > 0 and frame["oh"] > 0:
            return frame["ow"], frame["oh"]
    return None


def _file_groups(args, paths: list[Path], read: list[Path], findings: list[dict]) -> list[tuple[str, list]]:
    """One frame per file: each folder, or folder in a zip, is one motion; loose files are one more.
    Each frame is (name, picture, its recorded output cell or None)."""
    out, singles, groups = Path(args.out).resolve(), [], []

    def keyed(sources):
        return [(s.name, _keyed(s, args.key, findings), _recorded_cell(s.origin))
                for s in sources if s.origin != out]

    for path in paths:
        found = inputs.collect(path)
        read += [s.origin for s in found if s.origin != out]
        if path.is_file() and path.suffix.lower() != ".zip":
            singles.append(found[0])
            continue
        folders: dict[str, list] = {}
        for source in found:
            folders.setdefault(source.folder, []).append(source)
        name = path.stem if path.is_file() else path.name or path.resolve().name
        for folder, sources in folders.items():
            groups.append((folder.rsplit("/", 1)[-1] or name, keyed(sorted(sources, key=lambda s: _natural(s.name)))))
        if path.is_dir() and (inside := sorted(p.name for p in path.iterdir() if p.is_dir())):
            _note(findings, "compare_folders_skipped",
                  f"{name} 안의 하위 폴더는 읽지 않았습니다: {_some(inside)}", next_action="폴더를 하나씩 주세요.")
    if singles:
        groups.insert(0, ("frames", keyed(singles)))
    return groups


def _manifest_for(paths: list[Path]) -> Path | None:
    """The natjang atlas manifest the input stands for: itself, the one in its folder, or the one beside
    the page picture that names it."""
    if len(paths) != 1:
        return None
    path = paths[0]
    if path.suffix.lower() == ".json":
        return path

    def pages(data: dict) -> list[str] | None:
        if data.get("generator") != manifest.GENERATOR or data.get("kind") != "atlas":
            return None
        listed = data.get("atlases")
        return [a.get("file") for a in listed if isinstance(a, dict)] if isinstance(listed, list) else []

    if path.is_dir():
        found, produced = [], False
        for candidate in sorted(path.glob("*.json")):
            data = atlas.read_json(candidate)
            if pages(data) is not None:
                found.append(candidate)
            produced = produced or candidate.name == "manifest.json" and data.get("generator") == manifest.GENERATOR
        if len(found) > 1:
            raise NatjangError("several_atlases", f"{path.name}에 아틀라스가 여럿입니다: {_some([c.name for c in found])}",
                               "비교할 .json 하나를 지정하세요.")
        if not found and produced:
            raise NatjangError("process_folder", f"{path.name}은 process 출력 폴더라 그대로는 비교할 수 없습니다.",
                               "그 안의 <이름>_frames 폴더를 주거나, pack 한 아틀라스를 주세요.")
        return found[0] if found else None
    if path.is_file() and path.suffix.lower() != ".zip":
        for candidate in sorted(path.parent.glob("*.json")):
            try:
                data = atlas.read_json(candidate)
            except (NatjangError, OSError):
                continue  # someone else's file beside the picture
            if path.name in (pages(data) or []):
                return candidate
    return None


def _outside_still(args, findings: list[dict]) -> tuple[str, np.ndarray, Path]:
    sources = inputs.collect(Path(args.still))
    if len(sources) != 1:
        raise NatjangError("one_still", "--still 에는 그림 한 장을 주세요.", "1프레임짜리 파일 하나를 지정하세요.")
    still, name = _keyed(sources[0], args.key, findings), sources[0].name
    if args.still_rect:
        still, name = _box(still, args.still_rect, "--still-rect"), f"{name}[{','.join(map(str, args.still_rect))}]"
    return name, still, sources[0].origin


def _solid_still(given: tuple[str, np.ndarray]) -> None:
    if _extent(given[1]) is None:
        raise NatjangError("still_empty", f"{given[0]}: 기준 그림에 진한 화소가 없습니다.", "그림이나 좌표를 확인하세요.")


def _plan(label, still_name, still, how, names, frames, same, pictures, findings) -> dict:
    values = values_of(still, frames, same)
    if lost := [n for n, v in zip(names, values) if v["colour_l1"] is None]:
        _note(findings, "compare_unmeasured", f"{label}: 진한 화소가 없어 재지 못한 프레임: {_some(lost)}")
    return {"label": label, "still": still_name, "chosen": how, "same_scale": all(same), "values": values,
            "names": names, "pictures": pictures}


def _from_files(args, findings: list[dict]) -> tuple[list[dict], list[Path]]:
    """Plans from pictures: a sheet, boxes on one picture, or one file per frame."""
    paths, read, one, listed = [Path(p) for p in args.motion], [], None, None
    for path in paths:
        if not path.exists():
            raise NatjangError("input_missing", f"입력이 없습니다: {path}", "경로를 확인하세요.")
    whole = len(paths) == 1 and paths[0].is_file() and paths[0].suffix.lower() != ".zip"
    if args.rects:
        listed = rects.parse(atlas.read_json(Path(args.rects)))
        read.append(Path(args.rects))
    if (args.rects or args.rect or args.grid) and not whole:
        raise NatjangError("one_sheet", "--grid, --rect, --rects 는 동작이 담긴 그림 한 장에 씁니다.",
                           "프레임이 파일마다 있으면 그 옵션을 빼세요.")
    if args.still and not args.still_rect and whole and Path(args.still).resolve() == paths[0].resolve():
        raise NatjangError("same_picture", "--still 과 동작이 같은 그림입니다.",
                           "--still-rect 로 기준 자리를 정하거나, --still 없이 --base 를 쓰세요.")
    if whole:
        source = inputs.collect(paths[0])[0]
        read.append(source.origin)
        one = _keyed(source, args.key, findings)
        if listed:
            groups = _listed_groups(one, listed)
        elif args.rect:
            groups = [(paths[0].stem, [(f"rect{i}", _box(one, box, "--rect")) for i, box in enumerate(args.rect)])]
        else:
            groups = _sheet_groups(one, source.name, args.grid, findings)
    else:
        groups = _file_groups(args, paths, read, findings)

    cells, named, cell_size = {}, {}, {}
    for label, listed_cells in groups:
        label = _fresh(label, named)
        keys = []
        for entry in listed_cells:  # (name, picture) from a sheet, or (name, picture, recorded cell) from files
            name, cell = entry[0], entry[1]
            if not cell[..., 3].any():
                if args.rect or listed or one is None:
                    _note(findings, "compare_frames_empty", f"{label}: 그림이 없는 프레임은 뺐습니다: {name}")
                continue
            key = _fresh(name if name not in cells else f"{label}:{name}", cells)
            cells[key] = cell
            cell_size[key] = entry[2] if len(entry) > 2 else None
            keys.append(key)
        if keys:
            named[label] = keys
    if not named:
        raise NatjangError("no_frames", "동작 입력에 그림이 있는 프레임이 없습니다.", "동작 그림과 자르는 방법을 확인하세요.")

    given, one_picture, still_cell = None, one is not None, None
    if args.still:
        name, still, origin = _outside_still(args, findings)
        given = (name, still)
        one_picture = one_picture and origin == read[-1]  # the still is in the motion picture
        still_cell = _recorded_cell(origin)
        read.append(origin)
    elif args.still_rect:
        if one is None:
            raise NatjangError("still_rect_where", "--still-rect 를 쓸 그림이 없습니다.", "--still 로 그 그림을 주세요.")
        given = (f"[{','.join(map(str, args.still_rect))}]", _box(one, args.still_rect, "--still-rect"))
    if given:
        _solid_still(given)

    plans = []
    for label, still_key, how in choose(named, args.base, args.focus, given is not None):
        names = named[label]
        still_name, still = given if given else (still_key, cells[still_key])
        frames = [cells[n] for n in names]
        # one picture has one pixel scale; separate files must at least share the canvas size, or the
        # output cell natjang's own frames.json recorded for both
        base_cell = still_cell if given else cell_size.get(still_key)
        same = [bool(args.same_scale or one_picture
                     or abs(c.shape[0] - still.shape[0]) <= 1 and abs(c.shape[1] - still.shape[1]) <= 1
                     or base_cell is not None and cell_size.get(n) == base_cell)
                for n, c in zip(names, frames)]
        # frames on one canvas size stand on one ground line, so that a jump shows as a jump
        level = None
        if len({c.shape[:2] for c in frames}) == 1 and not args.rect and not listed:
            level = float(np.median([e[3] for e in map(_extent, frames) if e] or [0]))
        pictures = [_art(still)] + [_art(c, level) for c in frames]
        plans.append(_plan(label, still_name, still, how, names, frames, same, pictures, findings))
    _left_out(named, plans, given, findings)
    return plans, read


def _left_out(groups: dict, plans: list[dict], given, findings: list[dict]) -> None:
    """Say which single pictures were compared with nothing, and when each motion was its own measure."""
    if given:
        return
    used = {p["still"] for p in plans}
    shown = {p["label"] for p in plans}
    alone = [names[0] for label, names in groups.items() if len(names) == 1 and label not in shown
             and names[0] not in used]
    if alone:
        _note(findings, "compare_still_unused", f"어느 동작의 기준으로도 쓰지 않은 한 장: {_some(alone)}",
              next_action="그 그림이 기준이면 --base 이름 을 주세요.")
    if own := [p["label"] for p in plans if p["chosen"] == "first_frame"]:
        _note(findings, "compare_first_frame", f"자기 첫 프레임을 기준으로 비교한 동작: {_some(own)}",
              next_action="1프레임 그림이 따로 있으면 --base 이름 이나 --still 파일 을 주세요.")


def _from_atlas(args, source: Path, findings: list[dict]) -> tuple[list[dict] | None, list[Path]]:
    data = atlas.read_manifest(source)
    broken, loaded = atlas.structure(data), []
    if not broken:
        loaded, broken = atlas.load_pages(data, source.parent)
    if not broken:  # values from wrong coordinates would mislead
        measured = atlas.measure_pages(data, loaded, data["gutter"])[1]
        broken = [f for f in measured if f["level"] == "fail"]
        findings += [{**f, "level": "note"} for f in measured if f["code"] == "atlas_changed"]
    if broken:
        findings += broken
        return None, []
    pages, sprites = [rgba for _, _, rgba in loaded], data["sprites"]
    read = [source] + [path for path, _, _ in loaded]
    groups = {name: list(a["frames"]) for name, a in data["animations"].items() if a["frames"]}
    moving = {f for frames in groups.values() for f in frames}
    groups.update({s: [s] for s in sprites if s not in moving and s not in groups})

    given, from_page, still_cell = None, False, None
    if args.still:
        name, still, origin = _outside_still(args, findings)
        given = (name, still)
        from_page = origin in {path.resolve() for path, _, _ in loaded}
        still_cell = _recorded_cell(origin)
        read.append(origin)
    elif args.still_rect:
        from_page = True
        if len(pages) != 1:
            raise NatjangError("still_rect_where", "페이지가 여러 장이라 좌표가 어느 장인지 알 수 없습니다.",
                               "--still 로 그 페이지 그림을 주세요.")
        given = (f"[{','.join(map(str, args.still_rect))}]", _box(pages[0], args.still_rect, "--still-rect"))
    if given:
        _solid_still(given)

    def drawn(name):
        s = sprites[name]
        return Image.fromarray(np.ascontiguousarray(atlas_preview._cut(pages, s))), s["ax"], s["by"]

    plans = []
    for label, still_key, how in choose(groups, args.base, args.focus, given is not None):
        names, frames = groups[label], [sprites[n] for n in groups[label]]
        if given:
            still_name, still, shown = given[0], given[1], _art(given[1])
            same = [bool(args.same_scale or from_page or (f["oh"], f["ow"]) == still.shape[:2]
                         or still_cell is not None and (f["ow"], f["oh"]) == still_cell) for f in frames]
        else:
            base = sprites[still_key]
            still_name, still, shown = still_key, cell_of(pages, base), drawn(still_key)
            same = [bool(args.same_scale or (f["ow"], f["oh"]) == (base["ow"], base["oh"])) for f in frames]
        plans.append(_plan(label, still_name, still, how, names, [cell_of(pages, f) for f in frames], same,
                           [shown] + [drawn(n) for n in names], findings))
    _left_out(groups, plans, given, findings)
    return plans, read


# ---------------------------------------------------------------- command

def run(args) -> dict:
    out = Path(args.out)
    if out.suffix.lower() != ".png":
        args.usage_error("--out 은 .png 로 끝나야 합니다")
    if args.base and (args.still or args.still_rect):
        args.usage_error("기준은 --base 나 --still/--still-rect 중 하나로 주세요")
    if sum(map(bool, (args.grid, args.rect, args.rects))) > 1:
        args.usage_error("--grid, --rect, --rects 는 하나만 씁니다")
    paths, cut_by_hand = [Path(p) for p in args.motion], bool(args.grid or args.rect or args.rects)
    source = None if cut_by_hand and paths[0].suffix.lower() != ".json" else _manifest_for(paths)
    if source is not None and cut_by_hand:
        args.usage_error("natjang 아틀라스에는 --grid, --rect, --rects 를 쓰지 않습니다 (--base, --focus, --still-rect)")
    if source is not None and args.key != "auto" and not args.still:
        args.usage_error("--key 는 --still 그림이나 동작 그림 파일에 씁니다")
    findings: list[dict] = []
    plans, read = _from_atlas(args, source, findings) if source else _from_files(args, findings)
    if plans is None:
        return atlas.payload_of("compare", [{"file": source.name, "status": report.status_of(findings)}],
                                findings, [])
    if not plans:
        raise NatjangError("no_motion", "비교할 동작(두 프레임 이상)이 없습니다.",
                           "한 장끼리 비교하려면 --still 로 기준 그림을 주세요.")
    items = []
    for plan in plans:
        values = plan["values"]
        middle = {key: round(float(np.median(known)), 4) if (known := [v[key] for v in values if v[key] is not None])
                  else None for key in VALUES}
        items.append({"file": plan["label"], "status": "pass", "still": plan["still"], "still_chosen": plan["chosen"],
                      "same_scale": plan["same_scale"], "median": middle,
                      "frames": [{"frame": n, **v} for n, v in zip(plan["names"], values)], "output": str(out)})
        if how := plan["still"]:
            side = _side(how.rsplit("/", 1)[0]) if how.count("/") == 2 else ""
            if side and _side(plan["label"]) and side != _side(plan["label"]):
                _note(findings, "compare_other_direction",
                      f"{plan['label']}: 기준 {how}은 다른 방향 그림입니다. 값에 방향 차이가 섞입니다.")
    if any(not plan["same_scale"] for plan in plans):
        _note(findings, "compare_size_skipped",
              "기준 그림과 칸 크기가 다른 프레임은 크기 값(머리 배율, 키, 너비)을 비웠습니다.",
              next_action="두 그림의 화소 배율이 같으면 --same-scale 을 주세요.")
    image, factor = picture(plans, args.bg)
    atlas.write_files({out: image}, {path.resolve() for path in read}, args.force)
    return atlas.payload_of("compare", items, findings, [out], shrunk_by=factor)
