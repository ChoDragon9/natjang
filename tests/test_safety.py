"""Things that must not be destroyed or lost, each tried the wrong way on purpose."""

import json

from PIL import Image, ImageDraw

import synth
from natjang.cli import main


def _run(capsys, *args):
    capsys.readouterr()
    code = main([*map(str, args), "--json"])
    return code, json.loads(capsys.readouterr().out)


def _source(tmp_path, image, name="sheet.png"):
    folder = tmp_path / "in"
    folder.mkdir(exist_ok=True)
    synth.save(image, folder / name)
    return folder / name


def _atlas(tmp_path, capsys, name):
    loose = tmp_path / "loose"
    loose.mkdir()
    Image.new("RGBA", (20, 20), (200, 80, 40, 255)).save(loose / "a.png")
    (tmp_path / "out").mkdir(exist_ok=True)
    assert _run(capsys, "pack", loose, "--out", tmp_path / "out" / name)[0] == 0
    return loose


def test_process_never_replaces_an_atlas_manifest(tmp_path, capsys):
    _atlas(tmp_path, capsys, "manifest.webp")
    before = (tmp_path / "out" / "manifest.json").read_bytes()
    source = _source(tmp_path, synth.sheet([synth.walk_cycle()]))
    for force in ([], ["--force"]):
        code, payload = _run(capsys, "process", source, "--out-dir", tmp_path / "out", *force)
        assert code == 1 and payload["warnings"][0]["code"] == "output_exists"
    assert (tmp_path / "out" / "manifest.json").read_bytes() == before


def test_pack_force_never_replaces_process_metadata(tmp_path, capsys):
    source = _source(tmp_path, synth.sheet([synth.walk_cycle()]))
    out = tmp_path / "out"
    assert _run(capsys, "process", source, "--out-dir", out, "--frames-png")[0] != 1
    before = {p.name: p.read_bytes() for p in out.glob("*.json")}
    for name in ("manifest.webp", "sheet.frames.png", "sheet.meta.png"):
        try:
            code, _ = _run(capsys, "pack", out, "--out", out / name, "--force")
        except SystemExit as stop:  # a name that process uses is a usage error
            code = stop.code
        assert code in (1, 2), name
    assert {p.name: p.read_bytes() for p in out.glob("*.json")} == before


def test_force_keeps_the_old_output_when_the_new_one_cannot_be_written(tmp_path, capsys):
    source = _source(tmp_path, synth.sheet([synth.walk_cycle()]))
    out = tmp_path / "out"
    _run(capsys, "process", source, "--out-dir", out)
    (out / "sheet_frames").write_text("x")
    code, payload = _run(capsys, "process", source, "--out-dir", out, "--frames-png", "--force")
    assert code == 1 and payload["warnings"][0]["code"] == "output_not_folder"
    assert (out / "sheet.webp").is_file() and (out / "sheet.meta.json").is_file()


def test_force_does_not_reach_through_a_linked_frames_folder(tmp_path, capsys):
    source = _source(tmp_path, synth.sheet([synth.walk_cycle()]))
    out, elsewhere = tmp_path / "out", tmp_path / "elsewhere"
    _run(capsys, "process", source, "--out-dir", out, "--frames-png")
    (out / "sheet_frames").rename(elsewhere)
    (out / "sheet_frames").symlink_to(elsewhere, target_is_directory=True)
    kept = sorted(p.name for p in elsewhere.iterdir())
    for extra in ([], ["--frames-png"]):
        _run(capsys, "process", source, "--out-dir", out, "--force", *extra)
        assert sorted(p.name for p in elsewhere.iterdir()) == kept


def test_a_pocket_too_small_to_clear_is_still_said(tmp_path, capsys):
    image = Image.new("RGB", (256, 256), synth.GREEN)
    draw = ImageDraw.Draw(image)
    draw.rectangle([60, 40, 190, 220], fill=(120, 80, 40))
    draw.rectangle([100, 90, 102, 94], fill=synth.GREEN)  # 15 px, under the 16 px floor
    source = _source(tmp_path, image)
    _, payload = _run(capsys, "inspect", source, "--grid", "1x1")
    assert payload["items"][0]["holes_kept"]["pixels"] == 15
    assert "holes_kept" in {w["code"] for w in payload["warnings"]}


def test_a_frame_that_came_out_empty_is_said_again_by_pack(tmp_path, capsys):
    cells = synth.walk_cycle()[:3] + [Image.new("RGBA", (256, 256), (0, 0, 0, 0))]
    cells[3].putpixel((128, 128), (200, 90, 40, 9))
    source = _source(tmp_path, synth.sheet([cells], None))
    out = tmp_path / "out"
    _run(capsys, "process", source, "--out-dir", out, "--grid", "4x1", "--frames-png")
    code, payload = _run(capsys, "pack", out, "--out", tmp_path / "atlas" / "a.webp")
    assert code == 3 and "frames_missing" in {w["code"] for w in payload["warnings"]}


def test_check_catches_wrong_baseline_and_region(tmp_path, capsys):
    loose = tmp_path / "loose"
    loose.mkdir()
    Image.new("RGBA", (40, 20), (200, 80, 40, 255)).save(loose / "a_anim_2f.png")
    path = tmp_path / "a.json"
    assert _run(capsys, "pack", loose, "--out", tmp_path / "a.webp")[0] == 0
    good = json.loads(path.read_text())
    for spoil in (lambda d: d["animations"]["a"].update(baseline=99999),
                  lambda d: d["sprites"]["a/0"].update(regions=[{"kind": "hole_removed", "box": [1, 1, -3, -3]}]),
                  lambda d: d["sprites"]["a/0"].update(ax=10 ** 400)):
        data = json.loads(json.dumps(good))
        spoil(data)
        path.write_text(json.dumps(data))
        code, payload = _run(capsys, "pack", "--check", path)
        assert code == 4 and "internal" not in {w["code"] for w in payload["warnings"]}
