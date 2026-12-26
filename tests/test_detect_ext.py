"""Faint frames in the duplicate check (24, 26) and the 48 px star on large sheets (36)."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang import limits, qa, watermark


def puff(alpha, *, box=(80, 90, 170, 180), colour=(240, 200, 90), size=256):
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(image).ellipse(box, fill=colour + (alpha,))
    return image


def warnings_of(result, code):
    return [w for w in result.payload["warnings"] if w["code"] == code]


def row_of(result):
    return next(iter(result.item["rows"].values()))


SMALL_PUFF = dict(box=(110, 60, 200, 100), colour=(90, 120, 240))


def test_two_different_faint_frames_are_not_called_duplicates(run):
    cells = [puff(255), puff(255, box=(60, 70, 190, 200)), puff(110), puff(110, **SMALL_PUFF)]
    result = run(synth.sheet([cells], None), "--grid", "4x1", "--motion", "other")
    assert "near_duplicate" not in result.codes
    unjudged, = warnings_of(result, "duplicate_unjudged")
    assert unjudged["level"] == "note" and unjudged["value"]["pairs"] == [[2, 3]]
    soft, = warnings_of(result, "soft_alpha_only")
    assert soft["level"] == "note" and set(soft["value"]["max_alpha"]) == {"2", "3"}


def test_an_exact_copy_of_a_faint_frame_is_still_caught(run):
    cells = [puff(255), puff(255, box=(60, 70, 190, 200)), puff(110), puff(110)]
    result = run(synth.sheet([cells], None), "--grid", "4x1", "--motion", "other")
    assert [w["value"]["pair"] for w in warnings_of(result, "near_duplicate")] == [[2, 3]]
    assert "duplicate_unjudged" not in result.codes


def test_same_outline_other_colour_is_not_a_faint_copy(run):
    cells = [puff(255), puff(110), puff(110, colour=(90, 120, 240)), puff(255, box=(60, 70, 190, 200))]
    result = run(synth.sheet([cells], None), "--grid", "4x1", "--motion", "other")
    assert "near_duplicate" not in result.codes and "duplicate_unjudged" in result.codes


def view(image):
    return qa.game_view(np.array(image))


def test_faint_copy_is_found_after_a_shift():
    views = [view(puff(110)), view(puff(110, box=(84, 94, 174, 184)))]  # 2 game px apart
    _, findings = qa.check_row("S", views, [0, 1], "other", "contact", dict(enumerate(views)))
    assert "near_duplicate" in {f["code"] for f in findings}


def test_faint_strides_are_undetermined_not_different():
    solid, faint, other = view(puff(255)), view(puff(110)), view(puff(110, **SMALL_PUFF))
    for strides in ((faint, other), (solid, faint)):
        views = [strides[0], solid, strides[1], solid]
        row, findings = qa.check_row("S", views, [0, 1, 2, 3], "walk", "contact", dict(enumerate(views)))
        assert row["stride_check"] == "undetermined" and "stride_same" not in {f["code"] for f in findings}


def test_faint_frames_get_no_colour_or_sharpness_value_and_line_up_for_the_change_rate():
    views = [view(cell) for cell in synth.walk_cycle()]
    faint = view(puff(110))
    row, _ = qa.check_row("S", views + [faint], range(5), "other", "contact", dict(enumerate(views + [faint])))
    assert set(row["colour_l1_to_median"]) == {"0", "1", "2", "3"} and "4" not in row["sharpness_to_median"]
    row, _ = qa.check_row("S", [faint, faint], [0, 1], "other", "contact", {0: faint, 1: faint})
    assert row["diff_0_1"] == 0.0


def test_solid_frames_get_no_faint_notes(run, good):
    assert not {"soft_alpha_only", "duplicate_unjudged"} & run(synth.sheet(good)).codes


# --- the 48 px star

def starred(size, mark_size, margin, profile="v2"):
    width, height = size
    image = Image.new("RGBA", size, synth.MAGENTA + (255,))
    x, y = width - margin - mark_size, height - margin - mark_size
    image, _ = synth.add_mark(image, profile, mark_size, x, y)
    return np.array(image), [x, y, mark_size, mark_size]


@pytest.mark.parametrize("size, margin", [((2048, 2048), 96), ((2400, 1792), 96), ((2752, 1536), 89),
                                          ((768, 1376), 73), ((1376, 768), 73), ((2528, 1696), 96),
                                          ((2048, 2048), 89), ((2752, 1536), 96)])
def test_small_star_is_named_and_can_be_removed(size, margin):
    pixels, box = starred(size, 48, margin)
    mark = watermark.find(pixels)
    assert mark.box == box and mark.profile == "v2" and mark.score >= limits.MARK_SNAP.value
    restored = watermark.unblend(pixels, mark)[..., :3].astype(int)
    assert np.abs(restored - np.array(synth.MAGENTA)).max() <= 2


@pytest.mark.parametrize("size", [(2048, 2048), (2400, 1792), (2752, 1536), (2528, 1696)])
@pytest.mark.parametrize("profile, margin", [("v1", 64), ("v2", 192)])
def test_large_star_is_still_a_large_star(size, profile, margin):
    pixels, box = starred(size, 96, margin, profile)
    assert watermark.find(pixels).box == box


def test_small_star_spot_adds_no_warning_at_a_size_that_is_not_listed():
    """Only the listed sizes let the 48 px spot start a warning by itself."""
    assert (2528, 1696) not in watermark.MEDIUM_MARGINS
    assert watermark.MEDIUM_MARGINS[2048, 2048] == 96
