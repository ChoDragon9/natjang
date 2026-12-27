"""A scrap of a star left on the figure after its cell was moved and the background refilled, found by
comparing the frame with the sheet's other frames. Synthetic sheets only."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang import limits, siblings, watermark

CELL, COLS, ROWS = 288, 4, 3
HOME = (3 * CELL, 2 * CELL)  # the cell that holds the measured spot
SPOT = (144, 144)  # the spot in it


def frame(key, seed=1, lean=0, blink=False, arm=0):
    """One figure: outlined body, head, an arm out to the right and a thin rod."""
    image = Image.new("RGB", (CELL, CELL), key)
    draw = ImageDraw.Draw(image)
    line = (50, 25, 25)
    draw.rectangle((70 + lean, 120, 160 + lean, 250), fill=(60, 95, 150), outline=line, width=3)
    draw.rectangle((80 + lean, 185, 150 + lean, 196), fill=(105, 65, 35))
    draw.ellipse((60 + lean, 30, 170 + lean, 130), fill=(235, 180, 135), outline=line, width=3)
    for x in (100, 135):
        draw.rectangle((x + lean, 75, x + 8 + lean, 78 if blink else 92), fill=line)
    draw.rectangle((160 + lean, 150 + arm, 225 + lean, 176 + arm), fill=(190, 60, 40), outline=line, width=3)
    draw.line((200, 60, 176, 150), fill=(150, 95, 45), width=7)
    pixels = np.asarray(image).astype(np.float32)
    art = (pixels != np.array(key)).any(axis=2)
    noise = np.random.default_rng(seed).normal(0, 3, pixels.shape)  # an AI never draws two frames alike
    pixels[art] = np.clip(pixels + noise, 0, 255)[art]
    return np.round(pixels).astype(np.uint8)


def sheet(key=synth.GREEN, last=None):
    """Twelve frames that breathe a little; frame 5 blinks."""
    frames = [frame(key, seed, lean=(0, 1, 2, 1)[seed % 4], blink=seed == 5) for seed in range(12)]
    if last is not None:
        frames[11] = last
    out = np.full((ROWS * CELL, COLS * CELL, 4), 255, np.uint8)
    for i, one in enumerate(frames):
        y, x = i // COLS * CELL, i % COLS * CELL
        out[y:y + CELL, x:x + CELL, :3] = one
    return out


def overlay(rgba, x, y, alpha, colour=(255, 255, 255), cell=HOME):
    """Blend a shape over one cell's art at (x, y) in the cell; the background stays as filled again."""
    out = rgba.copy()
    high, wide = alpha.shape
    box = np.s_[cell[1] + y:cell[1] + y + high, cell[0] + x:cell[0] + x + wide]
    patch = out[box][..., :3].astype(np.float32)
    art = (out[box][..., :3] != rgba[0, 0, :3]).any(axis=2)
    blended = np.round(alpha[..., None] * np.array(colour, np.float32) + (1 - alpha[..., None]) * patch)
    out[box][..., :3][art] = np.clip(blended, 0, 255)[art]
    return out


STAR = watermark.alpha_map("v2", 48)


def process(run, rgba, *extra, grid=("--grid", "4x3")):
    return run(Image.fromarray(rgba), *grid, "--motion", "idle", "--keyed-png", *extra)


def keyed(result):
    return np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA")).astype(int)


def star_warnings(result):
    return [w["code"] for w in result.payload["warnings"] if w["code"].startswith("gemini_mark") and w["level"] == "warn"]


# (dx, dy) from the measured spot: how far real cells were moved
PLACES = [(57, 0), (40, 4), (62, 1)]


@pytest.mark.parametrize("dx, dy, key", [(*place, synth.GREEN) for place in PLACES] + [(57, 0, synth.MAGENTA)])
def test_a_scrap_of_a_moved_star_is_found_and_taken_off(run, dx, dy, key):
    clean = sheet(key)
    marked = overlay(clean, SPOT[0] + dx, SPOT[1] + dy, STAR)
    found = siblings.find(marked, COLS, ROWS, np.array(key, np.float32))
    assert found is not None and found[0].box == [1008 + dx, 720 + dy, 48, 48]
    result = process(run, marked, "--trust-mark-spot")
    mark = result.item["watermark"]
    assert mark["removed"] and mark["box"] == [1008 + dx, 720 + dy, 48, 48] and mark["passes"] == 1
    assert star_warnings(result) == ["gemini_mark_removed"] and result.code == 3
    # what comes out is what the sheet without the star gives
    error = np.abs(keyed(result) - keyed(process(run, clean)))
    assert np.percentile(error[error.any(axis=2)], 95) <= 4 and error.max() <= limits.MARK_RING_STEP.value
    touched = np.argwhere(error.any(axis=2))
    assert (touched.min(axis=0) >= (720 + dy, 1008 + dx)).all() and (touched.max(axis=0) < (768 + dy, 1056 + dx)).all()


