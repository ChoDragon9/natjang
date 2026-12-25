"""Criteria 16-23: grid, frame separation, ground line, scale."""

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

import synth
from natjang import limits, segment
from natjang.cli import main


def test_grid_is_detected(run, good):
    result = run(synth.sheet(good))
    assert result.code == 0, result.payload["warnings"]
    assert result.item["grid"] == "4x4"
    two_rows = run(synth.sheet(good[:2]))
    assert two_rows.item["grid"] == "4x2"


def test_grid_mismatch_and_uneven_size(run, good):
    assert "grid_mismatch" in run(synth.sheet(good), "--grid", "8x4").codes
    wide = Image.new("RGBA", (1025, 1024), (0, 255, 0, 255))
    wide.alpha_composite(synth.sheet(good))
    assert "grid_uneven" in run(wide, "--grid", "4x4").codes


def test_uneven_spacing_is_reported(run):
    image = Image.new("RGBA", (1024, 256), (0, 255, 0, 255))
    for x, cell in zip((0, 130, 470, 768), synth.walk_cycle()):
        image.alpha_composite(cell, (x, 0))
    result = run(image, "--grid", "4x1")
    assert result.code == 3 and {"touches_edge", "grid_mismatch"} & result.codes


def test_empty_cells(run, good):
    rows = [list(row) for row in good]
    rows[1][2] = None
    result = run(synth.sheet(rows))
    assert "empty_cell" in result.codes and result.code == 3
    dots = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    ImageDraw.Draw(dots).rectangle([100, 100, 104, 104], fill=(10, 10, 10, 255))
    rows[1][2] = dots
    assert "empty_cell" in run(synth.sheet(rows)).codes


def test_frame_count(run):
    six = synth.walk_cycle() + synth.walk_cycle()[:2]
    five = synth.walk_cycle() + synth.walk_cycle()[:1]
    image = synth.sheet([six, five])
    assert "empty_cell" in run(image, "--grid", "6x2").codes
    assert "empty_cell" not in run(image, "--grid", "6x2", "--frames", "11", "--motion", "other").codes
    assert "extra_frame" in run(image, "--grid", "6x2", "--frames", "9").codes


def test_touching_frames_are_cut(run):
    image = synth.sheet([synth.walk_cycle()])
    ImageDraw.Draw(image).rectangle([128, 150, 384, 156], fill=(20, 20, 20, 255))
    result = run(image, "--grid", "4x1")
    assert "merged_frames" in result.codes and result.code == 3
    assert "pixel_loss" not in result.codes


def test_diagonal_tip_stays_one_part():
    a = np.zeros((64, 64, 4), np.uint8)
    a[20:40, 10:30] = 255
    for i in range(12):
        a[19 - i, 30 + i] = 255  # one-pixel diagonal blade
    frames, _ = segment.split(a, 1, 1)
    assert int(frames[0].mask.sum()) == 400 + 12


def test_detached_and_spilling_parts_keep_every_pixel(run):
    cells = np.array(synth.sheet([synth.walk_cycle()], None))
    cells[30:40, 200:216] = (240, 240, 240, 255)  # thrown dagger
    cells[100:110, 240:266] = (250, 120, 0, 255)  # flame crossing into the next cell
    frames, findings = segment.split(cells, 4, 1)
    assert not [f for f in findings if f["code"] == "pixel_loss"]
    assert sum(int(f.mask.sum()) for f in frames) == int((cells[..., 3] >= 16).sum())
    first = next(f for f in frames if f.col == 0)
    assert first.x + first.rgba.shape[1] >= 266  # the flame went with its owner


def test_sheet_edge(run):
    cells = synth.walk_cycle()
    cells[0] = synth.character(1, dx=-95)  # cape cut off by the sheet edge
    assert "touches_edge" in run(synth.sheet([cells])).codes


def test_baseline_jitter(run):
    cells = synth.walk_cycle()
    cells[2] = synth.character(-1, dy=3)
    result = run(synth.sheet([cells]))
    assert "baseline_jitter" in result.codes and result.code == 3
    assert "baseline_jitter" not in run(synth.sheet([cells]), "--motion", "attack").codes


def test_one_scale_per_sheet_unless_asked(run):
    cells = synth.walk_cycle()
    cells[3] = cells[3].crop((0, 0, 256, 256)).resize((256, 180))
    crouch = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    crouch.alpha_composite(cells[3], (0, 62))
    cells[3] = crouch
    plain = run(synth.sheet([cells]), "--motion", "other").item["rows"]["row0"]["heights"]
    assert plain[3] < plain[0] * 0.85
    matched = run(synth.sheet([cells]), "--motion", "other", "--match-height", "3").item["rows"]["row0"]["heights"]
    assert abs(matched[3] - matched[0]) <= 2


