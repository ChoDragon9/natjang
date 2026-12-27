"""One sheet from bytes to verdict (inspect) and to files (process)."""

from __future__ import annotations

import io
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from . import anchor, chroma, inputs, limits, manifest, override, pack, preview, qa, record, rects, segment, siblings, watermark
from .report import NatjangError, finding, status_of

DIRECTIONS_8 = ["S", "SW", "W", "NW", "N", "NE", "E", "SE"]


@dataclass
class Options:
    grid: tuple[int, int] | None = None  # (cols, rows)
    frames: int | None = None
    motion: str = "walk"
    cadence: str = "contact"
    key: str = "auto"
    preset: str = "char"
    cell: int | None = None
    padding: int = int(limits.DEFAULT_PADDING.value)
    anchor_x: str | None = None  # head, unless said
    match_height: int | None = None
    directions: list[str] | None = None
    fps: float = limits.DEFAULT_FPS.value
    remove_mark: bool = False
    trust_mark_spot: bool = False  # remove at the measured spot whatever it scores there
    mark_at: tuple[int, int, int] | None = None  # (x, y, side): remove the star the user points at
    fade_warn: float | None = None
    quality: int = 85
    lossless: bool = False
    key_mode: str = "holes"
    hole_threshold: float | None = None
    hole_min_px: int | None = None
    despill: str = "conservative"
    overrides: dict = field(default_factory=dict)  # input name -> override.Override
    min_cc_px: int | None = None
    baseline_align: str | None = None
    keyed_png: bool = False
    frames_png: bool = False
    max_bytes: int | None = None
    clean_gaps: bool = False
    all_boxes: bool = False
    keyed_only: bool = False     # write the keyed PNG and nothing else
    parts: bool = False          # separate parts, not animation frames: keying and mark checks only
    single: bool = False         # one icon or tile: its pieces are one picture (grid 1x1)
    erode_edge: int | None = None
    rects: list | None = None     # rects.Part list: cut the parts sheet by it
    rects_size: tuple[int, int] | None = None  # the sheet size that list says it was made for


@dataclass
class Sheet:
    item: dict
    findings: list
    cols: int = 0
    rows: int = 0
    directions: list | None = None
    placement: anchor.Placement | None = None
    keyed: np.ndarray | None = None  # the whole sheet at source size, backdrop removed
    marks: list = field(default_factory=list)  # {"kind", "box"} of removed marks and holes, source px


def safe_stem(name: str) -> str:
    stem = re.sub(r"[^\w.\- ]+", "_", Path(name).stem).strip(" .")
    return stem or "sheet"


def _background(rgba: np.ndarray, option: str) -> chroma.Background:
    found = chroma.detect_background(rgba)
    if option == "auto":
        return found
    if option == "transparent":
        return chroma.Background("transparent")
    if found.kind == option:
        return found
    estimated = chroma.plate_key(rgba, option)[0] if found.kind == "transparent" else None
    return chroma.Background(option, np.array(chroma.KEYS[option], np.float32) if estimated is None else estimated)


def _key_asked(asked: str, rgba: np.ndarray, keyed: np.ndarray) -> list[dict]:
    """A --key that does not fit the backdrop leaves it in the picture, and every later check then judges
    it as art: say the cause."""
    found = chroma.detect_background(rgba)
    if found.kind in (asked, "transparent"):
        return []
    seen = {"green": "초록", "magenta": "마젠타"}.get(found.kind)
    if asked == "transparent":
        if not seen or found.cut_plate:
            return []
        return [finding("key_kept", f"--key transparent 라서 {seen}으로 보이는 배경을 지우지 않았습니다.", level="note",
                        next_action="배경이면 --key 를 빼세요. 그림이면 그대로 쓰면 됩니다.")]
    empty = limits.EMPTY_ALPHA.value
    cleared = (keyed[..., 3] < empty) & (rgba[..., 3] >= empty)
    if seen:  # the other key: more of that backdrop left on the border than was cleared there
        ring = chroma.ring_mask(*keyed.shape[:2])
        left = ring & (keyed[..., 3] >= empty) & (
            np.linalg.norm(rgba[..., :3].astype(np.float32) - found.key, axis=2) <= limits.KEY_TOLERANCE.value)
        if int(left.sum()) <= int((cleared & ring).sum()):
            return []
        return [finding("key_mismatch",
                        f"--key {asked} 를 주셨는데 배경은 {seen}으로 보입니다. 배경이 지워지지 않았습니다.",
                        next_action="--key 를 빼고 다시 실행하세요. 아래의 다른 경고는 배경을 그림으로 보고 낸 것입니다.")]
    if cleared.any():
        return []
    return [finding("key_mismatch", f"--key {asked} 를 주셨는데 그 색을 찾지 못해 아무것도 지우지 않았습니다.",
                    next_action="배경색을 확인하세요. 초록·마젠타가 아니면 그 색으로 다시 만들거나 --key transparent 를 주세요.")]


def _keying(rgba: np.ndarray, name: str, options: Options) -> chroma.Keying:
    keying = chroma.Keying(options.key_mode, options.hole_threshold, options.hole_min_px, options.despill)
    if name in options.overrides:
        chosen = options.overrides[name]
        keying.protect, keying.remove = override.masks(chosen, rgba)
        keying.seeds = chosen.extra_seeds
        keying.unmix = override.box_mask(chosen.unmix_boxes, rgba.shape[:2])
    keying.clean_gaps = options.clean_gaps
    return keying


def _most(options: Options) -> int | None:
    """How many places each list in the JSON holds; None = all."""
    return None if options.all_boxes else int(limits.HOLES_LISTED.value)


def _hole_report(item: dict, cut: chroma.Cut, most: int | None) -> list[dict]:
    """Say what was cleared inside the figures: from the colour alone, a gap and a gem look the same."""

    def summary(holes: list) -> dict:
        return {"count": len(holes), "pixels": sum(h["pixels"] for h in holes), "boxes": holes[:most]}

    def text(holes: list) -> str:
        return f"{len(holes)}곳({sum(h['pixels'] for h in holes)}화소)" \
            + (f", 목록에는 큰 것부터 {most}곳만 있음(--all-boxes 로 전부)" if most and len(holes) > most else "")

    findings = []
    item["holes_removed"] = summary(cut.removed)
    if cut.removed:
        findings.append(finding(
            "holes_removed", f"그림에 둘러싸인 배경색 영역을 지웠습니다: {text(cut.removed)}.", level="note",
            value={k: item["holes_removed"][k] for k in ("count", "pixels")},
            next_action="items[].holes_removed.boxes 자리를 원본과 비교하세요. 팔 사이 틈이면 맞고, 보석·잎 같은 그림이면 "
                        "--mask-override 의 protect_boxes 로 그 자리를 지키거나 --key-mode floodfill 을 쓰세요."))
    if cut.kept:
        item["holes_kept"] = summary(cut.kept)
        findings.append(finding(
            "holes_kept", f"그림에 둘러싸인 배경색 영역을 남겼습니다: {text(cut.kept)}.", level="note",
            value={k: item["holes_kept"][k] for k in ("count", "pixels")},
            next_action="items[].holes_kept.boxes 자리가 팔 사이 틈이면 --mask-override 의 extra_seeds 로 지우거나 --hole-min-px 를 낮추세요."))
    return findings


def _see_through(item: dict, source: np.ndarray, keyed: np.ndarray, background: chroma.Background,
                 keying: chroma.Keying, mark_mask: np.ndarray | None, by_seed: np.ndarray | None) -> list[dict]:
    """Both opt-in: turn key that is mixed into the art back into transparency. Changes keyed in place."""
    if keying.unmix is None and not keying.clean_gaps:
        return []
    boxes, gaps = chroma.see_through(source, keyed, background, keying, mark_mask, by_seed)
    item["see_through"] = {"box_px": boxes, "gap_px": gaps}
    if not boxes and not gaps:
        return []
    return [finding("background_unmixed",
                    f"배경색이 섞인 화소를 반투명으로 바꿨습니다: 지정한 상자 {boxes}화소, 틈 {gaps}화소.", level="note",
                    value=item["see_through"],
                    next_action="색은 추정값입니다. strip.png에서 그림의 초록·마젠타가 비치지 않는지 확인하세요.")]


def _left_behind(item: dict, keyed: np.ndarray, kind: str, protect: np.ndarray | None,
                 mark_mask: np.ndarray | None, most: int | None) -> list[dict]:
    """Say where strong key colour is still opaque. It may be art, so there is no verdict."""
    ignore = np.zeros(keyed.shape[:2], bool)
    for mask in (protect, mark_mask):
        if mask is not None:
            ignore |= mask
    soft, groups, places = chroma.left_over(keyed, kind, ignore, most,
                                            limits.LEFTOVER_SOFT.value, limits.LEFTOVER_DOMINANCE.value)
    if soft:  # weaker tint: as often art as backdrop, so it is only listed
        item["key_leftover_soft"] = {"pixels": soft, "count": groups, "boxes": places}
    total, count, spots = chroma.left_over(keyed, kind, ignore, most)
    if not total:
        return []
    item["key_leftover"] = {"pixels": total, "count": count, "boxes": spots}
    listed = f", 목록에는 큰 것부터 {most}곳만 있음(--all-boxes 로 전부)" if most and count > most else ""
    return [finding(
        "key_leftover", f"배경색이 진하게 남은 화소가 있습니다: {count}곳({total}화소){listed}. 그림 색일 수도 있어 판정하지 않습니다.",
        level="note", value={"pixels": total, "count": count}, limit=limits.LEFTOVER_DOMINANCE,
        next_action="items[].key_leftover.boxes 자리를 확인하세요. 남은 배경이면 --clean-gaps(그늘진 곳은 반투명하게 남음)나 "
                    "완전히 비우는 --mask-override 의 extra_seeds(상자의 seed 좌표를 그대로), 연기·빛이면 unmix_boxes 를 쓰세요.")]


