"""A star that moved with its cell: cells keyed and lined up again after the download leave the star a
few pixels from its measured spot, cut to the figure. Synthetic sheets only."""

import numpy as np
import pytest
from PIL import Image
from scipy import ndimage

import synth
from natjang import limits, watermark

SIZE = (1152, 864)
SPOT = (1008, 720)


def figure(seed, key=synth.GREEN, patches=(6, 14), wide=190):
    """A sheet with one blocky, outlined figure around the last cell's spot."""
    rng = np.random.default_rng(seed)
    sheet = np.zeros((SIZE[1], SIZE[0], 4), np.uint8)
    sheet[..., :3], sheet[..., 3] = key, 255
    top, left, high = 650, 940, 200
    art = np.zeros((high, wide, 3), np.float32) + rng.integers(50, 190, 3)
    for _ in range(int(rng.integers(*patches))):
        y, x = rng.integers(0, high - 30), rng.integers(0, wide - 30)
        h, w = rng.integers(16, 70, 2)
        art[y:y + h, x:x + w] = rng.integers(30, 215, 3)
        art[y:y + 2, x:x + w] = art[y:y + h, x:x + 2] = (40, 20, 20)
    yy, xx = np.mgrid[:high, :wide]
    body = ((yy - high / 2) / (high / 2)) ** 2 + ((xx - wide / 2) / (wide / 2)) ** 2 <= 1
    sheet[top:top + high, left:left + wide, :3][body] = np.clip(art[body], 0, 255)
    return sheet


def moved(clean, dx, dy, refill=True):
    """Add the star at the spot plus (dx, dy), then fill the background with the key again."""
    x, y = SPOT[0] + dx, SPOT[1] + dy
    alpha = watermark.alpha_map("v2", 48)[..., None]
    out = clean.copy()
    patch = out[y:y + 48, x:x + 48, :3].astype(np.float32)
    out[y:y + 48, x:x + 48, :3] = np.clip(np.round(alpha * 255 + (1 - alpha) * patch), 0, 255)
    if refill:
        background = (clean[..., :3] == clean[0, 0, :3]).all(axis=2)
        out[background] = clean[background]
    return out


def process(run, rgba, *extra, name="sheet.png"):
    return run(Image.fromarray(rgba), "--grid", "1x1", "--keyed-png", *extra, name=name)


def mark_warnings(result):
    return [w for w in result.payload["warnings"] if w["code"].startswith("gemini_mark") and w["level"] == "warn"]


def patch_error(result, clean, dx, dy):
    keyed = np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA")).astype(int)
    box = np.s_[SPOT[1] + dy:SPOT[1] + dy + 48, SPOT[0] + dx:SPOT[0] + dx + 48]
    solid = ndimage.binary_erosion((clean[box][..., :3] != clean[0, 0, :3]).any(axis=2), iterations=2)
    return np.abs(keyed[box][..., :3] - clean[box][..., :3].astype(int)).max(axis=2)[solid]


@pytest.mark.parametrize("seed, dx, dy, key", [(1, 0, 1, synth.GREEN), (2, 15, -7, synth.MAGENTA),
                                              (3, -18, -5, synth.GREEN)])
def test_a_moved_star_is_found_where_it_is_and_taken_off(run, seed, dx, dy, key):
    clean = figure(seed, key)
    result = process(run, moved(clean, dx, dy), "--trust-mark-spot")
    mark = result.item["watermark"]
    assert mark["removed"] and mark["known_from"] == "outline_search" and mark["moved_by"] == [dx, dy]
    assert mark["box"] == [SPOT[0] + dx, SPOT[1] + dy, 48, 48] and mark["passes"] == 1
    assert [w["code"] for w in mark_warnings(result)] == ["gemini_mark_removed"] and result.code == 3
    error = patch_error(result, clean, dx, dy)
    assert np.percentile(error, 99) <= 4 and error.max() <= limits_ring()


def limits_ring():
    from natjang import limits

    return int(limits.MARK_RING_STEP.value)


def test_a_star_cut_to_the_figure_at_the_spot_itself_is_handled_as_cut(run):
    clean = figure(4, synth.MAGENTA, wide=100)  # the figure ends inside the star's box
    result = process(run, moved(clean, 0, 0), "--trust-mark-spot")
    mark = result.item["watermark"]
    assert mark["removed"] and mark["known_from"] == "outline_search" and mark["moved_by"] == [0, 0]
    assert patch_error(result, clean, 0, 0).max() <= limits_ring()


