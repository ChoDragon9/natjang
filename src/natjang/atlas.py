"""natjang pack: put finished sprites into WebP/PNG atlases, or check an atlas that already exists.

Rectangles never touch: ``gutter`` transparent pixels separate them from each other and from the page edge.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import unicodedata
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

import numpy as np
from PIL import Image

from . import chroma, inputs, limits, manifest, report
from .manifest import is_int, is_number
from .limits import Limit
from .report import NatjangError, finding

FRAMES_SUFFIX = ".frames.json"
OUT_SUFFIXES = (".webp", ".png")
STRIP_NAME = re.compile(r"^(?P<group>.+)_anim_(?P<count>\d+)f(?:_keyed)?$")  # _keyed: our own keyed PNG
WIDTH_TRIES = 32  # page widths compared when packing: a search effort, not a threshold
SPRITE_INTS = ("atlas", "x", "y", "w", "h", "ow", "oh", "ox", "oy")


@dataclass
class Sprite:
    name: str
    pixels: np.ndarray            # straight RGBA, already cropped
    ow: int
    oh: int
    ox: int
    oy: int
    ax: float                     # anchor, relative to the crop
    by: float
    group: str | None = None
    index: int = 0
    regions: list[dict] = field(default_factory=list)


@dataclass
class Batch:
    sprites: list[Sprite] = field(default_factory=list)
    fps: dict[str, float] = field(default_factory=dict)      # group -> fps, only where a frames.json gave one
    protected: set[Path] = field(default_factory=set)
    findings: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------- command line

def _ranged(kind, low, high):
    def parse(text):
        try:
            value = kind(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"숫자가 아닙니다: {text}") from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"{low}~{high} 범위여야 합니다: {text}")
        return value
    return parse


def _grid(text: str) -> tuple[int, int]:
    try:
        cols, rows = (int(v) for v in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("격자는 4x4 처럼 열x행으로 적습니다") from None
    if not (1 <= cols <= 64 and 1 <= rows <= 64):
        raise argparse.ArgumentTypeError("격자는 1~64입니다")
    return cols, rows


def _box(text: str) -> tuple[int, int, int, int]:
    try:
        x, y, w, h = (int(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("좌표는 x,y,너비,높이 네 정수입니다") from None
    if x < 0 or y < 0 or w < 1 or h < 1:
        raise argparse.ArgumentTypeError("x, y는 0 이상, 너비와 높이는 1 이상입니다")
    return x, y, w, h


def add_parsers(commands, parser_class) -> None:
    """Register ``pack`` and ``preview`` on an argparse subparsers object."""
    build = commands.add_parser("pack", allow_abbrev=False, help="낱장 스프라이트를 아틀라스로 묶음",
                                description="낱장 PNG나 process --frames-png 결과를 아틀라스와 manifest로 묶습니다.")
    build.add_argument("inputs", nargs="*", help="PNG·무손실 WebP, *.frames.json, 또는 그 폴더 (손실 WebP·JPEG는 lossy_input 오류)")
    build.add_argument("--out", help="아틀라스 파일 (.webp 또는 .png)")
    build.add_argument("--manifest", help="manifest 파일 (기본: --out 이름에 .json)")
    build.add_argument("--gutter", type=_ranged(int, 0, 64),
                       help=f"스프라이트 사이와 가장자리의 투명 여백 px (기본 {int(limits.ATLAS_GUTTER.value)})")
    build.add_argument("--quality", type=_ranged(int, 0, 100), default=int(limits.ATLAS_QUALITY.value))
    build.add_argument("--alpha-quality", type=_ranged(int, 0, 100), default=100, help="100이면 알파 무손실")
    build.add_argument("--method", type=_ranged(int, 0, 6), default=6, help="WebP 압축 노력 0~6")
    build.add_argument("--max-size", type=_ranged(int, 64, int(limits.WEBP_MAX_SIDE.value)),
                       default=int(limits.TEXTURE_WARN_SIDE.value), help="페이지 한 변의 최대 px")
    build.add_argument("--group-page", action="store_true",
                       help="한 동작의 프레임을 모두 같은 페이지에 둠 (한 페이지보다 큰 동작만 나누고 경고)")
    build.add_argument("--keep-bounds", action="store_true",
                       help="alpha>0로 자르지 않고 원본 캔버스 크기 그대로 묶음 (투명 여백 유지, ox/oy=0, ow/oh=원본)")
    build.add_argument("--lossless", action="store_true", help="무손실 WebP (투명 화소 RGB=0 보장)")
    build.add_argument("--max-bytes", type=_ranged(int, 1, 1 << 40), help="아틀라스 하나가 이보다 크면 경고 (기본값 없음)")
    build.add_argument("--rename-map", metavar="FILE", help='스프라이트 이름을 바꿀 JSON: {"지금 이름": "새 이름"}')
    build.add_argument("--check", metavar="MANIFEST", help="아무것도 쓰지 않고 이미 있는 아틀라스를 검사")
    build.add_argument("--force", action="store_true", help="이전 출력 덮어쓰기 (입력은 절대 안 덮음)")
    build.add_argument("--json", action="store_true")
    build.set_defaults(usage_error=build.error)

    beside = commands.add_parser("compare", allow_abbrev=False,
                                 help="1프레임 그림과 동작 프레임을 나란히 놓고 값을 냄 (판정 없음)")
    beside.add_argument("motion", nargs="+",
                        help="natjang 아틀라스(.json, 그 폴더나 페이지 그림), 동작 시트 한 장, 또는 프레임 파일들·폴더·zip")
    beside.add_argument("--out", required=True, help="나란히 놓은 그림 PNG")
    beside.add_argument("--still", metavar="FILE", help="기준 1프레임 그림 파일 (없으면 동작 쪽에서 고름)")
    beside.add_argument("--still-rect", type=_box, metavar="X,Y,W,H",
                        help="기준이 되는 좌표: --still 그림 안, 없으면 동작 그림(아틀라스 페이지) 안")
    beside.add_argument("--base", metavar="NAME", help="동작 쪽에서 기준으로 쓸 프레임이나 동작(첫 프레임) 이름")
    beside.add_argument("--rect", type=_box, action="append", metavar="X,Y,W,H", help="동작 프레임의 좌표 (여러 번)")
    beside.add_argument("--rects", metavar="FILE", help="좌표 목록 JSON (TexturePacker, Aseprite, natjang parts)")
    beside.add_argument("--grid", type=_grid, help="동작 시트의 열x행 (생략하면 감지)")
    beside.add_argument("--focus", action="append", metavar="NAME", help="이 이름과, 이 이름으로 시작하는 동작만 (hero 는 hero_walk 도, 여러 번)")
    beside.add_argument("--key", choices=("auto", "green", "magenta", "transparent"), default="auto")
    beside.add_argument("--same-scale", action="store_true",
                        help="두 그림의 화소 배율이 같음: 칸 크기가 달라도 크기 값을 냄")
    beside.add_argument("--bg", choices=("checker", "dark", "light"), default="checker")
    beside.add_argument("--force", action="store_true")
    beside.add_argument("--json", action="store_true")
    beside.set_defaults(usage_error=beside.error)

    show = commands.add_parser("preview", allow_abbrev=False, help="아틀라스를 눈으로 볼 그림을 만듦")
    show.add_argument("image", help="manifest에 적힌 아틀라스 파일 중 하나")
    show.add_argument("--manifest", required=True)
    show.add_argument("--out", required=True, help="미리보기 PNG")
    show.add_argument("--bg", choices=("checker", "dark", "light"), default="checker")
    show.add_argument("--zoom-edges", action="store_true", help="지운 자리·키색 그림·가장자리를 4배로 확대")
    show.add_argument("--focus", action="append", metavar="NAME",
                      help="이 스프라이트나 동작만 확대 (여러 번 쓸 수 있음, --zoom-edges 와 함께)")
    show.add_argument("--all-zooms", action="store_true", help="24곳에서 끊지 않고 모두 확대 (--zoom-edges 와 함께)")
    show.add_argument("--force", action="store_true")
    show.add_argument("--json", action="store_true")
    show.set_defaults(usage_error=show.error)


def run(args) -> dict:
    if args.command == "compare":
        from . import compare
        return compare.run(args)
    if args.command == "preview":
        from . import atlas_preview
        return atlas_preview.run(args)
    if args.command == "optimize":
        from . import optimize
        return optimize.run(args)
    if args.check:
        if args.inputs or args.out or args.manifest or args.rename_map or args.group_page or args.keep_bounds:
            args.usage_error("--check 는 입력, --out, --manifest, --rename-map, --group-page, --keep-bounds 와 같이 쓰지 않습니다")
        return check(Path(args.check), gutter=args.gutter, max_bytes=args.max_bytes)
    if not args.inputs or not args.out:
        args.usage_error("입력과 --out 이 필요합니다 (검사만 하려면 --check)")
    return build(args)


def payload_of(command: str, items: list[dict], findings: list[dict], outputs: list[Path], **extra) -> dict:
    return {"status": report.status_of(findings), "command": command, "items": items, "warnings": findings,
            "outputs": [str(p) for p in outputs], **extra}


# ---------------------------------------------------------------- reading

def anchor_inside(s: dict) -> bool:
    """The anchor lies in the original, uncropped picture (half a pixel of rounding allowed)."""
    return -0.5 <= s["ox"] + s["ax"] <= s["ow"] + 0.5 and -0.5 <= s["oy"] + s["by"] <= s["oh"] + 0.5


def _plain(value: float) -> float | int:
    value = round(float(value), 4)
    return int(value) if value == int(value) else value


def read_json(path: Path) -> dict:
    def unique(pairs):
        found = dict(pairs)
        if len(found) != len(pairs):
            names = [k for k, _ in pairs]
            raise ValueError(f"같은 이름이 두 번 나옵니다: {next(n for n in names if names.count(n) > 1)}")
        return found
    if not path.is_file():
        raise NatjangError("input_missing", f"파일이 없습니다: {path}", "경로를 확인하세요.")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    except (ValueError, RecursionError) as error:
        raise NatjangError("bad_json", f"{path.name}: JSON으로 읽을 수 없습니다 ({error}).", "파일을 다시 만드세요.") from error
    if not isinstance(data, dict):
        raise NatjangError("bad_json", f"{path.name}: JSON 객체가 아닙니다.", "파일을 다시 만드세요.")
    return data


def inside(folder: Path, text) -> Path:
    """A path written in a JSON file, only if it stays inside that file's folder (links included)."""
    good = isinstance(text, str) and text and "\\" not in text and "\0" not in text
    if good:
        posix, windows = PurePosixPath(text), PureWindowsPath(text)
        good = not (posix.is_absolute() or windows.drive or ".." in posix.parts)
    if good:
        path = folder / text
        good = path.resolve().is_relative_to(folder.resolve())
    if not good:
        raise NatjangError("unsafe_path", f"JSON이 있는 폴더 밖을 가리키는 경로입니다: {text!r}", "JSON을 다시 만드세요.")
    return path


