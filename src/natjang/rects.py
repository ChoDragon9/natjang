"""Cut a parts sheet by a list of rectangles and put the parts back where they were.

The list is natjang's own {"parts": [{"name", "x", "y", "w", "h"}]} or the JSON that
TexturePacker, PixiJS and Aseprite use: frames -> frame {x, y, w, h} (criteria R1-R9).
"""

from __future__ import annotations

import io
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from . import inputs, limits, manifest
from .chroma import EIGHT
from .report import NatjangError, finding
from .segment import art_mask

SUFFIX = ".parts.json"
LISTED = 20        # names and boxes written out per finding


@dataclass(frozen=True)
class Part:
    name: str   # as the list wrote it
    file: str   # safe file name without .png
    x: int
    y: int
    w: int
    h: int

    @property
    def area(self) -> tuple[slice, slice]:
        return slice(self.y, self.y + self.h), slice(self.x, self.x + self.w)


def _bad(message: str) -> NatjangError:
    return NatjangError("bad_rects", f"--rects: {message}",
                        '{"parts":[{"name":"head","x":0,"y":0,"w":64,"h":64}]} 또는 TexturePacker·Aseprite JSON을 주세요.')


def file_name(name: str) -> str:
    """A name from the list as one plain file name: no folders, so nothing can leave the output folder."""
    stem = re.sub(r"\.(png|jpe?g|webp)$", "", name, flags=re.IGNORECASE)
    return re.sub(r"[^\w.\- ]+", "_", stem).strip(" .")


def same_file(name: str) -> str:
    """Names that are one file on some disks: letter case and composed or decomposed letters."""
    return unicodedata.normalize("NFC", name).casefold()


def _writable(text: str) -> bool:
    """Whether it can go into a UTF-8 file and a path: no lone surrogate, no control character."""
    return not any(unicodedata.category(ch) in ("Cc", "Cs") for ch in text)


def listed_size(data: dict) -> tuple[int, int] | None:
    """The sheet size a TexturePacker or Aseprite list was made for, if it says."""
    own = data.get("size")  # natjang's own .parts.json, used again as a list
    if isinstance(own, list) and len(own) == 2 and all(type(v) is int for v in own):
        return own[0], own[1]
    meta = data.get("meta")
    size = meta.get("size") if isinstance(meta, dict) else None
    if not isinstance(size, dict) or type(size.get("w")) is not int or type(size.get("h")) is not int:
        return None
    return size["w"], size["h"]


def _entries(data: dict) -> list[tuple[object, object, bool]]:
    """(name, rectangle holder, rotated) for every entry, whichever format."""
    if ("parts" in data) == ("frames" in data):
        raise _bad('"parts" 나 "frames" 중 하나가 있어야 합니다.')
    if "parts" in data:
        if not isinstance(data["parts"], list) or not all(isinstance(p, dict) for p in data["parts"]):
            raise _bad('"parts"는 객체의 목록이어야 합니다.')
        return [(p.get("name"), p, bool(p.get("rotated"))) for p in data["parts"]]
    frames = data["frames"]
    if isinstance(frames, dict):
        listed = list(frames.items())
    elif isinstance(frames, list) and all(isinstance(f, dict) for f in frames):
        listed = [(f.get("filename"), f) for f in frames]
    else:
        raise _bad('"frames"는 객체나 객체의 목록이어야 합니다.')
    if not all(isinstance(f, dict) and isinstance(f.get("frame"), dict) for _, f in listed):
        raise _bad('"frames"의 항목마다 "frame": {x, y, w, h}가 있어야 합니다.')
    return [(name, f["frame"], bool(f.get("rotated"))) for name, f in listed]


