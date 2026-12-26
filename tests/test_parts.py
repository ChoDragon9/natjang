"""Criteria 71-76: parts sheets, keyed PNG only, eroding the edge, the rim measure, impossible stars.

Synthetic pictures only; every check has an input that is wrong on purpose."""

import io
import json

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

import synth
from natjang import chroma, watermark
from natjang.cli import main

WOOD = (120, 80, 50)
FRAME_CODES = {"several_figures", "directions_unnamed", "grid_guessed", "grid_mismatch", "upscaled", "downscaled",
               "touches_edge", "near_duplicate", "baseline_jitter"}


def slab(*inside, size=512, background=synth.MAGENTA, colour=WOOD, blur=0.0):
    """One block with rectangles (box, colour) painted in it."""
    image = Image.new("RGB", (size, size), background)
    draw = ImageDraw.Draw(image)
    draw.rectangle([size // 6, size // 6, size * 5 // 6, size * 5 // 6], fill=colour)
    for box, paint in inside:
        draw.rectangle(box, fill=paint)
    return image.filter(ImageFilter.GaussianBlur(blur)) if blur else image


def two_parts(size=256):
    image = Image.new("RGB", (size, size), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.ellipse([20, 30, 100, 110], fill=WOOD)
    draw.rectangle([140, 120, 230, 220], fill=(60, 90, 180))
    return image


def keyed(result):
    return np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA"))


def names(result):
    return sorted(p.name for p in result.out.rglob("*")) if result.out.exists() else []


# ---------------------------------------------------------------- 71 small and shaded pockets are said

def test_pockets_under_the_limit_are_listed_and_can_be_removed(run):
    image = slab(([120, 120, 122, 122], synth.MAGENTA), ([200, 200, 202, 204], synth.MAGENTA))
    result = run(image, "--grid", "1x1", "--keyed-png")
    assert result.item["holes_kept"]["pixels"] == 9 + 15 and result.item["key_leftover"]["pixels"] == 24
    cleared = run(image, "--grid", "1x1", "--keyed-png", "--hole-min-px", "1")
    assert cleared.item["holes_removed"]["pixels"] == 24 and not keyed(cleared)[120:123, 120:123].any()


def test_shaded_pocket_is_listed_whole_and_a_seed_empties_it(run, tmp_path):
    image = slab(([200, 200, 239, 239], (231, 47, 205)))  # 74 from the key: not a hole by colour
    result = run(image, "--parts")
    assert "holes_kept" not in result.item and result.item["key_leftover"]["pixels"] == 1600
    hazy = run(image, "--parts", "--clean-gaps")
    assert 60 < keyed(hazy)[220, 220, 3] < 140  # the shade is taken for a dark film: it stays, see-through
    mask = tmp_path / "seed.json"
    mask.write_text(json.dumps({"extra_seeds": [[220, 220]]}))
    empty = run(image, "--parts", "--mask-override", str(mask))
    assert not keyed(empty)[200:240, 200:240].any() and "key_leftover" not in empty.item


# ---------------------------------------------------------------- 72 the rim behind the repaired pixels

def test_wide_rim_shows_in_the_band_not_in_the_outermost_pixel(run):
    soft = run(slab(blur=3, colour=(60, 60, 60)), "--parts", "--despill", "strong")
    assert soft.item["chroma_fringe"] == 0.0           # what misled the user
    assert soft.item["chroma_fringe_band"] > 0.2 and soft.item["metrics"]["chroma_fringe_band"] > 0.2
    crisp = run(slab(colour=(60, 60, 60)), "--parts", "--despill", "strong")
    assert crisp.item["chroma_fringe_band"] == 0.0
    assert soft.code == crisp.code == 0                # a value, never a verdict


def test_art_of_the_key_colour_raises_the_band_too(run):
    """The known limit: from colour alone a pink part and a rim look the same."""
    assert run(slab(colour=(200, 90, 180)), "--parts").item["chroma_fringe_band"] > 0.4


# ---------------------------------------------------------------- 73 --erode-edge

def test_erode_takes_the_tinted_rim_and_says_what_vanished(run):
    image = slab(blur=0.7)
    ImageDraw.Draw(image).line([20, 20, 60, 20], fill=(20, 20, 20), width=2)  # a loose hair: lost on purpose
    before, result = run(image, "--parts"), run(image, "--parts", "--erode-edge", "1")
    a, b = keyed(before), keyed(result)

    def tint(rgba):  # how far the outermost visible pixels on one side are from the art colour
        row = rgba[256]
        first = int(np.argmax(row[:, 3] >= 16))
        return int(np.abs(row[first, :3].astype(int) - WOOD).max())

    assert tint(b) < tint(a) and (b[..., 3] <= a[..., 3]).all()
    assert (b[100:400, 100:400] == a[100:400, 100:400]).all()  # nothing inside changes
    assert a[18:23, 20:61].any() and not b[18:23, 20:61].any()
    assert result.item["edge_eroded"]["pieces_lost"] == 1 and "edge_eroded" in result.codes
    assert (b[b[..., 3] == 0] == 0).all()
    assert "edge_eroded" not in before.item  # off unless asked


def test_erode_keeps_protected_art_and_the_picture_border(run, tmp_path):
    image = slab()
    draw = ImageDraw.Draw(image)
    draw.line([20, 20, 60, 20], fill=(20, 20, 20), width=2)
    draw.rectangle([0, 200, 100, 300], fill=WOOD)  # runs off the left side of the picture
    mask = tmp_path / "keep.json"
    mask.write_text(json.dumps({"protect_boxes": [[20, 19, 41, 2]]}))
    out = keyed(run(image, "--parts", "--erode-edge", "2", "--mask-override", str(mask)))
    assert (out[19:21, 20:61, 3] == 255).all() and (out[210:290, 0, 3] == 255).all()


def test_erode_works_on_an_already_transparent_picture(run):
    image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle([60, 60, 159, 159], fill=WOOD + (255,), outline=synth.MAGENTA + (255,))
    assert run(image, "--parts").item["chroma_fringe"] == 1.0
    result = run(image, "--parts", "--erode-edge", "1")
    assert result.item["chroma_fringe"] == 0.0 and (keyed(result)[..., 3] > 0).sum() == 98 * 98


@pytest.mark.parametrize("bad", ["0", "9", "x"])
def test_erode_refuses_bad_numbers(run, bad):
    with pytest.raises(SystemExit) as stop:
        run(slab(), "--erode-edge", bad)
    assert stop.value.code == 2


# ---------------------------------------------------------------- 74 --keyed-png-only

def test_keyed_png_only_writes_one_file_and_keeps_the_checks(run):
    usual = run(two_parts(), "--grid", "1x1", "--keyed-png")
    result = run(two_parts(), "--grid", "1x1", "--keyed-png-only")
    assert names(result) == ["sheet_keyed.png"] and result.payload["outputs"] == [str(result.out / "sheet_keyed.png")]
    assert (keyed(result) == keyed(usual)).all()
    assert "manifest" not in result.payload and "output" not in result.item
    assert "several_figures" in result.codes and result.code == 3


@pytest.mark.parametrize("size, code", [(512, "downscaled"), (128, "upscaled")])
def test_nothing_is_said_to_be_resized_when_nothing_is(run, size, code):
    assert code in run(slab(size=size), "--grid", "1x1", "--keyed-png").codes
    assert code not in run(slab(size=size), "--grid", "1x1", "--keyed-png-only").codes


def test_keyed_png_only_leaves_an_earlier_run_alone(tmp_path, capsys):
    source, out = tmp_path / "a.png", tmp_path / "out"
    slab().save(source)
    args = ["process", str(source), "--out-dir", str(out), "--grid", "1x1", "--json"]
    main(args)
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    assert main([*args, "--keyed-png-only"]) == 0
    capsys.readouterr()
    assert main([*args, "--keyed-png-only"]) == 1  # the name is taken now
    assert "output_exists" in capsys.readouterr().out
    assert main([*args, "--keyed-png-only", "--force"]) == 0
    after = {p.name: p.read_bytes() for p in out.iterdir()}
    assert after.pop("a_keyed.png") and after == before


def test_empty_picture_writes_nothing(run):
    result = run(Image.new("RGB", (256, 256), synth.MAGENTA), "--parts")
    assert result.code == 4 and "no_art" in result.codes and names(result) == []


# ---------------------------------------------------------------- 75 --parts

def test_parts_turns_off_frame_checks_only(run):
    usual = run(two_parts(240), "--grid", "1x1")
    assert {"several_figures", "upscaled", "directions_unnamed"} <= usual.codes and usual.code == 3
    result = run(two_parts(240), "--parts")
    assert not FRAME_CODES & result.codes and result.code == 0 and names(result) == ["sheet_keyed.png"]
    assert [w["level"] for w in result.payload["warnings"] if w["code"] == "parts_checks_off"] == ["note"]


def test_parts_still_warns_about_keying_and_the_mark(run):
    pink = run(slab(colour=(200, 60, 180)), "--parts")
    assert pink.code == 3 and {"key_coloured_art", "key_leftover"} <= pink.codes
    starred, _ = synth.add_mark(slab(size=1024).convert("RGBA"))
    marked = run(starred, "--parts")
    assert marked.code == 3 and "gemini_mark" in marked.codes and "mark_too_dark" not in marked.codes
    assert "strip.png" not in json.dumps(marked.payload)  # no such file in this mode
    assert run(slab(background=(255, 255, 255)), "--parts").code == 1  # a white backdrop is still refused


def test_one_note_for_a_whole_folder(tmp_path, capsys):
    folder = tmp_path / "in"
    folder.mkdir()
    for i in range(3):
        two_parts().save(folder / f"p{i}.png")
    assert main(["process", str(folder), "--out-dir", str(tmp_path / "out"), "--parts", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [w["code"] for w in payload["warnings"]] == ["parts_checks_off"] and len(payload["outputs"]) == 3


@pytest.mark.parametrize("args", [("--parts", "--grid", "2x2"), ("--parts", "--frames-png"), ("--parts", "--min-cc-px", "5"),
                                  ("--keyed-png-only", "--lossless"), ("--keyed-png-only", "--max-bytes", "9")])
def test_options_that_would_be_ignored_are_refused(run, args):
    with pytest.raises(SystemExit) as stop:
        run(slab(), *args)
    assert stop.value.code == 2


def test_inspect_parts_has_nothing_to_write(run, tmp_path):
    assert run(two_parts(), "--parts", command="inspect").code == 0
    with pytest.raises(SystemExit):
        run(two_parts(), "--parts", "--out-dir", str(tmp_path / "x"), command="inspect")


# ---------------------------------------------------------------- 76 a star where none can be

def pearl():
    """A light dot where the mark would be, on a backdrop with no green in it. Blending white leaves
    green in every star pixel, so this cannot be a mark, though it correlates like one."""
    image = slab()
    ImageDraw.Draw(image).ellipse([444, 444, 467, 467], fill=(250, 240, 235))
    return image.convert("RGBA")


def test_impossible_star_is_said_and_never_removed(run):
    image = pearl()
    found = watermark.find(np.array(image))
    assert found.score >= 0.6  # confident enough to have been taken off before
    result = run(image, "--parts", "--remove-mark")
    assert {"gemini_mark", "mark_too_dark", "mark_uncertain"} <= result.codes and result.code == 3  # still a warning
    assert (keyed(result)[448:464, 448:464] == [250, 240, 235, 255]).all()  # the dot is as it was
    assert not result.item["watermark_removed"] and result.item["watermark"]["too_dark_share"] > 0.1
    note = next(w for w in result.payload["warnings"] if w["code"] == "mark_too_dark")
    assert note["level"] == "note" and note["source_grade"] == "provisional"


def test_real_star_is_not_called_too_dark(run):
    starred, _ = synth.add_mark(slab(size=1024).convert("RGBA"))
    result = run(starred, "--parts", "--remove-mark")
    assert result.item["watermark_removed"] and result.item["watermark"]["too_dark_share"] == 0
    assert "mark_too_dark" not in result.codes


def test_erode_function_counts():
    rgba = np.zeros((9, 9, 4), np.uint8)
    rgba[2:7, 2:7] = 255
    assert chroma.erode_edge(rgba, 1) == (25 - 9, 0) and (rgba[..., 3] > 0).sum() == 9
    assert chroma.erode_edge(rgba, 2) == (9, 1)


# ---------------------------------------------------------------- after review

@pytest.mark.parametrize("name,extra", [("s.jpg", {"quality": 75}), ("s.jpg", {"quality": 95}), ("s.webp", {"quality": 90})])
def test_a_real_star_in_a_lossy_file_is_still_removed(run, name, extra):
    image = Image.new("RGB", (1024, 1024), synth.GREEN)
    ImageDraw.Draw(image).rectangle([300, 300, 600, 600], fill=WOOD)
    marked, _ = synth.add_mark(image)
    buffer = io.BytesIO()
    marked.convert("RGB").save(buffer, "JPEG" if name.endswith("jpg") else "WEBP", **extra)
    result = run(buffer.getvalue(), "--grid", "1x1", "--remove-mark", name=name)
    assert "gemini_mark_removed" in result.codes and "mark_too_dark" not in result.codes


def test_erode_does_not_hide_art_cut_at_the_cell_edge(run):
    image = Image.new("RGB", (1024, 512), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.rectangle([100, 100, 511, 400], fill=WOOD)
    draw.rectangle([600, 100, 900, 400], fill=WOOD)
    plain = run(image, "--grid", "2x1", "--keyed-png-only")
    eroded = run(image, "--grid", "2x1", "--keyed-png-only", "--erode-edge", "2")
    for result in (plain, eroded):
        assert result.payload["status"] == "warn" and {"touches_edge", "grid_mismatch"} <= result.codes


def test_erode_does_not_spread_see_through_art_inward():
    picture = np.zeros((200, 200, 4), np.uint8)
    picture[20:180, 20:180] = (120, 80, 50, 255)
    picture[60:140, 60:140, 3] = 60   # a window
    picture[100, 40, 3] = 40          # one faint pixel
    before = picture[..., 3].copy()
    chroma.erode_edge(picture, 8)
    assert (picture[40:160, 40:160, 3] == before[40:160, 40:160]).all()
    assert not picture[20:28, :, 3].any() and picture[29, 100, 3] == 255  # the outline still comes in


@pytest.mark.parametrize("mode", ["--parts", "--keyed-png-only"])
def test_an_old_keyed_png_left_behind_is_said(tmp_path, capsys, mode):
    good, empty = tmp_path / "a", tmp_path / "b"
    good.mkdir(), empty.mkdir()
    two_parts().save(good / "s.png")
    Image.new("RGB", (256, 256), synth.MAGENTA).save(empty / "s.png")
    for folder in (good, empty):
        main(["process", str(folder / "s.png"), "--out-dir", str(tmp_path / "out"), mode, "--grid", "1x1", "--force",
              "--json"] if mode == "--keyed-png-only" else
             ["process", str(folder / "s.png"), "--out-dir", str(tmp_path / "out"), mode, "--force", "--json"])
        payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "fail" and "stale_output" in {w["code"] for w in payload["warnings"]}


@pytest.mark.parametrize("args", [("--parts", "--match-height", "0"), ("--parts", "--padding", "9"),
                                  ("--parts", "--preset", "vfx"), ("--parts", "--motion", "idle"),
                                  ("--parts", "--cell", "256"), ("--parts", "--directions", "S"),
                                  ("--parts", "--frames", "1"), ("--keyed-png-only", "--q", "82")])
def test_more_options_that_would_be_ignored_are_refused(run, args):
    with pytest.raises(SystemExit) as stop:
        run(two_parts(), *args)
    assert stop.value.code == 2


def test_keyed_png_only_does_not_fail_on_padding(run):
    image = Image.new("RGB", (1600, 40), synth.MAGENTA)
    ImageDraw.Draw(image).rectangle([100, 5, 1500, 34], fill=WOOD)
    result = run(image, "--grid", "1x1", "--keyed-png-only")
    assert result.payload["status"] != "error" and (result.out / "sheet_keyed.png").is_file()


def test_pack_reads_the_strip_name_of_a_keyed_png(tmp_path, capsys):
    pixels = np.zeros((32, 96, 4), np.uint8)
    pixels[8:24, 8:24] = pixels[8:24, 40:56] = pixels[8:24, 72:88] = (120, 80, 50, 255)
    (tmp_path / "in").mkdir()
    Image.fromarray(pixels).save(tmp_path / "in" / "hero_anim_3f_keyed.png")
    main(["pack", str(tmp_path / "in"), "--out", str(tmp_path / "a.webp"), "--json"])
    assert json.loads(capsys.readouterr().out)["metrics"]["sprites"] == 3


def test_erode_keeps_a_piece_with_its_own_frame(run):
    image = Image.new("RGB", (512, 256), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 60, 180, 200], fill=WOOD)
    draw.rectangle([180, 120, 250, 122], fill=WOOD)   # a thin arm
    draw.rectangle([250, 100, 300, 125], fill=(60, 90, 180))  # holding something over the grid line
    draw.rectangle([330, 60, 470, 200], fill=WOOD)
    result = run(image, "--grid", "2x1", "--frames-png", "--erode-edge", "2")
    frames = json.loads((result.out / "sheet.frames.json").read_text())["frames"]
    second = np.array(Image.open(result.out / "sheet_frames" / frames[1]["file"].split("/")[-1]).convert("RGBA"))
    blue = (second[..., 2] > 140) & (second[..., 0] < 100) & (second[..., 3] > 128)
    assert not blue.any()


def test_hole_places_survive_erode(run):
    image = Image.new("RGB", (512, 256), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    for left in (60, 316):
        draw.rectangle([left, 60, left + 130, 200], fill=WOOD)
        draw.rectangle([left + 40, 100, left + 79, 139], fill=synth.MAGENTA)
    result = run(image, "--grid", "2x1", "--erode-edge", "4")
    assert [len(spot["out"]) for spot in result.item["holes_removed"]["boxes"]] == [1, 1]
