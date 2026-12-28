# natjang 기준표

만들기 전 조사(2026-12-25)에서 뽑은 검사 기준과, 0.2.0에서 구현한 상태입니다. `limits.py`의 값이 이 표를 따릅니다.
실제 제미나이 시트와 게임 엔진으로는 확인하지 않았습니다.

**근거 등급**
- **확정**: 공식 문서·표준·정의에서 나온 값이나 동작. 합격 판정에 씁니다.
- **선례**: 한 프로젝트의 기본값이나 방침. 검증 범위가 좁아 **WARN에만** 씁니다.
- **요구**: 계획서나 설계에서 정한 동작. 문턱 숫자 없이 맞다/틀리다를 보므로 판정에 씁니다.
- **잠정**: 문턱 숫자에 출처가 없음. 값은 보고만 하고 판정에 쓰지 않습니다.

### 입력

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 1 | 큰 이미지 | 89,478,485px 초과 경고를 오류로 처리, 상한을 끄지 않음 | 확정 [S47][S49] | 작은 파일인데 크게 풀리는 PNG | 구현 · test_huge_image_in_small_file |
| 2 | 허용 형식 | 열 때 허용 형식 목록 지정 | 확정 [S47] | 이름만 .png인 다른 파일, 잘린 PNG | 구현 · test_not_really_png |
| 3 | zip | 디스크에 풀지 않고 읽음, 총 용량·파일 수 상한(값 미정) | 확정(위험) [S48], 값은 잠정 | 압축률이 극단적인 zip, `../` 이름, 같은 이름 둘, 암호 zip, 빈 zip, `__MACOSX` | 구현 · test_zip_cases, test_encrypted_zip, test_macos_junk_is_skipped |
| 4 | 색·비트 형식 | JPEG, 16비트, 팔레트, 색 프로파일, EXIF 회전을 어떻게 바꿀지 정하고 보고 | 요구 [S50] | q75 JPEG 초록 시트, Display-P3 PNG, 16비트 PNG | 구현(변환 후 보고) · test_conversions_are_reported, test_jpeg_green_sheet · Display-P3와 16비트 RGB 예는 없음 |
| 5 | 배경 상태 | 초록 / 마젠타 / 이미 투명 / 판별 불가를 정답대로 | 요구 | 알파가 전부 255인 RGBA, 가짜 체커보드, 흰 배경 | 구현 · test_background_kinds, test_unknown_background_fails(판별 불가는 error, 종료 코드 1). 판별에 쓰는 값은 선례와 잠정 |
| 6 | 빈 픽셀 | 투명 입력의 bbox·분리에서 `alpha < 16`은 빈 것 | 확정 [S2] (키잉 결과에는 선례) | 알파 1~15 안개가 두 칸을 이음 | 구현 · test_faint_haze_does_not_join_cells |
| 43 | 한 칸에 인물 하나 | 한 칸에서 `max(120px, 가장 큰 덩어리의 20%)` 이상인 덩어리가 둘 이상이면 WARN(`several_figures`) | 선례 [S52] (숫자만 가져옴. 거기서는 프레임 수를 알 때 씨앗을 고르는 값이고, 칸을 경고하는 데 쓰는 것은 natjang의 선택) | 떨어진 파츠 15개를 둔 그림(투명·초록), 4x4 시트를 2x2로 읽기. 작은 떨어진 물건 하나는 경고하지 않아야 함 | 일부 · test_parts_sheet_does_not_pass, test_wrong_grid_shows_two_figures_in_a_cell, test_one_figure_with_a_small_loose_part_is_not_a_parts_sheet. 큰 조각 하나에 작은 조각들, 조각마다 한 칸인 추정 격자는 놓침 |
| 46 | 다른 인물이 섞인 프레임 | 행의 프레임마다, 그 행의 중앙값 색 분포와의 차이(히스토그램 L1, 0~2)를 `rows.*.colour_l1_to_median`으로 보고만 함. 판정·경고 없음. 불투명 화소가 있는 프레임이 3장 미만이거나 겹치는 색이 없으면 값 없음 | 잠정. 색 거리의 문턱으로 쓸 출처를 찾지 못함. 문턱 없이 값만 보고하는 방식은 [S16](`colour_l1_to_median`). 시트 전체가 아니라 행마다 재는 것은 natjang의 선택 | 옷 색이 다른 인물 한 장, 8장 중 두 장(값이 커야 함), 옷이 같고 머리 모양만 다른 인물(색으로는 갈리지 않는 한계), 정상 인물에 큰 이펙트(값이 커지는 한계) | 보고만 · test_other_colours_stand_out_but_do_not_decide, test_two_wrong_frames_both_stand_out, test_same_outfit_other_head_is_not_told_apart, test_a_big_effect_reads_high_too, test_gaps_and_short_rows |
| 47 | 흐린 프레임 | 프레임 안쪽 화소(알파 128 이상, 윤곽 제외)의 밝기 라플라시안 분산을 그 행의 중앙값으로 나눈 값을 `rows.*.sharpness_to_median`으로 보고. `--fade-warn N`을 준 때만 N 미만을 WARN(`faded_frame`, 0.01≤N≤1). 안쪽 화소 64개 미만인 장은 빠지고, 잴 수 있는 장이 3장 미만이면 값 없음. 못 잰 장은 `fade_unjudged`. 절반보다 많이 흐리면 경고 없음. `--motion turn`(열마다 방향이 다른 시트)은 비교하지 않음 | 재는 방식은 선례 [S54], 문턱은 출처가 없어 기본값 없음(사용자 지정) | 한 장만 흐림, 한 장 걸러 흐림, 2장짜리 행, 0 이하·1 초과·숫자가 아닌 N | 구현 · test_every_other_frame_faded_is_reported_and_warns_only_when_asked, test_one_faded_frame_and_a_clean_row, test_process_takes_the_fade_option_too, test_fade_that_cannot_be_judged_is_said, test_fade_option_refuses_bad_numbers, test_mostly_faded_row_is_not_caught, test_flat_art_and_see_through_frames_are_named, test_direction_columns_are_not_compared_when_declared, test_turn_still_catches_a_repeated_direction |
| 48 | 작은 그림의 별 마크 | 짧은 변이 168px 미만이면 판정·제거하지 않고 후보로만 알림(`mark_on_small_image`, note) | 선례 [S53] (Gemini 출력 크기 목록의 가장 짧은 변 168px, 0.5K 21:9) | 같은 마크를 167px과 168px 그림에, `--remove-mark`와 함께 | 구현 · test_mark_on_a_small_image_is_listed_only. 큰 아틀라스 안의 그림을 마크로 보는 것은 막지 못함 |

### 매트(배경 제거)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 7 | 실제 키색 추정(테두리 띠) | 값 미정 | 잠정 | 배경 (35,183,27), (8,162,24), (216,46,147), 모서리를 덮은 그림 | 구현(값은 선례) · test_background_kinds, test_art_over_the_corners |
| 8 | 본색 보존 | 값 미정 | 잠정 | 초록 배경의 초록 망토, 마젠타 배경의 분홍 보석 | 일부 · test_green_costume_survives_green_screen, test_bright_green_costume_is_kept_and_reported. 키색에서 48 안쪽인 색은 지워지고, 가장자리 3px는 반투명해질 수 있음 |
| 9 | 갇힌 배경 제거 | 값 미정 | 잠정 | 허리에 손 올린 팔 안쪽 | 구현 · test_enclosed_hole_is_removed |
| 10 | 바깥 가장자리의 키색 잔류 | 0.3.0부터 판정하지 않고 값(`chroma_fringe`)만 둠. 디스필이 같은 화소를 고쳐 보통의 시트에서는 늘 0이었음. 대신 61번. 투명 입력은 전처럼 1% 초과를 note로 알림 | 선례 [S9][S10] | 디스필을 끈 결과 | 구현 · test_fringe_is_listed_as_left_over_when_despill_is_off |
| 44 | 투명 입력 속의 키색 | 키색이 많아도, 불투명 영역의 바깥 네 변이 모두 키색인 네모 판일 때만 지움(지우면 WARN `key_plate_removed`). 아니면 두고 WARN `key_colour_kept`. 테두리가 대부분 키색인데 투명한 곳이 있으면 지우고 WARN `key_cut_with_clear_pixels` | 요구(그림을 잃지 않는다), 키색 비율 12%는 선례(원래는 테두리 띠 비율, 여기서는 그림 전체에 적용) | 투명 배경의 초록·짙은 초록·분홍 원(테두리 선 있음/없음), 가장자리에 닿는 원, 테두리 선 있는 초록 네모, 판의 변을 넘는 그림 | 구현 · test_screen_coloured_art_on_transparency_is_not_erased, test_art_touching_the_edges_is_not_erased, test_outlined_green_box_is_art_not_a_screen, test_screen_plate_inside_a_clear_margin_is_cut_and_said, test_art_over_the_plate_edge_keeps_everything_until_told, test_screen_with_a_few_clear_pixels_is_still_keyed_and_said, test_hole_in_a_filled_tile_is_not_cut_silently |
| 45 | 줄여서 내보냄 | 원본 칸이 출력 칸보다 크면 note(`downscaled`). 판정에 안 씀 | 요구(알림) | 512px 칸 시트 | 구현 · test_shrinking_is_said_and_does_not_decide |

