"""natjang optimize: shrink what the screen shows — to the size it is displayed at, as WebP quality 85.

The input is an image folder (or pictures) or a natjang atlas manifest (``pack``). Nothing is changed
in place: every output goes to ``--out``. A picture is resampled by the scale the user gives, never
above 1.0, and written as WebP at quality 85 (PNG files too, with ``--convert-png``). For an atlas
manifest the pages, sprite rectangles, anchors, cells and sha256 are rewritten together so that
``pack --check`` still holds.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from . import atlas, inputs, manifest, report
from .limits import Limit
from .report import NatjangError, finding

QUALITY = 85
ALPHA_QUALITY = 90
METHOD = 6
DPR = 2.0
RESAMPLES = ("lanczos", "nearest")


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


def _scale(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"숫자가 아닙니다: {text}") from None
    if not 0.0 < value <= 1.0:
        raise argparse.ArgumentTypeError(f"0보다 크고 1 이하여야 합니다 (올리지 않습니다): {text}")
    return value


def _positive(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"숫자가 아닙니다: {text}") from None
    if not value > 0:
        raise argparse.ArgumentTypeError(f"0보다 커야 합니다: {text}")
    return value


def add_parsers(commands, parser_class) -> None:
    """Register ``optimize`` on an argparse subparsers object."""
    shrink = commands.add_parser("optimize", allow_abbrev=False,
                                 help="화면에 보이는 크기로 줄이고 WebP quality 85로 다시 씀 (팔레트 PNG는 무손실, 입력은 그대로)",
                                 description="그림 폴더나 natjang 아틀라스 manifest를 화면 표시 크기에 맞춰 줄이고 WebP quality 85로 "
                                             "다시 씁니다(색이 평면인 팔레트 PNG는 무손실 WebP). 아틀라스는 페이지·좌표·앵커·셀·sha256을 같이 "
                                             "갱신합니다. JPEG는 건너뜁니다.")
    shrink.add_argument("input", help="그림(PNG·WebP) 폴더, 그림 파일, 또는 natjang atlas .json")
    shrink.add_argument("--out", required=True, help="출력 폴더 (입력은 바꾸지 않음)")
    size = shrink.add_mutually_exclusive_group()
    size.add_argument("--display-scale", type=_scale, metavar="S",
                      help="화면에 원본의 S배 기기 화소로 그린다고 알 때 (0 < S <= 1, 예: 0.5)")
    size.add_argument("--max-display-px", type=_positive, metavar="N",
                      help="화면 표시 최대 길이 CSS px (기기 화소 목표는 N x --dpr). 그림 폴더는 그림의 긴 변, 아틀라스는 "
                           "스프라이트의 출력 칸(ow, oh)이 기준. 올리지 않음")
    size.add_argument("--sizes", metavar="FILE",
                      help='이름별 표시 크기 JSON (CSS px): {"default": 80, "파일.png" 또는 "스프라이트 이름": 96}. '
                           "값에 --dpr을 곱해 기기 화소 목표로 씀")
    shrink.add_argument("--dpr", type=_positive, default=DPR, metavar="N",
                        help=f"--max-display-px, --sizes 의 CSS px를 기기 화소로 바꾸는 배율 (기본 {DPR:g})")
    shrink.add_argument("--quality", type=_ranged(int, 0, 100), default=QUALITY,
                        help=f"손실 WebP 품질 (기본 {QUALITY}). 팔레트 PNG는 무손실로 씁니다")
    shrink.add_argument("--alpha-quality", type=_ranged(int, 0, 100), default=ALPHA_QUALITY,
                        help=f"WebP 알파 품질 (기본 {ALPHA_QUALITY})")
    shrink.add_argument("--method", type=_ranged(int, 0, 6), default=METHOD, help=f"WebP 압축 노력 0~6 (기본 {METHOD})")
    shrink.add_argument("--resample", choices=RESAMPLES, default="lanczos",
                        help="줄일 때 필터: lanczos(기본) 또는 nearest(도트 그림)")
    shrink.add_argument("--convert-png", action="store_true",
                        help=".png 도 WebP 로 바꿔 씀 (출력 이름의 확장자가 .webp 로 바뀜)")
    shrink.add_argument("--target-mb", type=_positive, metavar="M",
                        help="전체 출력이 M MB를 넘으면 경고 (기본값 없음, 사용자가 준 값만)")
    shrink.add_argument("--force", action="store_true", help="이미 있는 출력 덮어쓰기 (입력은 절대 안 덮음)")
    shrink.add_argument("--json", action="store_true")
    shrink.set_defaults(usage_error=shrink.error)


# ---------------------------------------------------------------- scale

def _sizes_file(path: Path) -> dict[str, float]:
    data = atlas.read_json(path)
    good = bool(data) and all(isinstance(k, str) and k for k in data) \
        and all(manifest.is_number(v) and v > 0 for v in data.values())
    if not good:
        raise NatjangError("bad_sizes", f"{path.name}: 이름마다 0보다 큰 숫자여야 합니다.",
                           '{"default": 80, "파일.png": 96} 형식으로 적으세요.')
    return {k: float(v) for k, v in data.items()}


def _wanted(sizes: dict[str, float] | None, name: str, stem: str | None = None) -> float | None:
    """The display size the user gave for this name (CSS px), or the default, or None."""
    if sizes is None:
        return None
    if name in sizes:
        return sizes[name]
    if stem is not None and stem in sizes:
        return sizes[stem]
    return sizes.get("default")


def _scale_for(args, wanted: list[tuple[str, float, float | None]], where: str) -> float:
    """One shrink factor (<= 1.0) for a picture or an atlas page.

    ``wanted`` is (name, the longest side in sheet pixels the screen shows, its display CSS px or None).
    With --max-display-px every entry falls back to it; with --sizes every entry needs a size. The
    largest need wins, so that no sprite is left with fewer pixels than it is shown at.
    """
    if args.display_scale is not None:
        return args.display_scale
    if args.max_display_px is None and args.sizes is None:
        return 1.0  # only re-encode
    needs = []
    for name, base, css in wanted:
        if css is None:
            if args.max_display_px is None:
                raise NatjangError("bad_sizes", f"--sizes: {where}의 {name} 표시 크기가 없습니다.",
                                   '빠진 이름을 적거나 "default" 값을 주세요.')
            css = args.max_display_px
        needs.append(css * args.dpr / max(1.0, base))
    return min(1.0, max(needs)) if needs else 1.0


# ---------------------------------------------------------------- pixel work

def _resize(rgba: np.ndarray, width: int, height: int, resample: str) -> np.ndarray:
    if (width, height) == (rgba.shape[1], rgba.shape[0]):
        return rgba
    method = Image.Resampling.NEAREST if resample == "nearest" else Image.Resampling.LANCZOS
    out = np.array(Image.fromarray(np.ascontiguousarray(rgba)).resize((width, height), method))
    out[out[..., 3] == 0] = 0
    return out


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _palette_png(blob: bytes) -> bool:
    """A PNG whose pixels are palette indices (IHDR colour type 3): flat colour art."""
    return len(blob) > 25 and blob[:8] == PNG_SIGNATURE and blob[12:16] == b"IHDR" and blob[25] == 3


def _lossless_webp(palette: bool, scale: float, args) -> bool:
    """Palette art keeps a few flat colours, and lossless WebP writes those smaller than quality 85
    does (and exact). A filter that blends colours (lanczos) leaves the palette; there lossy wins."""
    return bool(palette and (scale >= 1.0 or args.resample == "nearest"))


def _encode(rgba: np.ndarray, suffix: str, args, lossless: bool = False) -> bytes:
    """WebP at quality 85 (or PNG). An all-opaque picture drops its alpha channel."""
    page = rgba if not (rgba[..., 3] == 255).all() else np.ascontiguousarray(rgba[..., :3])
    return atlas.encode(page, suffix, quality=args.quality, alpha_quality=args.alpha_quality,
                        method=args.method, lossless=lossless and suffix == ".webp")


def _new_size(width: int, height: int, scale: float) -> tuple[int, int]:
    if scale >= 1.0:
        return width, height
    return max(1, _half_up(width * scale)), max(1, _half_up(height * scale))


def _pct(before: int, after: int) -> float:
    return round((before - after) / before * 100, 1) if before else 0.0


def _item(name: str, out_path: Path, size, new_size, scale: float, args, before: int, after: int,
          converted: bool, kept: bool = False, sprites: int | None = None, lossless: bool = False) -> dict:
    entry = {"file": name, "output": str(out_path), "status": "pass", "size": list(size), "new_size": list(new_size),
             "scale": round(scale, 4), "resample": args.resample if scale < 1 else None,
             "format": out_path.suffix.lower().lstrip("."), "converted": converted, "kept_original": kept,
             "lossless": bool(lossless), "bytes_before": before, "bytes_after": after, "saved_bytes": before - after,
             "saved_pct": _pct(before, after)}
    if sprites is not None:
        entry["sprites"] = sprites
    return entry


# ---------------------------------------------------------------- atlas manifest

def _half_up(value: float) -> int:
    """Nearest pixel, halves up. Python's round() sends halves to the even pixel, so for a 0.5 scale
    one edge of a 2 px gutter can round down and the next edge up onto the same column: the gutter
    closes. Rounding halves the same way everywhere keeps floor(gutter x scale) pixels between boxes."""
    return int(math.floor(value + 0.5))


def _scaled_rect(x: int, y: int, w: int, h: int, sx: float, sy: float) -> list[int]:
    x0, y0 = _half_up(x * sx), _half_up(y * sy)
    x1, y1 = _half_up((x + w) * sx), _half_up((y + h) * sy)
    return [x0, y0, max(1, x1 - x0), max(1, y1 - y0)]


def _rewrite_manifest(data: dict, page_sizes: list[tuple[int, int]],
                      page_files: list[str], page_hashes: list[str]) -> dict:
    """The manifest rewritten for the scaled pages: rectangles, anchors, cells, regions, baselines."""
    out = copy.deepcopy(data)
    for i, page in enumerate(out["atlases"]):
        page["size"] = list(page_sizes[i])
        page["file"] = page_files[i]
        page["sha256"] = page_hashes[i]
    for name, sprite in out["sprites"].items():
        old = data["sprites"][name]
        i = sprite["atlas"]
        old_w, old_h = data["atlases"][i]["size"]
        new_w, new_h = page_sizes[i]
        sx, sy = new_w / old_w, new_h / old_h
        if (new_w, new_h) == (old_w, old_h):
            continue
        x0, y0, w, h = _scaled_rect(old["x"], old["y"], old["w"], old["h"], sx, sy)
        ox, oy = _half_up(old["ox"] * sx), _half_up(old["oy"] * sy)
        ow, oh = max(1, _half_up(old["ow"] * sx)), max(1, _half_up(old["oh"] * sy))
        # the anchor is kept where it sits inside the cell: cell origin + anchor scales as a point
        ax = round((old["ox"] + old["ax"]) * sx, 2) - ox
        by = round((old["oy"] + old["by"]) * sy, 2) - oy
        sprite.update(x=x0, y=y0, w=w, h=h, ox=ox, oy=oy, ow=ow, oh=oh, ax=round(ax, 2), by=round(by, 2))
        if old.get("regions"):
            sprite["regions"] = [{**region, "box": _scaled_rect(*region["box"], sx, sy)} for region in old["regions"]]
    for animation in out["animations"].values():
        first = out["sprites"][animation["frames"][0]]
        animation["baseline"] = round(first["oy"] + first["by"], 2)
    # the spacing that is really left is floor(gutter x the scale the page was actually resized by)
    effective = [min(page_sizes[i][0] / data["atlases"][i]["size"][0], page_sizes[i][1] / data["atlases"][i]["size"][1])
                 for i in range(len(page_sizes))]
    out["gutter"] = int(data["gutter"] * min(effective)) if effective else data["gutter"]
    return out


def _run_atlas(args, out: Path, findings: list[dict], path: Path) -> dict:
    data = atlas.read_manifest(path)
    broken = atlas.structure(data)
    if broken:
        return {"items": [], "findings": broken, "targets": {}, "skipped": []}
    pages, broken = atlas.load_pages(data, path.parent)
    if broken:
        return {"items": [], "findings": broken, "targets": {}, "skipped": []}
    sizes = _sizes_file(Path(args.sizes)) if args.sizes else None
    by_page: list[list[tuple[str, dict]]] = [[] for _ in data["atlases"]]
    for name, sprite in data["sprites"].items():
        by_page[sprite["atlas"]].append((name, sprite))
    scales = [_scale_for(args, [(name, max(s["ow"], s["oh"]), _wanted(sizes, name)) for name, s in members],
                         f"아틀라스 {i + 1}") for i, members in enumerate(by_page)]
    page_sizes, page_files, page_hashes, targets, items = [], [], [], {}, []
    for i, (page_path, blob, rgba) in enumerate(pages):
        scale = scales[i]
        old_h, old_w = rgba.shape[:2]
        new_w, new_h = _new_size(old_w, old_h, scale)
        suffix = page_path.suffix.lower()
        out_suffix = ".webp" if suffix == ".png" and args.convert_png else suffix
        out_name = page_path.stem + out_suffix
        resized = _resize(rgba, new_w, new_h, args.resample)
        if (new_w, new_h) != (old_w, old_h):  # a resample smears edges: keep the scaled gutter empty
            keep = np.zeros((new_h, new_w), bool)
            sx, sy = new_w / old_w, new_h / old_h
            for _, s in by_page[i]:
                x, y, w, h = _scaled_rect(s["x"], s["y"], s["w"], s["h"], sx, sy)
                keep[y:y + h, x:x + w] = True
            resized = np.where(keep[..., None], resized, 0).astype(np.uint8)
        lossless = out_suffix == ".webp" and _lossless_webp(_palette_png(blob), scale, args)
        blob_new = _encode(resized, out_suffix, args, lossless)
        kept = False
        if out_suffix == suffix and (new_w, new_h) == (old_w, old_h) and len(blob_new) >= len(blob):
            blob_new, kept = blob, True  # nothing gained: keep the original bytes
        targets[out / out_name] = blob_new
        page_sizes.append((new_w, new_h))
        page_files.append(out_name)
        page_hashes.append(hashlib.sha256(blob_new).hexdigest())
        items.append(_item(page_path.name, out / out_name, (old_w, old_h), (new_w, new_h), scale, args,
                           len(blob), len(blob_new), converted=out_suffix != suffix, kept=kept, sprites=len(by_page[i]),
                           lossless=lossless and not kept))
    rewritten = _rewrite_manifest(data, page_sizes, page_files, page_hashes)
    targets[out / path.name] = json.dumps(rewritten, ensure_ascii=False, indent=2).encode()
    return {"items": items, "findings": findings, "targets": targets, "skipped": [], "manifest": out / path.name,
            "protected": {path.resolve()} | {p.resolve() for p, _, _ in pages}}


# ---------------------------------------------------------------- picture folder

def _run_pictures(args, out: Path, findings: list[dict]) -> dict:
    sizes = _sizes_file(Path(args.sizes)) if args.sizes else None
    source_dir = Path(args.input)
    sources = inputs.collect(args.input)
    targets, items, skipped = {}, [], []
    if source_dir.is_dir():  # what is not a picture is left alone, and said
        seen = {s.name for s in sources}
        skipped += [{"file": p.name, "reason": "not_an_image"} for p in sorted(source_dir.iterdir())
                    if p.is_file() and not p.name.startswith(".") and p.name not in seen]
    for source in sources:
        if Path(source.name).suffix.lower() in (".jpg", ".jpeg"):  # not written as WebP under a .jpg name
            skipped.append({"file": source.name, "reason": "jpeg"})
            continue
        loaded = inputs.decode(source)
        if any(c.startswith("animation") for c in loaded.info["converted"]):
            skipped.append({"file": source.name, "reason": "animated"})
            continue
        rgba = loaded.rgba
        old_h, old_w = rgba.shape[:2]
        css = _wanted(sizes, source.name, Path(source.name).stem)
        scale = _scale_for(args, [(source.name, float(max(old_w, old_h)), css)], source.name)
        new_w, new_h = _new_size(old_w, old_h, scale)
        suffix = Path(source.name).suffix.lower()
        out_suffix = ".webp" if suffix == ".png" and args.convert_png else suffix
        out_name = Path(source.name).stem + out_suffix
        resized = _resize(rgba, new_w, new_h, args.resample)
        lossless = out_suffix == ".webp" and _lossless_webp(_palette_png(source.data), scale, args)
        blob_new = _encode(resized, out_suffix, args, lossless)
        kept = False
        if out_suffix == suffix and (new_w, new_h) == (old_w, old_h) and len(blob_new) >= loaded.bytes_before:
            blob_new, kept = source.data, True
        targets[out / out_name] = blob_new
        items.append(_item(source.name, out / out_name, (old_w, old_h), (new_w, new_h), scale, args,
                           loaded.bytes_before, len(blob_new), converted=out_suffix != suffix, kept=kept,
                           lossless=lossless and not kept))
    if skipped:
        findings.append(finding(
            "optimize_skipped", f"건너뛴 파일 {len(skipped)}개(그림이 아니거나, 움직이거나, JPEG): "
                                + ", ".join(s["file"] for s in skipped[:6]) + (" 외" if len(skipped) > 6 else ""),
            level="note", value=len(skipped), next_action="그 파일은 그대로 두었습니다. optimize 는 PNG·WebP만 다시 씁니다."))
    return {"items": items, "findings": findings, "targets": targets, "skipped": skipped,
            "protected": {s.origin for s in sources} | {Path(args.input).resolve()}}


# ---------------------------------------------------------------- command

def _reads_atlas(path: Path) -> bool:
    """Whether a JSON file is a natjang atlas manifest (``pack``)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return False
    return isinstance(data, dict) and data.get("generator") == manifest.GENERATOR and data.get("kind") == "atlas"


