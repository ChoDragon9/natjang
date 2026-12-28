"""pack, pack --check and preview: made-up sprites and inputs that are wrong on purpose."""

import json

import numpy as np
import pytest
from PIL import Image

from natjang import atlas, limits
from natjang.cli import Parser
from natjang.report import NatjangError


def call(*args):
    parser = Parser(prog="natjang", allow_abbrev=False)
    atlas.add_parsers(parser.add_subparsers(dest="command", required=True, parser_class=Parser), Parser)
    return atlas.run(parser.parse_args([str(a) for a in args]))


def codes(payload):
    return {w["code"] for w in payload["warnings"]}


def error_code(*args):
    with pytest.raises(NatjangError) as caught:
        call(*args)
    return caught.value.code


def blob(w, h, colour=(200, 60, 40), alpha=255):
    """A solid ellipse with a 3 px clear margin."""
    ys, xs = np.mgrid[:h, :w]
    inside = ((xs - (w - 1) / 2) / (w / 2 - 3)) ** 2 + ((ys - (h - 1) / 2) / (h / 2 - 3)) ** 2 <= 1
    out = np.zeros((h, w, 4), np.uint8)
    out[inside] = (*colour, alpha)
    return out


def save(array, path, **options):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(array).save(path, **options)
    return path


@pytest.fixture
def art(tmp_path):
    folder = tmp_path / "art"
    save(blob(60, 80), folder / "tree.png")
    save(blob(40, 30, (40, 80, 200)), folder / "rock.png")
    save(np.concatenate([blob(50, 64 - 4 * i, (90 + 30 * i, 90, 160)) if i == 0 else
                         np.pad(blob(50, 64 - 4 * i, (90 + 30 * i, 90, 160)), ((4 * i, 0), (0, 0), (0, 0)))
                         for i in range(4)], axis=1), folder / "hero_anim_4f.png")
    return folder


@pytest.fixture
def packed(art, tmp_path):
    out = tmp_path / "out" / "atlas.webp"
    return out, call("pack", art, "--out", out)


def edit(out, change):
    path = out.with_suffix(".json")
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def frames_json(folder, frames=None, **more):
    """What process --frames-png writes."""
    entries = []
    for i in range(2):
        save(blob(30, 40, (30, 120 + 40 * i, 220)), folder / "s.frames" / f"{i}.png")
        entries.append({"file": f"s.frames/{i}.png", "name": f"s/S/{i}", "group": "s/S", "index": 1 - i,
                        "ow": 100, "oh": 100, "ox": 35, "oy": 50, "w": 30, "h": 40, "ax": 15.5, "by": 40 + i,
                        "regions": [{"kind": "mark_removed", "box": [4, 4, 10, 10]}] if i == 0 else []})
    data = {"generator": "natjang", "kind": "frames", "schema": 1, "sheet": "s", "fps": 12, "motion": "walk",
            "frames": entries if frames is None else frames(entries), **more}
    path = folder / "s.frames.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ---------------------------------------------------------------- pack

def test_pack_puts_every_pixel_where_the_manifest_says(art, tmp_path):
    out = tmp_path / "a.webp"
    result = call("pack", art, "--out", out, "--lossless")
    assert result["status"] == "pass" and result["metrics"]["sprites"] == 6
    data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    page = np.array(Image.open(out).convert("RGBA"))
    assert [page.shape[1], page.shape[0]] == data["atlases"][0]["size"]
    tree, source = data["sprites"]["tree"], np.array(Image.open(art / "tree.png"))
    back = np.zeros_like(source)
    back[tree["oy"]:tree["oy"] + tree["h"], tree["ox"]:tree["ox"] + tree["w"]] = \
        page[tree["y"]:tree["y"] + tree["h"], tree["x"]:tree["x"] + tree["w"]]
    assert np.array_equal(back, source)
    assert (tree["ax"] + tree["ox"], tree["by"] + tree["oy"]) == (30, 80)
    assert result["items"][0]["alpha0_rgb_nonzero"] == 0


def test_strip_name_becomes_an_animation(packed):
    data = json.loads(packed[0].with_suffix(".json").read_text(encoding="utf-8"))
    assert data["animations"] == {"hero": {"frames": [f"hero/{i}" for i in range(4)], "fps": 8, "baseline": 64}}
    assert "fps_default" in codes(packed[1])