def test_a_star_wholly_on_the_art_at_the_spot_goes_the_usual_way(run):
    clean = figure(4, synth.MAGENTA)
    result = process(run, moved(clean, 0, 0), "--trust-mark-spot")
    assert result.item["watermark"]["known_from"] == "measured_spot" and result.item["watermark_removed"]


@pytest.mark.parametrize("extra", [(), ("--remove-mark",)])
def test_without_the_users_word_a_moved_star_is_said_and_left(run, extra):
    clean = figure(2)
    marked = moved(clean, 9, 1)
    result = process(run, marked, *extra)
    assert result.code == 3 and not result.item.get("watermark_removed")
    assert any(w["value"].get("moved_by") == [9, 1] for w in mark_warnings(result) if isinstance(w.get("value"), dict))
    assert patch_error(result, marked, 9, 1).max() == 0


@pytest.mark.parametrize("seed", range(12))
def test_figures_without_a_star_are_not_taken_to_have_one(seed):
    """Wrong examples: busy blocky art, key background, nothing added."""
    for key in (synth.GREEN, synth.MAGENTA):
        assert watermark.find_moved(figure(seed, key, (20, 40)), np.array(key, np.float32)) is None


@pytest.mark.parametrize("shape", ["square", "disc", "cross"])
def test_another_bright_shape_is_not_taken_for_a_star(run, shape):
    clean = figure(5)
    yy, xx = np.mgrid[:48, :48] - 23.5
    mask = {"square": np.maximum(abs(yy), abs(xx)) < 16, "disc": np.hypot(yy, xx) < 18,
            "cross": np.minimum(abs(yy), abs(xx)) < 5}[shape]
    out = clean.copy()
    patch = out[725:773, 1000:1048, :3].astype(np.float32)
    out[725:773, 1000:1048, :3] = np.where(mask[..., None], np.round(patch * 0.66 + 85), patch)
    assert watermark.find_moved(out, np.array(synth.GREEN, np.float32)) is None


def test_two_places_that_look_alike_are_not_guessed_between():
    """Wrong example: two stars, neither clearly the one."""
    twice = moved(moved(figure(6), -26, -22), 24, 20)
    assert watermark.find_moved(twice, np.array(synth.GREEN, np.float32)) is None


def test_only_a_measured_size_is_searched():
    marked = moved(figure(2), 9, 1)[:, :1150]
    assert watermark.find_moved(marked, np.array(synth.GREEN, np.float32)) is None


def test_the_users_place_wins_over_the_search(run):
    clean = figure(3)
    result = process(run, moved(clean, -18, -5), "--mark-at", "990,715,48")
    assert result.item["watermark"]["known_from"] == "given_position"


@pytest.mark.parametrize("seed, dx, dy", [(1, 9, 1), (2, -13, -6), (3, 0, 1), (8, 14, -7)])
def test_two_stars_carried_together_are_both_taken_off_where_they_are(run, seed, dx, dy):
    clean = figure(seed, synth.MAGENTA)
    result = process(run, moved(moved(clean, dx, dy, refill=False), dx, dy), "--trust-mark-spot")
    mark = result.item["watermark"]
    assert mark["removed"] and mark["moved_by"] == [dx, dy] and mark["passes"] == 2
    assert np.percentile(patch_error(result, clean, dx, dy), 99) <= 6


def test_a_clear_star_on_its_spot_outranks_a_find_elsewhere(run, monkeypatch):
    """Wrong example: the real star sits on the key background, where the search does not look, and a
    second star shape shows on art up and left of it."""
    clean = figure(9)
    clean[696:800, 1004:1070, :3] = synth.GREEN  # nothing under the star on the spot
    clean[668:730, 960:1004, :3] = (120, 40, 60)
    marked = moved(moved(clean, 0, 0, refill=False), -30, -26, refill=False)
    found = watermark.find_moved(marked, np.array(synth.GREEN, np.float32))
    assert (found.x, found.y) == (SPOT[0] - 30, SPOT[1] - 26)  # the search alone takes the other one
    result = process(run, marked, "--trust-mark-spot")
    assert result.item["watermark"]["known_from"] != "outline_search"
    assert result.item["watermark"]["box"] == [*SPOT, 48, 48] and result.item["watermark_removed"]


