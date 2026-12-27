"""natjang inspect | process | manifest | pack | preview | compare | guide.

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

from . import __version__, anchor, atlas, inputs, limits, manifest, optimize, override, pack, pipeline, rects, report
from .report import NatjangError


class Parser(argparse.ArgumentParser):
    """argparse, but usage errors also answer in JSON when --json was asked for."""

    json_mode = False

    def error(self, message):
        if Parser.json_mode:
            emit({"status": "error", "command": None, "items": [], "warnings": [
                {"code": "usage", "level": "error", "message": message, "next_action": "natjang guide 를 보세요."}],
                "outputs": []})
        self.print_usage(sys.stderr)
        print(f"natjang: {message}", file=sys.stderr)
        sys.exit(report.EXIT_USAGE)


def _printable(text: str) -> str:
    """A file name or a JSON string can hold a lone surrogate, which cannot be written out."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def emit(payload: dict) -> None:
    print(_printable(json.dumps(payload, ensure_ascii=False, indent=2)))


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


def _key_colour(text: str) -> str:
    names = {"auto": "auto", "#00ff00": "green", "#ff00ff": "magenta"}
    if text.lower() not in names:
        raise argparse.ArgumentTypeError(f"auto, #00FF00, #FF00FF 중 하나여야 합니다: {text}")
    return names[text.lower()]


def _mark_choice(text: str) -> bool | None:
    if text not in ("auto", "gemini", "off"):
        raise argparse.ArgumentTypeError(f"auto, gemini, off 중 하나여야 합니다: {text}")
    return None if text == "off" else True  # None: said off, unlike not said at all


