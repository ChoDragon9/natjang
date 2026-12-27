"""Options that used to do nothing, or the wrong thing, without saying so."""

import json

import numpy as np
import pytest
from PIL import Image

import synth
from natjang.atlas_preview import _label
from natjang.cli import main


def sheet(background=synth.GREEN):
    return synth.sheet([synth.walk_cycle()] * 4, background=background)


def test_wrong_key_colour_is_said(run):
    result = run(sheet(), "--grid", "4x4", "--key", "magenta")
    assert result.code == 3
    assert "key_mismatch" in result.codes


def test_key_on_a_backdrop_that_is_neither_is_said(run):
    assert "key_mismatch" in run(sheet((0, 0, 255)), "--grid", "4x4", "--key", "green").codes


def test_right_key_is_not_questioned(run):
    result = run(sheet(), "--grid", "4x4", "--key", "green")
    assert not {"key_mismatch", "key_kept"} & result.codes
    assert result.code == 0


def test_kept_backdrop_is_a_note_only(run):
    result = run(sheet(), "--grid", "4x4", "--key", "transparent")
    assert "key_kept" in result.codes and "key_mismatch" not in result.codes
    assert next(w for w in result.payload["warnings"] if w["code"] == "key_kept")["level"] == "note"


def test_transparent_input_with_key_transparent_says_nothing(run):
    assert not {"key_mismatch", "key_kept"} & run(sheet(None), "--grid", "4x4", "--key", "transparent").codes


def test_anchor_x_that_is_not_used_is_said(run):
    for extra in (["--motion", "other", "--anchor-x", "head"], ["--motion", "attack", "--anchor-x", "feet"],
                  ["--baseline-align", "center", "--anchor-x", "cell"]):
        result = run(sheet(), "--grid", "4x4", *extra)
        assert "anchor_x_ignored" in result.codes and result.code == 3, extra


def test_anchor_x_that_is_used_or_not_given_is_quiet(run):
    for extra in ([], ["--anchor-x", "feet"], ["--motion", "other"], ["--motion", "other", "--anchor-x", "cell"],
                  ["--motion", "other", "--baseline-align", "bottom", "--anchor-x", "head"]):
        assert "anchor_x_ignored" not in run(sheet(), "--grid", "4x4", *extra).codes, extra


def test_parts_refuse_an_anchor_x_that_is_not_the_default(run):
    with pytest.raises(SystemExit) as stopped:
        run(sheet(), "--parts", "--anchor-x", "feet")
    assert stopped.value.code == 2
    assert run(sheet(), "--parts", "--anchor-x", "head").code != 2  # was taken before 0.8.2


@pytest.mark.parametrize("where", ["100,100,48", "990,990,48", "4000,10,48"])
def test_mark_at_that_removes_nothing_is_not_a_pass(run, where):
    result = run(sheet(), "--grid", "4x4", "--mark-at", where)
    assert "mark_at_empty" in result.codes and result.code == 3


def test_zoom_label_keeps_the_end_of_a_long_name():
    one = _label("12 edge ", "characters/villager/walk_down/frame_01", 36)
    two = _label("12 edge ", "characters/villager/walk_down/frame_02", 36)
    assert len(one) <= 36 and one != two and one.endswith("frame_01")
    assert _label("1 edge ", "hero", 36) == "1 edge hero"


def _with_seed(run, tmp_path, x, y):
    chosen = tmp_path / f"seed{x}_{y}.json"
    chosen.write_text(json.dumps({"extra_seeds": [[x, y]]}))
    one = synth.sheet([[synth.character(1)]])
    return run(one, "--grid", "1x1", "--mask-override", str(chosen))


def test_a_seed_on_the_art_is_a_warning(run, tmp_path):
    result = _with_seed(run, tmp_path, 128, 130)  # the middle of the blue body
    assert "seed_on_art" in result.codes and result.code == 3


def test_a_seed_on_the_backdrop_is_not(run, tmp_path):
    assert "seed_on_art" not in _with_seed(run, tmp_path, 5, 5).codes


def _built(run):
    result = run(sheet(), "--grid", "4x4")
    meta = next(result.out.glob("*.meta.json"))
    return result.out, meta, json.loads(meta.read_text())