def is_lossy(data: bytes) -> bool:
    """True for JPEG and for WebP holding a VP8 (not VP8L) picture."""
    if data[:2] == b"\xff\xd8":
        return True
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return False
    at = 12
    while at + 8 <= len(data):
        if data[at:at + 4] == b"VP8 ":
            return True
        size = int.from_bytes(data[at + 4:at + 8], "little")
        at += 8 + size + (size & 1)
    return False


def _pixels(source: inputs.Source, batch: Batch) -> np.ndarray:
    if is_lossy(source.data):
        raise NatjangError("lossy_input", f"{source.name}: 이미 손실 압축된 그림입니다. 다시 압축하면 화질이 두 번 떨어집니다.",
                           "PNG나 무손실 WebP를 넣으세요 (process --lossless 또는 --frames-png).")
    loaded = inputs.decode(source)
    converted = loaded.info["converted"]
    if any(c.startswith("animation") for c in converted):
        raise NatjangError("animated_input", f"{source.name}: 움직이는 그림입니다.",
                           "프레임을 가로로 이은 <이름>_anim_<장수>f.png 로 만드세요.")
    if converted:
        batch.findings.append(finding("input_converted", "읽으면서 바꾼 것: " + ", ".join(converted), level="note",
                                      file=source.name))
    pixels = loaded.rgba
    pixels[pixels[..., 3] == 0] = 0
    batch.protected.add(source.origin)
    return pixels