def _erode(item: dict, keyed: np.ndarray, px: int | None, protect: np.ndarray | None) -> list[dict]:
    """--erode-edge. Changes keyed in place."""
    if px is None:
        return []
    pixels, pieces = chroma.erode_edge(keyed, px, protect)
    item["edge_eroded"] = {"px": px, "removed_px": pixels, "pieces_lost": pieces}
    return [finding("edge_eroded", f"윤곽을 {px}px 깎아 {pixels}화소를 지웠습니다. 통째로 사라진 조각: {pieces}개.",
                    level="note", value=item["edge_eroded"],
                    next_action="가는 선·끈·반짝이가 사라지지 않았는지 확인하세요. protect_boxes 안은 깎지 않습니다.")]


def _key_report(item: dict, keyed: np.ndarray, background: chroma.Background, protect: np.ndarray | None,
                mark_mask: np.ndarray | None, most: int | None, cleaned: bool = False) -> list[dict]:
    """What the cut left of the key colour. cleaned: the user asked for leftovers to be taken out."""
    findings = []
    if background.kind in chroma.KEYS:
        item["chroma_fringe"] = round(chroma.fringe_share(keyed, background.kind, protect), 5)
        item["chroma_fringe_band"] = round(chroma.fringe_band(keyed, background.kind, protect), 5)
        findings += _left_behind(item, keyed, background.kind, protect, mark_mask, most)
        if cleaned and (soft := item.get("key_leftover_soft")):
            findings.append(finding(
                "key_leftover_soft",
                f"배경색을 옅게 띤 화소가 {soft['count']}곳({soft['pixels']}화소) 남아 있습니다. --clean-gaps 와 key_leftover 는 "
                "이보다 진한 것만 봅니다. 그림 색일 수 있어 판정하지 않습니다.",
                level="note", value={"pixels": soft["pixels"], "count": soft["count"]}, limit=limits.LEFTOVER_SOFT,
                next_action="items[].key_leftover_soft.boxes 를 보고, 남은 배경이면 --mask-override 의 extra_seeds 로 지우세요."))
        material = chroma.key_like_material(keyed, background.kind, protect)
        if material > limits.KEY_MATERIAL_SHARE.value:
            findings.append(finding(
                "key_coloured_art", "그림 안에 배경색과 비슷한 색이 있습니다. 배경이 남았거나 그림이 지워졌을 수 있습니다.",
                value=round(material, 4),
                limit=limits.KEY_MATERIAL_SHARE,
                next_action="strip.png에서 남은 배경과 빠진 곳을 확인하고, 필요하면 배경색을 바꿔 생성하세요."))
    elif background.kind == "transparent":
        halo = max(chroma.fringe_share(keyed, kind) for kind in chroma.KEYS)
        item["chroma_fringe"] = round(halo, 5)
        if halo > limits.FRINGE_SHARE.value:
            findings.append(finding("edge_key_colour", "투명 입력의 가장자리에 초록/마젠타 색이 있습니다. 그림 색일 수 있습니다.",
                                    level="note", value=round(halo, 5), limit=limits.FRINGE_SHARE,
                                    next_action="strip.png 가장자리를 확인하세요."))
    return findings


def _box_text(box: list[int]) -> str:
    return f"{box[0]},{box[1]},{box[2]}"


def _same_star(one: list[int], other: list[int]) -> bool:
    """Two boxes [x, y, w, h] whose centres are closer than half a side."""
    return all(abs(one[i] + one[i + 2] / 2 - other[i] - other[i + 2] / 2) < min(one[i + 2], other[i + 2]) / 2
               for i in (0, 1))


def _spot_left(rgba: np.ndarray, mark: watermark.Mark | None, spot: watermark.Mark | None) -> dict:
    """mark_spot_empty with its reason, so nobody has to open the picture to learn it."""
    height, width = rgba.shape[:2]
    margin = watermark.MEASURED_SPOTS[width, height]
    here = watermark.Mark(width - margin - 48, height - margin - 48, 48, "v2", 0.0, True)
    dark = watermark.too_dark(rgba, here)
    reason, said, todo = "no_outline", "걷어 낼 별 윤곽이 없어", "별이 눈에 보이면 손대지 않은 원본인지 확인하세요."
    if dark > limits.MARK_FLOOR_SHARE.value:
        reason, said = "too_dark", f"화소가 어두워 별이 얹혀 있을 수 없어({dark:.0%})"
        todo = "그 자리에는 별이 없다고 보면 됩니다. 손실 저장한 파일이라면 눈으로 확인하세요."
    elif spot is not None and mark is not None and mark.box != spot.box and watermark.comes_off(rgba, spot):
        reason, said = "another_mark", "다른 자리의 별이 더 뚜렷해"
        todo = "gemini_mark 경고의 자리를 확인하세요."
    return finding("mark_spot_empty", f"--trust-mark-spot: 별 자리에서 {said} 그 자리는 지우지 않았습니다.", level="note",
                   value={"box": here.box, "reason": reason, "too_dark_share": round(dark, 3)}, next_action=todo)


def _too_dark_to_be(rgba: np.ndarray, mark: watermark.Mark) -> bool:
    """The pixels could not hold a star there and nothing star-like lifts off."""
    patch = np.s_[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size, 3]
    return bool((rgba[patch] >= limits.OPAQUE_ALPHA.value).all()
                and watermark.too_dark(rgba, mark) > limits.MARK_FLOOR_SHARE.value
                and not watermark.comes_off(rgba, mark))


def _watermark(rgba: np.ndarray, background: chroma.Background, remove: bool, source_format: str,
               keying: chroma.Keying | None = None, noted: record.Record | None = None, trust: bool = False,
               at: tuple[int, int, int] | None = None, untouched_format: bool = False,
               frames: bool = False, grid: tuple[int, int] | None = None):
    """The star read from the picture alone, checked against the sheet's other frames where there are any
    (frames): they show scraps of a star that nothing else does. Returns what _listed_mark returns."""
    result = _lone_mark(rgba, background, remove, source_format, keying, noted, trust, at, untouched_format)
    if not frames or noted is not None or (rgba.shape[1], rgba.shape[0]) not in watermark.MEASURED_SPOTS:
        return result
    cut, info, mask, findings, restored = result
    if grid is None:
        drawn = segment.art_mask(cut.rgba)
        grid = segment.detect_grid(drawn if mask is None else drawn & ~mask)
    key = background.key if background.kind in chroma.KEYS else None
    # on what is left after the removals above: a star already taken off is not found again
    found = siblings.find(restored, *grid, key)
    if found is None:
        return result
    star, match = found
    earlier = _boxes(info.get("also_removed")) if info else []
    if info and info.get("removed"):
        earlier.insert(0, info["box"])
    pointed = at is not None and _points_at(at, star, restored, key)
    if not (trust or pointed):
        if any(f["code"] == "gemini_mark" and isinstance(f.get("value"), dict)
               and _same_star(f["value"]["box"], star.box) for f in findings):
            return result
        seen = _frame_mark(restored, background, star, match, key, False, source_format, keying)
        if earlier and not info.get("removed"):
            seen[1]["also_removed"] = earlier
        info = info if info and info.get("removed") else seen[1]
        return cut, info, seen[2] if mask is None else mask, findings + seen[3], restored
    taken = _frame_mark(restored, background, star, match, key, True, source_format, keying)
    if pointed:
        taken[1]["known_from"] = "given_position"
    # what was said about the empty spot, or this very star, is answered by the find
    answered = {"mark_spot_empty", "mark_at_empty"} if pointed else {"mark_spot_empty"}
    said = [f for f in findings if f["code"] not in answered and not (
        f["code"] in ("gemini_mark", "mark_possible", "mark_uncertain") and isinstance(f.get("value"), dict)
        and "box" in f["value"] and _same_star(f["value"]["box"], star.box))]
    if info and info.get("removed"):  # that star stays the one named; this one came off as well
        taken = (taken[0], {**info, "also_removed": earlier[1:] + [star.box]}, *taken[2:])
    elif earlier:
        taken[1]["also_removed"] = earlier
    if info and _same_star(info["box"], star.box):
        mask = None  # it was marked as a star left in place
    return taken[0], taken[1], mask, said + taken[3], taken[4]


def _boxes(value) -> list[list[int]]:
    """also_removed holds one box or several."""
    return [] if not value else list(value) if isinstance(value[0], (list, tuple)) else [value]


def _points_at(at: tuple[int, int, int], star: watermark.Mark, rgba: np.ndarray, key: np.ndarray | None) -> bool:
    """Whether the box the user gave touches the scrap of the star that shows on the art."""
    x, y, side = at
    scrap = watermark.footprint(star, rgba.shape[:2]) & watermark._art(rgba, key)
    return bool(scrap[max(y, 0):y + side, max(x, 0):x + side].any())


