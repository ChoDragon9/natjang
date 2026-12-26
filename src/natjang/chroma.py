"""Background detection, soft matte and despill for still sheets.

Key estimation from the border ring, un-mixing, despill by key dominance and
enclosed-pocket removal are adapted from agent-sprite-forge
(skills/generate2dsprite/scripts/forge_matte.py), MIT License,
Copyright (c) 2026 0x0funky. See THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage

from . import limits

KEYS = {"green": (0.0, 255.0, 0.0), "magenta": (255.0, 0.0, 255.0)}
EIGHT = ndimage.generate_binary_structure(2, 2)

@dataclass
class Background:
    kind: str                     # "green" | "magenta" | "transparent" | "unknown"
    key: np.ndarray | None = None  # estimated RGB of the backdrop
    ring_share: float = 0.0
    suspect: str | None = None     # key colour is plentiful in a see-through input, but it was kept
    cut_plate: bool = False        # a screen plate inside a see-through border was taken as backdrop

    @property
    def label(self) -> str | None:
        """What the JSON `chroma` field says."""
        if self.kind == "green":
            return "#00FF00"
        if self.kind == "magenta":
            return "#FF00FF"
        return self.kind

    @property
    def key_hex(self) -> str | None:
        return None if self.key is None else "#" + "".join(f"{int(round(float(v))):02X}" for v in self.key)


def dominance(rgb: np.ndarray, kind: str) -> np.ndarray:
    """min(key channels) - max(other channels)."""
    r, g, b = (rgb[..., i].astype(np.float32) for i in range(3))
    if kind == "green":
        return g - np.maximum(r, b)
    return np.minimum(r, b) - g


def ring_mask(height: int, width: int) -> np.ndarray:
    size = min(int(limits.RING.value), max(1, height // 2), max(1, width // 2))
    mask = np.zeros((height, width), bool)
    mask[:size] = mask[-size:] = True
    mask[:, :size] = mask[:, -size:] = True
    return mask


def plate_key(rgba: np.ndarray, kind: str) -> tuple[np.ndarray | None, np.ndarray]:
    """(key colour if ``kind`` is plentiful among the opaque pixels else None, mask of those pixels)."""
    declared = np.array(KEYS[kind], np.float32)
    rgb = rgba[..., :3].astype(np.float32)
    near = (rgba[..., 3] >= limits.OPAQUE_ALPHA.value) \
        & (np.linalg.norm(rgb - declared, axis=2) <= limits.KEY_SEARCH.value)
    if near.sum() / near.size < limits.KEY_MIN_SHARE.value:
        return None, near
    key = np.median(rgb[near], axis=0).astype(np.float32)
    if float(dominance(key, kind)) < limits.KEY_MIN_DOMINANCE.value:
        return None, near
    return key, near


def is_plate(rgba: np.ndarray, near: np.ndarray) -> bool:
    """True when the opaque area is framed by the key colour on all four sides of its bounding box,
    as a screen sheet with a see-through margin is. Artwork on transparency has an irregular outline."""
    ys, xs = np.nonzero(rgba[..., 3] >= limits.OPAQUE_ALPHA.value)
    if not len(ys):
        return False
    top, bottom, left, right = ys.min(), ys.max(), xs.min(), xs.max()
    sides = (near[top, left:right + 1], near[bottom, left:right + 1],
             near[top:bottom + 1, left], near[top:bottom + 1, right])
    return all(bool(side.all()) for side in sides)


def _see_through(rgba: np.ndarray, share: float) -> Background:
    """An input that already has transparency: cut a screen colour out only if it is clearly a plate.
    Keeping artwork by mistake costs a re-run with --key; erasing it by mistake loses it."""
    suspect = None
    for kind in KEYS:
        key, near = plate_key(rgba, kind)
        if key is None:
            continue
        if is_plate(rgba, near):
            return Background(kind, key, float(near.sum()) / near.size, cut_plate=True)
        suspect = suspect or kind
    return Background("transparent", ring_share=share, suspect=suspect)


def detect_background(rgba: np.ndarray) -> Background:
    """Decide from a border band, not four corner pixels."""
    ring = ring_mask(*rgba.shape[:2])
    total = int(ring.sum())
    alpha = rgba[..., 3][ring]
    empty_share = float((alpha < limits.EMPTY_ALPHA.value).sum()) / total
    if empty_share >= limits.TRANSPARENT_RING_SHARE.value:
        return _see_through(rgba, empty_share)
    samples = rgba[..., :3][ring][alpha >= limits.OPAQUE_ALPHA.value].astype(np.float32)
    best = Background("unknown")
    for kind, declared in KEYS.items():
        near = np.linalg.norm(samples - np.array(declared, np.float32), axis=1) <= limits.KEY_SEARCH.value
        share = float(near.sum()) / total
        if share < limits.KEY_MIN_SHARE.value or share <= best.ring_share:
            continue
        first = np.median(samples[near], axis=0)
        close = np.linalg.norm(samples - first, axis=1) <= limits.KEY_TOLERANCE.value
        key = np.median(samples[close], axis=0).astype(np.float32)
        if float(dominance(key, kind)) >= limits.KEY_MIN_DOMINANCE.value:
            best = Background(kind, key, share)
    return best


@dataclass
class Keying:
    """How to cut. None means the value in limits.py."""
    mode: str = "holes"                   # "floodfill": only what is connected to the border goes
    hole_threshold: float | None = None   # RGB distance of a pixel that counts as a hole's seed
    hole_min_px: int | None = None
    despill: str = "conservative"         # "strong" | "off" (edge colours stay as they were)
    protect: np.ndarray | None = None     # pixels keying must leave as they are
    remove: np.ndarray | None = None      # pixels to clear whatever they are
    seeds: list = field(default_factory=list)  # [x, y]: clear the region of similar colour around it
    unmix: np.ndarray | None = None       # where to turn mixed-in key back into transparency
    clean_gaps: bool = False              # and the same for any pixel still strongly key-coloured


@dataclass
class Cut:
    rgba: np.ndarray
    removed: list = field(default_factory=list)  # enclosed key-coloured regions that were cleared
    kept: list = field(default_factory=list)     # and those left in the picture
    seeded: int = 0                              # pixels cleared by extra seeds
    by_seed: np.ndarray | None = None            # and which they are
    seeds: list = field(default_factory=list)    # per seed: what it cleared and what it stopped at
    protected_backdrop: int = 0                  # border-connected key pixels kept only by protect_boxes


def _regions(labels: np.ndarray, chosen: np.ndarray, visible: np.ndarray, distance: np.ndarray) -> list[dict]:
    """Box, size and median distance from the key of each chosen label, largest first."""
    ys, xs = np.nonzero(chosen[labels] & visible)
    if not len(ys):
        return []
    owner = labels[ys, xs]
    order = np.argsort(owner, kind="stable")
    cuts = np.flatnonzero(np.diff(owner[order])) + 1
    found = []
    for part in np.split(order, cuts):
        y, x = ys[part], xs[part]
        found.append({"box": [int(x.min()), int(y.min()), int(x.max() - x.min() + 1), int(y.max() - y.min() + 1)],
                      "pixels": len(part), "distance": round(float(np.median(distance[y, x])), 1)})
    return sorted(found, key=lambda h: (-h["pixels"], h["box"]))


def _region_at(mask: np.ndarray, x: int, y: int) -> np.ndarray:
    labels, _ = ndimage.label(mask, structure=EIGHT)
    return labels == labels[y, x]


def _seeded(rgba: np.ndarray, seeds: list, protect: np.ndarray, kind: str) -> list[tuple[np.ndarray, np.ndarray, dict]]:
    """(region, seed colour, report) for every extra seed: connected pixels within KEY_TOLERANCE of it.

    In the dark, a shaded backdrop and grey art are closer than KEY_TOLERANCE. So a seed that leans to
    the key takes only pixels that lean too; one on any other colour takes whatever is similar.
    A pixel leans by its own colour, or by the median of its neighbourhood where noise would otherwise
    decide it pixel by pixel (never for a pixel whose key channel is not the strongest, so a thin grey
    line stays). The median only ever adds to what counts as leaning."""
    rgb = rgba[..., :3].astype(np.float32)
    leaning = None
    if seeds and kind in KEYS:
        size = int(limits.SEED_WINDOW.value)
        around = ndimage.median_filter(rgb, size=(size, size, 1))
        own, median = dominance(rgb, kind), dominance(around, kind)
        tinted = median > limits.FRINGE_DOMINANCE.value
        leaning = (own > limits.FRINGE_DOMINANCE.value) | (tinted & (own > 0))
    result = []
    for x, y in seeds:
        held = leaning is not None and bool(leaning[y, x])
        # the median only stands in for a pixel that does not lean itself: in a narrow pocket it is the art around it
        colour = around[y, x] if held and own[y, x] <= limits.FRINGE_DOMINANCE.value else rgb[y, x]
        near = (np.linalg.norm(rgb - colour, axis=2) <= limits.KEY_TOLERANCE.value) & (rgba[..., 3] > 0) & ~protect
        near[y, x] = (rgba[y, x, 3] > 0) & ~protect[y, x]  # the clicked pixel may be an outlier
        region, spared = _region_at(near, x, y), 0
        if held:
            wider, region = region, _region_at(near & leaning, x, y)
            spared = int((wider & ~region).sum())
        report = {"at": [int(x), int(y)], "key_coloured": held, "removed_px": int(region.sum()), "spared_px": spared}
        if not held and leaning is not None and own[y, x] > 0 and median[y, x] > 0:
            report["leans_slightly"] = True
        result.append((region, colour, report))
    return result


def key_out(rgba: np.ndarray, background: Background) -> np.ndarray:
    """Return straight-alpha RGBA with the backdrop removed and RGB zero where alpha is zero."""
    return cut(rgba, background).rgba


def cut(rgba: np.ndarray, background: Background, keying: Keying | None = None) -> Cut:
    """key_out with options, also saying which enclosed regions were cleared or left."""
    keying = keying or Keying()
    nothing = np.zeros(rgba.shape[:2], bool)
    protect = nothing if keying.protect is None else keying.protect
    clear = nothing.copy() if keying.remove is None else keying.remove.copy()
    seeded = _seeded(rgba, keying.seeds, protect, background.kind)
    by_seed = nothing.copy()
    for region, _, _ in seeded:
        by_seed |= region
    clear |= by_seed
    out = rgba.copy()
    result = Cut(out, seeded=int(by_seed.sum()), by_seed=by_seed, seeds=[report for _, _, report in seeded])
    if background.kind == "transparent":
        out[clear | (out[..., 3] == 0)] = 0
        return result
    if background.key is None:
        raise ValueError("no key colour to remove")
    kind, key = background.kind, background.key
    rgb = rgba[..., :3].astype(np.float32)
    distance = np.linalg.norm(rgb - key, axis=2)
    lean = dominance(rgb, kind)
    key_lean = float(dominance(key, kind))

    core = distance <= limits.KEY_TOLERANCE.value
    labels, count = ndimage.label(core | (rgba[..., 3] < limits.EMPTY_ALPHA.value), structure=EIGHT)
    keep = np.zeros(count + 1, bool)
    edge = np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])
    keep[edge] = True
    keep[0] = False
    # enclosed holes (between arm and body) need enough true key pixels
    enclosed = np.bincount(labels[core], minlength=count + 1) >= limits.POCKET_MIN_AREA.value
    if keying.mode == "holes":
        threshold = limits.KEY_TOLERANCE.value if keying.hole_threshold is None else keying.hole_threshold
        smallest = limits.POCKET_MIN_AREA.value if keying.hole_min_px is None else keying.hole_min_px
        holes = np.bincount(labels[core & (distance <= threshold)], minlength=count + 1) >= smallest
    else:
        holes = np.zeros(count + 1, bool)
    holes &= ~keep
    holes[0] = enclosed[0] = False
    visible = (rgba[..., 3] >= limits.EMPTY_ALPHA.value) & ~protect & ~clear
    result.removed = _regions(labels, holes, visible, distance)
    present = np.bincount(labels[core], minlength=count + 1) > 0  # any size: what stays must be said
    result.kept = _regions(labels, present & ~keep & ~holes, visible, distance)
    background_mask = (keep | holes)[labels] & ~protect
    result.protected_backdrop = int((keep[labels] & core & protect).sum())
    for region, colour, _ in seeded:  # a key-coloured patch gets the same soft edge as the backdrop
        if float(dominance(colour, kind)) >= limits.KEY_MIN_DOMINANCE.value:
            background_mask |= region

    alpha = np.where(background_mask, 0.0, 1.0).astype(np.float32)
    # soft edge: within EDGE_RADIUS of the backdrop, alpha follows how much key is mixed in
    near = (~background_mask) & ~protect & ndimage.binary_dilation(
        background_mask, structure=EIGHT, iterations=int(limits.EDGE_RADIUS.value))
    margin = float(limits.DESPILL_MARGIN.value)
    mixed = np.clip((lean - margin) / max(1.0, key_lean - margin), 0.0, 1.0)
    alpha[near] = 1.0 - mixed[near]
    alpha[alpha < 1.0 / 255.0 * 4] = 0.0

    # un-mixing already brings the key excess down to the margin, so "off" has to skip it as well
    colour = rgb.copy()
    soft = near & (alpha > 0) & (alpha < 1) & (keying.despill != "off")
    a = alpha[soft][:, None]
    colour[soft] = np.clip((rgb[soft] - (1.0 - a) * key) / a, 0.0, 255.0)

    # despill: take the leftover key excess off edge pixels
    spill = dominance(colour, kind)
    if keying.despill == "strong":  # limit = mean of the channels that are not the key's, no margin
        margin = 0.0
        if kind == "green":  # magenta has a single other channel, so its mean is green itself
            mix = limits.DESPILL_STRONG_MIX.value
            spill = colour[..., 1] - (mix * colour[..., 0] + (1.0 - mix) * colour[..., 2])
    affected = near & (spill > margin) & (keying.despill != "off")
    channels = (1,) if kind == "green" else (0, 2)
    for channel in channels:
        plane = colour[..., channel]
        plane[affected] = np.clip(plane[affected] - (spill[affected] - margin), 0.0, 255.0)

    out[..., :3] = np.round(colour).astype(np.uint8)
    out[..., 3] = np.minimum(np.round(alpha * 255), rgba[..., 3]).astype(np.uint8)
    out[protect] = rgba[protect]
    out[clear | (out[..., 3] == 0)] = 0
    return result


def fringe_share(rgba: np.ndarray, kind: str, ignore: np.ndarray | None = None) -> float:
    """Share of the outer edge ring of the artwork that still leans to the key."""
    solid = rgba[..., 3] >= limits.EMPTY_ALPHA.value
    ring = solid & ndimage.binary_dilation(~solid, structure=EIGHT)
    if ignore is not None:
        ring &= ~ignore
    if not ring.any() or kind not in KEYS:
        return 0.0
    return float((dominance(rgba[..., :3], kind)[ring] > limits.FRINGE_DOMINANCE.value).mean())


def fringe_band(rgba: np.ndarray, kind: str, ignore: np.ndarray | None = None) -> float:
    """fringe_share over FRINGE_BAND px instead of the outermost one. Art of that colour counts too."""
    solid = rgba[..., 3] >= limits.EMPTY_ALPHA.value
    band = solid & ndimage.binary_dilation(~solid, structure=EIGHT, iterations=int(limits.FRINGE_BAND.value))
    if ignore is not None:
        band &= ~ignore
    if not band.any():
        return 0.0
    return float((dominance(rgba[..., :3], kind)[band] > limits.FRINGE_DOMINANCE.value).mean())


def erode_edge(rgba: np.ndarray, px: int, protect: np.ndarray | None = None) -> tuple[int, int]:
    """Pull the outline in by px, in place: near an empty pixel each alpha becomes the lowest within px of
    it, so a soft edge stays soft. See-through parts away from any empty pixel do not spread. The border
    of the picture is not an outline.
    Returns (pixels that became empty, separate pieces that vanished whole)."""
    before = rgba[..., 3].copy()
    reach = 2 * (px + int(limits.EDGE_RADIUS.value)) + 1  # the outline and its soft edge
    outline = ndimage.maximum_filter(before < limits.EMPTY_ALPHA.value, size=reach, mode="nearest")
    alpha = np.where(outline, ndimage.minimum_filter(before, size=2 * px + 1, mode="nearest"), before)
    if protect is not None:
        alpha[protect] = before[protect]
    rgba[..., 3] = alpha
    rgba[alpha == 0] = 0
    was, still = before >= limits.EMPTY_ALPHA.value, alpha >= limits.EMPTY_ALPHA.value
    labels, count = ndimage.label(was, structure=EIGHT)
    return int((was & ~still).sum()), count - len(np.unique(labels[still]))


def key_like_material(rgba: np.ndarray, kind: str, ignore: np.ndarray | None = None) -> float:
    """Share of the artwork's interior that is coloured like the key (e.g. a green cloak on green)."""
    solid = rgba[..., 3] >= limits.OPAQUE_ALPHA.value
    interior = ndimage.binary_erosion(solid, structure=EIGHT, iterations=int(limits.EDGE_RADIUS.value) + 1)
    if ignore is not None:
        interior &= ~ignore
    if not interior.any() or kind not in KEYS:
        return 0.0
    return float((dominance(rgba[..., :3], kind)[interior] > limits.KEY_MIN_DOMINANCE.value).mean())


