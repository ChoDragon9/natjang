# natjang 사용 안내 (AI 에이전트용)

AI가 만든 스프라이트 시트(주로 제미나이 생성 원본)를 검수해 종료 코드로 알려 줍니다. 이어서 배경을 빼고, 정렬해 WebP 시트와
`manifest.json`을 만듭니다.
네트워크를 쓰지 않고, 입력 파일은 바꾸지 않습니다.

## 명령

```sh
natjang inspect sheet.png --json                      # 검수만
natjang inspect sheet.png --out-dir qa --json         # strip.png, GIF까지
natjang process sheets.zip --out-dir out --json       # 후처리와 패킹
natjang process sheet.png --out-dir out --grid 4x4 --directions S,W,E,N --lossless
natjang manifest out --json                           # manifest.json 재생성·검증
natjang process sheet.png --out-dir out --frames-png --keyed-png --json
natjang process parts/ --out-dir out --parts --max-files 500 --json   # 파츠: 배경 지운 PNG만
natjang process atlas.png --out-dir out --rects parts.json --json      # 위치 목록대로 자르기
natjang assemble out/atlas.parts.json --out new.png --json             # 원래 자리에 다시 붙이기
natjang pack out --out atlas/atlas.webp --json        # 아틀라스 + atlas.json
natjang pack sprites/ --out atlas/atlas.webp --keep-bounds --json   # 자르지 않고 원본 캔버스 그대로 (ox/oy=0)
natjang pack --check atlas/atlas.json --json          # 쓰지 않고 검사
natjang preview atlas/atlas.webp --manifest atlas/atlas.json --out qa/p.png --zoom-edges --json
natjang compare atlas/atlas.json --out qa/c.png --json    # 1프레임 그림과 동작을 나란히 (판정 없음)
natjang optimize atlas/atlas.json --out small --max-display-px 80 --json   # 화면 표시 크기로 줄이고 WebP q85로
```

## 배경 제거 옵션

- 그림에 둘러싸인 배경색은 지우고 `holes_removed`(참고)로 알립니다. `items[].holes_removed.boxes` 자리를 원본과 비교하세요.
  팔 사이 틈이면 맞습니다. 보석·잎 같은 그림이면 `--mask-override`의 `protect_boxes`나 `--key-mode floodfill`을 씁니다.
  `distance`는 배경색과의 거리입니다. 0에 가까우면 배경일 가능성이 크지만 단정하지 마세요.
- `holes_kept`(참고)는 둘러싸인 배경색이 남았다는 뜻입니다. 틈이면 `extra_seeds`로 지우거나 `--hole-min-px`를 낮춥니다.
- `--mask-override 파일.json`: `{"protect_boxes":[[x,y,w,h]],"remove_boxes":[[x,y,w,h]],"extra_seeds":[[x,y]]}`, 원본 화소
  좌표입니다. 입력이 여러 개면 `{"files":{"이름.png":{...}}}`.
- `protect_boxes`는 상자 안 화소를 모두 그대로 둡니다. 배경까지 불투명하게 남으니 그림 안쪽에만 치세요. 바깥 배경이 들어가면
  `backdrop_in_protect_box`(참고)로 화소 수를 알립니다.
- `extra_seeds`는 그 화소와 비슷한 색(RGB 거리 48)으로 이어진 곳을 지웁니다. 씨앗 화소나 둘레(5x5 중앙값)가 배경색을 띠면 배경색을 띤 이웃만 지웁니다.
  약하게만 띠면 `seed_not_held`, 거의 못 지우면 `seed_took_little` 참고가 붙습니다.
  `items[].mask_override.seeds[]`에서 씨앗마다 `removed_px`(지운 화소), `spared_px`(색은 비슷하지만 배경색이 아니거나 그 너머라
  남긴 화소), `key_coloured`를 보세요. 초록·마젠타 배경에서 `key_coloured: false`인 씨앗이 화소를 지우면 `seed_on_art`(경고)가 붙습니다. 씨앗으로 지운 양은 `holes_removed`에
  들어가지 않고 `metrics.seeded_px`에 따로 있습니다.
