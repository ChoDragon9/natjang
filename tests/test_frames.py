"""Criteria 16-23: grid, frame separation, ground line, scale."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang import segment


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
