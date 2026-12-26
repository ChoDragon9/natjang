"""Criteria R1-R9 (docs/criteria.md 77-80): cut a parts sheet by a list and put it back.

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
    assert result.payload["status"] == "pass" and result.item["parts"] == {"count": 2, "art_px_outside": 0}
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