### 화질

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 11 | 투명 픽셀 RGB=0 (리사이즈 뒤 명시적으로 0, 손실 인코딩 전) | 위반 0개 | 확정 [S11][S12] | 리사이즈 전에만 0으로 만듦 [M7] | 구현(무손실에서 보장) · test_lossless_output_keeps_transparent_rgb_zero, test_transparent_rgb_counter_catches_hidden_colour |
| 12 | 숨은 색 번짐 | 숨은 색이 초록이든 검정이든 결과가 같음 | 확정 [S13] | 채널별 리사이즈 | 구현 · test_hidden_colour_does_not_bleed_on_resize |
| 13 | 프리멀티플라이 한 번만 | 기준 리사이즈와 가장자리 색이 같음 | 확정 [S13] | 두 번 적용. 12번으로는 못 잡습니다 [M8] | 구현 · test_colour_is_premultiplied_once |
| 14 | 리사이즈 무게중심 편차 | 계획의 1px는 너무 느슨. 새 값 미정(실측 0.003px 수준) | 잠정 [M6] | 결과를 0.5px 밀기 | 보고만(`centroid_drift_px`) · 틀린 예 없음 |
| 15 | 손실 WebP 가장자리 | 검정·흰색·회색 위에 합성해 확인, 값 미정 | 잠정 | 알파 0 아래 초록을 남기고 손실 압축 | 보고만(`webp.edge_error`) · 틀린 예 없음 |

### 프레임 분리·정렬

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 16 | 그리드 | 감지한 값과 `--grid`가 다르면 알림, 나누어떨어지지 않는 크기 처리 | 요구 [S33] | 고르지 않은 칸 간격, 2049px 폭 | 구현 · test_grid_is_detected, test_grid_mismatch_and_uneven_size, test_uneven_spacing_is_reported, test_blank_column_or_row_is_not_read_as_a_smaller_grid. 감지는 추정이며 열이 절반 이상 비면 작게 읽을 수 있음 |
| 17 | 빈 칸 | 그림 없는 칸을 모두 찾음 | 요구 | 점 몇 개만 남은 칸, 완전히 빈 칸 | 구현 · test_empty_cells |
| 18 | 프레임 수 | 기대 개수와 다르면 중단 | 선례 [S14] | 맞닿은 두 프레임, 6+5 시트, 2x4 요청에 3x3 | 구현(중단하지 않고 WARN, 선례이므로) · test_frame_count, test_touching_frames_are_cut |
| 19 | 연결 방식 | 8-연결 사용(SciPy 기본은 4-연결) | 확정 [S15][M2] | 1px 대각선 칼끝(4-연결이면 12조각) | 구현 · test_diagonal_tip_stays_one_part |
| 20 | 떨어진 부품 | 그림 픽셀 손실 0, 어느 프레임 것인지 정함 | 요구 [S17] | 떨어진 단검, 옆 칸으로 넘어간 불꽃 | 구현 · test_detached_and_spilling_parts_keep_every_pixel |
| 21 | 칸·시트 가장자리에 닿음 | 여백 0px면 WARN | 선례 [S10] | 시트 끝에서 잘린 망토 | 구현 · test_sheet_edge |
| 22 | 접지선 흔들림(걷기·대기만) | 0.5 게임 px 초과 시 WARN | 선례 [S16] | 한 프레임만 3px 아래 | 구현 · test_baseline_jitter |
| 23 | 배율 | 캐릭터당 배율 하나 | 선례 [S17] | 웅크린 회복 프레임을 대기 높이로 늘림 | 구현 · test_one_scale_per_sheet_unless_asked, test_attack_keeps_the_lunge |

### 걷기 동작

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 24 | 거의 같은 프레임 | ±3 게임 px 안에서 맞춘 뒤 실루엣 IoU ≥ 0.95이고 색 분포 차이(히스토그램 L1) ≤ 0.15면 WARN | 선례 [S16] | 같은 그림을 탐색 범위 안과 바로 밖으로 옮긴 것 | 구현 · test_same_pose_is_caught_wherever_it_sits, test_weak_back_view_row. 정렬을 먼저 하므로 탐색 범위 밖 이동도 잡힘 |
| 25 | `diff_0_1`, `diff_0_2` | 10%·8%는 판정에 안 씀. 정렬 후 캐릭터 영역 비율을 보고 | 잠정 | 같은 그림을 탐색 범위 밖, 반 픽셀로 옮긴 것 | 보고만 · test_change_rates_never_decide |
| 26 | 왼발·오른발 교대 | 두 접지 프레임의 앞다리가 다름. 두 다리 색이 같으면 "판별 불가" | 선례 [S16] | 2번이 0번 복사본, 두 다리가 같은 색인 정상 시트 [M9] | 일부 · 완전히 같은 복사본만 WARN(`stride_same`). 1px만 달라도 판정하지 못하고 note(`stride_unjudged`)로 알림 · test_stride_copy |
| 27 | 프레임 순서 | 접지 시작형인지 중립 시작형인지 입력으로 받음 | 요구 [S8][S18] | 중립 시작 시트를 접지 시작으로 검사 | 구현(`--cadence`) · test_neutral_first_sheet_needs_its_cadence |
| 28 | 전체 흐름 | 같은 자세가 섞인 시트는 WARN 코드 + `status: "warn"` | 요구(계획서 7장) | 같은 자세 두 장이 든 시트 | 일부 · 이웃 프레임의 같은 자세와 접지 프레임의 완전 복사본만 · test_same_pose_is_caught_wherever_it_sits, test_weak_back_view_row, test_stride_copy. 다시 그린 왼발·오른발 같은 자세는 놓침 |

### 미리보기·패킹·워터마크·출력

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 29 | 미리보기 | 판단 근거는 strip.png. GIF는 저장 뒤 프레임 수·시간을 보고 | 확정 [M10][S51] | 같은 프레임 3장인 GIF(4장이 2장이 됨) | 구현 · test_gif_reports_merged_frames |
| 30 | WebP 크기 | 한 변 ≤ 16383 | 확정 [S19] | 16384 폭 시트 | 구현 · test_size_limits |
| 31 | 텍스처 크기 | 4096 초과 시 WARN | 확정 [S20][S21] | 384px 11칸(4224) | 구현 · test_size_limits |
| 32 | RAM 보고 | W×H×4×시트 수(`count`는 프레임 수가 아님), 밉맵이면 약 +33% | 확정 [S20][S22] | 프레임 수를 곱함 | 구현 · test_ram_counts_sheets_not_frames |
| 33 | 확대 경고 | 원본 칸이 프리셋보다 작으면 WARN | 요구(계산) [S23] | 1K 4x4(칸 256px)에 boss 384px | 구현 · test_upscale_warns |
| 34 | 옵션 범위 | `--preset`, `--q 82~86` 밖이면 오류 | 요구 | `--q 200`, 없는 프리셋 | 구현 · test_usage_errors_exit_2_with_json_on_stdout, test_cell_outside_preset |
| 35 | 칸 사이 여백(extrude) | 0보다 큼, 정확한 px 미정 | 잠정 [S24] | 빨강 칸과 파랑 칸이 맞닿음 | 구현(`--padding`, 값은 잠정) · test_output_cells_keep_a_gap · 가장자리 픽셀을 늘리는 extrude는 없음 |
| 36 | 별 마크 찾기 | 위치를 고정하지 않고 탐색, 점수 문턱 미정 | 잠정 [S25] | 20px 옮긴 마크, 36px 마크, 별 모양 무기 | 일부 · 알려진 위치만 판정(점수 0.6 미만이면 위치를 고정하고, 지우지 않음), 그 밖은 후보로 알림 · test_moved_mark_is_listed_but_not_judged · 별 모양 무기 예는 없음 |
| 37 | 마크가 캐릭터와 겹침 | WARN. 지웠고 그 결과가 86번으로 확인되면 note | 요구(설계 제안) | 부츠에 반쯤 걸친 마크 | 구현 · test_mark_over_the_art |
| 38 | 보고 문구 | "워터마크 없음"이라고 쓰지 않음(SynthID는 남음) | 확정 [S26] | 그런 문구가 든 보고 | 구현 · test_clean_sheet_has_no_mark_warning_and_never_claims_unmarked |
| 39 | manifest 필수값 | 방향 순서, ax/by 단위·원점, fps, 바운스 오프셋, 알파 방식 | 요구(fps 8은 잠정) | fps 누락, 0~1 비율이어야 할 ax에 픽셀값 128 | 구현 · test_manifest_fields_and_directions, test_manifest_validation_catches_bad_values |
| 40 | 사용법 오류 코드 | WARN 코드와 달라야 함 | 확정 [S3][S4] | `--jsno` 오타 | 구현 · test_usage_errors_exit_2_with_json_on_stdout |
| 41 | `--json` 출력 | 오류 때도 stdout은 JSON만, 로그는 stderr | 요구 (stderr 관례 [S27]) | 잘못된 옵션 뒤 stdout 파싱 | 구현 · test_stdout_is_only_json_in_a_real_process |
| 42 | 원본 보호 | 원본 파일 변화 0 | 요구(계획서 2장) | `--out-dir`를 입력 폴더로 지정 | 구현 · test_input_is_never_touched, test_output_symlink_cannot_reach_the_input, test_hard_link_cannot_reach_the_input |


