"""Criteria 59-64: the mark recorded in the file, key colour left over, and the two see-through options.

Every record here is built by the test; no real file or record is kept in this repository.
"""

import hashlib
import io
import json
import struct
import zlib

import numpy as np
import pytest
from PIL import Image

import synth
from natjang import record, watermark

SIZE, SPOT = (1248, 832), (1104, 688)  # a measured size and its mark position


# --- a minimal Content Credentials writer

def _cbor(value):
    def head(major, number):
        if number < 24:
            return bytes([major << 5 | number])
        for info, width in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if number < 1 << 8 * width:
                return bytes([major << 5 | info]) + number.to_bytes(width, "big")

    if isinstance(value, int):
        return head(0, value)
    if isinstance(value, bytes):
        return head(2, len(value)) + value
    if isinstance(value, str):
        return head(3, len(value.encode())) + value.encode()
    if isinstance(value, list):
        return head(4, len(value)) + b"".join(map(_cbor, value))
    return head(5, len(value)) + b"".join(_cbor(k) + _cbor(v) for k, v in value.items())


def _box(kind, body):
    return struct.pack(">I", 8 + len(body)) + kind + body


def _super(label, *children):
    return _box(b"jumb", _box(b"jumd", bytes(16) + b"\x03" + label.encode() + b"\0") + b"".join(children))


def _chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _manifest(label, actions, digest=None, exclusion=(0, 0), hashes=1):
    assertions = [_super("c2pa.actions.v2", _box(b"cbor", _cbor(
        {"actions": [{"action": "c2pa.edited", "description": text} for text in actions]})))]
    if digest is not None:
        assertions += [_super("c2pa.hash.data", _box(b"cbor", _cbor(
            {"alg": "sha256", "hash": digest, "exclusions": [{"start": exclusion[0], "length": exclusion[1]}]})))] * hashes
    return _super(label, _super("c2pa.assertions", *assertions))


def signed(image, marks=1, *, extra=("Added imperceptible SynthId watermark.",), stretch=0, own=True, hashes=1):
    """PNG bytes carrying a record of `marks` visible marks. stretch widens the hash exclusion past the
    record's own chunk, as a forged file would to leave the picture out of the hash."""
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    png = buffer.getvalue()
    head, tail = png[:33], png[33:]  # signature + IHDR, then the rest

    def build(digest, length):
        manifests = [_manifest(f"m{i}", ["Added visible watermark"]) for i in range(marks - own)]
        manifests.append(_manifest("active", list(extra) + (["Added visible watermark"] if marks and own else []),
                                   digest, (33, length), hashes))
        return _chunk(b"caBX", _super("c2pa", *manifests))

    length = len(build(bytes(32), 0xFFFF)) - 0  # exclusion numbers keep their CBOR width
    length = len(build(bytes(32), length)) + stretch
    kept = head + tail[max(0, stretch):]
    return head + build(hashlib.sha256(kept).digest(), length) + tail


def starred(times=1, background=synth.GREEN, under=None, at=SPOT):
    """A 1248x832 sheet with one figure and `times` stars on top of each other."""
    image = Image.new("RGBA", SIZE, background + (255,))
    image.alpha_composite(synth.walk_cycle()[0], (100, 100))
    if under is not None:
        image.paste(under, (at[0] - 8, at[1] - 8))
    clean = image
    for _ in range(times):
        image, _ = synth.add_mark(image, "v2", 48, *at)
    return image, clean


def busy():
    """Art that hides a star from correlation."""
    pixels = np.random.default_rng(3).integers(0, 2, (16, 16), dtype=np.uint8) * 200
    return Image.fromarray(pixels).resize((64, 64), Image.NEAREST).convert("RGBA")


def removed_patch(result):
    keyed = np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA")).astype(int)
    return keyed[SPOT[1]:SPOT[1] + 48, SPOT[0]:SPOT[0] + 48]


ARGS = ("--grid", "1x1", "--motion", "other", "--keyed-png")


def test_record_is_read():
    data = signed(starred(2)[0], 2)
    assert record.read(data) == record.Record(2, True)
    assert record.read(data[:-20] + bytes(20)) == record.Record(2, False)  # pixels or end changed
    assert record.read(signed(starred()[0], 0)).marks == 0  # an invisible mark is not a visible one