def _trimmed(name: str, image: np.ndarray, keep_bounds: bool = False, **more) -> Sprite:
    """Crop to alpha > 0 (with keep_bounds the whole canvas, margins included); the anchor is the bottom
    centre of the uncropped picture."""
    oh, ow = image.shape[:2]
    if keep_bounds:  # the canvas is the sprite: nothing to put back, so ow/oh as is and ox/oy 0
        return Sprite(name, image, ow, oh, 0, 0, ow / 2, oh, **more)
    ys, xs = np.nonzero(image[..., 3])
    if len(ys):
        left, top, right, bottom = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    else:  # keep one clear pixel, so an animation does not lose a beat
        left, top, right, bottom = 0, 0, 1, 1
    return Sprite(name, image[top:bottom, left:right], ow, oh, left, top, ow / 2 - left, oh - top, **more)


def _add_loose(source: inputs.Source, batch: Batch, keep_bounds: bool = False) -> None:
    pixels, stem = _pixels(source, batch), Path(source.name).stem
    strip = STRIP_NAME.match(stem)
    if not strip:
        batch.sprites.append(_trimmed(stem, pixels, keep_bounds))
        return
    group, count, width = strip["group"], int(strip["count"]), pixels.shape[1]
    if count < 1 or width % count:
        raise NatjangError("strip_not_divisible", f"{source.name}: 폭 {width}px가 {count}장으로 나누어떨어지지 않습니다.",
                           "파일 이름의 장수나 그림 폭을 고치세요.")
    step = width // count
    _claim_group(group, batch)
    batch.sprites += [_trimmed(f"{group}/{i}", pixels[:, i * step:(i + 1) * step], keep_bounds, group=group, index=i)
                      for i in range(count)]


def _claim_group(group: str, batch: Batch) -> None:
    if any(s.group == group for s in batch.sprites):
        raise NatjangError("duplicate_name", f"동작 이름이 겹칩니다: {group}", "파일이나 시트 이름을 바꾸세요.")


def _regions(entries, w: int, h: int, where: str) -> list[dict]:
    kept = []
    for entry in entries:
        box = entry.get("box") if isinstance(entry, dict) else None
        if not (isinstance(box, list) and len(box) == 4 and all(map(is_int, box)) and isinstance(entry.get("kind"), str)):
            raise NatjangError("bad_frames_json", f"{where}: regions 항목이 잘못됐습니다.", "process 를 다시 실행하세요.")
        x0, y0 = max(0, box[0]), max(0, box[1])
        x1, y1 = min(w, box[0] + box[2]), min(h, box[1] + box[3])
        if x1 > x0 and y1 > y0:  # a removal wholly outside the crop has nothing left to look at
            kept.append({"kind": entry["kind"], "box": [x0, y0, x1 - x0, y1 - y0]})
    return kept


def _add_frames(path: Path, batch: Batch, keep_bounds: bool = False) -> None:
    data = read_json(path)
    if data.get("generator") != manifest.GENERATOR or data.get("kind") != "frames" or data.get("schema") != 1:
        raise NatjangError("bad_frames_json", f"{path.name}: natjang이 만든 frames.json(schema 1)이 아닙니다.",
                           "process --frames-png 로 다시 만드세요.")
    frames, fps = data.get("frames"), data.get("fps")
    if not isinstance(frames, list) or not (fps is None or (is_number(fps) and fps > 0)):
        raise NatjangError("bad_frames_json", f"{path.name}: frames나 fps가 잘못됐습니다.", "process 를 다시 실행하세요.")
    batch.protected.add(path.resolve())
    missing = data.get("missing") or []
    if not (isinstance(missing, list) and all(isinstance(m, str) for m in missing)):
        raise NatjangError("bad_frames_json", f"{path.name}: missing이 잘못됐습니다.", "process 를 다시 실행하세요.")
    if missing:
        batch.findings.append(finding(
            "frames_missing", f"process에서 비어 나온 프레임이 있어 동작의 장수가 줄었습니다: {', '.join(missing[:10])}",
            value=len(missing), next_action="process의 empty_cell, faint_frame_dropped 경고를 확인하세요."))
    added: list[Sprite] = []
    for number, frame in enumerate(frames):
        where = f"{path.name} frames[{number}]"
        ok = isinstance(frame, dict) and isinstance(frame.get("name"), str) and frame["name"] \
            and all(is_int(frame.get(k)) for k in ("ow", "oh", "ox", "oy", "w", "h")) \
            and is_number(frame.get("ax")) and is_number(frame.get("by")) \
            and isinstance(frame.get("group"), (str, type(None))) and is_int(frame.get("index", 0)) \
            and isinstance(frame.get("regions") or [], list) and anchor_inside(frame)
        if not ok:
            raise NatjangError("bad_frames_json", f"{where}: 필요한 값이 없거나 형식이 다릅니다.", "process 를 다시 실행하세요.")
        file = inside(path.parent, frame.get("file"))
        if not file.is_file():
            raise NatjangError("input_missing", f"{where}: 프레임 파일이 없습니다: {frame['file']}",
                               "process 를 다시 실행하세요.")
        pixels = _pixels(inputs.Source(frame["file"], file.read_bytes(), file.resolve()), batch)
        w, h = frame["w"], frame["h"]
        if pixels.shape[:2] != (h, w):
            raise NatjangError("frame_size_mismatch", f"{where}: 기록은 {w}x{h}, 파일은 "
                               f"{pixels.shape[1]}x{pixels.shape[0]}입니다.", "process 를 다시 실행하세요.")
        ox, oy, ow, oh, ax, by = frame["ox"], frame["oy"], frame["ow"], frame["oh"], frame["ax"], frame["by"]
        regions = _regions(frame.get("regions") or [], w, h, where)
        if keep_bounds:  # put the cropped frame back into its cell: that full ow x oh canvas is the sprite
            if ox < 0 or oy < 0 or ox + w > ow or oy + h > oh:
                raise NatjangError("bad_frames_json", f"{where}: 자른 그림 {w}x{h}이(가) 원래 칸 {ow}x{oh}의 "
                                   f"({ox},{oy}) 밖으로 나갑니다.", "process 를 다시 실행하세요.")
            canvas = np.zeros((oh, ow, 4), np.uint8)
            canvas[oy:oy + h, ox:ox + w] = pixels
            pixels, ax, by = canvas, ax + ox, by + oy
            regions = [{**r, "box": [r["box"][0] + ox, r["box"][1] + oy, r["box"][2], r["box"][3]]} for r in regions]
            ox = oy = 0
        added.append(Sprite(frame["name"], pixels, ow, oh, ox, oy, ax, by, frame.get("group") or None,
                            frame.get("index", 0), regions))
    for group in dict.fromkeys(s.group for s in added if s.group):
        _claim_group(group, batch)
        order = [s.index for s in added if s.group == group]
        if len(set(order)) != len(order):
            raise NatjangError("bad_frames_json", f"{path.name}: {group}에 같은 index가 두 번 있습니다.",
                               "process 를 다시 실행하세요.")
        if fps is not None:
            batch.fps[group] = fps
    batch.sprites += added