구현하면서 표에 없던 값이 생겼습니다(`limits.py`).

- 잠정: 투명 입력으로 보는 테두리 비율 0.5(입력 경로만 고름), 격자 추정의 가운데 허용 0.25(격자만 고름), 자유 탐색의 별 마크 후보 점수 0.6(판정에 안 씀), `--anchor-x feet`의 아래 10%. 앞의 둘은 잘못 고르면 경고 결과가 달라질 수 있습니다.
- 선례: 그림 안 키색 비율 0.5%, 테두리 띠 8px, 불투명 250, 실루엣 128, 머리 영역 35%, 별 마크를 지울 때 필요한 점수 0.6.

### 0.2.0에서 더한 것 (2026-12-26)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 49 | 지운 갇힌 배경 | 지운 곳의 상자·화소 수·키색 거리를 보고(`holes_removed`, note). 남긴 곳은 `holes_kept`. 목록 상한 20 | 요구(알림). 48·16px는 선례, 상한은 잠정 | 몸속의 키색 보석, 15px 구멍 | 구현 · test_core_ext.py, test_safety.py. 판정에는 넣지 않음 |
| 50 | 흐린 프레임 소실 | 칸의 화소가 모두 알파 15 이하라 사라지면 WARN(`faint_frame_dropped`), `pack`은 `frames_missing` | 요구. 알파 16은 [S2] | 알파 9만 있는 칸 | 구현 · test_core_ext.py, test_safety.py |
| 51 | 반투명뿐인 프레임 비교 | 두 장 모두 알파 128 이상이 없으면 완전히 같을 때만 `near_duplicate`, 아니면 note | 선례(실루엣 128) | 모양이 다른 알파 110 두 장 | 구현 · test_detect_ext.py |
| 52 | 48px 별 마크의 2K 위치 | 2048x2048·2400x1792 여백 96, 2752x1536 89, 768x1376·1376x768 73. 새 위치는 점수 0.6 이상만 경고 | 선례 [S55] | 그 위치의 마크, 마크 없는 시트 | 구현 · test_detect_ext.py. 합성 시트에서 마크 없는 경고 수는 전과 같음 |
| 53 | 디스필 strong | 키 채널을 나머지 두 채널 평균까지 낮춤(초록). 마젠타에 적용한 방식은 natjang의 선택 | 선례 [S56] | 가장자리 혼합색 | 구현 · test_core_ext.py |
| 54 | 아틀라스 여백 | 스프라이트 사이·가장자리가 선언한 값보다 좁으면 fail. 기본 2px | 요구. 2px는 선례 [S58] | 1px 간격 manifest | 구현 · test_atlas.py. 확대·축소 번짐은 시험 안 함 |
| 55 | 아틀라스 좌표 | 겹침, 페이지 밖, 기준점 밖, 사각형 밖 화소, 없는 프레임, 알파 변화(알파 품질 100·무손실)는 fail | 요구 | 각각의 틀린 manifest | 구현 · test_atlas.py, test_safety.py |
| 56 | 아틀라스 페이지 크기 | 2048px 초과 WARN, 기본 상한 4096 | 확정 [S57] | 2048 초과 페이지 | 구현 · test_atlas.py |
| 57 | `--max-bytes`, `--min-cc-px` | 사용자가 준 값만. 기본값 없음 | 요구(사용자 지정) | 잘못된 값 | 구현 · test_core_ext.py, test_atlas.py |
| 58 | 덮어쓰기 | `--force`여도 process는 아틀라스 manifest를, pack은 process의 JSON을 덮지 않음. 새 출력을 쓴 뒤에만 이전 파일을 지움 | 요구 | 같은 폴더, 링크 폴더, 막힌 경로 | 구현 · test_safety.py |

손실 WebP 품질 88(`pack` 기본)은 요청받은 값이며 출처가 없어 잠정입니다. 판정에 쓰지 않습니다.

### 0.3.0에서 더한 것 (2026-12-26)

아래 "16장"은 실제 제미나이 출력 16장(1248x832, 1152x864, 1344x756, 초록·마젠타 배경)이며 저장소에 넣지 않았습니다.
잠정 값은 그 16장에서 정했고 다른 자료로 다시 확인하지 않았습니다.

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 59 | 별 마크 자리 | 1248x832·1152x864·1344x756은 48px, 여백 96. 주변을 찾지 않고 그 화소 그대로 | 실측 [S60] (출처 있는 문서 없음) | 몇 px 옮겨 잡는 탐색 | 구현 · test_record_gaps.py |
| 60 | 파일 기록의 마크 | 해시가 맞는 C2PA 기록의 최신 항목에 "Added visible watermark"가 있고, 자리의 밝기가 별을 담을 수 있고, 별 윤곽이 있어 지우면 약해질 때만 점수와 상관없이 제거. 다른 알려진 자리에 더 뚜렷한 별(0.6 이상)이 있으면 그쪽. 횟수는 기록의 수(최대 4)까지, 밝기가 허용하는 것 중 별 모양이 가장 적게 남는 쪽. 서명은 검증하지 않음 | 형식 [S59], 횟수 상한 4와 남음 0.25는 선례 [S61], 밝기·윤곽 검사의 수치는 잠정 | 고친 파일, 해시 제외 구간을 늘린 기록, 해시 여러 개, 입력에만 적힌 마크, 별 없는 민무늬의 기록, 다른 자리의 별, 두 번 적혔지만 별은 하나 | 구현 · test_record_gaps.py |
| 61 | 남은 배경색 | 알파 128 이상이고 키색 우세 80 초과인 곳을 상자·화소 수로 보고(`key_leftover`, note). 판정 안 함. 가장자리 1화소 경고(`chroma_fringe`)는 디스필 뒤 보통의 시트에서 걸리지 않아 없앰(값은 남김) | 잠정 | 연기, 좁은 틈, 깨끗한 시트 | 구현 · test_record_gaps.py |
| 62 | 틈 정리 `--clean-gaps` | 키색 우세 80 초과 화소만 색차 매트로 반투명. 기본 끔 | 식은 [S62], 80은 잠정 | 지킬 상자 안의 그림, 막대 테두리 | 구현 · test_record_gaps.py |
| 63 | 상자 반투명 `unmix_boxes` | 지정한 상자 안을 원본에서 다시 계산: 알파 = 1 - 화소의 키색 우세 / 배경의 우세. 한 배경으로는 원래 색을 확정할 수 없어 추정값 [S62] | 식은 [S62] | 상자 밖, 빈 배경, 이미지 밖 상자 | 구현 · test_record_gaps.py |
| 64 | 지운 뒤 별 모양 | 상관이 0.25를 넘으면 WARN(`mark_left_over`) | 선례 [S61] | 겹친 별을 한 번만 지움 | 구현 · test_record_gaps.py |

### 0.4.0에서 더한 것 (2026-12-26, 실제 사용 의견을 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 65 | 씨앗이 그림까지 지움 | 씨앗(`extra_seeds`)이 배경색을 띠면 배경색을 띤 이웃만 지움. 띤다 = 그 화소의 키색 우세가 20을 넘거나, 둘레 5x5 중앙값이 20을 넘고 그 화소의 키색 채널이 가장 셈(5x5는 잠정: 노이즈가 있으면 화소 하나로는 판정이 뒤집힘). 어두운 곳에서는 그늘진 배경과 회색 그림의 거리가 48보다 가까움. 씨앗마다 `removed_px`와 남긴 `spared_px`를 보고. 키색이 아닌 씨앗은 전과 같음 | 20은 선례 [S9][S10] (가장자리 키색 잔류 값을 여기에도 씀) | 그늘진 틈 옆의 어두운 회색 막대, 노란 씨앗 | 구현 · test_field_feedback.py. 우세 20 이하로 어두운 배경은 남음 |
| 66 | 지킬 상자 속의 배경 | `protect_boxes` 안에 테두리와 이어진 배경색이 있으면 화소 수를 note(`backdrop_in_protect_box`). 지우지는 않음 | 요구(알림) | 그림보다 큰 상자, 그림 안쪽 상자 | 구현 · test_field_feedback.py. 그림이 배경과 같은 색으로 이어져 있어도 셈 |
| 67 | 자리의 출력 좌표 | `holes_removed`·`holes_kept`·`key_leftover`의 상자마다 출력 시트 좌표 `out`. `--all-boxes`는 20곳 상한을 끔 | 요구 | 프레임마다 다르게 옮겨진 구멍, 25곳 | 구현 · test_field_feedback.py |
| 68 | 큰 덩어리의 자리 | `several_figures` 경고에 덩어리 상자(원본 화소)를 붙임. 문턱과 판정은 43번 그대로 | 요구(알림) | 한 칸에 떨어진 두 덩어리 | 구현 · test_field_feedback.py |
| 69 | 이름 바꾸기 `pack --rename-map` | 없는 이름, 겹치는 새 이름, 빈 이름은 error이고 아무것도 쓰지 않음 | 요구 | 각각의 틀린 파일 | 구현 · test_field_feedback.py |
| 70 | 확대할 곳 고르기 | `preview --focus`, `--all-zooms`. 없는 이름은 error | 요구 | 없는 이름, `--zoom-edges` 없이 사용 | 구현 · test_field_feedback.py |

