"""Seeds that leaked into art, places given in output pixels, renaming and choosing close-ups.

Synthetic pictures only; every check has an input that is wrong on purpose."""

import json

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang import segment
from natjang.cli import main
from test_atlas import blob, call, codes, error_code, frames_json, save

SHADE, STEEL = (22, 70, 28), (44, 54, 42)  # shaded backdrop and dark art: 32 apart, inside the 48 of a seed


def _override(tmp_path, data):
    path = tmp_path / "mask.json"
    path.write_text(json.dumps(data))
    return str(path)


def _keyed(result):
    return np.array(Image.open(result.out / "sheet_keyed.png").convert("RGBA"))


def _shaded(background=synth.GREEN, shade=SHADE, steel=STEEL):
    """A dark block with a shaded gap in it."""
    image = Image.new("RGB", (256, 256), background)
    draw = ImageDraw.Draw(image)
    draw.rectangle([60, 40, 190, 220], fill=steel)
    draw.rectangle([110, 100, 139, 119], fill=shade)
    return image


# ---------------------------------------------------------------- seeds

@pytest.mark.parametrize("colours", [(), (synth.MAGENTA, (70, 22, 68), (54, 43, 52))])
def test_a_seed_on_shaded_backdrop_does_not_eat_dark_art(run, tmp_path, colours):
    result = run(_shaded(*colours), "--grid", "1x1", "--keyed-png", "--mask-override",
                 _override(tmp_path, {"extra_seeds": [[120, 110]]}))
    keyed = _keyed(result)
    assert not keyed[100:120, 110:140].any()          # the gap goes
    assert keyed[60, 100, 3] == keyed[200, 180, 3] == 255  # the block, one colour step away, stays
    seed = result.item["mask_override"]["seeds"][0]
    assert seed == {"at": [120, 110], "key_coloured": True, "removed_px": 600, "spared_px": 131 * 181 - 600}
    assert result.item["metrics"]["seeded_px"] == 600


def test_a_seed_on_another_colour_still_takes_everything_similar(run, tmp_path):
    result = run(_shaded(), "--grid", "1x1", "--mask-override", _override(tmp_path, {"extra_seeds": [[70, 50]]}))
    seed = result.item["mask_override"]["seeds"][0]
    assert not seed["key_coloured"] and seed["spared_px"] == 0 and seed["removed_px"] == 131 * 181


def test_seeded_pixels_are_null_without_an_override(run, good):
    assert run(synth.sheet(good[:1])).item["metrics"]["seeded_px"] is None


# ---------------------------------------------------------------- protect boxes

def test_backdrop_kept_by_a_protect_box_is_said(run, tmp_path):
    image = _shaded(steel=(150, 80, 40))
    wide = run(image, "--grid", "1x1", "--keyed-png", "--mask-override",
               _override(tmp_path, {"protect_boxes": [[50, 100, 40, 20]]}))
    assert _keyed(wide)[110, 55, 3] == 255  # the box keeps every pixel, backdrop included
    assert wide.item["mask_override"]["protected_backdrop_px"] == 10 * 20
    note = next(w for w in wide.payload["warnings"] if w["code"] == "backdrop_in_protect_box")
    assert note["level"] == "note" and note["value"] == 200
    tight = run(image, "--grid", "1x1", "--mask-override", _override(tmp_path, {"protect_boxes": [[60, 100, 40, 20]]}))
    assert "backdrop_in_protect_box" not in tight.codes


def test_an_enclosed_gem_in_a_protect_box_is_not_called_backdrop(run, tmp_path):
    image = _shaded(shade=(20, 230, 30))
    result = run(image, "--grid", "1x1", "--mask-override", _override(tmp_path, {"protect_boxes": [[105, 95, 40, 30]]}))
    assert "backdrop_in_protect_box" not in result.codes


# ---------------------------------------------------------------- places

