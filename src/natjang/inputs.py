"""Safe loading of PNG / JPEG / WebP files, directories and zip archives.

Zip members are read into memory, never extracted to disk (S48).
"""

from __future__ import annotations

import io
import warnings
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import numpy as np
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

from .limits import MAX_PIXELS, ZIP_MAX_BYTES, ZIP_MAX_FILES
from .report import NatjangError

FORMATS = ("PNG", "JPEG", "WEBP")
SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass
class Source:
    """One input image, not yet decoded."""

    name: str
    data: bytes
    origin: Path
    folder: str = ""  # the folder inside a zip


@dataclass
class Loaded:
    name: str
    rgba: np.ndarray
    bytes_before: int
    info: dict = field(default_factory=dict)


def collect(path: str | Path, *, max_files: int | None = None, max_bytes: int | None = None) -> list[Source]:
    path = Path(path)
    max_files = int(ZIP_MAX_FILES.value) if max_files is None else max_files
    max_bytes = int(ZIP_MAX_BYTES.value) if max_bytes is None else max_bytes
    if not path.exists():
        raise NatjangError("input_missing", f"입력이 없습니다: {path}", "경로를 확인하세요.")
    if path.is_dir():
        files = sorted(p for p in path.iterdir()
                       if p.is_file() and p.suffix.lower() in SUFFIXES and not p.name.startswith("."))
        _check_count([p.stat().st_size for p in files], max_files, max_bytes)
        sources = [Source(p.name, p.read_bytes(), p.resolve()) for p in files]
    elif path.suffix.lower() == ".zip":
        sources = _from_zip(path, max_files, max_bytes)
    else:
        _check_count([path.stat().st_size], max_files, max_bytes)
        sources = [Source(path.name, path.read_bytes(), path.resolve())]
    if not sources:
        raise NatjangError("input_empty", f"이미지가 없습니다: {path}", "PNG, JPEG, WebP 파일을 넣으세요.")
    stems: dict[str, str] = {}
    for source in sources:
        stem = Path(source.name).stem.casefold()
        if stem in stems:
            raise NatjangError("duplicate_name",
                               f"출력 이름이 겹칩니다: {stems[stem]} / {source.name}", "파일 이름을 바꾸세요.")
        stems[stem] = source.name
    return sources


def _check_count(sizes: list[int], max_files: int, max_bytes: int) -> None:
    if len(sizes) > max_files:
        raise NatjangError("too_many_files", f"파일이 {len(sizes)}개로 상한 {max_files}개를 넘습니다.",
                           "--max-files 로 올리거나 나눠서 처리하세요.")
    if sum(sizes) > max_bytes:
        raise NatjangError("input_too_large", f"총 용량이 상한 {max_bytes // (1024 * 1024)}MB를 넘습니다.",
                           "--max-mb 로 올리거나 나눠서 처리하세요.")


def _from_zip(path: Path, max_files: int, max_bytes: int) -> list[Source]:
    try:
        with zipfile.ZipFile(path) as archive:
            members = []
            for info in archive.infolist():
                name = PurePosixPath(info.filename.replace("\\", "/"))
                if info.is_dir() or "__MACOSX" in name.parts or name.name.startswith("."):
                    continue
                if name.is_absolute() or ".." in name.parts:
                    raise NatjangError("unsafe_zip_name", f"zip 안에 위험한 경로가 있습니다: {info.filename}",
                                       "압축 파일을 다시 만드세요.")
                if name.suffix.lower() not in SUFFIXES:
                    continue
                if info.flag_bits & 0x1:
                    raise NatjangError("encrypted_zip", "암호가 걸린 zip은 읽지 않습니다.", "암호 없이 압축하세요.")
                members.append((name, info))
            _check_count([i.file_size for _, i in members], max_files, max_bytes)
            sources, total = [], 0
            for name, info in sorted(members, key=lambda m: m[0].as_posix()):
                with archive.open(info) as handle:
                    data = handle.read(max_bytes - total + 1)  # do not trust the declared size
                total += len(data)
                if total > max_bytes:
                    _check_count([total], max_files, max_bytes)
                sources.append(Source(name.name, data, path.resolve(), "/".join(name.parts[:-1])))
            return sources
    except (zipfile.BadZipFile, NotImplementedError, EOFError) as error:
        raise NatjangError("bad_zip", f"zip을 읽지 못했습니다: {error}", "압축 파일을 다시 만드세요.") from error


def decode(source: Source) -> Loaded:
    """Decode to 8-bit sRGB RGBA and say what was converted."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(source.data), formats=FORMATS)
            image.load()
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as error:
        raise NatjangError("image_too_large",
                           f"{source.name}: 화소 수가 상한 {int(MAX_PIXELS.value):,}를 넘습니다.",
                           "더 작은 이미지를 쓰세요.") from error
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as error:
        raise NatjangError("unreadable_image", f"{source.name}: PNG/JPEG/WebP로 읽을 수 없습니다 ({error}).",
                           "파일이 온전한지 확인하세요.") from error

    converted: list[str] = []
    info = {"format": image.format, "mode": image.mode, "converted": converted}
    if getattr(image, "n_frames", 1) > 1:
        converted.append("animation: first frame only")
    if image.getexif().get(0x0112, 1) != 1:
        image = ImageOps.exif_transpose(image)
        converted.append("exif rotation applied")
    if image.mode.startswith("I"):  # 16-bit greyscale
        array = np.asarray(image).astype(np.float64)
        image = Image.fromarray((array / 257.0).round().clip(0, 255).astype(np.uint8), "L")
        converted.append("16-bit to 8-bit")
    elif image.format == "PNG" and len(source.data) > 24 and source.data[24] == 16:
        converted.append("16-bit to 8-bit")
    profile = image.info.get("icc_profile")
    has_alpha = "A" in image.getbands() or "transparency" in image.info
    alpha = image.convert("RGBA").getchannel("A") if has_alpha else None
    if image.mode == "P":
        converted.append("palette to RGBA")
    if profile:
        try:
            base = image if image.mode in ("RGB", "L", "CMYK") else image.convert("RGB")
            image = ImageCms.profileToProfile(base, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                              ImageCms.createProfile("sRGB"), outputMode="RGB")
            converted.append("colour profile to sRGB")
        except (ImageCms.PyCMSError, OSError, ValueError):
            converted.append("colour profile ignored (unreadable)")
    if image.mode == "CMYK":
        converted.append("CMYK to RGB")
    rgba = image.convert("RGBA")
    if alpha is not None:
        rgba.putalpha(alpha)
    return Loaded(source.name, np.array(rgba), len(source.data), info)