def _mark_at(text: str) -> tuple[int, int, int]:
    try:
        x, y, size = (int(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"X,Y,크기 (정수 3개) 여야 합니다: {text}") from None
    if x < 0 or y < 0 or not 16 <= size <= 192:  # the size range GeminiWatermarkTool searches is 16..160
        raise argparse.ArgumentTypeError(f"X,Y 는 0 이상, 크기는 16~192 여야 합니다: {text}")
    return x, y, size


def build_parser() -> Parser:
    parser = Parser(prog="natjang", allow_abbrev=False,
                    description="AI가 만든 스프라이트 시트를 검수해 종료 코드로 알리고 후처리합니다. 종료 코드: 0 pass, 1 error, 2 usage, 3 warn, 4 fail")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Parser)

    shared = Parser(add_help=False)
    shared.add_argument("input", help="PNG/JPEG/WebP 파일, 폴더, zip")
    shared.add_argument("--grid", type=atlas._grid, help="열x행 (생략하면 감지)")
    shared.add_argument("--frames", type=_ranged(int, 1, 4096), help="그림이 있어야 할 칸 수")
    shared.add_argument("--motion", choices=("walk", "idle", "attack", "other", "turn"), default="walk",
                        help="turn: 열마다 방향이 다른 시트 (흐림을 비교하지 않음)")
    shared.add_argument("--cadence", choices=("contact", "neutral"), default="contact",
                        help="walk의 0번 프레임이 접지(contact)인지 중립(neutral)인지")
    key = shared.add_mutually_exclusive_group()
    key.add_argument("--key", choices=("auto", "green", "magenta", "transparent"), default="auto")
    key.add_argument("--key-color", dest="key", type=_key_colour, default="auto", metavar="auto|#00FF00|#FF00FF",
                     help="--key 의 다른 이름")
    shared.add_argument("--key-mode", choices=("holes", "floodfill"), default="holes",
                        help="holes: 갇힌 배경색도 지움. floodfill: 테두리와 이어진 배경만 지움")
    tolerance, pocket = int(limits.KEY_TOLERANCE.value), int(limits.POCKET_MIN_AREA.value)
    shared.add_argument("--hole-threshold", type=_ranged(float, 1, tolerance), metavar="N",
                        help=f"갇힌 배경으로 셀 화소의 키색과의 RGB 거리 (기본 {tolerance})")
    shared.add_argument("--hole-min-px", type=_ranged(int, 1, 100000), metavar="N",
                        help=f"그런 화소가 N개 이상인 곳만 지움 (기본 {pocket})")
    shared.add_argument("--despill", choices=("conservative", "strong", "off"), default="conservative",
                        help="가장자리에 묻은 배경색 빼기 (off: 색은 그대로, 투명도만 바꿈)")
    shared.add_argument("--mask-override", metavar="FILE", help="지킬 상자, 지울 상자, 추가 씨앗, 반투명으로 풀 상자를 적은 JSON")
    shared.add_argument("--clean-gaps", action="store_true",
                        help="진하게 남은 배경색(주로 좁은 틈)을 모두 반투명으로 바꿈 (선명한 초록·마젠타 그림도 비침)")
    shared.add_argument("--all-boxes", action="store_true",
                        help=f"holes_removed, holes_kept, key_leftover 의 자리를 {int(limits.HOLES_LISTED.value)}곳에서 끊지 않고 모두 적음")
    shared.add_argument("--min-cc-px", type=_ranged(int, 1, 100000), metavar="N",
                        help="프레임에서 N화소보다 작은 조각을 지움 (기본 끔, 가장 큰 조각은 남김)")
    shared.add_argument("--baseline-align", choices=anchor.ALIGNMENTS,
                        help="bottom: 프레임마다 발 기준. row: 행 전체가 기준 하나. center: 그림 중심 (생략하면 --motion 에 따름)")
    shared.add_argument("--preset", choices=tuple(pack.PRESETS), default="char")
    shared.add_argument("--cell", type=_ranged(int, 128, 384), help="프리셋 범위 안의 칸 크기")
    shared.add_argument("--padding", type=_ranged(int, 1, 32), default=int(limits.DEFAULT_PADDING.value))
    shared.add_argument("--anchor-x", choices=("head", "feet", "cell"))
    shared.add_argument("--match-height", type=_ranged(int, 0, 63), metavar="COL",
                        help="그 열의 프레임 높이를 같은 행 첫 프레임에 맞춤")
    shared.add_argument("--directions", type=lambda t: [v.strip() for v in t.split(",") if v.strip()],
                        help="행 순서, 예: S,W,E,N")
    shared.add_argument("--fade-warn", type=_ranged(float, 0.01, 1), metavar="N",
                        help="행 중앙값 대비 선명도가 N보다 낮은 프레임을 경고 (기본값 없음)")
    shared.add_argument("--fps", type=_ranged(float, 1, 50), default=float(limits.DEFAULT_FPS.value))
    shared.add_argument("--single", action="store_true",
                        help="아이콘·타일 한 장: --grid 1x1 로 두고, 조각이 여러 개여도 덩어리·격자 차이는 참고로만 알림")
    shared.add_argument("--parts", action="store_true",
                        help="따로 떨어진 파츠 그림: 격자·프레임 검사를 끄고 배경 제거와 별 마크만 봄. process는 배경 지운 PNG만 저장 (--rects 면 파츠도)")
    shared.add_argument("--rects", metavar="FILE",
                        help="파츠 이름과 위치 목록(JSON)대로 파츠 시트 한 장을 자름 (--parts 를 켬)")
    shared.add_argument("--erode-edge", type=_ranged(int, 1, 8), metavar="N",
                        help="배경을 지운 뒤 윤곽을 N화소 깎음 (기본 끔, 가는 선은 사라질 수 있음)")
    shared.add_argument("--max-files", type=_ranged(int, 1, 100000), metavar="N",
                        help=f"한 번에 읽을 파일 수 상한 (기본 {int(limits.ZIP_MAX_FILES.value)}, 넘으면 아무것도 처리하지 않음)")
    shared.add_argument("--max-mb", type=_ranged(int, 1, 65536), metavar="N",
                        help=f"입력 총 용량 상한 MB (기본 {int(limits.ZIP_MAX_BYTES.value) // 2 ** 20})")
    shared.add_argument("--force", action="store_true", help="이전 출력 덮어쓰기 (원본은 절대 안 덮음)")
    shared.add_argument("--json", action="store_true")

    inspect = commands.add_parser("inspect", parents=[shared], allow_abbrev=False, help="검수만")
    inspect.add_argument("--out-dir", help="주면 strip.png와 GIF를 씁니다")

    process = commands.add_parser("process", parents=[shared], allow_abbrev=False, help="검수 + 후처리 + 패킹")
    process.add_argument("--out-dir", required=True)
    mark = process.add_mutually_exclusive_group()
    mark.add_argument("--remove-mark", action="store_true", help="보이는 별 마크를 역계산으로 지움")
    mark.add_argument("--remove-watermark", dest="remove_mark", type=_mark_choice, default=False,
                      metavar="auto|gemini|off", help="auto와 gemini는 --remove-mark 와 같음")
    process.add_argument("--trust-mark-spot", action="store_true",
                         help="제미나이 출력(칸을 옮겨 맞추거나 줄인 것 포함)이면: --remove-mark 를 켜고, 점수가 낮아도, 옮겨지거나 줄었거나 겹쳐도 별을 지움")
    process.add_argument("--mark-at", type=_mark_at, metavar="X,Y,크기",
                         help="줄이거나 잘라 낸 그림처럼 별 자리를 알 수 없을 때: --remove-mark 를 켜고, 알려 준 자리의 별을 지움")
    process.add_argument("--keyed-png", action="store_true", help="배경만 지운 원본 크기 PNG도 저장")
    process.add_argument("--keyed-png-only", action="store_true",
                         help="배경만 지운 원본 크기 PNG만 저장 (시트·strip·GIF·manifest 없음, 검사는 그대로)")
    process.add_argument("--frames-png", action="store_true", help="프레임별로 딱 맞게 자른 PNG와 frames.json도 저장")
    process.add_argument("--max-bytes", type=_ranged(int, 1, 2 ** 40), metavar="N",
                         help="시트 파일이 N바이트를 넘으면 경고 (기본값 없음)")
    process.add_argument("--q", type=_ranged(int, *pack.Q_RANGE), default=85, help="손실 WebP 품질 82~86")
    process.add_argument("--lossless", action="store_true", help="무손실 WebP (투명 화소 RGB=0 보장)")

    back = commands.add_parser("assemble", allow_abbrev=False, help="자른 파츠를 원래 자리에 다시 붙임")
    back.add_argument("parts_json", help="process --rects 가 쓴 <이름>.parts.json")
    back.add_argument("--out", required=True, help="새 시트 PNG")
    back.add_argument("--force", action="store_true", help="이미 있는 --out 덮어쓰기")
    back.add_argument("--json", action="store_true")

    build = commands.add_parser("manifest", allow_abbrev=False, help="출력 폴더의 manifest.json 재생성·검증")
    build.add_argument("folder")
    build.add_argument("--json", action="store_true")

    atlas.add_parsers(commands, Parser)
    optimize.add_parsers(commands, Parser)
    guide = commands.add_parser("guide", allow_abbrev=False, help="에이전트용 사용 안내")
    guide.add_argument("--json", action="store_true")
    return parser