def _frame_mark(rgba: np.ndarray, background: chroma.Background, star: watermark.Mark, match: siblings.Match,
                key: np.ndarray | None, remove: bool, source_format: str, keying: chroma.Keying | None):
    """Report, or take off, a star found against the other frames (siblings.find). Same returns as _listed_mark."""
    margin = watermark.MEASURED_SPOTS[rgba.shape[1], rgba.shape[0]]
    by = [star.x - (rgba.shape[1] - margin - 48), star.y - (rgba.shape[0] - margin - 48)]
    return _moved_mark(rgba, background, star, by, key, remove, source_format, keying, match)


def _lone_mark(rgba: np.ndarray, background: chroma.Background, remove: bool, source_format: str,
               keying: chroma.Keying | None = None, noted: record.Record | None = None, trust: bool = False,
               at: tuple[int, int, int] | None = None, untouched_format: bool = False):
    """The star at a listed spot, unless it was moved or cut off with its cell: then where it now is.
    Returns what _listed_mark returns."""
    key = background.key if background.kind in chroma.KEYS else None
    # a file's own record and the user's own place say where the star is: no search then
    moved = None if noted is not None or at is not None else watermark.find_moved(rgba, key)
    if at is not None and noted is None and watermark.at_given(rgba, *at) is None:
        # the user points at a star the look-alike match cannot take (faint, cut off, on busy art):
        # if the outline search finds one right there, their word is enough to take it off
        pointed = watermark.find_moved(rgba, key)
        if pointed is not None and _same_star([at[0], at[1], at[2], at[2]], pointed.box):
            margin = watermark.MEASURED_SPOTS[rgba.shape[1], rgba.shape[0]]
            by = [pointed.x - (rgba.shape[1] - margin - 48), pointed.y - (rgba.shape[0] - margin - 48)]
            result = _moved_mark(rgba, background, pointed, by, key, True, source_format, keying)
            result[1]["known_from"] = "given_position"
            return result
        box = [at[0], at[1], at[2], at[2]]
        shrunk = watermark.detect_resized(rgba)
        if shrunk is not None and _same_star(box, shrunk.box):
            result = _resized_mark(rgba, background, shrunk, True, True, source_format, keying, box)
            if result[1]["removed"]:
                result[1]["known_from"] = "given_position"
                return result
    if moved is None:
        scaled = None if noted is not None or at is not None else watermark.detect_resized(rgba)
        if scaled is not None:
            listed = watermark.find(rgba)  # a clear star on a listed spot goes the usual way
            if listed is None or listed.score < limits.MARK_SNAP.value or _same_star(listed.box, scaled.box):
                return _resized_mark(rgba, background, scaled, remove or trust, trust, source_format, keying)
        return _listed_mark(rgba, background, remove, source_format, keying, noted, trust, at, untouched_format)
    margin = watermark.MEASURED_SPOTS[rgba.shape[1], rgba.shape[0]]
    by = [moved.x - (rgba.shape[1] - margin - 48), moved.y - (rgba.shape[0] - margin - 48)]
    # taking it off needs the user's word that this is a Gemini output, moved cells or not. A clear star
    # that lifts off the measured spot itself outranks a find elsewhere: background hides it from the search
    spot = watermark.measured(rgba)
    clear = max(abs(by[0]), abs(by[1])) > 2 and spot is not None and spot.score >= limits.MARK_SNAP.value \
        and watermark.comes_off(rgba, spot)
    if trust and not clear and (by != [0, 0] or watermark.clipped(rgba, moved, key)):
        return _moved_mark(rgba, background, moved, by, key, True, source_format, keying)
    result = _listed_mark(rgba, background, remove, source_format, keying, noted, trust, at, untouched_format)
    info, findings = result[1], result[3]
    said = (info or {}).get("removed") or any(
        f["level"] != "note" and f["code"].startswith(("gemini_mark", "mark_uncertain"))
        and (by == [0, 0] or _same_star(f.get("value", {}).get("box", moved.box) if isinstance(f.get("value"), dict)
                                        else moved.box, moved.box)) for f in findings)
    if said or clear:  # a star that shows this clearly is never passed without a word
        return result
    if trust:
        return _moved_mark(rgba, background, moved, by, key, True, source_format, keying)
    seen = _moved_mark(rgba, background, moved, by, key, False, source_format, keying)
    return result[0], seen[1], result[2] if result[2] is not None else seen[2], findings + seen[3], result[4]


def _moved_mark(rgba: np.ndarray, background: chroma.Background, mark: watermark.Mark, by: list[int],
                key: np.ndarray | None, remove: bool, source_format: str, keying: chroma.Keying | None,
                match: siblings.Match | None = None):
    """Report, or take off, a star found by its outline (find_moved) or, with match, against the other
    frames: those also show it to be one star, so no second is looked for. Same returns as _listed_mark."""
    mask = watermark.footprint(mark, rgba.shape[:2])
    restored, passes = rgba, 0
    if remove:
        restored, passes = watermark.unblend_art(rgba, mark, key), 1
        # an output made from an output carries two: take another only while one could be there
        while match is None and passes < int(limits.MARK_PASSES.value):
            if not (watermark.carries(restored, mark) and watermark.comes_off(restored, mark)):
                break
            restored, passes = watermark.unblend_art(restored, mark, key), passes + 1
    cut = chroma.cut(restored, background, keying)
    art = segment.art_mask(chroma.cut(rgba, background, keying).rgba if not remove else cut.rgba)
    grown = ndimage.binary_dilation(mask, structure=chroma.EIGHT, iterations=2)
    labels, _ = ndimage.label(art, structure=chroma.EIGHT)
    reaching = np.unique(labels[art & ~grown])
    overlap = int((np.isin(labels, reaching[reaching > 0]) & mask).sum())
    info = {"box": mark.box, "score": round(mark.score, 3), "profile": mark.profile, "at_expected_position": False,
            "overlaps_art_px": overlap, "removed": remove, "known_from": "outline_search", "moved_by": by,
            "too_dark_share": None}
    if remove:
        info["passes"], info["checked"] = passes, False
    where = f"원래 자리에서 가로 {by[0]}px, 세로 {by[1]}px 옮겨진 곳" if by != [0, 0] else "원래 자리(배경은 다시 칠해짐)"
    said = "별 마크가"
    if match is not None:
        info["known_from"] = "other_frames"
        info["against_frames"] = {"explained": round(match.explained, 3), "strength": round(match.gain, 2),
                                  "visible_px": match.pixels}
        said = f"다른 프레임과 비교하니 별 조각({match.pixels}화소)이"
    findings = [finding(
        "gemini_mark_removed" if remove else "gemini_mark",
        f"{said} {where}에 있어 거기서 지웠습니다. strip.png에서 그 자리를 확인하세요." if remove
        else f"{said} {where}에 보입니다. 그대로 두었습니다.",
        value=info, limit=limits.MARK_MOVED_SHARE if match is None else limits.MARK_FRAMES_SHARE,
        next_action="strip.png에서 그 자리를 확인하세요." if remove
        else "제미나이 출력이 맞으면 process --trust-mark-spot 으로 지웁니다.")]
    if remove and overlap:
        findings.append(finding("mark_overlaps_art", "별 마크가 그림과 겹칩니다. 눈으로 확인해야 합니다.", value=overlap,
                                next_action="strip.png에서 겹친 자리를 확인하세요."))
    if remove and source_format == "JPEG":
        findings.append(finding("mark_restore_approximate", "JPEG 원본이라 별 마크 복원이 정확하지 않습니다.",
                                next_action="가능하면 PNG 원본을 쓰세요."))
    return cut, info, None if remove else mask, findings, restored


