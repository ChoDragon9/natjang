"""Criteria 83-84: a star that grey matching misses on a bright coloured ground, found where a star
is expected by weighing the colours, and removing one the user points at. Synthetic pictures only."""

import numpy as np
import pytest
from PIL import Image
from scipy import ndimage

from natjang import watermark
from natjang.cli import main

SPOT = (1143, 583, 48)  # an expected spot of 1280x720, a size whose spot was never measured
CREAM = (246, 232, 190)


def ground(colour, width=1280, height=720, lines=True, seed=3):
    """A coloured plate with darker strokes of the same hue."""
    rng = np.random.default_rng(seed)
    rgb = np.zeros((height, width, 3), np.float32) + colour
    if lines:
        shade = np.ones((height, width), np.float32)
        yy, xx = np.mgrid[0:height, 0:width]
        for slope, step in ((1.0, 37), (-0.6, 53)):
            shade[((yy + slope * xx) % step) < 3] = 0.6
        rgb *= ndimage.gaussian_filter(shade, 0.7)[..., None]
    rgb += rng.standard_normal((height, width, 1)) * 1.5
    return np.dstack([np.clip(np.round(rgb), 0, 255).astype(np.uint8), np.full((height, width), 255, np.uint8)])


def star(rgba, x, y, size, profile="v2"):
    alpha = watermark.alpha_map(profile, size)[..., None]
    out = rgba.copy()
    patch = out[y:y + size, x:x + size, :3].astype(np.float32)
    out[y:y + size, x:x + size, :3] = np.clip(np.round(alpha * 255 + (1 - alpha) * patch), 0, 255)
    return out


@pytest.fixture
def cream():
    clean = ground(CREAM)
    marked = star(clean, *SPOT)
    assert watermark.find(marked) is None  # grey matching really misses it
    return clean, marked


def keyed(result):
    return np.asarray(Image.open(result.out / "sheet_keyed.png").convert("RGB"), np.int16)


def process(run, rgba, *extra):
    return run(Image.fromarray(rgba), "--parts", "--keyed-png-only", "--key", "transparent", *extra)


def test_a_star_grey_misses_is_said_by_colour_and_left(run, cream):
    result = process(run, cream[1], "--remove-mark")
    note = next(w for w in result.payload["warnings"] if w["code"] == "mark_possible")
    assert note["value"]["box"] == [1143, 583, 48, 48] and "--mark-at 1143,583,48" in note["next_action"]
    assert not result.item["watermark_removed"] and "gemini_mark" not in result.codes


@pytest.mark.parametrize("colour", [CREAM, (250, 235, 180), (170, 205, 250), (255, 0, 255)])
@pytest.mark.parametrize("lines", [False, True])
def test_no_star_is_seen_on_unmarked_grounds(colour, lines):
    assert watermark.find_colour(ground(colour, lines=lines)) is None


def test_a_solid_white_shape_at_the_spot_is_not_taken_for_a_star():
    art = ground(CREAM, lines=False)
    x, y, size = SPOT
    art[y:y + size, x:x + size, :3][watermark.alpha_map("v2", size) > 0.15] = 255
    assert watermark.find_colour(art) is None


def test_the_star_the_user_points_at_is_removed(run):
    """A resized picture: the star is 32 px and nowhere near a spot the size would give."""
    clean = ground((200, 150, 100), 1024, 512)
    marked = star(clean, 812, 377, 32)
    result = process(run, marked, "--mark-at", "812,377,32")
    assert result.item["watermark_removed"] and result.item["watermark"]["known_from"] == "given_position"
    after = keyed(result)[377:409, 812:844]
    assert np.abs(after - clean[377:409, 812:844, :3].astype(np.int16)).max() <= 2


@pytest.mark.parametrize("where", ["200,200,32", "990,480,32", "5000,5000,48"])
def test_pointing_where_there_is_no_star_changes_nothing(run, where):
    marked = star(ground((200, 150, 100), 1024, 512), 812, 377, 32)
    result = process(run, marked, "--mark-at", where)
    assert not result.item["watermark_removed"] and "mark_at_empty" in result.codes
    after = keyed(result)
    assert np.array_equal(after, marked[..., :3])


