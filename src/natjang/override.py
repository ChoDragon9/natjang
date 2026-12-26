"""--mask-override: hand-written corrections in source pixels. Read only, checked strictly."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .report import NatjangError

KEYS = {"protect_boxes": 4, "remove_boxes": 4, "extra_seeds": 2, "unmix_boxes": 4}  # name -> numbers per entry


@dataclass
class Override:
    protect_boxes: list = field(default_factory=list)  # every pixel stays as it is, backdrop inside the box included
    remove_boxes: list = field(default_factory=list)   # alpha 0
    extra_seeds: list = field(default_factory=list)    # remove the region of similar colour around the point (see chroma._seeded)
    unmix_boxes: list = field(default_factory=list)    # key mixed into art here becomes transparency


def _bad(message: str) -> NatjangError:
    return NatjangError("bad_mask_override", f"--mask-override: {message}",
                        '{"protect_boxes":[[x,y,폭,높이]], "remove_boxes":[...], "extra_seeds":[[x,y]], "unmix_boxes":[...]} 형식과 원본 화소 좌표를 확인하세요.')


def _entry(data, where: str) -> Override:
    if not isinstance(data, dict):
        raise _bad(f"{where}: 객체({{}})여야 합니다.")
    unknown = sorted(set(data) - set(KEYS))
    if unknown:
        raise _bad(f"{where}: 모르는 이름입니다: {', '.join(unknown)}")
    if not any(data.values()):
        raise _bad(f"{where}: 내용이 비어 있습니다.")
    for name, values in data.items():
        length = KEYS[name]
        if not isinstance(values, list):
            raise _bad(f"{where}.{name}: 목록이어야 합니다.")
        for value in values:
            if not isinstance(value, list) or len(value) != length or any(type(v) is not int for v in value):
                raise _bad(f"{where}.{name}: 정수 {length}개짜리 목록이어야 합니다: {json.dumps(value, ensure_ascii=False)}")
            if min(value[:2]) < 0 or (length == 4 and min(value[2:]) < 1):
                raise _bad(f"{where}.{name}: 좌표는 0 이상, 폭과 높이는 1 이상이어야 합니다: {value}")
    return Override(**data)


def _no_repeats(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):  # json would silently keep the last one
        raise _bad("같은 이름이 두 번 나옵니다.")
    return result


def load(path: Path, names: list[str]) -> dict[str, Override]:
    """Input file name -> its override."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_no_repeats)
    except (OSError, ValueError, RecursionError) as error:
        raise _bad(f"{path}를 JSON으로 읽지 못했습니다 ({error}).") from error
    if not isinstance(data, dict):
        raise _bad("맨 바깥은 객체({})여야 합니다.")
    if "files" not in data:
        if len(names) > 1:
            raise _bad(f'입력이 {len(names)}개이면 {{"files":{{"이름.png":{{...}}}}}} 형식이어야 합니다.')
        return {names[0]: _entry(data, "전체")}
    if set(data) != {"files"} or not isinstance(data["files"], dict) or not data["files"]:
        raise _bad("files 형식에는 비어 있지 않은 files 객체 하나만 있어야 합니다.")
    missing = sorted(set(data["files"]) - set(names))
    if missing:
        raise _bad(f"입력에 없는 파일입니다: {', '.join(missing)}")
    return {name: _entry(value, name) for name, value in data["files"].items()}


def box_mask(boxes: list, shape: tuple[int, int]) -> np.ndarray:
    mask = np.zeros(shape, bool)
    for x, y, w, h in boxes:
        if x + w > shape[1] or y + h > shape[0]:
            raise _bad(f"상자 {[x, y, w, h]}가 이미지 {shape[1]}x{shape[0]} 밖으로 나갑니다.")
        mask[y:y + h, x:x + w] = True
    return mask


def masks(override: Override, rgba: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(protected pixels, pixels to clear), after checking every coordinate against the image."""
    shape = rgba.shape[:2]
    protect, remove = box_mask(override.protect_boxes, shape), box_mask(override.remove_boxes, shape)
    if (protect & remove).any():
        raise _bad("protect_boxes와 remove_boxes가 겹칩니다.")
    for x, y in override.extra_seeds:
        if x >= shape[1] or y >= shape[0]:
            raise _bad(f"extra_seeds {[x, y]}가 이미지 {shape[1]}x{shape[0]} 밖입니다.")
        if protect[y, x]:
            raise _bad(f"extra_seeds {[x, y]}가 protect_boxes 안에 있습니다.")
        if rgba[y, x, 3] == 0:
            raise _bad(f"extra_seeds {[x, y]}는 이미 투명한 화소입니다.")
    return protect, remove