def see_through(source: np.ndarray, keyed: np.ndarray, background: Background, keying: Keying,
                *ignore: np.ndarray | None) -> tuple[int, int]:
    """Turn key mixed into the art (smoke, glow, nets, narrow gaps) into transparency, in keyed.

    The colour-difference matte of Vlahos, as given by Smith and Blinn (S62): the share of key in a
    pixel is its key excess over that of the backdrop. One backdrop cannot settle the true colour, so
    art that leans to the key turns see-through too; that is why both uses are opt-in. Work starts from
    the source pixels, so faint parts the hard cut removed inside a box come back.
    Returns (pixels changed by boxes, pixels changed as gaps)."""
    kind, key = background.kind, background.key
    rgb = source[..., :3].astype(np.float32)
    share = np.clip(dominance(rgb, kind) / float(dominance(key, kind)), 0.0, 1.0)
    cleared = (keyed[..., 3] == 0) & (np.linalg.norm(rgb - key, axis=2) <= limits.KEY_TOLERANCE.value)
    # the backdrop is never exactly the key: what is left of it at this noise level stays empty
    noise = float(np.percentile(1.0 - share[cleared], 99)) if cleared.any() else 0.0
    off = np.zeros(share.shape, bool)
    for mask in (keying.protect, keying.remove, *ignore):  # what a seed cleared stays cleared
        if mask is not None:
            off |= mask
    mixed = (share > noise) & (source[..., 3] >= limits.EMPTY_ALPHA.value) & ~off

    boxes = mixed & keying.unmix if keying.unmix is not None else np.zeros(share.shape, bool)
    gaps = np.zeros(share.shape, bool)
    if keying.clean_gaps:
        strong = dominance(keyed[..., :3], kind) > limits.LEFTOVER_DOMINANCE.value
        gaps = mixed & strong & (keyed[..., 3] > 0) & ~boxes
    chosen = boxes | gaps
    if chosen.any():
        alpha = 1.0 - share[chosen]
        colour = (rgb[chosen] - (1.0 - alpha)[:, None] * key) / np.maximum(alpha, 1e-3)[:, None]
        alpha = np.clip((alpha - noise) / max(1e-3, 1.0 - noise), 0.0, 1.0)
        out = np.empty((len(alpha), 4), np.uint8)
        out[:, :3] = np.round(np.clip(colour, 0.0, 255.0))
        out[:, 3] = np.minimum(np.round(alpha * 255), source[..., 3][chosen])
        out[out[:, 3] == 0] = 0
        keyed[chosen] = out
    return int(boxes.sum()), int(gaps.sum())


