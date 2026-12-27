"""natjang compare: a still beside motion frames. Wrong examples are drawn on purpose; the values must
move for them and stay put for the right ones. There is no verdict, so no test asks for one."""

import json

import numpy as np
import pytest
from PIL import Image

import synth
from natjang.cli import main

SKIN = (230, 180, 140)


@pytest.fixture
def cli(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def call(*args):
        capsys.readouterr()
        try:
            code = main([*args, "--json"])
        except SystemExit as stop:
            code = stop.code
        return code, json.loads(capsys.readouterr().out)

    return call


def big_head(lead):
    """The body of the walk, with a head that is wider and taller."""
    cell = synth.character(lead)
    head = cell.crop((100, 60, 156, 116)).resize((68, 68), Image.LANCZOS)
    cell.alpha_composite(head, (94, 48))
    return cell


def other_head(lead):
    """The same body and size, another head: a dark square one."""
    from PIL import ImageDraw

    cell = synth.character(lead)
    ImageDraw.Draw(cell).rectangle((102, 62, 154, 114), fill=(40, 120, 60, 255))
    return cell


def sitting(lead):
    """The same head and body, lower down on folded legs."""
    cell, low = synth.character(lead), Image.new("RGBA", (256, 256))
    low.alpha_composite(cell.crop((0, 160, 256, 256)).resize((256, 38), Image.LANCZOS), (0, 205))
    low.alpha_composite(cell.crop((0, 0, 256, 160)), (0, 45))
    return low


MOTIONS = {
    "right": synth.walk_cycle(),
    "clothes": synth.walk_cycle(body=(170, 40, 40)),
    "bigger": [c.resize((294, 294), Image.LANCZOS).crop((19, 38, 275, 294)) for c in synth.walk_cycle()],
    "bighead": [big_head(lead) for lead in (1, 0, -1, 0)],
    "otherhead": [other_head(lead) for lead in (1, 0, -1, 0)],
    "sitting": [sitting(lead) for lead in (1, 0, -1, 0)],
}


@pytest.fixture
def pictures(tmp_path):
    synth.save(synth.sheet([[synth.character(0)]]), tmp_path / "hero.png")
    for name, cells in MOTIONS.items():
        synth.save(synth.sheet([cells]), tmp_path / f"{name}.png")
    return tmp_path


def values(payload):
    return payload["items"][0]["median"]


def measure(cli, name):
    code, payload = cli("compare", f"{name}.png", "--still", "hero.png", "--grid", "4x1", "--out", f"{name}-cmp.png")
    assert (code, payload["status"]) == (0, "pass")
    return values(payload)


def test_wrong_pictures_move_the_values_and_never_the_verdict(cli, pictures):
    right = measure(cli, "right")
    assert right["head_scale"] == 1.0 and right["head_residual"] < 1
    assert right["height_ratio"] == pytest.approx(1.0, abs=0.03)

    clothes = measure(cli, "clothes")
    assert clothes["colour_l1"] > 2 * right["colour_l1"]
    assert clothes["height_ratio"] == right["height_ratio"]

    bigger = measure(cli, "bigger")
    assert 1.1 <= bigger["head_scale"] <= 1.18 and bigger["height_ratio"] > 1.1  # drawn at 1.15

    bighead = measure(cli, "bighead")
    assert bighead["head_scale"] >= 1.1 and bighead["height_ratio"] < 1.12

    otherhead = measure(cli, "otherhead")
    assert otherhead["head_residual"] > 20 > right["head_residual"]

    sat = measure(cli, "sitting")
    assert sat["height_ratio"] < 0.85 and sat["head_scale"] == 1.0
    assert (pictures / "clothes-cmp.png").is_file()


def test_frames_are_listed_with_their_values(cli, pictures):
    _, payload = cli("compare", "right.png", "--still", "hero.png", "--grid", "4x1", "--out", "c.png")
    item = payload["items"][0]
    assert item["still"] == "hero.png" and item["still_chosen"] == "given" and item["same_scale"]
    assert [f["frame"] for f in item["frames"]] == ["r0c0", "r0c1", "r0c2", "r0c3"]
    assert set(item["frames"][0]) == {"frame", "head_scale", "head_residual", "height_ratio", "width_ratio",
                                      "colour_l1", "head_scale_at_limit"}
    assert payload["outputs"] == ["c.png"]


def test_one_sheet_alone_uses_the_first_frame(cli, pictures):
    code, payload = cli("compare", "right.png", "--out", "c.png")
    item = payload["items"][0]
    assert (code, item["still"], item["still_chosen"]) == (0, "r0c0", "first_frame")
    assert item["frames"][0]["colour_l1"] == 0
    _, payload = cli("compare", "right.png", "--base", "r0c1", "--out", "d.png")
    assert payload["items"][0]["still"] == "r0c1"


def test_boxes_on_one_picture(cli, pictures):
    code, payload = cli("compare", "right.png", "--still-rect", "256,0,256,256", "--rect", "0,0,256,256",
                        "--rect", "512,0,256,256", "--out", "c.png")
    assert code == 0
    item = payload["items"][0]
    assert item["still"] == "[256,0,256,256]" and [f["frame"] for f in item["frames"]] == ["rect0", "rect1"]


def test_a_box_of_the_still_file(cli, pictures):
    code, payload = cli("compare", "right.png", "--grid", "4x1", "--still", "clothes.png", "--still-rect",
                        "0,0,256,256", "--out", "c.png")
    assert code == 0 and values(payload)["colour_l1"] > 0.5


def test_a_rect_list_groups_frames_and_finds_the_still(cli, pictures):
    listed = {"frames": {f"walk_{i}.png": {"frame": {"x": i * 256, "y": 0, "w": 256, "h": 256}} for i in range(4)}}
    listed["frames"]["idle_0.png"] = {"frame": {"x": 256, "y": 0, "w": 256, "h": 256}}
    (pictures / "list.json").write_text(json.dumps(listed))
    code, payload = cli("compare", "right.png", "--rects", "list.json", "--base", "idle", "--out", "c.png")
    assert code == 0
    assert [(i["file"], i["still"]) for i in payload["items"]] == [("walk", "idle_0.png")]


def test_frame_files_and_folders(cli, pictures):
    (pictures / "walk").mkdir()
    for i, cell in enumerate(MOTIONS["clothes"]):
        synth.save(cell, pictures / "walk" / f"{i}.png")
    code, payload = cli("compare", "walk", "--still", "hero.png", "--key", "auto", "--out", "c.png")
    assert code == 0 and len(payload["items"][0]["frames"]) == 4
    code, payload = cli("compare", "walk/0.png", "walk/1.png", "--still", "hero.png", "--out", "d.png")
    assert code == 0 and len(payload["items"][0]["frames"]) == 2


def test_natjang_frames_folders_share_their_output_cell(cli, tmp_path):
    """--frames-png crops each frame tight, so crops of two sheets measure differently by more than 1 px;
    the ow, oh their own frames.json records are the cell both were drawn in (S79)."""
    synth.save(synth.sheet([synth.walk_cycle()]), tmp_path / "a.png")
    synth.save(synth.sheet([[big_head(lead) for lead in (1, 0, -1, 0)]]), tmp_path / "b.png")
    for name in ("a", "b"):
        code, payload = cli("process", f"{name}.png", "--out-dir", f"out_{name}", "--grid", "4x1",
                            "--preset", "icon", "--cell", "160", "--frames-png")
        assert code == 0 and payload["items"][0]["out_cell"] == [160, 160]
    assert Image.open(tmp_path / "out_a/a_frames/row0_0.png").size != Image.open(tmp_path / "out_b/b_frames/row0_0.png").size
    code, payload = cli("compare", "out_a/a_frames", "out_b/b_frames", "--out", "c.png")
    assert code == 0
    assert all(item["same_scale"] for item in payload["items"])
    assert all(f["height_ratio"] is not None and f["head_scale"] is not None
               for item in payload["items"] for f in item["frames"])
    assert "compare_size_skipped" not in [w["code"] for w in payload["warnings"]]
    # a frame file of one folder as the still of the other stands on the same recorded cell
    code, payload = cli("compare", "out_b/b_frames", "--still", "out_a/a_frames/row0_0.png", "--out", "d.png")
    item = payload["items"][0]
    assert code == 0 and item["same_scale"] and item["median"]["height_ratio"] is not None
    assert all(f["width_ratio"] is not None for f in item["frames"])


def test_another_cell_size_leaves_size_values_empty(cli, pictures):
    synth.save(synth.sheet([[synth.character(0, 512)]], size=512), pictures / "large.png")
    code, payload = cli("compare", "right.png", "--grid", "4x1", "--still", "large.png", "--out", "c.png")
    assert code == 0
    assert values(payload)["height_ratio"] is None and values(payload)["head_scale"] is None
    assert values(payload)["colour_l1"] is not None and values(payload)["head_residual"] is not None
    assert "compare_size_skipped" in [w["code"] for w in payload["warnings"]]
    _, payload = cli("compare", "right.png", "--grid", "4x1", "--still", "large.png", "--same-scale",
                     "--out", "d.png")
    assert values(payload)["height_ratio"] == pytest.approx(0.5, abs=0.03)


@pytest.fixture
def packed(cli, tmp_path):
    for name, cells in (("hero", [synth.character(0)]), ("hero_walk", MOTIONS["right"]),
                        ("hero_red", MOTIONS["clothes"])):
        synth.save(synth.sheet([cells]), tmp_path / f"{name}.png")
        code, _ = cli("process", f"{name}.png", "--out-dir", "p", "--grid", f"{len(cells)}x1", "--motion", "other",
                      "--preset", "char", "--cell", "256", "--directions", "r", "--frames-png")
        assert code in (0, 3)
    (tmp_path / "packed").mkdir()
    code, payload = cli("pack", "p", "--out", "packed/a.webp")
    assert code in (0, 3), payload
    return tmp_path


@pytest.mark.parametrize("given", ["packed/a.json", "packed", "packed/a.webp"])
def test_one_atlas_is_enough(cli, packed, given):
    code, payload = cli("compare", given, "--out", "c.png")
    assert code == 0, payload
    rows = {i["file"]: i for i in payload["items"]}
    assert set(rows) == {"hero_walk/r", "hero_red/r"}
    assert {i["still"] for i in rows.values()} == {"hero/r/0"} and rows["hero_walk/r"]["still_chosen"] == "same_name"
    assert rows["hero_red/r"]["median"]["colour_l1"] > 2 * rows["hero_walk/r"]["median"]["colour_l1"]


def test_atlas_choices(cli, packed):
    _, payload = cli("compare", "packed/a.json", "--base", "hero_red", "--focus", "hero_walk", "--out", "c.png")
    assert [(i["file"], i["still"], i["still_chosen"]) for i in payload["items"]] == [
        ("hero_walk/r", "hero_red/r/0", "given")]
    sprite = json.loads((packed / "packed/a.json").read_text())["sprites"]["hero/r/0"]
    box = ",".join(str(sprite[k]) for k in "xywh")
    _, payload = cli("compare", "packed/a.json", "--still-rect", box, "--focus", "hero_walk", "--out", "d.png")
    item = payload["items"][0]
    assert item["still"] == f"[{box}]" and item["same_scale"] and item["median"]["height_ratio"] is not None
    _, payload = cli("compare", "packed/a.json", "--still", "hero.png", "--focus", "hero_walk", "--out", "e.png")
    assert payload["items"][0]["still"] == "hero.png"


@pytest.mark.parametrize("args, code", [
    (("packed/a.json", "--base", "nobody"), "base_not_found"),
    (("packed/a.json", "--focus", "nobody"), "focus_not_found"),
    (("packed/a.json", "--still-rect", "0,0,99999,9"), "box_outside"),
    (("right.png", "--still", "hero.png", "--rect", "900,0,256,256"), "box_outside"),
    (("right.png", "--still", "p"), "one_still"),
    (("hero.png", "--still", "empty.png"), "still_empty"),
])
def test_wrong_requests_say_why(cli, packed, pictures, args, code):
    synth.save(Image.new("RGBA", (64, 64), (0, 255, 0, 255)), packed / "empty.png")
    status, payload = cli("compare", *args, "--out", "c.png")
    assert status == 1 and code in [w["code"] for w in payload["warnings"]], payload
    assert not (packed / "c.png").exists()


@pytest.mark.parametrize("args", [
    ("right.png", "--still", "hero.png", "--base", "r0c0"),
    ("right.png", "--grid", "4x1", "--rect", "0,0,9,9"),
    ("right.png", "--still-rect", "1,2,3"),
    ("right.png",  "--out", "c.jpg"),
    ("packed/a.json", "--grid", "4x1"),
])
def test_contradicting_options_are_usage_errors(cli, packed, pictures, args):
    status, _ = cli("compare", *args, *([] if "--out" in args else ["--out", "c.png"]))
    assert status == 2


def test_the_still_is_never_overwritten(cli, pictures):
    before = (pictures / "hero.png").read_bytes()
    code, _ = cli("compare", "right.png", "--still", "hero.png", "--out", "hero.png", "--force")
    assert code == 1 and (pictures / "hero.png").read_bytes() == before
    assert np.asarray(Image.open(pictures / "hero.png")).shape == (256, 256, 4)


def test_width_follows_width_and_the_median_is_not_the_first_frame(cli, pictures):
    cells = [synth.character(0), synth.character(1), synth.character(1), synth.character(1)]
    synth.save(synth.sheet([cells]), pictures / "mixed.png")
    _, payload = cli("compare", "mixed.png", "--still", "hero.png", "--grid", "4x1", "--out", "c.png")
    item = payload["items"][0]
    widths = [f["width_ratio"] for f in item["frames"]]
    assert widths[0] == 1.0 and widths[1] > 1.2
    assert item["median"]["width_ratio"] == widths[1] != item["median"]["height_ratio"]


def test_the_same_art_elsewhere_in_its_cell_gives_the_same_values():
    from natjang import compare

    still = np.array(synth.character(0, 1024))
    for step in ((0, 0), (1, 0), (0, 1), (3, 5), (17, 31)):
        value = compare.values_of(still, [np.roll(still, step, (0, 1))], [True])[0]
        assert (value["head_scale"], value["head_residual"], value["height_ratio"]) == (1.0, 0.0, 1.0), step


@pytest.mark.parametrize("factor", [0.7, 1.2, 1.5, 2.0])
def test_head_scale_is_found_far_from_one(factor):
    from natjang import compare

    def placed(k):
        art = synth.character(0, 512)
        art = art.resize((round(512 * k),) * 2, Image.LANCZOS)
        cell = Image.new("RGBA", (1100, 1100))
        cell.paste(art, ((1100 - art.width) // 2,) * 2)
        return np.array(cell)

    value = compare.values_of(placed(1), [placed(factor)], [True])[0]
    assert value["head_scale"] == pytest.approx(factor, abs=0.04)
    assert value["head_scale_at_limit"] == (factor == 2.0)


def test_a_stray_pixel_does_not_set_the_size():
    from natjang import compare

    still = np.array(synth.character(0))
    frame = still.copy()
    frame[0, 0] = frame[255, 255] = (0, 0, 0, 255)
    value = compare.values_of(still, [frame], [True])[0]
    assert (value["head_scale"], value["height_ratio"], value["width_ratio"]) == (1.0, 1.0, 1.0)


def test_each_direction_takes_the_still_of_its_own_direction():
    from natjang import compare

    groups = {"hero/r": ["hero/r/0"], "hero/d": ["hero/d/0"], "hero_walk/d": ["a", "b"], "hero_walk/r": ["c", "d"],
              "heroine/r": ["heroine/r/0"], "hero_big/r": ["heroine/x"], "hero_big_walk/r": ["e", "f"]}
    chosen = {g: still for g, still, _ in compare.choose(groups, None, None, False)}
    assert chosen == {"hero_walk/d": "hero/d/0", "hero_walk/r": "hero/r/0", "hero_big_walk/r": "heroine/x"}


@pytest.mark.parametrize("names, label", [
    (["Hero 0.aseprite", "Hero 1.aseprite"], "Hero"), (["Hero (walk) 0.ase", "Hero (walk) 1.ase"], "Hero (walk)"),
    (["walk (0).png", "walk (1).png"], "walk"), (["0", "1"], "frames"), (["walk_0_r", "walk_1_r"], "frames"),
])
def test_rect_list_names(cli, pictures, names, label):
    listed = {"frames": {n: {"frame": {"x": i * 256, "y": 0, "w": 256, "h": 256}} for i, n in enumerate(names)}}
    (pictures / "list.json").write_text(json.dumps(listed))
    code, payload = cli("compare", "right.png", "--rects", "list.json", "--out", "c.png")
    assert code == 0
    assert [(i["file"], len(i["frames"])) for i in payload["items"]] == [(label, 2)]


def folder_of(path, cells, names=None):
    path.mkdir(parents=True)
    for i, cell in enumerate(cells):
        synth.save(cell, path / (names[i] if names else f"{i}.png"))


def test_folders_of_one_name_stay_two_motions(cli, pictures):
    folder_of(pictures / "a" / "walk", MOTIONS["right"])
    folder_of(pictures / "b" / "walk", MOTIONS["clothes"])
    code, payload = cli("compare", "a/walk", "b/walk", "--still", "hero.png", "--out", "c.png")
    assert code == 0
    assert [(i["file"], len(i["frames"])) for i in payload["items"]] == [("walk", 4), ("walk (2)", 4)]
    assert payload["items"][1]["median"]["colour_l1"] > 2 * payload["items"][0]["median"]["colour_l1"]


def test_frame_files_are_read_in_number_order(cli, pictures):
    folder_of(pictures / "f", MOTIONS["right"], ["f8.png", "f9.png", "f10.png", "f11.png"])
    _, payload = cli("compare", "f", "--out", "c.png")
    assert payload["items"][0]["still"] == "f8.png"
    assert [f["frame"] for f in payload["items"][0]["frames"]] == ["f8.png", "f9.png", "f10.png", "f11.png"]


def test_nothing_is_compared_with_itself_in_silence(cli, pictures):
    code, payload = cli("compare", "hero.png", "--out", "c.png")
    assert code == 1 and payload["warnings"][-1]["code"] == "no_motion"
    code, payload = cli("compare", "right.png", "--still", "right.png", "--out", "c.png")
    assert code == 1 and payload["warnings"][-1]["code"] == "same_picture"
    _, payload = cli("compare", "right.png", "--out", "c.png")
    assert "compare_first_frame" in [w["code"] for w in payload["warnings"]]


def test_the_picture_shows_the_still_then_the_frames(cli, pictures):
    cli("compare", "clothes.png", "--still", "hero.png", "--grid", "4x1", "--bg", "dark", "--out", "c.png")
    shown = np.array(Image.open(pictures / "c.png").convert("RGB")).astype(int)
    red = (shown[..., 0] > 140) & (shown[..., 1] < 70) & (shown[..., 2] < 70)
    blue = (shown[..., 2] > 150) & (shown[..., 0] < 90) & (shown[..., 1] < 120)
    tile = shown.shape[1] // 5
    assert blue[:, :tile].sum() > 500 and not red[:, :tile].any()
    for k in range(1, 5):
        assert red[:, k * tile + 12:(k + 1) * tile].sum() > 500, k


def test_a_long_motion_is_wrapped(cli, pictures):
    synth.save(synth.sheet([[MOTIONS["right"][i % 4] for i in range(14)]]), pictures / "long.png")
    cli("compare", "long.png", "--grid", "14x1", "--out", "c.png")
    width, height = Image.open(pictures / "c.png").size
    assert width < 13 * 160 and height > 400


@pytest.mark.parametrize("target", ["right.png", "hero.png"])
def test_no_input_is_written_over(cli, pictures, target):
    before = (pictures / target).read_bytes()
    code, _ = cli("compare", "right.png", "--still", "hero.png", "--out", target, "--force")
    assert code == 1 and (pictures / target).read_bytes() == before


def test_an_atlas_page_is_not_written_over_and_a_broken_one_is_refused(cli, packed):
    page = packed / "packed" / "a.webp"
    manifest = json.loads((packed / "packed" / "a.json").read_text())
    manifest["atlases"][0]["file"] = "page.png"
    Image.open(page).save(packed / "packed" / "page.png")
    (packed / "packed" / "a.json").write_text(json.dumps(manifest))
    before = (packed / "packed" / "page.png").read_bytes()
    code, _ = cli("compare", "packed/a.json", "--out", "packed/page.png", "--force")
    assert code == 1 and (packed / "packed" / "page.png").read_bytes() == before
    _, payload = cli("compare", "packed/a.json", "--out", "c.png")
    assert "atlas_changed" in [w["code"] for w in payload["warnings"]] and payload["status"] == "pass"
    Image.new("RGBA", (8, 8)).save(packed / "packed" / "page.png")
    code, payload = cli("compare", "packed/a.json", "--out", "d.png")
    assert code != 0 and not (packed / "d.png").exists()


def test_a_trimmed_sprite_goes_back_to_its_place():
    from natjang import compare

    page = np.zeros((20, 20, 4), np.uint8)
    page[2:8, 3:9] = 255
    sprite = {"atlas": 0, "x": 3, "y": 2, "w": 6, "h": 6, "ow": 16, "oh": 16, "ox": 5, "oy": 7}
    cell = compare.cell_of([page], sprite)
    assert np.argwhere(cell[..., 3]).min(axis=0).tolist() == [7, 5] and cell[..., 3].sum() == 36 * 255
    assert compare.cell_of([page], {**sprite, "ox": -2})[..., 3].sum() == 24 * 255


def test_folders_that_cannot_stand_for_an_atlas(cli, packed):
    code, payload = cli("compare", "p", "--out", "c.png")
    assert code == 1 and payload["warnings"][-1]["code"] == "process_folder"
    (packed / "packed" / "b.json").write_bytes((packed / "packed" / "a.json").read_bytes())
    code, payload = cli("compare", "packed", "--out", "c.png")
    assert code == 1 and payload["warnings"][-1]["code"] == "several_atlases"
    (packed / "packed" / "b.json").write_text('{"generator":"natjang","kind":"atlas","atlases":null}')
    synth.save(synth.character(0), packed / "packed" / "one.png")
    code, payload = cli("compare", "packed/one.png", "--still", "hero.png", "--out", "c.png")
    assert code == 0, payload


@pytest.mark.parametrize("shape", [(300, 1), (1, 300), (5, 5), (1, 1)])
def test_slivers_are_measured_or_left_empty_without_a_crash(shape):
    from natjang import compare

    thin = np.full(shape + (4,), 255, np.uint8)
    square = np.full((5, 5, 4), 255, np.uint8)
    for frame, same in ((thin, True), (square, False)):
        assert compare.values_of(thin, [frame], [same])[0]["head_residual"] is None


def test_values_are_printed_without_json(cli, pictures, capsys):
    capsys.readouterr()
    assert main(["compare", "right.png", "--still", "hero.png", "--grid", "4x1", "--out", "c.png"]) == 0
    printed = capsys.readouterr().out
    assert "colour_l1=" in printed and "pass" not in printed.splitlines()[1]
