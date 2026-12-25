"""One sheet from bytes to verdict (inspect) and to files (process)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import ndimage

from . import anchor, chroma, inputs, limits, manifest, pack, preview, qa, segment, watermark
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
    anchor_x: str = "head"
    match_height: int | None = None
    directions: list[str] | None = None
    fps: float = limits.DEFAULT_FPS.value
    remove_mark: bool = False
    fade_warn: float | None = None
    quality: int = 85
    lossless: bool = False


@dataclass
class Sheet:
    item: dict
    findings: list
    cols: int = 0
    rows: int = 0
    directions: list | None = None
    placement: anchor.Placement | None = None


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


def _watermark(rgba: np.ndarray, background: chroma.Background, remove: bool, source_format: str):
    """Return (keyed sheet, mark info, footprint, findings)."""
    mark = watermark.find(rgba)
    keyed = chroma.key_out(rgba, background)
    short_side = min(rgba.shape[:2])
    small = short_side < limits.MARK_MIN_SIDE.value  # no listed Gemini output is this small
    if mark is None or small:
        other = mark or watermark.find_elsewhere(rgba)
        if other is None:
            return keyed, None, None, []
        candidate = {"box": other.box, "score": round(other.score, 3),
                     "note": "작은 그림이라 판정하지 않은 후보" if small else "출처 있는 문턱이 없어 판정하지 않은 후보"}
        notes = [finding("mark_on_small_image",
                         f"짧은 변이 {short_side}px인 그림에서 별 모양이 보였지만 판정하지 않았고 지우지도 않았습니다.",
                         level="note", value=candidate, limit=limits.MARK_MIN_SIDE,
                         next_action="잘라낸 조각이라면 원본 전체를 검수하세요.")] if mark else []
        return keyed, candidate, None, notes
    mask = watermark.footprint(mark, rgba.shape[:2])
    restored = watermark.unblend(rgba, mark)
    uncertain = remove and mark.score < limits.MARK_SNAP.value  # removing a false match damages art
    remove = remove and not uncertain
    keyed_restored = chroma.key_out(restored, background)
    art = segment.art_mask(keyed_restored)
    # art under the mark: solid pixels inside it that continue outside it
    grown = ndimage.binary_dilation(mask, structure=chroma.EIGHT, iterations=2)
    labels, _ = ndimage.label(art, structure=chroma.EIGHT)
    reaching = np.unique(labels[art & ~grown])
    overlap = int((np.isin(labels, reaching[reaching > 0]) & mask).sum())
    info = {"box": mark.box, "score": round(mark.score, 3), "profile": mark.profile,
            "at_expected_position": mark.expected_position, "overlaps_art_px": overlap, "removed": remove}
    findings = [finding(
        "gemini_mark_removed" if remove else "gemini_mark",
        "보이는 별 마크를 역계산으로 지웠습니다. strip.png에서 그 자리를 확인하세요." if remove
        else "보이는 별 마크로 보이는 것이 있습니다. 그대로 두었습니다.",
        value=info, limit=limits.MARK_SCORE,
        next_action="" if remove else "원본이 손대지 않은 파일이면 process --remove-mark 를 쓰세요.")]
    if uncertain:
        findings.append(finding("mark_uncertain", "별 마크인지 확실하지 않아 지우지 않았습니다.",
                                value=round(mark.score, 3), limit=limits.MARK_SNAP,
                                next_action="strip.png에서 그 자리를 확인하세요."))
    if overlap:
        findings.append(finding("mark_overlaps_art", "별 마크가 그림과 겹칩니다. 눈으로 확인해야 합니다.",
                                value=overlap, next_action="strip.png에서 겹친 자리를 확인하세요."))
    if remove and source_format == "JPEG":
        findings.append(finding("mark_restore_approximate", "JPEG 원본이라 별 마크 복원이 정확하지 않습니다.",
                                next_action="가능하면 PNG 원본을 쓰세요."))
    footprint = mask
    if remove:
        keyed = keyed_restored
        footprint = None
    return keyed, info, footprint, findings


def analyse(source: inputs.Source, options: Options) -> Sheet:
    loaded = inputs.decode(source)
    height, width = loaded.rgba.shape[:2]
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

    keyed, mark, mark_mask, mark_findings = _watermark(
        loaded.rgba, background, options.remove_mark, loaded.info["format"])
    findings += mark_findings
    detected_mark = mark is not None and "removed" in mark
    item["watermark"] = mark if detected_mark else None
    item["watermark_candidate"] = None if detected_mark else mark
    item["watermark_removed"] = bool(detected_mark and mark["removed"])

    art = segment.art_mask(keyed)
    if mark_mask is not None:
        art = art & ~mark_mask
    if not art.any():
        findings.append(finding("no_art", "배경을 빼고 나니 남는 그림이 없습니다.", level="fail",
                                next_action="--key 와 입력 파일을 확인하세요."))
        return Sheet(item, findings)

    detected = segment.detect_grid(art)
    cols, rows = options.grid or detected
    item["grid"] = f"{cols}x{rows}"
    item["grid_detected"] = f"{detected[0]}x{detected[1]}"
    if options.grid and tuple(options.grid) != detected:
        findings.append(finding("grid_mismatch",
                                f"지정한 격자 {cols}x{rows}와 감지한 격자 {detected[0]}x{detected[1]}가 다릅니다.",
                                next_action="strip.png에서 칸이 맞게 나뉘었는지 확인하세요."))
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
        if rows != 8:
            findings.append(finding("directions_unnamed", f"행이 8개가 아니라 방향 이름을 row0부터 붙였습니다.",
                                    level="note", next_action="--directions 로 방향을 알려 주세요."))
    if len({safe_stem(d) for d in directions}) != len(directions):
        raise NatjangError("bad_directions", "--directions 에 같은 이름이 있습니다.", "행마다 다른 이름을 쓰세요.")
    if options.match_height is not None and options.match_height >= cols:
        raise NatjangError("bad_match_height", f"--match-height 는 0~{cols - 1}입니다.", "열 번호를 확인하세요.")

    frames, split_findings = segment.split(keyed, cols, rows, expected=options.frames, ignore=mark_mask)
    findings += split_findings

    crowded = {f"r{f.row}c{f.col}": n for f in frames if (n := segment.pose_blobs(f.mask)) > 1}
    if crowded:
        listed = ", ".join(f"{name}({n}개)" for name, n in list(crowded.items())[:8])
        findings.append(finding(
            "several_figures",
            f"한 칸에 큰 덩어리가 둘 이상입니다: {listed}. 프레임 시트가 아니거나(파츠 시트·아틀라스) 격자가 틀렸을 수 있습니다.",
            value=max(crowded.values()), limit=limits.POSE_BLOB_SHARE,
            next_action="--grid 를 확인하세요. 파츠 시트·아틀라스면 결과를 쓰지 마세요. 몸에서 떨어진 무기·이펙트라면 strip.png를 확인한 뒤 쓰면 됩니다."))

    for frame in frames:  # margin of zero against the sheet or the cell
        xs, ys = segment.edges(width, cols), segment.edges(height, rows)
        cw, ch = xs[frame.col + 1] - xs[frame.col], ys[frame.row + 1] - ys[frame.row]
        fy, fx = np.nonzero(frame.mask)
        if not len(fx):
            continue
        left, right = frame.x + fx.min(), frame.x + fx.max() + 1
        top, bottom = frame.y + fy.min(), frame.y + fy.max() + 1
        if left <= 0 or top <= 0 or right >= cw or bottom >= ch:
            findings.append(finding("touches_edge", f"r{frame.row}c{frame.col}: 그림이 칸 경계에 닿거나 넘습니다.",
                                    next_action="잘린 부분이 없는지 원본을 확인하세요."))

    if background.kind in chroma.KEYS:
        fringe = chroma.fringe_share(keyed, background.kind)
        item["chroma_fringe"] = round(fringe, 5)
        if fringe > limits.FRINGE_SHARE.value:
            findings.append(finding("chroma_fringe", "가장자리에 배경색이 남아 있습니다.", value=round(fringe, 5),
                                    limit=limits.FRINGE_SHARE, next_action="strip.png 가장자리를 확인하세요."))
        material = chroma.key_like_material(keyed, background.kind)
        if material > limits.KEY_MATERIAL_SHARE.value:
            findings.append(finding(
                "key_coloured_art", "그림 안에 배경색과 비슷한 색이 있습니다. 일부가 지워졌을 수 있습니다.",
                value=round(material, 4),
                limit=limits.KEY_MATERIAL_SHARE,
                next_action="strip.png에서 빠진 곳이 없는지 확인하고, 배경색을 바꿔 생성하세요."))

    elif background.kind == "transparent":
        halo = max(chroma.fringe_share(keyed, kind) for kind in chroma.KEYS)
        item["chroma_fringe"] = round(halo, 5)
        if halo > limits.FRINGE_SHARE.value:
            findings.append(finding("edge_key_colour", "투명 입력의 가장자리에 초록/마젠타 색이 있습니다. 그림 색일 수 있습니다.",
                                    level="note", value=round(halo, 5), limit=limits.FRINGE_SHARE,
                                    next_action="strip.png 가장자리를 확인하세요."))

    cell = (width // cols, height // rows)
    preset_default, lowest, highest = pack.PRESETS[options.preset]
    long_side = options.cell or preset_default
    if not lowest <= long_side <= highest:
        raise NatjangError("bad_cell", f"--cell 은 {options.preset} 프리셋에서 {lowest}~{highest}입니다.",
                           "범위 안의 값을 쓰세요.")
    out_cell = pack.out_cell(cell, long_side)
    if max(cell) < long_side:
        findings.append(finding("upscaled", f"원본 칸 {max(cell)}px가 목표 {long_side}px보다 작아 확대됩니다.",
                                next_action="더 큰 해상도로 생성하거나 작은 프리셋을 쓰세요."))
    elif max(cell) > long_side:
        findings.append(finding("downscaled",
                                f"원본 칸 {cell[0]}x{cell[1]}px를 {out_cell[0]}x{out_cell[1]}px로 줄입니다. 원본에서 잰 좌표는 결과에 맞지 않습니다.",
                                level="note", next_action="원본 크기가 필요하면 natjang 결과 대신 원본을 쓰세요."))
    if not frames:
        return Sheet(item, findings, cols, rows, directions)
    if 2 * options.padding >= min(out_cell):
        raise NatjangError("bad_padding", f"--padding {options.padding}px가 출력 칸 {out_cell[0]}x{out_cell[1]}에 비해 큽니다.",
                           "--padding 을 줄이거나 --cell 을 키우세요.")

    measured = []
    for frame in frames:
        ignore = None
        if mark_mask is not None:
            x0 = segment.edges(width, cols)[frame.col] + frame.x
            y0 = segment.edges(height, rows)[frame.row] + frame.y
            h, w = frame.mask.shape
            ignore = mark_mask[y0:y0 + h, x0:x0 + w]
        measured.append(anchor.measure(frame, options.anchor_x, cell[0], ignore))
    if options.match_height is not None:
        measured = anchor.match_height(measured, options.match_height, options.anchor_x, cell[0])

    placement = anchor.place(measured, cell, out_cell, options.motion, options.padding)
    item["scale"] = round(placement.scale, 6)
    item["out_cell"] = list(out_cell)
    gone = [f"r{r}c{c}" for (r, c), value in sorted(placement.cells.items()) if not value[..., 3].any()]
    if gone:
        findings.append(finding("art_lost", f"출력에서 그림이 사라진 칸: {', '.join(gone)}", level="fail",
                                next_action="--padding 과 프리셋을 확인하세요."))
    item["centroid_drift_px"] = placement.drift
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
        if options.motion in anchor.ALIGNED_MOTIONS:
            grounds = [m.by for m in row_items]
            jitter = (max(grounds) - min(grounds)) * placement.scale / qa.DPR
            report["baseline_range_game_px"] = round(jitter, 2)
            if jitter > limits.BASELINE_GAME_PX.value:
                report["warn"] = True
                row_findings.append(finding(
                    "baseline_jitter", f"{name}행: 원본에서 발 접지선이 흔들립니다. 정렬해 맞췄습니다.",
                    value=round(jitter, 2), limit=limits.BASELINE_GAME_PX,
                    next_action="의도한 점프라면 --motion other 를 쓰세요."))
        rows_report[name] = report
        findings += row_findings
    item["rows"] = rows_report
    return Sheet(item, findings, cols, rows, directions, placement)


def render(sheet: Sheet, stem: str, options: Options, *, packed: bool) -> dict[str, bytes]:
    """Output files for one sheet, as name -> bytes. Fills in the item's output fields."""
    item, placement = sheet.item, sheet.placement
    files: dict[str, bytes] = {}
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
                                 sheet.directions, placement, options.fps, options.padding, options.motion)
    entry["previews"] = previews
    files[f"{stem}.meta.json"] = json.dumps(entry, ensure_ascii=False, indent=2).encode()
    item.update(output=f"{stem}.webp", output_size=list(size), bytes_after=len(data), webp=stats,
                **pack.memory_report(*size))
    return files