def _say_ignored(folder: Path, batch: Batch) -> None:
    """Name the pictures in a frames folder that no frames.json or process run accounts for."""
    stray = [p.name for p in sorted(folder.iterdir())
             if p.is_file() and p.suffix.lower() in inputs.SUFFIXES and p.resolve() not in batch.protected
             and not p.name.endswith(("_strip.png", "_keyed.png"))
             and not (folder / f"{p.stem}.meta.json").is_file()]
    if stray:
        batch.findings.append(finding(
            "ignored_images", f"frames.json에 없는 그림은 묶지 않았습니다: {', '.join(stray[:10])}"
            + (f" 외 {len(stray) - 10}개" if len(stray) > 10 else ""), level="note", value=len(stray),
            next_action="묶으려면 그 파일을 입력에 따로 적으세요."))


def gather(paths, keep_bounds: bool = False) -> Batch:
    batch = Batch()
    for path in map(Path, paths):
        if path.is_dir():
            listed = sorted(p for p in path.glob("*" + FRAMES_SUFFIX) if p.is_file())
        else:
            listed = [path] if path.name.endswith(".json") else []
        if listed:
            for item in listed:
                _add_frames(item, batch, keep_bounds)
            if path.is_dir():
                _say_ignored(path, batch)
            continue
        if path.is_file() and path.suffix.lower() not in inputs.SUFFIXES:
            raise NatjangError("bad_input", f"묶을 수 없는 입력입니다: {path.name}", "PNG, 무손실 WebP, *.frames.json, 폴더를 넣으세요.")
        for source in inputs.collect(path, max_files=1 << 31, max_bytes=1 << 50):
            _add_loose(source, batch, keep_bounds)
    if not batch.sprites:
        raise NatjangError("input_empty", "묶을 스프라이트가 없습니다.", "입력을 확인하세요.")
    seen: set[str] = set()
    for sprite in batch.sprites:
        if sprite.name in seen:
            raise NatjangError("duplicate_name", f"스프라이트 이름이 겹칩니다: {sprite.name}", "파일 이름을 바꾸세요.")
        seen.add(sprite.name)
        if not sprite.pixels[..., 3].any():
            batch.findings.append(_empty_sprite(sprite.name))
    return batch


def _rename(batch: Batch, path: Path) -> None:
    """Give sprites the names in the file. Animations list the new names; their own names stay."""
    wanted = read_json(path)
    batch.protected.add(path.resolve())
    if not wanted or not all(isinstance(new, str) and new.strip()
                             and not any(unicodedata.category(ch) in ("Cc", "Cs") for ch in new)
                             for new in wanted.values()):
        raise NatjangError("bad_rename_map", f"{path.name}: 비어 있거나, 새 이름이 빈 문자열이거나 글자가 아니거나 제어 문자가 있습니다.",
                           '{"지금 이름": "새 이름"} 형식으로 적으세요.')
    unknown = sorted(set(wanted) - {s.name for s in batch.sprites})
    if unknown:
        raise NatjangError("bad_rename_map", f"{path.name}: 없는 스프라이트입니다: {', '.join(unknown[:10])}",
                           "지금 이름은 frames.json의 name이나 PNG 파일 이름(확장자 제외)입니다.")
    animations = {s.group for s in batch.sprites if s.group}
    clash = sorted({new for old, new in wanted.items() if new != old and new in animations})
    if clash:
        raise NatjangError("duplicate_name", f"새 이름이 동작 이름과 같습니다: {', '.join(clash[:10])}",
                           "--rename-map 의 새 이름을 동작 이름과 다르게 적으세요.")
    for sprite in batch.sprites:
        sprite.name = wanted.get(sprite.name, sprite.name)
    names = [s.name for s in batch.sprites]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise NatjangError("duplicate_name", f"바꾼 뒤 스프라이트 이름이 겹칩니다: {', '.join(twice[:10])}",
                           "--rename-map 의 새 이름을 서로 다르게 적으세요.")
    batch.findings = [f for f in batch.findings if f["code"] != "empty_sprite"]  # said under the new names
    batch.findings += [_empty_sprite(s.name) for s in batch.sprites if not s.pixels[..., 3].any()]


def _empty_sprite(name: str) -> dict:
    return finding("empty_sprite", f"보이는 화소가 하나도 없습니다: {name}",
                   next_action="원본에서 사라진 그림인지 확인하세요. 일부러 비운 프레임이면 그대로 쓰면 됩니다.")


# ---------------------------------------------------------------- packing

def _new_page(width: int, gutter: int) -> dict:
    return {"width": width, "size": (0, gutter), "shelves": [], "at": {}}


def _place(page: dict, w: int, h: int, height: int, gutter: int) -> tuple[int, int] | None:
    """Room for one box on this page, or None. ``page["width"]`` is the most it may grow to."""
    most = limits.MAX_PIXELS.value  # so that natjang can read its own page back
    used_w, used_h = page["size"]
    for shelf in page["shelves"]:
        x = shelf["x"]
        right = max(used_w, x + w + gutter)
        if h <= shelf["h"] and x + w + gutter <= page["width"] and right * used_h <= most:
            shelf["x"] = x + w + gutter
            page["size"] = (right, used_h)
            return x, shelf["y"]
    y = used_h
    right, bottom = max(used_w, w + 2 * gutter), y + h + gutter
    if bottom <= height and (right * bottom <= most or not page["at"]):
        page["shelves"].append({"y": y, "h": h, "x": w + 2 * gutter})
        page["size"] = (right, bottom)
        return gutter, y
    return None


