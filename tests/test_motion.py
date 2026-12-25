"""Criteria 24-29: walk checks and previews."""

from PIL import Image

import synth


def test_good_walk_passes(run, good):
    result = run(synth.sheet(good))
    assert result.code == 0 and result.payload["status"] == "pass"
    row = result.item["rows"]["row0"]
    assert row["stride_check"] == "undetermined" and row["diff_0_1"] > 0 and row["diff_0_2"] > 0


def test_same_pose_is_caught_wherever_it_sits(run):
    for shift in (4, 16, 30):
        cells = synth.walk_cycle()
        cells[1] = synth.character(1, dx=shift)  # "passing" frame is frame 0 again
        result = run(synth.sheet([cells]))
        assert result.code == 3 and "near_duplicate" in result.codes, shift


def test_weak_back_view_row(run):
    back = synth.walk_cycle(near=synth.NEAR, far=synth.NEAR)
    assert run(synth.sheet([back])).code == 0  # same-colour legs alone do not warn
    weak = [back[0], back[0], back[2], back[2]]
    result = run(synth.sheet([weak]))
    assert result.code == 3 and "near_duplicate" in result.codes


def test_stride_copy(run):
    cells = synth.walk_cycle()
    cells[2] = cells[0]
    result = run(synth.sheet([cells]))
    assert "stride_same" in result.codes and result.item["rows"]["row0"]["stride_check"] == "same"


def test_neutral_first_sheet_needs_its_cadence(run):
    neutral = [synth.character(0), synth.character(1), synth.character(0), synth.character(-1)]
    image = synth.sheet([neutral])
    assert "stride_same" in run(image).codes  # read as contact-first: a false alarm
    assert run(image, "--cadence", "neutral").code == 0


def test_idle_frames_may_repeat(run):
    still = [synth.character(0)] * 4
    assert run(synth.sheet([still]), "--motion", "idle").code == 0


def test_change_rates_never_decide(run):
    cells = synth.walk_cycle()
    result = run(synth.sheet([cells]))
    low = [w for w in result.payload["warnings"] if "diff" in w["code"]]
    assert not low


def test_gif_reports_merged_frames(run):
    result = run(synth.sheet([[synth.character(0)] * 4]), "--motion", "idle")
    assert result.item["gif_merged_rows"] == ["row0"]
    with Image.open(result.out / "sheet_row0.gif") as gif:
        assert getattr(gif, "n_frames", 1) < 4
    assert (result.out / "sheet_strip.png").is_file()


def test_inspect_writes_nothing_without_out_dir(run, good):
    result = run(synth.sheet(good), command="inspect")
    assert result.code == 0 and not result.out.exists() and "output" not in result.item
