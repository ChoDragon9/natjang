"""web/natjang-player.js against a manifest natjang itself wrote (docs/player.md, P1-P7)."""

import shutil
import subprocess
from pathlib import Path

import pytest

import synth

HERE = Path(__file__).parent


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_player_reads_and_places_what_natjang_writes(run):
    cells = synth.walk_cycle()
    cells[1] = synth.character(0, dy=-12)  # this one stands 12px above the others
    manifests = [run(synth.sheet([cells]), "--grid", "4x1", *args).out / "manifest.json"
                 for args in (("--motion", "walk"), ("--motion", "attack"), ("--motion", "other", "--baseline-align", "center"))]
    done = subprocess.run(["node", str(HERE / "player_check.mjs"), *map(str, manifests)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