### 파츠 시트에서 쓴 의견을 확인한 뒤 (2026-12-26)

실제 파츠 시트는 받지 못해 합성 그림으로 재현했습니다. 실제 시트 16장(S60)에서는 옵션 없는 결과 그림과 판정이 전과 같았습니다.

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 71 | 작은 주머니, 그늘진 주머니 | 이미 있던 동작을 시험으로 고정: 16화소 미만의 갇힌 배경은 `holes_kept`, 48보다 먼 진한 배경색은 `key_leftover`로 전부 셈. 새 문턱 없음 | 61번과 같음 | 9·15화소 주머니, (231,47,205) 1,600화소 | 구현 · test_parts.py. 키색 우세 80 이하의 그늘은 말없이 남음 |
| 72 | 디스필 너머의 테 | `chroma_fringe`는 디스필이 고친 3화소 안의 맨 바깥만 보므로 늘 0. 가장자리 6화소에서 키색 우세 20 초과의 비율을 `chroma_fringe_band`로 보고만 함 | 우세 20은 선례 [S9][S10], 깊이 6은 잠정 | 흐린(반경 3) 테, 또렷한 테, 분홍 그림(정상인데 커지는 한계) | 보고만 · test_parts.py. 붉게 바뀐 테(우세 20 이하)는 놓침 |
| 73 | 윤곽 깎기 `--erode-edge` | 빈 화소 둘레(N+3화소)의 알파를 N화소 안의 최솟값으로 바꿈. 칸·격자 검사는 깎기 전 그림으로 함. 지운 화소와 통째로 사라진 조각 수를 note(`edge_eroded`). 기본 끔 | 요구(사용자 지정, 1~8) | 폭 2화소 선(사라짐을 알림), 지킬 상자, 그림 가장자리, 0·9·글자 | 구현 · test_parts.py |
| 74 | `--keyed-png-only` | 배경 지운 PNG 하나만 씀. 검사는 그대로, 크기를 안 바꾸니 `upscaled`·`downscaled` 없음. 이전 실행의 다른 파일은 그대로 | 요구 | 이름이 이미 있음, 빈 그림, 같이 못 쓰는 옵션 | 구현 · test_parts.py |
| 75 | `--parts` | 격자·프레임·칸 경계·확대 검사를 끄고 한 번만 note(`parts_checks_off`). 배경 제거와 별 마크 경고는 그대로 | 요구(사용자 지정) | 분홍 파츠, 별 있는 파츠, 흰 배경, `--grid`와 함께 | 구현 · test_parts.py. 잘린 파츠도 알리지 않음 |
| 76 | 별이 있을 수 없는 자리 | 흰색을 알파 a로 섞으면 모든 채널이 a·255 이상 [S25]. 그보다 16 넘게 어두운 화소가 별 자리의 10%를 넘고 걷어 낼 윤곽(62번)도 없으면 note(`mark_too_dark`)를 붙이고 지우지 않음. 손실 압축은 진짜 별의 가장자리를 어둡게 하므로 어둡다는 것만으로는 막지 않음. `gemini_mark` 경고와 문턱 0.35는 그대로. 비율은 `watermark.too_dark_share` | 식은 선례 [S25], 16과 10%는 잠정(60번과 같은 값)이라 경고를 없애지 않음 | 별 자리의 밝은 점(전에는 점수 0.77로 지워졌음), 진짜 별 | 구현 · test_parts.py. 합성 무손실 3,000장: 잘못된 경고 16건 모두 10% 초과, 제자리에서 찾은 별 2,977건은 모두 이하. 초록 위의 JPEG·WebP 진짜 별은 10%를 넘어서 윤곽 조건을 더함. 실제 16장은 0% |
| 77 | 파츠 위치 목록 `--rects` | `{"parts":[{name,x,y,w,h}]}`와 `frames.<이름>.frame{x,y,w,h}`(TexturePacker·PixiJS·Aseprite)를 읽고, 상자 크기 그대로 자름. 상자가 그림 밖, 정수 아님, 이름 겹침(대소문자 무시), 파일 이름으로 못 씀, `rotated`는 오류이고 아무것도 안 씀. 이름의 `/`는 `_`로 바꿈 | 형식은 선례 [S63][S64], 오류는 요구 | 그림 밖 상자, `..` 이름, 겹치는 이름, 회전, 빈 목록 | 구현 · test_rects.py. Spine `.atlas`, 회전 조각은 지원 안 함 |
| 78 | 목록이 그림을 자르거나 빠뜨림 | 64화소 이상 덩어리가 어느 상자에도 통째로 안 들어가면 WARN `part_cut`, 안 닿으면 WARN `art_outside_parts`. 그림이 한 화소도 없는 상자는 WARN `empty_part`, 64화소 미만이면 note. 온전한 조각이 하나도 없이 다른 상자의 조각만 걸친 상자는 `part_cut`. 자기 조각이 있는데 남의 조각이 걸친 상자, 상자 밖 작은 화소, 알파 16 미만의 옅은 화소는 note | 64화소는 선례 [S9][S10], 16 미만 알파는 빈 것 [S2]. 항목 4096개 상한은 잠정(자원 보호), 이름 200바이트는 파일 시스템 요구 | 그림을 가로지르는 상자, 빠뜨린 파츠, 빈 상자, 점 | 구현 · test_rects.py. 서로 붙어 그려진 두 파츠는 잘림으로 알림 |
| 79 | 다시 붙이기 `assemble` | 파츠 PNG를 원래 자리에 놓음. 겹친 곳은 뒤 파츠의 보이는 화소가 위(note `parts_overlap`). 겹친 곳의 보이는 화소가 서로 다르면 WARN `parts_conflict`. 고치지 않은 파츠면 상자 안이 배경 지운 시트와 화소까지 같음. 파츠가 없거나 크기가 다르거나 목록 폴더 밖이면 오류 | 요구. 파츠마다 그림 하나와 위치 JSON은 선례 [S65] | 크기를 바꾼 파츠, 지운 파일, `../` 경로, 빈 파츠가 덮는 경우 | 구현 · test_rects.py |