def _resized_mark(rgba: np.ndarray, background: chroma.Background, mark: watermark.Mark, remove: bool,
                  trust: bool, source_format: str, keying: chroma.Keying | None, only: list[int] | None = None):
    """Report, or take off, the star of a scaled-down output. Same returns as _listed_mark."""
    restored, lifted = watermark.remove_resized(rgba, trust, only) if remove else (rgba, [])
    taken = [place for place, _ in lifted]
    stars = taken or [mark]
    mask = np.zeros(rgba.shape[:2], bool)
    for one in stars:
        mask |= watermark.footprint(one, rgba.shape[:2])
    cut = chroma.cut(restored, background, keying)
    art = segment.art_mask(cut.rgba)
    grown = ndimage.binary_dilation(mask, structure=chroma.EIGHT, iterations=2)
    labels, _ = ndimage.label(art, structure=chroma.EIGHT)
    reaching = np.unique(labels[art & ~grown])
    overlap = int((np.isin(labels, reaching[reaching > 0]) & mask).sum())
    info = {"box": stars[0].box, "score": round(stars[0].score, 3), "profile": stars[0].profile,
            "at_expected_position": True, "overlaps_art_px": overlap, "removed": bool(taken),
            "known_from": "resized_spot", "too_dark_share": None}
    if taken:
        info["passes"], info["checked"] = sum(count for _, count in lifted), False
        if len({tuple(m.box) for m in taken}) > 1:
            info["also_removed"] = [m.box for m in taken[1:]]
    # what still shows after the removals: said, so that nothing is taken for clean that is not
    left = (watermark.detect_resized(restored) or watermark.large_left(restored)) if taken else None
    findings = [finding(
        "gemini_mark_removed" if taken else "gemini_mark",
        f"줄인 그림의 별 자리에서 별 {info['passes']}개를 지웠습니다. 옅은 테두리가 남을 수 있으니 확대해 보세요." if taken
        else "줄인 그림의 별 자리에 별 마크가 보입니다. 그대로 두었습니다." if not remove
        else "줄인 그림의 별 자리에 별 모양이 보이지만 걷어도 깨끗해지지 않아 지우지 않았습니다." if trust
        else "줄인 그림의 별 자리에 별 모양이 있지만 또렷한 별 하나로 확인되지 않아 지우지 않았습니다.",
        value=info, limit=limits.MARK_SNAP,
        next_action="strip.png에서 그 자리를 확인하세요. 원본이 있으면 원본에 쓰는 것이 깨끗합니다." if taken
        else "process --remove-mark 로 지웁니다. 원본이 있으면 원본에 쓰는 것이 깨끗합니다." if not remove
        else "제미나이 출력(을 줄인 것)이 맞으면 process --trust-mark-spot 으로 지웁니다." if not trust
        else f"그 자리를 확인하고 별이 맞으면 process --mark-at {_box_text(mark.box)} 를 시도하세요.")]
    if taken and overlap:
        findings.append(finding("mark_overlaps_art", "별 마크가 그림과 겹칩니다. 눈으로 확인해야 합니다.", value=overlap,
                                next_action="strip.png에서 겹친 자리를 확인하세요."))
    if left is not None:
        findings.append(finding("mark_left_over", "지운 자리에 별 모양이 남았을 수 있습니다.", value={"box": left.box},
                                limit=limits.MARK_STRENGTH_MIN, next_action="strip.png에서 그 자리를 확인하세요."))
    if taken and source_format == "JPEG":
        findings.append(finding("mark_restore_approximate", "JPEG 원본이라 별 마크 복원이 정확하지 않습니다.",
                                next_action="가능하면 PNG 원본을 쓰세요."))
    return cut, info, None if taken else mask, findings, restored


def _listed_mark(rgba: np.ndarray, background: chroma.Background, remove: bool, source_format: str,
                 keying: chroma.Keying | None, noted: record.Record | None, trust: bool,
                 at: tuple[int, int, int] | None, untouched_format: bool):
    """Return (cut sheet, mark info, footprint, findings, pixels the cut was made from). noted is the
    file's own record, if it has one that still matches the file and says a visible mark was added."""
    spot = watermark.measured(rgba)
    mark = watermark.find(rgba)
    # where the size says a star goes, is there an outline that lifts off, and no other reported spot
    # that shows a star more clearly
    lifted = spot is not None and watermark.comes_off(rgba, spot) and not (
        mark is not None and mark.box != spot.box and mark.score >= limits.MARK_SNAP.value and mark.score > spot.score)
    told = noted is not None and lifted  # the file says there is a star and the pixels agree
    trusted = trust and lifted and not told  # the user says the file is an untouched output of this size
    if told or trusted:
        mark = spot
    wide, high = rgba.shape[1], rgba.shape[0]
    small = min(wide, high) < limits.MARK_MIN_SIDE.value  # no listed Gemini output is this small
    # a star on a bright coloured ground is weak in grey: look again by colour where a star is expected
    hidden = None
    if not (told or trusted or small) and (mark is None or mark.score < limits.MARK_SNAP.value):
        hidden = watermark.find_colour(rgba)
    given = extra = None
    if at is not None:  # the user points at it
        given = watermark.at_given(rgba, *at)
        if given is not None and (mark is None or _same_star(mark.box, given.box)):
            mark, trusted, told, hidden = given, True, False, None
        elif given is not None:  # another star is found where one is expected: each is dealt with
            extra, (rgba, _) = given, watermark.remove_trusted(rgba, given)
            if hidden is not None and _same_star(hidden.box, given.box):
                hidden = None
    faint = []
    if at is not None and given is None:
        outside = at[0] + at[2] > wide or at[1] + at[2] > high
        why = f"그 상자가 그림({wide}x{high}) 밖으로 나가 보지 않았습니다." if outside \
            else "그 자리에서는 걷어 낼 별을 찾지 못해 건드리지 않았습니다."
        faint.append(finding(  # the user asked for a removal that did not happen: that is not a pass
            "mark_at_empty", f"--mark-at {at[0]},{at[1]},{at[2]}: {why}",
            value={"box": [at[0], at[1], at[2], at[2]]},
            next_action="별의 왼쪽 위 좌표와 한 변 길이를 그 그림 파일의 화소로 다시 재세요. "
                        "별 자리를 잰 크기의 원본이면 --trust-mark-spot 을 쓰세요."))
    if hidden is not None:
        faint.append(finding(
            "mark_possible",
            f"별이 놓이는 자리를 색까지 함께 보면 별 모양이 있습니다(점수 {hidden.score:.2f}). 회색으로는 약해 판정하지 않았습니다.",
            level="note", value={"box": hidden.box, "score": round(hidden.score, 3)}, limit=limits.MARK_COLOUR,
            next_action="그 자리를 눈으로 확인하세요. 별이 있고 원본이 손대지 않은 제미나이 파일이면 "
                        f"process --mark-at {_box_text(hidden.box)} 로 지웁니다."))
    # a star on busy art can score under the threshold: say where to look rather than nothing
    elif lifted and not (told or trusted) and spot.score < limits.MARK_SCORE.value:
        faint.append(finding(
            "mark_possible",
            f"이 크기에서 별이 놓이는 자리에 별 윤곽처럼 보이는 것이 있습니다(점수 {spot.score:.2f}). 점수가 낮아 판정하지 않았습니다.",
            level="note", value={"box": spot.box, "score": round(spot.score, 3)}, limit=limits.MARK_EDGE_STEP,
            next_action="그 자리를 눈으로 확인하세요. 별이 있고 원본이 손대지 않은 제미나이 파일이면 "
                        "process --trust-mark-spot 으로 지웁니다."))
    if trust and at is None and not (told or trusted):
        if (wide, high) in watermark.MEASURED_SPOTS:
            faint.append(_spot_left(rgba, mark, spot))
        elif mark is None or mark.score < limits.MARK_SNAP.value:
            # only when trust did nothing extra: a star it did find and take off here is already
            # said by gemini_mark_removed, and saying the spot was left would be false (S79)
            faint.append(finding(
                "mark_spot_unknown", f"--trust-mark-spot: {wide}x{high}은 별 자리를 잰 크기가 아니고, 색까지 봐도 "
                "뚜렷한 별이 없어 따로 지우지 않았습니다.", level="note",
                next_action="--remove-mark 와 같게 동작했습니다. 별이 눈에 보이면 --mark-at X,Y,크기 로 자리를 알려 주세요."))
    short_side = min(wide, high)
    if extra is not None:
        faint.append(finding(
            "mark_at_removed", "--mark-at 으로 알려 준 자리의 별을 지웠습니다. 별 자리에서 본 것은 따로 판단했습니다.",
            level="note", value={"box": extra.box, "score": round(extra.score, 3)},
            next_action="strip.png에서 그 자리를 확인하세요."))
    if mark is None or small and given is None:
        keyed = chroma.cut(rgba, background, keying)
        lost = [finding("mark_recorded_not_found",
                        "파일 기록에는 보이는 마크를 넣었다고 되어 있지만 그 자리를 찾지 못했습니다. 지우지 않았습니다.",
                        value={"marks_in_record": noted.marks},
                        next_action="오른쪽 아래를 눈으로 확인하세요.")] if noted and not small else []
        lost += faint
        other = mark or watermark.find_elsewhere(rgba)
        if other is None:
            return keyed, None, None, lost, rgba
        candidate = {"box": other.box, "score": round(other.score, 3),
                     "note": "작은 그림이라 판정하지 않은 후보" if small else "출처 있는 문턱이 없어 판정하지 않은 후보"}
        notes = [finding("mark_on_small_image",
                         f"짧은 변이 {short_side}px인 그림에서 별 모양이 보였지만 판정하지 않았고 지우지도 않았습니다.",
                         level="note", value=candidate, limit=limits.MARK_MIN_SIDE,
                         next_action="잘라낸 조각이라면 원본 전체를 검수하세요.")] if mark else []
        return keyed, candidate, None, lost + notes, rgba
    listed = mark
    # where nobody measured the spot, the listed size and place are a guess: fit them to the star
    if mark.expected_position and not (told or trusted) and given is None and (wide, high) not in watermark.MEASURED_SPOTS:
        mark = watermark.fit(rgba, mark, listed=True)
    mask = watermark.footprint(mark, rgba.shape[:2])
    restored, passes = watermark.remove_trusted(rgba, mark) if trusted \
        else watermark.remove(rgba, mark, noted.marks if told else 1)
    # removing a false match damages art, unless the file itself says the star is there
    patch = np.s_[mark.y:mark.y + mark.size, mark.x:mark.x + mark.size, 3]
    dark = watermark.too_dark(rgba, mark) if (rgba[patch] >= limits.OPAQUE_ALPHA.value).all() else None
    # dark alone is not enough: lossy files dim a real star's edge, so it must also not come off
    lifts = watermark.comes_off(rgba, mark)
    impossible = _too_dark_to_be(rgba, mark)
    # moving the box must not talk the tool into a removal the listed box would have refused
    impossible = impossible or mark.box != listed.box and _too_dark_to_be(rgba, listed)
    uncertain = remove and not (told or trusted) and (mark.score < limits.MARK_SNAP.value or impossible
                                         or watermark.at_measured(rgba, mark) and not lifts)
    remove = remove and not uncertain
    # below the removal score, nothing to lift and a dark star left if one were taken off: not a star.
    # Never on a picture as large as a whole output (1024 square, or longer than 1024): there the match
    # may be beside the real star, and at a measured spot the place itself speaks for a faint one
    cut_piece = max(wide, high) <= 1024 and min(wide, high) < 1024
    doubtful = not (told or trusted or given) and cut_piece \
        and mark.score < limits.MARK_SNAP.value and not lifts \
        and watermark.left_over(watermark.unblend(rgba, mark), mark) < -limits.MARK_LEFT.value
    # a removal is checked only for a lossless file said to be untouched (its own record, or the user),
    # both of which mean the measured spot, only for the one star there, taken off no more often than the
    # record says, and with no other star found in what is left
    checked = remove and (told or trusted) and given is None and untouched_format \
        and passes <= (noted.marks if told else 1) \
        and watermark.removal_checked(rgba, restored, mark, passes)
    if checked and (second := watermark.find(restored)) is not None and not _same_star(second.box, mark.box):
        checked = False
    keyed_restored = chroma.cut(restored, background, keying)
    art = segment.art_mask(keyed_restored.rgba)
    # art under the mark: solid pixels inside it that continue outside it
    grown = ndimage.binary_dilation(mask, structure=chroma.EIGHT, iterations=2)
    labels, _ = ndimage.label(art, structure=chroma.EIGHT)
    reaching = np.unique(labels[art & ~grown])
    overlap = int((np.isin(labels, reaching[reaching > 0]) & mask).sum())
    info = {"box": mark.box, "score": round(mark.score, 3), "profile": mark.profile,
            "at_expected_position": mark.expected_position, "overlaps_art_px": overlap, "removed": remove,
            "known_from": "file_record" if told else "given_position" if given is not None
            else "measured_spot" if trusted and hidden is None else "colour_at_expected_spot" if trusted else "picture",
            "too_dark_share": None if dark is None else round(dark, 3)}
    if remove:
        info["passes"] = passes
    if extra is not None:
        info["also_removed"] = extra.box
    offer = lifted and noted is None and mark.box == spot.box and mark.score < limits.MARK_SNAP.value
    point = None if offer or hidden is None or not _same_star(mark.box, hidden.box) else hidden.box
    if remove:
        info["checked"] = checked
    findings = [finding(
        "gemini_mark_removed" if remove else "gemini_mark",
        "보이는 별 마크를 역계산으로 지웠습니다. 알려진 자리이고 남은 모양이 없어 확인할 것은 없습니다." if checked
        else "보이는 별 마크를 역계산으로 지웠습니다. strip.png에서 그 자리를 확인하세요." if remove
        else "보이는 별 마크가 있다고 파일에 기록되어 있습니다. 그대로 두었습니다." if told
        else "별처럼 보였지만 걷어 낼 윤곽이 없고, 걷으면 어두운 별이 남습니다. 별로 보지 않았습니다." if doubtful
        else "보이는 별 마크로 보이는 것이 있습니다. 그대로 두었습니다.",
        level="note" if checked or doubtful else "warn", value=info, limit=limits.MARK_SCORE,
        next_action="" if remove else "그 자리를 눈으로 확인하세요. 별이 없으면 그대로 두세요." if impossible
        else "손대지 않은 제미나이 파일이면 process --trust-mark-spot 으로 지웁니다." if offer
        else f"손대지 않은 제미나이 파일이면 process --mark-at {_box_text(point)} 로 지웁니다." if point
        else "원본이 손대지 않은 파일이면 process --remove-mark 를 쓰세요.")]
    if uncertain:
        findings.append(finding("mark_uncertain", "별 마크인지 확실하지 않아 지우지 않았습니다.",
                                level="note" if doubtful else "warn", value=round(mark.score, 3),
                                limit=limits.MARK_SNAP if mark.score < limits.MARK_SNAP.value else None,
                                next_action="strip.png에서 그 자리를 확인하세요."
                                + (" 별이 맞고 손대지 않은 제미나이 파일이면 --trust-mark-spot 으로 지웁니다."
                                   if offer else "")))
    if remove and at is not None:
        faint = [f for f in faint
                 if f["code"] != "mark_at_empty" or not _same_star(f["value"]["box"], mark.box)]
    findings += [f for f in faint if f["code"] != "mark_possible" or not _same_star(f["value"]["box"], mark.box)]
    if impossible and not (told or trusted):  # the numbers behind this are provisional: it is said beside the warning
        findings.append(finding(
            "mark_too_dark", f"별 마크 경고 자리가 별이 있기에는 어둡습니다({dark:.0%}). 그림의 일부를 잘못 본 것일 수 있습니다.",
            level="note", value=round(dark, 3), limit=limits.MARK_FLOOR_SHARE,
            next_action="그 자리를 눈으로 보고 별이 없으면 gemini_mark 경고를 무시해도 됩니다."))
    if remove and (left := watermark.left_over(restored, mark)) > limits.MARK_LEFT.value:
        findings.append(finding(
            "mark_left_over", "지운 자리에 별과 비슷한 모양이 있지만, 별이 더 얹혀 있을 수는 없어 그림으로 봅니다." if checked
            else "지운 자리에 별 모양이 남았을 수 있습니다.", level="note" if checked else "warn",
            value=round(left, 3), limit=limits.MARK_LEFT, next_action="" if checked else "strip.png에서 그 자리를 확인하세요."))
    if overlap:
        findings.append(finding(
            "mark_overlaps_art", "별 마크가 그림과 겹칩니다. 지운 결과는 확인되었습니다." if checked
            else "별 마크가 그림과 겹칩니다. 눈으로 확인해야 합니다.", level="note" if checked or doubtful else "warn",
            value=overlap, next_action="" if checked or doubtful else "strip.png에서 겹친 자리를 확인하세요."))
    if (remove or extra is not None) and source_format == "JPEG":
        findings.append(finding("mark_restore_approximate", "JPEG 원본이라 별 마크 복원이 정확하지 않습니다.",
                                next_action="가능하면 PNG 원본을 쓰세요."))
    footprint = mask
    if remove:
        keyed = keyed_restored
        footprint = None
        source = restored
    else:
        keyed = chroma.cut(rgba, background, keying)
        source = rgba
    return keyed, info, footprint, findings, source


