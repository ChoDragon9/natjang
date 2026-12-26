"""Options that used to do nothing, or the wrong thing, without saying so."""

import json

import pytest

import synth
from natjang.atlas_preview import _label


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


def test_parts_still_refuse_anchor_x(run):
    with pytest.raises(SystemExit) as stopped:
        run(sheet(), "--parts", "--anchor-x", "head")
    assert stopped.value.code == 2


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
