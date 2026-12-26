"""natjang preview: pictures of a finished atlas for a person (or an agent that can see) to look at.

Nothing here judges. The sizes and counts below are display choices, not thresholds.
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from . import atlas, chroma, limits, report
from .report import NatjangError, finding

TILE = 16                                   # checkerboard square, px
BACKS = {"checker": ((96, 96, 96), (144, 144, 144)), "dark": ((24, 24, 24),) * 2, "light": ((236, 236, 236),) * 2}
SPACE = 12                                  # between stacked pages, rows and tiles
OUTLINE, LINE, MARKED = (0, 200, 255), (255, 220, 0), (255, 60, 60)
LABEL = 14
ZOOM, WINDOW, MAX_CROPS, COLUMNS = 4, 64, 24, 6
EDGE_CROPS = 8  # places among MAX_CROPS kept for edges


def _back(width: int, height: int, bg: str) -> Image.Image:
    first, second = BACKS[bg]
    ys, xs = np.ogrid[:height, :width]
    odd = ((ys // TILE + xs // TILE) % 2).astype(bool)
    return Image.fromarray(np.where(odd[..., None], np.array(second, np.uint8), np.array(first, np.uint8)))


def _over(rgba: np.ndarray, bg: str) -> Image.Image:
    base = _back(rgba.shape[1], rgba.shape[0], bg).convert("RGBA")
    base.alpha_composite(Image.fromarray(rgba))
    return base.convert("RGB")


def _text(draw: ImageDraw.ImageDraw, at, text: str) -> None:
    # the bundled font has no Hangul; the JSON lists the same rows and tiles in order with full names
    draw.text(at, text.encode("ascii", "replace").decode(), fill=(255, 255, 255), stroke_width=1, stroke_fill=(0, 0, 0))


def _label(head: str, name: str, room: int) -> str:
    """One line over a tile. A long name keeps its end: that is where frames of one set differ."""
    if len(head) + len(name) <= room:
        return head + name
    keep = max(0, room - len(head) - 3)
    return head + "..." + (name[-keep:] if keep else "")


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _stack(sizes: list[tuple[int, int]], draw_one) -> tuple[bytes, int]:
    """Blocks under each other; shrunk by a whole factor when the picture would be too big to open again."""
    most = int(limits.MAX_PIXELS.value)
    if max(w * h for w, h in sizes) > most:
        raise NatjangError("preview_too_large", "한 줄(또는 한 페이지)이 너무 커서 그릴 수 없습니다.",
                           "manifest의 ow, oh, ax, by 가 맞는지 확인하세요.")
    factor = 1
    while (max(w for w, _ in sizes) // factor + 1) * sum(h // factor + 1 + SPACE for _, h in sizes) > most:
        factor += 1
    shrunk = [(max(1, w // factor), max(1, h // factor)) for w, h in sizes]
    sheet = Image.new("RGB", (max(w for w, _ in shrunk), sum(h for _, h in shrunk) + SPACE * (len(sizes) - 1)))
    y = 0
    for i, size in enumerate(shrunk):
        block = draw_one(i)
        sheet.paste(block if factor == 1 else block.resize(size, Image.BOX), (0, y))
        y += size[1] + SPACE
    return _png(sheet), factor


def pages_picture(pages: list[np.ndarray], sprites: dict, bg: str) -> tuple[bytes, int]:
    def one(i):
        image = _over(pages[i], bg)
        draw = ImageDraw.Draw(image)
        for s in sprites.values():
            if s["atlas"] == i:  # drawn in the gutter, so it hides no sprite pixel
                draw.rectangle([s["x"] - 1, s["y"] - 1, s["x"] + s["w"], s["y"] + s["h"]], outline=OUTLINE)
        return image
    return _stack([(p.shape[1], p.shape[0]) for p in pages], one)


def _cut(pages, s) -> np.ndarray:
    return pages[s["atlas"]][s["y"]:s["y"] + s["h"], s["x"]:s["x"] + s["w"]]


def strips_picture(pages, sprites: dict, animations: dict, bg: str) -> tuple[bytes, int]:
    """One row per animation, frames laid on a common anchor; the line is the anchor height (baseline)."""
    plans = []
    for name, animation in animations.items():
        frames = [sprites[f] for f in animation["frames"]]
        left = max(0, *(round(f["ax"]) for f in frames))
        right = max(1, *(f["w"] - round(f["ax"]) for f in frames))
        top = max(0, *(round(f["by"]) for f in frames))
        bottom = max(1, *(f["h"] - round(f["by"]) for f in frames))
        cell = left + right + SPACE
        plans.append((name, animation, frames, left, top, cell, (cell * len(frames), LABEL + top + bottom + SPACE)))

    def one(i):
        name, animation, frames, left, top, cell, size = plans[i]
        layer = Image.new("RGBA", size)
        for c, f in enumerate(frames):
            layer.alpha_composite(Image.fromarray(_cut(pages, f)),
                                  (c * cell + SPACE // 2 + left - round(f["ax"]), LABEL + top - round(f["by"])))
        image = _over(np.asarray(layer), bg)
        draw = ImageDraw.Draw(image)
        line = LABEL + top
        draw.line([0, line, size[0], line], fill=LINE)
        for c in range(len(frames)):
            x = c * cell + SPACE // 2 + left
            draw.line([x, line - 5, x, line + 5], fill=LINE)
        _text(draw, (2, 1), f"{name}  {len(frames)}f  {animation['fps']}fps")
        return image
    return _stack([p[-1] for p in plans], one)


# ---------------------------------------------------------------- close-ups

def _candidates(pages, sprites: dict) -> list[dict]:
    """What is worth a close look, best first: removed areas, kept key-like art, then one edge per sprite."""
    regions, material, edges = [], [], []
    for name, s in sprites.items():
        art = _cut(pages, s)
        for region in s.get("regions") or []:
            x, y, w, h = region["box"]
            regions.append({"why": region["kind"], "sprite": name, "at": (x + w // 2, y + h // 2), "box": region["box"]})
        lean = {kind: chroma.dominance(art[..., :3], kind) for kind in chroma.KEYS}
        for kind, values in lean.items():
            mask = (art[..., 3] >= limits.OPAQUE_ALPHA.value) & (values >= limits.KEY_MIN_DOMINANCE.value)
            if not mask.any():
                continue
            labels, _ = ndimage.label(mask, structure=chroma.EIGHT)
            ys, xs = np.nonzero(labels == np.bincount(labels[mask]).argmax())
            material.append({"why": f"{kind}_art", "sprite": name, "pixels": int(mask.sum()),
                             "at": ((int(xs.min()) + int(xs.max())) // 2, (int(ys.min()) + int(ys.max())) // 2)})
        solid = np.pad(art[..., 3] >= limits.EMPTY_ALPHA.value, 1)
        ring = (solid & ndimage.binary_dilation(~solid, structure=chroma.EIGHT))[1:-1, 1:-1]
        if ring.any():  # the edge pixel that leans most to a key colour, where a fringe would show first
            worst = np.where(ring, np.maximum(*lean.values()), -np.inf)
            y, x = np.unravel_index(int(worst.argmax()), worst.shape)
            edges.append({"why": "edge", "sprite": name, "at": (int(x), int(y))})
    material.sort(key=lambda c: (-c["pixels"], c["sprite"], c["why"]))
    return [{"group": g, **c} for g, group in (("regions", regions), ("key_art", material), ("edges", edges))
            for c in group]


def _window(at: int, length: int, span: int) -> int:
    """Start of a ``span``-wide view around ``at`` that stays on the sprite where it can."""
    return max(0, min(at - span // 2, length - span))


def _pick(everything: list[dict]) -> list[dict]:
    """The first MAX_CROPS, but never without edges: EDGE_CROPS places are kept for them."""
    edges = [c for c in everything if c["group"] == "edges"]
    first = [c for c in everything if c["group"] != "edges"][:MAX_CROPS - min(EDGE_CROPS, len(edges))]
    return first + edges[:MAX_CROPS - len(first)]


def _focused(sprites: dict, animations: dict, focus: list[str]) -> dict:
    """The sprites named, or belonging to an animation named."""
    chosen = set()
    for name in focus:
        if name not in sprites and name not in animations:
            raise NatjangError("focus_not_found", f"--focus: 그런 스프라이트나 동작이 없습니다: {name}",
                               "manifest의 sprites, animations 에 있는 이름을 그대로 적으세요.")
        chosen |= {name} if name in sprites else set()
        chosen |= set(animations[name]["frames"]) if name in animations else set()
    return {name: s for name, s in sprites.items() if name in chosen}


def zoom_picture(pages, sprites: dict, bg: str, every: bool = False) -> tuple[bytes | None, dict]:
    everything = _candidates(pages, sprites)
    shown = everything if every else _pick(everything)
    counts = {g: {"shown": sum(c["group"] == g for c in shown), "of": sum(c["group"] == g for c in everything)}
              for g in ("regions", "key_art", "edges")}
    listed = []
    if not shown:
        return None, {"shown": 0, "of": 0, "by_kind": counts, "crops": listed}
    side, step_x, step_y = WINDOW * ZOOM, WINDOW * ZOOM + SPACE, WINDOW * ZOOM + SPACE + LABEL
    columns = min(COLUMNS, len(shown))
    size = (columns * step_x, -(-len(shown) // columns) * step_y)
    if size[0] * size[1] > limits.MAX_PIXELS.value:  # it could not be opened again
        raise NatjangError("preview_too_large", f"확대할 곳이 {len(shown)}군데라 한 장에 그릴 수 없습니다.",
                           "--focus 로 스프라이트를 고르거나 --all-zooms 를 빼세요.")
    sheet = Image.new("RGB", size)
    draw = ImageDraw.Draw(sheet)
    for i, c in enumerate(shown):
        s = sprites[c["sprite"]]
        # an area wider than the window is shown whole, at a smaller zoom
        span = max(WINDOW, max(c["box"][2:]) + 16) if "box" in c else WINDOW
        x0, y0 = _window(c["at"][0], s["w"], span), _window(c["at"][1], s["h"], span)
        crop = _cut(pages, s)[y0:y0 + span, x0:x0 + span]
        tile = np.zeros((span, span, 4), np.uint8)
        tile[:crop.shape[0], :crop.shape[1]] = crop
        left, top = i % columns * step_x + SPACE // 2, i // columns * step_y + LABEL
        big = _over(np.asarray(Image.fromarray(tile).resize((side, side), Image.NEAREST)), bg)
        zoom = side / span
        if "box" in c:
            x, y, w, h = c["box"]
            ImageDraw.Draw(big).rectangle([(x - x0) * zoom - 1, (y - y0) * zoom - 1, (x - x0 + w) * zoom,
                                           (y - y0 + h) * zoom], outline=MARKED)
        sheet.paste(big, (left, top))
        _text(draw, (left, top - LABEL + 1), _label(f"{i + 1} {c['why']} ", c["sprite"], side // 7))
        entry = {"number": i + 1, "why": c["why"], "sprite": c["sprite"],
                 "crop": [x0, y0, int(crop.shape[1]), int(crop.shape[0])]}
        listed.append({**entry, "region": c["box"]} if "box" in c else entry)
    return _png(sheet), {"shown": len(shown), "of": len(everything), "by_kind": counts, "crops": listed}


# ---------------------------------------------------------------- command

def run(args) -> dict:
    out, source = Path(args.out), Path(args.manifest)
    if out.suffix.lower() != ".png":
        args.usage_error("--out 은 .png 로 끝나야 합니다")
    if (args.focus or args.all_zooms) and not args.zoom_edges:
        args.usage_error("--focus 와 --all-zooms 는 --zoom-edges 와 함께 씁니다")
    image = Path(args.image)
    if not image.is_file():
        raise NatjangError("input_missing", f"파일이 없습니다: {image}", "경로를 확인하세요.")
    data = atlas.read_manifest(source)
    findings, loaded = atlas.structure(data), []
    if not findings:
        loaded, findings = atlas.load_pages(data, source.parent)
    if findings:  # drawing with wrong coordinates would only mislead
        return atlas.payload_of("preview", [{"file": image.name, "status": report.status_of(findings)}], findings, [])
    if image.resolve() not in {path.resolve() for path, _, _ in loaded}:
        raise NatjangError("not_in_manifest", f"{image.name} 은 {source.name} 에 적힌 아틀라스가 아닙니다.",
                           "같은 pack 실행의 아틀라스와 manifest를 주세요.")
    # the pictures are still drawn (they help to see what is wrong), but wrong coordinates are not a pass
    findings += [f for f in atlas.measure_pages(data, loaded, data["gutter"])[1] if f["level"] == "fail" or f["code"] == "atlas_changed"]
    pages, sprites, animations = [rgba for _, _, rgba in loaded], data["sprites"], data["animations"]

    def beside(tag):
        return out.with_name(f"{out.stem}_atlas_{tag}.png")

    picture, factor = pages_picture(pages, sprites, args.bg)
    targets = {out: picture}
    item = {"file": image.name, "pages": [path.name for path, _, _ in loaded], "sprites": len(sprites),
            "output": str(out), "shrunk_by": factor}
    if animations:
        targets[beside("strip")], strip_factor = strips_picture(pages, sprites, animations, args.bg)
        item.update(strip=str(beside("strip")), strip_shrunk_by=strip_factor, strip_rows=list(animations))
    if args.zoom_edges:
        looked = _focused(sprites, animations, args.focus) if args.focus else sprites
        zoom, item["zoom"] = zoom_picture(pages, looked, args.bg, args.all_zooms)
        if zoom:
            targets[beside("zoom")] = zoom
            item["zoom"]["output"] = str(beside("zoom"))
            if item["zoom"]["shown"] < item["zoom"]["of"]:
                findings.append(finding("zoom_partial", f"확대할 곳 {item['zoom']['of']}군데 중 "
                                        f"{item['zoom']['shown']}군데만 보여 줍니다.", level="note",
                                        next_action="zoom.by_kind 에서 빠진 종류를 보고 --focus 이름 이나 --all-zooms 로 나머지를 확인하세요."))
    if factor > 1 or item.get("strip_shrunk_by", 1) > 1:
        findings.append(finding("preview_shrunk", "그림이 커서 줄여 그렸습니다. 1px 문제는 보이지 않을 수 있습니다.", level="note",
                                next_action="--zoom-edges 나 아틀라스 원본을 보세요."))
    findings += [finding("stale_preview", f"이번에 쓰지 않은 이전 미리보기가 남아 있습니다: {path.name}", level="note",
                         next_action="이전 아틀라스의 그림일 수 있으니 보지 마세요.")
                 for path in (beside("strip"), beside("zoom")) if path.exists() and path not in targets]
    atlas.write_files(targets, {path.resolve() for path, _, _ in loaded} | {source.resolve()}, args.force)
    item["status"] = report.status_of(findings)
    return atlas.payload_of("preview", [item], findings, list(targets))