### 0.5.0에서 더한 것 (2026-12-26, 실제 사용 의견 두 건을 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 80 | 별 자리의 약한 일치 | 잰 크기의 자리가 별을 담을 수 있고(60번) 윤곽이 걷히는데(62번) 점수가 0.35 미만이면 note(`mark_possible`). 판정도 지우기도 안 함 | 윤곽 문턱 5.0이 잠정이라 note. 실제 18장의 점수는 0.23~0.90이고 그중 4장이 0.35 미만이거나 그 근처 [S60] | 별 없는 그림, 무늬가 센 그림 위의 별 | 구현 · test_field_040.py |
| 81 | 사용자가 믿는 자리 `--trust-mark-spot` | 손대지 않은 제미나이 출력이라고 사용자가 말하면, 잰 크기의 자리에서 윤곽이 걷히는 별은 점수와 무관하게 지움. 겹친 별은 지운 결과에 또 별이 담길 수 있고 윤곽이 걷힐 때만 한 번 더 지움 | 요구(기본 꺼짐). 실측 [S60]: 16장 결과가 파일 기록으로 지운 것과 화소까지 같음. 별 없는 그림 조각 24,000개 중 9개(0.04%)는 윤곽 조건을 통과하므로, 별 없는 파일에 주면 그만큼 어두운 별 자국이 생길 수 있음 | 별 없는 그림, 다른 크기, 별 두 개 | 구현 · test_field_040.py |
| 82 | 옅게 남은 키색 | 키색 우세 40 초과 80 이하의 불투명 화소를 `key_leftover_soft`에 자리와 함께 적음. `--clean-gaps`나 `extra_seeds`를 쓴 때만 note. 판정 안 함 | 40은 출처 없음(실사용 보고가 센 기준), 잠정 | 우세 30, 우세 60, 옵션 없음 | 구현 · test_field_040.py. 그림의 분홍·초록도 함께 셈 |
| 83 | 색을 함께 보는 별 찾기 | 흰 별은 바탕에 알파×(흰색−바탕색)을 더함. 창의 색 공분산 K와 b=흰색−평균색으로 가중치 K⁻¹b를 만든 면에서 템플릿 일치를 다시 잼 [S66]. 별이 놓이는 자리(잰 자리, 또는 S25·S53·S55의 예상 자리)에서만, 회색 점수가 0.60 미만일 때. 0.60 이상이고 한 번 걷어 낸 뒤 일치의 크기가 0.25 이하(61번 값)면 note(`mark_possible`)와 지울 자리를 알림. 이것만으로는 판정도 지우기도 안 함(`--remove-mark`·`--trust-mark-spot` 동작 그대로) | 문턱 0.60은 색 점수에 대한 출처가 없어 잠정. 실측 [S60][S68]: 별 없는 실제 그림 조각 11,429개와 합성 무늬 400장에서 0건. 크림색 바탕의 실제 별 1개는 회색 0.11, 색 0.71. 옅고 둥근 빛 같은 그림은 참고로 잡힐 수 있음 | 밝은 색 바탕의 별, 별 없는 색 바탕, 흰 단색 모양, 너무 옅은 모양, 어두운 바탕 | 구현 · test_field_4688.py |
| 84 | 알려 준 자리 `--mark-at X,Y,크기` | 줄이거나 잘라 낸 그림, 또는 색으로 찾은 자리를 사용자가 확인하고 알려 줌 (GeminiWatermarkTool `--region`·`--snap` 방식 [S67]). 자리와 크기 ±5 안에서 가장 잘 맞는 곳을 찾아, 색 일치 0.60 이상(`--snap` 통과값 [S67])·별을 담을 수 있는 밝기(60번)·걷어 낸 뒤 0.25 이하일 때만 지움. v2 모양 먼저, 안 되면 v1. 아니면 `mark_at_empty`. 다른 자리의 별은 따로 처리. 그림 한 장에만 | 요구(기본 꺼짐). 색 점수에 0.60·0.25를 쓰는 것은 잠정. 실측 [S68]: 별 없는 실제 그림 조각 3,236개에서 0건. 옅은 빛·반짝이 그림을 알려 주면 지워져 어두워질 수 있으니 눈으로 보고 줄 것. 줄인 그림은 옅은 테두리가 남을 수 있음 | 별 없는 자리, 그림 밖, 몇 화소 어긋난 자리, 겹친 별, 흰 단색 모양 | 구현 · test_field_4688.py |
| 85 | 잰 적 없는 크기의 별 크기 맞춤 | 예상 자리에서 찾은 별은 크기와 자리를 ±5 안에서 모양·윤곽 일치가 가장 큰 곳으로 맞춤 (가중치 0.5·0.3 [S69]). 표의 크기와 2px 안 차이는 그림 탓으로 보고 자리만 옮김. 걷어 낸 뒤 윤곽이 더 적게 남을 때만 바꾸고, 원래 상자에서 거절했을 자리(76번)는 그대로 거절 | ±5, 2px, 윤곽 비교는 잠정. 실측 [S68]: 크기를 아는 별 18장과 합성에서 정확. 실제 배경 그림 2장은 45px·35px가 48px·32px보다 깨끗이 걷힘(눈으로 비교) | 3px 작은 별, 별 없는 그림 | 구현 · test_field_4688.py |

### 0.6.0에서 더한 것 (2026-12-27, 실제 사용 의견 네 건을 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 86 | 확인된 제거는 통과 | 손대지 않았다고 한 파일(`--trust-mark-spot` 또는 해시가 맞는 파일 기록), 손실 없는 PNG, 잰 크기의 자리(59번), `--mark-at` 없음일 때만. 걷어 낸 횟수가 1번(파일 기록이 있으면 기록된 수)을 넘지 않고, 남은 그림에서 다른 자리의 별이 찾히지 않으며, 걷어 낸 뒤 회색 일치가 -0.25 이상(검게 파이지 않음, 61번 값)이고, 별이 더 담겨 남아 있을 수 없고(60·61·62번), 1px 옮긴 상자나 2px 작은 상자보다 윤곽이 적게 남으면 `gemini_mark_removed`·`mark_overlaps_art`·`mark_left_over`를 note | 사용자 의견(지운 것은 성공). 1px·2px는 잠정. 실측 [S70]: 실제 제거 23건 중 18건 확인(별이 겹친 3건과 2건은 경고 유지). 별 없는 그림 조각 205,477개에서 `--trust-mark-spot`이 지울 108개 가운데 확인으로 본 것 0개. 못 거르는 것: 손대지 않았다는 말이 틀린 파일(JPEG를 PNG로 다시 저장 등), 원본이지만 별 자리에 별 대신 흰 반짝임이 있는 드문 경우, 별 크기가 48px에서 바뀌는 경우, 별 자리 목록에 없는 곳의 두 번째 별 | 겹친 별(한 번 또는 두 번 지움), 두 번째 별, 색을 바꾼 PNG, 옅은 모양을 통째로 걷음, 1px 어긋난 별, 작은 별, JPEG, 잰 적 없는 크기, `--mark-at`, 사용자의 말 없이 `--remove-mark`만 | 구현 · test_field_05_08.py |
| 87 | 별 자리를 둔 이유 | `mark_spot_empty`에 `reason`(`too_dark`·`no_outline`·`another_mark`)과 `too_dark_share` | 요구(알림) | 어두운 바탕, 민무늬 바탕 | 구현 · test_field_05_08.py |
| 88 | 별이 아닌 닮은꼴 | 잘라낸 조각(긴 변 1024 이하이고 1024x1024가 아님)에서, 점수 0.6 미만이며 걷어 낼 윤곽이 없고, 걷으면 회색 일치가 -0.25 아래(어두운 별이 남음)면 note | 윤곽 문턱이 잠정이라 note로만 낮춤. 1024는 큰 별 경계 [S25]를 빌린 값으로, 참고로 낮추는 범위를 좁히기만 함. 실측 [S70]: 타일의 0.354·0.364가 이 경우, 실제 별의 걷은 뒤 값은 -0.23 이상 | 약한 모양, 잡음 속의 진짜 별, 목록에 없는 여백의 별이 있는 큰 그림 | 구현 · test_field_05_08.py |
| 89 | 불투명 타일의 칸 경계 | `--grid 1x1`(또는 `--single`)로 한 장이라고 했고, `--key transparent`이며 투명 화소가 하나도 없고 배경이 키색 판이 아니면 `touches_edge`는 note | 요구(타일은 끝까지 차는 것이 정상). 배경을 안 뺀 그림을 이 옵션으로 주면 잘림이 가려짐 | 투명한 곳이 있는 스프라이트, 배경을 안 뺀 시트, 격자를 안 준 그림 | 구현 · test_field_05_08.py |
| 90 | 그림 한 장 `--single` | 격자 1x1로 두고 `grid_mismatch`·`several_figures`는 note, 방향 이름 알림 없음. `--parts`·`--rects`·다른 `--grid`와는 함께 못 씀 | 요구(사용자 지정, 기본 꺼짐). 옵션 없는 `--grid 1x1`은 전처럼 경고 | 발자국 두 개, 파츠 시트(옵션 없이), 4x3과 함께 | 구현 · test_field_05_08.py |
| 91 | 남은 키색의 씨앗 자리 | `key_leftover`·`key_leftover_soft` 상자마다 그 덩어리 안의 화소 `seed`. 자동으로 지우지는 않음 | 요구(알림). 진한 키색 중에는 그림 색도 있어 자동 지움은 넣지 않음 | 고리 모양 덩어리 | 구현 · test_field_05_08.py |
| 92 | 동작을 한 페이지에 `pack --group-page` | 한 동작의 프레임을 모두 같은 페이지에. 한 페이지에 안 들어가는 동작만 나누고 WARN `group_split` | 선례 [S71] (폴더별로 페이지를 나눔. natjang은 동작끼리 한 페이지를 같이 씀) | 페이지보다 큰 동작, 동작 여럿 | 구현 · test_group_page.py |

### 0.7.0에서 더한 것 (2026-12-27, 칸을 옮겨 맞춘 시트 42장을 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 93 | 칸과 함께 옮겨진 별 | 잰 크기의 시트에서 별 자리 ±32px를 찾음. 48px 별 윤곽의 각 화소에서 세 색 모두 (흰색−바탕)×알파 기울기의 0.5~1.6배로 밝아지는 비율에서 반대로 어두워지는 비율을 뺌. 윤곽의 40% 이상이 그림 위이고, 비율 0.2 이상이며 두 번째 자리가 최고의 0.6배 이하(0.3 미만이면 0.45배 이하)일 때만. 흰 덧칠로는 나올 수 없이 어두운 화소가 별 안에 10%를 넘거나, 걷었을 때 어두운 윤곽이 −0.3보다 깊으면 버림. 1px 안에서 걷은 뒤 선이 가장 적은 자리를 고르되, 잰 자리가 1.02배 안이면 잰 자리. 잰 자리에 또렷한 별(점수 0.60 이상)이 있고 걷히면 그쪽이 먼저. 찾으면 WARN, `--trust-mark-spot`이면 그림 화소에서만 걷고, 가장자리의 가는 선은 주변이 고르고(8 이내) 차이가 16 이내일 때만 다듬음 | measured [S72]: 42장 중 36장 찾음(다른 11칸과 비교해 자리 확인). 별 없는 칸 462개 0건, 다른 그림을 잘라 만든 조각 1,783개 0건. 0.5·1.6·32·16·8은 잠정. 문턱은 같은 그림에 맞춰 정해 새 그림에서는 다를 수 있음. 별보다 큰 반짝임 그림은 별이 없는 시트에서 별로 볼 수 있음 | 별 없는 그림, 네모·원·십자 모양, 안이 검은 모양, 절반 진하기 모양, 가는 그림 조각, 별 두 개, 다른 곳의 별 모양, 잰 적 없는 크기, 옵션 없이 | 구현 · test_moved_star.py |