def test_the_other_searches_miss_that_scrap():
    """Why this one exists: neither the listed spots nor the outline search see it."""
    marked = overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR)
    assert watermark.find_moved(marked, np.array(synth.GREEN, np.float32)) is None
    listed = watermark.find(marked)
    assert listed is None or listed.score < limits.MARK_SNAP.value


@pytest.mark.parametrize("extra", [(), ("--remove-mark",)])
def test_without_the_users_word_it_is_said_and_left(run, extra):
    marked = overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR)
    result = process(run, marked, *extra)
    mark = result.item["watermark"]
    assert star_warnings(result) == ["gemini_mark"] and result.code == 3 and not result.item["watermark_removed"]
    assert mark["known_from"] == "other_frames" and mark["moved_by"] == [57, 0]
    assert 0.9 < mark["against_frames"]["strength"] < 1.1 and mark["against_frames"]["visible_px"] > 16
    box = np.s_[720:768, 1065:1113]
    assert np.abs(keyed(result)[box][..., :3] - marked[box][..., :3])[STAR > 0.2].min() == 0


def test_the_grid_need_not_be_given(run):
    result = process(run, overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR), "--trust-mark-spot", grid=())
    assert result.item["grid"] == "4x3" and result.item["watermark"]["known_from"] == "other_frames"


def test_mark_at_takes_it_off_when_it_touches_the_scrap(run):
    marked = overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR)
    result = process(run, marked, "--mark-at", "1075,735,20")
    assert result.item["watermark_removed"] and result.item["watermark"]["known_from"] == "given_position"
    assert result.item["watermark"]["box"] == [1065, 720, 48, 48]


def test_mark_at_somewhere_else_leaves_it_and_names_the_place(run):
    marked = overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR)
    result = process(run, marked, "--mark-at", "200,640,48")
    assert not result.item["watermark_removed"] and "mark_at_empty" in result.codes
    assert result.item["watermark"]["box"] == [1065, 720, 48, 48]


def test_a_transparent_sheet_is_searched_too():
    marked = overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR)
    marked[(marked[..., :3] == synth.GREEN).all(axis=2)] = 0
    found = siblings.find(marked, COLS, ROWS, None)
    assert found is not None and found[0].box == [1065, 720, 48, 48]


def test_a_star_another_search_already_took_off_stays_its_own(run):
    clean = sheet()
    clean[HOME[1] + 130:HOME[1] + 210, HOME[0] + 130:HOME[0] + 210, :3] = (70, 60, 90)  # art under all of it
    result = process(run, overlay(clean, *SPOT, STAR), "--trust-mark-spot")
    assert result.item["watermark"]["known_from"] == "measured_spot" and result.item["watermark_removed"]


def starred_twice():
    """A whole star at the measured spot, on the background and on the art, and a scrap further off."""
    whole, _ = synth.add_mark(Image.fromarray(sheet()), "v2", 48, 1008, 720)
    return overlay(np.array(whole), SPOT[0] + 57, SPOT[1], STAR)


def lighter(rgba, box):
    """How much lighter the art in the box is than without any star."""
    x, y = box[:2]
    clean = sheet()[y:y + 48, x:x + 48]
    art = (clean[..., :3] != synth.GREEN).any(axis=2) & (STAR > 0.2)
    return float((rgba[y:y + 48, x:x + 48, :3].astype(int) - clean[..., :3])[art].mean())


@pytest.mark.parametrize("extra", [("--trust-mark-spot",), ("--mark-at", "1075,735,20"),
                                   ("--trust-mark-spot", "--mark-at", "1008,720,48")])
def test_a_star_taken_off_before_stays_off(run, extra):
    result = process(run, starred_twice(), *extra)
    mark = result.item["watermark"]
    boxes = [mark["box"], *mark.get("also_removed", [])]
    assert mark["removed"] and sorted(boxes) == [[1008, 720, 48, 48], [1065, 720, 48, 48]]
    assert "mark_at_empty" not in result.codes
    for box in boxes:
        assert abs(lighter(keyed(result), box)) < 6


