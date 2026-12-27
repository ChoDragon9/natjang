"""natjang optimize: shrink to the size the screen shows (never up), write WebP q85, and keep an atlas
manifest consistent with the pages. Synthetic pictures only."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

import synth
from natjang.cli import main


@pytest.fixture
def cli(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def call(*args):
        capsys.readouterr()
        try:
            code = main([*args, "--json"])
        except SystemExit as stop:
            code = stop.code
        out = capsys.readouterr().out
        return code, json.loads(out) if out.strip() else None

    return call


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def framed_sheet(path, cells=None, name="walk.png"):
    """A 4x1 sheet drawn with the character and saved."""
    synth.save(synth.sheet([cells or synth.walk_cycle()]), path)
    return name


def make_atlas(cli, name="atlas", suffix=".webp", cell=160):
    """process --frames-png -> pack; returns (manifest path, page path)."""
    synth.save(synth.sheet([synth.walk_cycle()]), "walk.png")
    code, payload = cli("process", "walk.png", "--out-dir", "out", "--grid", "4x1", "--preset", "icon",
                        "--cell", str(cell), "--frames-png", "--force")
    assert code == 0, payload
    page = f"{name}{suffix}"
    code, payload = cli("pack", "out", "--out", page, "--gutter", "2", "--force")
    assert code == 0, payload
    return f"{name}.json", page


def test_display_px_shrinks_the_atlas_and_rewrites_its_manifest(cli):
    from_suffix = "webp"
    manifest_path, page = make_atlas(cli)
    before_manifest, before_page = digest(manifest_path), digest(page)
    old = json.loads(open(manifest_path, encoding="utf-8").read())

    # cell is 160 px; shown at 40 CSS px on a 2x screen -> 80 device px -> x0.5
    code, payload = cli("optimize", manifest_path, "--out", "opt", "--max-display-px", "40", "--dpr", "2")
    assert code == 0 and payload["command"] == "optimize"
    item = payload["items"][0]
    assert item["scale"] == 0.5 and item["new_size"] == [old["atlases"][0]["size"][0] // 2, old["atlases"][0]["size"][1] // 2]
    assert item["format"] == from_suffix and item["bytes_after"] < item["bytes_before"]
    assert payload["metrics"]["saved_bytes"] == item["bytes_before"] - item["bytes_after"]
    assert payload["metrics"]["saved_pct"] == round(item["saved_bytes"] / item["bytes_before"] * 100, 1)

    new_manifest = json.loads(open("opt/" + manifest_path, encoding="utf-8").read())
    new_page = "opt/" + page
    assert new_manifest["atlases"][0]["size"] == item["new_size"]
    assert new_manifest["atlases"][0]["sha256"] == digest(new_page)  # sha256 follows the written page
    assert new_manifest["gutter"] == 1  # 2 px scaled, floored
    for name, sprite in new_manifest["sprites"].items():
        was = old["sprites"][name]
        assert abs(sprite["x"] - round(was["x"] * 0.5)) <= 1 and abs(sprite["w"] - was["w"] * 0.5) <= 1
        assert sprite["ow"] == round(was["ow"] * 0.5) and sprite["oh"] == round(was["oh"] * 0.5)
        # the anchor keeps its place in the cell
        assert abs((sprite["ox"] + sprite["ax"]) / sprite["ow"] - (was["ox"] + was["ax"]) / was["ow"]) < 0.02
        assert abs((sprite["oy"] + sprite["by"]) / sprite["oh"] - (was["oy"] + was["by"]) / was["oh"]) < 0.02
    for name, animation in new_manifest["animations"].items():
        first = new_manifest["sprites"][animation["frames"][0]]
        assert animation["baseline"] == pytest.approx(first["oy"] + first["by"], abs=0.01)
    code, checked = cli("pack", "--check", "opt/" + manifest_path)
    assert code == 0 and checked["status"] == "pass"
    # the input stayed untouched
    assert digest(manifest_path) == before_manifest and digest(page) == before_page


def test_png_pages_become_webp_only_when_asked(cli):
    manifest_path, page = make_atlas(cli, name="pngatlas", suffix=".png")
    code, payload = cli("optimize", manifest_path, "--out", "same", "--display-scale", "0.5")
    assert code == 0 and payload["items"][0]["format"] == "png" and not payload["items"][0]["converted"]
    assert (Image.open("same/pngatlas.png")).size == tuple(payload["items"][0]["new_size"])

    code, payload = cli("optimize", manifest_path, "--out", "conv", "--display-scale", "0.5", "--convert-png")
    item = payload["items"][0]
    assert code == 0 and item["format"] == "webp" and item["converted"] and item["output"].endswith(".webp")
    assert not list(Path("conv").glob("*.png"))
    manifest = json.loads(open("conv/" + manifest_path, encoding="utf-8").read())
    assert manifest["atlases"][0]["file"] == "pngatlas.webp"
    assert manifest["atlases"][0]["sha256"] == digest("conv/pngatlas.webp")
    code, checked = cli("pack", "--check", "conv/" + manifest_path)
    assert code == 0


def test_folder_mode_converts_png_saves_bytes_and_leaves_the_input_alone(cli, tmp_path):
    (tmp_path / "pics").mkdir()
    synth.save(synth.sheet([synth.walk_cycle()]), tmp_path / "pics/hero.png", optimize=False)
    synth.save(synth.character(1).convert("RGB").resize((512, 512)), tmp_path / "pics/plain.png")
    (tmp_path / "pics/notes.txt").write_text("not a picture")
    before = {p.name: digest(p) for p in (tmp_path / "pics").iterdir()}

    code, payload = cli("optimize", "pics", "--out", "small", "--display-scale", "0.5", "--convert-png")
    assert code == 0 and payload["metrics"]["files"] == 2 and payload["metrics"]["converted"] == 2
    names = sorted(p.name for p in (tmp_path / "small").iterdir())
    assert names == ["hero.webp", "plain.webp"]
    assert payload["metrics"]["bytes_after"] < payload["metrics"]["bytes_before"]
    for item in payload["items"]:
        assert item["scale"] == 0.5 and item["format"] == "webp" and item["bytes_after"] < item["bytes_before"]
        assert Image.open(item["output"]).size == tuple(item["new_size"])
        assert item["new_size"] == [item["size"][0] // 2, item["size"][1] // 2]
    assert {p.name: digest(p) for p in (tmp_path / "pics").iterdir()} == before  # input untouched


def test_quality_defaults_to_85_and_an_explicit_quality_is_honoured(cli, tmp_path):
    (tmp_path / "pics").mkdir()
    synth.save(synth.sheet([[synth.character(0)]]), tmp_path / "pics/hero.png")
    cli("optimize", "pics", "--out", "a", "--convert-png")
    cli("optimize", "pics", "--out", "b", "--convert-png", "--quality", "85")
    cli("optimize", "pics", "--out", "c", "--convert-png", "--quality", "75")
    cli("optimize", "pics", "--out", "d", "--convert-png", "--quality", "95")
    a, b, c, d = (tmp_path / name / "hero.webp" for name in ("a", "b", "c", "d"))
    assert a.read_bytes() == b.read_bytes()  # default is 85
    assert c.read_bytes() != a.read_bytes() and len(c.read_bytes()) < len(a.read_bytes())  # 75 still works
    assert len(d.read_bytes()) > len(a.read_bytes())  # 95 keeps more


def test_it_never_upscales(cli, tmp_path):
    (tmp_path / "pics").mkdir()
    synth.save(synth.sheet([[synth.character(0)]]), tmp_path / "pics/hero.png")  # 256 px
    code, payload = cli("optimize", "pics", "--out", "up", "--max-display-px", "1000", "--dpr", "2")
    item = payload["items"][0]
    assert code == 0 and item["scale"] == 1.0 and item["new_size"] == item["size"] and item["format"] == "png"
    code, payload = cli("optimize", "pics", "--out", "bad", "--display-scale", "1.5")
    assert code == 2  # an explicit enlargement is refused, not silently capped


def test_sizes_gives_a_display_size_for_each_sprite(cli):
    manifest_path, page = make_atlas(cli)
    old = json.loads(open(manifest_path, encoding="utf-8").read())
    names = list(old["sprites"])
    wanted = {"default": 20, names[0]: 80}  # one sprite shown bigger: it sets the page scale
    open("sizes.json", "w", encoding="utf-8").write(json.dumps(wanted))
    code, payload = cli("optimize", manifest_path, "--out", "opt", "--sizes", "sizes.json", "--dpr", "2")
    assert code == 0 and payload["items"][0]["scale"] == pytest.approx(80 * 2 / old["sprites"][names[0]]["ow"])
    open("missing.json", "w", encoding="utf-8").write(json.dumps({names[0]: 40}))
    code, payload = cli("optimize", manifest_path, "--out", "opt2", "--sizes", "missing.json")
    assert code == 1 and payload["warnings"][0]["code"] == "bad_sizes"


def test_nearest_keeps_hard_pixels_and_target_warns(cli, tmp_path):
    (tmp_path / "pics").mkdir()
    hard = np.zeros((64, 64, 3), np.uint8)
    hard[::2] = 255  # a one-pixel checker: nearest keeps it two-toned, lanczos blends grey between
    Image.fromarray(hard, "RGB").save(tmp_path / "pics/hard.png")
    code, payload = cli("optimize", "pics", "--out", "near", "--display-scale", "0.5", "--convert-png",
                        "--resample", "nearest", "--target-mb", "0.000001")
    assert code == 3 and payload["status"] == "warn"
    assert payload["warnings"][0]["code"] == "target_exceeded" and payload["metrics"]["within_target"] is False
    assert payload["items"][0]["resample"] == "nearest"
    near = np.asarray(Image.open("near/hard.webp").convert("RGB"))
    assert set(np.unique(near)) <= set(range(9)) | set(range(247, 256))  # lossy noise only, still two-toned
    cli("optimize", "pics", "--out", "soft", "--display-scale", "0.5", "--convert-png", "--resample", "lanczos")
    soft = np.asarray(Image.open("soft/hard.webp").convert("RGB"))
    assert ((soft > 40) & (soft < 215)).any()  # lanczos blended the rows


def test_reencoding_that_gains_nothing_keeps_the_original_bytes(cli, tmp_path):
    (tmp_path / "pics").mkdir()
    synth.save(synth.sheet([[synth.character(0)]]), tmp_path / "pics/tiny.webp", quality=20)
    before = digest(tmp_path / "pics/tiny.webp")
    code, payload = cli("optimize", "pics", "--out", "keep")
    item = payload["items"][0]
    assert code == 0 and item["kept_original"] and digest(tmp_path / "keep/tiny.webp") == before
    assert payload["metrics"]["kept_original"] == 1


def test_a_broken_manifest_fails_before_writing_anything(cli):
    manifest_path, _ = make_atlas(cli)
    data = json.loads(open(manifest_path, encoding="utf-8").read())
    del data["sprites"][next(iter(data["sprites"]))]["ax"]
    open("bad.json", "w", encoding="utf-8").write(json.dumps(data))
    code, payload = cli("optimize", "bad.json", "--out", "never", "--display-scale", "0.5")
    assert code == 4 and payload["warnings"][0]["code"] == "manifest_field" and not Path("never").exists()