@pytest.mark.parametrize("extra", [("--mark-at", "1,2"), ("--mark-at", "1,2,8"), ("--mark-at", "-1,2,32"),
                                   ("--mark-at", "1,2,32", "--remove-watermark", "off")])
def test_a_bad_position_is_refused(run, extra):
    with pytest.raises(SystemExit) as stop:
        process(run, ground(CREAM, 320, 200), *extra)
    assert stop.value.code == 2


def disc(rgba, x, y, size, strength):
    """A pale soft glow the size of a star: art, not a mark."""
    yy, xx = np.mgrid[0:size, 0:size]
    glow = np.clip(1 - np.hypot(xx - size / 2 + 0.5, yy - size / 2 + 0.5) / (size / 2), 0, 1) * strength
    out = rgba.copy()
    patch = out[y:y + size, x:x + size, :3].astype(np.float32)
    out[y:y + size, x:x + size, :3] = np.round(glow[..., None] * 255 + (1 - glow[..., None]) * patch)
    return out


def test_trusting_the_spot_does_not_act_on_a_colour_match(run, cream):
    """--trust-mark-spot stays what it was: measured sizes, grey outline. Colour only points."""
    result = process(run, cream[1], "--trust-mark-spot")
    assert not result.item["watermark_removed"] and {"mark_spot_unknown", "mark_possible"} <= result.codes
    assert np.array_equal(keyed(result), cream[1][..., :3])


@pytest.mark.parametrize("given", ["1143,583,48", "1146,579,52", "1139,587,44"])
def test_a_position_given_a_few_pixels_off_still_hits_the_star(run, cream, given):
    clean, marked = cream
    result = process(run, marked, "--mark-at", given)
    assert result.item["watermark"]["box"] == [1143, 583, 48, 48]
    assert np.abs(keyed(result) - clean[..., :3].astype(np.int16)).max() <= 2


def shape_at_spot(strength):
    """The star's own outline painted as art at another strength than a mark has."""
    art = ground(CREAM, lines=False)
    x, y, size = SPOT
    alpha = watermark.alpha_map("v2", size)[..., None] * strength
    patch = art[y:y + size, x:x + size, :3].astype(np.float32)
    art[y:y + size, x:x + size, :3] = np.clip(np.round(alpha * 255 + (1 - alpha) * patch), 0, 255)
    return art


def test_a_star_shape_much_fainter_than_a_mark_is_not_taken():
    """Taking a whole star off it would leave a dark one: the match turns negative."""
    art = shape_at_spot(0.3)
    assert watermark.find_colour(art) is None and watermark.at_given(art, *SPOT) is None


def test_a_solid_white_shape_pointed_at_is_left():
    art = ground(CREAM, lines=False)
    x, y, size = SPOT
    art[y:y + size, x:x + size, :3][watermark.alpha_map("v2", size) > 0.15] = 255
    assert watermark.at_given(art, *SPOT) is None


def test_a_bright_shape_on_ground_too_dark_to_hold_a_star_is_not_taken():
    art = ground((20, 20, 20), lines=False)
    x, y, size = SPOT
    art[y:y + size, x:x + size, :3] += (watermark.alpha_map("v2", size) * 110).astype(np.uint8)[..., None]
    assert watermark.find_colour(art) is None and watermark.at_given(art, *SPOT) is None


def test_a_weak_resemblance_is_neither_said_nor_removed():
    """Colour noise over a star leaves a match under 0.6, then under 0.35."""
    rng = np.random.default_rng(5)
    scores = []
    for sigma in (12, 25, 90):
        art = star(ground(CREAM, lines=False), *SPOT).astype(np.float32)
        art[..., :3] += rng.standard_normal((720, 1280, 3)) * sigma
        art = np.clip(art, 0, 255).astype(np.uint8)
        art[..., 3] = 255
        score = watermark.colour_score(art, watermark.Mark(SPOT[0], SPOT[1], SPOT[2], "v2", 0, True))
        scores.append(score)
        given = watermark.at_given(art, *SPOT)
        assert given is None or given.score >= 0.6  # a box close by may match better than this one
        if score < 0.6:
            assert watermark.find_colour(art) is None
        if score < 0.35:
            assert given is None
    assert any(0.35 <= s < 0.6 for s in scores) and scores[-1] < 0.35, scores


