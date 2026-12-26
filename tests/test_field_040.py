"""Criteria 80-82: a faint match at the measured star spot, removing it on the user's word, and
leftover key colour below the strong level.

Synthetic pictures only; every check has an input that is wrong on purpose."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang import watermark

SPOT = (1008, 720, 48)  # the measured spot of 1152x864


def busy(seed=None):
    """A 1152x864 sheet whose art under the star spot is busy enough to hide the star from the score."""
    image = Image.new("RGB", (1152, 864), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.rectangle([200, 100, 1100, 800], fill=(120, 80, 50))
    if seed is not None:
        random = np.random.default_rng(seed)
        for y in range(696, 792, 8):
            for x in range(984, 1080, 8):
                draw.rectangle([x, y, x + 7, y + 7], fill=tuple(int(v) for v in random.integers(30, 220, 3)))
    return image


def score(image):
    rgba = np.array(image.convert("RGBA"))
    mark = watermark.measured(rgba)
    return None if mark is None else (mark.score, watermark.comes_off(rgba, mark))


@pytest.fixture(scope="module")
def hidden():
    """(unmarked, marked) where the star scores below the threshold but still lifts off."""
    for seed in range(400):
        clean = busy(seed)
        marked, _ = synth.add_mark(clean, "v2", SPOT[2], SPOT[0], SPOT[1])
        found = score(marked)
        if found and found[0] < 0.30 and found[1] and watermark.find(np.array(marked.convert("RGBA"))) is None:
            return clean, marked
    raise AssertionError("no hidden star among the seeds")


def keyed(result):
    return np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA")).astype(int)


def test_a_faint_match_at_the_measured_spot_is_said_and_left(run, hidden):
    result = run(hidden[1], "--grid", "1x1", "--remove-mark")
    note = next(w for w in result.payload["warnings"] if w["code"] == "mark_possible")
    assert note["level"] == "note" and result.item["watermark_removed"] is False
    assert result.item["watermark_candidate"]["box"] == [1008, 720, 48, 48]


def test_trusting_the_spot_removes_it_and_restores_the_art(run, hidden):
    clean, marked = hidden
    result = run(marked, "--grid", "1x1", "--trust-mark-spot", "--keyed-png")
    assert result.item["watermark_removed"] and result.item["watermark"]["known_from"] == "measured_spot"
    want = keyed(run(clean, "--grid", "1x1", "--keyed-png"))
    assert np.abs(keyed(result) - want)[720:768, 1008:1056].max() <= 3  # blend rounding


@pytest.mark.parametrize("image", [busy(), busy(3)])
def test_trusting_the_spot_leaves_an_unmarked_picture_alone(run, image):
    result = run(image, "--grid", "1x1", "--trust-mark-spot", "--keyed-png")
    assert not result.item["watermark_removed"] and "mark_possible" not in result.codes
    assert (keyed(result) == keyed(run(image, "--grid", "1x1", "--keyed-png"))).all()


def test_trusting_the_spot_takes_two_stacked_stars(run):
    clean = busy()
    once, _ = synth.add_mark(clean, "v2", 48, 1008, 720)
    twice, _ = synth.add_mark(once, "v2", 48, 1008, 720)
    result = run(twice, "--grid", "1x1", "--trust-mark-spot")
    assert result.item["watermark"]["passes"] == 2


def test_trusting_the_spot_on_another_size_says_so_and_changes_nothing_else(run):
    image = Image.new("RGB", (1024, 1024), synth.MAGENTA)
    ImageDraw.Draw(image).rectangle([200, 200, 800, 800], fill=(120, 80, 50))
    result = run(image, "--grid", "1x1", "--trust-mark-spot")
    assert "mark_spot_unknown" in result.codes and not result.item["watermark_removed"]


def _tinted(colour, seed=False):
    image = Image.new("RGB", (256, 256), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 40, 200, 200], fill=(120, 80, 50))
    draw.rectangle([100, 100, 119, 119], fill=colour)
    return image


def test_leftover_between_the_levels_is_listed_and_said_after_cleaning(run):
    image = _tinted((140, 80, 140))  # magenta by 60
    plain = run(image, "--grid", "1x1")
    assert plain.item["key_leftover_soft"]["pixels"] == 400 and plain.item.get("key_leftover") is None
    assert "key_leftover_soft" not in plain.codes  # nobody asked for cleaning
    cleaned = run(image, "--grid", "1x1", "--clean-gaps")
    note = next(w for w in cleaned.payload["warnings"] if w["code"] == "key_leftover_soft")
    assert note["level"] == "note" and note["value"] == {"pixels": 400, "count": 1}


def test_tint_below_the_soft_level_is_not_listed(run):
    result = run(_tinted((110, 80, 110)), "--grid", "1x1", "--clean-gaps")  # magenta by 30
    assert "key_leftover_soft" not in result.item and "key_leftover_soft" not in result.codes