@pytest.mark.parametrize("data", [b"", b"not a png", b"\x89PNG\r\n\x1a\n" + b"\xff" * 40,
                                  b"\x89PNG\r\n\x1a\n" + _chunk(b"caBX", b"\x00\x00\x00\x01jumb"),
                                  b"\x89PNG\r\n\x1a\n" + _chunk(b"caBX", _super("c2pa", _super("m"))) * 2,
                                  b"\x89PNG\r\n\x1a\n" + _chunk(b"caBX", _super("c2pa", _super(
                                      "m", _super("c2pa.actions", _box(b"cbor", b"\x9b" + b"\xff" * 8)))))])
def test_broken_records_are_no_record(data):
    assert record.read(data) in (None, record.Record(0, False))


def test_exclusion_reaching_into_the_picture_does_not_count():
    assert record.read(signed(starred()[0], stretch=40)).intact is False


@pytest.mark.parametrize("times", [1, 2])
def test_recorded_mark_is_removed_as_often_as_it_was_added(run, times):
    image, clean = starred(times)
    result = run(signed(image, times), *ARGS, "--remove-mark")
    mark = result.item["watermark"]
    assert mark["known_from"] == "file_record" and mark["removed"] and mark["passes"] == times
    assert mark["box"] == [*SPOT, 48, 48] and "mark_left_over" not in result.codes
    assert not removed_patch(result)[..., 3].any()  # nothing of the star is left on the backdrop


def test_a_recorded_mark_is_not_searched_for(run, monkeypatch):
    def never(*_):
        raise AssertionError("searched")

    monkeypatch.setattr(watermark, "find_moved", never)
    result = run(signed(starred()[0], 1), *ARGS, "--remove-mark")
    assert result.item["watermark"]["known_from"] == "file_record" and result.item["watermark"]["removed"]


@pytest.mark.parametrize("under", [None, "busy"])
def test_a_record_of_two_takes_one_off_when_only_one_star_is_there(run, under):
    """Wrong example: an input's star that the new output redrew away."""
    image, _ = starred(1, under=busy() if under else None)
    result = run(signed(image, 2), *ARGS, "--remove-mark")
    assert result.item["watermark"]["passes"] == 1


def test_a_record_cannot_put_a_star_where_the_pixels_are_too_dark(run):
    """Wrong example: an intact record on a sheet with no star at that spot."""
    image, _ = starred(0)
    result = run(signed(image), *ARGS, "--remove-mark")
    assert not result.item["watermark_removed"] and "mark_recorded_not_found" in result.codes


def test_recorded_mark_is_removed_even_where_the_score_is_low(run):
    image, clean = starred(1, under=busy())
    score = watermark.measured(np.array(image)).score
    assert score < 0.6  # without the record this is left alone
    plain = run(image, *ARGS, "--remove-mark")
    assert not plain.item["watermark_removed"]
    result = run(signed(image), *ARGS, "--remove-mark", "--despill", "off", "--key", "green")
    assert result.item["watermark_removed"] and result.item["watermark"]["passes"] == 1


def light():
    """Pale art: bright enough to hold a star, busy enough that the score of one stays low."""
    pixels = np.random.default_rng(3).integers(0, 2, (16, 16), dtype=np.uint8) * 80 + 160
    return Image.fromarray(pixels).resize((64, 64), Image.NEAREST).convert("RGBA")


def flat(level):
    return Image.new("RGBA", (64, 64), (level, level, level, 255))


def patch_change(result, before):
    keyed = np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA")).astype(int)
    box = np.s_[SPOT[1]:SPOT[1] + 48, SPOT[0]:SPOT[0] + 48]
    solid = keyed[box][..., 3] == 255
    return np.abs(keyed[box] - np.array(before).astype(int)[box])[solid].max(initial=0)


@pytest.mark.parametrize("case", ["edited", "forged", "two hashes"])
def test_a_record_that_no_longer_matches_is_ignored(run, case):
    """Wrong example: a star that only the record's gate would take off, in a file that is not the
    one the record was made for."""
    image, _ = starred(1, under=light())
    assert watermark.measured(np.array(image)).score < 0.6
    data = signed(image, stretch=40) if case == "forged" else signed(image, hashes=2) if case == "two hashes" \
        else signed(image)[:-12] + _chunk(b"tEXt", b"a\0b") + signed(image)[-12:]
    result = run(data, *ARGS, "--remove-mark")
    assert not result.item["watermark_removed"] and patch_change(result, image) <= 1


