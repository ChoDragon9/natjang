"""What a PNG's Content Credentials (C2PA) say about the visible mark (S59).

Only two questions are asked: how many times "a visible watermark" was added, and whether the file is
still the one the newest record was made for (its data hash). The signature is NOT verified, so this
is a hint about an original, not proof of who made it. Anything unreadable means "no record".
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

VISIBLE_MARK = "Added visible watermark"  # the wording Gemini's records use, matched whole
_MAX_DEPTH = 16
_MAX_ITEMS = 20_000  # boxes and CBOR values of the whole record together


@dataclass
class Record:
    marks: int    # records of a visible mark being added, the file's own and those of its inputs
    intact: bool  # the newest record's data hash matches these bytes


def read(data: bytes) -> Record | None:
    """None when there is no readable record."""
    try:
        return _read(data)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
        return None


def _read(data: bytes) -> Record | None:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    at, span = 8, None
    while at + 12 <= len(data):
        length = int.from_bytes(data[at:at + 4], "big")
        if data[at + 4:at + 8] == b"caBX":
            if span is not None or at + 12 + length > len(data):
                return None
            span = (at, at + 12 + length)
        at += 12 + length
    if span is None:
        return None
    count = [0]
    stores = [body for kind, body in _boxes(data[span[0] + 8:span[1] - 4], count) if kind == b"jumb"]
    if len(stores) != 1:
        return None
    manifests = [body for kind, body in _boxes(stores[0], count) if kind == b"jumb"]
    if not manifests:
        return None
    marks, own, hashes = 0, 0, []
    for index, manifest in enumerate(manifests):
        active = index == len(manifests) - 1
        for label, content in _assertions(manifest, 0, count):
            if label.startswith("c2pa.actions"):
                added = sum(1 for action in content.get("actions", [])
                            if str(action.get("description", "")).strip().rstrip(".") == VISIBLE_MARK)
                marks += added
                own += added if active else 0
            elif label.startswith("c2pa.hash.data") and active:
                hashes.append(content)
    intact = len(hashes) == 1 and _matches(data, hashes[0], span)  # one hash: the file is read once
    # a mark only an input carried may not be in this picture at all
    return Record(marks if own else 0, intact)


def _boxes(data: bytes, count: list[int]) -> list[tuple[bytes, bytes]]:
    found, at = [], 0
    while at + 8 <= len(data):
        length, kind, head = int.from_bytes(data[at:at + 4], "big"), data[at + 4:at + 8], 8
        if length == 1:
            length, head = int.from_bytes(data[at + 8:at + 16], "big"), 16
        elif length == 0:
            length = len(data) - at
        count[0] += 1
        if length < head or at + length > len(data) or count[0] > _MAX_ITEMS:
            raise ValueError("bad box")
        found.append((kind, data[at + head:at + length]))
        at += length
    return found


def _label(description: bytes) -> str:
    """A description box: 16 bytes of type, one byte of toggles, then the label."""
    return description[17:].split(b"\0", 1)[0].decode("utf-8", "replace") if len(description) > 17 else ""


def _assertions(superbox: bytes, depth: int, count: list[int]):
    """(label, decoded CBOR) of every assertion below this box."""
    if depth > _MAX_DEPTH:
        raise ValueError("too deep")
    parts = _boxes(superbox, count)
    if not parts or parts[0][0] != b"jumd":
        return
    label = _label(parts[0][1])
    for kind, body in parts[1:]:
        if kind == b"jumb":
            yield from _assertions(body, depth + 1, count)
        elif kind == b"cbor" and label.startswith(("c2pa.actions", "c2pa.hash.data")):
            content = _cbor(body, 0, count, 0)[0]
            if isinstance(content, dict):
                yield label, content


def _cbor(data: bytes, at: int, count: list[int], depth: int):
    """Enough of RFC 8949 for these records: definite lengths only."""
    count[0] += 1
    if depth > _MAX_DEPTH or count[0] > _MAX_ITEMS:
        raise ValueError("too much")
    major, info = data[at] >> 5, data[at] & 31
    at += 1
    if info < 24:
        number = info
    elif info < 28:
        width = 1 << (info - 24)
        number = int.from_bytes(data[at:at + width], "big")
        at += width
    else:
        raise ValueError("indefinite length")
    if major == 0:
        return number, at
    if major == 1:
        return -1 - number, at
    if major in (2, 3):
        if at + number > len(data):
            raise ValueError("short")
        value = data[at:at + number]
        return (value if major == 2 else value.decode("utf-8", "replace")), at + number
    if major == 4:
        items = []
        for _ in range(number):
            item, at = _cbor(data, at, count, depth + 1)
            items.append(item)
        return items, at
    if major == 5:
        pairs = {}
        for _ in range(number):
            key, at = _cbor(data, at, count, depth + 1)
            pairs[key], at = _cbor(data, at, count, depth + 1)
        return pairs, at
    if major == 6:  # a tag: keep the value
        return _cbor(data, at, count, depth + 1)
    return {20: False, 21: True}.get(info), at


def _matches(data: bytes, content: dict, span: tuple[int, int]) -> bool:
    """The hash covers everything but the record's own chunk. An exclusion reaching outside that chunk
    could leave the picture out of the hash, so it does not count."""
    algorithm = content.get("alg", "sha256")
    exclusions = content.get("exclusions", [])
    if algorithm not in ("sha256", "sha384", "sha512") or len(exclusions) > 8:
        return False
    digest, last = hashlib.new(algorithm), 0
    for start, length in sorted((int(e["start"]), int(e["length"])) for e in exclusions):
        if start < span[0] or length < 0 or start + length > span[1] or start < last:
            return False
        digest.update(data[last:start])
        last = start + length
    digest.update(data[last:])
    return digest.digest() == content.get("hash")
