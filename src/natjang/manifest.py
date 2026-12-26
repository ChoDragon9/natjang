"""Engine manifest: one manifest.json built from the per-sheet *.meta.json files."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from . import anchor
from .report import finding

GENERATOR = "natjang"
SCHEMA = 1
UNITS = "pixels from the cell's top-left"
SHEET_KEYS = ("file", "size", "grid", "cell", "frames", "directions", "fps", "alpha", "anchor_units", "padding")
FRAME_KEYS = ("name", "row", "col", "direction", "x", "y", "w", "h", "ax", "by", "bounce")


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
    for sheet in sheets:
        name = sheet.get("file")
        missing = [key for key in SHEET_KEYS if key not in sheet]
        if missing:
            bad(f"필수 값이 없습니다: {', '.join(missing)}", name)
            continue
        path = folder / name
        if Path(name).name != name or not path.is_file():
            bad("시트 파일이 없습니다.", name)
            continue
        with Image.open(path) as image:
            if list(image.size) != sheet["size"]:
                bad(f"size가 실제 이미지 {list(image.size)}와 다릅니다.", name)
        if not sheet["fps"] or sheet["fps"] <= 0:
            bad("fps가 0 이하입니다.", name)
        frames = sheet["frames"]
        lacking = sorted({key for frame in frames for key in FRAME_KEYS if key not in frame})
        if lacking:
            bad(f"프레임 필수 값이 없습니다: {', '.join(lacking)}", name)
            continue
        if frames and all(0 <= f["ax"] <= 1 and 0 <= f["by"] <= 1 for f in frames):
            bad("ax/by가 0~1 비율로 보입니다. 화소 단위여야 합니다.", name)
        for frame in frames:
            inside = (frame["x"] >= 0 and frame["y"] >= 0 and frame["x"] + frame["w"] <= sheet["size"][0]
                      and frame["y"] + frame["h"] <= sheet["size"][1])
            if not inside or not (0 <= frame["ax"] <= frame["w"] and 0 <= frame["by"] <= frame["h"]):
                bad(f"{frame['name']}: 좌표가 범위를 벗어납니다.", name)
    return findings


def build(metas: list[dict]) -> dict:
    return {"generator": GENERATOR, "schema": SCHEMA, "sheets": sorted(metas, key=lambda m: str(m.get("file")))}


def load_metas(folder: Path) -> list[dict]:
    metas = []
    for path in sorted(folder.glob("*.meta.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {"file": path.name}
        metas.append(data if isinstance(data, dict) else {"file": path.name})
    return metas
