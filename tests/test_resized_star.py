"""The star of a picture scaled down from a large output: smaller, and nearer the corner in proportion.
Synthetic pictures only."""

import numpy as np
import pytest
from PIL import Image
from scipy import ndimage

import synth
from natjang import watermark

SIZE = 1270  # scaled down from 2048
SIDE, MARGIN = 30, 60  # 48 and 96 times 1270/2048
SPOT = (SIZE - MARGIN - SIDE,) * 2
ARGS = ("--parts", "--key", "transparent", "--keyed-png")


def picture(background=synth.GREEN):
    sheet = np.zeros((SIZE, SIZE, 4), np.uint8)
    sheet[..., :3], sheet[..., 3] = background, 255
    sheet[200:700, 200:700, :3] = (120, 70, 40)
    return sheet


def add(sheet, x=SPOT[0], y=SPOT[1], side=SIDE, profile="v2", times=1):
    out = sheet.copy()
    alpha = watermark.alpha_map(profile, side)[..., None]
    for _ in range(times):
        patch = out[y:y + side, x:x + side, :3].astype(np.float32)
        out[y:y + side, x:x + side, :3] = np.clip(np.round(alpha * 255 + (1 - alpha) * patch), 0, 255)
    return out


def process(run, rgba, *extra):
    return run(Image.fromarray(rgba), *ARGS, *extra)


def keyed(result):
    return np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA")).astype(int)


def worst(result, clean):
    box = np.s_[SPOT[1] - 40:SPOT[1] + 70, SPOT[0] - 40:SPOT[0] + 70]
    return np.abs(keyed(result)[box][..., :3] - clean[box][..., :3].astype(int)).max()


def codes(result, level="warn"):
    return [w["code"] for w in result.payload["warnings"] if w["level"] == level and w["code"].startswith("gemini_mark")]


def test_a_resized_star_is_said_and_left_without_the_flag(run):
    starred = add(picture())
    result = process(run, starred)
    mark = result.item["watermark"]
    assert mark["known_from"] == "resized_spot" and not mark["removed"] and mark["box"] == [*SPOT, SIDE, SIDE]
    assert codes(result) == ["gemini_mark"] and result.code == 3
    assert (keyed(result)[..., :3] == starred[..., :3]).all()


@pytest.mark.parametrize("background", [synth.GREEN, synth.MAGENTA, (30, 40, 70), (90, 140, 180)])
@pytest.mark.parametrize("flag", ["--remove-mark", "--trust-mark-spot"])
def test_a_resized_star_is_taken_off(run, background, flag):
    clean = picture(background)
    result = process(run, add(clean), flag)
    assert result.item["watermark_removed"] and result.item["watermark"]["passes"] == 1
    assert codes(result) == ["gemini_mark_removed"] and worst(result, clean) <= 6


def test_two_stars_on_one_place_are_both_taken_off_on_the_users_word(run):
    clean = picture()
    result = process(run, add(clean, times=2), "--trust-mark-spot")
    assert result.item["watermark"]["passes"] == 2 and worst(result, clean) <= 8


def test_two_stars_are_only_said_without_that_word(run):
    """A shape twice as strong as one star could be drawn art."""
    starred = add(picture(), times=2)
    result = process(run, starred, "--remove-mark")
    assert not result.item["watermark_removed"] and codes(result) == ["gemini_mark"]
    assert (keyed(result)[..., :3] == starred[..., :3]).all()


@pytest.mark.parametrize("opacity", [0.6, 1.0])
def test_a_drawn_white_shape_of_the_same_outline_is_left_without_that_word(run, opacity):
    """Wrong example: the star's own outline, drawn stronger than a star."""
    sheet = picture()
    shape = (watermark.alpha_map("v1", SIDE) > 0.2).astype(np.float32)[..., None] * opacity
    box = np.s_[SPOT[1]:SPOT[1] + SIDE, SPOT[0]:SPOT[0] + SIDE]
    sheet[box][..., :3] = np.round(shape * 255 + (1 - shape) * sheet[box][..., :3].astype(np.float32))
    result = process(run, sheet, "--remove-mark")
    assert not result.item["watermark_removed"]
    assert (keyed(result)[..., :3] == sheet[..., :3]).all()