### 0.8.0에서 더한 것 (2026-12-27, 줄인 그림 138장을 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 94 | 줄인 그림의 별 | 제미나이 큰 출력(S53 크기 목록)과 가로세로 비가 2% 안이고 더 작은 그림에서, 48px 별(여백 96)과 96px 별(여백 64)의 비율 자리를 찾음. 진짜 출력 크기와 168px 미만은 제외. 별 윤곽의 색별 밝아짐이 모델의 0.6~3.5배이고, 색끼리 차이가 0.3 이하이고, 크기와 자리가 비율 자리에 맞아야 함. 찾으면 WARN. `--remove-mark`는 모양 0.95 이상이고 진하기가 별 하나(작은 별 0.25~0.43)일 때만 지움. `--trust-mark-spot`은 겹친 별과 큰 별까지 지우되, 별을 걷은 뒤 선이 늘지 않고 파이거나 남지 않아야 함. 지운 뒤 별이 남으면 `mark_left_over` | measured [S73]: 138장 모두 알림, `--trust-mark-spot`으로 136장 지움(남은 2장은 알림), `--remove-mark`로 57장. 별 없는 690장 0건. 그려 넣은 흰 모양 1,950장 중 `--remove-mark` 3건, `--trust-mark-spot` 38건 지움. 문턱은 같은 그림에 맞춰 정함 | 별 없는 그림, 네모·원·십자, 안이 검은 모양, 색 있는 모양, 진하게 그린 같은 모양, 크기·자리가 다른 모양, 겹친 별, 진짜 출력 크기 | 구현 · test_resized_star.py |

### 0.12.0에서 더한 것 (2026-12-27, 0.10.2가 별을 못 찾은 시트 6장을 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 95 | 다른 프레임과 비교해 찾는 별 조각 | 93번이 못 찾는 별(32px보다 멀리 옮겨졌거나 윤곽의 40%가 안 보임). 본 색 − 원래 색 = 알파×(255 − 원래 색)이므로[S74], 별이 있던 칸의 프레임을 가장 닮은 세 프레임의 중앙값과 겹쳐 맞춰 빼고[S75], 별 모양을 대고 미끄러뜨려 세기 (d·s)/(s·s)와 자리를 잼[S76]. 별 하나가 그 자리 차이의 85% 이상을 설명하고, 세기가 0.8~1.2이고, 색끼리 차이가 0.3 이하이고, 그림 위 화소가 16개 이상이고, 별 바로 밖(2~6px)에서 같이 밝아진 화소가 15% 이하이고, 크기가 다른 별이나 마름모·원·네모·십자·둥근 빛보다 잘 맞을 때만(1.01배까지 허용). 다른 칸에서도 같은 것이 나오면 시트가 그린 효과로 봄. 바깥 화소가 밝아졌는지는 별 흰색의 절반을 넘는지로 가름(두 경우의 가운데). 찾으면 WARN, `--trust-mark-spot`이나 조각에 닿는 `--mark-at`이면 그림 화소에서만 한 번 걷음. 앞의 검사가 이미 지운 별은 그대로 두고 더해서 지움(`also_removed`) | measured [S77]: 별 있는 실제 시트 14장 모두 찾음(이 중 8장은 59·93번과 같은 자리). 별 없는 실제 프레임 154개 0건. 별 없는 실제 프레임에 별을 넣어 보니 30화소 이상 보이는 540개 중 462개 찾음(자리 오차 1px 이내). 둥근 빛을 넣은 896개 0건, 마름모와 크기가 다른 별은 약 10%를 별로 봄. 문턱은 같은 14장에 맞춰 정해 다른 화풍에서는 다를 수 있음 | 별 없는 시트, 눈 깜박임, 팔·몸이 움직인 프레임, 온몸이 하얗게 번쩍인 프레임, 네모·원·십자·마름모, 둥근 빛, 절반·두 배 진하기, 작은 별, 금색·파랑·검정 별, 두 프레임에 그린 반짝임, 빈 칸, 한 칸만 있는 시트, 옵션 없이 | 구현 · test_sibling_star.py |

### 0.13.0에서 더한 것 (2026-12-27, PALDO015_v1 1152x864 시트 6장을 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 96 | 겹친 별이 잰 자리에서 벗어난 곳 (93번 비율로 못 읽음) | 93번의 윤곽 비율(0.5~1.6배)이 문턱 0.2 미만일 때, 잰 자리 ±32px을 색을 가중한 별 모양(S66)으로 다시 찾음. 잰 자리 자체에 걷어 낼 별 윤곽이 없고(있으면 59·93·81번 몫), 색 점수 0.60 이상(81번의 snap 값)이고, 별이 얹힐 수 있고(76번), 별 윤곽이 걷히며(62번), 걷어 낸 뒤 별 윤곽이 남지 않아야 함. 마지막은 보통 색 잔여(61번 0.25 이하)로 보고, 흰 천 같은 밝은 바탕에서는 색 일치 자체의 바닥이 0.30~0.46이라 색 잔여로 가를 수 없어 남은 윤곽 세기가 −0.3~0.45(72·73번 measured 값)인지로 봄. 찾으면 93번과 같이 WARN(`known_from: outline_search`, `score`는 색 점수)이고 `--trust-mark-spot`이나 그 자리를 가리키는 `--mark-at`이면 겹친 별을 두 번까지 걷음 | measured [S78]: 이 배치 6장 중 5장(별 하나, 윤곽 비율 0.29~0.71, 세기 0.65~1.06)은 93번이 찾음. 남은 1장(coastal_raker_walk)은 별이 두 번 겹쳐(세기 1.92) 윤곽 비율 0.115로 93번이 놓쳤고, 59·81번 길은 잰 자리에서 회색 0.596·윤곽 안 걷힘으로 놓침. 96번이 색 점수 0.847로 같은 자리(1008,717)를 찾아 두 번 걷어 깨끗해짐(걷은 뒤 세기 0.0, 회색 0.205). 별 없는 같은 시트의 다른 11칸에서 ±32px 색 일치 최대 0.584(0.60 미만), 별 없는 합성 0.51~0.58. 색 잔여는 11칸에서 0.30~0.46 | 별 없는 밝은 천, 그 자리의 원·네모·십자·절반 진하기 별 모양, 잰 자리에 별 윤곽이 보이는 별, 잰 적 없는 크기, 옵션 없이 | 구현 · test_cloth_star.py |

### 0.14.0에서 더한 것 (2026-12-27, PALDO012·013 1280x720 배경 28장과 PALDO014·015 frames 폴더를 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 97 | 잰 크기가 아닌 곳의 빈 자리 참고 | `--trust-mark-spot`이 잰 크기가 아닌 그림에서 할 수 있는 것은 `--remove-mark`와 같음. 별을 찾지 못했거나 점수가 0.60(snap) 미만이어 지우지 않았을 때만 `mark_spot_unknown`(참고, "따로 지우지 않았습니다")을 붙이고, 별을 찾아 지웠으면 붙이지 않음. 예전에는 지운 뒤에도 이 참고가 함께 붙어 같은 JSON이 지웠다고도 안 지웠다고도 말함. 새 문턱 없음 | 요구(보고가 한 일과 맞을 것) | 1280x720 배경의 별 있는 그림과 빈 그림, 흐려 약한 별이 남은 그림 | 구현 · test_field_014.py. 실전 PALDO012·013 배경 28장: 별을 지운 25장(mid 12·far 13)에서 참고가 사라지고, 빈 1장과 약해 남긴 2장(harbor mid)에는 그대로 붙음 |
| 98 | `--frames-png` 폴더끼리의 화소 배율 | `process --frames-png`가 쓴 프레임 파일은 옆의 `<이름>.frames.json`이 출력 칸 `ow`×`oh`를 적어 둠. 두 프레임 파일(또는 폴더)을 비교할 때 이 출력 칸이 같으면 화소 배율이 같다고 보고 크기 값(`head_scale`, `height_ratio`, `width_ratio`)을 냄. 칸에 맞춰 잘라 낸 파일 크기(1px 이상 다름)만 보던 예전에는 값이 비고 `compare_size_skipped`가 붙었음. 새 문턱 없음 | 요구(natjang이 적어 둔 칸 기록을 쓸 것) | 출력 칸이 같은 두 frames 폴더, 다른 폴더의 프레임 파일을 `--still`로, frames.json이 없는 파일들 | 구현 · test_compare.py. 실전 PALDO014·015 work/walk frames 폴더 12장끼리: 예전 값이 비던 9/12장이 채워지고, work 대비 walk 키 비율 1.045가 `--same-scale`을 준 값과 같음 |