def test_attack_keeps_the_lunge(run):
    cells = [synth.character(0), synth.character(1, dx=30), synth.character(1, dx=50), synth.character(0)]
    result = run(synth.sheet([cells]), "--motion", "attack", "--lossless")
    out = np.array(Image.open(result.out / "sheet.webp").convert("RGBA"))
    size = out.shape[0]
    centres = [np.nonzero(out[:size // 2, i * size:(i + 1) * size, 3])[1].mean() for i in range(4)]
    assert centres[2] - centres[0] > 30


def test_blank_column_or_row_is_not_read_as_a_smaller_grid(run, good):
    for change in ("column", "row", "last_of_three"):
        rows = [list(row) for row in good]
        if change == "column":
            for row in rows:
                row[1] = None
        elif change == "row":
            rows[3] = [None] * 4
        else:
            rows = [rows[0][:3] + [None]]
        image = synth.sheet(rows)
        result = run(image, "--motion", "other")
        assert result.item["grid"] == f"4x{len(rows)}" and "empty_cell" in result.codes and result.code == 3, change


def test_long_row_and_too_many_expected(run, good):
    assert run(synth.sheet([synth.walk_cycle() * 5]), command="inspect").item["grid"] == "20x1"
    assert "frame_count" in run(synth.sheet(good), "--frames", "20").codes


def _parts_sheet(background=None):
    """Deliberately wrong input: 15 separate parts on one picture, as a rig atlas has."""
    image = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0) if background is None else background + (255,))
    draw = ImageDraw.Draw(image)
    for i in range(15):
        x, y = 40 + (i % 5) * 190, 60 + (i // 5) * 320
        draw.rectangle([x, y, x + 90 + i * 3, y + 150], fill=(150, 90, 50, 255))
    return image


@pytest.mark.parametrize("background", [None, (0, 255, 0)])
def test_parts_sheet_does_not_pass(run, background):
    result = run(_parts_sheet(background), "--grid", "1x1")
    assert "several_figures" in result.codes and result.code == 3


def test_wrong_grid_shows_two_figures_in_a_cell(run, good):
    result = run(synth.sheet(good), "--grid", "2x2")
    assert "several_figures" in result.codes


def test_one_figure_with_a_small_loose_part_is_not_a_parts_sheet(run, good):
    armed = []
    for cell in good[0]:
        cell = cell.copy()
        ImageDraw.Draw(cell).rectangle([200, 100, 210, 130], fill=(120, 120, 130, 255))
        armed.append(cell)
    result = run(synth.sheet([armed]), "--grid", "4x1")
    assert "several_figures" not in result.codes


def test_shrinking_is_said_and_does_not_decide(run, good):
    big = run(synth.sheet([[c.resize((512, 512)) for c in good[0]]], size=512), "--grid", "4x1")
    notes = [w for w in big.payload["warnings"] if w["code"] == "downscaled"]
    assert notes and notes[0]["level"] == "note"
    same = run(synth.sheet(good), "--grid", "4x4")
    assert "downscaled" not in same.codes


RED = dict(body=(190, 40, 40), near=(30, 120, 60), far=(20, 80, 40))


def _first_row(result):
    return list(result.item["rows"].values())[0]


def test_other_colours_stand_out_but_do_not_decide(run, good):
    mixed = [list(row) for row in good]
    mixed[0][2] = synth.character(-1, **RED)
    result = run(synth.sheet(mixed), "--grid", "4x4", command="inspect")
    clean = run(synth.sheet(good), "--grid", "4x4", command="inspect")
    values = _first_row(result)["colour_l1_to_median"]
    assert max(values, key=values.get) == "2"
    assert values["2"] > 4 * max(v for col, v in values.items() if col != "2")
    assert result.code == clean.code
    assert sorted(result.codes) == sorted(clean.codes)
    assert [r["warn"] for r in result.item["rows"].values()] == [r["warn"] for r in clean.item["rows"].values()]


def test_two_wrong_frames_both_stand_out(run):
    row = synth.walk_cycle() + synth.walk_cycle()
    row[2] = row[6] = synth.character(-1, **RED)
    values = _first_row(run(synth.sheet([row]), "--grid", "8x1", command="inspect"))["colour_l1_to_median"]
    others = max(v for col, v in values.items() if col not in ("2", "6"))
    assert min(values["2"], values["6"]) > 4 * others


def test_nothing_in_common_reads_near_two(run):
    other = synth.character(1, body=(250, 250, 40), near=(40, 250, 250), far=(250, 40, 250))
    flat = Image.new("RGBA", other.size, (20, 20, 20, 255))
    flat.putalpha(other.getchannel("A"))
    values = _first_row(run(synth.sheet([synth.walk_cycle()[:3] + [flat]]), "--grid", "4x1",
                            command="inspect"))["colour_l1_to_median"]
    assert values["3"] > 1.9


def test_same_outfit_other_head_is_not_told_apart(run, good):
    """A known limit: colour says nothing about the face."""
    mixed = [list(row) for row in good]
    other = synth.character(-1)
    ImageDraw.Draw(other).polygon([(100, 70), (128, 40), (156, 70)], fill=(230, 180, 140, 255))  # another head shape
    mixed[0][2] = other
    values = _first_row(run(synth.sheet(mixed), "--grid", "4x4", command="inspect"))["colour_l1_to_median"]
    assert values["2"] < limits.DUP_COLOUR_L1.value


def test_a_big_effect_reads_high_too(run):
    """A known limit: the same character behind a large effect."""
    row = synth.walk_cycle()
    ImageDraw.Draw(row[1]).pieslice([20, 30, 236, 246], -60, 60, fill=(120, 230, 255, 255))
    values = _first_row(run(synth.sheet([row]), "--grid", "4x1", "--motion", "attack",
                            command="inspect"))["colour_l1_to_median"]
    assert values["1"] > 0.5


def test_gaps_and_short_rows(run):
    a, b = synth.character(1), synth.character(-1)
    gap = run(synth.sheet([[a, None, b, a]]), "--grid", "4x1", command="inspect")
    assert sorted(_first_row(gap)["colour_l1_to_median"]) == ["0", "2", "3"]
    pair = run(synth.sheet([[a, b]]), "--grid", "2x1", command="inspect")
    assert "colour_l1_to_median" not in _first_row(pair)


def test_no_shared_colour_gives_no_value(run):
    shape = synth.character(1)
    cells = []
    for colour in ((250, 20, 20), (20, 250, 20), (20, 20, 250)):
        flat = Image.new("RGBA", shape.size, colour + (255,))
        flat.putalpha(shape.getchannel("A"))
        cells.append(flat)
    result = run(synth.sheet([cells], background=None), "--grid", "3x1", command="inspect")
    assert "colour_l1_to_median" not in _first_row(result)


def _textured(lead, **kwargs):
    """A walk frame with inner detail, so there is something to lose."""
    figure = synth.character(lead, **kwargs)
    draw = ImageDraw.Draw(figure)
    lift = kwargs.get("lift", 0)
    for y in range(110 - lift, 156 - lift, 8):
        for x in range(106, 150, 8):
            draw.rectangle([x, y, x + 3, y + 3], fill=(240, 210, 60, 255))
    return figure


def _blurred(image, radius=1.2):
    return image.filter(ImageFilter.GaussianBlur(radius))


def _walk8():
    return [_textured(1), _textured(0, lift=4), _textured(-1), _textured(0, lift=4)] * 2


def test_every_other_frame_faded_is_reported_and_warns_only_when_asked(run):
    row = [_blurred(cell) if i % 2 else cell for i, cell in enumerate(_walk8())]
    plain = run(synth.sheet([row]), "--grid", "8x1", command="inspect")
    values = _first_row(plain)["sharpness_to_median"]
    assert max(values[str(i)] for i in (1, 3, 5, 7)) < 0.85 < 1 <= min(values[str(i)] for i in (0, 2, 4, 6))
    assert "faded_frame" not in plain.codes
    asked = run(synth.sheet([row]), "--grid", "8x1", "--fade-warn", "0.85", command="inspect")
    warning = next(w for w in asked.payload["warnings"] if w["code"] == "faded_frame")
    assert asked.code == 3 and sorted(warning["value"]["frames"]) == ["1", "3", "5", "7"]


def test_one_faded_frame_and_a_clean_row(run):
    row = _walk8()
    clean = run(synth.sheet([row]), "--grid", "8x1", "--motion", "other", "--fade-warn", "0.85", command="inspect")
    assert "faded_frame" not in clean.codes and not _first_row(clean)["warn"]
    row[5] = _blurred(row[5])
    one = run(synth.sheet([row]), "--grid", "8x1", "--motion", "other", "--fade-warn", "0.85", command="inspect")
    warning = next(w for w in one.payload["warnings"] if w["code"] == "faded_frame")
    assert list(warning["value"]["frames"]) == ["5"] and _first_row(one)["warn"]


def test_process_takes_the_fade_option_too(run):
    row = [_textured(1), _blurred(_textured(0, lift=4)), _textured(-1), _textured(0, lift=4)]
    assert "faded_frame" in run(synth.sheet([row]), "--grid", "4x1", "--fade-warn", "0.85").codes


def test_fade_that_cannot_be_judged_is_said(run):
    result = run(synth.sheet([[_textured(1), _blurred(_textured(-1))]]), "--grid", "2x1", "--fade-warn", "0.85",
                 command="inspect")
    assert "fade_unjudged" in result.codes and "faded_frame" not in result.codes
    assert "sharpness_to_median" not in _first_row(result)


@pytest.mark.parametrize("value", ["0", "1.5", "-1", "nan", "soft"])
def test_fade_option_refuses_bad_numbers(tmp_path, capsys, value):
    source = synth.save(synth.sheet([synth.walk_cycle()]), tmp_path / "sheet.png")
    with pytest.raises(SystemExit) as stop:
        main(["inspect", str(source), f"--fade-warn={value}", "--json"])
    assert stop.value.code == 2
    capsys.readouterr()


def test_mostly_faded_row_is_not_caught(run):
    """A known limit: with more than half blurred, the middle value is a blurred one."""
    row = [_blurred(cell) if i < 5 else cell for i, cell in enumerate(_walk8())]
    result = run(synth.sheet([row]), "--grid", "8x1", "--motion", "other", "--fade-warn", "0.85", command="inspect")
    values = _first_row(result)["sharpness_to_median"]
    assert "faded_frame" not in result.codes and min(values[str(i)] for i in (5, 6, 7)) > 1.5


def test_flat_art_and_see_through_frames_are_named(run):
    flat = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    ImageDraw.Draw(flat).rectangle([80, 60, 175, 209], fill=(200, 40, 40, 255))
    result = run(synth.sheet([[flat] * 4], background=None), "--grid", "4x1", "--motion", "other",
                 "--fade-warn", "0.85", command="inspect")
    assert "fade_unjudged" in result.codes and "sharpness_to_median" not in _first_row(result)
    row = [_textured(1), _textured(0, lift=4), _textured(-1), _textured(0, lift=4)]
    ghost = np.array(row[3])
    ghost[..., 3] = (ghost[..., 3] * 0.4).astype(np.uint8)
    row[3] = Image.fromarray(ghost)
    result = run(synth.sheet([row], background=None), "--grid", "4x1", "--motion", "other",
                 "--fade-warn", "0.85", command="inspect")
    note = next(w for w in result.payload["warnings"] if w["code"] == "fade_unjudged")
    assert note["value"]["frames"] == ["3"] and "3" not in _first_row(result)["sharpness_to_median"]


def test_direction_columns_are_not_compared_when_declared(run):
    """A view with little detail reads as faded; turn says so, and so also misses a truly blurred view."""
    plain_back = synth.character(0)  # a view with no inner pattern
    row = [_textured(1), _textured(0, lift=4), plain_back, _textured(-1)]
    args = ("--grid", "4x1", "--fade-warn", "0.85")
    assert "faded_frame" in run(synth.sheet([row]), *args, "--motion", "other", command="inspect").codes
    turned = run(synth.sheet([row]), *args, "--motion", "turn", command="inspect")
    assert "faded_frame" not in turned.codes and "fade_unjudged" in turned.codes
    assert "sharpness_to_median" not in _first_row(turned)
    row = [_textured(1), _textured(0, lift=4), _blurred(_textured(-1)), _textured(0, lift=4)]
    lost = run(synth.sheet([row]), *args, "--motion", "turn", command="inspect")
    assert "faded_frame" not in lost.codes and "fade_unjudged" in lost.codes


def test_turn_still_catches_a_repeated_direction(run):
    row = [_textured(1), _textured(1), _textured(-1), synth.character(0)]
    assert "near_duplicate" in run(synth.sheet([row]), "--grid", "4x1", "--motion", "turn", command="inspect").codes


def test_process_accepts_turn(run):
    row = [_textured(1), _textured(0, lift=4), _textured(-1), synth.character(0)]
    result = run(synth.sheet([row]), "--grid", "4x1", "--motion", "turn")
    assert result.code in (0, 3)
    assert '"turn"' in (result.out / "manifest.json").read_text(encoding="utf-8")