def _page_atlas(page: Path) -> Path | None:
    """The atlas manifest beside a picture that lists it as a page: shrinking that picture alone would
    leave the manifest's coordinates and sha256 wrong."""
    if page.suffix.lower() not in (".png", ".webp"):
        return None
    for candidate in sorted(page.parent.glob("*.json")):
        if not _reads_atlas(candidate):
            continue
        try:
            listed = json.loads(candidate.read_text(encoding="utf-8-sig")).get("atlases")
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(listed, list) and any(isinstance(a, dict) and a.get("file") == page.name for a in listed):
            return candidate
    return None


def run(args) -> dict:
    out = Path(args.out)
    if out.exists() and not out.is_dir():
        args.usage_error("--out 은 폴더여야 합니다")
    source = Path(args.input)
    atlases = sorted(p for p in (source.glob("*.json") if source.is_dir() else [source])
                     if p.suffix.lower() == ".json" and p.is_file() and _reads_atlas(p))
    if len(atlases) > 1:
        raise NatjangError("several_atlases", f"{source.name}: natjang 아틀라스가 {len(atlases)}개 있습니다: "
                           + ", ".join(p.name for p in atlases[:6]) + (" 외" if len(atlases) > 6 else ""),
                           "좌표를 함께 고칠 아틀라스 .json 하나를 지정하세요.")
    if not atlases and source.is_file():
        listed_by = _page_atlas(source)
        if listed_by is not None:
            raise NatjangError("atlas_page", f"{source.name} 은 아틀라스 manifest {listed_by.name} 에 적힌 페이지입니다. "
                               "이 그림만 줄이면 manifest의 좌표와 내용이 맞지 않습니다.",
                               f"natjang optimize {listed_by} --out ... 로 manifest를 주세요.")
    if atlases:
        result = _run_atlas(args, out, [], atlases[0])
    elif source.is_file() and source.suffix.lower() == ".json":
        result = _run_atlas(args, out, [], source)
    else:
        result = _run_pictures(args, out, [])
    findings: list[dict] = result["findings"]
    targets: dict[Path, bytes] = result["targets"]
    items = result["items"]
    if not items and not targets:
        return {"status": report.status_of(findings), "command": "optimize", "items": [], "warnings": findings,
                "outputs": [], "metrics": {}}
    protected = result["protected"] | ({Path(args.sizes).resolve()} if args.sizes else set())
    atlas.write_files(targets, protected, args.force)
    before = sum(i["bytes_before"] for i in items)
    after = sum(i["bytes_after"] for i in items)
    grew = [i for i in items if i["bytes_after"] > i["bytes_before"]]
    findings += [finding("optimize_grew", f"{i['file']}: 결과가 원본보다 {i['bytes_after'] - i['bytes_before']:,}바이트 큽니다 "
                         f"({i['bytes_before']:,} → {i['bytes_after']:,} B).", value=i["bytes_after"] - i["bytes_before"], file=i["file"],
                         next_action="원본을 그대로 두거나 --quality 를 낮춰 보세요. 팔레트 PNG 도트 그림은 무손실 WebP가 더 작습니다.")
               for i in grew]
    metrics = {"files": len(items), "bytes_before": before, "bytes_after": after,
               "saved_bytes": before - after, "saved_pct": _pct(before, after),
               "resized": sum(1 for i in items if i["scale"] < 1), "converted": sum(1 for i in items if i["converted"]),
               "kept_original": sum(1 for i in items if i["kept_original"]), "lossless": sum(1 for i in items if i["lossless"]),
               "grew": len(grew), "skipped": len(result["skipped"])}
    if args.target_mb is not None:
        limit = Limit(int(args.target_mb * 1024 * 1024), "requirement", "--target-mb (사용자 지정)")
        metrics.update(target_mb=args.target_mb, within_target=after <= limit.value)
        if after > limit.value:
            findings.append(finding(
                "target_exceeded", f"전체 출력이 {after:,}바이트로 목표 {limit.value:,}바이트({args.target_mb:g}MB)를 넘습니다.",
                value=after, limit=limit,
                next_action="--display-scale 이나 --max-display-px 를 낮추거나 --quality 를 낮춰 보세요."))
    payload = {"status": report.status_of(findings), "command": "optimize", "items": items, "warnings": findings,
               "outputs": [str(p) for p in targets], "metrics": metrics}
    if "manifest" in result:
        payload["manifest"] = str(result["manifest"])
    return payload
