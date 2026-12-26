"""Verdicts, findings and errors."""

from __future__ import annotations

from .limits import Limit

# exit codes. 2 is left to usage errors (argparse, click and shells already use it).
EXIT_PASS = 0
EXIT_ERROR = 1   # natjang could not run on this input
EXIT_USAGE = 2
EXIT_WARN = 3    # ran, but something needs a look
EXIT_FAIL = 4    # ran, and the sheet breaks a firm or required criterion

_ORDER = {"note": 0, "pass": 0, "warn": 1, "fail": 2, "error": 3}
_EXIT = {"pass": EXIT_PASS, "warn": EXIT_WARN, "fail": EXIT_FAIL, "error": EXIT_ERROR}


class NatjangError(Exception):
    """An input or option natjang cannot work with."""

    def __init__(self, code: str, message: str, next_action: str = "", status: str = "error"):
        super().__init__(message)
        self.code = code
        self.message = message
        self.next_action = next_action
        self.status = status

    def finding(self, file: str | None = None) -> dict:
        return finding(self.code, self.message, level=self.status, file=file, next_action=self.next_action)


def finding(code: str, message: str, *, level: str = "warn", file: str | None = None,
            value=None, limit: Limit | None = None, next_action: str = "") -> dict:
    """One warning/failure. A provisional limit may never raise a finding."""
    if limit is not None:
        if limit.grade == "provisional" and level not in ("error", "note"):
            raise AssertionError(f"provisional limit cannot decide a verdict: {code}")
        if limit.grade in ("precedent", "measured") and level == "fail":
            raise AssertionError(f"{limit.grade} limit can only warn: {code}")
    item = {"code": code, "level": level, "message": message}
    if file is not None:
        item["file"] = file
    if value is not None:
        item["value"] = value
    if limit is not None:
        item.update(limit=limit.value, source_grade=limit.grade, source=limit.source)
    if next_action:
        item["next_action"] = next_action
    return item


def worst(statuses) -> str:
    return max(statuses, key=_ORDER.__getitem__, default="pass")


def status_of(findings) -> str:
    return worst(f["level"] for f in findings if f["level"] != "note")  # notes never decide


def exit_code(status: str) -> int:
    return _EXIT[status]