def _place_all(page: dict, boxes, height: int, gutter: int) -> dict | None:
    """A copy of the page with every box on it, or None if one does not fit."""
    page = {**page, "shelves": [dict(s) for s in page["shelves"]], "at": dict(page["at"])}
    for name, w, h in boxes:
        spot = _place(page, w, h, height, gutter)
        if spot is None:
            return None
        page["at"][name] = spot
    return page


def shelf_pack(boxes, width: int, height: int, gutter: int) -> list[dict]:
    """First-fit shelves. ``boxes`` are (name, w, h), tallest first. Pages: {"size", "at": {name: (x, y)}}."""
    pages: list[dict] = []
    for name, w, h in boxes:
        for page in pages:
            spot = _place(page, w, h, height, gutter)
            if spot:
                break
        else:
            page = _new_page(width, gutter)
            pages.append(page)
            spot = _place(page, w, h, height, gutter)
        page["at"][name] = spot
    return pages


def _pack_units(units, width: int, height: int, gutter: int) -> list[dict]:
    """First-fit like ``shelf_pack``, but a unit (boxes, width it fits at) goes on one page whole."""
    pages: list[dict] = []
    for boxes, own_width in units:
        for i, page in enumerate(pages):
            grown = _place_all(page, boxes, height, gutter)
            if grown:
                pages[i] = grown
                break
        else:
            pages.append(_place_all(_new_page(width, gutter), boxes, height, gutter)
                         or _place_all(_new_page(own_width, gutter), boxes, height, gutter))
    return pages


def _units(boxes, group_of: dict[str, str], max_size: int, gutter: int) -> list[tuple[list, int]]:
    """One unit per group and per loose box, tallest first. A group too big for a page gives one unit per page."""
    groups: dict[tuple, list] = {}
    for box in boxes:
        group = group_of.get(box[0])
        groups.setdefault(("loose", box[0]) if group is None else ("group", group), []).append(box)
    units = []
    for members in groups.values():
        for page in arrange(members, max_size, gutter):
            units.append(([b for b in members if b[0] in page["at"]], page["width"]))
    return sorted(units, key=lambda u: (-u[0][0][2], u[0][0][0]))


def arrange(boxes, max_size: int, gutter: int, group_of: dict[str, str] | None = None) -> list[dict]:
    """Try several page widths; keep the fewest pages, then small sides, then the least area.
    ``group_of`` (box name -> group) keeps each group on one page where it fits."""
    boxes = sorted(boxes, key=lambda b: (-b[2], b[0]))
    narrowest = max(w for _, w, _ in boxes) + 2 * gutter
    widths = sorted({round(v) for v in np.linspace(narrowest, max_size, WIDTH_TRIES)})

    def cost(pages):
        sizes = [p["size"] for p in pages]
        longest = max(max(s) for s in sizes)
        return (len(pages), longest > limits.TEXTURE_SAFE_SIDE.value, sum(w * h for w, h in sizes), longest)

    if group_of:
        units = _units(boxes, group_of, max_size, gutter)
        return min((_pack_units(units, width, max_size, gutter) for width in widths), key=cost)
    return min((shelf_pack(boxes, width, max_size, gutter) for width in widths), key=cost)


def _split_groups(pages: list[dict], group_of: dict[str, str], max_size: int) -> list[dict]:
    on: dict[str, set[int]] = {}
    for i, page in enumerate(pages):
        for name in page["at"]:
            if name in group_of:
                on.setdefault(group_of[name], set()).add(i)
    return [finding("group_split", f"{group}: 한 변 {max_size}px 페이지 하나에 다 들어가지 않아 {len(on[group])}장에 나눠 담았습니다.",
                    value=len(on[group]), limit=Limit(1, "requirement", "--group-page"),
                    next_action="--max-size 를 올리거나 프레임을 줄이세요. 그대로 쓰려면 이 동작은 페이지를 모두 불러온 뒤 재생하세요.")
            for group in sorted(on) if len(on[group]) > 1]


def rect_problems(rects: list[tuple[int, int, int, int]], size, gutter: int) -> tuple[list[tuple], list[tuple]]:
    """(overlapping pairs, spacing violations). A pair closer than ``gutter`` on both axes violates it;
    (i, None) is a rectangle too close to the page edge."""
    overlaps, close = [], []
    if not rects:
        return overlaps, close
    r = np.array(rects, np.int64)
    left, top, right, bottom = r[:, 0], r[:, 1], r[:, 0] + r[:, 2], r[:, 1] + r[:, 3]
    for i in range(len(r)):
        gap_x = np.maximum(left[i + 1:] - right[i], left[i] - right[i + 1:])
        gap_y = np.maximum(top[i + 1:] - bottom[i], top[i] - bottom[i + 1:])
        gap = np.maximum(gap_x, gap_y)
        overlaps += [(i, i + 1 + int(j)) for j in np.nonzero(gap < 0)[0]]
        close += [(i, i + 1 + int(j)) for j in np.nonzero(gap < gutter)[0]]
        if min(left[i], top[i], size[0] - right[i], size[1] - bottom[i]) < gutter:
            close.append((i, None))
    return overlaps, close


def encode(page: np.ndarray, suffix: str, *, quality: int, alpha_quality: int, method: int, lossless: bool) -> bytes:
    buffer = io.BytesIO()
    image = Image.fromarray(page)
    if suffix == ".png":
        image.save(buffer, "PNG", optimize=True)
    elif lossless:
        image.save(buffer, "WEBP", lossless=True, exact=True, quality=quality, method=method)
    else:
        image.save(buffer, "WEBP", quality=quality, alpha_quality=alpha_quality, method=method)
    return buffer.getvalue()


# ---------------------------------------------------------------- measuring (shared by pack and --check)