def parse(data: dict) -> list[Part]:
    entries = _entries(data)
    if not entries:
        raise _bad("목록이 비어 있습니다.")
    if len(entries) > limits.PARTS_MAX.value:
        raise _bad(f"항목이 {len(entries)}개로 {limits.PARTS_MAX.value}개를 넘습니다.")
    parts, used = [], {}
    for name, box, rotated in entries:
        if not isinstance(name, str) or not name.strip() or not _writable(name):
            raise _bad("이름이 없거나, 글자가 아니거나, 제어 문자가 있는 항목이 있습니다.")
        shown = name.encode("unicode_escape").decode()[:60]
        if rotated:
            raise _bad(f"{shown}: 회전해 담은 조각(rotated)은 지원하지 않습니다. 회전을 끄고 다시 내보내세요.")
        values = [box.get(key) for key in ("x", "y", "w", "h")]
        if any(type(v) is not int for v in values):
            raise _bad(f"{shown}: x, y, w, h는 정수여야 합니다.")
        x, y, w, h = values
        if x < 0 or y < 0 or w < 1 or h < 1:
            raise _bad(f"{shown}: x, y는 0 이상, w, h는 1 이상이어야 합니다.")
        stem = file_name(name)
        if not stem or len(stem.encode("utf-8")) > limits.PART_NAME_BYTES.value:
            raise _bad(f"{shown}: 파일 이름으로 쓸 수 없습니다.")
        key = same_file(stem)
        if key in used:
            raise _bad(f"{shown}: {used[key]}와 파일 이름이 겹칩니다.")
        used[key] = shown
        parts.append(Part(name, stem, x, y, w, h))
    if sum(p.w * p.h for p in parts) > limits.MAX_PIXELS.value:
        raise _bad(f"상자 넓이의 합이 {limits.MAX_PIXELS.value}화소를 넘습니다.")
    return parts


def inside(parts: list[Part], width: int, height: int) -> None:
    for p in parts:
        if p.x + p.w > width or p.y + p.h > height:
            raise _bad(f"{p.file}: 상자 [{p.x}, {p.y}, {p.w}, {p.h}]가 이미지 {width}x{height} 밖으로 나갑니다.")