def _options(args) -> pipeline.Options:
    return pipeline.Options(
        grid=(1, 1) if args.single else args.grid, single=args.single, frames=args.frames, motion=args.motion, cadence=args.cadence, key=args.key,
        preset=args.preset, cell=args.cell, padding=args.padding, anchor_x=args.anchor_x,
        match_height=args.match_height, directions=args.directions, fps=args.fps, fade_warn=args.fade_warn,
        remove_mark=bool(getattr(args, "remove_mark", False)) or getattr(args, "trust_mark_spot", False)
        or getattr(args, "mark_at", None) is not None,
        mark_at=getattr(args, "mark_at", None),
        trust_mark_spot=getattr(args, "trust_mark_spot", False), quality=getattr(args, "q", 85),
        lossless=getattr(args, "lossless", False), key_mode=args.key_mode, hole_threshold=args.hole_threshold,
        hole_min_px=args.hole_min_px, despill=args.despill, min_cc_px=args.min_cc_px,
        baseline_align=args.baseline_align, keyed_png=getattr(args, "keyed_png", False),
        frames_png=getattr(args, "frames_png", False), max_bytes=getattr(args, "max_bytes", None),
        clean_gaps=args.clean_gaps, all_boxes=args.all_boxes, erode_edge=args.erode_edge, parts=args.parts,
        keyed_only=getattr(args, "keyed_png_only", False))


# options with a default: refused only when changed
_UNUSED = {"parts": {"motion": "walk", "cadence": "contact", "preset": "char", "anchor_x": None,
                     "padding": int(limits.DEFAULT_PADDING.value), "fps": float(limits.DEFAULT_FPS.value), "q": 85},
           "keyed_png_only": {"q": 85}}


