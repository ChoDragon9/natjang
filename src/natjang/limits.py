"""Every number natjang compares against, with where it came from.

grade:
  "firm"        official documentation, standard or definition. May fail a sheet.
  "precedent"   one project's default. WARN only.
  "requirement" behaviour fixed by the design; no threshold number.
  "measured"    natjang's own measurement, on the samples named in the source. WARN only.
  "provisional" no source for the number. Reported, never decides pass/warn/fail.

docs/criteria.md holds the full source list (S1, S2, ...).
"""

from __future__ import annotations

from typing import NamedTuple


class Limit(NamedTuple):
    value: float
    grade: str
    source: str


# input safety
MAX_PIXELS = Limit(89_478_485, "firm", "Pillow Image.MAX_IMAGE_PIXELS default (S47, S49)")
ZIP_MAX_FILES = Limit(200, "provisional", "no source; resource cap, --max-files overrides")
ZIP_MAX_BYTES = Limit(512 * 1024 * 1024, "provisional", "no source; resource cap, --max-mb overrides")

# background
EMPTY_ALPHA = Limit(16, "firm", "Gemini image docs: alpha below 16 counts as empty (S2)")
KEY_SEARCH = Limit(160.0, "precedent", "agent-sprite-forge forge_matte._KEY_SEARCH")
KEY_MIN_SHARE = Limit(0.12, "precedent", "agent-sprite-forge forge_matte._MIN_KEY_SHARE")
KEY_MIN_DOMINANCE = Limit(60.0, "precedent", "agent-sprite-forge forge_matte._MIN_KEY_DOMINANCE")
KEY_TOLERANCE = Limit(48.0, "precedent", "agent-sprite-forge forge_matte.KEY_TOLERANCE")
RING = Limit(8, "precedent", "agent-sprite-forge estimate_key ring")
OPAQUE_ALPHA = Limit(250, "precedent", "agent-sprite-forge forge_matte._OPAQUE")
SOLID_ALPHA = Limit(128, "precedent", "agent-sprite-forge solid-pixel cut (alpha > 127)")
TRANSPARENT_RING_SHARE = Limit(0.5, "provisional", "no source; only chooses the input path (simple majority)")
KEY_MATERIAL_SHARE = Limit(0.005, "precedent", "agent-sprite-forge KEY_MATERIAL_SHARE_MAX")
HEAD_FRACTION = Limit(0.35, "precedent", "agent-sprite-forge sheet_qc head_frac")
FEET_FRACTION = Limit(0.10, "provisional", "no source; used only with --anchor-x feet")
GRID_CENTRE = Limit(0.25, "provisional", "no source; half-way from cell middle to edge; only picks a grid guess")
MAX_GRID = Limit(64, "requirement", "search and --grid bound")
EDGE_RADIUS = Limit(3, "precedent", "agent-sprite-forge KeyParams.r_a")
DESPILL_STRONG_MIX = Limit(0.5, "precedent", "Natron Despill: Spillmap Mix default, limit = mean of the other channels")
DESPILL_MARGIN = Limit(12, "precedent", "agent-sprite-forge forge_matte.despill margin")
POCKET_MIN_AREA = Limit(16, "precedent", "agent-sprite-forge remove_enclosed_pockets min_area")

PARTS_MAX = Limit(4096, "provisional", "no source; resource cap for --rects, the same number as --frames")
PART_NAME_BYTES = Limit(200, "requirement", "file names are at most 255 bytes on common file systems; room for .png")

HOLES_LISTED = Limit(20, "provisional", "no source; only caps how many removed holes the JSON lists")

SEED_WINDOW = Limit(5, "provisional", "no source; neighbourhood an extra seed's tint is read from; decides no verdict")

# reported only: opaque pixels this far toward the key were listed and, on request, made see-through
LEFTOVER_DOMINANCE = Limit(80.0, "provisional", "no source; set by looking at 16 real sheets")

LEFTOVER_SOFT = Limit(40.0, "provisional", "no source; the level one field report counted leftovers from")

# quality gates (WARN)
FRINGE_DOMINANCE = Limit(20.0, "precedent", "agent-sprite-forge key_ring_spill (S9, S10)")
FRINGE_SHARE = Limit(0.01, "precedent", "agent-sprite-forge: outer edge ring 1% (S9, S10)")
TINY_CELL_PIXELS = Limit(64, "precedent", "agent-sprite-forge sheet_qc component area >= 64")
BASELINE_GAME_PX = Limit(0.5, "precedent", "agent-sprite-forge sheet_qc row_baseline (S16)")
DUP_IOU = Limit(0.95, "precedent", "agent-sprite-forge sheet_qc near_duplicates (S16)")
DUP_COLOUR_L1 = Limit(0.15, "precedent", "agent-sprite-forge sheet_qc near_duplicates (S16)")
DUP_SHIFT_GAME_PX = Limit(3.0, "precedent", "agent-sprite-forge sheet_qc: +-3 game px (S16)")

