"""Criteria 5-13: background, matte, transparency."""

import io

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

import synth
from natjang import anchor, chroma, limits, pack, segment


def rgba(image):
    return np.array(image.convert("RGBA"))


def kind(image):
    return chroma.detect_background(rgba(image)).kind


def test_background_kinds():
    cells = [synth.walk_cycle()]
    assert kind(synth.sheet(cells, synth.GREEN)) == "green"
    assert kind(synth.sheet(cells, synth.MAGENTA)) == "magenta"
    assert kind(synth.sheet(cells, None)) == "transparent"
    for off in [(35, 183, 27), (8, 162, 24)]:
        assert kind(synth.sheet(cells, off)) == "green", off
    assert kind(synth.sheet(cells, (216, 46, 147))) == "magenta"


def test_unknown_background_fails(run, good):
    checker = Image.new("RGB", (1024, 1024), (255, 255, 255))
    draw = ImageDraw.Draw(checker)
    for y in range(0, 1024, 32):
        for x in range((y // 32) % 2 * 32, 1024, 64):
            draw.rectangle([x, y, x + 31, y + 31], fill=(204, 204, 204))
    for image in (checker, synth.sheet(good, (255, 255, 255))):
        result = run(image)
        assert result.code == 1 and result.item["status"] == "error" and "background_unknown" in result.codes
        assert not (result.out / "sheet.webp").exists()


def test_art_over_the_corners(run, good):
    image = synth.sheet(good)
    draw = ImageDraw.Draw(image)
    for x, y in [(0, 0), (1004, 0), (0, 1004), (1004, 1004)]:
        draw.rectangle([x, y, x + 19, y + 19], fill=(20, 20, 20, 255))
    assert kind(image) == "green"


def test_green_costume_survives_green_screen():
    array = rgba(synth.sheet([synth.walk_cycle(body=(40, 150, 50))]))
    keyed = chroma.key_out(array, chroma.detect_background(array))
    assert tuple(keyed[140, 128]) == tuple(array[140, 128]) and keyed[140, 128, 1] > 140


def test_enclosed_hole_is_removed():
    image = synth.sheet([synth.walk_cycle()])
    draw = ImageDraw.Draw(image)
    draw.rectangle([110, 125, 146, 150], fill=(40, 40, 40, 255))
    draw.rectangle([118, 130, 138, 145], fill=(0, 255, 0, 255))  # key showing through a loop
    array = rgba(image)
    keyed = chroma.key_out(array, chroma.detect_background(array))
    assert keyed[137, 128, 3] == 0 and keyed[127, 128, 3] == 255


def test_faint_haze_does_not_join_cells():
    image = synth.sheet([synth.walk_cycle()], None)
    haze = np.array(image)
    band = haze[120:130, :, 3]
    band[band == 0] = 12  # below 16: counts as empty
    frames, findings = segment.split(haze, 4, 1)
    assert len(frames) == 4 and not findings


def test_fringe_warns_when_despill_is_off(run, monkeypatch):
    cells = []
    for cell in synth.walk_cycle():
        a = np.array(cell)
        solid = a[..., 3] > 127
        rim = ndimage.binary_dilation(solid, iterations=2) & ~solid
        a[rim] = (90, 200, 90, 255)  # greenish halo too far from the key for the hard cut
        cells.append(Image.fromarray(a))
    image = synth.sheet([cells])
    assert run(image).item["chroma_fringe"] == 0
    monkeypatch.setattr(limits, "DESPILL_MARGIN", limits.Limit(255, "precedent", "test: despill off"))
    result = run(image)
    assert "chroma_fringe" in result.codes and result.code == 3


def test_lossless_output_keeps_transparent_rgb_zero(run, good):
    result = run(synth.sheet(good), "--lossless")
    decoded = np.array(Image.open(result.out / "sheet.webp").convert("RGBA"))
    assert not decoded[..., :3][decoded[..., 3] == 0].any()
    assert result.item["webp"]["alpha0_rgb_nonzero"] == 0


def test_transparent_rgb_counter_catches_hidden_colour():
    hidden = np.zeros((32, 32, 4), np.uint8)
    hidden[..., 1] = 255  # green hiding under alpha 0
    _, stats = pack.encode(hidden, 85, True)
    assert stats["alpha0_rgb_nonzero"] == 32 * 32


def _place(cell):
    frames, _ = segment.split(cell, 1, 1)
    measured = [anchor.measure(f, "cell", cell.shape[1]) for f in frames]
    return anchor.place(measured, (cell.shape[1], cell.shape[0]), (100, 100), "other", 2).cells[(0, 0)]


def _soft_square(hidden):
    a = np.zeros((256, 256, 4), np.uint8)
    a[..., :3] = hidden
    a[61:190, 61:190] = (200, 40, 40, 128)
    return a


def test_hidden_colour_does_not_bleed_on_resize():
    assert np.array_equal(_place(_soft_square((0, 255, 0))), _place(_soft_square((0, 0, 0))))


def test_colour_is_premultiplied_once():
    out = _place(_soft_square((0, 0, 0)))
    centre = out[out[..., 3] > 100]
    assert np.abs(centre[:, :3].astype(int) - (200, 40, 40)).max() <= 4
    once_more = Image.frombytes("RGBA", (256, 256), Image.fromarray(_soft_square((0, 0, 0))).convert("RGBa").tobytes())
    wrong = _place(np.array(once_more))
    assert np.abs(wrong[wrong[..., 3] > 100][:, :3].astype(int) - (200, 40, 40)).max() > 50


def test_opaque_green_sheet_with_clear_border_is_still_keyed(good):
    image = synth.sheet(good)
    framed = np.array(image)
    framed[:9] = framed[-9:] = framed[:, :9] = framed[:, -9:] = 0
    assert chroma.detect_background(framed).kind == "green"


def test_bright_green_costume_is_kept_and_reported(run):
    result = run(synth.sheet([synth.walk_cycle(body=(40, 200, 50))]), "--lossless")
    assert "key_coloured_art" in result.codes and result.code == 3
    out = np.array(Image.open(result.out / "sheet.webp").convert("RGBA"))
    green = (out[..., 3] == 255) & (out[..., 1] > 180) & (out[..., 0] < 80)
    assert green.sum() > 4000


def test_key_colour_on_a_clear_edge_is_noted(run):
    cells = []
    for cell in synth.walk_cycle():
        a = np.array(cell)
        solid = a[..., 3] > 127
        a[ndimage.binary_dilation(solid, iterations=3) & ~solid] = (0, 255, 0, 255)
        cells.append(Image.fromarray(a))
    result = run(synth.sheet([cells], None))
    assert "edge_key_colour" in result.codes and result.code == 0