- `holes_removed`, `holes_kept`, `key_leftover`의 `boxes[]`는 `box`가 원본 화소, `out`이 결과 시트(`.webp`, `strip.png`) 화소입니다.
  `out`이 비면 결과에 그 자리가 없는 것입니다. 큰 것부터 20곳만 적으니 전부 필요하면 `--all-boxes`를 주세요.
- `--hole-threshold`(1~48), `--hole-min-px`: 갇힌 곳을 지우는 조건. `--despill strong`은 가장자리의 노랑·연두가 탁해질 수
  있고, `off`는 색이 남습니다. 초록 배경 그림에 가장자리 초록 테가 보이면 `strong`을 써 보세요.
- `key_leftover`(참고)는 진한 배경색이 불투명하게 남은 자리입니다(`items[].key_leftover.boxes`). 그림 색일 수 있으니 먼저 보고,
  남은 배경이면 `--clean-gaps`(진한 키색 화소를 모두 바꿉니다. 그늘진 배경은 반투명하게 남으니 완전히 비우려면 그 자리에 `extra_seeds`), 연기·빛·그물이면 `--mask-override`의 `"unmix_boxes":[[x,y,w,h]]`를 씁니다. 둘 다 색은 추정값이고
  선명한 초록·마젠타 그림이 비칠 수 있으니 사용자가 원할 때만 쓰고 결과를 `strip.png`로 확인하세요.
- `chroma_fringe` 0은 테가 없다는 뜻이 아닙니다(디스필이 고친 맨 바깥 1화소만 봅니다). `chroma_fringe_band`는 가장자리 6화소의
  값이며 판정하지 않습니다. 그 색의 그림이면 정상인데도 큽니다. 배경 지운 PNG를 확대해서 확인하세요.
- `--erode-edge N`(1~8)은 윤곽을 N화소 깎습니다. 가는 선·끈·반짝이가 사라질 수 있으니 사용자가 원할 때만 쓰고
  `items[].edge_eroded.pieces_lost`를 알리세요. 빈 화소 둘레만 깎고, `protect_boxes` 안은 깎지 않습니다.
- 알파 16 이상의 반투명은 그대로 둡니다. 15 이하뿐인 프레임은 빈 칸이 되고 `faint_frame_dropped`로 경고합니다.
  초록·마젠타 배경 위의 반투명 이펙트는 기본으로 불투명하게 남습니다. 투명 PNG로 받는 것이 정확합니다.

## 프레임, 아틀라스

- `--baseline-align bottom|row|center|sheet`: 생략하면 `--motion`을 따릅니다. `sheet`는 시트 전체가 한 기준선이라 행을 넘어 이어지는 점프가 끊기지 않습니다(`--motion other --baseline-align sheet`). `center`는 발 없는 이펙트용이며 이때 ax/by는 그림 중심입니다.
- `--min-cc-px N`은 작은 조각을 지웁니다(기본 끔). 반짝이 같은 이펙트도 지워지니 사용자가 원할 때만 쓰세요.
- 배경 지운 PNG만 필요하면 `--keyed-png-only`를 쓰세요(검사는 그대로, 다른 파일 없음). `--force`여도 이전 시트는 그대로 둡니다. 이전 `_keyed.png`를 다시 쓰지 못하면 `stale_output`이 붙으니 그 파일을 쓰지 마세요.
- `--keyed-png`는 원본 크기, `--frames-png`는 출력 칸 크기로 줄인 뒤 자른 PNG입니다.
- `pack`의 입력은 `process --frames-png` 폴더(또는 `*.frames.json`)나 PNG·무손실 WebP입니다. `이름_anim_4f.png`는 가로
  4장으로 나눕니다(기준점은 그림 아래 가운데, fps 8은 `fps_default`). 페이지가 여러 장이면 `outputs[]`를 읽으세요.
  손실 WebP(VP8)·JPEG는 `lossy_input` 오류로 거절합니다 — PNG로 디코딩해 한 폴더에 스테이징한 뒤 `--lossless`로 묶으세요(README의 예시).
  `process --lossless`·`--frames-png` 출력은 그대로 넣을 수 있습니다.