def test_strip_that_does_not_divide(tmp_path):
    save(blob(50, 20), tmp_path / "x_anim_4f.png")
    assert error_code("pack", tmp_path / "x_anim_4f.png", "--out", tmp_path / "a.webp") == "strip_not_divisible"
    save(blob(50, 20), tmp_path / "x_anim_0f.png")
    assert error_code("pack", tmp_path / "x_anim_0f.png", "--out", tmp_path / "a.webp") == "strip_not_divisible"


@pytest.mark.parametrize("gutter", [0, 1, 2, 7])
def test_random_boxes_keep_the_gutter_and_the_order_is_fixed(gutter):
    rng = np.random.default_rng(3)
    boxes = [(f"s{i:03d}", int(rng.integers(1, 90)), int(rng.integers(1, 90))) for i in range(150)]
    pages = atlas.arrange(boxes, 256, gutter)
    assert pages == atlas.arrange(boxes[::-1], 256, gutter)
    sizes = {n: (w, h) for n, w, h in boxes}
    assert sorted(n for p in pages for n in p["at"]) == sorted(sizes)
    for page in pages:
        assert max(page["size"]) <= 256
        rects = [(*at, *sizes[n]) for n, at in page["at"].items()]
        assert atlas.rect_problems(rects, page["size"], gutter) == ([], [])


def test_spacing_check_sees_pairs_edges_and_corners():
    assert atlas.rect_problems([(2, 2, 10, 10), (13, 2, 10, 10)], (25, 14), 2) == ([], [(0, 1)])       # 1 px
    assert atlas.rect_problems([(2, 2, 10, 10), (13, 13, 10, 10)], (25, 25), 2) == ([], [(0, 1)])      # diagonal
    assert atlas.rect_problems([(2, 2, 10, 10), (14, 2, 10, 10)], (26, 14), 2) == ([], [])
    assert atlas.rect_problems([(1, 2, 10, 10)], (25, 25), 2) == ([], [(0, None)])
    assert atlas.rect_problems([(2, 2, 10, 10), (5, 5, 2, 2)], (25, 25), 0)[0] == [(0, 1)]             # one inside


def test_too_large_sprite_fails_and_writes_nothing(art, tmp_path):
    out = tmp_path / "out" / "a.webp"
    result = call("pack", art, "--out", out, "--max-size", "64")
    assert result["status"] == "fail" and codes(result) >= {"sprite_too_large"} and not out.parent.exists()


def test_largest_sprite_that_fits(tmp_path):
    save(np.full((60, 60, 4), 255, np.uint8), tmp_path / "in" / "a.png")
    assert call("pack", tmp_path / "in", "--out", tmp_path / "a.png", "--max-size", "64")["status"] == "pass"
    assert call("pack", tmp_path / "in", "--out", tmp_path / "b.png", "--max-size", "64",
                "--gutter", "3")["status"] == "fail"


def test_many_pages_and_stale_pages_go_away(tmp_path):
    for i in range(6):
        save(np.full((50, 50, 4), 40 * i + 10, np.uint8), tmp_path / "in" / f"s{i}.png")
    out = tmp_path / "out" / "a.webp"
    first = call("pack", tmp_path / "in", "--out", out, "--max-size", "110")
    names = sorted(p.name for p in out.parent.iterdir())
    assert first["status"] == "pass" and names == ["a.json", "a_01.webp", "a_02.webp"]
    (out.parent / "a_note.webp").write_bytes(b"not ours")
    call("pack", tmp_path / "in", "--out", out, "--force")
    assert sorted(p.name for p in out.parent.iterdir()) == ["a.json", "a.webp", "a_note.webp"]


def test_lossy_animated_and_other_inputs_are_refused(tmp_path):
    out = tmp_path / "out.webp"
    assert error_code("pack", save(blob(40, 40), tmp_path / "a.webp", quality=80), "--out", out) == "lossy_input"
    Image.fromarray(blob(40, 40)).convert("RGB").save(tmp_path / "b.jpg")
    assert error_code("pack", tmp_path / "b.jpg", "--out", out) == "lossy_input"
    (tmp_path / "b.jpg").rename(tmp_path / "c.png")  # the content decides, not the name
    assert error_code("pack", tmp_path / "c.png", "--out", out) == "lossy_input"
    frames = [Image.fromarray(blob(20, 20, (c, 0, 0))) for c in (50, 250)]
    frames[0].save(tmp_path / "d.png", save_all=True, append_images=frames[1:])
    assert error_code("pack", tmp_path / "d.png", "--out", out) == "animated_input"
    (tmp_path / "e.zip").write_bytes(b"PK")
    assert error_code("pack", tmp_path / "e.zip", "--out", out) == "bad_input"
    good = save(blob(40, 40), tmp_path / "f.webp", lossless=True)
    assert call("pack", good, "--out", out)["status"] == "pass"