def test_two_stacked_stars_pointed_at_come_off_with_the_newer_look(run):
    clean = ground((200, 150, 100), 1024, 512)
    marked = star(star(clean, 812, 377, 32), 812, 377, 32)
    result = process(run, marked, "--mark-at", "812,377,32")
    assert result.item["watermark"]["profile"] == "v2" and result.item["watermark"]["passes"] == 2
    assert np.abs(keyed(result) - clean[..., :3].astype(np.int16)).max() <= 3


def test_pointing_at_a_second_star_keeps_the_first_one_dealt_with(run):
    clean = ground((90, 110, 140))
    marked = star(star(clean, *SPOT), 300, 200, 40)
    result = process(run, marked, "--mark-at", "300,200,40")
    assert result.item["watermark"]["also_removed"] == [300, 200, 40, 40] and "mark_at_removed" in result.codes
    assert result.item["watermark_removed"]
    assert np.abs(keyed(result) - clean[..., :3].astype(np.int16)).max() <= 2


def test_one_position_for_several_pictures_is_refused(tmp_path, capsys):
    folder = tmp_path / "many"
    folder.mkdir()
    for name in ("a.png", "b.png"):
        Image.fromarray(ground(CREAM, 320, 200)).save(folder / name)
    code = main(["process", str(folder), "--out-dir", str(tmp_path / "out"), "--parts", "--key", "transparent",
                 "--mark-at", "1,2,32", "--json"])
    assert code != 0 and "mark_at_many_inputs" in capsys.readouterr().out


def test_a_match_on_pixels_too_dark_to_hold_a_star_is_not_taken():
    """Black strokes across a star shape: it matches and comes off clean, yet a star cannot have left
    those pixels black, so what is there was drawn and is not to be touched."""
    art = star(ground((200, 150, 100), lines=False), *SPOT)
    x, y, size = SPOT
    for k in range(0, size, 8):
        art[y:y + size, x + k:x + k + 2, :3] = 0
    mark = watermark.Mark(x, y, size, "v2", 0, True)
    assert watermark.colour_score(art, mark) > 0.6 and not watermark.carries(art, mark)
    assert watermark.find_colour(art) is None and watermark.at_given(art, x, y, size) is None


@pytest.mark.parametrize("colour", [(90, 110, 140), (200, 150, 100)])
def test_a_star_of_another_size_near_the_expected_spot_comes_off_whole(run, colour):
    """A resized picture: 45 px where a 48 px star is listed. Taken off at 48 it would leave a rim."""
    clean = ground(colour)
    marked = star(clean, 1143, 583, 45)
    result = run(Image.fromarray(marked), "--parts", "--keyed-png-only", "--key", "transparent", "--remove-mark")
    assert result.item["watermark"]["box"] == [1143, 583, 45, 45]
    assert np.abs(keyed(result) - clean[..., :3].astype(np.int16)).max() <= 2


def test_a_see_through_picture_does_not_say_the_star_was_left_when_it_was_not(run):
    """Colour weights need opaque pixels, so --mark-at cannot read this one; the grey match removes the
    star anyway and no note may claim the place was left alone."""
    marked = star(ground((90, 110, 140)), *SPOT)
    marked[..., 3] = 249
    result = process(run, marked, "--mark-at", "1143,583,48")
    assert result.item["watermark_removed"] and "mark_at_empty" not in result.codes


def test_a_listed_size_is_not_moved_for_a_pixel_or_two(run):
    """Art under a star can pull the best match a little smaller. Near the listed size the listed one is
    kept; a clearly different size (a resized picture) is followed."""
    for drawn, taken in ((46, 48), (45, 45)):
        marked = star(ground((90, 110, 140)), 1143, 583, drawn)
        result = run(Image.fromarray(marked), "--parts", "--keyed-png-only", "--key", "transparent",
                     "--remove-mark")
        assert result.item["watermark"]["box"][2] == taken


def test_a_box_that_leaves_more_behind_does_not_replace_the_one_given():
    marked = star(ground((90, 110, 140)), *SPOT)
    right = watermark.Mark(*SPOT, "v2", 0, True)
    wrong = watermark.Mark(1146, 586, 44, "v2", 0, True)
    assert watermark._calmer(marked, right, wrong).box == right.box
    assert watermark._calmer(marked, wrong, right).box == right.box