- `atlas.json`과 `*.frames.json`의 `ow`,`oh`는 자르기 전 출력 칸 크기, `ox`,`oy`는 자른 그림이 그 칸에서 시작하는 자리입니다.
  `ow`x`oh` 빈 칸의 (`ox`,`oy`)에 붙이면 자르기 전 칸이 됩니다. 칸 기준 기준점은 (`ox`+`ax`, `oy`+`by`)입니다. 자르지 않은
  칸 그대로가 필요하면 `process`가 쓴 `.webp` 시트를 쓰세요.
- `pack --keep-bounds`는 alpha>0로 자르지 않고 원본 캔버스 크기 그대로 묶습니다(투명 여백을 스프라이트 사각형에 포함). manifest는
  `w=ow`, `h=oh`, `ox=oy=0`, 기준점은 캔버스 아래 가운데(`ax=ow/2`, `by=oh`)입니다. `frames.json` 입력은 각 프레임을 `ow`x`oh`
  칸에 되돌려 놓고 `ax`/`by`·`regions`를 그만큼 옮깁니다(칸 밖이면 `bad_frames_json`). DOM/SVG 아틀라스에서 여백·`contain`
  정렬을 복원 없이 바로 그리려는 사용자가 요청할 때 씁니다. `--check`와는 함께 못 씁니다.
- `pack --rename-map 이름.json`: `{"시트/row0/0":"새 이름"}`. 동작 이름은 그대로이고 동작의 `frames`에는 새 이름이 들어갑니다.
- `preview --zoom-edges`는 24곳까지입니다(`zoom_partial`). `--focus 이름`(스프라이트나 동작, 여러 번 가능)으로 고르거나
  `--all-zooms`로 모두 그리세요. 그물 같은 좁은 틈을 확인할 때는 24곳만 보고 끝내지 마세요.
- `pack`의 기본 페이지는 4096px이고 2048px를 넘으면 `texture_over_2048` 경고입니다. 손실 WebP는 투명 화소의 RGB가 0이 아닐 수
  있습니다. 0이어야 하면 `--lossless`를 쓰세요. 파일을 옮기거나 manifest를 고친 뒤에는 `pack --check`를 돌리세요. `atlas_changed`는 pack 뒤에 페이지 파일이 바뀌었다는 뜻입니다.
- `--max-bytes`, `--min-cc-px`, `--fade-warn`의 기준은 임의로 정하지 말고 사용자에게 받으세요.

- 격자는 생략하면 추정합니다. 알고 있으면 반드시 `--grid 열x행`으로 주세요.
- 걷기 시트가 "중립, 왼발, 중립, 오른발" 순서면 `--cadence neutral`을 주세요.
- 뼈대용 파츠 시트·조각 그림은 `--parts`로 넣으세요. 격자·프레임 검사를 끄고 배경 제거와 별 마크만 봅니다(`parts_checks_off`).
  이때 pass는 그 둘만 뜻하니 그렇게 알리세요. 애니메이션 프레임 시트의 경고를 없애려고 쓰지 마세요.
- 파츠 위치 목록이 있으면 `--rects 목록.json`을 주세요. 목록이 없으면 지어내지 말고 사용자에게 달라고 하세요. `part_cut`,
  `art_outside_parts`, `empty_part`는 목록이 시트와 맞지 않는다는 뜻이니 `value`의 이름과 상자를 보여 주세요.
  고친 파츠는 크기를 바꾸지 말고 저장한 뒤 `natjang assemble`로 다시 붙입니다. `parts_conflict`가 나오면 겹친 곳에서 한쪽
  수정이 덮인 것이니 사용자에게 알리세요.
- `--parts` 없이 `several_figures`가 나오면 `items[].several_figures[].boxes`(원본 화소)로 어떤 덩어리인지 보고 격자부터 확인하고, 파츠 시트라면 결과를 쓰지 말고 `--parts`로 다시 돌리세요.
  떨어진 무기·이펙트가 있는 정상 프레임도 이 경고를 받으니 `strip.png`로 가르세요. 경고가 없다고 파츠 시트가 아닌 것은 아닙니다.