def test_a_place_given_in_vain_is_still_said_when_the_scrap_comes_off(run):
    marked = overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR)
    result = process(run, marked, "--trust-mark-spot", "--mark-at", "200,640,48")
    assert result.item["watermark"]["box"] == [1065, 720, 48, 48] and result.item["watermark_removed"]
    assert "mark_at_empty" in result.codes


# --- deliberately wrong: nothing here is a star


def nothing(rgba, key=synth.GREEN):
    return siblings.find(rgba, COLS, ROWS, np.array(key, np.float32)) is None


def test_a_sheet_without_a_star(run):
    assert nothing(sheet()) and nothing(sheet(synth.MAGENTA), synth.MAGENTA)
    result = process(run, sheet(), "--trust-mark-spot")
    assert not star_warnings(result) and not result.item["watermark_removed"]
    assert np.array_equal(keyed(result), keyed(process(run, sheet())))


@pytest.mark.parametrize("change", [{"blink": True}, {"arm": -25}, {"arm": 14}, {"lean": 9}])
def test_a_last_frame_that_moves(change):
    assert nothing(sheet(last=frame(synth.GREEN, 11, **change)))


def shapes():
    down, across = np.abs(np.mgrid[:48, :48] - 23.5)
    most = float(STAR.max())
    return {"square": most * (np.maximum(down, across) < 15), "disc": most * (np.hypot(down, across) < 15),
            "cross": most * (np.minimum(down, across) < 5), "diamond": most * (down + across < 20),
            "half a star's strength": STAR * 0.5, "twice a star's strength": STAR * 2,
            "smaller star": np.pad(watermark.alpha_map("v2", 36), 6)}


@pytest.mark.parametrize("name", list(shapes()))
def test_another_white_shape(name):
    assert nothing(overlay(sheet(), SPOT[0] + 45, SPOT[1], shapes()[name].astype(np.float32)))


@pytest.mark.parametrize("colour", [(255, 215, 80), (120, 190, 255), (0, 0, 0)])
def test_a_star_of_another_colour(colour):
    assert nothing(overlay(sheet(), SPOT[0] + 45, SPOT[1], STAR, colour))


@pytest.mark.parametrize("wide, peak", [(8, 0.4), (12, 0.42), (14, 0.42), (17, 0.35)])
@pytest.mark.parametrize("dx", [10, 60])
def test_a_round_glow(wide, peak, dx):
    away = np.hypot(*(np.mgrid[:72, :72] - 35.5))
    glow = (peak * np.exp(-(away / wide) ** 2 / 2)).astype(np.float32)
    assert nothing(overlay(sheet(), SPOT[0] + dx - 12, SPOT[1] - 12, glow))


def test_a_figure_that_flashes_white_when_hit():
    flash = np.full((CELL, CELL), 0.31, np.float32)
    assert nothing(overlay(sheet(), 0, 0, flash))


def test_a_sparkle_drawn_in_two_frames_is_the_sheets_own():
    twice = overlay(sheet(), SPOT[0] + 45, SPOT[1], STAR)
    assert not nothing(twice)
    assert nothing(overlay(twice, SPOT[0] + 45, SPOT[1], STAR, cell=(2 * CELL, 2 * CELL)))


def test_only_where_frames_and_the_size_are_known(run):
    marked = overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR)
    assert siblings.find(marked, 1, 1, np.array(synth.GREEN, np.float32)) is None
    assert siblings.find(marked[:, 4:], COLS, ROWS, np.array(synth.GREEN, np.float32)) is None
    parts = run(Image.fromarray(marked), "--parts")
    assert parts.item["watermark"] is None


@pytest.mark.parametrize("cols, rows", [(24, 18), (2, 1), (12, 9)])
def test_odd_grids_do_not_break_it(cols, rows):
    siblings.find(overlay(sheet(), SPOT[0] + 57, SPOT[1], STAR), cols, rows, np.array(synth.GREEN, np.float32))


def test_empty_cells_and_a_lone_frame():
    lone = sheet()
    lone[:2 * CELL, :, :3] = synth.GREEN
    lone[:, :3 * CELL, :3] = synth.GREEN
    assert nothing(overlay(lone, SPOT[0] + 57, SPOT[1], STAR))  # nothing to compare with
    empty = sheet()
    empty[HOME[1]:, HOME[0]:, :3] = synth.GREEN
    assert nothing(empty)