def left_over(rgba: np.ndarray, kind: str, ignore: np.ndarray, most: int | None,
              above: float | None = None, upto: float | None = None) -> tuple[int, int, list[dict]]:
    """(pixels, regions, box and size of the largest) of what is opaque and still key-coloured: strongly
    by default, or with a dominance above ``above`` and at most ``upto``. Each region comes with one of
    its own pixels ("seed"), ready for an override's extra_seeds if it turns out to be backdrop."""
    lean = dominance(rgba[..., :3], kind)
    found = (rgba[..., 3] >= limits.SOLID_ALPHA.value) & ~ignore & (
        lean > (limits.LEFTOVER_DOMINANCE.value if above is None else above))
    if upto is not None:
        found &= lean <= upto
    labels, count = ndimage.label(found, structure=EIGHT)
    if not count:
        return 0, 0, []
    sizes = np.bincount(labels.ravel(), minlength=count + 1)[1:]
    boxes = ndimage.find_objects(labels)
    spots = []
    for index in np.argsort(-sizes, kind="stable")[:most]:  # only the listed ones are spelled out
        ys, xs = boxes[index]
        inside = np.argwhere(labels[ys, xs] == index + 1)  # (y, x) of this region only
        at_y, at_x = inside[np.argmin(((inside - inside.mean(axis=0)) ** 2).sum(axis=1))]
        spots.append({"box": [int(xs.start), int(ys.start), int(xs.stop - xs.start), int(ys.stop - ys.start)],
                      "pixels": int(sizes[index]), "seed": [int(xs.start + at_x), int(ys.start + at_y)]})
    return int(sizes.sum()), int(count), spots