def test_duplicate_names(art, tmp_path):
    other = save(blob(20, 20), tmp_path / "more" / "tree.png")
    assert error_code("pack", art, other, "--out", tmp_path / "a.webp") == "duplicate_name"
    strip = save(blob(40, 20), tmp_path / "more" / "hero_anim_2f.png")
    assert error_code("pack", art, strip, "--out", tmp_path / "a.webp") == "duplicate_name"


def test_inputs_and_earlier_outputs_are_not_overwritten(art, packed, tmp_path):
    before = (art / "tree.png").read_bytes()
    assert error_code("pack", art, "--out", packed[0]) == "output_exists"
    assert error_code("pack", art, "--out", art / "tree.png", "--force") == "would_overwrite_input"
    index = frames_json(tmp_path / "f")
    kept = index.read_bytes()
    with pytest.raises(SystemExit):  # a manifest may not take a name that process writes
        call("pack", index, "--out", tmp_path / "f" / "x.png", "--manifest", index, "--force")
    assert (art / "tree.png").read_bytes() == before and index.read_bytes() == kept
    assert not list(art.glob(".natjang-*"))


@pytest.mark.parametrize("args", [["--out", "a.jpg"], [], ["--out", "a.webp", "--gutter", "-1"],
                                  ["--out", "a.webp", "--max-size", "99999"], ["--out", "a.webp", "--gut", "2"],
                                  ["--out", "a.webp", "--manifest", "elsewhere/a.json"], ["--check", "a.json"]])
def test_usage_errors(art, args):
    with pytest.raises(SystemExit) as stop:
        call("pack", art, *args)
    assert stop.value.code == 2


def test_hidden_colour_is_cleared(tmp_path):
    dirty = blob(40, 40)
    dirty[dirty[..., 3] == 0] = (0, 255, 0, 0)
    dirty[20, 20] = (0, 255, 0, 0)  # a hole that stays inside the crop
    save(dirty, tmp_path / "a.png")
    result = call("pack", tmp_path / "a.png", "--out", tmp_path / "o.png")
    assert result["items"][0]["alpha0_rgb_nonzero"] == 0


def test_faint_sprite_survives_and_empty_one_is_said(tmp_path):
    save(blob(40, 40, alpha=9), tmp_path / "in" / "faint.png")
    save(np.zeros((40, 40, 4), np.uint8), tmp_path / "in" / "gone.png")
    result = call("pack", tmp_path / "in", "--out", tmp_path / "a.webp")
    empty = [w for w in result["warnings"] if w["code"] == "empty_sprite"]
    assert result["status"] == "warn" and len(empty) == 1 and "gone" in empty[0]["message"]
    page = np.array(Image.open(tmp_path / "a.webp").convert("RGBA"))
    assert page[..., 3].max() == 9


def test_alpha_is_exact_unless_asked_otherwise(tmp_path):
    rng = np.random.default_rng(1)
    save(rng.integers(0, 256, (64, 64, 4), np.uint8), tmp_path / "noise.png")
    exact = call("pack", tmp_path / "noise.png", "--out", tmp_path / "a.webp")
    assert exact["items"][0]["alpha_changed"] == 0
    asked = call("pack", tmp_path / "noise.png", "--out", tmp_path / "b.webp", "--alpha-quality", "10")
    assert asked["items"][0]["alpha_changed"] > 0 and "alpha_changed" not in codes(asked)


def test_changed_alpha_fails_when_it_should_be_exact():
    page = blob(40, 40)
    worse = page.copy()
    worse[20, 20, 3] = 250
    entry = {"a": {"x": 2, "y": 2, "w": 36, "h": 36}}
    _, found = atlas.page_report("a", b"", worse, entry, 2, None, page, True)
    assert [f["code"] for f in found if f["level"] == "fail"] == ["alpha_changed"]
    _, found = atlas.page_report("a", b"", worse, entry, 2, None, page, False)
    assert not [f for f in found if f["level"] == "fail"]