def analyse(source: inputs.Source, options: Options) -> Sheet:
    loaded = inputs.decode(source)
    height, width = loaded.rgba.shape[:2]
    if options.rects is not None:
        rects.inside(options.rects, width, height)
    item = {"file": loaded.name, "size": [width, height], "source": loaded.info,
            "has_alpha_used": bool((loaded.rgba[..., 3] < 255).any()),
            "bytes_before": loaded.bytes_before, "watermark_removed": False, "watermark": None}
    findings: list[dict] = []

    background = _background(loaded.rgba, options.key)
    item["chroma"] = background.label
    item["key_estimate"] = background.key_hex
    if background.kind == "unknown":
        findings.append(finding("background_unknown",
                                "배경이 초록, 마젠타, 투명 중 무엇인지 알 수 없어 처리하지 못했습니다.", level="error",
                                next_action="단색 초록/마젠타 배경으로 다시 생성하거나 --key 를 지정하세요."))
        return Sheet(item, findings)
    colour_names = {"green": "초록", "magenta": "마젠타"}
    if background.suspect:
        findings.append(finding(
            "key_colour_kept",
            f"투명 입력에 {colour_names[background.suspect]} 화소가 많지만 네모난 배경판이 아니어서 그림으로 보고 지우지 않았습니다.",
            limit=limits.KEY_MIN_SHARE,
            next_action=f"배경이 맞다면 --key {background.suspect} 를 주세요. 그림이 맞다면 --key transparent 로 이 경고를 끕니다."))
    elif background.kind in chroma.KEYS and options.key == "auto" and not background.cut_plate \
            and (loaded.rgba[..., 3] < limits.EMPTY_ALPHA.value).any():
        # mostly a screen at the border, but something was already see-through: it may be artwork
        findings.append(finding(
            "key_cut_with_clear_pixels",
            f"투명한 곳이 있는 입력에서 {colour_names[background.kind]} 배경을 지웠습니다. 그 색이 그림이었다면 지워졌을 수 있습니다.",
            limit=limits.KEY_MIN_SHARE,
            next_action=f"strip.png를 확인하세요. 그림이면 --key transparent, 배경이 맞으면 --key {background.kind} 로 이 경고를 끕니다."))
    if background.cut_plate and options.key == "auto":
        findings.append(finding(
            "key_plate_removed",
            f"투명 여백 안의 네모난 {colour_names[background.kind]} 판을 배경으로 보고 지웠습니다.",
            limit=limits.KEY_MIN_SHARE, next_action="그 판이 그림이면 --key transparent 를 주세요."))

    keying = _keying(loaded.rgba, loaded.name, options)
    noted = record.read(source.data)
    if noted and not (noted.intact and noted.marks and not loaded.info["converted"]):
        noted = None  # an edited or converted file: its record no longer describes these pixels
    cut, mark, mark_mask, mark_findings, restored = _watermark(
        loaded.rgba, background, options.remove_mark, loaded.info["format"], keying, noted, options.trust_mark_spot,
        options.mark_at, loaded.info["format"] == "PNG" and not loaded.info["converted"],
        not (options.parts or options.single), options.grid)
    keyed = cut.rgba
    if options.key != "auto":
        findings += _key_asked(options.key, loaded.rgba, keyed)
    findings += mark_findings + _hole_report(item, cut, _most(options))
    if background.kind in chroma.KEYS:
        findings += _see_through(item, restored, keyed, background, keying, mark_mask, cut.by_seed)
    elif keying.clean_gaps or keying.unmix is not None and keying.unmix.any():
        findings.append(finding("unmix_not_applied",
                                "배경이 초록·마젠타가 아니어서 --clean-gaps 와 unmix_boxes 를 적용하지 않았습니다.", level="note",
                                next_action="투명 배경 입력에는 이 옵션을 빼세요."))
    whole = keyed if options.erode_edge is None else keyed.copy()  # frame checks judge the art as drawn
    findings += _erode(item, keyed, options.erode_edge, keying.protect)
    if loaded.name in options.overrides:
        item["mask_override"] = {"protected_px": int(keying.protect.sum()), "removed_px": int(keying.remove.sum()),
                                 "seeded_px": cut.seeded, "seeds": cut.seeds,
                                 "protected_backdrop_px": cut.protected_backdrop}
        findings += _seed_notes(cut.seeds, background.kind)
        if cut.protected_backdrop:
            findings.append(finding(
                "backdrop_in_protect_box",
                f"protect_boxes 안에 바깥 배경과 이어진 배경색이 {cut.protected_backdrop}화소 있어 불투명하게 남았습니다.",
                level="note", value=cut.protected_backdrop,
                next_action="protect_boxes 는 상자 안 화소를 모두 그대로 둡니다. 상자를 그림 안쪽으로 줄이거나 작은 상자 여러 개로 나누세요."))
    detected_mark = mark is not None and "removed" in mark
    item["watermark"] = mark if detected_mark else None
    item["watermark_candidate"] = None if detected_mark else mark
    removed = [] if not detected_mark else ([mark["box"]] if mark["removed"] else []) \
        + _boxes(mark.get("also_removed"))
    item["watermark_removed"] = bool(removed)
    marks = [{"kind": "hole_removed", "box": hole["box"]} for hole in cut.removed]
    marks[:0] = [{"kind": "mark_removed", "box": box} for box in removed]

    art = segment.art_mask(keyed)
    if mark_mask is not None:
        art = art & ~mark_mask
    if not art.any():
        findings.append(finding("no_art", "배경을 빼고 나니 남는 그림이 없습니다.", level="fail",
                                next_action="--key 와 입력 파일을 확인하세요."
                                + (" --erode-edge 를 빼거나 줄여 보세요." if options.erode_edge else "")))
        return Sheet(item, findings)

    if options.parts:
        findings += _key_report(item, keyed, background, keying.protect, mark_mask, _most(options),
                                keying.clean_gaps or bool(keying.seeds))
        if options.rects is not None:
            item["parts"], found = rects.check(keyed, options.rects, mark_mask)
            findings += found
            if options.rects_size not in (None, (width, height)):
                made_for = "x".join(map(str, options.rects_size))
                findings.append(finding("list_size_differs", f"목록은 {made_for} 시트용이라고 적혀 있습니다. 이 그림은 {width}x{height}입니다.",
                                        level="note", next_action="목록이 이 시트의 것인지 확인하세요."))
        return Sheet(item, findings, keyed=keyed)

    drawn = segment.art_mask(whole)
    detected = segment.detect_grid(drawn if mark_mask is None else drawn & ~mark_mask)
    cols, rows = options.grid or detected
    single = options.single  # the user says: one picture, however many pieces it has
    item["grid"] = f"{cols}x{rows}"
    item["grid_detected"] = f"{detected[0]}x{detected[1]}"
    if options.grid and tuple(options.grid) != detected:
        findings.append(finding("grid_mismatch",
                                f"지정한 격자 {cols}x{rows}와 감지한 격자 {detected[0]}x{detected[1]}가 다릅니다.",
                                level="note" if single else "warn",
                                next_action="시트라면 --grid 를 다시 주세요. 그림 한 장이면 그대로 쓰면 됩니다." if single
                                else "strip.png에서 칸이 맞게 나뉘었는지 확인하세요."))
    if not options.grid:
        findings.append(finding("grid_guessed", f"격자를 {cols}x{rows}로 추정했습니다.", level="note",
                                next_action="격자를 알면 --grid 열x행 으로 주세요."))
    if width % cols or height % rows:
        findings.append(finding("grid_uneven", f"{width}x{height}는 {cols}x{rows}로 나누어떨어지지 않습니다.",
                                next_action="칸 경계를 확인하세요."))
    if cols > width or rows > height:
        raise NatjangError("bad_grid", f"격자 {cols}x{rows}가 이미지보다 큽니다.", "--grid 를 확인하세요.")

    if options.directions:
        if len(options.directions) != rows:
            raise NatjangError("bad_directions",
                               f"--directions 는 {rows}개여야 합니다 (행 수).", "행 순서대로 적으세요.")
        directions = options.directions
    else:
        directions = DIRECTIONS_8 if rows == 8 else [f"row{r}" for r in range(rows)]
        if rows != 8 and not single:  # one picture has no directions to name
            findings.append(finding("directions_unnamed", f"행이 8개가 아니라 방향 이름을 row0부터 붙였습니다.",
                                    level="note", next_action="--directions 로 방향을 알려 주세요."))
    if len({safe_stem(d) for d in directions}) != len(directions):
        raise NatjangError("bad_directions", "--directions 에 같은 이름이 있습니다.", "행마다 다른 이름을 쓰세요.")
    if options.match_height is not None and options.match_height >= cols:
        raise NatjangError("bad_match_height", f"--match-height 는 0~{cols - 1}입니다.", "열 번호를 확인하세요.")

    frames, split_findings = segment.split(whole, cols, rows, expected=options.frames, ignore=mark_mask)
    findings += split_findings
    if options.min_cc_px is not None:
        cleaned = [segment.drop_specks(frame, options.min_cc_px) for frame in frames]
        frames = [frame for frame, _, _ in cleaned]
        pieces, pixels = sum(n for _, n, _ in cleaned), sum(n for _, _, n in cleaned)
        item["specks_removed"] = {"count": pieces, "pixels": pixels}
        if pieces:
            findings.append(finding(
                "specks_removed", f"{options.min_cc_px}px보다 작은 조각 {pieces}개({pixels}화소)를 지웠습니다.", level="note",
                value={**item["specks_removed"], "min_cc_px": options.min_cc_px},
                next_action="strip.png에서 반짝이나 파편 같은 이펙트가 지워지지 않았는지 확인하세요."))

    checked = frames
    if options.erode_edge is not None:  # the output is cut from the eroded picture, frame by frame
        frames, gone_cells = [], []
        for frame in checked:
            xs, ys = segment.edges(width, cols), segment.edges(height, rows)
            thinner = segment.recut(frame, keyed, xs[frame.col] + frame.x, ys[frame.row] + frame.y)
            if thinner is not None and options.min_cc_px is not None:
                thinner = segment.drop_specks(thinner, options.min_cc_px)[0]
            if thinner is None or thinner.mask.sum() < limits.TINY_CELL_PIXELS.value <= frame.mask.sum():
                gone_cells.append(f"r{frame.row}c{frame.col}")
            if thinner is not None:
                frames.append(thinner)
        findings += [finding("empty_cell", f"깎고 나니 빈 칸: {name}", limit=limits.TINY_CELL_PIXELS,
                             next_action="--erode-edge 를 빼거나 줄여 보세요.") for name in gone_cells]

    crowded, xs, ys = {}, segment.edges(width, cols), segment.edges(height, rows)
    for f in checked:
        pieces = segment.pose_blobs(f.mask)
        if len(pieces) > 1:  # boxes in source px, like every other box in the item
            left, top = xs[f.col] + f.x, ys[f.row] + f.y
            item.setdefault("several_figures", []).append(
                {"cell": f"r{f.row}c{f.col}", "boxes": [[left + x, top + y, w, h] for x, y, w, h in pieces]})
            crowded[f"r{f.row}c{f.col}"] = len(pieces)
    if crowded:
        listed = ", ".join(f"{name}({n}개)" for name, n in list(crowded.items())[:8])
        findings.append(finding(
            "several_figures",
            f"한 칸에 큰 덩어리가 둘 이상입니다: {listed}. 프레임 시트가 아니거나(파츠 시트·아틀라스) 격자가 틀렸을 수 있습니다.",
            level="note" if single else "warn", value=max(crowded.values()), limit=limits.POSE_BLOB_SHARE,
            next_action="items[].several_figures 의 상자로 어떤 덩어리인지 보세요. --grid 를 확인하세요. 파츠 시트·아틀라스면 결과를 쓰지 마세요. 몸에서 떨어진 무기·이펙트라면 strip.png를 확인한 뒤 쓰면 됩니다."))

    # a tile or a backdrop has no transparent pixel: reaching the edges is what it is for
    # said for one picture only, and not where a key backdrop was plainly meant to be cut
    full = (single or options.grid is not None and tuple(options.grid) == (1, 1)) and background.kind == "transparent" \
        and bool((loaded.rgba[..., 3] >= limits.OPAQUE_ALPHA.value).all()) \
        and chroma.detect_background(loaded.rgba).kind not in chroma.KEYS
    for frame in checked:  # margin of zero against the sheet or the cell
        xs, ys = segment.edges(width, cols), segment.edges(height, rows)
        cw, ch = xs[frame.col + 1] - xs[frame.col], ys[frame.row + 1] - ys[frame.row]
        fy, fx = np.nonzero(frame.mask)
        if not len(fx):
            continue
        left, right = frame.x + fx.min(), frame.x + fx.max() + 1
        top, bottom = frame.y + fy.min(), frame.y + fy.max() + 1
        if left <= 0 or top <= 0 or right >= cw or bottom >= ch:
            # cut art is solid at the edge; a stray faint pixel there (key or compression residue) is not
            X, Y = fx + frame.x, fy + frame.y
            # within 2 px: the cut line of clipped art is often softened, with solid art right behind it
            near = (X <= 2) | (Y <= 2) | (X >= cw - 3) | (Y >= ch - 3)
            solid = frame.rgba[fy, fx, 3] >= limits.SOLID_ALPHA.value
            faint = bool(solid.any() and not (solid & near).any())
            findings.append(finding(
                "touches_edge", f"r{frame.row}c{frame.col}: "
                + ("옅은 화소만 칸 경계에 닿습니다." if faint else "그림이 칸 경계에 닿거나 넘습니다."),
                level="note" if full or faint else "warn",
                next_action="불투명한 타일·배경이면 정상입니다." if full
                else "빛·연기처럼 옅게 끝나는 그림이 잘리지 않았는지만 보세요." if faint
                else "잘린 부분이 없는지 원본을 확인하세요."))

    findings += _key_report(item, keyed, background, keying.protect, mark_mask, _most(options),
                                keying.clean_gaps or bool(keying.seeds))

    cell = (width // cols, height // rows)
    preset_default, lowest, highest = pack.PRESETS[options.preset]
    long_side = options.cell or preset_default
    if not lowest <= long_side <= highest:
        raise NatjangError("bad_cell", f"--cell 은 {options.preset} 프리셋에서 {lowest}~{highest}입니다.",
                           "범위 안의 값을 쓰세요.")
    out_cell = pack.out_cell(cell, long_side)
    if options.keyed_only:
        pass  # nothing is resized: the keyed PNG has the size of the input
    elif max(cell) < long_side:
        findings.append(finding("upscaled", f"원본 칸 {max(cell)}px가 목표 {long_side}px보다 작아 확대됩니다.",
                                next_action="더 큰 해상도로 생성하거나 작은 프리셋을 쓰세요."))
    elif max(cell) > long_side:
        findings.append(finding("downscaled",
                                f"원본 칸 {cell[0]}x{cell[1]}px를 {out_cell[0]}x{out_cell[1]}px로 줄입니다. 원본에서 잰 좌표는 결과에 맞지 않습니다.",
                                level="note", next_action="원본 크기가 필요하면 natjang 결과 대신 원본을 쓰세요."))
    if not frames:
        return Sheet(item, findings, cols, rows, directions, keyed=keyed)
    padding = options.padding
    if options.keyed_only:
        padding = min(padding, (min(out_cell) - 1) // 2)
    if 2 * padding >= min(out_cell):
        raise NatjangError("bad_padding", f"--padding {options.padding}px가 출력 칸 {out_cell[0]}x{out_cell[1]}에 비해 큽니다.",
                           "--padding 을 줄이거나 --cell 을 키우세요.")

    anchor_x = options.anchor_x or "head"
    measured = []
    for frame in frames:
        ignore = None
        if mark_mask is not None:
            x0 = segment.edges(width, cols)[frame.col] + frame.x
            y0 = segment.edges(height, rows)[frame.row] + frame.y
            h, w = frame.mask.shape
            ignore = mark_mask[y0:y0 + h, x0:x0 + w]
        measured.append(anchor.measure(frame, anchor_x, cell[0], ignore))
    if options.match_height is not None:
        measured = anchor.match_height(measured, options.match_height, anchor_x, cell[0])

    align = anchor.alignment(options.motion, options.baseline_align)
    item["baseline_align"] = align
    # only "bottom" places each frame by its own anchor; a row shares the cell's middle, and center the box's
    if options.anchor_x and not options.keyed_only and (align == "center" or align in ("row", "sheet") and options.anchor_x != "cell"):
        findings.append(finding(
            "anchor_x_ignored",
            f"--anchor-x {options.anchor_x} 는 {align} 정렬에서 쓰지 않습니다(--motion {options.motion}).",
            next_action="프레임마다 그 기준으로 맞추려면 --baseline-align bottom 을 함께 주고, 아니면 --anchor-x 를 빼세요."))
    placement = anchor.place(measured, cell, out_cell, options.motion, padding, align)
    item["scale"] = round(placement.scale, 6)
    item["out_cell"] = list(out_cell)
    gone = [f"r{r}c{c}" for (r, c), value in sorted(placement.cells.items()) if not value[..., 3].any()]
    if gone and not options.keyed_only:
        findings.append(finding("art_lost", f"출력에서 그림이 사라진 칸: {', '.join(gone)}", level="fail",
                                next_action="--padding 과 프리셋을 확인하세요."))
    item["centroid_drift_px"] = placement.drift
    if not options.keyed_only:
        _add_out_boxes(item, placement, checked, segment.edges(width, cols), segment.edges(height, rows))
    views = {key: qa.game_view(value) for key, value in placement.cells.items()}

    rows_report = {}
    for r in range(rows):
        row_items = sorted((m for m in measured if m.frame.row == r), key=lambda m: m.frame.col)
        if not row_items:
            continue
        name = directions[r]
        row_cols = [m.frame.col for m in row_items]
        report, row_findings = qa.check_row(
            name, [views[(r, c)] for c in row_cols], row_cols, options.motion, options.cadence,
            {frame.col: frame.rgba for frame in frames if frame.row == r}, options.fade_warn)
        report["heights"] = [m.height for m in row_items]
        if report.get("stride_check") == "undetermined":
            row_findings.append(finding(
                "stride_unjudged", f"{name}행: 왼발·오른발이 바뀌었는지 판별하지 못했습니다. 판정에는 넣지 않았습니다.",
                level="note", next_action="strip.png에서 0번과 2번 접지의 앞다리를 눈으로 확인하세요."))
        if options.motion in anchor.ALIGNED_MOTIONS and align != "center":
            grounds = [m.by for m in row_items]
            jitter = (max(grounds) - min(grounds)) * placement.scale / qa.DPR
            report["baseline_range_game_px"] = round(jitter, 2)
            if jitter > limits.BASELINE_GAME_PX.value:
                report["warn"] = True
                row_findings.append(finding(
                    "baseline_jitter", f"{name}행: 원본에서 발 접지선이 흔들립니다. "
                    + ("정렬해 맞췄습니다." if align == "bottom" else f"--baseline-align {align} 라서 그대로 두었습니다."),
                    value=round(jitter, 2), limit=limits.BASELINE_GAME_PX,
                    next_action="의도한 점프라면 --motion other 를 쓰세요. 점프가 행을 넘어 이어지면 --baseline-align sheet 를 더하세요."))
        rows_report[name] = report
        findings += row_findings
    item["rows"] = rows_report
    return Sheet(item, findings, cols, rows, directions, placement, keyed, marks)


def _moved(placement: anchor.Placement, key: tuple[int, int], box: list, xs: list, ys: list, crop: tuple) -> list | None:
    """A source box in the output cell, relative to crop (x, y, w, h) and clipped to it."""
    x, y, *size = box
    x0, y0, x1, y1 = placement.moves[key]([x - xs[key[1]], y - ys[key[0]], *size])
    x0, y0 = max(0, math.floor(x0) - crop[0]), max(0, math.floor(y0) - crop[1])
    x1, y1 = min(crop[2], math.ceil(x1) - crop[0]), min(crop[3], math.ceil(y1) - crop[1])
    return [x0, y0, x1 - x0, y1 - y0] if x0 < x1 and y0 < y1 else None


def _drawn(cell: np.ndarray) -> tuple[int, int, int, int] | None:
    ys, xs = np.nonzero(cell[..., 3])
    if not len(ys):
        return None
    left, top = int(xs.min()), int(ys.min())
    return left, top, int(xs.max()) + 1 - left, int(ys.max()) + 1 - top


def _seed_notes(seeds: list, kind: str) -> list[dict]:
    """A seed that did next to nothing, could not be held to the backdrop, or cleared art, is said."""
    notes = []
    onto = [s for s in seeds if kind in chroma.KEYS and not s["key_coloured"] and not s.get("leans_slightly")
            and s["removed_px"] >= limits.POCKET_MIN_AREA.value]
    if onto:
        notes.append(finding(
            "seed_on_art",
            f"extra_seeds {[s['at'] for s in onto][:5]}: 배경색이 아닌 화소에 놓여 비슷한 색 "
            f"{sum(s['removed_px'] for s in onto)}화소를 지웠습니다. 그림이 지워졌을 수 있습니다.",
            value=sum(s["removed_px"] for s in onto),
            next_action="strip.png에서 빠진 곳을 확인하세요. 일부러 지운 것이면 그대로 쓰고, 아니면 씨앗을 배경 화소로 옮기거나 빼세요."))
    small = [s["at"] for s in seeds if s["removed_px"] < limits.POCKET_MIN_AREA.value]
    if small:
        notes.append(finding(
            "seed_took_little", f"extra_seeds {small[:5]}: 지운 화소가 {limits.POCKET_MIN_AREA.value}개보다 적습니다.",
            level="note", value=len(small), next_action="남은 자리의 한가운데 화소로 씨앗을 옮겨 보세요."))
    loose = [s["at"] for s in seeds if s.get("leans_slightly")]
    if loose:
        notes.append(finding(
            "seed_not_held",
            f"extra_seeds {loose[:5]}: 씨앗 색이 배경색을 약하게만 띠어, 비슷한 색을 배경색인지 가리지 않고 지웠습니다.",
            level="note", value=len(loose), next_action="strip.png에서 그림이 함께 지워지지 않았는지 확인하세요."))
    return notes


def _owners(frames: list, box: list, xs: list, ys: list, cleared: bool) -> list[tuple[int, int]]:
    """Which frames a source box belongs to: those with art inside it. Another frame's crop may cover
    the same spot without owning anything there. A cleared hole is empty, so its owner is the frame
    with the most art around it."""
    x, y, w, h = box

    def inside(frame, margin):
        left, top = xs[frame.col] + frame.x, ys[frame.row] + frame.y
        x0, y0 = max(0, x - margin - left), max(0, y - margin - top)
        x1, y1 = max(0, x + w + margin - left), max(0, y + h + margin - top)
        return int(frame.mask[y0:y1, x0:x1].sum())

    if cleared:
        counts = [(inside(f, 2), (f.row, f.col)) for f in frames]
        most, key = max(counts)
        return [key] if most else []
    return [(f.row, f.col) for f in frames if inside(f, 0)]


def _add_out_boxes(item: dict, placement: anchor.Placement, frames: list, xs: list, ys: list) -> None:
    """Listed source boxes also get their place in the output sheet: every frame has its own shift."""
    crops = {key: crop for key, cell in placement.cells.items() if (crop := _drawn(cell))}
    wide, high = placement.out_cell
    for name in ("holes_removed", "holes_kept", "key_leftover"):
        for spot in (item.get(name) or {}).get("boxes", []):
            spot["out"] = []
            for r, c in _owners(frames, spot["box"], xs, ys, cleared=name == "holes_removed"):
                if (crop := crops.get((r, c))) and (moved := _moved(placement, (r, c), spot["box"], xs, ys, crop)):
                    spot["out"].append([c * wide + crop[0] + moved[0], r * high + crop[1] + moved[1], *moved[2:]])


def _png(rgba: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgba).save(buffer, "PNG")
    return buffer.getvalue()


def _frame_files(sheet: Sheet, stem: str, options: Options) -> dict[str, bytes]:
    """Every output frame cropped to what is drawn, and <stem>.frames.json."""
    placement, folder = sheet.placement, f"{stem}_frames"
    width, height = sheet.item["size"]
    xs, ys = segment.edges(width, sheet.cols), segment.edges(height, sheet.rows)
    files, frames = {}, []
    for (r, c), cell in sorted(placement.cells.items()):
        crop = _drawn(cell)
        if crop is None:
            continue
        ox, oy, w, h = crop
        regions = [{"kind": mark["kind"], "box": box} for mark in sheet.marks
                   if (box := _moved(placement, (r, c), mark["box"], xs, ys, crop))]
        direction = sheet.directions[r]
        name = f"{safe_stem(direction)}_{c}.png"
        files[f"{folder}/{name}"] = _png(cell[oy:oy + h, ox:ox + w])
        frames.append({"file": name, "name": f"{stem}/{direction}/{c}", "group": f"{stem}/{direction}", "index": c,
                       "ow": placement.out_cell[0], "oh": placement.out_cell[1], "ox": ox, "oy": oy, "w": w, "h": h,
                       "ax": round(placement.ax - ox, 2), "by": round(placement.by - oy, 2), "regions": regions})
    expected = sheet.cols * sheet.rows if options.frames is None else options.frames
    missing = [f"{stem}/{sheet.directions[r]}/{c}" for r, c in
               (divmod(i, sheet.cols) for i in range(min(expected, sheet.cols * sheet.rows)))
               if (r, c) not in placement.cells or not placement.cells[(r, c)][..., 3].any()]
    index = manifest.frames_index(stem, folder, frames, options.fps, options.motion, missing)
    files[f"{stem}.frames.json"] = json.dumps(index, ensure_ascii=False, indent=2).encode()
    return files


def metrics(item: dict) -> dict:
    """The numbers an agent compares between runs, in one flat place. None = not measured."""
    holes = item.get("holes_removed") or {}
    return {"key_color": item.get("chroma"), "key_estimate": item.get("key_estimate"),
            "holes_removed": holes.get("count"), "holes_removed_px": holes.get("pixels"),
            "seeded_px": (item.get("mask_override") or {}).get("seeded_px"),
            "chroma_fringe": item.get("chroma_fringe"), "chroma_fringe_band": item.get("chroma_fringe_band"),
            "key_leftover_px": (item.get("key_leftover") or {}).get("pixels", 0 if item.get("chroma_fringe") is not None else None),
            "alpha0_rgb_nonzero": item.get("webp", {}).get("alpha0_rgb_nonzero"),
            "watermark_detected": item.get("watermark") is not None,
            "watermark_removed": item.get("watermark_removed", False)}


def render(sheet: Sheet, stem: str, options: Options, *, packed: bool) -> dict[str, bytes]:
    """Output files for one sheet, as name -> bytes. Fills in the item's output fields."""
    item, placement = sheet.item, sheet.placement
    files: dict[str, bytes] = {}
    if options.keyed_only or options.parts:
        if packed and sheet.keyed is not None and status_of(sheet.findings) != "fail":
            files[f"{stem}_keyed.png"] = _png(sheet.keyed)
            item["keyed_png"] = f"{stem}_keyed.png"
            if options.rects is not None:
                files |= rects.cut(sheet.keyed, options.rects, stem)
                item["parts_json"] = f"{stem}{rects.SUFFIX}"
        return files
    if placement is None:
        return files
    anchor_xy = (placement.ax, placement.by)
    files[f"{stem}_strip.png"] = preview.strip(placement.cells, sheet.cols, sheet.rows, placement.out_cell, anchor_xy)
    previews = [f"{stem}_strip.png"]
    for r in range(sheet.rows):
        cols = sorted(c for row, c in placement.cells if row == r)
        if not cols:
            continue
        data, kept = preview.gif([placement.cells[(r, c)] for c in cols], options.fps)
        name = f"{stem}_{safe_stem(sheet.directions[r])}.gif"
        files[name] = data
        previews.append(name)
        if kept != len(cols):
            item.setdefault("gif_merged_rows", []).append(sheet.directions[r])
    item["previews"] = previews
    if not packed:
        return files

    pixels = pack.assemble(placement.cells, sheet.cols, sheet.rows, placement.out_cell)
    size = (pixels.shape[1], pixels.shape[0])
    sheet.findings += pack.size_findings(*size)
    if status_of(sheet.findings) == "fail":
        return files
    data, stats = pack.encode(pixels, options.quality, options.lossless)
    if options.lossless and stats["alpha0_rgb_nonzero"]:
        sheet.findings.append(finding("transparent_rgb", "투명 화소의 RGB가 0이 아닙니다.", level="fail",
                                      value=stats["alpha0_rgb_nonzero"]))
    files[f"{stem}.webp"] = data
    entry = manifest.sheet_entry(f"{stem}.webp", size, sheet.cols, sheet.rows, placement.out_cell,
                                 sheet.directions, placement, options.fps, options.padding, options.motion,
                                 options.baseline_align)
    entry["previews"] = previews
    if options.max_bytes is not None and len(data) > options.max_bytes:
        sheet.findings.append(finding(
            "output_over_max_bytes", f"시트가 {len(data)}바이트로 --max-bytes {options.max_bytes}를 넘습니다.",
            value={"bytes": len(data), "max_bytes": options.max_bytes},
            next_action="--lossless 를 빼거나, 작은 프리셋을 쓰거나, 시트를 나누세요."))
    extra: dict[str, bytes] = {}
    if options.keyed_png:
        extra[f"{stem}_keyed.png"] = _png(sheet.keyed)
        item["keyed_png"] = f"{stem}_keyed.png"
    if options.frames_png:
        extra |= _frame_files(sheet, stem, options)
        item["frames_json"] = f"{stem}.frames.json"
    if extra:
        entry["extra_files"] = list(extra)  # so that --force can take them away again
        files |= extra
    files[f"{stem}.meta.json"] = json.dumps(entry, ensure_ascii=False, indent=2).encode()
    item.update(output=f"{stem}.webp", output_size=list(size), bytes_after=len(data), webp=stats,
                **pack.memory_report(*size))
    return files