def check(keyed: np.ndarray, parts: list[Part], ignore: np.ndarray | None = None) -> tuple[dict, list[dict]]:
    """What the list cuts through, leaves behind or finds empty. Pieces below TINY_CELL_PIXELS are specks."""
    mask = art_mask(keyed)
    if ignore is not None:
        mask &= ~ignore
    labels, count = ndimage.label(mask, structure=EIGHT)
    sizes = np.bincount(labels.ravel(), minlength=count + 1)
    spots = ndimage.find_objects(labels)
    big = sizes >= limits.TINY_CELL_PIXELS.value
    big[0] = False
    touched: list[list[int]] = [[] for _ in range(count + 1)]  # which parts hold pixels of each piece
    whole = np.zeros(count + 1, bool)                           # pieces that some rectangle holds entirely
    union = np.zeros(mask.shape, bool)
    empty, tiny = [], []
    own = np.zeros(len(parts), bool)  # boxes that hold some piece entirely, of any size
    for i, p in enumerate(parts):
        union[p.area] = True
        inner = labels[p.area]
        for label in np.unique(inner[inner > 0]):
            ys, xs = spots[label - 1]
            touched[label].append(i)
            if p.x <= xs.start and xs.stop <= p.x + p.w and p.y <= ys.start and ys.stop <= p.y + p.h:
                whole[label] = True
                own[i] = True  # a small part of its own counts too: a neighbour's corner does not cut it
        held = int(np.count_nonzero(inner))
        if not held:
            empty.append(p.file)
        elif held < limits.TINY_CELL_PIXELS.value:
            tiny.append(p.file)

    def box(label: int) -> list[int]:
        ys, xs = spots[label - 1]
        return [int(xs.start), int(ys.start), int(xs.stop - xs.start), int(ys.stop - ys.start)]

    cut = [label for label in np.flatnonzero(big & ~whole) if touched[label]]
    halved = set()  # boxes with no whole piece of their own, only one that another box holds entirely
    outside = [label for label in np.flatnonzero(big) if not touched[label]]
    neighbours = []
    for label in np.flatnonzero(big & whole):
        for i in touched[label]:
            p, (ys, xs) = parts[i], spots[label - 1]
            if not (p.x <= xs.start and xs.stop <= p.x + p.w and p.y <= ys.start and ys.stop <= p.y + p.h):
                if own[i]:
                    neighbours.append(i)
                else:
                    halved.add(i)
                    cut.append(label)
    lost = int((mask & ~union).sum())
    faint = (keyed[..., 3] > 0) & ~art_mask(keyed) & ~union
    if ignore is not None:
        faint &= ~ignore
    report = {"count": len(parts), "art_px_outside": lost, "faint_px_outside": int(faint.sum())}
    findings = []
    if cut:
        cut = sorted(set(cut))
        names = sorted({parts[i].file for label in cut for i in touched[label] if not whole[label] or i in halved})
        findings.append(finding(
            "part_cut", f"그림이 상자 가장자리에서 잘립니다: {', '.join(names[:8])} ({len(cut)}곳)",
            value={"parts": names[:LISTED], "boxes": [box(label) for label in cut[:LISTED]], "count": len(cut)},
            limit=limits.TINY_CELL_PIXELS,
            next_action="상자를 그림 전체가 들어가게 넓히세요. 두 파츠가 붙어 그려진 것이면 시트에서 사이를 띄우세요."))
    if outside:
        findings.append(finding(
            "art_outside_parts", f"어느 상자에도 없는 그림이 {len(outside)}곳 있습니다.",
            value={"boxes": [box(label) for label in outside[:LISTED]], "count": len(outside)},
            limit=limits.TINY_CELL_PIXELS, next_action="목록에 빠진 파츠가 없는지 확인하세요."))
    if empty:
        findings.append(finding(
            "empty_part", f"그림이 없는 상자: {', '.join(empty[:8])} ({len(empty)}개)",
            value={"parts": empty[:LISTED], "count": len(empty)},
            next_action="상자 좌표가 이 시트의 것인지 확인하세요."))
    if tiny:
        findings.append(finding(
            "tiny_part", f"그림이 아주 작은 상자: {', '.join(tiny[:8])} ({len(tiny)}개)", level="note",
            value={"parts": tiny[:LISTED], "count": len(tiny)}, limit=limits.TINY_CELL_PIXELS,
            next_action="작은 파츠가 맞는지, 좌표가 밀리지 않았는지 확인하세요."))
    if neighbours:
        chosen = [parts[i] for i in sorted(set(neighbours))]
        findings.append(finding(
            "part_has_neighbour",
            f"다른 조각이 가장자리에 걸친 상자: {', '.join(p.file for p in chosen[:8])} ({len(chosen)}개)", level="note",
            value={"parts": [p.file for p in chosen[:LISTED]], "boxes": [[p.x, p.y, p.w, p.h] for p in chosen[:LISTED]],
                   "count": len(chosen)},
            next_action="남의 조각이면 그 PNG에서 지우고, 이 파츠의 일부가 잘린 것이면 상자를 넓히세요."))
    if faint.any():
        findings.append(finding(
            "faint_outside_parts", f"상자 밖의 아주 옅은 화소 {int(faint.sum())}개(빛 번짐 등)는 파츠에 들어가지 않습니다.",
            level="note", value=int(faint.sum()), limit=limits.EMPTY_ALPHA,
            next_action="빛 번짐이 필요한 파츠면 상자를 넓히세요."))
    specks = int((mask & ~union & ~big[labels]).sum())
    if specks:
        findings.append(finding(
            "specks_outside_parts", f"상자 밖의 작은 화소 {specks}개는 파츠에 들어가지 않습니다.", level="note",
            value=specks, limit=limits.TINY_CELL_PIXELS))
    return report, findings


def png(rgba: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgba).save(buffer, "PNG")
    return buffer.getvalue()


def cut(keyed: np.ndarray, parts: list[Part], stem: str) -> dict[str, bytes]:
    """Every part at the size of its rectangle, and <stem>.parts.json saying where each came from."""
    files, listed = {}, []
    for p in parts:
        name = f"{stem}_parts/{p.file}.png"
        files[name] = png(keyed[p.area])
        listed.append({"name": p.name, "file": name, "x": p.x, "y": p.y, "w": p.w, "h": p.h})
    data = {"generator": manifest.GENERATOR, "kind": "parts", "schema": 1,
            "size": [keyed.shape[1], keyed.shape[0]], "parts": listed}
    files[f"{stem}{SUFFIX}"] = json.dumps(data, ensure_ascii=False, indent=2).encode()
    return files