def test_size_warnings(tmp_path):
    save(np.full((10, 2044, 4), 255, np.uint8), tmp_path / "in" / "a.png")
    assert call("pack", tmp_path / "in", "--out", tmp_path / "a.webp")["status"] == "pass"       # exactly 2048
    save(np.full((10, 2045, 4), 255, np.uint8), tmp_path / "in" / "a.png")
    wide = call("pack", tmp_path / "in", "--out", tmp_path / "b.webp", "--max-bytes", "1")
    assert wide["status"] == "warn" and codes(wide) == {"texture_over_2048", "file_too_big"}
    assert wide["warnings"][0]["limit"] == limits.TEXTURE_SAFE_SIDE.value


# ---------------------------------------------------------------- --keep-bounds

def padded(w, h, left, top, art_w, art_h, colour=(200, 60, 40)):
    """A transparent canvas of w x h with a solid block at (left, top)."""
    out = np.zeros((h, w, 4), np.uint8)
    out[top:top + art_h, left:left + art_w] = (*colour, 255)
    return out


def test_keep_bounds_keeps_the_canvas_where_the_default_trims_it(tmp_path):
    folder = tmp_path / "art"
    save(padded(64, 48, 10, 12, 20, 30), folder / "tree.png")
    save(padded(64, 48, 40, 2, 8, 8, (40, 80, 200)), folder / "rock.png")

    trimmed = tmp_path / "trimmed" / "a.png"
    assert call("pack", folder, "--out", trimmed)["status"] == "pass"
    plain = json.loads(trimmed.with_suffix(".json").read_text(encoding="utf-8"))["sprites"]
    assert (plain["tree"]["w"], plain["tree"]["h"], plain["tree"]["ox"], plain["tree"]["oy"]) == (20, 30, 10, 12)
    assert (plain["tree"]["ox"] + plain["tree"]["ax"], plain["tree"]["oy"] + plain["tree"]["by"]) == (32, 48)

    kept = tmp_path / "kept" / "a.png"
    result = call("pack", folder, "--out", kept, "--keep-bounds")
    assert result["status"] == "pass" and call("pack", "--check", kept.with_suffix(".json"))["status"] == "pass"
    data = json.loads(kept.with_suffix(".json").read_text(encoding="utf-8"))
    page = np.array(Image.open(kept).convert("RGBA"))
    assert sorted((s["w"], s["h"], s["ow"], s["oh"], s["ox"], s["oy"]) for s in data["sprites"].values()) \
        == [(64, 48, 64, 48, 0, 0)] * 2
    for name, source in (("tree", "tree.png"), ("rock", "rock.png")):
        s = data["sprites"][name]
        assert (s["ax"], s["by"]) == (32, 48)  # the canvas bottom centre: same place the trimmed pack puts it
        back = page[s["y"]:s["y"] + s["h"], s["x"]:s["x"] + s["w"]]
        assert np.array_equal(back, np.array(Image.open(folder / source).convert("RGBA")))  # margins and all


def test_keep_bounds_strip_frames_keep_their_step_and_height(tmp_path):
    folder = tmp_path / "art"
    cells = [padded(50, 64, 5, 10 + 4 * i, 30, 40 - 4 * i, (90 + 20 * i, 90, 160)) for i in range(4)]
    save(np.concatenate(cells, axis=1), folder / "hero_anim_4f.png")
    out = tmp_path / "a.png"
    result = call("pack", folder, "--out", out, "--keep-bounds")
    assert result["status"] == "pass" and call("pack", "--check", out.with_suffix(".json"))["status"] == "pass"
    data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert data["animations"]["hero"] == {"frames": [f"hero/{i}" for i in range(4)], "fps": 8, "baseline": 64}
    page = np.array(Image.open(out).convert("RGBA"))
    strip = np.array(Image.open(folder / "hero_anim_4f.png").convert("RGBA"))
    for i in range(4):
        s = data["sprites"][f"hero/{i}"]
        assert (s["w"], s["h"], s["ow"], s["oh"], s["ox"], s["oy"], s["ax"], s["by"]) == (50, 64, 50, 64, 0, 0, 25, 64)
        assert np.array_equal(page[s["y"]:s["y"] + 64, s["x"]:s["x"] + 50], strip[:, i * 50:(i + 1) * 50])


