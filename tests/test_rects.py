"""Criteria R1-R9 (docs/criteria.md 77-79): cut a parts sheet by a list and put it back.

Synthetic pictures only; every check has an input that is wrong on purpose."""

import json

import numpy as np
import pytest
from PIL import Image, ImageDraw

import synth
from natjang.cli import main

HEAD, ARM = (120, 80, 50), (60, 90, 180)
PARTS = [{"name": "head", "x": 10, "y": 10, "w": 100, "h": 100}, {"name": "body/arm.png", "x": 130, "y": 120, "w": 110, "h": 110}]


def sheet(extra=()):
    image = Image.new("RGB", (256, 256), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.ellipse([20, 20, 100, 100], fill=HEAD)
    draw.rectangle([140, 130, 230, 220], fill=ARM)
    for box, colour in extra:
        draw.rectangle(box, fill=colour)
    return image


@pytest.fixture
def cut(run, tmp_path):
    def call(parts=PARTS, image=None, *args, data=None):
        listing = tmp_path / "list.json"
        listing.write_text(json.dumps(data if data is not None else {"parts": parts}), encoding="utf-8")
        return run(image or sheet(), "--rects", str(listing), *args)
    return call


def read(path):
    return np.array(Image.open(path).convert("RGBA"))


def assemble(listing, out, capsys, *args):
    capsys.readouterr()
    code = main(["assemble", str(listing), "--out", str(out), *args, "--json"])
    return code, json.loads(capsys.readouterr().out)


def codes(payload):
    return {w["code"] for w in payload["warnings"]}


def test_parts_are_cut_at_the_size_of_their_boxes_and_put_back_exactly(cut, tmp_path, capsys):
    result = cut()
    assert result.payload["status"] == "pass" and result.item["parts"] == {"count": 2, "art_px_outside": 0, "faint_px_outside": 0}
    listing = json.loads((result.out / "sheet.parts.json").read_text(encoding="utf-8"))
    assert [(p["name"], p["file"]) for p in listing["parts"]] == [
        ("head", "sheet_parts/head.png"), ("body/arm.png", "sheet_parts/body_arm.png")]
    whole = read(result.out / "sheet_keyed.png")
    assert (read(result.out / "sheet_parts" / "head.png") == whole[10:110, 10:110]).all()
    code, payload = assemble(result.out / "sheet.parts.json", tmp_path / "back.png", capsys)
    assert code == 0 and (read(tmp_path / "back.png") == whole).all()


@pytest.mark.parametrize("data", [
    {"frames": {"head.png": {"frame": {"x": 10, "y": 10, "w": 100, "h": 100}, "rotated": False},
                "arm": {"frame": {"x": 130, "y": 120, "w": 110, "h": 110}}}},
    {"frames": [{"filename": "head", "frame": {"x": 10, "y": 10, "w": 100, "h": 100}},
                {"filename": "arm", "frame": {"x": 130, "y": 120, "w": 110, "h": 110}}], "meta": {}}])
def test_texturepacker_and_aseprite_lists_are_read(cut, data):
    result = cut(data=data)
    assert result.payload["status"] == "pass"
    assert sorted(p.name for p in (result.out / "sheet_parts").iterdir()) == ["arm.png", "head.png"]


def part(name="a", x=0, y=0, w=10, h=10, **more):
    return {"name": name, "x": x, "y": y, "w": w, "h": h, **more}


@pytest.mark.parametrize("parts", [
    [part(x=250)], [part(y=-1)], [part(w=0)], [part(w=1.5)], [part(x=True)], [part(name="")], [part(name="..")],
    [part("Head"), part("head", x=20)], [part("a/b"), part("a_b", x=20)], [part(rotated=True)], [], [part(name="n" * 300)]])
def test_wrong_lists_are_refused_and_nothing_is_written(cut, parts):
    result = cut(parts)
    assert result.payload["status"] == "error" and "bad_rects" in result.codes and not result.out.exists()


def test_a_name_cannot_leave_the_output_folder(cut):
    result = cut([part("../../escape", 10, 10, 100, 100), PARTS[1]])
    assert (result.out / "sheet_parts" / "_.._escape.png").is_file()
    assert not list(result.out.parent.glob("escape*"))


def test_a_box_through_the_art_is_said(cut):
    result = cut([{**PARTS[0], "w": 50}, PARTS[1]])
    assert result.payload["status"] == "warn" and "part_cut" in result.codes


def test_a_forgotten_part_is_said(cut):
    result = cut(PARTS[:1])
    assert result.payload["status"] == "warn" and "art_outside_parts" in result.codes
    assert result.item["parts"]["art_px_outside"] == 91 * 91


def test_an_empty_box_is_said(cut):
    result = cut(PARTS + [part("nothing", 10, 130, 60, 60)])
    assert result.payload["status"] == "warn" and "empty_part" in result.codes


def test_a_speck_outside_and_a_neighbour_inside_are_notes(cut):
    image = sheet([([180, 30, 183, 33], HEAD)])
    result = cut(PARTS, image)
    assert result.payload["status"] == "pass" and "specks_outside_parts" in result.codes
    wide = cut([{**PARTS[0], "w": 160, "h": 160}, PARTS[1]])
    assert "part_has_neighbour" in wide.codes and "part_cut" not in wide.codes


def test_an_edited_part_goes_back_to_its_place(cut, tmp_path, capsys):
    result = cut()
    head = result.out / "sheet_parts" / "head.png"
    pixels = read(head)
    pixels[40:50, 40:50] = (0, 200, 0, 255)
    Image.fromarray(pixels).save(head)
    assemble(result.out / "sheet.parts.json", tmp_path / "back.png", capsys)
    assert (read(tmp_path / "back.png")[50:60, 50:60] == (0, 200, 0, 255)).all()


def test_an_empty_corner_of_a_later_part_does_not_erase_an_earlier_one(cut, tmp_path, capsys):
    result = cut([PARTS[0], PARTS[1], part("blank", 30, 30, 20, 20)])
    Image.new("RGBA", (20, 20)).save(result.out / "sheet_parts" / "blank.png")
    _, payload = assemble(result.out / "sheet.parts.json", tmp_path / "back.png", capsys)
    assert "parts_overlap" in codes(payload) and read(tmp_path / "back.png")[40, 40, 3] == 255


@pytest.mark.parametrize("spoil,code", [("resize", "part_size_changed"), ("delete", "part_missing"),
                                        ("escape", "bad_parts_json"), ("kind", "bad_parts_json"),
                                        ("size", "bad_parts_json")])
def test_wrong_parts_are_not_assembled(cut, tmp_path, capsys, spoil, code):
    result = cut()
    listing = result.out / "sheet.parts.json"
    data = json.loads(listing.read_text(encoding="utf-8"))
    if spoil == "resize":
        Image.new("RGBA", (40, 40)).save(result.out / "sheet_parts" / "head.png")
    elif spoil == "delete":
        (result.out / "sheet_parts" / "head.png").unlink()
    elif spoil == "escape":
        data["parts"][0]["file"] = "../sheet_parts/head.png"
    elif spoil == "kind":
        data["kind"] = "atlas"
    else:
        data["size"] = [256]
    listing.write_text(json.dumps(data), encoding="utf-8")
    status, payload = assemble(listing, tmp_path / "back.png", capsys)
    assert status == 1 and code in codes(payload) and not (tmp_path / "back.png").exists()


def test_assemble_does_not_overwrite_a_part_or_an_existing_file(cut, tmp_path, capsys):
    result = cut()
    listing = result.out / "sheet.parts.json"
    _, payload = assemble(listing, result.out / "sheet_parts" / "head.png", capsys, "--force")
    assert "would_overwrite_input" in codes(payload)
    (tmp_path / "back.png").write_bytes(b"x")
    _, payload = assemble(listing, tmp_path / "back.png", capsys)
    assert "output_exists" in codes(payload) and (tmp_path / "back.png").read_bytes() == b"x"


def test_rerunning_with_fewer_parts_removes_the_old_ones(tmp_path, capsys):
    (tmp_path / "in").mkdir()
    sheet().save(tmp_path / "in" / "s.png")
    out = tmp_path / "out"

    def run(parts, *args):
        (tmp_path / "list.json").write_text(json.dumps({"parts": parts}))
        capsys.readouterr()
        main(["process", str(tmp_path / "in" / "s.png"), "--out-dir", str(out), "--rects",
              str(tmp_path / "list.json"), *args, "--json"])
        return json.loads(capsys.readouterr().out)

    run(PARTS)
    (out / "s_parts" / "mine.png").write_bytes(b"not natjang's")
    assert "output_exists" in codes(run(PARTS[:1]))
    run(PARTS[:1], "--force")
    assert sorted(p.name for p in (out / "s_parts").iterdir()) == ["head.png", "mine.png"]


def test_rects_need_one_picture_and_no_grid(run, tmp_path):
    listing = tmp_path / "list.json"
    listing.write_text(json.dumps({"parts": PARTS}))
    folder = tmp_path / "many"
    folder.mkdir()
    sheet().save(folder / "a.png")
    assert main(["process", str(folder), "--out-dir", str(tmp_path / "o"), "--rects", str(listing), "--json"]) == 1
    for extra in (("--grid", "2x2"), ("--keyed-png-only",), ("--frames-png",)):
        with pytest.raises(SystemExit):
            run(sheet(), "--rects", str(listing), *extra)


def test_inspect_checks_the_list_without_writing(run, tmp_path):
    listing = tmp_path / "list.json"
    listing.write_text(json.dumps({"parts": PARTS[:1]}))
    result = run(sheet(), "--rects", str(listing), command="inspect")
    assert "art_outside_parts" in result.codes and not result.out.exists()


# ---------------------------------------------------------------- after review

def test_a_rotated_texturepacker_frame_is_refused(cut):
    result = cut(data={"frames": {"a": {"frame": {"x": 10, "y": 10, "w": 100, "h": 100}, "rotated": True}}})
    assert result.payload["status"] == "error" and "bad_rects" in result.codes


def test_soft_edges_and_faint_pixels_survive_the_round_trip(cut, tmp_path, capsys):
    soft = np.zeros((256, 256, 4), np.uint8)
    for alpha, grow in ((5, 30), (60, 20), (200, 10), (255, 0)):
        soft[60 - grow:120 + grow, 60 - grow:120 + grow] = (120, 80, 50, alpha)
    result = cut([part("glow", 20, 20, 140, 140)], Image.fromarray(soft))
    assemble(result.out / "sheet.parts.json", tmp_path / "back.png", capsys)
    assert (read(tmp_path / "back.png") == soft).all()
    narrow = cut([part("glow", 40, 40, 100, 100)], Image.fromarray(soft))  # holds everything but the faint rim
    assert narrow.item["parts"]["art_px_outside"] == 0 and narrow.item["parts"]["faint_px_outside"] > 0
    assert "faint_outside_parts" in narrow.codes


def test_a_small_part_is_a_note_and_only_an_empty_box_warns(cut):
    image = sheet([([180, 30, 186, 36], HEAD)])  # 49 px, an eye
    result = cut(PARTS + [part("eye", 176, 26, 16, 16)], image)
    assert result.payload["status"] == "pass" and "tiny_part" in result.codes and "empty_part" not in result.codes
    eight = sheet([([180, 30, 187, 37], HEAD)])  # exactly 64 px
    assert "tiny_part" not in cut(PARTS + [part("eye", 176, 26, 16, 16)], eight).codes


def test_a_cut_part_is_not_excused_by_a_box_around_everything(cut):
    result = cut([{**PARTS[0], "w": 50}, PARTS[1], part("all", 0, 0, 256, 256)])
    assert result.payload["status"] == "warn" and "part_cut" in result.codes
    found = next(w for w in result.payload["warnings"] if w["code"] == "part_cut")
    assert found["value"]["parts"] == ["head"]


def test_an_edit_under_another_box_is_not_lost_silently(cut, tmp_path, capsys):
    boxes = [PARTS[0], part("near", 60, 60, 170, 170)]
    result = cut(boxes)
    _, clean = assemble(result.out / "sheet.parts.json", tmp_path / "same.png", capsys)
    assert clean["status"] == "pass" and "parts_conflict" not in codes(clean)
    head = result.out / "sheet_parts" / "head.png"
    pixels = read(head)
    pixels[55:75, 55:75] = (0, 200, 0, 255)
    Image.fromarray(pixels).save(head)
    status, payload = assemble(result.out / "sheet.parts.json", tmp_path / "back.png", capsys)
    assert status == 3 and "parts_conflict" in codes(payload)


@pytest.mark.parametrize("name", ["\ud800x", "a\x00b", "a\nb"])
def test_names_that_cannot_be_written_are_refused_cleanly(cut, name):
    result = cut([part(name, 10, 10, 100, 100)])
    assert result.codes & {"bad_rects", "bad_json"} and "internal" not in result.codes and not result.out.exists()


def test_a_list_for_another_sheet_size_is_said(cut):
    data = {"frames": {"head": {"frame": {"x": 10, "y": 10, "w": 100, "h": 100}},
                       "arm": {"frame": {"x": 130, "y": 120, "w": 110, "h": 110}}}, "meta": {"size": {"w": 512, "h": 512}}}
    assert "list_size_differs" in cut(data=data).codes


def test_a_symlinked_part_cannot_lead_outside(cut, tmp_path, capsys):
    result = cut()
    head = result.out / "sheet_parts" / "head.png"
    outside = tmp_path / "secret.png"
    head.rename(outside)
    head.symlink_to(outside)
    _, payload = assemble(result.out / "sheet.parts.json", tmp_path / "back.png", capsys)
    assert "bad_parts_json" in codes(payload)


def _process(tmp_path, capsys, parts, *args):
    (tmp_path / "list.json").write_text(json.dumps({"parts": parts}))
    capsys.readouterr()
    main(["process", str(tmp_path / "in" / "s.png"), "--out-dir", str(tmp_path / "out"), *args, "--json"])
    return json.loads(capsys.readouterr().out)


@pytest.fixture
def single(tmp_path):
    (tmp_path / "in").mkdir()
    sheet().save(tmp_path / "in" / "s.png")
    return str(tmp_path / "list.json")


@pytest.mark.parametrize("change", [{"generator": "someone"}, {}])
def test_force_deletes_only_parts_an_earlier_run_of_its_own_listed(tmp_path, capsys, single, change):
    _process(tmp_path, capsys, PARTS, "--rects", single)
    out = tmp_path / "out"
    listing = out / "s.parts.json"
    data = json.loads(listing.read_text(encoding="utf-8"))
    (out / "keep.png").write_bytes(b"k")
    data["parts"].append({**data["parts"][0], "name": "keep", "file": "keep.png"})  # not in s_parts/
    listing.write_text(json.dumps({**data, **change}))
    _process(tmp_path, capsys, PARTS[:1], "--rects", single, "--force")
    assert (out / "keep.png").is_file()
    assert (out / "s_parts" / "body_arm.png").is_file() == bool(change)  # another tool's list: nothing is removed


def test_old_parts_are_called_stale_when_not_rewritten(tmp_path, capsys, single):
    _process(tmp_path, capsys, PARTS, "--rects", single)
    again = _process(tmp_path, capsys, PARTS, "--parts", "--force")
    found = next(w for w in again["warnings"] if w["code"] == "stale_output")
    assert "s.parts.json" in found["message"]


def test_the_list_itself_is_never_overwritten(tmp_path, capsys, single):
    listing = tmp_path / "out" / "s.parts.json"
    listing.parent.mkdir()
    listing.write_text(json.dumps({"parts": PARTS}))
    payload = _process(tmp_path, capsys, PARTS, "--rects", str(listing), "--force")
    assert "would_overwrite_input" in {w["code"] for w in payload["warnings"]}
    assert json.loads(listing.read_text())["parts"] == PARTS


def test_a_renamed_part_that_differs_only_in_case_is_not_deleted(tmp_path):
    from natjang.cli import _remove_stale
    (tmp_path / "head.png").write_bytes(b"x")
    _remove_stale([tmp_path / "head.png"], [str(tmp_path / "Head.png")], tmp_path, "s")
    assert (tmp_path / "head.png").is_file()


@pytest.mark.parametrize("button", [[([75, 75, 81, 81], ARM)], [([x, 70, x + 5, 75], ARM) for x in (68, 76, 84)]])
def test_a_small_part_beside_a_neighbours_corner_is_not_called_cut(cut, button):
    image = Image.new("RGB", (256, 256), synth.MAGENTA)
    draw = ImageDraw.Draw(image)
    draw.polygon([(20, 20), (120, 20), (20, 120)], fill=HEAD)
    for box, colour in button:
        draw.rectangle(box, fill=colour)
    result = cut([part("blade", 18, 18, 106, 106), part("button", 66, 66, 26, 20)], image)
    assert result.payload["status"] == "pass" and "part_has_neighbour" in result.codes


def test_a_resave_that_only_rounds_colour_is_not_an_edit(cut, tmp_path, capsys):
    soft = np.zeros((256, 256, 4), np.uint8)
    soft[40:120, 40:120] = (121, 83, 57, 90)
    result = cut([part("a", 30, 30, 100, 100), part("b", 60, 60, 100, 100)], Image.fromarray(soft))
    other = result.out / "sheet_parts" / "b.png"
    pixels = read(other).astype(np.int32)
    alpha = pixels[..., 3:]
    stored = (pixels[..., :3] * alpha + 127) // 255  # premultiplied, then back
    pixels[..., :3] = np.where(alpha > 0, (stored * 255 + alpha // 2) // np.maximum(alpha, 1), 0)
    assert (pixels != read(other)).any()
    Image.fromarray(pixels.astype(np.uint8)).save(other)
    status, payload = assemble(result.out / "sheet.parts.json", tmp_path / "back.png", capsys)
    assert status == 0 and "parts_conflict" not in codes(payload)


def test_composed_and_decomposed_names_are_one_file(cut, tmp_path):
    from natjang.cli import _remove_stale
    composed, decomposed = "\uba38\ub9ac", "\u1106\u1165\u1105\u1175"
    result = cut([part(composed, 10, 10, 100, 100), part(decomposed, 130, 120, 100, 100)])
    assert "bad_rects" in result.codes
    (tmp_path / f"{decomposed}.png").write_bytes(b"x")
    _remove_stale([tmp_path / f"{decomposed}.png"], [str(tmp_path / f"{composed}.png")], tmp_path, "s")
    assert (tmp_path / f"{decomposed}.png").is_file()


def test_its_own_list_used_on_another_sheet_size_is_said(cut):
    assert "list_size_differs" in cut(data={"size": [512, 512], "parts": PARTS}).codes