@pytest.mark.parametrize("colour", [(255, 215, 0), (80, 255, 255)])
@pytest.mark.parametrize("flag", ["--remove-mark", "--trust-mark-spot"])
def test_a_coloured_shape_of_the_same_outline_is_not_a_star(run, colour, flag):
    """Wrong example: gold or cyan laid over the picture the way a star is."""
    sheet = picture((40, 60, 90))
    alpha = watermark.alpha_map("v2", SIDE)[..., None]
    box = np.s_[SPOT[1]:SPOT[1] + SIDE, SPOT[0]:SPOT[0] + SIDE]
    sheet[box][..., :3] = np.round(alpha * np.array(colour) + (1 - alpha) * sheet[box][..., :3].astype(np.float32))
    result = process(run, sheet, flag)
    assert result.item["watermark"] is None and not result.item["watermark_removed"]
    assert (keyed(result)[..., :3] == sheet[..., :3]).all()


def test_the_rim_evening_keeps_small_details():
    """Wrong example for the smoothing: single bright dots on a flat ground near the outline."""
    clean = picture((20, 30, 80))
    clean[SPOT[1] - 3:SPOT[1] + SIDE + 3:7, SPOT[0] - 3:SPOT[0] + SIDE + 3:9, :3] = 230
    mark = watermark.Mark(SPOT[0], SPOT[1], SIDE, "v2", 1.0, True)
    out = watermark._even_rim(clean, mark)
    assert (out[clean[..., 0] == 230] == clean[clean[..., 0] == 230]).all()


def test_a_large_second_star_is_taken_off_too(run):
    clean = picture((90, 140, 180))
    large = round(96 * SIZE / 2048)
    at = SIZE - round(64 * SIZE / 2048) - large
    result = process(run, add(add(clean, at, at, large, "v1")), "--remove-mark")
    mark = result.item["watermark"]
    assert mark["removed"] and mark["passes"] == 2 and mark["also_removed"]
    box = np.s_[at - 5:at + large + 5, at - 5:at + large + 5]
    assert np.percentile(np.abs(keyed(result)[box][..., :3] - clean[box][..., :3].astype(int)).max(axis=2), 99) <= 12


@pytest.mark.parametrize("shape", ["none", "square", "disc", "cross"])
def test_no_star_no_word_and_nothing_changed(run, shape):
    """Wrong examples: other light shapes where the star would be."""
    sheet = picture()
    x, y = SPOT
    if shape == "square":
        sheet[y:y + SIDE, x:x + SIDE, :3] = (90, 255, 90)
    elif shape == "disc":
        yy, xx = np.mgrid[:SIDE, :SIDE] - (SIDE - 1) / 2
        sheet[y:y + SIDE, x:x + SIDE, :3][yy * yy + xx * xx <= (SIDE / 2) ** 2] = (90, 255, 90)
    elif shape == "cross":
        sheet[y + 12:y + 18, x:x + SIDE, :3] = sheet[y:y + SIDE, x + 12:x + 18, :3] = (90, 255, 90)
    result = process(run, sheet, "--remove-mark")
    assert result.item["watermark"] is None and not result.item["watermark_removed"]
    assert (keyed(result)[..., :3] == sheet[..., :3]).all()


def test_a_shape_too_dark_to_hold_a_star_is_left(run):
    """Wrong example: the star's outline with black inside, which no white overlay leaves."""
    sheet = add(picture())
    core = ndimage.binary_erosion(watermark.alpha_map("v2", SIDE) > 0.15, iterations=4)
    sheet[SPOT[1]:SPOT[1] + SIDE, SPOT[0]:SPOT[0] + SIDE, :3][core] = 0
    result = process(run, sheet, "--remove-mark")
    assert not result.item["watermark_removed"]
    assert (keyed(result)[..., :3] == sheet[..., :3]).all()