def _conflict(args) -> str | None:
    """Options that --parts or --keyed-png-only would silently ignore."""
    if getattr(args, "single", False) and (args.grid not in (None, (1, 1)) or args.parts
                                          or getattr(args, "rects", None) is not None):
        return "--single 은 그림 한 장용이라 --parts, --rects, 1x1이 아닌 --grid 와 함께 쓸 수 없습니다"
    if getattr(args, "trust_mark_spot", False) and args.remove_mark is None:
        return "--trust-mark-spot 는 별을 지우는 옵션이라 --remove-watermark off 와 함께 쓸 수 없습니다"
    if getattr(args, "mark_at", None) is not None and args.remove_mark is None:
        return "--mark-at 은 별을 지우는 옵션이라 --remove-watermark off 와 함께 쓸 수 없습니다"
    if getattr(args, "rects", None) is not None and getattr(args, "keyed_png_only", False):
        return "--rects 는 파츠 PNG와 목록도 쓰므로 --keyed-png-only 와 함께 쓸 수 없습니다"
    sheet_only = ("frames_png", "max_bytes", "lossless", "cell")
    frame_only = ("grid", "frames", "directions", "match_height", "fade_warn", "min_cc_px", "baseline_align")
    for mode, ignored in (("parts", sheet_only + frame_only), ("keyed_png_only", sheet_only)):
        used = [name for name in ignored if getattr(args, name, None) is not None and getattr(args, name) is not False]
        used += [name for name, default in _UNUSED[mode].items() if getattr(args, name, default) != default
                 and not (name == "anchor_x" and args.anchor_x == "head")]  # "head" was the default: still taken
        if getattr(args, mode, False) and used:
            return f"--{mode.replace('_', '-')} 와 함께 쓸 수 없습니다: " \
                + ", ".join("--" + name.replace("_", "-") for name in used)
    if getattr(args, "parts", False) and args.command == "inspect" and args.out_dir:
        return "inspect --parts 는 파일을 쓰지 않습니다. 그림이 필요하면 process --parts 를 쓰세요"
    return None


def _check_out_dir(out_dir: Path, source: Path) -> None:
    source = source.resolve()
    folder = source if source.is_dir() else source.parent
    if out_dir.resolve() == folder:
        raise NatjangError("out_dir_is_input", "--out-dir 가 입력 폴더와 같습니다.", "다른 폴더를 지정하세요.")
    if out_dir.exists() and not out_dir.is_dir():
        raise NatjangError("out_dir_not_folder", "--out-dir 가 파일입니다.", "폴더를 지정하세요.")


def _previous_files(out_dir: Path, stem: str, protected: set[Path]) -> list[Path]:
    """What an earlier natjang run wrote for this sheet. With --force the ones not rewritten are removed."""
    meta = out_dir / f"{stem}.meta.json"
    try:
        entry = json.loads(meta.read_text(encoding="utf-8"))
        written = [*entry.get("previews", []), *entry.get("extra_files", [])]
    except (OSError, ValueError, AttributeError, TypeError):
        return []
    folder = f"{stem}_frames"
    real_folder = not (out_dir / folder).is_symlink()  # a linked folder may lead anywhere: leave it alone
    old = []
    for name in [f"{stem}.webp", meta.name, *written]:
        path, base = out_dir / str(name), Path(str(name)).name
        ours = str(name) == base or (real_folder and str(name) == f"{folder}/{base}")  # nothing outside
        if ours and path.is_file() and path.resolve() not in protected:
            old.append(path)
    return old


def _remove_stale(old: list[Path], written: list[str], out_dir: Path, stem: str) -> None:
    kept = {rects.same_file(name) for name in written}  # Head.png and head.png are one file on some disks
    for path in old:
        if rects.same_file(str(path)) not in kept and path.is_file():
            path.unlink()
    frames = out_dir / f"{stem}_frames"
    if frames.is_dir() and not frames.is_symlink() and not any(frames.iterdir()):
        frames.rmdir()


