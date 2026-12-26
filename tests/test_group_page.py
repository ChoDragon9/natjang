"""pack --group-page: every frame of an animation on one page, and groups that cannot be, on purpose."""

import json
import random

import numpy as np
import pytest
from PIL import Image

from natjang import atlas
from natjang.report import NatjangError
from test_atlas import blob, call, codes, frames_json, save


def strip(folder, name, count, w, h, step=0):
    """A strip whose frames get shorter by ``step`` px, so sorting by height would scatter them."""
    cells = [np.pad(blob(w, h - step * i, (90 + 10 * i, 90, 160)), ((step * i, 0), (0, 0), (0, 0)))
             for i in range(count)]
    return save(np.concatenate(cells, axis=1), folder / f"{name}_anim_{count}f.png")


def pages_of(out):
    data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    return data, {g: {data["sprites"][f]["atlas"] for f in a["frames"]} for g, a in data["animations"].items()}


def assert_pixels(out, name, expected):
    data, _ = pages_of(out)
    s = data["sprites"][name]
    page = np.asarray(Image.open(out.parent / data["atlases"][s["atlas"]]["file"]).convert("RGBA"))
    crop = expected[s["oy"]:s["oy"] + s["h"], s["ox"]:s["ox"] + s["w"]]
    assert (page[s["y"]:s["y"] + s["h"], s["x"]:s["x"] + s["w"]] == crop).all()


@pytest.fixture
def many(tmp_path):
    """Six groups with interleaved heights and two loose sprites: several 256 px pages."""
    folder = tmp_path / "art"
    for i in range(6):
        strip(folder, f"g{i}", 4, 50, 90 - i, step=12)
    save(blob(40, 40), folder / "loose_a.png")
    save(blob(30, 85), folder / "loose_b.png")
    return folder


def test_many_groups_stay_whole_over_several_pages(many, tmp_path):
    plain, out = tmp_path / "p" / "a.png", tmp_path / "g" / "a.png"
    call("pack", many, "--out", plain, "--max-size", "256")
    assert any(len(on) > 1 for on in pages_of(plain)[1].values())  # the fault the flag is for
    result = call("pack", many, "--out", out, "--max-size", "256", "--group-page")
    data, groups = pages_of(out)
    assert len(data["atlases"]) > 1 and len(data["sprites"]) == 26
    assert all(len(on) == 1 for on in groups.values()) and "group_split" not in codes(result)
    assert len(data["atlases"]) < 6 + 2  # groups and loose sprites share pages
    assert call("pack", "--check", out.with_suffix(".json"))["status"] == "pass"
    for i in range(4):
        assert_pixels(out, f"g3/{i}", np.asarray(Image.open(many / "g3_anim_4f.png"))[:, 50 * i:50 * i + 50])


def test_a_group_too_large_for_a_page_is_split_and_said(tmp_path):
    folder, out = tmp_path / "art", tmp_path / "out" / "a.png"
    strip(folder, "huge", 9, 100, 100)
    strip(folder, "small", 3, 40, 40)
    result = call("pack", folder, "--out", out, "--max-size", "256", "--group-page")
    said = [w for w in result["warnings"] if w["code"] == "group_split"]
    data, groups = pages_of(out)
    assert result["status"] == "warn" and len(said) == 1 and said[0]["level"] == "warn"
    assert said[0]["message"].startswith("huge:") and said[0]["value"] == len(groups["huge"]) == 3
    assert len(groups["small"]) == 1 and len(data["sprites"]) == 12
    assert call("pack", "--check", out.with_suffix(".json"))["status"] == "pass"


def test_without_a_group_the_flag_changes_nothing(tmp_path):
    folder = tmp_path / "art"
    for i in range(12):
        save(blob(40 + 3 * i, 90 - 4 * i), folder / f"s{i}.png")
    written = []
    for name, flags in (("p", []), ("g", ["--group-page"])):
        result = call("pack", folder, "--out", tmp_path / name / "a.png", "--max-size", "128", *flags)
        assert result["status"] == "pass"
        written.append({f.name: f.read_bytes() for f in (tmp_path / name).iterdir()})
    assert written[0] == written[1] and len(written[0]) > 2


