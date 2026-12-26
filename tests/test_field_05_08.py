"""Criteria 86-91: when a removed mark is a pass, why a measured spot was left, resemblances that are
not stars, tiles and single pictures, and seed points for leftover key colour.

Synthetic pictures only; every check has an input that is wrong on purpose."""

import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang import watermark
from test_record_gaps import signed

SPOT = (1008, 720, 48)  # the measured spot of 1152x864
MARK = watermark.Mark(*SPOT, "v2", 0, True)


def stamp(rgba, x, y, size, strength=1.0, profile="v2"):
    """The star blended in; strength below 1 is art that only looks like it."""
    alpha = watermark.alpha_map(profile, size)[..., None] * strength
    out = rgba.copy()
    patch = out[y:y + size, x:x + size, :3].astype(np.float32)
    out[y:y + size, x:x + size, :3] = np.clip(np.round(alpha * 255 + (1 - alpha) * patch), 0, 255)
    return out


def plate(colour=(120, 80, 50), width=1152, height=864):
    rgba = np.full((height, width, 4), 255, np.uint8)
    rgba[..., :3] = synth.MAGENTA
    rgba[100:height - 40, 200:width - 40, :3] = colour
    return rgba


def process(run, rgba, *extra, name="sheet.png"):
    return run(Image.fromarray(rgba), "--grid", "1x1", *extra, name=name)


def levels(result):
    return {w["code"]: w["level"] for w in result.payload["warnings"]}


MARK_CODES = ("gemini_mark_removed", "mark_overlaps_art")


def test_a_checked_removal_at_a_measured_spot_is_a_note(run):
    result = process(run, stamp(plate(), *SPOT), "--trust-mark-spot")
    assert result.item["watermark_removed"] and result.item["watermark"]["checked"]
    assert [levels(result)[c] for c in MARK_CODES] == ["note", "note"]


def test_a_removal_from_a_jpeg_stays_a_warning(run):
    data = io.BytesIO()
    Image.fromarray(stamp(plate(), *SPOT)).convert("RGB").save(data, "JPEG", quality=95)
    result = run(data.getvalue(), "--grid", "1x1", "--trust-mark-spot", name="sheet.jpg")
    assert result.item["watermark_removed"] and not result.item["watermark"]["checked"]
    assert [levels(result)[c] for c in MARK_CODES] == ["warn", "warn"] and result.code == 3


def test_a_removal_where_the_spot_was_never_measured_stays_a_warning(run):
    marked = stamp(plate(width=1280, height=720), 1143, 583, 48)
    result = process(run, marked, "--trust-mark-spot", "--remove-mark")
    assert result.item["watermark_removed"] and not result.item["watermark"]["checked"]
    assert levels(result)["gemini_mark_removed"] == "warn"


def test_without_the_users_word_or_a_record_a_removal_stays_a_warning(run):
    result = process(run, stamp(plate(), *SPOT), "--remove-mark")
    assert result.item["watermark_removed"] and not result.item["watermark"]["checked"]
    assert levels(result)["gemini_mark_removed"] == "warn" and result.code == 3


def test_a_star_pointed_at_is_never_called_checked(run):
    result = process(run, stamp(plate(), *SPOT), "--mark-at", "1008,720,48", "--trust-mark-spot")
    assert not result.item["watermark"]["checked"] and result.code == 3


def noisy_plate(colour=(120, 80, 50)):
    rgba = plate(colour)
    rng = np.random.default_rng(4)
    rgba[600:, 800:, :3] = np.clip(rgba[600:, 800:, :3] + rng.normal(0, 8, (264, 352, 1)), 0, 255)
    return rgba


@pytest.mark.parametrize("dx, dy, side", [(1, 0, 48), (0, 1, 48), (1, 1, 48), (1, 1, 46), (0, 0, 46)])
def test_a_star_a_pixel_off_or_smaller_than_the_spot_is_not_called_checked(run, dx, dy, side):
    x, y = SPOT[0] + dx, SPOT[1] + dy
    result = process(run, stamp(noisy_plate(), x, y, side), "--trust-mark-spot")
    assert result.item["watermark_removed"] and not result.item["watermark"]["checked"] and result.code == 3