@pytest.mark.parametrize("change", [
    lambda m: m.update(frames="x"), lambda m: m.update(frames=[1]), lambda m: m.update(frames=[]),
    lambda m: m.update(fps="10"), lambda m: m.update(size="abc"), lambda m: m.update(file=3),
    lambda m: m["frames"][0].update(x="0"), lambda m: m["frames"][0].update(ax=None),
    lambda m: m["frames"][0].update(w=0, ax=0), lambda m: m["frames"].append(m["frames"][0])])
def test_a_bad_meta_fails_and_does_not_crash(run, capsys, change):
    folder, path, meta = _built(run)
    change(meta)
    path.write_text(json.dumps(meta))
    capsys.readouterr()
    assert main(["manifest", str(folder), "--json"]) == 4
    codes = {w["code"] for w in json.loads(capsys.readouterr().out)["warnings"]}
    assert "manifest_invalid" in codes and codes <= {"manifest_invalid", "manifest_sheet_dropped"}  # no "internal"


def _packed(run, capsys, tmp_path):
    folder, _, _ = _built(run)
    out = tmp_path / "pk" / "atlas.png"
    assert main(["pack", str(next(folder.glob("*_strip.png"))), "--out", str(out), "--json"]) == 0
    capsys.readouterr()
    return out, out.with_suffix(".json")


def _preview(capsys, tmp_path, atlas, listing):
    capsys.readouterr()
    code = main(["preview", str(atlas), "--manifest", str(listing), "--out", str(tmp_path / "look.png"), "--force", "--json"])
    return code, {w["code"] for w in json.loads(capsys.readouterr().out)["warnings"]}


def test_preview_says_wrong_coordinates(run, capsys, tmp_path):
    atlas, listing = _packed(run, capsys, tmp_path)
    assert _preview(capsys, tmp_path, atlas, listing)[0] == 0
    data = json.loads(listing.read_text())
    sprite = next(iter(data["sprites"].values()))
    sprite["w"] //= 2
    listing.write_text(json.dumps(data))
    code, codes = _preview(capsys, tmp_path, atlas, listing)
    assert code == 4 and "pixels_outside_sprites" in codes
    assert (tmp_path / "look.png").is_file()


def _check(capsys, listing):
    capsys.readouterr()
    code = main(["pack", "--check", str(listing), "--json"])
    return code, {w["code"] for w in json.loads(capsys.readouterr().out)["warnings"]}


def test_check_says_a_repainted_page(run, capsys, tmp_path):
    atlas, listing = _packed(run, capsys, tmp_path)
    assert _check(capsys, listing) == (0, set())
    with Image.open(atlas) as opened:
        page = opened.convert("RGBA")
    y, x = np.argwhere(np.asarray(page)[..., 3] == 255)[0]
    page.putpixel((int(x), int(y)), (255, 0, 0, 255))
    page.save(atlas)
    code, codes = _check(capsys, listing)
    assert code == 3 and "atlas_changed" in codes
    assert "atlas_changed" in _preview(capsys, tmp_path, atlas, listing)[1]


def test_check_is_quiet_about_an_older_manifest_without_a_hash(run, capsys, tmp_path):
    atlas, listing = _packed(run, capsys, tmp_path)
    data = json.loads(listing.read_text())
    del data["atlases"][0]["sha256"]
    listing.write_text(json.dumps(data))
    with Image.open(atlas) as opened:
        opened.convert("RGBA").save(atlas, compress_level=1)
    assert "atlas_changed" not in _check(capsys, listing)[1]


def _with_pixel_on_the_edge(alpha):
    cell = synth.character(1)
    cell.putpixel((0, 120), (90, 60, 40, alpha))
    return synth.sheet([[cell]], background=None)


def _edge(run, image):
    result = run(image, "--grid", "1x1", "--motion", "other")
    return [w["level"] for w in result.payload["warnings"] if w["code"] == "touches_edge"]


def test_a_faint_stray_pixel_on_the_edge_is_only_noted(run):
    assert _edge(run, _with_pixel_on_the_edge(60)) == ["note"]


def test_a_solid_pixel_on_the_edge_still_warns(run):
    assert _edge(run, _with_pixel_on_the_edge(200)) == ["warn"]


def _feet(run, align):
    """Output px of each row's lowest solid pixel: the second row is drawn 30px higher (mid-jump)."""
    jump = synth.sheet([[synth.character(1)], [synth.character(1, dy=-30)]])
    result = run(jump, "--grid", "1x2", "--motion", "other", "--baseline-align", align, "--keyed-png", "--lossless")
    assert result.item["baseline_align"] == align
    with Image.open(next(result.out.glob("sheet.webp"))) as opened:
        page = np.asarray(opened.convert("RGBA"))
    half = page.shape[0] // 2
    return [int(np.nonzero((page[top:top + half, :, 3] >= 128).any(axis=1))[0].max()) for top in (0, half)]