@pytest.mark.parametrize("level", [90, 160, 230])
def test_a_record_cannot_burn_a_star_into_flat_art(run, level):
    """Wrong example: an intact record over art that is bright enough but has no star."""
    image, _ = starred(0, under=flat(level))
    result = run(signed(image), *ARGS, "--remove-mark")
    assert not result.item["watermark_removed"] and "mark_recorded_not_found" in result.codes
    assert patch_change(result, image) <= 1


def test_a_mark_only_an_input_carried_is_not_taken_off(run):
    image, _ = starred(0, under=light())
    assert record.read(signed(image, 1, own=False)) == record.Record(0, True)


def test_a_clearer_star_elsewhere_wins(run):
    """Wrong example: a record must not send removal away from the star that is there."""
    for data in (signed, lambda image: image):
        image, _ = starred(0, under=light())
        image, (x, y, size) = synth.add_mark(image, "v1", 48, SIZE[0] - 80, SIZE[1] - 80)
        result = run(data(image), *ARGS, "--remove-mark")
        assert result.item["watermark"]["box"] == [x, y, size, size] and result.item["watermark_removed"]
        assert patch_change(result, image) <= 1


def test_star_shaped_art_that_is_too_dark_is_left_alone(run):
    """Wrong example: a dim sparkle drawn at the measured spot."""
    image, _ = starred(0, background=synth.MAGENTA, under=Image.new("RGBA", (64, 64), (40, 30, 60, 255)))
    alpha = watermark.alpha_map("v2", 48)
    pixels = np.array(image)
    box = np.s_[SPOT[1]:SPOT[1] + 48, SPOT[0]:SPOT[0] + 48]
    pixels[box][alpha > 0.2] = (75, 60, 100, 255)
    image = Image.fromarray(pixels)
    result = run(image, *ARGS, "--remove-mark")
    assert not result.item["watermark_removed"] and patch_change(result, image) <= 1


def test_a_star_left_over_is_said(run):
    """Two stars and no record: one comes off, the other stays and is reported."""
    image, _ = starred(2)
    result = run(image, *ARGS, "--remove-mark")
    assert result.item["watermark"]["passes"] == 1 and "mark_left_over" in result.codes


def test_many_hash_assertions_are_not_hashed_one_by_one():
    data = signed(starred()[0], hashes=2000)
    assert record.read(data) in (None, record.Record(1, False))


def test_recorded_mark_at_an_unknown_size_is_only_said(run):
    image = synth.sheet([synth.walk_cycle()])
    result = run(signed(image), "--remove-mark")
    assert "mark_recorded_not_found" in result.codes and not result.item["watermark_removed"]


def test_measured_spot_is_not_searched_around(run):
    """On art the best-scoring pixel is often a few pixels off; removing there leaves an outline."""
    for under in (None, busy()):
        image, _ = starred(1, under=under)
        mark = watermark.find(np.array(image))
        assert mark is None or mark.box == [*SPOT, 48, 48]


# --- key colour left over, and the two ways to clear it

GREY = np.array((128, 128, 128), float)


def hazy():
    """A figure, then smoke (grey mixed into the green at 20..70%), and a small gap between two bars."""
    image = synth.sheet([synth.walk_cycle()])
    pixels = np.array(image)
    for i, share in enumerate(np.linspace(0.2, 0.7, 60)):
        pixels[20:50, 300 + i, :3] = np.round(share * GREY + (1 - share) * np.array(synth.GREEN))
    pixels[100:140, 20:30, :3] = pixels[100:140, 42:52, :3] = (80, 50, 30)
    pixels[100:104, 30:42, :3] = pixels[136:140, 30:42, :3] = (80, 50, 30)
    pixels[104:136, 30:42, :3] = (60, 180, 40)  # backdrop seen through a narrow gap, shaded
    return Image.fromarray(pixels)


def keyed_of(result):
    return np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA")).astype(int)


def test_leftover_key_is_listed_and_not_judged(run):
    result = run(hazy(), "--grid", "4x1", "--keyed-png")
    left = result.item["key_leftover"]
    assert left["pixels"] >= 12 * 32 and [30, 104, 12, 32] in [spot["box"] for spot in left["boxes"]]
    note = next(w for w in result.payload["warnings"] if w["code"] == "key_leftover")
    assert note["level"] == "note" and note["source_grade"] == "provisional"
    assert result.item["metrics"]["key_leftover_px"] == left["pixels"]