def test_keep_bounds_puts_frames_json_back_into_its_cell(tmp_path):
    folder = tmp_path / "p"
    index = frames_json(folder)
    out = tmp_path / "kept" / "a.png"
    result = call("pack", index, "--out", out, "--keep-bounds")
    assert result["status"] == "pass" and call("pack", "--check", out.with_suffix(".json"))["status"] == "pass"
    data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    page = np.array(Image.open(out).convert("RGBA"))
    for i in (0, 1):
        s = data["sprites"][f"s/S/{i}"]
        assert (s["w"], s["h"], s["ow"], s["oh"], s["ox"], s["oy"]) == (100, 100, 100, 100, 0, 0)
        assert (s["ax"], s["by"]) == (50.5, 90 + i)  # recorded (ox + ax, oy + by)
        back = np.zeros((100, 100, 4), np.uint8)
        back[50:90, 35:65] = np.array(Image.open(folder / "s.frames" / f"{i}.png").convert("RGBA"))
        assert np.array_equal(page[s["y"]:s["y"] + 100, s["x"]:s["x"] + 100], back)
    assert data["sprites"]["s/S/0"]["regions"][0]["box"] == [39, 54, 10, 10]
    plain = tmp_path / "plain" / "a.png"
    call("pack", index, "--out", plain)
    before = json.loads(plain.with_suffix(".json").read_text(encoding="utf-8"))["sprites"]["s/S/0"]
    assert (before["w"], before["h"], before["ox"], before["oy"], before["ax"]) == (30, 40, 35, 50, 15.5)


def test_keep_bounds_refuses_a_frames_json_crop_outside_its_cell(tmp_path):
    index = frames_json(tmp_path / "p", lambda e: [{**e[0], "ox": 80}, e[1]])
    assert call("pack", index, "--out", tmp_path / "plain" / "a.png")["status"] == "pass"
    assert error_code("pack", index, "--out", tmp_path / "a.webp", "--keep-bounds") == "bad_frames_json"


def test_keep_bounds_is_refused_with_check(packed):
    with pytest.raises(SystemExit) as stop:
        call("pack", "--check", packed[0].with_suffix(".json"), "--keep-bounds")
    assert stop.value.code == 2


# ---------------------------------------------------------------- frames.json

def test_frames_json_is_followed_and_strangers_are_ignored(tmp_path):
    folder = tmp_path / "p"
    frames_json(folder)
    save(blob(300, 300), folder / "s.strip.png")
    save(blob(300, 300), folder / "s.webp", quality=80)
    result = call("pack", folder, "--out", tmp_path / "a.webp")
    data = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert result["status"] == "pass" and set(data["sprites"]) == {"s/S/0", "s/S/1"}
    assert data["animations"] == {"s/S": {"frames": ["s/S/1", "s/S/0"], "fps": 12, "baseline": 91}}
    first = data["sprites"]["s/S/0"]
    assert (first["w"], first["h"], first["ax"], first["regions"][0]["box"]) == (30, 40, 15.5, [4, 4, 10, 10])
    assert "regions" not in data["sprites"]["s/S/1"]


@pytest.mark.parametrize("file", ["../secret.png", "/etc/hosts", "a/../../secret.png", "..\\secret.png", "C:x.png", "", 3])
def test_frames_json_cannot_reach_outside(tmp_path, file):
    save(blob(30, 40), tmp_path / "secret.png")
    index = frames_json(tmp_path / "p", lambda e: [{**e[0], "file": file}])
    assert error_code("pack", index, "--out", tmp_path / "a.webp") == "unsafe_path"


def test_link_cannot_reach_outside(tmp_path):
    save(blob(30, 40), tmp_path / "secret.png")
    index = frames_json(tmp_path / "p", lambda e: [{**e[0], "file": "link.png"}])
    (tmp_path / "p" / "link.png").symlink_to(tmp_path / "secret.png")
    assert error_code("pack", index, "--out", tmp_path / "a.webp") == "unsafe_path"


@pytest.mark.parametrize("change, code", [
    ({"w": 31}, "frame_size_mismatch"), ({"file": "s.frames/9.png"}, "input_missing"),
    ({"ax": None}, "bad_frames_json"), ({"ox": 1.5}, "bad_frames_json"), ({"index": 0}, "bad_frames_json"),
    ({"by": float("nan")}, "bad_frames_json"), ({"ax": 900}, "bad_frames_json"), ({"name": "s/S/1"}, "duplicate_name"),
    ({"regions": [{"kind": "hole_removed", "box": [1, 2]}]}, "bad_frames_json")])