def test_renamed_frames_still_count_as_their_group(many, tmp_path):
    names, out = tmp_path / "names.json", tmp_path / "out" / "a.png"
    # names that sort far apart, and a loose sprite named like a frame of a group
    names.write_text(json.dumps({"g0/0": "zz", "g0/3": "aa", "loose_a": "g1/9"}), encoding="utf-8")
    call("pack", many, "--out", out, "--max-size", "256", "--group-page", "--rename-map", names)
    data, groups = pages_of(out)
    assert data["animations"]["g0"]["frames"] == ["zz", "g0/1", "g0/2", "aa"]
    assert all(len(on) == 1 for on in groups.values()) and "g1/9" in data["sprites"]


def test_a_split_group_is_named_by_its_own_name_after_renaming(tmp_path):
    folder, names = tmp_path / "art", tmp_path / "names.json"
    strip(folder, "huge", 9, 100, 100)
    names.write_text(json.dumps({f"huge/{i}": f"n{i}" for i in range(9)}), encoding="utf-8")
    result = call("pack", folder, "--out", tmp_path / "a.png", "--max-size", "256", "--group-page",
                  "--rename-map", names)
    assert [w["message"].split(":")[0] for w in result["warnings"] if w["code"] == "group_split"] == ["huge"]


def test_groups_from_frames_json(tmp_path):
    source, out = frames_json(tmp_path / "in"), tmp_path / "out" / "a.png"
    save(blob(80, 55), tmp_path / "in" / "between.png")
    call("pack", source, tmp_path / "in" / "between.png", "--out", out, "--max-size", "80", "--group-page")
    data, groups = pages_of(out)
    assert len(data["atlases"]) == 2 and len(groups["s/S"]) == 1


def test_a_frame_larger_than_a_page_still_writes_nothing(tmp_path):
    strip(tmp_path / "art", "wide", 2, 300, 40)
    result = call("pack", tmp_path / "art", "--out", tmp_path / "out" / "a.png", "--max-size", "256", "--group-page")
    assert codes(result) == {"sprite_too_large"} and not (tmp_path / "out").exists()


def test_check_refuses_the_flag():
    with pytest.raises((SystemExit, NatjangError)):
        call("pack", "--check", "a.json", "--group-page")


@pytest.mark.parametrize("seed", range(12))
def test_random_groups_never_overlap_vanish_or_split_unsaid(seed):
    pick = random.Random(seed)
    boxes, group_of = [], {}
    for g in range(pick.randint(1, 15)):
        for i in range(pick.randint(1, 14)):
            name = f"{g}/{i}"
            boxes.append((name, pick.randint(1, 120), pick.randint(1, 120)))
            if g % 4:
                group_of[name] = str(g)
    pages = atlas.arrange(boxes, 256, 2, group_of)
    assert pages == atlas.arrange(boxes[::-1], 256, 2, group_of)
    size = {n: (w, h) for n, w, h in boxes}
    assert sorted(n for p in pages for n in p["at"]) == sorted(size)
    for page in pages:
        assert max(page["size"]) <= 256
        assert atlas.rect_problems([(*at, *size[n]) for n, at in page["at"].items()], page["size"], 2) == ([], [])
    said = {f["message"].split(":")[0] for f in atlas._split_groups(pages, group_of, 256)}
    for group in set(group_of.values()):
        on = [p for p in pages if any(group_of.get(n) == group for n in p["at"])]
        alone = atlas.arrange([b for b in boxes if group_of.get(b[0]) == group], 256, 2)
        assert (len(on) > 1) == (group in said)
        assert len(on) == 1 or len(alone) > 1  # split only when it does not fit even alone