- `key_mismatch`는 `--key`가 실제 배경과 달라 배경이 지워지지 않았다는 뜻입니다. `--key`를 빼고 다시 실행하세요. 같이 나온 다른 경고는 믿지 마세요.
- `anchor_x_ignored`는 지금 정렬에서 `--anchor-x`가 쓰이지 않는다는 뜻입니다. `--baseline-align bottom`을 함께 주거나 빼세요.
- `manifest_sheet_dropped`는 전에 manifest에 있던 시트가 `*.meta.json` 이 없어 빠졌다는 뜻입니다. 사용자에게 알리세요. 그 시트를 다시 만들거나 그림 파일을 지울 때까지 계속 나옵니다.\n- `key_cut_with_clear_pixels`는 투명한 곳이 있는 입력에서 키색을 지웠다는 뜻입니다. `strip.png`에서 빠진 곳을 확인하세요.
- `key_colour_kept`는 투명 입력의 초록·마젠타를 그림으로 보고 남겼다는 뜻입니다. 배경이 맞을 때만 `--key`를 주세요.
- `rows.*.colour_l1_to_median`은 열 번호(0부터)별로, 그 행의 중앙값 색 분포와의 차이(0~2)입니다. 빈 칸과 불투명
  화소(알파 128 이상)가 없는 프레임은 빠지고, 남는 프레임이 3장 미만이거나 프레임끼리 겹치는 색이 없으면 값이 없습니다. 문턱이 없어 판정하지 않습니다. 몇 프레임만 눈에 띄게 크면 `strip.png`에서
  다른 인물이 섞였는지 확인하세요. 큰 이펙트나 작은 명암 변화로도
  다른 인물만큼 커집니다. 행의 절반 이상이 다른 인물이면 값이 비슷하거나 정상 프레임이 커지니, 큰 쪽이 틀린 쪽이라고
  단정하지 마세요. 값이 고르다고 같은 인물이라는 뜻은 아닙니다:
  옷 색이 같거나, 행 전체가 다른 인물이면 갈리지 않을 수 있습니다.
- `rows.*.sharpness_to_median`은 열 번호(0부터)별 선명도를 그 행의 중앙값으로 나눈 값입니다. 문턱이 없어 기본으로는
  판정하지 않습니다. 사용자가 기준을 주면 `--fade-warn N`으로 N 미만을 경고합니다. 기준을 임의로 만들지 마세요. 모든
  프레임이 똑같이 흐리면 값이 고릅니다. 절반보다 많이 흐리면 경고가 없으니, 1보다 훨씬 큰 장이 있으면 나머지를 `strip.png`로
  확인하세요. `fade_unjudged`에 적힌 열은 재지 못한 것입니다(통과가 아닙니다). 칸마다 방향이 다른 시트(8방향 한 줄 등)는 `--motion turn`을 주세요. 흐림을 비교하지
  않습니다(정말 흐린 장도 경고하지 않으니 `strip.png`를 보세요). 발 접지선 맞춤도 `other`처럼 하지 않습니다. 이펙트가 있는 프레임이 섞이면 이펙트 없는 프레임이 낮게 나올 수 있습니다.
- `mark_too_dark`(참고)는 별 마크 경고 자리가 별이 있기에는 어둡고 걷어 낼 윤곽도 없다는 뜻입니다. 그림을 잘못 본 것일 가능성이 크니 그 자리를
  사용자에게 보여 주세요. 이런 자리는 `--remove-mark`로도 지우지 않습니다.
- `mark_possible`(참고)은 별이 놓이는 자리에 약한 윤곽이 있다는 뜻입니다. 그 자리를 확대해 사용자에게 보여 주세요.
- `--trust-mark-spot`은 사용자가 "손대지 않은 제미나이 원본"(또는 그 칸을 옮겨 맞춘 시트)이라고 말했을 때만 씁니다. 1248x832·1152x864·1344x756에서
  그 자리의 별을 점수와 무관하게 지웁니다. 별이 없는 파일에 주면 드물게 어두운 자국이 생깁니다.
