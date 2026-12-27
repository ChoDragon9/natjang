"""Engine manifest: one manifest.json built from the per-sheet *.meta.json files."""

from __future__ import annotations

import json
import math
from pathlib import Path

from PIL import Image

from . import anchor
from .report import finding

GENERATOR = "natjang"
SCHEMA = 1
UNITS = "pixels from the cell's top-left"
SHEET_KEYS = ("file", "size", "grid", "cell", "frames", "directions", "fps", "alpha", "anchor_units", "padding")
FRAME_KEYS = ("name", "row", "col", "direction", "x", "y", "w", "h", "ax", "by", "bounce")


def is_number(value) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large to be a number here
        return False


def is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def sheet_entry(file: str, size: tuple[int, int], cols: int, rows: int, cell: tuple[int, int],
                directions: list[str], placement, fps: float, padding: int, motion: str,
                align: str | None = None) -> dict:
    stem = Path(file).stem
    frames = []
    for r, c in sorted(placement.cells):
        frames.append({"name": f"{stem}/{directions[r]}/{c}", "row": r, "col": c, "direction": directions[r],
                       "x": c * cell[0], "y": r * cell[1], "w": cell[0], "h": cell[1],
                       "ax": placement.ax, "by": placement.by, "bounce": placement.bounce[(r, c)]})
    return {"file": file, "size": list(size), "grid": f"{cols}x{rows}", "cell": list(cell), "motion": motion,
            "baseline_align": anchor.alignment(motion, align), "directions": directions, "fps": fps, "alpha": "straight", "anchor_units": UNITS,
            "padding": padding, "frames": frames}


def frames_index(stem: str, folder: str, frames: list[dict], fps: float, motion: str,
                 missing: list[str]) -> dict:
    """<stem>.frames.json: the tight-cropped frame PNGs and how to put each back in its cell."""
    return {"generator": GENERATOR, "kind": "frames", "schema": SCHEMA, "sheet": stem, "fps": fps, "motion": motion,
            "missing": missing, "frames": [{**frame, "file": f"{folder}/{frame['file']}"} for frame in frames]}


def validate(manifest: dict, folder: Path) -> list[dict]:
    """Required fields present, anchors in pixels, rectangles inside the image."""
    findings = []

    def bad(message: str, file: str | None = None):
        findings.append(finding("manifest_invalid", message, level="fail", file=file,
                                next_action="process를 다시 실행해 meta 파일을 만드세요."))

    sheets = manifest.get("sheets")
    if not isinstance(sheets, list) or not sheets:
        bad("sheets가 비어 있습니다.")
        return findings
    seen = set()
    for sheet in sheets:
        name = sheet.get("file")
        missing = [key for key in SHEET_KEYS if key not in sheet]
        if missing:
            bad(f"필수 값이 없습니다: {', '.join(missing)}", str(name))
            continue
        frames, size = sheet["frames"], sheet["size"]
        wrong = [key for key, good in (
            ("file", isinstance(name, str) and name != ""),
            ("size", isinstance(size, list) and len(size) == 2 and all(is_int(v) for v in size)),
            ("fps", is_number(sheet["fps"])),
            ("frames", isinstance(frames, list) and len(frames) > 0 and all(isinstance(f, dict) for f in frames)),
        ) if not good]
        if wrong:
            bad(f"값의 형식이 다르거나 비어 있습니다: {', '.join(wrong)}", str(name))
            continue
        if name in seen:
            bad("같은 시트를 적은 *.meta.json 이 둘 이상입니다.", name)
        seen.add(name)
        path = folder / name
        if Path(name).name != name or not path.is_file():
            bad("시트 파일이 없습니다.", name)
            continue
        try:
            with Image.open(path) as image:
                if list(image.size) != size:
                    bad(f"size가 실제 이미지 {list(image.size)}와 다릅니다.", name)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            bad("시트 파일을 그림으로 읽지 못합니다.", name)
            continue
        if sheet["fps"] <= 0:
            bad("fps가 0 이하입니다.", name)
        lacking = sorted({key for frame in frames for key in FRAME_KEYS if key not in frame})
        if lacking:
            bad(f"프레임 필수 값이 없습니다: {', '.join(lacking)}", name)
            continue
        wrong = sorted({key for frame in frames for key in FRAME_KEYS if not (
            isinstance(frame[key], str) if key in ("name", "direction")
            else is_int(frame[key]) if key in ("row", "col", "x", "y", "w", "h")
            else is_number(frame[key]))})
        if wrong:
            bad(f"프레임 값의 형식이 다릅니다: {', '.join(wrong)}", name)
            continue
        if len({f["name"] for f in frames}) != len(frames):
            bad("프레임 이름이 겹칩니다.", name)
        if all(0 <= f["ax"] <= 1 and 0 <= f["by"] <= 1 for f in frames):
            bad("ax/by가 0~1 비율로 보입니다. 화소 단위여야 합니다.", name)
        for frame in frames:
            inside = (frame["w"] > 0 and frame["h"] > 0 and frame["x"] >= 0 and frame["y"] >= 0
                      and frame["x"] + frame["w"] <= size[0] and frame["y"] + frame["h"] <= size[1])
            if not inside or not (0 <= frame["ax"] <= frame["w"] and 0 <= frame["by"] <= frame["h"]):
                bad(f"{frame['name']}: 좌표가 범위를 벗어납니다.", name)
    return findings


def dropped(previous: Path, manifest: dict, folder: Path) -> list[dict]:
    """A sheet an earlier manifest listed, whose picture is still there, and that this one leaves out.
    The names are kept in ``manifest`` so that it is said again until the sheet is back or removed."""
    try:
        old = json.loads(previous.read_text(encoding="utf-8"))
        if old["generator"] != GENERATOR:
            return []
        listed = {s["file"] for s in old["sheets"]} | set(old.get("missing_meta", []))
        gone = sorted(n for n in listed - {str(s.get("file")) for s in manifest["sheets"]}
                      if Path(n).name == n and (folder / n).is_file())
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return []
    if gone:
        manifest["missing_meta"] = gone
    return [finding("manifest_sheet_dropped",
                    "전에 있던 시트가 manifest에서 빠졌습니다. 그 시트의 *.meta.json 이 없습니다.", file=name,
                    next_action="일부러 뺀 것이 아니면 그 시트를 process 로 다시 만드세요.") for name in gone]


def build(metas: list[dict]) -> dict:
    return {"generator": GENERATOR, "schema": SCHEMA, "sheets": sorted(metas, key=lambda m: str(m.get("file")))}


def load_metas(folder: Path) -> list[dict]:
    metas = []
    for path in sorted(folder.glob("*.meta.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            data = {"file": path.name}
        metas.append(data if isinstance(data, dict) else {"file": path.name})
    return metas
