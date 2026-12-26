"""Keying options, mask override, extra PNG outputs, alignment and the JSON additions.

Every check gets an input that is wrong on purpose, next to one that is right.
"""

import json

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang import chroma, limits, pipeline, segment
from natjang.cli import main

GEM = [118, 125, 20, 20]  # box inside the first figure's body, source px


def _with_gem(colour, background=synth.GREEN, box=GEM):
    image = synth.sheet([synth.walk_cycle()], background)
    x, y, w, h = box
    ImageDraw.Draw(image).rectangle([x, y, x + w - 1, y + h - 1], fill=colour + (255,))
    return image


def _png(path):
    return np.array(Image.open(path).convert("RGBA"))


def _write_json(tmp_path, data, name="mask.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    return str(path)


def _cut(image, **kwargs):
    array = np.array(image)
    return array, chroma.cut(array, chroma.detect_background(array), chroma.Keying(**kwargs))


# --- holes

@pytest.mark.parametrize("background,gem", [(synth.GREEN, (20, 230, 30)), (synth.MAGENTA, (235, 30, 225))])
def test_erased_gem_is_reported_with_its_place(run, background, gem):
    result = run(_with_gem(gem, background))
    holes = result.item["holes_removed"]
    assert holes["count"] == 1 and holes["pixels"] == 400
    assert holes["boxes"][0]["box"] == GEM and holes["boxes"][0]["distance"] > 20
    note = next(w for w in result.payload["warnings"] if w["code"] == "holes_removed")
    assert note["level"] == "note" and "--mask-override" in note["next_action"] and "floodfill" in note["next_action"]


def test_no_hole_no_report(run):
    image = Image.new("RGB", (256, 256), synth.GREEN)
    ImageDraw.Draw(image).rectangle([60, 40, 190, 220], fill=(120, 80, 40))
    result = run(image, "--grid", "1x1")
    assert result.item["holes_removed"] == {"count": 0, "pixels": 0, "boxes": []}
    assert "holes_removed" not in result.codes and "holes_kept" not in result.codes


def test_long_hole_list_is_capped_and_says_so(run):
    image = synth.sheet([[Image.new("RGBA", (256, 256), (0, 0, 0, 0))]])
    draw = ImageDraw.Draw(image)
    draw.rectangle([20, 20, 235, 235], fill=(60, 90, 180, 255))
    for i in range(25):
        x, y = 30 + i % 5 * 40, 30 + i // 5 * 40
        draw.rectangle([x, y, x + 5 + (i == 24), y + 5], fill=synth.GREEN + (255,))
    result = run(image, "--grid", "1x1")
    holes = result.item["holes_removed"]
    assert holes["count"] == 25 and len(holes["boxes"]) == limits.HOLES_LISTED.value
    assert holes["boxes"][0]["pixels"] == 42  # largest first
    assert "20곳만" in next(w for w in result.payload["warnings"] if w["code"] == "holes_removed")["message"]


def test_floodfill_keeps_the_gem_and_says_what_stayed():
    image = _with_gem((20, 230, 30))
    array, cut = _cut(image, mode="floodfill")
    x, y, w, h = GEM
    assert np.array_equal(cut.rgba[y:y + h, x:x + w], array[y:y + h, x:x + w])
    assert not cut.removed and cut.kept[0]["box"] == GEM
    assert cut.rgba[0, 0, 3] == 0  # the backdrop itself still goes


def test_hole_options_choose_which_holes_go():
    gem = _with_gem((20, 230, 30))   # distance about 44
    gap = _with_gem(synth.GREEN)     # distance 0
    assert not _cut(gem, hole_threshold=10)[1].removed and _cut(gem, hole_threshold=10)[1].kept
    assert _cut(gap, hole_threshold=10)[1].removed[0]["pixels"] == 400
    assert not _cut(gap, hole_min_px=401)[1].removed
    assert _cut(gap, hole_min_px=400)[1].removed


@pytest.mark.parametrize("args", [
    ["--hole-threshold", "0"], ["--hole-threshold", "49"], ["--hole-min-px", "0"], ["--key-mode", "global"],
    ["--key-mode", "floodfill", "--hole-min-px", "30"], ["--min-cc-px", "0"], ["--max-bytes", "0"],
    ["--key-color", "#0000FF"], ["--key", "green", "--key-color", "#FF00FF"], ["--despill", "max"],
    ["--remove-watermark", "yes"], ["--remove-mark", "--remove-watermark", "off"], ["--baseline-align", "top"]])
def test_wrong_options_are_usage_errors(tmp_path, capsys, args):
    with pytest.raises(SystemExit) as stop:
        main(["process", "x.png", "--out-dir", str(tmp_path), *args, "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert stop.value.code == 2 and payload["status"] == "error" and payload["outputs"] == []


# --- mask override

def test_protect_box_keeps_the_gem(run, tmp_path):
    image = _with_gem((20, 230, 30))
    path = _write_json(tmp_path, {"protect_boxes": [GEM]})
    before = open(path, "rb").read()
    result = run(image, "--mask-override", path, "--keyed-png")
    keyed, x, y = _png(result.out / "sheet_keyed.png"), GEM[0], GEM[1]
    assert (keyed[y:y + 20, x:x + 20] == (20, 230, 30, 255)).all()
    assert result.item["holes_removed"]["count"] == 0 and "key_coloured_art" not in result.codes
    assert result.item["mask_override"]["protected_px"] == 400
    assert open(path, "rb").read() == before


def test_remove_box_and_extra_seed(run, tmp_path):
    image = _with_gem((250, 240, 40))  # far from the key: normally stays
    assert _cut(image)[1].rgba[130, 125, 3] == 255
    for data in ({"remove_boxes": [GEM]}, {"extra_seeds": [[125, 130]]}):
        result = run(image, "--mask-override", _write_json(tmp_path, data), "--keyed-png")
        keyed = _png(result.out / "sheet_keyed.png")
        assert not keyed[125:145, 118:138].any()      # gone, colour too
        assert keyed[122, 128, 3] == 255               # and nothing beside it


def test_extra_seed_stops_at_a_protected_box():
    array = np.zeros((40, 40, 4), np.uint8)
    array[5:35, 5:35] = (200, 40, 40, 255)
    protect = np.zeros((40, 40), bool)
    protect[5:35, 20:35] = True
    cut = chroma.cut(array, chroma.Background("transparent"), chroma.Keying(protect=protect, seeds=[[6, 6]]))
    assert not cut.rgba[5:35, 5:20].any() and (cut.rgba[5:35, 20:35, 3] == 255).all()


@pytest.mark.parametrize("data", [
    "not json", "[]", {}, {"protect_boxes": []}, {"protect": [[0, 0, 1, 1]]}, {"protect_boxes": [0, 0, 1, 1]},
    {"protect_boxes": [[0, 0, 1]]}, {"protect_boxes": [[0, 0, 0, 5]]}, {"protect_boxes": [[-1, 0, 5, 5]]},
    {"protect_boxes": [[0, 0, 1.5, 5]]}, {"protect_boxes": [[0, 0, True, 5]]}, {"protect_boxes": [[1020, 0, 5, 5]]},
    {"extra_seeds": [[1024, 0]]}, {"protect_boxes": [[0, 0, 9, 9]], "remove_boxes": [[8, 8, 9, 9]]},
    {"protect_boxes": [[0, 0, 9, 9]], "extra_seeds": [[3, 3]]},
    {"files": {"other.png": {"extra_seeds": [[1, 1]]}}}, {"files": {}},
    {"files": {"sheet.png": {"extra_seeds": [[1, 1]]}}, "extra_seeds": [[1, 1]]},
    '{"extra_seeds": [[1,1]], "extra_seeds": [[2,2]]}'])
def test_bad_override_is_refused(run, tmp_path, data):
    result = run(_with_gem(synth.GREEN), "--mask-override", _write_json(tmp_path, data))
    assert result.code == 1 and result.codes == {"bad_mask_override"} and not (result.out / "sheet.webp").exists()


def test_flat_override_with_several_inputs_is_refused(tmp_path, capsys):
    folder = tmp_path / "in"
    folder.mkdir()
    for name in ("a.png", "b.png"):
        synth.save(_with_gem((20, 230, 30)), folder / name)
    flat = _write_json(tmp_path, {"protect_boxes": [GEM]})
    assert main(["inspect", str(folder), "--mask-override", flat, "--json"]) == 1
    assert "bad_mask_override" in capsys.readouterr().out
    named = _write_json(tmp_path, {"files": {"b.png": {"protect_boxes": [GEM]}}})
    main(["inspect", str(folder), "--mask-override", named, "--json"])
    items = json.loads(capsys.readouterr().out)["items"]
    assert [i["holes_removed"]["count"] for i in items] == [1, 0]


def test_override_file_is_never_written(tmp_path, capsys):
    out = tmp_path / "out"
    out.mkdir()
    source = synth.save(_with_gem(synth.GREEN), tmp_path / "s.png")
    path = _write_json(out, {"protect_boxes": [GEM]}, "s.meta.json")
    before = open(path, "rb").read()
    assert main(["process", str(source), "--out-dir", str(out), "--mask-override", path, "--force", "--json"]) == 1
    assert "would_overwrite_input" in capsys.readouterr().out and open(path, "rb").read() == before


# --- PNG outputs

def test_keyed_png_is_source_size_with_clean_transparency(run, good):
    result = run(synth.sheet(good), "--keyed-png")
    keyed = _png(result.out / "sheet_keyed.png")
    assert keyed.shape[:2] == (1024, 1024) and not keyed[..., :3][keyed[..., 3] == 0].any()
    assert (keyed[..., 3] == 0).mean() > 0.5


def test_frames_png_put_back_give_the_sheet(run, good):
    result = run(synth.sheet(good[:2]), "--frames-png", "--lossless", "--directions", "S,W")
    index = json.loads((result.out / "sheet.frames.json").read_text())
    assert (index["generator"], index["kind"], index["schema"], index["sheet"]) == ("natjang", "frames", 1, "sheet")
    sheet = _png(result.out / "sheet.webp")
    rebuilt = np.zeros_like(sheet)
    entries = json.loads((result.out / "manifest.json").read_text())["sheets"][0]["frames"]
    places = {f["name"]: f for f in entries}
    assert len(index["frames"]) == 8
    for f in index["frames"]:
        art, place = _png(result.out / f["file"]), places[f["name"]]
        assert art.shape == (f["h"], f["w"], 4) and art[0, :, 3].any() and art[:, -1, 3].any()
        assert f["ax"] + f["ox"] == pytest.approx(place["ax"]) and f["by"] + f["oy"] == pytest.approx(place["by"])
        y, x = place["y"] + f["oy"], place["x"] + f["ox"]
        rebuilt[y:y + f["h"], x:x + f["w"]] = art
    assert np.array_equal(rebuilt, sheet)
    assert index["frames"][4]["file"] == "sheet_frames/W_0.png" and index["frames"][4]["group"] == "sheet/W"


def test_removed_places_follow_the_frame(run):
    result = run(_with_gem(synth.GREEN), "--frames-png", "--lossless")
    first, *others = json.loads((result.out / "sheet.frames.json").read_text())["frames"]
    assert [f["regions"] for f in others] == [[], [], []]
    region = first["regions"][0]
    x, y, w, h = region["box"]
    art = _png(result.out / first["file"])
    assert region["kind"] == "hole_removed"
    assert (art[y + 1:y + h - 1, x + 1:x + w - 1, 3] < 30).all()           # the box is where the hole is
    assert art[y - 4, x + w // 2, 3] == 255 and art[y + h // 2, x - 4, 3] == 255  # and no larger


def test_removed_mark_region_is_listed(run, good):
    marked, (x, y, size) = synth.add_mark(synth.sheet([[Image.new("RGBA", (512, 512), (60, 90, 180, 255))]],
                                                      size=512))
    ImageDraw.Draw(marked).rectangle([0, 0, 511, 20], fill=synth.GREEN + (255,))
    ImageDraw.Draw(marked).rectangle([0, 0, 20, 511], fill=synth.GREEN + (255,))
    result = run(marked, "--grid", "1x1", "--remove-watermark", "auto", "--frames-png")
    assert result.item["watermark_removed"] is True
    frame = json.loads((result.out / "sheet.frames.json").read_text())["frames"][0]
    region = next(r for r in frame["regions"] if r["kind"] == "mark_removed")
    # a 512 px cell comes out at half size or a little less, counted from the cell's corner
    left, top = region["box"][0] + frame["ox"], region["box"][1] + frame["oy"]
    assert left == pytest.approx(x / 2, abs=9) and top == pytest.approx(y / 2, abs=9)
    assert region["box"][2] == pytest.approx(size / 2, abs=3)


def test_force_takes_the_old_extra_files_away(tmp_path, good):
    out, source = tmp_path / "out", tmp_path / "s.png"
    synth.save(synth.sheet(good[:1]), source)
    assert main(["process", str(source), "--out-dir", str(out), "--frames-png", "--keyed-png"]) == 0
    assert (out / "s_frames" / "row0_3.png").exists() and (out / "s_keyed.png").exists()
    (out / "s_frames" / "mine.txt").write_text("not natjang's")
    assert main(["process", str(source), "--out-dir", str(out), "--frames-png"]) == 1  # taken: nothing is touched
    assert main(["process", str(source), "--out-dir", str(out), "--force"]) == 0
    assert not (out / "s_keyed.png").exists() and not (out / "s.frames.json").exists()
    assert [p.name for p in (out / "s_frames").iterdir()] == ["mine.txt"]


def test_force_ignores_paths_that_point_elsewhere(tmp_path, good):
    out, source, bystander = tmp_path / "out", tmp_path / "s.png", tmp_path / "keep.png"
    synth.save(synth.sheet(good[:1]), source)
    bystander.write_bytes(b"x")
    assert main(["process", str(source), "--out-dir", str(out)]) == 0
    meta = json.loads((out / "s.meta.json").read_text())
    meta["extra_files"] = ["../keep.png", str(bystander), "s_frames/../../keep.png"]
    (out / "s.meta.json").write_text(json.dumps(meta))
    assert main(["process", str(source), "--out-dir", str(out), "--force"]) == 0
    assert bystander.exists()


def test_extra_png_cannot_overwrite_the_input(tmp_path, capsys):
    out = tmp_path / "out"
    out.mkdir()
    source = tmp_path / "a.png"
    synth.save(_with_gem(synth.GREEN), source)
    (out / "a_keyed.png").symlink_to(source)
    before = source.read_bytes()
    main(["process", str(source), "--out-dir", str(out), "--keyed-png", "--force", "--json"])
    assert source.read_bytes() == before and "would_overwrite_input" in capsys.readouterr().out


# --- frames

def test_frame_too_faint_to_count_is_said(run):
    cells = synth.walk_cycle()
    faint = np.array(cells[3])
    faint[..., 3] = np.minimum(faint[..., 3], 15)
    result = run(synth.sheet([[*cells[:3], Image.fromarray(faint)]], None), "--grid", "4x1")
    found = next(w for w in result.payload["warnings"] if w["code"] == "faint_frame_dropped")
    assert found["level"] == "warn" and found["value"]["max_alpha"] == 15 and found["value"]["pixels"] > 1000
    blank = run(synth.sheet([[*cells[:3], None]], None), "--grid", "4x1")
    assert "empty_cell" in blank.codes and "faint_frame_dropped" not in blank.codes


def test_faint_frame_at_16_is_kept(run):
    cells = synth.walk_cycle()
    faint = np.array(cells[3])
    faint[..., 3] = np.minimum(faint[..., 3], 16)
    result = run(synth.sheet([[*cells[:3], Image.fromarray(faint)]], None), "--grid", "4x1")
    assert "faint_frame_dropped" not in result.codes and "empty_cell" not in result.codes


def test_min_cc_px_drops_specks_only_when_asked(run):
    image = synth.sheet([synth.walk_cycle()])
    ImageDraw.Draw(image).rectangle([20, 20, 22, 22], fill=(200, 40, 40, 255))
    assert "specks_removed" not in run(image).codes
    result = run(image, "--min-cc-px", "10")
    assert result.item["specks_removed"] == {"count": 1, "pixels": 9} and result.code == 0
    assert run(image, "--min-cc-px", "9").item["specks_removed"]["count"] == 0


def test_min_cc_px_never_empties_a_frame():
    array = np.zeros((60, 60, 4), np.uint8)
    array[10:15, 10:15] = array[40:44, 40:44] = (200, 40, 40, 255)
    array[9, 9:15, 3] = array[39, 40:44, 3] = 5  # faint rims go with their piece
    frame = segment.split(array, 1, 1)[0][0]
    kept, pieces, pixels = segment.drop_specks(frame, 100000)
    assert (pieces, pixels) == (1, 16) and kept.mask.sum() == 25
    assert (kept.x, kept.y) == (9, 9) and kept.rgba.shape[:2] == (6, 6)


# --- despill

def _halo(background, rim):
    image = Image.new("RGBA", (64, 64), background + (255,))
    draw = ImageDraw.Draw(image)
    draw.rectangle([16, 16, 47, 47], fill=rim + (255,))
    draw.rectangle([18, 18, 45, 45], fill=(120, 90, 60, 255))
    return image


@pytest.mark.parametrize("background,rim", [(synth.GREEN, (100, 160, 100)), (synth.MAGENTA, (160, 100, 160))])
def test_despill_strengths(background, rim):
    kind = "green" if background == synth.GREEN else "magenta"
    lean = {}
    for mode in ("off", "conservative", "strong"):
        _, cut = _cut(_halo(background, rim), despill=mode)
        lean[mode] = float(chroma.dominance(cut.rgba[16, 16:48], kind).max())
        assert tuple(cut.rgba[32, 32]) == (120, 90, 60, 255)  # inside is never touched
    assert lean["off"] > lean["conservative"] > lean["strong"] and lean["strong"] <= 0


def test_despill_off_leaves_a_higher_edge_number(run):
    """The number is kept; it no longer warns (criterion 61)."""
    image = synth.sheet([synth.walk_cycle()])
    result = run(image, "--despill", "off")
    assert result.item["chroma_fringe"] > run(image).item["chroma_fringe"] == 0
    assert "chroma_fringe" not in result.codes


def test_strong_limit_is_the_mean_of_red_and_blue():
    _, cut = _cut(_halo(synth.GREEN, (110, 108, 90)), despill="strong")
    assert tuple(cut.rgba[16, 30]) == (110, 100, 90, 255)


# --- alignment

def _effect_row():
    """An effect that sits at another height in every frame."""
    cells = []
    for x, y, r in ((100, 60, 20), (128, 150, 40), (160, 200, 30)):
        cell = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        ImageDraw.Draw(cell).ellipse([x - r, y - r, x + r, y + r], fill=(240, 200, 60, 255))
        cells.append(cell)
    return synth.sheet([cells], None)


def _spots(run, *args):
    result = run(_effect_row(), "--grid", "3x1", "--frames-png", *args)
    frames = json.loads((result.out / "sheet.frames.json").read_text())["frames"]
    centres = [(f["ox"] + f["w"] / 2, f["oy"] + f["h"] / 2) for f in frames]
    bottoms = [f["oy"] + f["h"] for f in frames]
    anchor = (frames[0]["ax"] + frames[0]["ox"], frames[0]["by"] + frames[0]["oy"])
    return result, centres, bottoms, anchor


def test_centre_alignment_puts_every_centre_on_the_anchor(run):
    result, centres, _, anchor = _spots(run, "--motion", "other", "--baseline-align", "center")
    for centre in centres:
        assert centre == pytest.approx(anchor, abs=1.5)
    assert result.item["baseline_align"] == "center" and "baseline_jitter" not in result.codes


def test_bottom_and_row_override_the_motion(run):
    _, _, bottoms, anchor = _spots(run, "--motion", "attack", "--baseline-align", "bottom")
    assert max(bottoms) - min(bottoms) <= 1.5 and bottoms[0] == pytest.approx(anchor[1], abs=3.5)  # + Lanczos rim
    _, _, bottoms, _ = _spots(run, "--motion", "walk", "--baseline-align", "row")
    assert max(bottoms) - min(bottoms) > 50  # heights are kept
    _, _, default, _ = _spots(run, "--motion", "walk")
    assert max(default) - min(default) <= 1.5


# --- JSON

def test_outputs_list_every_file_written(run, good):
    result = run(synth.sheet(good[:1]), "--keyed-png", "--frames-png")
    listed = {str(p) for p in result.out.rglob("*") if p.is_file()}
    assert set(result.payload["outputs"]) == listed and len(result.payload["outputs"]) == len(listed)
    assert run(synth.sheet(good[:1]), command="inspect").payload["outputs"] == []


def test_metrics(run):
    found = run(_with_gem(synth.GREEN), "--lossless").item["metrics"]
    assert found["holes_removed"] == 1 and found["holes_removed_px"] == 400 and found["key_color"] == "#00FF00"
    assert found["alpha0_rgb_nonzero"] == 0 and found["watermark_detected"] is False
    assert run(_with_gem(synth.GREEN), command="inspect").item["metrics"]["alpha0_rgb_nonzero"] is None


def test_aliases(run, good):
    assert run(synth.sheet(good), "--key-color", "#00ff00").item["chroma"] == "#00FF00"
    marked, _ = synth.add_mark(synth.sheet(good))
    for value, removed in (("off", False), ("gemini", True), ("auto", True)):
        item = run(marked, "--remove-watermark", value).item
        assert item["watermark"] is not None and item["watermark_removed"] is removed


def test_max_bytes_warns_only_over_the_given_size(run, good):
    size = run(synth.sheet(good)).item["bytes_after"]
    over = run(synth.sheet(good), "--max-bytes", str(size - 1))
    assert over.code == 3 and "output_over_max_bytes" in over.codes
    assert "output_over_max_bytes" not in run(synth.sheet(good), "--max-bytes", str(size)).codes


def test_guide_json(capsys):
    assert main(["guide", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "pass" and payload["command"] == "guide" and "natjang" in payload["guide"]


def test_defaults_change_nothing():
    array = np.array(synth.sheet([synth.walk_cycle()]))
    background = chroma.detect_background(array)
    assert np.array_equal(chroma.key_out(array, background), chroma.cut(array, background, chroma.Keying()).rgba)
    assert pipeline.Options().key_mode == "holes" and pipeline.Options().min_cc_px is None
