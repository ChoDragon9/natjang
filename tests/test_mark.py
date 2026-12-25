"""Criteria 36-38: the visible star."""

import json

import numpy as np
import pytest
from PIL import Image

import synth
from natjang import watermark


def marked(rows, background=synth.MAGENTA, **kwargs):
    return synth.add_mark(synth.sheet(rows, background), **kwargs)


def test_detect_and_warn_by_default(run, good):
    image, (x, y, size) = marked(good)
    result = run(image, "--lossless")
    assert result.code == 3 and "gemini_mark" in result.codes
    assert result.item["watermark"]["box"] == [x, y, size, size] and not result.item["watermark_removed"]


def test_reverse_blend_gives_back_the_original(good):
    clean = synth.sheet(good, synth.MAGENTA)
    image, _ = synth.add_mark(clean)
    array = np.array(image)
    restored = watermark.unblend(array, watermark.find(array))
    assert np.abs(restored.astype(int) - np.array(clean).astype(int)).max() <= 2


def test_remove_is_opt_in(run, good):
    image, _ = marked(good)
    result = run(image, "--remove-mark", "--lossless")
    assert result.item["watermark_removed"] and "gemini_mark_removed" in result.codes
    again = run(synth.sheet(good, synth.MAGENTA), "--lossless")
    a = np.array(Image.open(result.out / "sheet.webp").convert("RGBA")).astype(int)
    b = np.array(Image.open(again.out / "sheet.webp").convert("RGBA")).astype(int)
    assert np.abs(a - b).max() <= 2


def test_mark_over_the_art(run):
    cells = synth.walk_cycle()
    cells[3] = synth.character(0, lift=4, dx=50)  # a boot sits under the expected mark position
    image, _ = marked([synth.walk_cycle() for _ in range(3)] + [cells])
    result = run(image, "--remove-mark")
    assert "mark_overlaps_art" in result.codes and result.item["watermark"]["overlaps_art_px"] > 0


def test_moved_mark_is_listed_but_not_judged(run, good):
    """No sourced score limit exists for a free search (criterion 36, provisional)."""
    image, _ = marked(good, profile="v1", size=48, x=924, y=924)
    result = run(image, "--remove-mark")
    assert result.item["watermark"] is None and result.item["watermark_candidate"]["score"] >= 0.6
    assert not result.item["watermark_removed"]


def test_clean_sheet_has_no_mark_warning_and_never_claims_unmarked(run, good):
    result = run(synth.sheet(good))
    assert "gemini_mark" not in result.codes
    text = json.dumps(result.payload, ensure_ascii=False)
    assert "워터마크 없" not in text and "no watermark" not in text.lower()


@pytest.mark.parametrize("height, judged", [(167, False), (168, True)])
def test_mark_on_a_small_image_is_listed_only(run, height, judged):
    """No listed Gemini output is narrower than 168px, so a star there is taken for artwork."""
    image, (x, y, size) = synth.add_mark(Image.new("RGBA", (768, height), synth.MAGENTA + (255,)))
    image.alpha_composite(synth.walk_cycle(128)[0], (40, 10))
    result = run(image, "--grid", "1x1", "--remove-mark", "--lossless")
    assert ("gemini_mark_removed" in result.codes) is judged
    assert result.item["watermark_removed"] is judged
    assert ("mark_on_small_image" in result.codes) is not judged
    if not judged:
        assert result.item["watermark"] is None and result.item["watermark_candidate"]["box"] == [x, y, size, size]
        assert "gemini_mark" not in result.codes