### 0.16.0에서 더한 것 (2026-12-27, 《팔도 농장일기》 팔레트 아틀라스 PNG 11장과 실전 아틀라스 5장 · 《12번째 기사》 자산 폴더를 확인한 뒤)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 99 | 아틀라스를 줄일 때 좌표 반올림과 `gutter` | 좌표·`ox`/`oy`·`ow`/`oh`·페이지 크기 반올림은 .5를 위로 올림(half up). `gutter`는 `floor(gutter×실제 배율)`(페이지의 실제 가로·세로 배율 중 작은 것). 파이썬 `round()`(짝수 반올림)로는 0.5배에서 2px 여백 양쪽 경계가 같은 화소로 붙어(`171×0.5=85.5→86`, `173×0.5=86.5→86`) `pack --check`가 gutter_violation으로 실패했음. 실측 [S80]: 실전 아틀라스 5장(1432×1294·1863×865·1615×1020·1366×1182·1723×893, gutter 2) × 배율 0.9~0.3 중 0.5배에서 3장이 106·27·2곳(135곳) 위반 → 수정 후 모두 pass, 최소 간격=주장한 gutter | 요구(같은 반올림으로 간격이 유지될 것) | 0.5px 경계에 걸린 두 상자, 0.5배로 줄인 팩 아틀라스 | 구현 · test_a_half_scale_keeps_the_gutter_between_boxes. 실전 5장 × 0.5·0.6·0.75·0.9·0.3 모두 `pack --check` pass |
| 100 | 팔레트 PNG의 WebP 인코딩과 커진 결과 경고 | 팔레트 PNG(IHDR 색 유형 3)는 배율 1.0이거나 `--resample nearest`(색이 섞이지 않음)면 무손실 WebP(`exact`)로 씀 → `items[].lossless: true`, 화소 그대로. 그 밖(팔레트 아님·lanczos로 색이 섞임)은 q85 손실. 그래도 출력이 원본보다 크면 파일마다 `optimize_grew`(경고, `value`=커진 바이트, `metrics.grew`), 글자 출력은 커진 만큼을 `(+12.3%)`로 표시(예전에는 `--12.3%`). 실측 [S80]: 팔레트 PNG 11장 407,947~847,716 B을 `--convert-png`로 바꾸면 q85는 1~78% 커졌고(합계 +4.5%) 무손실 WebP는 9~18% 작아짐(합계 -6.1%, 화소 차이 0) | 요구 | 팔레트 PNG 1장 + 16×16 RGBA PNG(97→106 B) | 구현 · test_palette_png_is_written_as_exact_lossless_webp_smaller_than_the_png, test_an_output_bigger_than_its_input_warns_and_is_not_printed_as_double_minus |
| 101 | `optimize` 입력이 아틀라스 폴더·페이지 그림일 때 | 폴더 안에 natjang atlas manifest가 하나면 그 manifest로 아틀라스처럼 처리(좌표를 함께 고침), 둘 이상이면 `several_atlases`(오류), manifest에 적힌 페이지 그림 하나만 주면 `atlas_page`(오류, 그 manifest를 주라고 안내). 예전에는 페이지들을 낱장 그림으로 줄여 manifest를 안 고쳤음 — 실전 5장을 0.5배로 줄인 뒤 manifest와 어긋나 `pack --check` 불가 | 요구 | manifest 5개가 든 폴더, 아틀라스 페이지 1장 | 구현 · test_an_atlas_folder_goes_through_its_manifest_and_a_page_needs_it, test_a_folder_with_several_atlases_asks_for_one |
| 102 | `optimize`의 JPEG 입력 | `.jpg`·`.jpeg`는 다시 쓰지 않고 `optimize_skipped`(참고, `skipped[].reason: jpeg`)로 알림. optimize의 출력은 PNG(원래 PNG이고 `--convert-png` 없음) 아니면 WebP인데, 예전에는 JPEG를 WebP 바이트로 인코딩해 `.jpg` 이름으로 저장하고 `format: jpg`·`converted: false`로 보고했음 | 요구 | 64×64 JPEG 1장 | 구현 · test_jpeg_is_skipped_not_written_as_webp_under_a_jpg_name |

### 0.17.0에서 더한 것 (2026-12-28, 사용자 지시)

| # | 검사 | 기준과 결과 | 등급 | 일부러 틀린 예 | 구현 상태 |
|---|---|---|---|---|---|
| 103 | `pack --keep-bounds` (무트림 패킹) | 기본 동작(alpha>0로 잘라 `ox`/`oy`에 자리를 적음)은 그대로. `--keep-bounds`를 주면 자르지 않고 원본 캔버스 크기 그대로 패킹: 투명 여백이 스프라이트 사각형 안에 남고 manifest는 `w=ow`, `h=oh`, `ox=oy=0`, 기준점은 캔버스 아래 가운데(`ax=ow/2`, `by=oh`, 자른 패킹의 (`ox`+`ax`, `oy`+`by`)와 같은 자리). `이름_anim_Nf.png` 띠는 칸(폭 step×원본 높이)을 그대로 유지. `frames.json` 입력은 잘라 둔 프레임을 `ow`×`oh` 칸에 되돌려 놓고 `ax`/`by`·`regions`를 그만큼 옮김(칸 밖이면 `bad_frames_json`). 결과는 `pack --check` 통과, `--check`와 함께 주면 사용 오류 | 요구(사용자 지시: DOM/SVG 아틀라스에서 여백·`contain` 정렬을 별도 복원 없이 쓰기) | 투명 여백이 있는 두 스프라이트(기본은 20×30으로 잘림, `--keep-bounds`는 64×48 그대로), 높이가 다른 띠 프레임 4장, `ox=35, oy=50`으로 잘린 `frames.json`, 칸 밖으로 나가는 프레임 | 구현 · test_keep_bounds_keeps_the_canvas_where_the_default_trims_it, test_keep_bounds_strip_frames_keep_their_step_and_height, test_keep_bounds_puts_frames_json_back_into_its_cell, test_keep_bounds_refuses_a_frames_json_crop_outside_its_cell, test_keep_bounds_is_refused_with_check |
| 104 | `pack`의 손실 WebP 입력 안내 | `pack`은 PNG·무손실 WebP만 받고, 손실 WebP(VP8)·JPEG는 이름이 아니라 내용으로 가려 `lossy_input` 오류로 거절한다는 점과 손실 WebP 소스를 PNG와 섞을 때 먼저 PNG로 디코딩해 스테이징한 뒤 `--lossless`로 묶는 예시를 README·AGENTS 안내에 명시. 동작 변경 없음 | 요구(사용자 지시) | q80 손실 WebP를 섞은 폴더, `.jpg`를 `.png`로 바꾼 파일 | 구현 · test_lossy_animated_and_other_inputs_are_refused (문서) |

## 만들기 전에 직접 잰 것 (합성 도형)

표의 [M번호]가 가리키는 값입니다.

- M1 옵션 오타: argparse, click 모두 종료 코드 2.
- M2 1px 대각선 12px: SciPy 기본 12조각, 8-연결 1조각.
- M3 알파 0인데 RGB≠0: 손실 q85 7.4%, 무손실+`exact` 0%.
- M4 가장자리 번짐(q85): 오차 3.49 → 3.41. 효과가 시트마다 달랐습니다.
- M5 정상 걷기의 변화율: 칸 전체 2.3%·1.4%, 캐릭터 영역 24.9%·16.8%.
- M6 2배 축소의 무게중심 이동 0.0028px.
- M7 Pillow 리사이즈만으로도 알파 0인데 RGB≠0인 화소가 생길 수 있습니다.
- M8 프리멀티플라이 두 번은 숨은 색 비교로 못 잡고, 기준 리사이즈 비교로 잡습니다(색 차이 최대 106).
- M9 다리 색이 같으면 정상 왼발↔오른발의 정렬 후 차이가 0.0%.
- M10 GIF: 125ms 4프레임(3장 동일) → 2프레임.

## 출처