- `value.known_from`이 `outline_search`인 `gemini_mark`·`gemini_mark_removed`는 별이 원래 자리에서 `moved_by`만큼 옮겨진 곳에
  있다는 뜻입니다. 지웠어도 strip.png에서 그 자리를 확인하세요. 별이 두 번 겹쳐 윤곽 비율로는 못 읽으면 색 가중 별 모양으로
  찾으며, 이때 `score`는 색 점수(0.60 이상)이고 `passes`는 걷어 낸 별의 수(겹친 별이면 2)입니다.
- `known_from`이 `other_frames`면 같은 시트의 다른 프레임과 비교해 찾은 별 조각입니다. `against_frames`의 `strength`는 별 하나를
  1로 본 진하기, `visible_px`는 그림에 걸친 화소 수입니다. `moved_by`는 원래 자리에서 옮겨진 거리입니다. 아주 작은 조각도 있으니
  `box`를 확대해 보여 주세요. 제미나이 출력이라고 사용자가 말했을 때만 `--trust-mark-spot`으로 지웁니다.
- 색까지 봐서 찾은 `mark_possible`(밝은 바탕의 별)은 `next_action`의 `--mark-at` 값을 씁니다. 먼저 그 자리를 확대해
  사용자에게 별인지 확인받으세요.
- `value.known_from`이 `resized_spot`이면 큰 출력을 줄인 그림의 별입니다. 제미나이 출력을 줄인 것이라고 사용자가 말했을 때만
  `--trust-mark-spot`으로 지웁니다. 지운 자리는 확대해 확인하고, `mark_left_over`가 있으면 별이 남은 것입니다.
- 줄이거나 잘라 낸 그림에서 별이 눈에 보이면 `--mark-at X,Y,크기`를 씁니다. 옅은 빛·반짝이 그림에는 쓰지 마세요.
  `mark_at_empty`(경고)면 그 자리에서 걷어 낼 별을 찾지 못했거나 상자가 그림 밖이라는 뜻입니다. 별은 남아 있을 수 있습니다.
- `gemini_mark_removed`가 참고(note)면 지운 흔적이 이상하지 않다는 뜻입니다(`--trust-mark-spot`이나 파일 기록일 때만). 경고면 그 자리를 확대해 보세요.
- `mark_spot_empty`의 `value.reason`이 `too_dark`면 별이 없다고 보면 됩니다.
- `mark_spot_unknown`(참고)은 잰 크기가 아닌 그림에서 `--trust-mark-spot`이 별을 찾지 못했거나 점수가 0.60 미만이어 따로 지우지 않았다는 뜻입니다. 별을 찾아 지웠으면 붙지 않습니다.
- 아이콘·타일 한 장은 `--single`을 주세요. 시트에는 쓰지 마세요(격자가 틀려도 경고하지 않습니다). `--single --key transparent`는
  배경을 안 뺀 그림에도 쓰지 마세요(가장자리에서 잘려도 참고로만 알립니다).
- `key_leftover` 상자의 `seed`는 `extra_seeds`에 넣을 좌표입니다. 그림 색인지 먼저 확인하세요.
- `pack --group-page`는 한 동작을 한 페이지에 둡니다. 페이지보다 큰 동작은 나누고 `group_split`으로 경고합니다.
- 배경 그림 한 장은 `process 그림.png --parts --keyed-png-only`(키색이 없으면 `--key transparent`)로 다룹니다.
- `--clean-gaps` 뒤 `key_leftover_soft`(참고)는 옅은 키색이 남은 자리입니다. 그림 색일 수 있으니 상자를 보고 배경인 곳만
  `extra_seeds`로 지우세요.
- 폴더·zip은 200개까지입니다. `too_many_files`면 `--max-files N`을 주세요.
- `mark_on_small_image`(참고)는 짧은 변이 168px 미만인 그림에서 별 모양이 보였지만 판정하지 않았다는 뜻입니다.
- `downscaled`(참고)가 있으면 원본에서 잰 좌표는 결과에 맞지 않습니다.
- 대기는 `--motion idle`, 공격처럼 몸이 앞으로 나가는 동작은 `--motion attack`, 열마다 방향이 다른 시트는 `--motion turn`입니다.
- 행이 8개면 방향은 S,SW,W,NW,N,NE,E,SE이고, 다르면 `--directions`로 알려 주세요.

