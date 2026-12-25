"""Criteria 30-35 and 39-41: sizes, options, manifest, exit codes."""

import json
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

import synth
from natjang import manifest, pack
from natjang.cli import main
from natjang.report import finding
from natjang import limits


def test_size_limits():
    assert pack.size_findings(16384, 256)[0]["level"] == "fail"
    assert pack.size_findings(11 * 384, 384)[0]["code"] == "texture_large"
    assert pack.size_findings(4096, 4096) == []


def test_ram_counts_sheets_not_frames(run, good):
    item = run(synth.sheet(good)).item
    width, height = item["output_size"]
    assert item["decoded_ram_bytes"] == width * height * 4
    assert item["bytes_after"] > 0 and item["bytes_before"] > 0


def test_upscale_warns(run, good):
    result = run(synth.sheet(good), "--preset", "boss")
    assert "upscaled" in result.codes and result.item["out_cell"] == [384, 384]


@pytest.mark.parametrize("args", [["--q", "200"], ["--q", "80"], ["--preset", "huge"], ["--padding", "0"],
                                  ["--grid", "0x4"], ["--jsno"]])
def test_usage_errors_exit_2_with_json_on_stdout(tmp_path, capsys, args):
    with pytest.raises(SystemExit) as stop:
        main(["process", "x.png", "--out-dir", str(tmp_path), *args, "--json"])
    assert stop.value.code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "error"


def test_cell_outside_preset(run, good):
    assert "bad_cell" in run(synth.sheet(good), "--cell", "300").codes


def test_stdout_is_only_json_in_a_real_process(tmp_path):
    done = subprocess.run([sys.executable, "-m", "natjang", "inspect", str(tmp_path / "no.png"), "--json"],
                          capture_output=True, text=True)
    assert done.returncode == 1 and json.loads(done.stdout)["warnings"][0]["code"] == "input_missing"


def test_output_cells_keep_a_gap(run, good):
    result = run(synth.sheet(good), "--lossless", "--padding", "4")
    out = np.array(Image.open(result.out / "sheet.webp").convert("RGBA"))
    w, h = result.item["out_cell"]
    for r in range(4):
        for c in range(4):
            alpha = out[r * h:(r + 1) * h, c * w:(c + 1) * w, 3]
            assert not (alpha[:2].any() or alpha[-2:].any() or alpha[:, :2].any() or alpha[:, -2:].any())


def test_manifest_fields_and_directions(run):
    result = run(synth.sheet([synth.walk_cycle() for _ in range(8)]))
    data = json.loads((result.out / "manifest.json").read_text())
    sheet = data["sheets"][0]
    assert sheet["directions"] == ["S", "SW", "W", "NW", "N", "NE", "E", "SE"]
    frame = sheet["frames"][0]
    assert set(manifest.FRAME_KEYS) <= set(frame) and frame["ax"] > 1 and sheet["alpha"] == "straight"
    assert manifest.validate(data, result.out) == []


def test_manifest_validation_catches_bad_values(run, good, capsys):
    result = run(synth.sheet(good))
    data = json.loads((result.out / "manifest.json").read_text())

    def broken(change):
        copy = json.loads(json.dumps(data))
        change(copy["sheets"][0])
        return manifest.validate(copy, result.out)

    assert broken(lambda s: s.pop("fps"))
    assert broken(lambda s: [f.update(ax=0.5, by=0.9) for f in s["frames"]])
    assert broken(lambda s: s["frames"][0].update(x=5000))
    assert broken(lambda s: s.update(size=[1, 1]))
    meta = result.out / "sheet.meta.json"
    entry = json.loads(meta.read_text())
    del entry["fps"]
    meta.write_text(json.dumps(entry))
    capsys.readouterr()
    assert main(["manifest", str(result.out), "--json"]) == 4


def test_two_runs_share_one_manifest(tmp_path, good):
    out = tmp_path / "out"
    for name in ("a.png", "b.png"):
        source = tmp_path / name
        synth.save(synth.sheet(good[:1]), source)
        assert main(["process", str(source), "--out-dir", str(out)]) == 0
    data = json.loads((out / "manifest.json").read_text())
    assert [s["file"] for s in data["sheets"]] == ["a.webp", "b.webp"]


def test_provisional_limits_cannot_decide():
    with pytest.raises(AssertionError):
        finding("x", "y", limit=limits.PLAN_DIFF_0_1)
    with pytest.raises(AssertionError):
        finding("x", "y", level="fail", limit=limits.DUP_IOU)


def test_guide(capsys):
    assert main(["guide"]) == 0 and "natjang" in capsys.readouterr().out


def test_padding_that_would_erase_the_art_is_refused(run, good):
    result = run(synth.sheet([synth.walk_cycle()]), "--grid", "1x1", "--padding", "32", "--cell", "128",
                 "--preset", "icon")
    assert result.code == 1 and "bad_padding" in result.codes


def test_ambiguous_options_are_refused(run, good):
    assert "bad_directions" in run(synth.sheet(good[:2]), "--directions", "S,S").codes
    assert "bad_match_height" in run(synth.sheet(good), "--match-height", "9").codes


def test_failed_rerun_does_not_leave_the_old_sheet(tmp_path, good):
    out, source = tmp_path / "out", tmp_path / "s.png"
    synth.save(synth.sheet(good), source)
    assert main(["process", str(source), "--out-dir", str(out)]) == 0
    synth.save(synth.sheet(good, (255, 255, 255)), source)
    assert main(["process", str(source), "--out-dir", str(out)]) == 1
    assert (out / "s.webp").exists()  # without --force nothing is removed, but it is reported
    assert main(["process", str(source), "--out-dir", str(out), "--force"]) == 1
    assert list(out.iterdir()) == []


def test_hard_link_cannot_reach_the_input(tmp_path, good):
    source = tmp_path / "in" / "sheet.png"
    source.parent.mkdir()
    synth.save(synth.sheet(good[:1]), source)
    before = source.read_bytes()
    out = tmp_path / "out"
    out.mkdir()
    (out / "sheet.webp").hardlink_to(source)
    main(["process", str(source), "--out-dir", str(out), "--force"])
    assert source.read_bytes() == before