def test_a_shape_with_black_inside_is_not_a_star():
    """Wrong example: the outline of a star, but pixels no white overlay could leave that dark."""
    sheet = moved(figure(1), 0, 1)
    key = np.array(synth.GREEN, np.float32)
    assert watermark.find_moved(sheet, key) is not None
    alpha = watermark.alpha_map("v2", 48)
    patch = sheet[SPOT[1] + 1:SPOT[1] + 49, SPOT[0]:SPOT[0] + 48]
    rows, columns = np.nonzero(alpha > 0.15)
    patch[rows[::6], columns[::6], :3] = 0  # one in six, over the one in ten allowed
    assert watermark.find_moved(sheet, key) is None


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_weaker_shape_that_would_leave_a_dark_outline_is_not_a_star(seed):
    """Wrong example: the star's shape at a little over half its strength, so taking the real star's
    worth off it would dig the outline into the art."""
    clean = figure(seed)
    sheet = clean.copy()
    weak = watermark.alpha_map("v2", 48)[..., None] * 0.55
    box = np.s_[SPOT[1] + 1:SPOT[1] + 49, SPOT[0]:SPOT[0] + 48]
    sheet[box][..., :3] = np.round(weak * 255 + (1 - weak) * sheet[box][..., :3].astype(np.float32))
    background = (clean[..., :3] == clean[0, 0, :3]).all(axis=2)
    sheet[background] = clean[background]
    assert watermark.find_moved(sheet, np.array(synth.GREEN, np.float32)) is None


def test_a_sliver_of_art_under_the_outline_is_not_enough_to_name_a_place():
    clean = figure(1)
    strip = clean[700:800, 1008:1016].copy()
    clean[660:860, 990:1110] = (*synth.GREEN, 255)
    clean[700:800, 1008:1016] = strip
    clean[700:800, 1008:1016, :3] = (90, 60, 120)
    assert watermark.find_moved(moved(clean, 0, 1), np.array(synth.GREEN, np.float32)) is None


def test_fine_texture_beside_the_outline_is_not_smoothed_away():
    clean = figure(4)
    yy, xx = np.mgrid[:SIZE[1], :SIZE[0]]
    art = (clean[..., :3] != synth.GREEN).any(axis=2)
    clean[..., :3][art] = np.where(((yy + xx) % 2 == 0)[art][:, None], (90, 110, 130), (110, 130, 150))
    marked = moved(clean, 0, 1)
    mark = watermark.Mark(SPOT[0], SPOT[1] + 1, 48, "v2", 1.0, False)
    out = watermark.unblend_art(marked, mark, np.array(synth.GREEN, np.float32))
    box = np.s_[mark.y:mark.y + 48, mark.x:mark.x + 48]
    solid = ndimage.binary_erosion(art[box], iterations=2)
    assert np.abs(out[box][..., :3].astype(int) - clean[box][..., :3].astype(int))[solid].max() <= 4


def test_nothing_is_searched_for_when_the_user_names_the_place(run, monkeypatch):
    def never(*_):
        raise AssertionError("searched")

    monkeypatch.setattr(watermark, "find_moved", never)
    result = process(run, moved(figure(2), 5, 3), "--remove-mark", "--mark-at", f"{SPOT[0] + 5},{SPOT[1] + 3},48")
    assert result.item["watermark"]["known_from"] != "outline_search"


def test_the_measured_spot_keeps_a_near_tie(run, monkeypatch):
    """Wrong example: a neighbouring place leaves hardly fewer edges than the spot; an untouched
    original must not be read a pixel off."""
    sheet = moved(figure(1), 0, 1)
    key = np.array(synth.GREEN, np.float32)
    assert watermark.find_moved(sheet, key).y == SPOT[1] + 1
    monkeypatch.setattr(limits, "MARK_SPOT_TIE", limits.Limit(9.0, "measured", "test"))
    assert watermark.find_moved(sheet, key).y == SPOT[1]


def test_a_pointed_star_the_match_cannot_take_is_taken_off_by_its_outline(run):
    """Cut to a narrow figure: the look-alike match refuses the box, the outline search takes it."""
    clean = figure(1, synth.MAGENTA, wide=100)
    marked = moved(clean, -20, 4)
    box = (SPOT[0] - 20, SPOT[1] + 4, 48)
    assert watermark.at_given(marked, *box) is None
    result = process(run, marked, "--mark-at", ",".join(map(str, box)))
    mark = result.item["watermark"]
    assert mark["removed"] and mark["known_from"] == "given_position" and "mark_at_empty" not in result.codes
    assert patch_error(result, clean, -20, 4).max() <= limits_ring()


def test_pointing_beside_a_moved_star_removes_nothing(run):
    marked = moved(figure(1, synth.MAGENTA, wide=100), -20, 4)
    result = process(run, marked, "--mark-at", "700,300,48")
    assert "mark_at_empty" in result.codes and not result.item.get("watermark_removed")
    keyed = np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA"))
    art = keyed[..., 3] == 255
    assert np.array_equal(keyed[art][:, :3], marked[art][:, :3])