def removal(rgba):
    once = watermark.unblend(rgba, MARK)
    return watermark.removal_checked(rgba, once, MARK)


@pytest.mark.parametrize("colour", [(240, 220, 180), (215, 215, 215), (120, 80, 50)])
def test_two_stars_taken_off_once_are_not_called_clean(colour):
    twice = stamp(stamp(plate(colour), *SPOT), *SPOT)
    assert not removal(twice)
    assert removal(stamp(plate(colour), *SPOT))


def test_a_dark_star_dug_into_art_is_not_called_clean():
    """A shape weaker than a star, taken off as a whole one, goes negative."""
    assert not removal(stamp(plate((200, 190, 170)), *SPOT, strength=0.3))


@pytest.mark.parametrize("colour, reason", [((15, 15, 15), "too_dark"), ((200, 200, 200), "no_outline")])
def test_a_spot_left_alone_says_why(run, colour, reason):
    result = process(run, plate(colour), "--trust-mark-spot")
    note = next(w for w in result.payload["warnings"] if w["code"] == "mark_spot_empty")
    assert note["value"]["reason"] == reason and note["level"] == "note"


def noisy(strength, sigma, seed=1):
    """A 960x540 cut piece whose corner holds a star shape of the given strength under colour noise."""
    rng = np.random.default_rng(seed)
    base = np.full((540, 960, 4), 255, np.uint8)
    base[..., :3] = (130, 120, 100)
    out = stamp(base, 880, 460, 48, strength, profile="v1").astype(np.float32)
    out[..., :3] += rng.standard_normal((540, 960, 1)) * sigma
    out = np.clip(np.round(out), 0, 255).astype(np.uint8)
    out[..., 3] = 255
    return out


def found(rgba):
    mark = watermark.find(rgba)
    return None if mark is None else (mark, watermark.comes_off(rgba, mark),
                                      watermark.left_over(watermark.unblend(rgba, mark), mark))


def looks_like(strength, wanted):
    for sigma in range(2, 60, 2):
        hit = found(noisy(strength, sigma))
        if hit and hit[0].score < 0.6 and wanted(*hit):
            return noisy(strength, sigma)
    raise AssertionError("no such tile among the noise levels")


def test_a_weak_shape_that_would_leave_a_dark_star_is_only_noted(run):
    tile = looks_like(0.3, lambda mark, lifts, left: not lifts and left < -0.25)
    result = process(run, tile, "--key", "transparent")
    assert levels(result)["mark_overlaps_art"] == "note"
    assert levels(result)["gemini_mark"] == "note" and "어두운 별" in next(
        w["message"] for w in result.payload["warnings"] if w["code"] == "gemini_mark")


def test_a_real_weak_star_still_warns(run):
    tile = looks_like(1.0, lambda mark, lifts, left: left > -0.25)
    result = process(run, tile, "--key", "transparent")
    assert levels(result)["gemini_mark"] == "warn"


def test_an_unkeyed_sheet_is_not_taken_for_a_tile(run):
    sheet = np.full((768, 1024, 4), 255, np.uint8)
    sheet[..., :3] = synth.MAGENTA
    for row in range(3):
        for col in range(4):
            sheet[row * 256 + 40:row * 256 + 216, col * 256 + 80:col * 256 + 176, :3] = (120, 80, 50)
    for grid in (("--grid", "1x1"), ()):
        result = run(Image.fromarray(sheet), "--key", "transparent", *grid)
        assert result.code == 3 and levels(result).get("touches_edge") != "note"


