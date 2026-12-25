"""Criteria 1-4 and 42: hostile or unusual input must be refused or converted and reported."""

import io
import json
import struct
import warnings
import zipfile

import numpy as np
from PIL import Image, ImageCms

import synth
from natjang.cli import main


def one_row():
    return synth.sheet([synth.walk_cycle()])


def zipped(tmp_path, entries, name="in.zip"):
    path = tmp_path / name
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # duplicate names are the point of one case
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for entry, data in entries:
                archive.writestr(entry, data)
    return path


def inspect(path, capsys, *args):
    capsys.readouterr()
    code = main(["inspect", str(path), *args, "--json"])
    payload = json.loads(capsys.readouterr().out)
    return code, {w["code"] for w in payload["warnings"]}, payload


def test_huge_image_in_small_file(run):
    buffer = io.BytesIO()
    Image.new("1", (10000, 9000)).save(buffer, "PNG")
    assert len(buffer.getvalue()) < 200_000
    result = run(buffer.getvalue())
    assert result.code == 1 and "image_too_large" in result.codes


def test_not_really_png(run):
    assert "unreadable_image" in run(b"hello, not an image").codes
    assert "unreadable_image" in run(synth.png_bytes(one_row())[:200]).codes
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, "GIF")
    assert "unreadable_image" in run(buffer.getvalue()).codes


def test_zip_cases(tmp_path, capsys):
    png = synth.png_bytes(one_row())
    cases = {
        "unsafe_zip_name": [("../evil.png", png)],
        "input_empty": [("readme.txt", "x")],
        "duplicate_name": [("a/walk.png", png), ("b/walk.png", png)],
    }
    for expected, entries in cases.items():
        code, codes, _ = inspect(zipped(tmp_path, entries, f"{expected}.zip"), capsys)
        assert code == 1 and expected in codes, expected
    code, codes, _ = inspect(zipped(tmp_path, [("big.png", b"\0" * (3 << 20))], "bomb.zip"), capsys, "--max-mb", "1")
    assert code == 1 and "input_too_large" in codes
    code, codes, _ = inspect(zipped(tmp_path, [("a.png", png), ("b.png", png)], "many.zip"), capsys,
                             "--max-files", "1")
    assert code == 1 and "too_many_files" in codes


def test_encrypted_zip(tmp_path, capsys):
    path = zipped(tmp_path, [("a.png", synth.png_bytes(one_row()))])
    data = bytearray(path.read_bytes())
    at = data.find(b"PK\x01\x02") + 8  # general purpose flags in the central directory
    data[at:at + 2] = struct.pack("<H", 1)
    path.write_bytes(data)
    code, codes, _ = inspect(path, capsys)
    assert code == 1 and "encrypted_zip" in codes


def test_macos_junk_is_skipped(tmp_path, capsys):
    path = zipped(tmp_path, [("walk.png", synth.png_bytes(one_row())), ("__MACOSX/._walk.png", b"junk"),
                             (".DS_Store", b"junk")])
    code, _, payload = inspect(path, capsys)
    assert code == 0 and [i["file"] for i in payload["items"]] == ["walk.png"]


def test_jpeg_green_sheet(run):
    buffer = io.BytesIO()
    one_row().convert("RGB").save(buffer, "JPEG", quality=75)
    result = run(buffer.getvalue(), name="sheet.jpg")
    assert result.item["chroma"] == "#00FF00" and result.item["source"]["format"] == "JPEG"
    assert result.code in (0, 3)


def test_conversions_are_reported(run):
    base = one_row().convert("RGB")
    assert "palette to RGBA" in run(synth.png_bytes(base.convert("P", palette=Image.ADAPTIVE))).item["source"]["converted"]

    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    buffer = io.BytesIO()
    base.save(buffer, "PNG", icc_profile=profile)
    assert "colour profile to sRGB" in run(buffer.getvalue()).item["source"]["converted"]

    exif = Image.Exif()
    exif[0x0112] = 3
    buffer = io.BytesIO()
    base.rotate(180).save(buffer, "PNG", exif=exif)
    result = run(buffer.getvalue())
    assert "exif rotation applied" in result.item["source"]["converted"] and result.code == 0

    deep = np.full((64, 64), 40000, np.uint16)
    buffer = io.BytesIO()
    Image.fromarray(deep).save(buffer, "PNG")
    assert "16-bit to 8-bit" in run(buffer.getvalue()).item["source"]["converted"]


def test_input_is_never_touched(tmp_path, capsys):
    source = tmp_path / "in" / "sheet.png"
    source.parent.mkdir()
    synth.save(one_row(), source)
    before = source.read_bytes()
    capsys.readouterr()
    assert main(["process", str(source), "--out-dir", str(source.parent), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["warnings"][0]["code"] == "out_dir_is_input"
    assert main(["process", str(source.parent), "--out-dir", str(source.parent), "--force"]) == 1
    out = tmp_path / "out"
    assert main(["process", str(source), "--out-dir", str(out)]) == 0
    capsys.readouterr()
    assert main(["process", str(source), "--out-dir", str(out), "--json"]) == 1  # no silent overwrite
    assert "output_exists" in capsys.readouterr().out
    assert main(["process", str(source), "--out-dir", str(out), "--force"]) == 0
    assert source.read_bytes() == before


def test_output_symlink_cannot_reach_the_input(tmp_path):
    source = tmp_path / "in" / "sheet.png"
    source.parent.mkdir()
    synth.save(one_row(), source)
    before = source.read_bytes()
    out = tmp_path / "out"
    out.mkdir()
    (out / "sheet.webp").symlink_to(source)
    assert main(["process", str(source), "--out-dir", str(out), "--force"]) == 1
    assert source.read_bytes() == before