- S1 https://blog.google/innovation-and-ai/models-and-research/gemini-models/nano-banana-3/
- S2 https://aistudio.google.com/docs/image-generation
- S3 https://docs.python.org/3/library/argparse.html
- S4 https://click.palletsprojects.com/exceptions/
- S5 https://pillow.readthedocs.io/en/latest/handbook/image-file-formats.html
- S6 https://github.com/0x0funky/agent-sprite-forge
- S7 https://raw.githubusercontent.com/0x0funky/agent-sprite-forge/main/skills/generate2dsprite/SKILL.md
- S8 https://raw.githubusercontent.com/0x0funky/agent-sprite-forge/main/skills/generate2dsprite/references/modes.md
- S9 https://raw.githubusercontent.com/0x0funky/agent-sprite-forge/main/docs/known-limitations.md
- S10 https://raw.githubusercontent.com/0x0funky/agent-sprite-forge/main/skills/generate2dsprite/scripts/generate2dsprite.py
- S11 https://graphics.pixar.com/library/Compositing/paper.pdf
- S12 https://www.alvyray.com/Memos/CG/Microsoft/7_alpha.pdf
- S13 https://pillow.readthedocs.io/en/stable/_modules/PIL/Image.html
- S14 https://raw.githubusercontent.com/aldegad/sprite-gen/main/docs/architecture.md
- S15 https://docs.scipy.org/doc/scipy/reference/generated/scipy.ndimage.label.html
- S16 https://raw.githubusercontent.com/0x0funky/agent-sprite-forge/main/skills/generate2dsprite/scripts/sheet_qc.py
- S17 S7과 같은 문서
- S18 https://en.wikipedia.org/wiki/Walk_cycle
- S19 https://developers.google.com/speed/webp/faq
- S20 https://developer.mozilla.org/en-US/docs/WebGL/WebGL_best_practices
- S21 https://web3dsurvey.com/webgl/parameters/MAX_TEXTURE_SIZE
- S22 https://developer.android.com/topic/performance/graphics/load-bitmap
- S23 https://ai.google.dev/gemini-api/docs/generate-content/image-generation
- S24 https://www.codeandweb.com/texturepacker/knowledgebase/sprite-extrude
- S25 https://github.com/allenk/GeminiWatermarkTool
- S26 https://support.google.com/gemini/answer/17405358?hl=en
- S27 https://clig.dev/
- S28 https://www.alvyray.com/Papers/CG/blusig96.pdf
- S29 https://github.com/SubhadipGitHub/Lift-Load/pull/8
- S30 https://raw.githubusercontent.com/aldegad/sprite-gen/main/docs/chroma-alpha.md
- S31 https://iquilezles.org/articles/premultipliedalpha
- S32 https://threadbare-docs.readthedocs.io/en/latest/visual_style/perspective/
- S33 https://roboticape.com/2026/03/07/generating-game-sprites-with-gemini-image-generation-nano-banana-pro-lessons-learned/
- S34 https://mgdk.sourceforge.net/doc/mgdk/M8Sprite.html , https://lumenlorepixels.itch.io/top-down-prototype-character-template
- S35 https://www.codeandweb.com/texturepacker/documentation/custom-exporter , https://unpkg.com/pixi.js@8.3.3/lib/spritesheet/Spritesheet.d.ts
- S36 https://docs.phaser.io/phaser/concepts/animations
- S37 https://www.sprite-ai.art/blog/sprite-animation-frames
- S38 https://anthropic.com/engineering/writing-tools-for-agents
- S39 https://agents.md/
- S40 https://policies.google.com/terms?hl=ko&gl=KR
- S41 https://policies.google.com/terms/generative-ai/use-policy
- S42 https://m.korea.kr/news/reporterView.do?newsId=148959404
- S43 https://www.fnnews.com/news/202609151857153772
- S44 https://partner.steamgames.com/doc/gettingstarted/contentsurvey
- S45 https://allenkuo.medium.com/removing-gemini-ai-watermarks-a-deep-dive-into-reverse-alpha-blending-bbbd83af2a3f
- S46 https://dev.to/alanwest/how-to-stop-getting-garbage-sprite-sheets-from-ai-image-generators-3pli
- S47 https://pillow.readthedocs.io/en/stable/_sources/handbook/security.rst.txt
- S48 https://docs.python.org/3/_sources/library/zipfile.rst.txt
- S49 https://pillow.readthedocs.io/en/stable/_sources/reference/Image.rst.txt
- S50 https://w3.org/TR/PNG/
- S51 https://raw.githubusercontent.com/0x0funky/agent-sprite-forge/main/skills/generate2dsprite/references/processing.md
- S52 https://raw.githubusercontent.com/aldegad/sprite-gen/main/sprite_gen/frames/extract.py
- S53 https://github.com/GargantuaX/gemini-watermark-remover/blob/main/src/core/geminiSizeCatalog.js
- S54 http://isp-utb.github.io/seminario/papers/Pattern_Recognition_Pertuz_2013.pdf (Pertuz, Puig, Garcia, 2013)
- S55 https://github.com/GargantuaX/gemini-watermark-remover/releases (v1.0.41, v1.0.42, v1.0.46, v1.0.47)
- S56 https://natron.readthedocs.io/en/rb-2.5/plugins/net.sf.openfx.Despill.html
- S57 https://docs.gl/es3/glGet (GL_MAX_TEXTURE_SIZE: "The value must be at least 2048")
- S58 https://libgdx.com/wiki/tools/texture-packer (paddingX, paddingY 기본 2)
- S59 https://c2pa.org/specifications/specifications/2.0/specs/C2PA_Specification.html (Content Credentials, data hash)
- S60 natjang 실측: 실제 제미나이 출력 18장(저장소에 없음), 2026-12-26. 별 지우기와 판정 비교는 16장, 약한 일치는 18장
- S61 https://github.com/GargantuaX/gemini-watermark-remover/blob/main/src/core/multiPassRemoval.js
- S62 https://www.alvyray.com/Papers/CG/blusig96.pdf (Smith, Blinn, "Blue Screen Matting", 1996. Vlahos 색차 매트)
- S63 https://app.unpkg.com/pixi.js@8.17.1/files/lib/spritesheet/Spritesheet.d.ts (frame {x,y,w,h}, rotated)
- S64 https://mintlify.com/aseprite/aseprite/features/sprite-sheets (JSON Hash·Array의 frame)
- S65 http://en.esotericsoftware.com/spine-images (파츠마다 그림 파일, 위치 JSON)
- S66 https://public.lanl.gov/jt/Papers/spie-6565-02.pdf (Theiler, Foy, Fraser, "Beyond the Adaptive Matched Filter", 2007. 식 8: 가중치 ∝ K⁻¹b)
- S67 https://github.com/allenk/GeminiWatermarkTool/blob/main/src/cli/cli_app.cpp (`--region x,y,w,h`, `--snap`)
- S68 natjang 실측: 실제 제미나이 출력 20장(저장소에 없음)과 별 없는 합성 무늬 400장, 2026-12-26
- S69 https://github.com/allenk/GeminiWatermarkTool/blob/main/src/core/watermark_engine.cpp (공간 상관 0.5, 윤곽 상관 0.3)
- S70 natjang 실측: 실제 제미나이 출력(저장소에 없음), 2026-12-27
- S73 natjang 실측: 큰 출력을 줄인 그림 138장(저장소에 없음), 2026-12-27
- S71 https://libgdx.com/wiki/tools/texture-packer (같은 폴더의 그림은 같은 페이지 묶음)
- S72 natjang 실측: 다운로드 뒤 칸을 다시 자르고 옮긴 1152x864 시트 42장, 원본 시트 20여 장(저장소에 없음), 2026-12-27
- S74 https://openaccess.thecvf.com/content_cvpr_2017/papers/Dekel_On_the_Effectiveness_CVPR_2017_paper.pdf (Dekel, Rubinstein, Liu, Freeman, "On the Effectiveness of Visible Watermarks", 2017. J = αW + (1−α)I, 여러 그림을 서로 비교)
- S75 https://scispace.com/pdf/image-change-detection-algorithms-a-systematic-survey-12jm18l0hn.pdf (Radke, Andra, Al-Kofahi, Roysam, 2005. 겹쳐 맞춘 뒤 빼기, 화소가 아니라 덩어리로 판단)
- S76 https://arxiv.org/pdf/2107.09378 (Vio, Andreani, "Everything you always wanted to know about matched filters", 2021. 식 27 세기, 식 37 자리)
- S77 natjang 실측: 칸을 다시 맞춘 1152x864 시트 14장(별 있는 프레임 14개, 별 없는 프레임 154개, 저장소에 없음), 2026-12-27
- S78 natjang 실측: PALDO015_v1 1152x864 시트 6장(별 6개, 이 중 1장은 두 번 겹침; 별 없는 칸 11개), 2026-12-27
- S79 natjang 실측: PALDO012_v1·013_v1 배경 그림 28장(1280x720, 별 있는 것 27장·빈 것 1장, 저장소에 없음)과 PALDO014_v1·015_v1을 process --frames-png로 처리한 frames 폴더, 2026-12-27
- S80 natjang 실측: 《팔도 농장일기》 팔레트 아틀라스 PNG 11장(`mini-apps/cog-garden/assets/atlas_01`…`atlas_14.png`, 407,947~847,716 B)와 natjang `pack` manifest가 있는 아틀라스 페이지 5장(`atlas_paldo_b9_player` 1432×1294·`farm` 1863×865, `tmp/paldo_015_deploy/atlas`의 `npc_a` 1615×1020·`npc_b` 1366×1182·`npc_c` 1723×893), 2026-12-27. 원본은 저장소 밖 작업 사본에서만 다룸