def test_an_opaque_tile_may_reach_its_edges_and_a_sprite_may_not(run):
    tile = np.full((256, 256, 4), 255, np.uint8)
    tile[..., :3] = (90, 140, 60)
    tile[::16, :, :3] = (60, 100, 40)
    opaque = process(run, tile, "--key", "transparent")
    assert levels(opaque)["touches_edge"] == "note" and opaque.code == 0
    cut = tile.copy()
    cut[:, 128:, 3] = 0
    assert levels(process(run, cut, "--key", "transparent"))["touches_edge"] == "warn"


def two_prints():
    image = Image.new("RGB", (256, 256), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.ellipse([50, 40, 100, 140], fill=(90, 60, 30))
    draw.ellipse([150, 120, 200, 220], fill=(90, 60, 30))
    return image


def test_single_takes_two_pieces_as_one_picture(run):
    plain = run(two_prints(), "--grid", "1x1", "--preset", "icon", "--cell", "128")
    assert levels(plain)["several_figures"] == "warn" and plain.code == 3
    single = run(two_prints(), "--single", "--preset", "icon", "--cell", "128")
    assert single.code == 0 and levels(single)["several_figures"] == "note"
    assert "directions_unnamed" not in single.codes and single.item["grid"] == "1x1"


@pytest.mark.parametrize("extra", [("--grid", "4x3"), ("--parts",)])
def test_single_is_refused_beside_options_it_contradicts(run, extra):
    with pytest.raises(SystemExit) as stop:
        run(two_prints(), "--single", *extra)
    assert stop.value.code == 2


def test_a_leftover_box_comes_with_a_point_that_clears_it(run, tmp_path):
    image = Image.new("RGB", (256, 256), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 40, 216, 216], fill=(120, 80, 50))
    draw.ellipse([80, 80, 176, 176], outline=synth.MAGENTA, width=12)  # a ring: its middle is not in it
    draw.ellipse([92, 92, 164, 164], fill=(120, 80, 50))
    first = run(image, "--grid", "1x1", "--key-mode", "floodfill", "--keyed-png")
    spot = first.item["key_leftover"]["boxes"][0]
    x, y = spot["seed"]
    assert image.getpixel((x, y)) == synth.MAGENTA  # inside the region itself, not at the box centre
    override = tmp_path / "seed.json"
    override.write_text(f'{{"extra_seeds": [[{x}, {y}]]}}')
    second = run(image, "--grid", "1x1", "--key-mode", "floodfill", "--mask-override", str(override))
    assert "key_leftover" not in second.item


def test_a_dark_resemblance_that_has_an_outline_to_lift_still_warns(run):
    tile = looks_like(0.7, lambda mark, lifts, left: lifts and left < -0.25)
    assert levels(process(run, tile, "--key", "transparent"))["gemini_mark"] == "warn"


def test_a_resemblance_without_an_outline_that_leaves_no_dark_star_still_warns(run):
    from scipy import ndimage

    for seed in range(3000):
        rng = np.random.default_rng(seed)
        n = ndimage.gaussian_filter(rng.standard_normal((540, 960)), rng.uniform(1, 5))
        n /= n.std()
        tile = np.full((540, 960, 4), 255, np.uint8)
        tile[..., :3] = np.clip(rng.uniform(60, 200) + n[..., None] * rng.uniform(5, 60), 0, 255)
        tile = stamp(tile, 880, 460, 48, rng.uniform(0.0, 2.0), profile="v1")
        hit = found(tile)
        if hit and hit[0].score < 0.6 and not hit[1] and hit[2] > -0.15:
            break
    else:
        raise AssertionError("no such tile among the textures")
    assert levels(process(run, tile, "--key", "transparent"))["gemini_mark"] == "warn"


def test_a_weak_resemblance_at_a_measured_spot_still_warns(run):
    """There the place itself speaks for a faint star."""
    rng = np.random.default_rng(1)
    for sigma in range(2, 60, 2):
        art = stamp(plate((130, 120, 100)), *SPOT, strength=0.3).astype(np.float32)
        art[..., :3] += rng.standard_normal((864, 1152, 1)) * sigma
        art = np.clip(np.round(art), 0, 255).astype(np.uint8)
        art[..., 3] = 255
        hit = found(art)
        if (hit and hit[0].score < 0.6 and not hit[1] and hit[2] < -0.25
                and watermark.at_measured(art, hit[0])):
            break
    else:
        raise AssertionError("no such sheet among the noise levels")
    assert levels(process(run, art))["gemini_mark"] == "warn"