def test_clean_sheet_has_no_leftover(run):
    cell = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    cell.paste((60, 90, 180, 255), (80, 60, 180, 210))
    result = run(synth.sheet([[cell, cell]]), "--grid", "2x1")
    assert "key_leftover" not in result.codes and result.item["metrics"]["key_leftover_px"] == 0


def test_clean_gaps_clears_the_gap_only_when_asked(run):
    before = keyed_of(run(hazy(), "--grid", "4x1", "--keyed-png"))
    assert (before[104:136, 30:42, 3] == 255).all()
    result = run(hazy(), "--grid", "4x1", "--keyed-png", "--clean-gaps")
    after = keyed_of(result)
    # (60,180,40) is green excess 120 of the backdrop's 255: 47% backdrop, so about 135 of 255 stays
    assert after[104:136, 30:42, 3] == pytest.approx(135, abs=6) and result.item["see_through"]["gap_px"] >= 12 * 32
    assert "key_leftover" not in result.codes
    assert (after[100:104, 20:52] == before[100:104, 20:52]).all()  # the bars are untouched


def test_clean_gaps_leaves_protected_art(run, tmp_path):
    mask = tmp_path / "keep.json"
    mask.write_text(json.dumps({"protect_boxes": [[30, 104, 12, 32]]}))
    after = keyed_of(run(hazy(), "--grid", "4x1", "--keyed-png", "--clean-gaps", "--mask-override", str(mask)))
    assert (after[104:136, 30:42] == [60, 180, 40, 255]).all()


def test_unmix_box_gives_smoke_back_as_grey_alpha(run, tmp_path):
    mask = tmp_path / "smoke.json"
    mask.write_text(json.dumps({"unmix_boxes": [[290, 10, 80, 50]]}))
    args = ("--grid", "4x1", "--keyed-png", "--mask-override", str(mask))
    result = run(hazy(), *args)
    after = keyed_of(result)
    for column, share in ((300, 0.2), (329, 0.45), (359, 0.7)):
        r, g, b, a = after[35, column]
        assert a == pytest.approx(share * 255, abs=8) and (r, g, b) == pytest.approx((128, 128, 128), abs=6)
    assert after[12, 292, 3] == 0 and result.item["see_through"]["box_px"] > 0  # plain backdrop stays empty
    outside = keyed_of(run(hazy(), "--grid", "4x1", "--keyed-png"))
    assert (after[104:136, 30:42] == outside[104:136, 30:42]).all()


def test_unmix_box_outside_the_image_is_refused(run, tmp_path):
    mask = tmp_path / "bad.json"
    mask.write_text(json.dumps({"unmix_boxes": [[0, 0, 5000, 5]]}))
    assert run(hazy(), "--grid", "4x1", "--mask-override", str(mask)).code == 1


def test_a_seed_stays_cleared_inside_an_unmix_box(run, tmp_path):
    mask = tmp_path / "both.json"
    mask.write_text(json.dumps({"extra_seeds": [[36, 120]], "unmix_boxes": [[20, 100, 40, 40]]}))
    after = keyed_of(run(hazy(), "--grid", "4x1", "--keyed-png", "--mask-override", str(mask)))
    assert not after[104:136, 30:42, 3].any()


def test_protected_key_colour_is_not_listed(run, tmp_path):
    mask = tmp_path / "keep.json"
    mask.write_text(json.dumps({"protect_boxes": [[30, 104, 12, 32]]}))
    result = run(hazy(), "--grid", "4x1", "--mask-override", str(mask))
    assert [30, 104, 12, 32] not in [spot["box"] for spot in (result.item.get("key_leftover") or {}).get("boxes", [])]


def test_unmix_after_removal_does_not_bring_the_star_back(run, tmp_path):
    mask = tmp_path / "star.json"
    mask.write_text(json.dumps({"unmix_boxes": [[SPOT[0] - 4, SPOT[1] - 4, 56, 56]]}))
    image, _ = starred(1)
    result = run(signed(image), *ARGS, "--remove-mark", "--mask-override", str(mask))
    assert result.item["watermark_removed"] and removed_patch(result)[..., 3].max() <= 8


def test_see_through_options_say_when_they_do_not_apply(run):
    image = synth.sheet([synth.walk_cycle()], None)
    result = run(image, "--clean-gaps")
    assert "unmix_not_applied" in result.codes and "see_through" not in result.item