def test_sheet_alignment_keeps_a_jump_that_spans_rows(run):
    ground, air = _feet(run, "row")
    assert abs(ground - air) <= 1
    ground, air = _feet(run, "sheet")
    assert ground - air > 15


def test_wrong_key_is_said_with_a_patch_of_that_colour_in_a_corner(run):
    image = sheet(synth.MAGENTA)
    image.paste(synth.GREEN + (255,), (0, 0, 3, 3))
    image.putpixel((image.width - 1, 0), (0, 0, 0, 0))
    assert "key_mismatch" in run(image, "--grid", "4x4", "--key", "green").codes


def test_cutting_a_window_inside_a_tile_is_not_a_wrong_key(run):
    tile = Image.new("RGBA", (256, 256), (40, 60, 200, 255))
    tile.paste(synth.GREEN + (255,), (78, 78, 178, 178))
    assert "key_mismatch" not in run(tile, "--single", "--key", "green").codes


def test_keyed_only_output_has_no_alignment_to_speak_of(run):
    extra = ["--grid", "4x4", "--motion", "other", "--anchor-x", "head", "--keyed-png-only"]
    assert "anchor_x_ignored" not in run(sheet(), *extra).codes


def test_a_cut_edge_softened_by_one_row_still_warns(run):
    cell = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    cell.paste((90, 60, 40, 255), (80, 120, 180, 255))
    cell.paste((90, 60, 40, 90), (80, 255, 180, 256))
    assert _edge(run, synth.sheet([[cell]], background=None)) == ["warn"]


def _manifest(capsys, folder):
    capsys.readouterr()
    code = main(["manifest", str(folder), "--json"])
    return code, {w["code"] for w in json.loads(capsys.readouterr().out)["warnings"]}


def test_a_dropped_sheet_is_said_until_it_is_back_or_removed(run, capsys, tmp_path):
    folder, path, meta = _built(run)
    other = tmp_path / "other.png"
    synth.save(sheet(), other)
    assert main(["process", str(other), "--out-dir", str(folder), "--grid", "4x4", "--json"]) == 0
    path.unlink()
    assert _manifest(capsys, folder) == (3, {"manifest_sheet_dropped"})
    assert _manifest(capsys, folder) == (3, {"manifest_sheet_dropped"})
    (folder / meta["file"]).unlink()
    assert _manifest(capsys, folder) == (0, set())


def test_two_metas_for_one_sheet_fail(run, capsys):
    folder, path, meta = _built(run)
    (folder / "copy.meta.json").write_text(json.dumps(meta))
    assert _manifest(capsys, folder)[0] == 4


@pytest.mark.parametrize("spoil", [
    lambda folder, path, meta: path.write_text("[" * 100000),
    lambda folder, path, meta: (folder / meta["file"]).write_bytes(b"\x89PNG\r\n\x1a\n\x00"),
    lambda folder, path, meta: path.write_text(json.dumps({**meta, "file": "\udcff.webp"})),
    lambda folder, path, meta: (folder / "manifest.json").write_text("[" * 100000)])
def test_broken_files_do_not_end_in_an_internal_error(run, capsys, spoil):
    folder, path, meta = _built(run)
    spoil(folder, path, meta)
    capsys.readouterr()
    main(["manifest", str(folder), "--json"])
    codes = {w["code"] for w in json.loads(capsys.readouterr().out)["warnings"]}
    assert "internal" not in codes


@pytest.mark.parametrize("change", [
    lambda d: d["sprites"].update({next(iter(d["sprites"])): None}),
    lambda d: next(iter(d["sprites"].values())).update(ow=10 ** 400),
    lambda d: d.update(gutter=10 ** 400)])
def test_a_broken_atlas_manifest_fails_cleanly(run, capsys, tmp_path, change):
    atlas, listing = _packed(run, capsys, tmp_path)
    data = json.loads(listing.read_text())
    change(data)
    name = next(iter(data["sprites"]))
    data["animations"] = {"a": {"frames": [name], "fps": 10, "baseline": 0}}
    listing.write_text(json.dumps(data))
    code, codes = _check(capsys, listing)
    assert code == 4 and "internal" not in codes
    assert "internal" not in _preview(capsys, tmp_path, atlas, listing)[1]