def test_hole_boxes_are_also_given_in_the_output_sheet(run):
    """Figures standing in different places in their cells: one factor for the whole sheet cannot be right."""
    image = Image.new("RGB", (1024, 512), synth.GREEN)
    draw = ImageDraw.Draw(image)
    for left, top in ((60, 40), (700, 130)):
        draw.rectangle([left, top, left + 200, top + 300], fill=(150, 80, 40))
        draw.rectangle([left + 80, top + 100, left + 119, top + 159], fill=synth.GREEN)
    result = run(image, "--grid", "2x1", "--lossless")
    sheet = np.array(Image.open(result.item["output"]).convert("RGBA"))
    boxes = result.item["holes_removed"]["boxes"]
    assert len(boxes) == 2
    shifts = set()
    for spot in boxes:
        (x, y, w, h), = spot["out"]
        assert abs(w - 20) <= 2 and abs(h - 30) <= 2                       # half size
        assert (sheet[y + 2:y + h - 2, x + 2:x + w - 2, 3] < 16).all()     # empty inside
        assert (sheet[y + h // 2, [x - 3, x + w + 3], 3] == 255).all()     # art on both sides
        shifts.add((x - spot["box"][0] // 2, y - spot["box"][1] // 2))
    assert len(shifts) == 2


def test_all_boxes_lifts_the_cap(run):
    image = Image.new("RGB", (256, 256), synth.GREEN)
    draw = ImageDraw.Draw(image)
    draw.rectangle([20, 20, 235, 235], fill=(60, 90, 180))
    for i in range(25):
        x, y = 30 + i % 5 * 40, 30 + i // 5 * 40
        draw.rectangle([x, y, x + 5, y + 5], fill=synth.GREEN)
    capped, full = run(image, "--grid", "1x1"), run(image, "--grid", "1x1", "--all-boxes")
    assert len(capped.item["holes_removed"]["boxes"]) == 20
    assert len(full.item["holes_removed"]["boxes"]) == full.item["holes_removed"]["count"] == 25

    def message(result):
        return next(w["message"] for w in result.payload["warnings"] if w["code"] == "holes_removed")
    assert "--all-boxes" in message(capped) and "곳만" not in message(full)
    kept = run(image, "--grid", "1x1", "--key-mode", "floodfill", "--all-boxes")
    assert len(kept.item["holes_kept"]["boxes"]) == len(kept.item["key_leftover"]["boxes"]) == 25


def test_two_figures_in_a_cell_are_boxed(run):
    image = Image.new("RGB", (512, 256), synth.GREEN)
    draw = ImageDraw.Draw(image)
    draw.rectangle([60, 60, 180, 200], fill=(150, 80, 40))
    draw.rectangle([290, 60, 380, 200], fill=(150, 80, 40))
    draw.rectangle([420, 120, 469, 199], fill=(60, 80, 160))
    draw.rectangle([400, 80, 404, 84], fill=(60, 80, 160))  # a speck is not a figure
    result = run(image, "--grid", "2x1")
    assert result.item["several_figures"] == [{"cell": "r0c1", "boxes": [[290, 60, 91, 141], [420, 120, 50, 80]]}]
    assert next(w for w in result.payload["warnings"] if w["code"] == "several_figures")["value"] == 2


def test_blank_mask_has_no_figures():
    assert segment.pose_blobs(np.zeros((9, 9), bool)) == []


# ---------------------------------------------------------------- pack: cell, origin, names

def test_the_uncropped_cell_can_be_rebuilt_from_the_atlas(tmp_path):
    frames_json(tmp_path / "p")
    out = tmp_path / "a.png"
    call("pack", tmp_path / "p", "--out", out)
    sprite = json.loads((tmp_path / "a.json").read_text())["sprites"]["s/S/0"]
    assert [sprite[k] for k in ("ow", "oh", "ox", "oy")] == [100, 100, 35, 50]
    assert (sprite["ox"] + sprite["ax"], sprite["oy"] + sprite["by"]) == (50.5, 90)


def test_rename_map_names_sprites_and_their_animations(tmp_path):
    frames_json(tmp_path / "p")
    names = tmp_path / "names.json"
    names.write_text(json.dumps({"s/S/0": "새이름", "s/S/1": "s/S/0"}))  # a swap through a taken name is fine
    out = tmp_path / "a.webp"
    result = call("pack", tmp_path / "p", "--out", out, "--rename-map", names)
    data = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert result["status"] == "pass" and set(data["sprites"]) == {"새이름", "s/S/0"}
    assert data["animations"]["s/S"]["frames"] == ["s/S/0", "새이름"]
    assert call("pack", "--check", tmp_path / "a.json")["status"] == "pass"


@pytest.mark.parametrize("wrong,code", [
    ({"s/S/9": "x"}, "bad_rename_map"), ({}, "bad_rename_map"), ({"s/S/0": " "}, "bad_rename_map"),
    ({"s/S/0": 3}, "bad_rename_map"), ({"s/S/0": "s/S/1"}, "duplicate_name"),
    ({"s/S/0": "x", "s/S/1": "x"}, "duplicate_name")])
def test_wrong_rename_maps_write_nothing(tmp_path, wrong, code):
    frames_json(tmp_path / "p")
    names = tmp_path / "names.json"
    names.write_text(json.dumps(wrong))
    assert error_code("pack", tmp_path / "p", "--out", tmp_path / "a.webp", "--rename-map", names) == code
    assert not (tmp_path / "a.webp").exists() and not (tmp_path / "a.json").exists()


# ---------------------------------------------------------------- close-ups

@pytest.fixture
def many(tmp_path):
    for i in range(30):
        save(blob(20, 20, (40, 40, 200)), tmp_path / "in" / f"s{i}.png")
    save(np.concatenate([blob(20, 20)] * 3, axis=1), tmp_path / "in" / "run_anim_3f.png")
    call("pack", tmp_path / "in", "--out", tmp_path / "a.webp")
    return ["preview", tmp_path / "a.webp", "--manifest", tmp_path / "a.json", "--out", tmp_path / "v.png"]


def test_focus_and_all_zooms_choose_what_is_enlarged(many):
    everything = call(*many, "--zoom-edges", "--all-zooms")
    zoom = everything["items"][0]["zoom"]
    assert zoom["shown"] == zoom["of"] == 33 and "zoom_partial" not in codes(everything)
    chosen = call(*many, "--zoom-edges", "--focus", "s29", "--focus", "run", "--force")
    assert {c["sprite"] for c in chosen["items"][0]["zoom"]["crops"]} == {"s29", "run/0", "run/1", "run/2"}


def test_wrong_focus_is_refused(many):
    assert error_code(*many, "--zoom-edges", "--focus", "s2x") == "focus_not_found"
    with pytest.raises(SystemExit) as stop:
        call(*many, "--focus", "s1")
    assert stop.value.code == 2
    with pytest.raises(SystemExit):
        call(*many, "--all-zooms")


def test_rename_map_is_not_for_check(tmp_path):
    with pytest.raises(SystemExit) as stop:
        main(["pack", "--check", "a.json", "--rename-map", "n.json"])
    assert stop.value.code == 2