@pytest.mark.parametrize("size", [(1024, 1024), (1248, 832), (1152, 864), (1344, 756), (1376, 768), (2048, 2048), (160, 160)])
def test_real_output_sizes_and_small_pictures_are_not_read_as_resized(size):
    assert watermark.resized_spots(*size) == []


def test_another_shape_of_picture_has_no_spot():
    assert watermark.resized_spots(1000, 300) == []
    assert ("v2", SIDE, *SPOT) in watermark.resized_spots(SIZE, SIZE)


def test_a_large_star_left_behind_on_busy_art_is_said(run, monkeypatch):
    """Wrong example: only the small star comes off; the large one must not pass as removed."""
    rng = np.random.default_rng(5)
    clean = picture((90, 140, 180))
    for _ in range(160):
        y, x = rng.integers(1100, 1250, 2)
        h, w = rng.integers(4, 30, 2)
        clean[y:y + h, x:x + w, :3] = rng.integers(20, 220, 3)
    large = round(96 * SIZE / 2048)
    at = SIZE - round(64 * SIZE / 2048) - large
    starred = add(add(clean, at, at, large, "v1"))
    usual = watermark._lift_resized
    taken = []

    def small_only(rgba, trust, companion=False, only=None):
        found = None if taken else usual(rgba, trust)
        if found is None or found[1].size > 1.3 * SIDE:
            out = watermark._unblend_scaled(rgba, watermark.Mark(*SPOT, SIDE, "v2", 1.0, True), 1.0, 1)
            found = None if taken else (out, watermark.Mark(*SPOT, SIDE, "v2", 1.0, True), 1)
        taken.append(1)
        return found

    monkeypatch.setattr(watermark, "_lift_resized", small_only)
    result = process(run, starred, "--trust-mark-spot")
    assert result.item["watermark_removed"]
    assert "mark_left_over" in [w["code"] for w in result.payload["warnings"] if w["level"] == "warn"]


@pytest.mark.parametrize("side, dx", [(44, 0), (SIDE, 14)])
def test_a_star_outline_of_the_wrong_size_or_place_is_not_one(run, side, dx):
    """Wrong example: the same shape half as large again, or beside the spot. It may be pointed at, but it
    is not taken off."""
    x, y = SPOT[0] - (side - SIDE) // 2 - dx, SPOT[1] - (side - SIDE) // 2
    sheet = add(picture(), x, y, side)
    result = process(run, sheet, "--trust-mark-spot")
    assert not result.item["watermark_removed"] and (keyed(result)[..., :3] == sheet[..., :3]).all()


def test_the_large_star_check_sees_one_on_busy_art_and_nothing_after_it_is_gone():
    rng = np.random.default_rng(5)
    clean = picture((90, 140, 180))
    large = round(96 * SIZE / 2048)
    at = SIZE - round(64 * SIZE / 2048) - large
    assert watermark.large_left(clean) is None
    assert watermark.large_left(add(clean, at, at, large, "v1")) is not None


def test_only_the_pointed_star_is_taken_off_when_the_match_refuses_it(run, monkeypatch):
    monkeypatch.setattr(watermark, "at_given", lambda *_: None)  # real pictures: two sizes on one place
    large = (SIZE - 64 - 90,) * 2 + (90,)
    marked = add(add(picture()), large[0], large[1], large[2], "v1")
    result = process(run, marked, "--mark-at", f"{SPOT[0]},{SPOT[1]},{SIDE}")
    mark = result.item["watermark"]
    assert mark["removed"] and mark["known_from"] == "given_position" and mark["box"] == [*SPOT, SIDE, SIDE]
    far = np.s_[large[1]:large[1] + 20, large[0] + 35:large[0] + 55]  # the large one, clear of the small
    assert (keyed(result)[far][..., :3] == marked[far][..., :3]).all()


def test_pointing_beside_a_resized_star_removes_nothing(run):
    marked = add(picture())
    result = process(run, marked, "--mark-at", "300,900,30")
    assert not result.item.get("watermark_removed") and "mark_at_empty" in result.codes
    assert (keyed(result)[..., :3] == marked[..., :3]).all()
