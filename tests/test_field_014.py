"""S79: what the PALDO012~015 pictures showed (1280x720 backgrounds, natjang's own frames folders).

Two independent slips, both on the ordinary paths the user runs:

- a star at the expected spot of a size whose spot was never measured is found and taken off by
  the ordinary path under --trust-mark-spot; no note may then say the spot was left alone;
- two frames folders natjang wrote with --frames-png stand on one output cell, so their size
  values are given without --same-scale although the tight crops measure differently.
"""

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang import limits, watermark

SPOT_1280 = (1143, 583, 48, 48)  # v2 48 of 1280x720, a size whose spot was never measured


def background(width=1280, height=720):
    """An opaque picture with softly textured ground; the expected spot is on a plain painted plate."""
    rng = np.random.default_rng(4)
    rgb = np.zeros((height, width, 3), np.float32) + (70, 100, 140)
    rgb += rng.standard_normal((height, width, 1)) * 2.0
    image = Image.fromarray(np.clip(np.round(rgb), 0, 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(image)
    draw.rectangle([1080, 520, 1260, 700], fill=(205, 175, 115))
    draw.rectangle([1100, 540, 1120, 690], fill=(150, 110, 70))
    return image


def process(run, image, *extra):
    return run(image, "--parts", "--keyed-png-only", "--key", "transparent", *extra)


def test_a_star_found_at_an_unmeasured_expected_spot_leaves_no_empty_spot_note(run):
    image = background()
    marked, at = synth.add_mark(image, "v2", 48)
    assert at == SPOT_1280[:3] and (1280, 720) not in watermark.MEASURED_SPOTS
    result = process(run, marked, "--trust-mark-spot")
    assert result.item["watermark_removed"] and result.item["watermark"]["box"] == list(SPOT_1280)
    assert "mark_spot_unknown" not in result.codes and "mark_possible" not in result.codes
    assert {"gemini_mark_removed", "mark_overlaps_art"} <= result.codes


def test_trusting_an_empty_unmeasured_spot_still_says_so(run):
    result = process(run, background(), "--trust-mark-spot")
    assert not result.item["watermark_removed"] and "mark_spot_unknown" in result.codes


def test_a_weak_star_left_at_an_unmeasured_spot_is_said_and_left(run):
    """The note tells what trust did not do: here the match is too weak to take off."""
    image = background()
    marked = synth.add_mark(image, "v2", 48)[0].convert("RGB")
    pixels = np.asarray(marked).astype(np.float32)
    rng = np.random.default_rng(9)
    pixels += rng.standard_normal(pixels.shape[:2] + (1,)) * 20.0
    weak = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8), "RGB")
    found = watermark.find(np.asarray(weak.convert("RGBA")))
    assert found is not None and limits.MARK_SCORE.value <= found.score < limits.MARK_SNAP.value
    result = process(run, weak, "--trust-mark-spot")
    assert not result.item["watermark_removed"] and "mark_spot_unknown" in result.codes