def page_report(name: str, data: bytes, decoded: np.ndarray, sprites: dict[str, dict], gutter: int,
                max_bytes: int | None, packed: np.ndarray | None, alpha_exact: bool) -> tuple[dict, list[dict]]:
    """Numbers and findings for one page. ``sprites`` are its manifest entries."""
    height, width = decoded.shape[:2]
    names = list(sprites)
    rects = [tuple(s[k] for k in "xywh") for s in sprites.values()]
    overlaps, close = rect_problems(rects, (width, height), gutter)
    clear = decoded[..., 3] == 0
    outside = decoded[..., 3] >= limits.EMPTY_ALPHA.value
    for x, y, w, h in rects:
        outside[y:y + h, x:x + w] = False
    soft = decoded[..., 3] < limits.SOLID_ALPHA.value  # faint resize rims lean any way: not measured
    fringe = {kind: round(chroma.fringe_share(decoded, kind, ignore=soft), 4) for kind in chroma.KEYS}
    item = {
        "file": name, "size": [width, height], "bytes": len(data), "sprites": len(sprites),
        "gutter": gutter, "gutter_violations": len(close),
        "alpha0_rgb_nonzero": int(decoded[..., :3][clear].any(axis=1).sum()),
        "alpha_changed": None if packed is None else int((decoded[..., 3] != packed[..., 3]).sum()),
        "pixels_outside_sprites": int(outside.sum()),
        "key_fringe_share": fringe,
        "decoded_ram_bytes": width * height * 4,
    }
    found = []

    def pair(i, j):
        return f"{names[i]} / {'페이지 가장자리' if j is None else names[j]}"

    if overlaps:
        found.append(finding("sprite_overlap", f"겹치는 스프라이트가 {len(overlaps)}쌍 있습니다. 첫 쌍: {pair(*overlaps[0])}",
                             level="fail", value=len(overlaps), next_action="pack 으로 다시 묶으세요."))
    if close:
        found.append(finding("gutter_violation", f"여백이 {gutter}px보다 좁은 곳이 {len(close)}군데 있습니다. "
                             f"첫 곳: {pair(*close[0])}", level="fail", value=len(close),
                             limit=Limit(gutter, "requirement", "--gutter 또는 manifest의 gutter"),
                             next_action="pack 으로 다시 묶으세요."))
    if item["pixels_outside_sprites"]:
        found.append(finding("pixels_outside_sprites", "어느 스프라이트에도 들지 않는 보이는 화소가 있습니다. 좌표가 그림을 잘랐을 수 있습니다.",
                             level="fail", value=item["pixels_outside_sprites"],
                             next_action="manifest와 아틀라스가 같은 실행의 결과인지 확인하세요."))
    if item["alpha_changed"] and alpha_exact:
        found.append(finding("alpha_changed", "압축 뒤 알파가 달라졌습니다. 알파는 그대로여야 합니다.", level="fail",
                             value=item["alpha_changed"], next_action="--lossless 로 다시 시도하세요."))
    side = max(width, height)
    if side > limits.TEXTURE_SAFE_SIDE.value:
        found.append(finding("texture_over_2048", f"한 변 {side}px는 OpenGL ES 3.0 기기가 모두 보장하는 크기를 넘습니다. "
                             "일부 기기에서는 못 읽을 수 있습니다.", value=side, limit=limits.TEXTURE_SAFE_SIDE,
                             next_action="--max-size 2048 로 묶으면 여러 장으로 나뉩니다."))
    if max_bytes is not None and len(data) > max_bytes:
        found.append(finding("file_too_big", f"{len(data):,}바이트로 정한 한도 {max_bytes:,}바이트를 넘습니다.",
                             value=len(data), limit=Limit(max_bytes, "requirement", "--max-bytes (사용자 지정)"),
                             next_action="--quality 를 낮추거나 --max-size 를 줄여 나누세요."))
    for kind, share in fringe.items():
        if share > limits.FRINGE_SHARE.value:
            found.append(finding("edge_key_colour", f"가장자리 화소의 {share:.1%}가 {kind} 쪽으로 치우쳐 있습니다. 원래 그 색 그림일 수도 있습니다.",
                                 level="note", value=share, limit=limits.FRINGE_SHARE,
                                 next_action="preview --zoom-edges 로 확인하세요."))
    return item, [{**f, "file": name} for f in found]


# ---------------------------------------------------------------- writing

def write_files(targets: dict[Path, bytes], protected: set[Path], force: bool) -> None:
    """Check every target first, then write beside and rename (never through a link to an input)."""
    if len({t.resolve() for t in targets}) != len(targets):
        raise NatjangError("same_output", "출력 파일 두 개의 이름이 같습니다.", "출력 이름을 바꾸세요.")
    for target in targets:
        if target.resolve() in protected:
            raise NatjangError("would_overwrite_input", f"입력을 덮어쓰게 됩니다: {target}", "다른 출력 이름을 쓰세요.")
        if target.is_dir():
            raise NatjangError("output_is_folder", f"출력 이름이 폴더입니다: {target}", "파일 이름을 지정하세요.")
        if target.exists() and not force:
            raise NatjangError("output_exists", f"이미 있습니다: {target}", "--force 를 쓰거나 다른 이름을 지정하세요.")
    waiting: list[tuple[str, Path]] = []
    try:
        for target, data in targets.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".natjang-")
            waiting.append((temporary, target))
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            os.chmod(temporary, 0o644)
        while waiting:
            os.replace(*waiting[0])
            waiting.pop(0)
    finally:
        for temporary, _ in waiting:
            Path(temporary).unlink(missing_ok=True)


