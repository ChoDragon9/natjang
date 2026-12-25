"""natjang inspect | process | manifest | guide.

stdout carries only the result (JSON with --json); everything else goes to stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from importlib import resources
from pathlib import Path

from . import __version__, inputs, limits, manifest, pack, pipeline, report
from .report import NatjangError


class Parser(argparse.ArgumentParser):
    """argparse, but usage errors also answer in JSON when --json was asked for."""

    json_mode = False

    def error(self, message):
        if Parser.json_mode:
            emit({"status": "error", "command": None, "items": [], "warnings": [
                {"code": "usage", "level": "error", "message": message, "next_action": "natjang guide 를 보세요."}]})
        self.print_usage(sys.stderr)
        print(f"natjang: {message}", file=sys.stderr)
        sys.exit(report.EXIT_USAGE)


def emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _grid(text: str) -> tuple[int, int]:
    try:
        cols, rows = (int(v) for v in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("격자는 4x4 처럼 열x행으로 적습니다") from None
    if not (1 <= cols <= 64 and 1 <= rows <= 64):
        raise argparse.ArgumentTypeError("격자는 1~64입니다")
    return cols, rows


def _ranged(kind, low, high):
    def parse(text):
        try:
            value = kind(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"숫자가 아닙니다: {text}") from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"{low}~{high} 범위여야 합니다: {text}")
        return value
    return parse


def build_parser() -> Parser:
    parser = Parser(prog="natjang", allow_abbrev=False,
                    description="스프라이트 시트 검수·후처리. 종료 코드: 0 pass, 1 error, 2 usage, 3 warn, 4 fail")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Parser)

    shared = Parser(add_help=False)
    shared.add_argument("input", help="PNG/JPEG/WebP 파일, 폴더, zip")
    shared.add_argument("--grid", type=_grid, help="열x행 (생략하면 감지)")
    shared.add_argument("--frames", type=_ranged(int, 1, 4096), help="그림이 있어야 할 칸 수")
    shared.add_argument("--motion", choices=("walk", "idle", "attack", "other", "turn"), default="walk",
                        help="turn: 열마다 방향이 다른 시트 (흐림을 비교하지 않음)")
    shared.add_argument("--cadence", choices=("contact", "neutral"), default="contact",
                        help="walk의 0번 프레임이 접지(contact)인지 중립(neutral)인지")
    shared.add_argument("--key", choices=("auto", "green", "magenta", "transparent"), default="auto")
    shared.add_argument("--preset", choices=tuple(pack.PRESETS), default="char")
    shared.add_argument("--cell", type=_ranged(int, 128, 384), help="프리셋 범위 안의 칸 크기")
    shared.add_argument("--padding", type=_ranged(int, 1, 32), default=int(limits.DEFAULT_PADDING.value))
    shared.add_argument("--anchor-x", choices=("head", "feet", "cell"), default="head")
    shared.add_argument("--match-height", type=_ranged(int, 0, 63), metavar="COL",
                        help="그 열의 프레임 높이를 같은 행 첫 프레임에 맞춤")
    shared.add_argument("--directions", type=lambda t: [v.strip() for v in t.split(",") if v.strip()],
                        help="행 순서, 예: S,W,E,N")
    shared.add_argument("--fade-warn", type=_ranged(float, 0.01, 1), metavar="N",
                        help="행 중앙값 대비 선명도가 N보다 낮은 프레임을 경고 (기본값 없음)")
    shared.add_argument("--fps", type=_ranged(float, 1, 50), default=float(limits.DEFAULT_FPS.value))
    shared.add_argument("--max-files", type=_ranged(int, 1, 100000))
    shared.add_argument("--max-mb", type=_ranged(int, 1, 65536))
    shared.add_argument("--force", action="store_true", help="이전 출력 덮어쓰기 (원본은 절대 안 덮음)")
    shared.add_argument("--json", action="store_true")

    inspect = commands.add_parser("inspect", parents=[shared], allow_abbrev=False, help="검수만")
    inspect.add_argument("--out-dir", help="주면 strip.png와 GIF를 씁니다")

    process = commands.add_parser("process", parents=[shared], allow_abbrev=False, help="검수 + 후처리 + 패킹")
    process.add_argument("--out-dir", required=True)
    process.add_argument("--remove-mark", action="store_true", help="보이는 별 마크를 역계산으로 지움")
    process.add_argument("--q", type=_ranged(int, *pack.Q_RANGE), default=85, help="손실 WebP 품질 82~86")
    process.add_argument("--lossless", action="store_true", help="무손실 WebP (투명 화소 RGB=0 보장)")

    build = commands.add_parser("manifest", allow_abbrev=False, help="출력 폴더의 manifest.json 재생성·검증")
    build.add_argument("folder")
    build.add_argument("--json", action="store_true")

    commands.add_parser("guide", allow_abbrev=False, help="에이전트용 사용 안내")
    return parser


def _options(args) -> pipeline.Options:
    return pipeline.Options(
        grid=args.grid, frames=args.frames, motion=args.motion, cadence=args.cadence, key=args.key,
        preset=args.preset, cell=args.cell, padding=args.padding, anchor_x=args.anchor_x,
        match_height=args.match_height, directions=args.directions, fps=args.fps, fade_warn=args.fade_warn,
        remove_mark=getattr(args, "remove_mark", False), quality=getattr(args, "q", 85),
        lossless=getattr(args, "lossless", False))


def _check_out_dir(out_dir: Path, source: Path) -> None:
    source = source.resolve()
    folder = source if source.is_dir() else source.parent
    if out_dir.resolve() == folder:
        raise NatjangError("out_dir_is_input", "--out-dir 가 입력 폴더와 같습니다.", "다른 폴더를 지정하세요.")
    if out_dir.exists() and not out_dir.is_dir():
        raise NatjangError("out_dir_not_folder", "--out-dir 가 파일입니다.", "폴더를 지정하세요.")


def _drop_previous(out_dir: Path, stem: str, protected: set[Path]) -> None:
    """With --force, remove what an earlier natjang run wrote for this sheet, so nothing stale stays."""
    meta = out_dir / f"{stem}.meta.json"
    try:
        previews = json.loads(meta.read_text(encoding="utf-8")).get("previews", [])
    except (OSError, ValueError, AttributeError):
        return
    for name in [f"{stem}.webp", meta.name, *previews]:
        path = out_dir / str(name)
        if Path(str(name)).name == str(name) and path.is_file() and path.resolve() not in protected:
            path.unlink()


def _write(out_dir: Path, files: dict[str, bytes], protected: set[Path], force: bool) -> None:
    targets = {out_dir / name: data for name, data in files.items()}
    for target in targets:
        if target.resolve() in protected:
            raise NatjangError("would_overwrite_input", f"원본을 덮어쓰게 됩니다: {target.name}",
                               "다른 --out-dir 를 쓰세요.")
        if target.exists() and not force:
            raise NatjangError("output_exists", f"이미 있습니다: {target}", "--force 를 쓰거나 다른 폴더를 지정하세요.")
    out_dir.mkdir(parents=True, exist_ok=True)
    for target, data in targets.items():
        # write beside, then rename: a hard or symbolic link to an input is replaced, not written through
        handle, temporary = tempfile.mkstemp(dir=out_dir, prefix=".natjang-")
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)


def _write_manifest(out_dir: Path, protected: set[Path], force: bool) -> list[dict]:
    path = out_dir / "manifest.json"
    if path.exists():
        try:
            ours = json.loads(path.read_text(encoding="utf-8")).get("generator") == manifest.GENERATOR
        except (OSError, ValueError, AttributeError):
            ours = False
        if not ours and not force:
            raise NatjangError("output_exists", f"natjang이 만들지 않은 manifest.json이 있습니다: {path}",
                               "다른 --out-dir 를 쓰세요.")
    metas = manifest.load_metas(out_dir)
    if not metas:  # every sheet was dropped: an old manifest would point at nothing
        path.unlink(missing_ok=True)
        return []
    data = manifest.build(metas)
    findings = manifest.validate(data, out_dir)
    _write(out_dir, {"manifest.json": json.dumps(data, ensure_ascii=False, indent=2).encode()}, protected, True)
    return findings


def run(args) -> dict:
    command = args.command
    items, warnings = [], []
    statuses = []
    options = _options(args)
    out_dir = Path(args.out_dir) if args.out_dir else None
    if out_dir:
        _check_out_dir(out_dir, Path(args.input))
    sources = inputs.collect(args.input, max_files=args.max_files,
                             max_bytes=args.max_mb * 1024 * 1024 if args.max_mb else None)
    protected = {s.origin for s in sources} | {Path(args.input).resolve()}
    wrote_sheet = False
    stems: set[str] = set()
    for source in sources:
        try:
            sheet = pipeline.analyse(source, options)
            stem = pipeline.safe_stem(source.name)
            if stem.casefold() in stems:
                raise NatjangError("duplicate_name", f"출력 이름이 겹칩니다: {stem}", "파일 이름을 바꾸세요.")
            stems.add(stem.casefold())
            if out_dir:
                files = pipeline.render(sheet, stem, options, packed=command == "process")
                if command == "process" and args.force:
                    _drop_previous(out_dir, stem, protected)
                    wrote_sheet = wrote_sheet or (out_dir / "manifest.json").exists()
                elif command == "process" and f"{stem}.meta.json" not in files \
                        and (out_dir / f"{stem}.meta.json").exists():
                    sheet.findings.append(report.finding(
                        "stale_output", "이번에는 시트를 만들지 못했고, 이전 실행의 결과가 출력 폴더에 남아 있습니다.",
                        next_action="그 파일을 쓰지 마세요. --force 로 다시 실행하면 지웁니다."))
                _write(out_dir, files, protected, args.force)
                wrote_sheet = wrote_sheet or f"{stem}.meta.json" in files
                if "previews" in sheet.item:
                    sheet.item["previews"] = [str(out_dir / n) for n in sheet.item["previews"]]
                if "output" in sheet.item:
                    sheet.item["output"] = str(out_dir / sheet.item["output"])
            item, findings = sheet.item, sheet.findings
        except NatjangError as error:
            item, findings = {"file": source.name}, [error.finding()]
        item["status"] = report.status_of(findings)
        statuses.append(item["status"])
        items.append(item)
        warnings += [{**f, "file": item["file"]} for f in findings]
    if wrote_sheet:
        found = _write_manifest(out_dir, protected, args.force)
        warnings += found
        statuses.append(report.status_of(found))
    payload = {"status": report.worst(statuses), "command": command, "items": items, "warnings": warnings}
    if wrote_sheet and (out_dir / "manifest.json").exists():
        payload["manifest"] = str(out_dir / "manifest.json")
    return payload


def run_manifest(folder: str) -> dict:
    path = Path(folder)
    if not path.is_dir():
        raise NatjangError("input_missing", f"폴더가 없습니다: {path}", "process의 --out-dir 를 지정하세요.")
    if not manifest.load_metas(path):
        raise NatjangError("input_empty", "*.meta.json 이 없습니다.", "먼저 process를 실행하세요.")
    findings = _write_manifest(path, set(), False)
    status = report.status_of(findings)
    return {"status": status, "command": "manifest", "items": [{"file": str(path / "manifest.json"),
            "status": status}], "warnings": findings}


def human(payload: dict) -> str:
    lines = [f"{payload['command']}: {payload['status']}"]
    for item in payload["items"]:
        lines.append(f"  {item['file']}: {item['status']}" + (f" -> {item['output']}" if item.get("output") else ""))
    for warning in payload["warnings"]:
        where = f"{warning['file']}: " if warning.get("file") else ""
        lines.append(f"  [{warning['level']}] {warning['code']}: {where}{warning['message']}"
                     + (f" ({warning['next_action']})" if warning.get("next_action") else ""))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    Parser.json_mode = "--json" in argv
    args = build_parser().parse_args(argv)
    if args.command == "guide":
        print(resources.files("natjang").joinpath("assets", "AGENTS.md").read_text(encoding="utf-8"))
        return report.EXIT_PASS
    try:
        payload = run_manifest(args.folder) if args.command == "manifest" else run(args)
    except (NatjangError, OSError, MemoryError) as error:
        if not isinstance(error, NatjangError):
            error = NatjangError("io_error", f"{type(error).__name__}: {error}", "경로와 권한을 확인하세요.")
        payload = {"status": "error", "command": args.command, "items": [], "warnings": [error.finding()]}
    except Exception as error:  # still answer in JSON; the traceback is for stderr
        import traceback
        traceback.print_exc()
        payload = {"status": "error", "command": args.command, "items": [], "warnings": [
            {"code": "internal", "level": "error", "message": f"{type(error).__name__}: {error}",
             "next_action": "natjang 버그일 수 있습니다."}]}
    if args.json:
        emit(payload)
    else:
        print(human(payload))
    return report.exit_code(payload["status"])
