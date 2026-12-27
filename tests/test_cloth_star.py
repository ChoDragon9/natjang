"""A star stacked twice, a few pixels off its measured spot: its outline steps by about twice what the
outline search takes, and the measured spot itself scores just under the snap score and does not lift.
The star's shape still matches when the colours are weighted, and comes off clean in two passes.
Synthetic sheets only (a 1152x864 sheet like PALDO015_v1 coastal_raker_walk, S78)."""

import numpy as np
import pytest
from PIL import Image

import synth
from natjang import limits, watermark

SIZE = (1152, 864)
SPOT = (1008, 720)
AT = (1008, 717)  # where the star sat: 3 px above the measured spot
STAR = watermark.alpha_map("v2", 48)


def cloth(seed=1, noise=8.0):
    """A green sheet with one figure in the last cell: a brown vest, a light cloth with cool folds
    over the spot, and the shoulder's edge against the backdrop at its top right."""
    rng = np.random.default_rng(seed)
    sheet = np.zeros((SIZE[1], SIZE[0], 4), np.uint8)
    sheet[..., :3], sheet[..., 3] = synth.GREEN, 255
    top, left, high, wide = 650, 960, 180, 170
    yy, xx = np.mgrid[:high, :wide]
    body = ((yy - high / 2) / (high / 2)) ** 2 + ((xx - wide / 2) / (wide / 2)) ** 2 <= 1
    art = np.zeros((high, wide, 3), np.float32) + np.array([124, 98, 64], np.float32) + rng.normal(0, noise, (high, wide, 3))
    r = np.hypot(xx - 72, yy - 92)
    patch = body & (r < 30)
    bright = np.exp(-(r / 16.0) ** 2)[..., None]
    shade, light = np.array([186, 190, 206], np.float32), np.array([236, 230, 208], np.float32)
    folds = (((xx * 2 + yy * 3) % 22) < 8) & (r < 28)
    lit = shade + (light - shade) * bright
    lit[folds] = np.array([196, 200, 214], np.float32)
    art[patch] = lit[patch] + rng.normal(0, noise, (int(patch.sum()), 3))
    sheet[top:top + high, left:left + wide, :3][body] = np.clip(art[body], 0, 255)
    sheet[top:717, 1040:left + wide, :3] = synth.GREEN
    return sheet


def starred(clean, x, y, times=2):
    """The star blended times over the art: an output made from an earlier output carries two."""
    out = clean.copy()
    for _ in range(times):
        patch = out[y:y + 48, x:x + 48, :3].astype(np.float32)
        out[y:y + 48, x:x + 48, :3] = np.clip(np.round(STAR[..., None] * 255 + (1 - STAR[..., None]) * patch), 0, 255)
    return out


def process(run, rgba, *extra):
    return run(Image.fromarray(rgba), "--grid", "4x3", "--motion", "idle", "--keyed-png", *extra)


def keyed(result):
    return np.asarray(Image.open(result.out / "sheet_keyed.png").convert("RGBA")).astype(int)


def star_warnings(result):
    return [w["code"] for w in result.payload["warnings"] if w["code"].startswith("gemini_mark") and w["level"] == "warn"]


def test_the_outline_search_and_the_measured_spot_both_miss_it():
    """Why this exists: the step of two stacked stars is outside the band the outline search takes, and
    the measured spot 3 px below scores just under the snap score and does not lift."""
    marked = starred(cloth(), *AT)
    share, cover = watermark._outline_share(marked, np.array(synth.GREEN, np.float32), SPOT[0], SPOT[1],
                                            int(limits.MARK_MOVED_REACH.value))
    share = np.where(cover >= limits.MARK_MOVED_COVER.value, share, -1.0)
    assert share.max() < limits.MARK_MOVED_SHARE.value
    spot = watermark.Mark(*SPOT, 48, "v2", 0.0, True)
    assert watermark.left_over(marked, spot) < limits.MARK_SNAP.value and not watermark.comes_off(marked, spot)


def test_the_doubled_star_off_the_spot_is_found_by_its_colour():
    marked = starred(cloth(), *AT)
    found = watermark.find_moved(marked, np.array(synth.GREEN, np.float32))
    assert found is not None and found.box == [*AT, 48, 48] and found.score >= limits.MARK_SNAP.value


def test_the_users_word_takes_it_off_clean(run):
    clean = cloth()
    result = process(run, starred(clean, *AT), "--trust-mark-spot")
    mark = result.item["watermark"]
    assert mark["removed"] and mark["known_from"] == "outline_search" and mark["moved_by"] == [0, -3]
    assert mark["box"] == [*AT, 48, 48] and mark["passes"] == 2 and mark["score"] >= limits.MARK_SNAP.value
    assert star_warnings(result) == ["gemini_mark_removed"] and result.code == 3
    error = np.abs(keyed(result) - keyed(process(run, clean)))
    assert error.max() <= 2


def test_mark_at_the_measured_spot_still_takes_it_off(run):
    """The look-alike match cannot take it (the colour residual of a clean removal stays above the
    floor on light cloth: 0.45 here, 0.30~0.46 on the other frames); the pointed search does."""
    clean = cloth()
    result = process(run, starred(clean, *AT), "--mark-at", f"{SPOT[0]},{SPOT[1]},48")
    mark = result.item["watermark"]
    assert mark["removed"] and mark["known_from"] == "given_position" and mark["box"] == [*AT, 48, 48]
    assert "mark_at_empty" not in result.codes
    assert star_warnings(result) == ["gemini_mark_removed"]
    assert np.abs(keyed(result) - keyed(process(run, clean))).max() <= 2


def test_light_cloth_without_a_star_is_left_alone(run):
    clean = cloth()
    assert watermark.find_moved(clean, np.array(synth.GREEN, np.float32)) is None
    result = process(run, clean, "--trust-mark-spot")
    assert not result.item["watermark_removed"] and star_warnings(result) == []


def shapes():
    down, across = np.abs(np.mgrid[:48, :48] - 23.5)
    most = float(STAR.max())
    return {"disc": most * (np.hypot(down, across) < 18), "square": most * (np.maximum(down, across) < 16),
            "cross": most * (np.minimum(down, across) < 5), "half a star's strength": STAR * 0.5}


@pytest.mark.parametrize("name", list(shapes()))
def test_another_bright_shape_on_the_cloth_is_not_taken_for_a_star(name):
    clean = cloth()
    art = clean.copy()
    box = np.s_[AT[1]:AT[1] + 48, AT[0]:AT[0] + 48, :3]
    art[box] = np.clip(np.round(art[box] + shapes()[name][..., None] * (255 - art[box].astype(np.float32))), 0, 255)
    assert watermark.find_moved(art, np.array(synth.GREEN, np.float32)) is None