def test_an_opaque_picture_is_a_tile_only_when_one_cell_is_declared(run):
    tile = np.full((256, 256, 4), 255, np.uint8)
    tile[..., :3] = (90, 140, 60)
    tile[::16, :, :3] = (60, 100, 40)
    guessed = run(Image.fromarray(tile), "--key", "transparent")
    assert levels(guessed)["touches_edge"] == "warn"


def test_a_large_picture_is_never_told_a_resemblance_is_no_star(run):
    """A real star at a margin nobody listed: the tool matches a box beside it, and must still warn."""
    base = np.full((2048, 2048, 4), 255, np.uint8)
    base[..., :3] = (130, 120, 100)
    noise = np.random.default_rng(0).standard_normal((400, 400))
    base[-400:, -400:, :3] = np.clip(np.array((130, 120, 100)) + (noise / noise.std())[..., None] * 8, 0, 255)
    marked = stamp(base, 1920, 1920, 48)
    hit = found(marked)
    assert hit[0].box != [1920, 1920, 48, 48] and not hit[1] and hit[2] < -0.25  # the trap is there
    assert levels(process(run, marked, "--key", "transparent"))["gemini_mark"] == "warn"


@pytest.mark.parametrize("colour", [(120, 80, 50), (180, 150, 110)])
def test_a_removal_that_took_two_stars_is_a_warning_without_a_record_of_two(run, colour):
    twice = stamp(stamp(plate(colour), *SPOT), *SPOT)
    result = process(run, twice, "--trust-mark-spot")
    assert result.item["watermark"]["passes"] == 2 and not result.item["watermark"]["checked"]
    assert levels(result)["gemini_mark_removed"] == "warn" and result.code == 3


@pytest.mark.parametrize("times, recorded, checked", [(1, 1, True), (2, 2, True), (2, 1, False)])
def test_a_file_record_counts_the_stars(run, times, recorded, checked):
    marked = plate()
    for _ in range(times):
        marked = stamp(marked, *SPOT)
    result = run(signed(Image.fromarray(marked), recorded), "--grid", "1x1", "--remove-mark")
    mark = result.item["watermark"]
    assert mark["known_from"] == "file_record" and mark["checked"] is checked
    assert levels(result)["gemini_mark_removed"] == ("note" if checked else "warn")


def test_a_second_star_elsewhere_keeps_the_warning(run):
    two = stamp(stamp(plate(), 1072, 784, 48, profile="v1"), *SPOT)
    result = process(run, two, "--trust-mark-spot")
    assert result.item["watermark_removed"] and not result.item["watermark"]["checked"]
    assert levels(result)["gemini_mark_removed"] == "warn" and result.code == 3


def test_a_converted_png_is_never_called_checked(run):
    data = io.BytesIO()
    image = Image.fromarray(stamp(plate(), *SPOT)).convert("RGB").quantize(64, dither=Image.Dither.NONE)
    image.save(data, "PNG")
    result = run(data.getvalue(), "--grid", "1x1", "--trust-mark-spot")
    assert result.item["watermark_removed"] and not result.item["watermark"]["checked"]
    assert levels(result)["gemini_mark_removed"] == "warn"


def test_star_shaped_art_left_after_a_checked_removal_is_a_note(run):
    """One pass took the star a genuine file can hold, so the faint shape that is left is the art's."""
    art = stamp(plate((60, 40, 30)), *SPOT, strength=0.25)
    result = process(run, stamp(art, *SPOT), "--trust-mark-spot")
    mark = result.item["watermark"]
    assert mark["checked"] and mark["passes"] == 1
    assert levels(result)["mark_left_over"] == "note" and result.code == 0