def test_broken_frames_json(tmp_path, change, code):
    index = frames_json(tmp_path / "p", lambda e: [{**e[0], **change}, e[1]])
    assert error_code("pack", index, "--out", tmp_path / "a.webp") == code


def test_other_json_is_refused(tmp_path):
    index = frames_json(tmp_path / "p", schema=2)
    assert error_code("pack", index, "--out", tmp_path / "a.webp") == "bad_frames_json"
    index.write_text("{", encoding="utf-8")
    assert error_code("pack", index, "--out", tmp_path / "a.webp") == "bad_json"


# ---------------------------------------------------------------- pack --check

def test_check_passes_what_pack_wrote_and_writes_nothing(packed):
    out, _ = packed
    before = {p: p.read_bytes() for p in out.parent.iterdir()}
    result = call("pack", "--check", out.with_suffix(".json"))
    assert result["status"] == "pass" and result["outputs"] == [] and result["metrics"]["gutter_violations"] == 0
    assert {p: p.read_bytes() for p in out.parent.iterdir()} == before


def test_check_catches_a_1px_gutter(tmp_path):
    for i in range(3):
        save(np.full((20, 20, 4), 200, np.uint8), tmp_path / "in" / f"{i}.png")
    out = tmp_path / "a.png"
    call("pack", tmp_path / "in", "--out", out, "--gutter", "1")
    assert call("pack", "--check", tmp_path / "a.json")["status"] == "pass"
    strict = call("pack", "--check", tmp_path / "a.json", "--gutter", "2")
    assert strict["status"] == "fail" and strict["metrics"]["gutter_violations"] > 0
    edit(out, lambda d: d.update(gutter=2))  # claims 2, has 1
    assert "gutter_violation" in codes(call("pack", "--check", tmp_path / "a.json"))


@pytest.mark.parametrize("change, code", [
    (lambda d: d["sprites"]["tree"].update(x=5000), "rect_outside"),
    (lambda d: d["sprites"]["tree"].update(x=-1), "rect_outside"),
    (lambda d: d["sprites"]["tree"].update(w=0), "rect_outside"),
    (lambda d: d["sprites"]["tree"].update(atlas=1), "manifest_field"),
    (lambda d: d["sprites"]["tree"].update(ax="left"), "manifest_field"),
    (lambda d: d["sprites"]["tree"].update(by=500), "anchor_outside"),
    (lambda d: d["sprites"]["tree"].pop("oh"), "manifest_field"),
    (lambda d: d["sprites"].update(tree=dict(d["sprites"]["rock"])), "sprite_overlap"),
    (lambda d: d["sprites"].pop("tree"), "pixels_outside_sprites"),
    (lambda d: d["sprites"].pop("hero/2"), "animation_missing_sprite"),
    (lambda d: d["animations"]["hero"].update(fps=0), "manifest_field"),
    (lambda d: d["atlases"][0].update(size=[9000, 9000]), "atlas_size_mismatch"),
    (lambda d: d["atlases"][0].update(file="gone.webp"), "atlas_missing"),
    (lambda d: d.update(sprites=[]), "manifest_field"), (lambda d: d.pop("atlases"), "manifest_field")])
def test_check_catches_broken_manifests(packed, change, code):
    result = call("pack", "--check", edit(packed[0], change))
    assert result["status"] == "fail" and code in codes(result)


def test_check_refuses_other_files(packed, tmp_path):
    out, _ = packed
    assert error_code("pack", "--check", tmp_path / "no.json") == "input_missing"
    assert error_code("pack", "--check", edit(out, lambda d: d["atlases"][0].update(file="../x.webp"))) == "unsafe_path"
    assert error_code("pack", "--check", edit(out, lambda d: d.update(kind="frames"))) == "not_an_atlas_manifest"
    (tmp_path / "twice.json").write_text('{"generator": "natjang", "generator": "natjang"}', encoding="utf-8")
    assert error_code("pack", "--check", tmp_path / "twice.json") == "bad_json"


def test_check_max_bytes(packed):
    result = call("pack", "--check", packed[0].with_suffix(".json"), "--max-bytes", "10")
    assert result["status"] == "warn" and "file_too_big" in codes(result)


# ---------------------------------------------------------------- preview