def _is_atlas_manifest(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("generator") == manifest.GENERATOR and data.get("kind") == "atlas"
    except (OSError, ValueError, AttributeError, RecursionError):
        return False


def _keep_atlas(path: Path) -> None:
    if _is_atlas_manifest(path):
        raise NatjangError("output_exists", f"pack이 만든 아틀라스 manifest가 있어 덮어쓰지 않습니다: {path}",
                           "process 에는 다른 --out-dir 를 쓰세요.")


def _write(out_dir: Path, files: dict[str, bytes], protected: set[Path], force: bool) -> list[str]:
    """Write everything or, when a name is taken, nothing. Returns the paths."""
    targets = {out_dir / name: data for name, data in files.items()}
    for target in targets:
        if target.resolve() in protected:
            raise NatjangError("would_overwrite_input", f"원본을 덮어쓰게 됩니다: {target.name}",
                               "다른 --out-dir 를 쓰세요.")
        if target.exists() and not force:
            raise NatjangError("output_exists", f"이미 있습니다: {target}", "--force 를 쓰거나 다른 폴더를 지정하세요.")
    for target in targets:  # check everything before writing anything
        parent = target.parent
        if parent != out_dir and (parent.is_symlink() or (parent.exists() and not parent.is_dir())):
            raise NatjangError("output_not_folder", f"폴더여야 할 자리에 파일이나 링크가 있습니다: {parent}",
                               "그 자리를 치우거나 다른 --out-dir 를 쓰세요.")
        if target.is_dir():
            raise NatjangError("output_is_folder", f"출력 이름이 폴더입니다: {target}", "그 폴더를 치우세요.")
    for parent in {out_dir, *(target.parent for target in targets)}:
        parent.mkdir(parents=True, exist_ok=True)
    for target, data in targets.items():
        # write beside, then rename: a hard or symbolic link to an input is replaced, not written through
        handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".natjang-")
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    return [str(target) for target in targets]