## 1프레임 그림과 동작 비교

사용자가 "동작이 원래 그림과 너무 다른지" 물으면 `compare`를 쓰고, **`--out` 그림을 직접 보고 판단하세요.** 도구는 판정하지
않습니다(값이 커도 종료 코드 0). 값은 어디를 볼지 고르는 데 씁니다.

- 건네는 법: 아틀라스 하나(`atlas.json`, 그 폴더나 페이지 그림) / 동작 시트나 프레임 파일 + `--still 1프레임.png` /
  한 그림 안의 좌표(`--still-rect x,y,w,h`, `--rect x,y,w,h` 여러 번, `--rects 목록.json`). `--base 이름`으로 안에서 기준을
  고르고 `--focus 이름`으로 볼 동작을 고릅니다. 시트는 격자를 알면 `--grid`를 주세요.
- 먼저 `items[].still`이 맞는 그림인지 보세요. `compare_first_frame` 참고가 있으면 그 동작은 자기 첫 프레임과 비교한 것이라
  1프레임 그림과의 차이가 아닙니다. 따로 있는 1프레임 그림은 `--base`나 `--still`로 주세요.
- `head_residual`, `colour_l1`이 다른 동작보다 뚜렷이 큰 곳, `head_scale`이 1에서 먼 곳부터 보세요. 자세, 든 도구, 방향이
  달라도 커지므로 값만으로 "다른 그림"이라고 말하지 마세요. 머리 위에 도구가 있으면 `head_*`는 도구를 잽니다.
- `head_scale_at_limit`이 참인 값, `compare_size_skipped`로 빈 크기 값은 크기 근거로 쓰지 마세요. `--frames-png` 폴더와 그 안의 프레임 파일은 옆의 `*.frames.json`에 적힌 출력 칸(`ow`×`oh`)이 같으면 같은 배율로 봅니다.
- 무엇이 다른지(머리 크기, 옷 색, 방향 등)를 그림에서 본 대로 사용자에게 말하고, 다시 만들지는 사용자가 정합니다.

## 화면 표시 크기로 줄이기

사용자가 화면에 보이는 실제 크기를 말하고 줄이라고 할 때만 `optimize`를 씁니다. 입력은 바꾸지 않고 `--out` 폴더에 씁니다.

- 배율은 `--display-scale S`(0<S<=1, 기기 화소), `--max-display-px N`(표시 최대 CSS px × `--dpr`, 기본 2), `--sizes 파일.json`
  (`{"default": 80, "파일.png" 또는 "스프라이트 이름": 96}`, CSS px) 중 하나. 표시 크기를 모르면 임의로 정하지 말고 사용자에게 묻고,
  세 옵션을 다 뺀 채라면 자르지 않고 WebP q85로만 다시 씁니다. `--display-scale`이 1을 넘으면 사용 오류입니다(올리지 않습니다).
- 아틀라스 manifest를 주면 페이지·스프라이트 좌표·기준점·`ow`/`oh`·`sha256`·`gutter`를 같이 고칩니다. 결과 manifest로
  `pack --check`를 돌려 pass인지 확인하세요. 아틀라스 폴더(manifest 하나)를 그대로 주면 그 manifest로 처리하고, 여럿이면
  `several_atlases`, manifest에 적힌 페이지 그림 하나만 주면 `atlas_page` 오류가 납니다 — 그때는 manifest `.json`을 주세요.
- 기본은 `--quality 85`, `--alpha-quality 90`, `--method 6`, `--resample lanczos`(도트 그림은 `nearest`). `.png`는 `--convert-png`가 있을 때만 `.webp`로 바뀝니다.
  팔레트 PNG(색 색인)는 배율 1.0이거나 `--resample nearest`면 무손실 WebP로 씁니다(`items[].lossless`, 화소 그대로, q85보다 작음).