def test_preview_writes_pages_strip_and_zoom(tmp_path):
    folder = tmp_path / "p"
    frames_json(folder)
    save(blob(60, 60, (20, 230, 30)), tmp_path / "leaf.png")
    out = tmp_path / "out" / "a.webp"
    call("pack", folder, tmp_path / "leaf.png", "--out", out)
    picture = tmp_path / "qa" / "preview.png"
    result = call("preview", out, "--manifest", out.with_suffix(".json"), "--out", picture, "--zoom-edges")
    assert result["status"] == "pass"
    assert sorted(p.name for p in picture.parent.iterdir()) == ["preview.png", "preview_atlas_strip.png", "preview_atlas_zoom.png"]
    assert Image.open(picture).size == Image.open(out).size
    zoom = result["items"][0]["zoom"]
    assert zoom["shown"] == zoom["of"] == len(zoom["crops"])
    assert [c["why"] for c in zoom["crops"][:2]] == ["mark_removed", "green_art"]
    assert zoom["by_kind"]["edges"] == {"shown": 3, "of": 3}
    assert result["items"][0]["strip_rows"] == ["s/S"]


def test_strip_lines_frames_up_on_their_anchor(tmp_path):
    folder = tmp_path / "in"
    lifted = np.zeros((40, 40, 4), np.uint8)
    lifted[10:30, 10:30] = (250, 10, 10, 255)         # 10 px above the ground
    standing = np.zeros((40, 40, 4), np.uint8)
    standing[20:40, 10:30] = (250, 10, 10, 255)
    save(np.concatenate([standing, lifted], axis=1), folder / "j_anim_2f.png")
    out = tmp_path / "a.png"
    call("pack", folder, "--out", out)
    call("preview", out, "--manifest", tmp_path / "a.json", "--out", tmp_path / "v.png", "--bg", "dark")
    strip = np.array(Image.open(tmp_path / "v_atlas_strip.png").convert("RGB"))
    line = np.nonzero((strip == (255, 220, 0)).all(axis=2).mean(axis=1) > 0.9)[0]
    red = (strip == (250, 10, 10)).all(axis=2)
    half = strip.shape[1] // 2
    assert len(line) == 1
    assert np.nonzero(red[:, :half].any(axis=1))[0].max() == line[0] - 1
    assert np.nonzero(red[:, half:].any(axis=1))[0].max() == line[0] - 11


def test_zoom_says_how_many_were_left_out(tmp_path):
    for i in range(30):
        save(blob(20, 20, (40, 40, 200)), tmp_path / "in" / f"s{i}.png")
    out = tmp_path / "a.webp"
    call("pack", tmp_path / "in", "--out", out)
    result = call("preview", out, "--manifest", tmp_path / "a.json", "--out", tmp_path / "v.png", "--zoom-edges")
    zoom = result["items"][0]["zoom"]
    assert (zoom["shown"], zoom["of"]) == (24, 30) and "zoom_partial" in codes(result)


def test_preview_refuses_what_would_mislead(packed, tmp_path):
    out, _ = packed
    index, picture = out.with_suffix(".json"), tmp_path / "v.png"
    stranger = save(blob(40, 40), tmp_path / "other.webp", lossless=True)
    assert error_code("preview", stranger, "--manifest", index, "--out", picture) == "not_in_manifest"
    call("preview", out, "--manifest", index, "--out", picture)
    assert error_code("preview", out, "--manifest", index, "--out", picture) == "output_exists"
    broken = call("preview", out, "--manifest", edit(out, lambda d: d["sprites"]["tree"].update(y=9999)),
                  "--out", tmp_path / "w.png")
    assert broken["status"] == "fail" and not (tmp_path / "w.png").exists()


def test_preview_cannot_overwrite_the_atlas(art, tmp_path):
    out = tmp_path / "a.png"
    call("pack", art, "--out", out)
    before = out.read_bytes()
    assert error_code("preview", out, "--manifest", tmp_path / "a.json", "--out", out,
                      "--force") == "would_overwrite_input"
    assert out.read_bytes() == before


def test_absurd_anchor_does_not_allocate(packed, tmp_path):
    out, _ = packed
    index = edit(out, lambda d: d["sprites"]["hero/0"].update(ax=10 ** 9, ow=2 * 10 ** 9))
    assert error_code("preview", out, "--manifest", index, "--out", tmp_path / "v.png") == "preview_too_large"
