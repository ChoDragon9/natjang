"""Options that used to do nothing, or the wrong thing, without saying so."""

import synth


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