def listed_files(data: object, folder: Path) -> list[Path]:
    """The part files a .parts.json names, each checked to stay inside its folder."""
    if not isinstance(data, dict) or data.get("kind") != "parts" or not isinstance(data.get("parts"), list):
        raise NatjangError("bad_parts_json", "natjang이 만든 .parts.json이 아닙니다.", "process --rects 의 결과를 주세요.")
    paths = []
    for entry in data["parts"]:
        name = entry.get("file") if isinstance(entry, dict) else None
        path = Path(name) if isinstance(name, str) and "\x00" not in name else None
        if path is None or not _writable(name) or path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".png" \
                or not (folder / path).resolve().is_relative_to(folder.resolve()):
            raise NatjangError("bad_parts_json", "파츠 파일 경로가 목록 폴더 안의 PNG가 아닙니다.", "목록을 고치지 마세요.")
        paths.append(folder / path)
    return paths


def _changed(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    """Pixels that look different. An editor that stores premultiplied colour moves it by up to one
    8-bit level (rounding twice), which is not an edit."""
    a, b = first.astype(np.int32), second.astype(np.int32)
    colour = np.abs(a[..., :3] * a[..., 3:] - b[..., :3] * b[..., 3:]).max(axis=2) > 255
    return colour | (a[..., 3] != b[..., 3])


def assemble(data: object, folder: Path) -> tuple[np.ndarray, list[dict], list[Path]]:
    """The parts back at their places on an empty sheet. Where rectangles overlap, the later part's
    visible pixels replace the earlier ones; its empty pixels leave them."""
    paths = listed_files(data, folder)
    size = data.get("size")
    if not (isinstance(size, list) and len(size) == 2 and all(type(v) is int and v > 0 for v in size)
            and size[0] * size[1] <= limits.MAX_PIXELS.value):
        raise NatjangError("bad_parts_json", "size가 [폭, 높이]가 아닙니다.", "process --rects 의 결과를 주세요.")
    parts = parse({"parts": [{k: v for k, v in e.items() if k != "file"} for e in data["parts"]]})
    inside(parts, *size)
    canvas = np.zeros((size[1], size[0], 4), np.uint8)
    used = np.zeros(canvas.shape[:2], bool)
    overlap, opaque, conflicts, differing = False, [], [], 0
    for p, path in zip(parts, paths):
        if not path.is_file():
            raise NatjangError("part_missing", f"파츠 파일이 없습니다: {path.name}", "파일을 되돌리거나 목록을 다시 만드세요.")
        pixels = inputs.decode(inputs.Source(path.name, path.read_bytes(), path.resolve())).rgba
        if pixels.shape[:2] != (p.h, p.w):
            raise NatjangError("part_size_changed",
                               f"{path.name}: {pixels.shape[1]}x{pixels.shape[0]}입니다. 자리는 {p.w}x{p.h}입니다.",
                               "파츠 PNG의 크기를 바꾸지 말고 저장하세요.")
        overlap = overlap or bool(used[p.area].any())
        used[p.area] = True
        visible = pixels[..., 3] > 0
        differs = visible & (canvas[p.area][..., 3] > 0) & _changed(canvas[p.area], pixels)
        if differs.any():  # parts cut from one sheet agree where they overlap, so one of them was edited
            conflicts.append(p.file)
            differing += int(differs.sum())
        canvas[p.area][visible] = pixels[visible]
        if (pixels[..., 3] == 255).all():
            opaque.append(p.file)
    findings = []
    if conflicts:
        findings.append(finding(
            "parts_conflict",
            f"겹친 상자의 파츠가 서로 다릅니다({differing}화소). 뒤에 있는 파츠가 덮었습니다: {', '.join(conflicts[:8])}",
            value={"parts": conflicts[:LISTED], "pixels": differing},
            next_action="앞 파츠를 고쳤다면 겹친 곳이 덮였습니다. 뒤 파츠에서 그 자리를 지우고 다시 붙이세요."))
    elif overlap:
        findings.append(finding("parts_overlap", "상자가 겹칩니다. 겹친 곳은 목록에서 뒤에 있는 파츠가 위에 놓입니다.",
                                level="note", next_action="겹친 곳을 지운 파츠가 있으면 결과를 눈으로 확인하세요."))
    if opaque:
        findings.append(finding("part_fully_opaque", f"투명한 곳이 없는 파츠: {', '.join(opaque[:8])}", level="note",
                                next_action="배경이 함께 저장되지 않았는지 확인하세요."))
    return canvas, findings, paths