- `--json`의 `metrics`(`bytes_before`, `bytes_after`, `saved_pct`, `converted`, `lossless`, `grew`, `skipped`)를 사용자에게 그대로 보고하세요.
  `target_exceeded`는 `--target-mb`를 준 만큼 넘었다는 경고, `optimize_grew`는 결과가 원본보다 커졌다는 경고(`value`=커진 바이트,
  `metrics.grew`), `optimize_skipped`는 그림이 아니거나 움직이는 파일, JPEG(`.jpg`·`.jpeg`)를 건너뛰었다는 참고입니다(optimize 는 PNG·WebP만 씁니다).

## 종료 코드

| 코드 | 뜻 | 할 일 |
|---|---|---|
| 0 | pass | 결과를 씁니다. `strip.png`는 그래도 한 번 보세요. |
| 1 | error: natjang이 처리하지 못함(배경 판별 불가 포함) | `warnings[].next_action`대로 입력이나 옵션을 고칩니다. |
| 2 | 옵션을 잘못 씀 | 명령을 고칩니다. 시트 품질과 무관합니다. |
| 3 | warn | 결과는 나왔습니다. 아래대로 사용자에게 알립니다. |
| 4 | fail | 확정 기준이나 요구 사항을 어겼습니다. 결과를 쓰지 말고 알립니다. |

`--json`이면 stdout에는 JSON만 나옵니다(옵션 오류 포함). `status`, `items[]`, `warnings[]`를 읽으세요.

`level: "note"`는 판정에 넣지 않은 참고입니다(`grid_guessed`, `directions_unnamed`, `stride_unjudged`, `edge_key_colour`, `downscaled`, `fade_unjudged`, `mark_on_small_image`, `holes_removed`, `holes_kept`, `soft_alpha_only`, `duplicate_unjudged`,
`specks_removed`, `edge_eroded`, `parts_checks_off`, `tiny_part`, `part_has_neighbour`, `specks_outside_parts`, `faint_outside_parts`, `list_size_differs`, `parts_overlap`, `part_fully_opaque`, `mark_too_dark`, `mark_possible`, `mark_at_removed`, `mark_spot_unknown`, `mark_spot_empty`, `key_leftover_soft`, `backdrop_in_protect_box`, `key_leftover`, `background_unmixed`, `fps_default`, `input_converted`, `zoom_partial`, `preview_shrunk`, `stale_preview`, `ignored_images`).
`soft_alpha_only`는 그 열에 알파 128 이상 화소가 없다는 뜻이고(사라지는 이펙트면 정상), `duplicate_unjudged`는 두 반투명
프레임이 같은 그림인지 판정하지 못했다는 뜻입니다(통과가 아닙니다).
JSON에는 `outputs[]`(쓴 파일)와 `items[].metrics`(`pack`은 최상위 `metrics`)도 있습니다.
pass여도 `stride_unjudged`가 있으면 왼발·오른발은 확인되지 않은 것이니 그렇게 알리세요.

## WARN을 받았을 때

1. `warnings[]`의 `code`, `message`, `value`, `limit`, `source_grade`를 사용자에게 그대로 알립니다.
2. `strip.png` 경로를 같이 줍니다. 판단 근거는 GIF가 아니라 strip.png입니다(GIF는 같은 프레임을 합칩니다).
3. 다시 생성할지, 그대로 쓸지는 사용자가 정합니다. 옵션을 바꿔 경고를 없애지 마세요.
4. `stride_check: "undetermined"`는 왼발·오른발이 바뀌었는지 도구가 판별하지 못한다는 뜻입니다. 눈으로 확인하게 하세요.
5. `watermark_candidate`는 판정하지 않은 후보입니다. 그 위치를 사용자에게 보여 주세요.

`watermark_removed`는 눈에 보이는 별 마크만 뜻합니다. SynthID 같은 보이지 않는 표식은 남습니다.
"워터마크가 없다"고 말하지 마세요. `--remove-mark`는 사용자가 원할 때만 씁니다.
`watermark.known_from`이 `file_record`면 파일의 C2PA 기록(서명은 검증하지 않음)이 마크가 있다고 말한 것입니다.
`mark_left_over`는 지운 자리에 별 모양이 남았을 수 있다는 뜻, `mark_recorded_not_found`는 기록에는 있는데 자리를 못 찾아
지우지 않았다는 뜻입니다.
