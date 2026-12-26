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
    assert note["value"]["box"] == [1008, 720, 48, 48]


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


def plate(colour=(200, 190, 180)):
    """Light art over the whole spot: it could hold a star, but no outline lifts off."""
    image = busy()
    ImageDraw.Draw(image).rectangle([980, 690, 1090, 790], fill=colour)
    return image


def test_light_art_with_no_outline_is_not_burnt_and_the_empty_spot_is_said(run):
    image = plate()
    assert score(image) is not None and not score(image)[1]  # the outline check is what protects it
    result = run(image, "--grid", "1x1", "--trust-mark-spot", "--keyed-png")
    assert not result.item["watermark_removed"] and "mark_spot_empty" in result.codes
    assert (keyed(result) == keyed(run(image, "--grid", "1x1", "--keyed-png"))).all()


def test_one_star_on_star_like_art_is_taken_off_once(run):
    clean = plate((170, 150, 130))
    ImageDraw.Draw(clean).ellipse([1024, 736, 1040, 752], fill=(230, 210, 190))
    marked, _ = synth.add_mark(clean, "v2", 48, 1008, 720)
    result = run(marked, "--grid", "1x1", "--trust-mark-spot", "--keyed-png")
    assert result.item["watermark"]["passes"] == 1
    want = keyed(run(clean, "--grid", "1x1", "--keyed-png"))
    assert np.abs(keyed(result) - want)[720:768, 1008:1056].max() <= 3


def test_a_clear_star_is_not_pushed_to_the_riskier_option(run):
    marked, _ = synth.add_mark(busy(), "v2", 48, 1008, 720)
    found = next(w for w in run(marked, "--grid", "1x1").payload["warnings"] if w["code"] == "gemini_mark")
    assert "--trust-mark-spot" not in found["next_action"]


def test_turning_removal_off_and_trusting_the_spot_is_refused(run):
    with pytest.raises(SystemExit) as stop:
        run(busy(), "--remove-watermark", "off", "--trust-mark-spot")
    assert stop.value.code == 2


def test_strong_leftover_is_not_counted_as_soft_and_a_seed_also_asks_for_the_note(run, tmp_path):
    image = _tinted((170, 70, 170))  # magenta by 100: the strong level
    assert "key_leftover_soft" not in run(image, "--grid", "1x1", "--clean-gaps").item
    soft = _tinted((140, 80, 140))
    ImageDraw.Draw(soft).rectangle([150, 150, 159, 159], fill=synth.MAGENTA)
    override = tmp_path / "m.json"
    override.write_text('{"extra_seeds": [[155, 155]]}')
    result = run(soft, "--grid", "1x1", "--mask-override", str(override))
    assert "key_leftover_soft" in result.codes