def _write_manifest(out_dir: Path, protected: set[Path], force: bool) -> list[dict]:
    path = out_dir / "manifest.json"
    _keep_atlas(path)
    if path.exists():
        try:
            ours = json.loads(path.read_text(encoding="utf-8")).get("generator") == manifest.GENERATOR
        except (OSError, ValueError, AttributeError, RecursionError):
            ours = False
        if not ours and not force:
            raise NatjangError("output_exists", f"natjang이 만들지 않은 manifest.json이 있습니다: {path}",
                               "다른 --out-dir 를 쓰세요.")
    metas = manifest.load_metas(out_dir)
    if not metas:  # every sheet was dropped: an old manifest would point at nothing
        if path.resolve() not in protected:
            path.unlink(missing_ok=True)
        return []
    data = manifest.build(metas)
    findings = manifest.validate(data, out_dir) + manifest.dropped(path, data, out_dir)
    _write(out_dir, {"manifest.json": json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8", "backslashreplace")},
           protected, True)
    return findings


def run(args) -> dict:
    command = args.command
    items, warnings, outputs = [], [], []
    statuses = []
    options = _options(args)
    out_dir = Path(args.out_dir) if args.out_dir else None
    if out_dir:
        _check_out_dir(out_dir, Path(args.input))
    if command == "process":
        _keep_atlas(out_dir / "manifest.json")
    sources = inputs.collect(args.input, max_files=args.max_files,
                             max_bytes=args.max_mb * 1024 * 1024 if args.max_mb else None)
    protected = {s.origin for s in sources} | {Path(args.input).resolve()}
    if getattr(args, "mark_at", None) is not None and len(sources) > 1:
        raise NatjangError("mark_at_many_inputs", "--mark-at 은 그림 한 장에만 씁니다. 자리가 그림마다 다릅니다.",
                           "별이 있는 그림 파일 하나를 입력으로 주세요.")
    if args.rects is not None:
        if Path(args.input).is_dir() or len(sources) != 1 or sources[0].origin != Path(args.input).resolve():
            raise NatjangError("rects_need_one_image", "--rects 는 그림 파일 한 장에만 씁니다.", "시트마다 목록을 따로 주세요.")
        path = Path(args.rects)
        data = atlas.read_json(path)
        options.rects, options.rects_size = rects.parse(data), rects.listed_size(data)
        protected.add(path.resolve())
    if args.mask_override:
        path = Path(args.mask_override)
        options.overrides = override.load(path, [s.name for s in sources])
        protected.add(path.resolve())
    if options.parts:
        judged = "배경 제거, 별 마크, 위치 목록" if options.rects is not None else "배경 제거와 별 마크"
        warnings.append(report.finding(
            "parts_checks_off", f"--parts: 격자·빈 칸·프레임·정렬·칸 경계·확대 검사를 하지 않았습니다. pass는 {judged}만 뜻합니다.",
            level="note"))
    keyed_only = options.parts or options.keyed_only  # other files of an earlier run are left alone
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
                old = []
                if keyed_only:
                    if options.rects is not None and args.force and command == "process":
                        old = _previous_parts(out_dir, stem, protected)
                    left = [n for n in (f"{stem}_keyed.png", f"{stem}{rects.SUFFIX}")
                            if n not in files and (out_dir / n).exists()]
                    if left and command == "process":
                        sheet.findings.append(report.finding(
                            "stale_output", f"이번에 다시 쓰지 않은 이전 실행의 파일이 출력 폴더에 남아 있습니다: {', '.join(left)}",
                            next_action="그 파일(.parts.json이면 파츠 폴더도)을 쓰지 마세요. 직접 지우거나 다시 만드세요."))
                elif command == "process" and args.force:
                    old = _previous_files(out_dir, stem, protected)
                    wrote_sheet = wrote_sheet or (out_dir / "manifest.json").exists()
                elif command == "process" and f"{stem}.meta.json" not in files \
                        and (out_dir / f"{stem}.meta.json").exists():
                    sheet.findings.append(report.finding(
                        "stale_output", "이번에는 시트를 만들지 못했고, 이전 실행의 결과가 출력 폴더에 남아 있습니다.",
                        next_action="그 파일을 쓰지 마세요. --force 로 다시 실행하면 지웁니다."))
                written = _write(out_dir, files, protected, args.force)
                _remove_stale(old if f"{stem}_keyed.png" in files or not keyed_only else [], written, out_dir, stem)
                outputs += written
                wrote_sheet = wrote_sheet or f"{stem}.meta.json" in files
                if "previews" in sheet.item:
                    sheet.item["previews"] = [str(out_dir / n) for n in sheet.item["previews"]]
                for name in ("output", "keyed_png", "frames_json", "parts_json"):
                    if name in sheet.item:
                        sheet.item[name] = str(out_dir / sheet.item[name])
            sheet.item["metrics"] = pipeline.metrics(sheet.item)
            item, findings = sheet.item, sheet.findings
        except NatjangError as error:
            item, findings = {"file": source.name}, [error.finding()]
        item["status"] = report.status_of(findings)
        statuses.append(item["status"])
        items.append(item)
        if keyed_only:  # there is no strip.png to look at
            for found in findings:
                for part in ("message", "next_action"):
                    if part in found:
                        found[part] = found[part].replace("strip.png", "배경 지운 PNG")
        warnings += [{**f, "file": item["file"]} for f in findings]
    if wrote_sheet:
        found = _write_manifest(out_dir, protected, args.force)
        warnings += found
        statuses.append(report.status_of(found))
    payload = {"status": report.worst(statuses), "command": command, "items": items, "warnings": warnings,
               "outputs": outputs}
    if wrote_sheet and (out_dir / "manifest.json").exists():
        payload["manifest"] = str(out_dir / "manifest.json")
        outputs.append(payload["manifest"])
    return payload


def _previous_parts(out_dir: Path, stem: str, protected: set[Path]) -> list[Path]:
    """Part files an earlier run listed for this sheet; with --force the ones not rewritten are removed."""
    listing = out_dir / f"{stem}{rects.SUFFIX}"
    try:
        data = json.loads(listing.read_text(encoding="utf-8"))
        if data.get("generator") != manifest.GENERATOR:
            return []
        paths = rects.listed_files(data, out_dir)
    except (OSError, ValueError, AttributeError, RecursionError, NatjangError):
        return []
    folder = out_dir / f"{stem}_parts"
    return [p for p in paths if p.parent == folder and p.resolve() not in protected]


def run_assemble(listing: str, out: str, force: bool) -> dict:
    path, target = Path(listing), Path(out)
    if target.suffix.lower() != ".png":
        raise NatjangError("bad_out", "--out 은 .png 로 끝나야 합니다.", "PNG 이름을 주세요.")
    data = atlas.read_json(path)
    canvas, findings, paths = rects.assemble(data, path.parent)
    protected = {path.resolve()} | {p.resolve() for p in paths}
    written = _write(target.parent, {target.name: rects.png(canvas)}, protected, force)
    item = {"file": path.name, "size": data["size"], "output": str(target), "parts": {"count": len(paths)},
            "status": report.status_of(findings)}
    return {"status": item["status"], "command": "assemble", "items": [item],
            "warnings": [{**f, "file": path.name} for f in findings], "outputs": written}


def run_manifest(folder: str) -> dict:
    path = Path(folder)
    if not path.is_dir():
        raise NatjangError("input_missing", f"폴더가 없습니다: {path}", "process의 --out-dir 를 지정하세요.")
    if not manifest.load_metas(path):
        raise NatjangError("input_empty", "*.meta.json 이 없습니다.", "먼저 process를 실행하세요.")
    findings = _write_manifest(path, set(), False)
    status = report.status_of(findings)
    return {"status": status, "command": "manifest", "items": [{"file": str(path / "manifest.json"),
            "status": status}], "warnings": findings, "outputs": [str(path / "manifest.json")]}


def human(payload: dict) -> str:
    lines = [f"{payload['command']}: {payload['status']}"]
    if payload["command"] == "compare" and payload["status"] == "pass":
        lines = ["compare: 값만 냅니다 (판정 없음)"]
    for item in payload["items"]:
        state = item["status"]
        if "median" in item:  # compare: the values are the result
            state = f"기준 {item['still']}, " + " ".join(f"{k}={v}" for k, v in item["median"].items() if v is not None)
        elif payload["command"] == "optimize" and "saved_pct" in item:
            pct = item["saved_pct"]
            change = f"-{pct}%" if pct >= 0 else f"+{-pct}%"  # grew: say how much, never "--"
            state = (f"x{item['scale']:g} {item['size'][0]}x{item['size'][1]} -> {item['new_size'][0]}x{item['new_size'][1]}, "
                     f"{item['bytes_before']:,} -> {item['bytes_after']:,} B ({change})"
                     + (" [원본 유지]" if item["kept_original"] else "")
                     + (" [무손실 WebP]" if item.get("lossless") else ""))
        lines.append(f"  {item['file']}: {state}" + (f" -> {where}" if (where := item.get("output") or item.get("keyed_png")) else ""))
    if payload["command"] == "optimize" and (total := payload.get("metrics", {})).get("files"):
        pct = total["saved_pct"]
        lines.append(f"  합계: {total['bytes_before']:,} -> {total['bytes_after']:,} B ({'-' if pct >= 0 else '+'}{abs(pct)}%), "
                     f"파일 {total['files']}개, 변환 {total['converted']}개")
    for warning in payload["warnings"]:
        where = f"{warning['file']}: " if warning.get("file") else ""
        lines.append(f"  [{warning['level']}] {warning['code']}: {where}{warning['message']}"
                     + (f" ({warning['next_action']})" if warning.get("next_action") else ""))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    Parser.json_mode = "--json" in argv
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "key_mode", None) == "floodfill" and (args.hole_threshold, args.hole_min_px) != (None, None):
        parser.error("--hole-threshold 와 --hole-min-px 는 --key-mode holes 에서만 씁니다")
    if args.command != "compare" and getattr(args, "rects", None) is not None:
        args.parts = True
    if conflict := _conflict(args):
        parser.error(conflict)
    if args.command == "guide":
        text = resources.files("natjang").joinpath("assets", "AGENTS.md").read_text(encoding="utf-8")
        if args.json:
            emit({"status": "pass", "command": "guide", "items": [], "warnings": [], "outputs": [], "guide": text})
        else:
            print(text)
        return report.EXIT_PASS
    try:
        if args.command == "manifest":
            payload = run_manifest(args.folder)
        elif args.command == "assemble":
            payload = run_assemble(args.parts_json, args.out, args.force)
        else:
            payload = atlas.run(args) if args.command in ("pack", "preview", "compare", "optimize") else run(args)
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
    payload.setdefault("outputs", [])
    if args.json:
        emit(payload)
    else:
        print(_printable(human(payload)))
    return report.exit_code(payload["status"])