# more than one figure in a cell (parts sheets, atlases, a wrong grid). The numbers are sprite-gen's
# seed area, used there to pick a known number of poses; flagging a cell with them is natjang's own use.
POSE_BLOB_SHARE = Limit(0.20, "precedent", "sprite-gen component seed area (S52)")
POSE_BLOB_MIN = Limit(120, "precedent", "sprite-gen component seed area in px (S52)")

# reported only: how deep the rim measure looks. Despill repairs EDGE_RADIUS (3) px, so the outermost
# pixel alone always reads clean; twice that depth shows what is left behind the repaired pixels
FRINGE_BAND = Limit(6, "provisional", "no source; twice EDGE_RADIUS, value only")

# watermark
MARK_SCORE = Limit(0.35, "precedent", "GeminiWatermarkTool kDetectionThreshold (S25)")
MARK_SNAP = Limit(0.60, "precedent", "GeminiWatermarkTool snap confidence; also gates --remove-mark (S25)")
MARK_MIN_SIDE = Limit(168, "precedent", "smallest side in the Gemini size list kept by gemini-watermark-remover, 792x168 (S53)")
MARK_PASSES = Limit(4, "precedent", "gemini-watermark-remover multiPassRemoval DEFAULT_MAX_PASSES (S61)")
MARK_LEFT = Limit(0.25, "precedent", "gemini-watermark-remover multiPassRemoval DEFAULT_RESIDUAL_THRESHOLD (S61)")
MARK_FLOOR_ALPHA = Limit(0.15, "provisional", "no source; which star pixels the brightness floor reads")
MARK_FLOOR_SLACK = Limit(16.0, "provisional", "no source; grey levels of noise allowed under the floor, set on 16 sheets")
MARK_FLOOR_SHARE = Limit(0.10, "provisional", "no source; on 16 sheets the true star count broke the floor on <=4% of pixels")
MARK_MOVED_REACH = Limit(32, "provisional", "no source; 36 sheets moved 18 px at most, and 64 px let art pass for a star")
MARK_MOVED_DUG = Limit(-0.3, "measured", "taking a star off must not leave this much dark outline; real ones -0.24 or more [S72]")
MARK_MOVED_COVER = Limit(0.4, "measured", "below this share of the outline on art, peaks were not reliable [S72]")
MARK_MOVED_SHARE = Limit(0.2, "measured", "star-like outline share; 36 moved or cut stars were 0.237 or more [S72]")
MARK_MOVED_RATIO = Limit(0.6, "measured", "second-best spot over best; the same 36 were 0.57 or less [S72]")
MARK_MOVED_WEAK = Limit(0.3, "measured", "below this share the second spot must be clearly behind; chance peaks reached 0.25 [S72]")
MARK_MOVED_WEAK_RATIO = Limit(0.45, "measured", "for a weak peak: chance ones were 0.54 or more, real ones 0.41 or less [S72]")
MARK_SPOT_TIE = Limit(1.02, "measured", "edges left at the spot over the calmest: 1.001 on an original, 1.049 or more on stars 1-2 px off [S72]")
MARK_STRENGTH_MIN = Limit(0.6, "measured", "outline step over the model's; single stars on 129 scaled-down pictures were 0.70-1.37 [S73]")
MARK_STRENGTH_MAX = Limit(3.5, "measured", "two or three stars stacked on one place read 1.96-2.94 [S73]")
MARK_SCALED_FLOOR_SHARE = Limit(0.25, "provisional", "no source; a second star over a removal read 14% below the floor, dark art far more")
MARK_RESIZED_SHAPE = Limit(0.15, "measured", "shape match an outline find must still have: real ones were 0.25 or more, a chance one -0.01 [S73]")
MARK_COLOUR_SPREAD = Limit(0.3, "measured", "gap between the colours' steps over the strength: 0.2 at most on 145 real removals [S73]")
MARK_SPOT_SIZE = Limit(0.2, "measured", "side of a resized star against its spot's: within 0.2 on 145 real removals [S73]")
MARK_SPOT_PLACE = Limit(0.25, "measured", "its centre's distance from the spot over the side: 0.21 at most [S73]")
MARK_RESIZED_LEFT = Limit(0.45, "measured", "strength left after a removal: 0.43 at most on the real ones [S73]")
MARK_PLAIN_SHAPE = Limit(0.95, "measured", "shape match to take a resized star off without the user's word [S73]")
MARK_PLAIN_PEAK_MIN = Limit(0.25, "measured", "the small star's opacity at its most: the capture's is 0.34 [S60, S73]")
MARK_PLAIN_PEAK_MAX = Limit(0.43, "measured", "a drawn white shape at half strength or more is not that star [S73]")
MARK_LARGE_PEAK_MIN = Limit(0.4, "measured", "the large second star's opacity: about 0.5 [S73]")
MARK_LARGE_PEAK_MAX = Limit(0.6, "measured", "same [S73]")
MARK_SCALED_RING_STEP = Limit(32, "provisional", "no source; the rim evening never moves a pixel further than this")
MARK_AT_SIZE = Limit(1.3, "provisional", "no source; how much bigger than the box --mark-at gives a star may be")
MARK_LARGE_LEFT = Limit(0.15, "measured", "outline share of a large star left behind: 0.15 or more on 33 left, 0.12 at most on 58 removed [S73]")
MARK_FRAMES_SHARE = Limit(0.85, "measured", "share of the difference from the other frames one star accounts for: 0.89 or more on 14 real ones, 0.77 at most on 154 starless frames [S77]")
MARK_FRAMES_GAIN = Limit(0.2, "measured", "strength of that star off the known one: real ones were 0.92-1.02 [S77]")
MARK_FRAMES_PIXELS = Limit(16, "measured", "art pixels under it; the smallest real scrap had 20 [S77]")
MARK_FRAMES_OUTSIDE = Limit(0.15, "measured", "share of the art just outside that got as light: 0.11 at most on real ones [S77]")
MARK_FRAMES_RIVAL = Limit(1.01, "measured", "what the best other white shape explains over what the star does: 1.001 at most on real ones [S77]")
MARK_FRAMES_LOOK = Limit(0.5, "provisional", "no source; only picks the places that get the close look, the limits above decide")
MARK_RING_STEP = Limit(16, "provisional", "no source; only smooths the thin ring a removal leaves")
MARK_RING_FLAT = Limit(8, "provisional", "no source; the ring is smoothed only where its neighbours are this even")
MARK_EDGE_STEP = Limit(5.0, "provisional", "no source; grey step across the outline, >=8.6 for every star on 16 sheets")
MARK_CANDIDATE = Limit(0.60, "provisional", "no source for a free search; listed as a candidate only")
# the colour-weighted match (S66) has no published cut-off: the grey snap value, checked on real sheets
MARK_COLOUR = Limit(0.60, "provisional", "no source for a colour-weighted score; 0 of 11,429 unmarked real windows")
MARK_SHAPE_WEIGHT = Limit(0.5, "precedent", "GeminiWatermarkTool spatial NCC weight (S69)")
MARK_EDGE_WEIGHT = Limit(0.3, "precedent", "GeminiWatermarkTool gradient NCC weight (S69)")
MARK_COLOUR_NOISE = Limit(1.0, "provisional", "no source; grey levels^2 added to each channel so the weights stay finite")

# output
WEBP_MAX_SIDE = Limit(16383, "firm", "WebP FAQ (S19)")
TEXTURE_WARN_SIDE = Limit(4096, "firm", "WebGL best practices / web3dsurvey (S20, S21)")
TEXTURE_SAFE_SIDE = Limit(2048, "firm", "OpenGL ES 3.0 GL_MAX_TEXTURE_SIZE: the value must be at least 2048 "
                                       "(https://docs.gl/es3/glGet)")
ATLAS_GUTTER = Limit(2, "precedent", "libGDX TexturePacker paddingX/paddingY default (S58)")
ATLAS_QUALITY = Limit(88, "provisional", "requested default; no source")

# reported only
PLAN_DIFF_0_1 = Limit(10.0, "provisional", "plan value, no source found")
PLAN_DIFF_0_2 = Limit(8.0, "provisional", "plan value, no source found")
PLAN_DIFF_PIXEL = Limit(25, "provisional", "plan value, no source found")
DEFAULT_FPS = Limit(8, "provisional", "blog-level source only (S37)")
DEFAULT_PADDING = Limit(2, "provisional", "extrude/gap has no sourced px value (S24)")