def _is_atlas(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("generator") == manifest.GENERATOR and data.get("kind") == "atlas"
    except (OSError, ValueError, AttributeError, RecursionError):
        return False


def _previous_pages(out: Path, manifest_path: Path) -> list[Path]:
    """Pages an earlier natjang run wrote under this name, so --force leaves no stale one behind."""
    try:
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old["generator"] != manifest.GENERATOR or old["kind"] != "atlas":
            return []
        names = [str(a["file"]) for a in old["atlases"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    ours = re.compile(re.escape(out.stem) + r"(_\d{2,})?" + re.escape(out.suffix))
    return [out.with_name(n) for n in dict.fromkeys(names) if ours.fullmatch(n) and out.with_name(n).is_file()]


# ---------------------------------------------------------------- commands

def build(args) -> dict:
    out = Path(args.out)
    manifest_path = Path(args.manifest) if args.manifest else out.with_suffix(".json")
    suffix = out.suffix.lower()
    if suffix not in OUT_SUFFIXES:
        args.usage_error("--out 은 .webp 나 .png 로 끝나야 합니다")
    if manifest_path.suffix.lower() != ".json":
        args.usage_error("--manifest 는 .json 으로 끝나야 합니다")
    if manifest_path.name.lower().endswith((".meta.json", FRAMES_SUFFIX)):
        args.usage_error("--manifest 는 process 가 쓰는 이름(.meta.json, .frames.json)일 수 없습니다")
    if manifest_path.is_file() and not _is_atlas(manifest_path):  # --force replaces only our own atlas
        raise NatjangError("output_exists", f"pack이 만든 manifest가 아닌 파일은 덮어쓰지 않습니다: {manifest_path}",
                           "--manifest 나 --out 에 다른 이름을 쓰세요.")
    if manifest_path.parent.resolve() != out.parent.resolve():
        args.usage_error("--manifest 는 --out 과 같은 폴더여야 합니다")
    gutter = int(limits.ATLAS_GUTTER.value) if args.gutter is None else args.gutter
    batch = gather(args.inputs, keep_bounds=args.keep_bounds)
    if args.rename_map:
        _rename(batch, Path(args.rename_map))
    findings = batch.findings

    room = args.max_size - 2 * gutter
    big = [s for s in batch.sprites if max(s.pixels.shape[:2]) > room]
    if big:  # an atlas missing a sprite is worse than none: write nothing
        findings += [finding("sprite_too_large", f"{s.name}: {s.pixels.shape[1]}x{s.pixels.shape[0]}px는 여백을 포함해 "
                             f"한 변 {args.max_size}px 페이지에 들어가지 않습니다.", level="fail",
                             value=max(s.pixels.shape[:2]), limit=Limit(room, "requirement", "--max-size - 2 x --gutter"),
                             next_action="--max-size 를 올리거나 그림을 줄이세요. 아무 파일도 쓰지 않았습니다.") for s in big]
        return payload_of("pack", [], findings, [])

    group_of = {s.name: s.group for s in batch.sprites if s.group} if args.group_page else {}
    pages = arrange([(s.name, s.pixels.shape[1], s.pixels.shape[0]) for s in batch.sprites], args.max_size, gutter,
                    group_of)
    findings += _split_groups(pages, group_of, args.max_size)
    files = [out] if len(pages) == 1 else [out.with_name(f"{out.stem}_{i:02d}{out.suffix}")
                                           for i in range(1, len(pages) + 1)]
    data = {"generator": manifest.GENERATOR, "kind": "atlas", "schema": 1, "alpha": "straight", "gutter": gutter,
            "atlases": [{"file": f.name, "size": list(p["size"])} for f, p in zip(files, pages)],
            "sprites": {}, "animations": _animations(batch)}
    canvases = [np.zeros((p["size"][1], p["size"][0], 4), np.uint8) for p in pages]
    page_of = {name: i for i, page in enumerate(pages) for name in page["at"]}
    for s in batch.sprites:
        i = page_of[s.name]
        (x, y), (h, w) = pages[i]["at"][s.name], s.pixels.shape[:2]
        canvases[i][y:y + h, x:x + w] = s.pixels
        entry = dict(zip(SPRITE_INTS, (i, x, y, w, h, s.ow, s.oh, s.ox, s.oy)), ax=_plain(s.ax), by=_plain(s.by))
        if s.regions:
            entry["regions"] = s.regions
        data["sprites"][s.name] = entry
    guessed = [g for g in data["animations"] if g not in batch.fps]
    if guessed:
        findings.append(finding("fps_default", f"fps를 몰라 {limits.DEFAULT_FPS.value}로 적은 동작: {', '.join(guessed)}",
                                level="note", next_action="재생 속도는 manifest의 fps를 고쳐 정하세요."))

    items, targets = [], {}
    lossless = args.lossless or suffix == ".png"
    for i, (file, canvas) in enumerate(zip(files, canvases)):
        blob = encode(canvas, suffix, quality=args.quality, alpha_quality=args.alpha_quality, method=args.method,
                      lossless=args.lossless)
        decoded = inputs.decode(inputs.Source(file.name, blob, file)).rgba
        mine = {n: s for n, s in data["sprites"].items() if s["atlas"] == i}
        item, found = page_report(file.name, blob, decoded, mine, gutter, args.max_bytes, canvas,
                                  lossless or args.alpha_quality == 100)
        items.append({**item, "lossless": lossless, "status": report.status_of(found), "output": str(file)})
        findings += found
        targets[file] = blob
        data["atlases"][i]["sha256"] = hashlib.sha256(blob).hexdigest()  # so --check sees a repainted page
    targets[manifest_path] = json.dumps(data, ensure_ascii=False, indent=2).encode()
    stale = _previous_pages(out, manifest_path) if args.force else []
    write_files(targets, batch.protected, args.force)
    for old in stale:
        if old not in targets and old.resolve() not in batch.protected:
            old.unlink()
    return payload_of("pack", items, findings, list(targets), manifest=str(manifest_path),
                      metrics=_totals(items, data))


def _animations(batch: Batch) -> dict:
    groups: dict[str, list[Sprite]] = {}
    for sprite in batch.sprites:
        if sprite.group:
            groups.setdefault(sprite.group, []).append(sprite)
    result = {}
    for group, frames in groups.items():
        frames.sort(key=lambda s: s.index)
        result[group] = {"frames": [s.name for s in frames],
                         "fps": _plain(batch.fps.get(group, limits.DEFAULT_FPS.value)),
                         "baseline": _plain(frames[0].oy + frames[0].by)}
    return result


def _totals(items: list[dict], data: dict) -> dict:
    return {"atlases": len(items), "sprites": len(data["sprites"]), "animations": len(data["animations"]),
            "bytes": sum(i["bytes"] for i in items), "gutter_violations": sum(i["gutter_violations"] for i in items),
            "alpha0_rgb_nonzero": sum(i["alpha0_rgb_nonzero"] for i in items)}


def read_manifest(path: Path) -> dict:
    data = read_json(path)
    if data.get("generator") != manifest.GENERATOR or data.get("kind") != "atlas" or data.get("schema") != 1:
        raise NatjangError("not_an_atlas_manifest", f"{path.name}: natjang pack 이 만든 manifest(schema 1)가 아닙니다.",
                           "pack 이 쓴 .json 을 지정하세요.")
    return data


def structure(data: dict) -> list[dict]:
    """Missing fields, wrong types, rectangles off the page, animations naming absent sprites."""
    found = []

    def bad(where, message, code="manifest_field"):
        found.append(finding(code, f"{where}: {message}", level="fail", next_action="pack 으로 다시 만드세요."))

    atlases, sprites, animations = data.get("atlases"), data.get("sprites"), data.get("animations")
    if not is_int(data.get("gutter")) or not 0 <= data["gutter"] < 2 ** 31:
        bad("gutter", "0 이상의 정수가 아닙니다")
    if not isinstance(atlases, list) or not atlases:
        bad("atlases", "목록이 없습니다")
        atlases = []
    if not isinstance(sprites, dict) or not sprites:
        bad("sprites", "비어 있거나 객체가 아닙니다")
        sprites = {}
    if not isinstance(animations, dict):
        bad("animations", "객체가 아닙니다")
        animations = {}
    sizes = []
    for i, atlas in enumerate(atlases):
        size = atlas.get("size") if isinstance(atlas, dict) else None
        good = isinstance(size, list) and len(size) == 2 and all(is_int(v) and v > 0 for v in size) \
            and isinstance(atlas.get("file"), str)
        sizes.append(size if good else None)
        if not good:
            bad(f"atlases[{i}]", "file이나 size가 잘못됐습니다")
    for name, s in sprites.items():
        if not isinstance(s, dict) or not all(is_int(s.get(k)) and abs(s[k]) < 2 ** 31 for k in SPRITE_INTS) \
                or not is_number(s.get("ax")) or not is_number(s.get("by")):
            bad(name, "좌표나 기준점이 없거나 형식이 다릅니다")
            continue
        try:
            _regions(s.get("regions", []), max(0, s["w"]), max(0, s["h"]), name)
            if any(r["box"][2] < 1 or r["box"][3] < 1 for r in s.get("regions", [])):
                bad(name, "regions의 너비나 높이가 1보다 작습니다")
        except (NatjangError, TypeError):
            bad(name, "regions가 잘못됐습니다")
        if not anchor_inside(s):
            bad(name, "기준점(ax, by)이 원래 그림 밖에 있습니다", "anchor_outside")
        if not 0 <= s["atlas"] < len(atlases):
            bad(name, f"없는 아틀라스 번호 {s['atlas']}입니다")
        elif sizes[s["atlas"]] and (min(s["x"], s["y"]) < 0 or min(s["w"], s["h"]) < 1
                                    or s["x"] + s["w"] > sizes[s["atlas"]][0]
                                    or s["y"] + s["h"] > sizes[s["atlas"]][1]):
            bad(name, "사각형이 아틀라스 밖으로 나갑니다", "rect_outside")
    for name, a in animations.items():
        if not isinstance(a, dict) or not isinstance(a.get("frames"), list) or not a["frames"] \
                or not is_number(a.get("fps")) or a["fps"] <= 0 or not is_number(a.get("baseline")):
            bad(name, "frames, fps, baseline 중 빠졌거나 잘못된 값이 있습니다")
            continue
        missing = [f for f in a["frames"] if not isinstance(f, str) or f not in sprites]
        if missing:
            bad(name, f"없는 스프라이트를 가리킵니다: {missing[0]}", "animation_missing_sprite")
            continue
        first = sprites[a["frames"][0]]
        if isinstance(first, dict) and is_int(first.get("oy")) and is_number(first.get("by")) and abs(first["oy"] + first["by"] - a["baseline"]) > 0.01:
            bad(name, "baseline이 첫 프레임의 기준점(oy + by)과 다릅니다")
    return found


def load_pages(data: dict, folder: Path) -> tuple[list[tuple[Path, bytes, np.ndarray]], list[dict]]:
    """Decode every page of a structurally sound manifest and compare its size with the manifest."""
    pages, found = [], []
    for atlas in data["atlases"]:
        path = inside(folder, atlas["file"])
        if not path.is_file():
            found.append(finding("atlas_missing", f"아틀라스 파일이 없습니다: {atlas['file']}", level="fail",
                                 file=atlas["file"], next_action="파일을 같이 옮겼는지 확인하세요."))
            continue
        blob = path.read_bytes()
        rgba = inputs.decode(inputs.Source(path.name, blob, path.resolve())).rgba
        if [rgba.shape[1], rgba.shape[0]] != atlas["size"]:
            found.append(finding("atlas_size_mismatch", f"manifest는 {atlas['size']}, 파일은 "
                                 f"{[rgba.shape[1], rgba.shape[0]]}입니다.", level="fail", file=atlas["file"],
                                 next_action="manifest와 아틀라스가 같은 실행의 결과인지 확인하세요."))
        pages.append((path, blob, rgba))
    return pages, found


def measure_pages(data: dict, pages: list, gutter: int, max_bytes: int | None = None) -> tuple[list[dict], list[dict]]:
    """What is wrong with the loaded pages of a structurally sound manifest (--check and preview)."""
    items, found = [], []
    for i, (_, blob, rgba) in enumerate(pages):
        mine = {n: s for n, s in data["sprites"].items() if s["atlas"] == i}
        item, more = page_report(data["atlases"][i]["file"], blob, rgba, mine, gutter, max_bytes, None, False)
        more += [{**_empty_sprite(n), "file": item["file"]} for n, s in mine.items()
                 if not rgba[s["y"]:s["y"] + s["h"], s["x"]:s["x"] + s["w"], 3].any()]
        written = data["atlases"][i].get("sha256")  # manifests written before 0.9.0 have none
        if written is not None and written != hashlib.sha256(blob).hexdigest():
            more.append(finding("atlas_changed", "pack 이 쓴 파일과 내용이 다릅니다. 다시 압축했거나 그림을 고쳤습니다.",
                                file=item["file"],
                                next_action="의도한 것이 아니면 pack 으로 다시 묶으세요. 고친 그림이 맞으면 preview 로 확인하세요."))
        items.append({**item, "status": report.status_of(more)})
        found += more
    return items, found


def check(path: Path, *, gutter: int | None = None, max_bytes: int | None = None) -> dict:
    data = read_manifest(path)
    found = structure(data)
    items: list[dict] = []
    if not found:
        pages, found = load_pages(data, path.parent)
    if not found:
        items, found = measure_pages(data, pages, data["gutter"] if gutter is None else gutter, max_bytes)
    if not items:
        items = [{"file": path.name, "status": report.status_of(found)}]
        return payload_of("pack", items, found, [], manifest=str(path))
    return payload_of("pack", items, found, [], manifest=str(path), metrics=_totals(items, data))
