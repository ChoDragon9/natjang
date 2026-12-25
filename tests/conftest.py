import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import synth  # noqa: E402
from natjang.cli import main  # noqa: E402


class Result:
    def __init__(self, code, payload, out):
        self.code, self.payload, self.out = code, payload, out

    @property
    def codes(self):
        return {w["code"] for w in self.payload["warnings"]}

    @property
    def item(self):
        return self.payload["items"][0]


@pytest.fixture
def run(tmp_path, capsys):
    """Save the sheet, run natjang with --json, return the parsed result."""
    counter = iter(range(1000))

    def call(image, *args, command="process", name="sheet.png"):
        folder = tmp_path / f"in{next(counter)}"
        folder.mkdir()
        source = folder / name
        if isinstance(image, bytes):
            source.write_bytes(image)
        else:
            synth.save(image, source)
        out = tmp_path / f"out{next(counter)}"
        extra = ["--out-dir", str(out)] if command == "process" else []
        capsys.readouterr()
        code = main([command, str(source), *extra, *args, "--json"])
        return Result(code, json.loads(capsys.readouterr().out), out)

    return call


@pytest.fixture(scope="session")
def good():
    return [synth.walk_cycle() for _ in range(4)]
