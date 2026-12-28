# natjang

**AI가 만든 스프라이트 시트를 검수해서 종료 코드로 알려 주는** CLI입니다(주로 제미나이 생성 원본, AI 에이전트가 부르는
것을 전제로 합니다). 검수 뒤에는 후처리를 이어서 합니다: 배경 제거 → 연결 요소로 프레임 분리 → 발 접지선 정렬 →
2x(DPR) 리사이즈·WebP 시트 → `manifest.json`. 네트워크를 쓰지 않고 입력 파일은 바꾸지 않습니다.

`pack`(아틀라스 묶기)과 `preview`(눈으로 볼 그림)는 그 뒤를 잇는 편의 기능입니다. TexturePacker 같은 전용 패커를
대신하려는 것이 아닙니다(회전, 다각형 자르기, 가장자리 늘리기, 엔진별 출력 형식은 없습니다).

## 먼저: 확인하지 못한 것

- `compare`의 값이 사람이 보는 "다름"과 얼마나 맞는지는 시험하지 않았습니다. 그래서 판정하지 않고 값과 그림만 냅니다.
- 저장소의 시험은 모두 합성 그림입니다. 실제 시트로 잰 값은 저장소 밖에서 잰 것이고, 문턱값 몇 개는 그 시트에 맞춰 정했습니다
  ([docs/criteria.md](docs/criteria.md)의 `measured`).
- **게임 엔진에서 읽어 보지 않았습니다.** manifest 형식도 특정 엔진에 맞춘 것이 아닙니다. 아틀라스의 여백은 원래 크기에서
  저장 손실만 확인했고, 확대·축소 때의 번짐은 시험하지 않았습니다.
- 0.15.0의 테스트는 Python 3.12, SciPy 1.18.1에서 돌렸습니다. 최소 버전(Python 3.11, SciPy 1.11)에서는 돌려 보지 않았습니다.
- 별 마크 감지는 합성 시트에서도 틀립니다. 마크 없는 60장 중 2장에 경고했고, 마크를 넣은 120건 중 7건은 못 찾았고 5건은 1~3px 어긋났습니다.
- 문턱값 가운데 상당수는 다른 프로젝트 하나의 기본값(선례)이라 경고에만 씁니다. [docs/criteria.md](docs/criteria.md)

## 설치

Python 3.11 이상.

```sh
pip install git+https://github.com/ChoDragon9/natjang
```

개발할 때:

```sh
git clone https://github.com/ChoDragon9/natjang && cd natjang
pip install -e '.[test]'
pytest
```

## 쓰기

```sh
natjang inspect sheet.png --out-dir qa --json
natjang process sheets.zip --out-dir out --grid 4x4 --json
natjang process sheet.png --out-dir out --frames-png       # 프레임별 PNG와 frames.json
natjang pack out --out atlas/atlas.webp --json              # 아틀라스와 atlas.json
natjang pack sprites/ --out atlas/atlas.webp --keep-bounds  # 자르지 않고 원본 캔버스 그대로 (투명 여백 유지, ox/oy=0)
natjang preview atlas/atlas.webp --manifest atlas/atlas.json --out qa/preview.png --zoom-edges
natjang process parts/ --out-dir out --parts --max-files 500    # 따로 떨어진 파츠: 배경 지운 PNG만
natjang process atlas.png --out-dir out --rects parts.json       # 파츠 시트를 위치 목록대로 자르기
natjang assemble out/atlas.parts.json --out new.png              # 고친 파츠를 원래 자리에 다시 붙이기
natjang compare atlas/atlas.json --out qa/compare.png --json    # 1프레임 그림과 동작을 나란히 (판정 없음)
natjang optimize atlas/atlas.json --out small --max-display-px 80 --json   # 화면 표시 크기로 줄이고 WebP q85로
natjang guide        # 에이전트용 안내 (AGENTS.md와 같은 내용)
```

브라우저 재생: `web/natjang-player.js`(의존성 없음)가 `manifest.json`을 읽어 canvas에서 재생합니다. 사용법과 기준은
[docs/player.md](docs/player.md)에 있습니다. 실제 브라우저에서는 아직 열어 보지 않았습니다.

| 종료 코드 | 뜻 |
|---|---|
| 0 | pass |
| 1 | error: 처리하지 못함(파일·배경 판별 불가·옵션 값·출력 경로) |
| 2 | 사용법 오류 |
| 3 | warn: 결과는 있고 확인이 필요함 |
| 4 | fail: 확정 기준이나 요구 사항 위반 |

`process`의 출력: 시트별 `<이름>.webp`, `<이름>.meta.json`, `<이름>_strip.png`, 방향별 GIF, 그리고 `manifest.json`.

- 선택 출력: `--keyed-png`(배경만 지운 원본 크기 PNG), `--frames-png`(출력 칸 크기 프레임을 딱 맞게 자른 PNG + `<이름>.frames.json`).
- `--keyed-png-only`는 배경 지운 PNG 하나만 저장합니다(시트·strip·GIF·manifest 없음). 검사와 종료 코드는 그대로이고, 크기를
  바꾸지 않으므로 `upscaled`·`downscaled`는 나오지 않습니다. 같은 폴더의 이전 시트와 manifest는 건드리지 않고, 이전
  `_keyed.png`를 이번에 다시 쓰지 못하면 `stale_output`으로 알립니다. 나중에 같은 폴더에 시트를 `--force`로 다시 만들면
  예전에 natjang이 만든 파일로 보고 `_keyed.png`를 지울 수 있으니 폴더를 따로 쓰세요. `pack`은 `이름_anim_4f_keyed.png`도 띠로 읽습니다.
- `touches_edge`는 그림이 칸 경계에 닿으면 알립니다. 경계에서 2화소 안이 모두 옅으면(알파 128 미만, 배경 제거 잔여·번짐 등) 참고로만 적습니다. 옅은 빛·연기가 잘린 것도 참고입니다.
- `--parts`는 파츠 시트·조각 그림용입니다. 격자·프레임 검사를 끄고 배경 제거와 별 마크만 보며, 배경 지운 PNG만 저장합니다.
  끈 동안은 빈 칸, 잘린 그림(`touches_edge`), 같은 프레임, 틀린 격자를 알려 주지 않습니다. 쓰이지 않을 옵션(`--grid`,
  `--motion`, `--preset`, `--padding` 등)을 함께 주면 거부합니다.
- `--rects 목록.json`은 파츠 시트 한 장을 목록대로 자릅니다(`--parts`가 켜짐). 목록은
  `{"parts":[{"name":"head","x":0,"y":0,"w":64,"h":64}]}` 또는 TexturePacker·PixiJS·Aseprite JSON이고, 좌표는 왼쪽 위가
  (0,0)인 원본 화소입니다. `<이름>_parts/`에 상자 크기 그대로의 PNG, `<이름>.parts.json`에 위치가 남습니다. 상자가 그림을
  가로지르면 `part_cut`, 어느 상자에도 없는 그림은 `art_outside_parts`, 빈 상자는 `empty_part`로 경고합니다. 서로 붙어 그려진
  두 파츠도 `part_cut`이 되니 시트에서 사이를 띄우세요. 상자 밖의 아주 옅은 빛 번짐은 파츠에 들어가지 않고 참고로만 알립니다.
- `natjang assemble <이름>.parts.json --out 새시트.png`는 파츠를 원래 자리에 다시 붙입니다. 파츠 PNG는 고쳐도 되지만 크기를
  바꾸면 안 됩니다. 겹친 상자는 목록에서 뒤에 있는 파츠가 위이고, 겹친 곳이 서로 다르면 `parts_conflict`로 경고합니다.
  상자 밖은 투명합니다.
- `--erode-edge N`(1~8)은 배경을 지운 뒤 윤곽을 N화소 깎습니다. 디스필 뒤에도 남는 얇은 테용입니다. 빈 화소 둘레만 깎으므로 안쪽의 반투명한 곳은 번지지 않고, 칸 경계 검사는 깎기 전
  그림으로 합니다. 구멍은 그만큼 커지고,
  폭 2N 이하의 선과 조각은 사라집니다(사라진 조각 수를 `edge_eroded`로 알림). 테가 N보다 넓으면 남습니다.
- 폴더와 zip은 한 번에 200개까지 읽습니다. 넘으면 아무것도 처리하지 않고 `too_many_files`로 끝나니 `--max-files N`으로
  올리세요. 200은 자원 보호용으로 정한 값이며 출처가 없습니다.
- 그림에 둘러싸인 배경색은 지우고 `holes_removed`로 자리를 알립니다. 같은 색 장식이 지워졌으면 `--mask-override`의
  `protect_boxes`나 `--key-mode floodfill`로 지킵니다.
  `protect_boxes`는 상자 안을 통째로 그대로 두므로 상자 안의 배경도 불투명하게 남습니다(`backdrop_in_protect_box`로 알림).
- 지운 자리·남은 자리의 상자는 원본 화소 좌표(`box`)와 결과 시트 좌표(`out`)를 같이 적습니다. 큰 것부터 20곳이고,
  `--all-boxes`면 전부입니다.
- `pack`의 입력은 PNG와 무손실 WebP만 받습니다. 손실 압축된 WebP(VP8)·JPEG는 다시 압축하면 화질이 두 번 떨어지므로
  `lossy_input` 오류로 거절합니다(파일 이름이 아니라 내용으로 가립니다). 손실 WebP 소스를 PNG와 섞어 묶으려면 먼저 PNG로
  디코딩해 한 폴더에 스테이징한 뒤 pack 하세요. 디코딩은 남아 있는 화소를 그대로 꺼내는 것이라 거기서 손실이 더해지지 않고,
  다시 손실로 굽지 않으려면 `--lossless`를 붙입니다:

  ```sh
  python - <<'PY'
  from pathlib import Path
  from PIL import Image
  src, stage = Path("art"), Path("art_png")
  stage.mkdir(exist_ok=True)
  for p in sorted(src.iterdir()):
      if p.suffix.lower() == ".png":
          (stage / p.name).write_bytes(p.read_bytes())   # PNG는 그대로 복사
      elif p.suffix.lower() == ".webp":
          with Image.open(p) as im:
              im.save(stage / f"{p.stem}.png")            # 손실 WebP는 PNG로 디코딩
  PY
  natjang pack art_png --out atlas/atlas.webp --lossless --json
  ```

  `process --lossless`나 `process --frames-png`가 만든 결과는 그대로 pack에 넣을 수 있습니다.
- `pack --keep-bounds`는 알파가 있는 화소로 자르지 않고 원본 캔버스 크기 그대로 묶습니다. 투명 여백이 스프라이트 사각형 안에
  그대로 남고, manifest에는 `ow`/`oh`가 원본 크기, `ox`/`oy`는 `0`, 기준점은 캔버스 아래 가운데(`ax=ow/2`, `by=oh`)로
  적힙니다. `background-position`이나 칸 크기(`contain`·`center`)로 바로 그리는 DOM/SVG 아틀라스에서 `ox`/`oy`를 다시
  복원하지 않으려는 옵션이고, 기본 동작(투명 여백을 잘라 내는 것)은 그대로입니다. `process --frames-png`의 `frames.json`을
  넣으면 잘라 둔 프레임을 `ow`×`oh` 칸에 되돌려 놓고 기준점(`ax`/`by`)과 `regions`를 그만큼 옮깁니다(칸 밖이라 되돌릴 수
  없으면 `bad_frames_json`). 결과는 `pack --check`를 그대로 통과하며, `--check`와는 함께 쓰지 않습니다.
- `pack --rename-map 이름.json`(`{"지금 이름": "새 이름"}`)으로 스프라이트 이름을 바꿉니다. `preview --zoom-edges`는 24곳까지
  확대하며, `--focus 이름`으로 고르거나 `--all-zooms`로 모두 볼 수 있습니다.
  `preview`도 `pack --check`처럼 겹친 칸, 좁은 여백, 칸 밖 화소, 빈 스프라이트를 실패로 알립니다. 그림은 그대로 그립니다.
- `pack`은 manifest의 `atlases[]`에 파일의 `sha256`을 적습니다. `pack --check`와 `preview`는 파일이 그 뒤에 바뀌었으면
  `atlas_changed`(경고)로 알립니다. 0.9.0 전에 만든 manifest에는 값이 없어 확인하지 않습니다.
- 걷기·대기는 발 접지선(세로)과 머리 중심(가로)으로 프레임을 맞춥니다. 공격 등은 `--motion attack`으로 원래 움직임을 둡니다.
  행마다 기준선이 하나입니다. 점프가 행을 넘어 이어지는 시트는 `--motion other --baseline-align sheet`로 시트 전체에
  기준선 하나를 둡니다.
- 시트 하나에 배율 하나입니다. 회복 프레임 높이 맞춤은 `--match-height 열`로만 합니다.
- 기본은 손실 WebP(q85)입니다. 투명 픽셀 RGB=0은 `--lossless`에서만 보장합니다.
- 보이는 별 마크는 감지해 알리기만 합니다. `--remove-mark`를 주면 역계산으로 지웁니다. 손대지 않은 원본에서만 정확하고,
  SynthID 같은 보이지 않는 표식은 남습니다. PNG에 남은 C2PA 기록(파일 해시가 맞을 때만, 서명은 검증하지 않음)에 보이는 마크를
  넣었다고 적혀 있으면, 확인된 크기에서는 점수가 낮아도 지우고 겹친 마크는 두 번 지웁니다. 결과 파일에는 그 기록이 남지 않습니다.
- `--trust-mark-spot`은 손대지 않은 제미나이 원본, 또는 그 시트의 칸을 다시 자르고 옮겨 맞춘 것이라고 알 때 씁니다. 별 자리를
  잰 크기(1248x832, 1152x864, 1344x756)에서는 점수가 낮거나 그림 위에 있어도 지웁니다. 별이 없는 파일에 주면 드물게(잰 그림 조각의 0.04%) 어두운 별
  자국이 생길 수 있습니다. 옵션이 없으면 약한 일치는 `mark_possible` 참고로만 알립니다.
- 다운로드한 뒤 칸의 배경을 다시 칠하고 칸을 옮겨 맞추면 별도 함께 몇 px 옮겨지고 그림에 남은 부분만 보입니다. 잰 크기의
  시트에서는 윤곽이 색마다 같은 비율로 밝아지는 자리를 ±32px 안에서 찾습니다. 찾으면 알리고(종료 코드 3),
  `--trust-mark-spot`이면 그 자리에서 그림 위의 별만 지웁니다. 지운 가장자리의 옅은 선은 주변 색과 16단계 이내로 다를 때만
  다듬습니다. 원래 자리에 또렷한 별이 있으면 그 별이 먼저입니다. 별이 없는 시트의 자리 근처에 별보다 큰(56px 이상) 흰 반짝임 그림이 있으면
  별로 볼 수 있으니, `--trust-mark-spot`으로 지운 자리는 눈으로 확인하세요.
- 별이 두 번 겹쳐 얹혀 있으면 윤곽의 밝아짐이 한 별의 약 두 배라 위의 비율 검사(0.5~1.6배)에 들어가지 않습니다. 이때는 같은 ±32px 안을
  색을 가중한 별 모양으로 찾고, 잰 자리 자체에 걷어 낼 윤곽이 없을 때만, 색 점수 0.60 이상이고 별 윤곽이 걷히며 걷어 낸 뒤 별 윤곽이
  남지 않을 때만 별로 봅니다. 찾은 자리는 위와 같이 `known_from: outline_search`로 알리고(점수는 색 점수), `--trust-mark-spot`이나
  `--mark-at`이면 겹친 별을 두 번까지 걷습니다.
- 별이 그보다 멀리 옮겨졌거나 낚싯대·소매 끝에 조각만 남았으면 같은 시트의 다른 프레임과 비교해 찾습니다. 별 자리가 있던 칸에서만
  별 모양 그대로 밝아진 곳이 있으면 `gemini_mark`(경고, `known_from: other_frames`)로 알리고, `--trust-mark-spot`이나 그 조각에 닿는
  `--mark-at`이면 지웁니다. 위 세 크기의 시트에서만, 별 자리가 있던 칸 안에서만 찾습니다(`--parts`, `--single` 제외).
  못 하는 경우: 다른 프레임에 비슷한 자세가 없는 프레임(실제 프레임에 별을 넣어 본 시험에서 30화소 이상 보이는 별의 약 15%), 보이는
  조각이 16화소보다 작은 별, 겹친 별, 칸 밖으로 잘린 별, 모든 프레임에 똑같이 있는 자국, 색 정보를 줄여 저장한 JPEG(4:2:0). 이때는
  아무 말이 없을 수 있습니다. 한 프레임에만 그린 옅은 흰 마름모나 크기가 조금 다른 같은 모양은 별로 볼 수 있습니다.
- 큰 출력(2048x2048, 2752x1536 등)을 줄인 그림은 별도 같은 비율로 작아지고 모서리에 가까워집니다. 그 비율 자리를 찾아 별이
  보이면 알립니다(종료 코드 3). 줄인 그림에서 지우는 정도는 두 가지입니다.
  - `--remove-mark`만 주면 모양과 진하기가 별 하나와 거의 같을 때만 지웁니다. 겹친 별, 큰 두 번째 별, 복잡한 배경의 별은
    알리기만 합니다.
  - `--trust-mark-spot`(제미나이 출력을 줄인 것이라고 알 때)이면 겹친 별, 큰 두 번째 별, 복잡한 배경의 별까지 지웁니다. 별 자리에
    별과 거의 같은 흰 4각 장식이 그려져 있으면 별로 보고 지울 수 있습니다.

  못 하는 경우: 0.42배보다 작게 줄인 그림, 줄인 크기가 제미나이의 출력 크기와 똑같은 그림(2048의 절반인 1024 등), 흰색에 가까운
  바탕(232 이상)은 아무 말 없이 지나갈 수 있습니다. 옅은 테두리가 남을 수 있고, JPEG는 덜 지워집니다. 원본이 있으면 원본에서
  지우고 줄이세요.
- 크림색·모래색처럼 밝은 바탕의 별은 회색으로 보면 거의 안 보입니다. 별이 놓이는 자리는 색까지 함께 보고, 찾으면
  `mark_possible`로 지울 명령(`--mark-at`)을 알려 줍니다. 눈으로 확인하고 실행하세요. 저절로 지우지는 않습니다.
- `--mark-at X,Y,크기`(별의 왼쪽 위 좌표와 한 변 길이)는 그 자리의 별을 지웁니다. 줄이거나 잘라 낸 그림처럼 별 자리를 알 수
  없을 때 씁니다. 몇 화소 어긋나도 맞춰 찾고, 별로 걷히지 않으면 건드리지 않습니다. 다만 그 자리에 옅은 빛이나 반짝이 그림이
  있으면 별로 보고 어둡게 만들 수 있으니 눈으로 보고 주세요.
  알려 준 자리에서 지우지 못했거나 상자가 그림 밖이면 `mark_at_empty`(경고)로 알립니다.
  닮은 정도로는 못 지우는 별(흐리거나, 잘렸거나, 겹친 별)도 그 자리에서 별 윤곽 검사나 줄인 그림 검사가 별을 찾으면 지웁니다.
- 위 세 크기가 아닌 그림에서 별을 지울 때는 별의 크기와 자리를 그림에 맞춰 다시 잡습니다. 줄인 그림의 별은 48px가 아닐 수
  있고, 크기가 틀리면 테두리가 남습니다.
- `--trust-mark-spot`(또는 파일 기록)으로 잰 크기의 PNG에서 별을 지웠고 잘못된 흔적이 없으면 참고로만 알리고 종료 코드는
  0입니다. `--remove-mark`만 준 경우, JPEG, 잰 적 없는 크기, `--mark-at`, 겹친 별을 두 번 지운 경우는 전처럼 경고합니다.
  원본이 아닌데 원본이라고 하면(다시 저장한 JPEG 등) 잘못 지운 것이 통과할 수 있으니 그때는 옵션을 쓰지 마세요. 원본이어도
  지운 자리는 한 번 확대해 보는 것이 안전합니다. 별 자리에 흰 반짝임이 있는 그림처럼 거르지 못하는 드문 경우가 있습니다.
- 잰 크기가 아닌 그림(1280x720처럼 알려진 자리를 비례해 짐작하는 크기)에서 `--trust-mark-spot`이 할 수 있는 것은
  `--remove-mark`와 같습니다. 별을 찾지 못해 따로 지우지 않았으면 `mark_spot_unknown`(참고)으로 알리고, 별을 찾아 지웠으면
  그 참고를 붙이지 않습니다.
- 아이콘·타일 한 장은 `--single`을 주세요. 조각이 여러 개여도(발자국 두 개 등) 경고하지 않습니다. 불투명한 타일
  (`--grid 1x1 --key transparent` 또는 `--single --key transparent`)은 그림이 끝까지 닿아도 참고로만 알립니다. 배경을 안 뺀 그림에는
  쓰지 마세요. 잘린 그림을 알리지 않습니다.
- `--parts`는 원본 해상도 그대로 씁니다. 크기를 줄일 한 장짜리 그림은 `--single --cell`을 쓰세요.
- `key_leftover` 상자의 `seed` 좌표를 `--mask-override`의 `extra_seeds`에 그대로 넣으면 그 덩어리를 지웁니다. 그림 색일 수도
  있으니 확인하고 넣으세요.
- `pack --group-page`는 한 동작의 프레임을 모두 같은 페이지에 둡니다. 페이지를 필요할 때만 불러오는 게임에 쓰세요. 한
  페이지에 안 들어가는 동작만 나누고 `group_split`으로 경고합니다. 페이지 수는 늘 수 있습니다.
- 배경 그림 한 장(칸 없음)은 `process 그림.png --parts --keyed-png-only --out-dir 폴더`로 배경만 지웁니다. 지울 키색이 없는
  그림은 `--key transparent`, 좁은 구멍까지 지우려면 `--hole-min-px 1`을 더합니다.
- 별을 지운 자리를 크게 확대하면 옅은 테두리가 보일 수 있습니다. 역계산이 화소 오차를 키우기 때문이며, 더 다듬지 않습니다.
- 배경색이 진하게 남은 곳은 `key_leftover`로 자리를 알립니다(판정 안 함). 더 옅게 남은 곳(우세 40~80)은
  `key_leftover_soft`에 적고, `--clean-gaps`나 `extra_seeds`를 썼으면 참고로도 알립니다. `--clean-gaps`는 그 색을 모두(주로 좁은 틈),
  `--mask-override`의 `unmix_boxes`는 지정한 상자 안의 연기·빛을 반투명으로 바꿉니다. 선명한 초록·마젠타 그림은 비칠 수 있습니다.

## 1프레임 그림과 동작 비교 (`compare`)

캐릭터의 1프레임 그림과 동작 프레임이 얼마나 다른지 보고 판단할 수 있게, **나란히 놓은 그림과 값**을 냅니다. **판정하지
않습니다.** 값이 커도 경고하지 않고 종료 코드도 바뀌지 않습니다. "너무 다르다"를 가를 출처 있는 문턱값을 찾지 못했고,
자세·도구·방향이 달라도 값이 커지기 때문입니다.

```sh
natjang compare atlas/atlas.json --out qa/c.png --json               # 아틀라스 하나 (폴더나 페이지 그림도 됨)
natjang compare atlas/atlas.json --base hero_idle --focus hero --out qa/c.png   # 기준과 볼 동작 고르기
natjang compare walk.png --grid 4x3 --still hero.png --out qa/c.png   # 동작 시트 + 1프레임 그림
natjang compare walk/ --still hero.png --out qa/c.png                 # 프레임 파일 (폴더, zip, 파일 여러 개)
natjang compare sheet.png --grid 4x1 --out qa/c.png                   # 시트 하나: 행마다 첫 프레임이 기준
natjang compare sheet.png --still-rect 0,0,256,256 --rect 256,0,256,256 --rect 512,0,256,256 --out qa/c.png   # 좌표
natjang compare atlas.png --rects parts.json --base idle_0 --out qa/c.png   # 다른 도구의 아틀라스 + 좌표 목록
natjang compare atlas/atlas.json --still-rect 2,2,61,155 --out qa/c.png     # 아틀라스 페이지 안의 좌표가 기준
```

**기준 그림을 고르는 순서**: `--still 파일`(과 `--still-rect`) → `--base 이름`(프레임이나 동작의 첫 프레임) → 동작 이름
앞부분과 같은 한 장짜리(`hero`, `hero_idle`은 `hero_walk`의 기준, `idle` 한 장은 모든 동작의 기준) → 그 동작의 첫 프레임.
어느 것을 썼는지는 `still`, `still_chosen`(`given`, `same_name`, `first_frame`)에 있습니다. 두 프레임 이상인 것만 동작으로
봅니다(`--still`을 주면 한 프레임도 비교).

| 값 (프레임마다, `median`은 동작의 중앙값) | 뜻 | 참고 |
|---|---|---|
| `head_scale` | 기준 머리를 몇 배 하면 가장 잘 맞는지 (0.5~2.0) | `head_scale_at_limit`이 참이면 범위 끝이라 믿지 마세요 |
| `head_residual` | 그때 남는 색 차이 (0~255, 0이면 같음) | 다른 머리, 다른 방향, 머리 위의 도구에서 커집니다 |
| `height_ratio`, `width_ratio` | 그려진 것 전체의 키·너비 비율 | 걷는 다리, 든 도구, 앉은 자세에서도 변합니다 |
| `colour_l1` | 색 분포 차이 (0~2) | 옷 색이 바뀌면 커집니다. 색이 차지하는 넓이가 달라져도, 저장 방식이 달라도 조금 커집니다 |

- "머리"는 **그려진 것의 위 35%**입니다. 머리 위로 올린 도구·무기·이펙트가 있으면 `head_*`는 그것을 잽니다. 작은 점
  (64화소 미만)은 빼고 잽니다. 그림자도 진하면(알파 128 이상) 그림으로 셉니다.
- 크기 값(`head_scale`, `height_ratio`, `width_ratio`)은 두 그림의 화소 배율이 같을 때만 냅니다. 같은 그림 안(시트, 좌표,
  아틀라스 페이지)이거나 칸 크기가 같으면 같다고 봅니다. `process --frames-png`가 쓴 프레임 폴더와 그 안의 프레임 파일은
  옆의 `*.frames.json`에 적힌 출력 칸(`ow`×`oh`)이 같으면 같다고 봅니다(칸에 맞춰 잘라 낸 파일 크기는 달라도). 아니면 비우고,
  같다는 걸 알면 `--same-scale`을 주세요.
  `process`를 따로 돌린 시트끼리는 각자 칸에 맞춰 늘리거나 줄였을 수 있습니다.
- 재는 것은 건넨 그림 그대로입니다. 별 마크는 지우지 않고 알리기만 합니다(`compare_mark_seen`).
- 그림(`--out`, PNG)은 왼쪽이 기준, 선 오른쪽이 프레임입니다. 칸 아래 글은 이름, `head` 배율(`!`는 범위 끝) `d` 남는 차이,
  `h` 키 비율 `c` 색 차이입니다. 한 줄에 12프레임씩 놓습니다.
- 확인하지 못한 것: 값이 사람이 보는 "다름"과 얼마나 맞는지는 시험하지 않았습니다. 옆모습 기준에 앞모습 동작처럼 방향이
  다르면 같은 캐릭터여도 값이 큽니다.

## 화면에 보이는 크기로 줄이기 (`optimize`)

그림 폴더나 `pack`이 만든 아틀라스 manifest를 **실제 화면에 그리는 화소 크기**에 맞춰 줄이고 WebP quality 85(알파 90)로 다시
씁니다. 입력은 바꾸지 않고 모든 출력을 `--out` 폴더에 씁니다(아틀라스는 페이지·스프라이트 좌표·기준점·칸·`sha256`을 같이
고쳐 `pack --check`가 그대로 통과합니다).

```sh
natjang optimize atlas/atlas.json --out small --max-display-px 80 --json     # 칸을 80 CSS px로 그릴 때 (--dpr 2 → 160 기기 px)
natjang optimize atlas/atlas.json --out small --display-scale 0.5 --json     # 화면에 원본의 0.5배 기기 화소로 그릴 때
natjang optimize atlas/atlas.json --out small --sizes sizes.json --convert-png
natjang optimize assets/ --out assets_opt --display-scale 0.5 --convert-png --json   # 그림 폴더: png도 webp로
```

- 배율 고르기(서로 배타적): `--display-scale S`(0<S<=1, 기기 화소 배율), `--max-display-px N`(표시 최대 CSS px × `--dpr`, 기본 2),
  `--sizes 파일.json`(`{"default": 80, "파일.png" 또는 "스프라이트 이름": 96}`, CSS px). 세 옵션을 다 빼면 자르지 않고
  WebP q85로만 다시 씁니다. **올리지 않습니다**: `max-display-px`·`sizes`는 1.0에서 멈추고, `--display-scale`이 1을 넘으면
  사용 오류입니다.
- 기준 길이: 그림 폴더는 그림의 긴 변, 아틀라스는 스프라이트의 출력 칸(`ow`×`oh`)입니다. 아틀라스 한 페이지에 여러 스프라이트가
  있으면 페이지마다 하나의 배율을 쓰고, **가장 큰 배율이 이깁니다**(어느 것도 화면 크기보다 적은 화소를 받지 않게).
- `--quality 85`, `--alpha-quality 90`, `--method 6`(기본). 알파가 모두 불투명한 그림은 RGB로(알파 채널 없이), 투명한 곳이 있는 그림은 RGBA로 WebP에 씁니다. `--convert-png`면 `.png`도 `.webp`로 바꿔 쓰고(이름과 manifest의 `file`이 `.webp`로 바뀝니다),
  없으면 `.png` 그대로 둡니다. `--resample lanczos`(기본) 또는 `nearest`(도트 그림).
- 팔레트 PNG(색 색인, IHDR 색 유형 3)는 색이 몇 가지뿐인 평면 그림이라, 배율 1.0이거나 `--resample nearest`로 색이 섞이지
  않았으면 품질 85 손실 WebP 대신 **무손실 WebP**로 씁니다(`items[].lossless: true`, 화소 그대로·투명 화소 RGB까지). 그런 팔레트
  PNG 11장(`atlas_01`…`atlas_14`)은 q85 손실 WebP로는 PNG보다 1~78% 컸지만 무손실에서는 9~18% 작아졌습니다. `--resample lanczos`는
  색을 섞으므로 손실로 씁니다.
- 페이지를 줄일 때 리샘플이 여백으로 번진 화소는 지우고, manifest의 `gutter`는 `floor(gutter×실제 배율)`로 바꿉니다. 좌표·칸 크기·ox/oy
  반올림은 .5를 위로 올립니다(half up). 파이썬 `round()`는 .5를 짝수로 보내서 0.5배에서 2px 여백 양쪽 경계가 같은 화소로 붙었고
  (`171×0.5=85.5→86`, `173×0.5=86.5→86`), 실전 아틀라스 5장 중 3장이 `pack --check` gutter_violation 106곳으로 실패했습니다. 배율을 안 바꿨는데
  다시 인코딩이 원본보다 작지 않으면 원본 바이트를 그대로 씁니다(`kept_original`). 그래도 결과가 원본보다 커지면 파일마다
  `optimize_grew`(경고, `value`=커진 바이트)와 `metrics.grew`로 알립니다(글자 출력은 커진 만큼을 `(+12.3%)`로 보여 줍니다).
- 입력이 아틀라스 폴더면(폴더 안 natjang manifest가 하나) 그 manifest로 아틀라스처럼 처리하고, 둘 이상이면 `several_atlases`로
  하나를 고르게 합니다. manifest에 적힌 페이지 그림 하나만 주면 `atlas_page`(오류)로 그 manifest를 주라고 알립니다 — 그림만 줄이면
  좌표·sha256이 맞지 않습니다.
- 그림이 아닌 파일, 움직이는 그림, JPEG(`.jpg`·`.jpeg`)는 건너뛰고 `optimize_skipped` 참고로 알립니다(optimize 는 PNG·WebP만 다시 씁니다 — `.jpg` 이름에 WebP 바이트를 쓰지 않으려고 예전에는 그렇게 나왔습니다). `--target-mb M`을 주면 전체 출력이 M MB를 넘을 때
  `target_exceeded`(경고)와 `metrics.within_target`을 함께 내고, `--json`에는 파일마다 `bytes_before`·`bytes_after`·
  `saved_bytes`·`saved_pct`·`scale`·`size`·`new_size`·`format`·`converted`·`lossless`와 전체 `metrics`(… `lossless`·`grew`)가 있습니다.
- 확인하지 못한 것: 줄인 그림을 화면에서 눈으로 보지는 않았습니다(도트 그림은 `--resample nearest`, 특히 정수 배율이 안전합니다).

## 그 밖의 옵션

- `--directions S,W,E,N`: 행마다 붙일 방향 이름(행 수만큼). 없으면 8행은 S~SE, 그 밖은 `row0`…
- `--cadence contact|neutral`: walk의 0번 프레임이 발을 디딘 자세인지(기본) 가운데 자세인지. 왼발·오른발 검사에서 견줄 짝이
  달라집니다.
- `--despill conservative|strong|off`: 가장자리에 묻은 배경색을 빼는 정도(기본 conservative). `strong`은 노랑·연두가
  탁해질 수 있고 `off`는 색이 남습니다.
- `--hole-threshold 1~48`(기본 48), `--hole-min-px`(기본 16): 그림에 둘러싸인 배경색을 지우는 조건.
- `--key-color auto|#00FF00|#FF00FF`: `--key`의 다른 이름.
- `--min-cc-px N`: N화소보다 작은 조각을 지웁니다(기본 끔, 가장 큰 조각은 남김). 반짝이 이펙트도 지워집니다.
- `--fps 1~50`(기본 8): GIF와 manifest의 재생 속도.
- `--q 82~86`(기본 85): 손실 WebP 품질. `--max-bytes N`: 시트(`pack`은 아틀라스)가 N바이트를 넘으면 경고.
- `--max-mb N`(기본 512): 한 번에 읽는 입력 총 용량.
- `pack --max-size`, `--gutter`(기본 2): 페이지 한 변의 최대 px, 스프라이트 사이 투명 여백.

## 알려진 한계

- 왼발·오른발이 제대로 바뀌었는지는 판별하지 못합니다(`stride_check`, `stride_unjudged`). 완전히 같은 복사본만 잡습니다.
- 격자를 생략하면 추정합니다. 열이나 행이 절반 이상 비면 작게 읽을 수 있으니, 알면 `--grid`를 주세요.
- 폴더 입력은 바로 아래 이미지만 읽습니다(하위 폴더와 zip은 건너뜀).
- 발 아래로 내려온 칼끝이나 망토가 있으면 그것을 접지선으로 봅니다.
- 별 마크는 알려진 위치에서만 판정합니다. 다른 곳의 비슷한 모양은 `watermark_candidate`로만 알립니다.
  짧은 변이 168px 미만인 그림은 알려진 위치라도 판정·제거하지 않고 후보로만 알립니다. 그래서 작게 잘라낸 조각에 남은
  진짜 마크는 경고하지 않고, 그 별은 그림으로 셉니다(별만 있는 칸은 빈 칸으로 보지 않습니다). 큰 아틀라스 안의 그림을 마크로 잘못 보는 것은 그대로입니다.
- 흐린 프레임은 기본으로 판정하지 않습니다. 행의 프레임마다 선명도를 행 중앙값으로 나눈 값을 `rows.*.sharpness_to_median`
  으로 보고하고, `--fade-warn N`(0.01 이상 1 이하)을 줄 때만 N 미만을 `faded_frame`으로 경고합니다. 맞는 N은 그림마다
  다르며 기본값이 없습니다. 큰 이펙트나 압축 잡음은 선명도를 바꿉니다. 행의 모든 프레임이 똑같이 흐리면 드러나지 않습니다.
  절반이 흐린 행에서는 선명한 쪽이 1보다 크게 나옵니다.
  절반보다 많이 흐리면 중앙값이 흐린 쪽이 되어 경고가 없고, 선명한 장만 1보다 훨씬 크게 나옵니다.
  반투명해진 것 자체는 흐림으로 재지 않습니다. 불투명한 안쪽 화소가 64개 미만인 장은 빠지고, `--fade-warn`을 주면
  `fade_unjudged`로 알립니다.
  칸마다 방향이 다른 시트는 `--motion turn`을 주세요. 뒷모습처럼 무늬가 적은 방향이 흐린 것으로 나오기 때문에 흐림을
  비교하지 않습니다. 그 대신 그런 시트에서는 정말 흐린 장도 경고하지 않습니다. 옵션을 안 주면 natjang은 방향 시트인지
  알아차리지 못합니다. `turn`은 `other`처럼 발 접지선 맞춤과 `baseline_jitter` 검사도 하지 않습니다.
- `--anchor-x`는 프레임마다 맞추는 `bottom` 정렬에서만 쓰입니다. `row`·`center` 정렬에서 주면 `anchor_x_ignored`(경고)로 알립니다.
- 다른 인물이 섞인 프레임은 판정하지 않습니다. 행의 프레임마다 그 행의 중앙값 색 분포와의 차이를
  `rows.*.colour_l1_to_median`으로 보고만 합니다. 놓치는 경우: 옷 색이 같은 다른 인물, 같은 색을 다른 자리에 칠한 인물,
  행 전체가 다른 인물. 행의 절반 이상이 바뀌면 값이 비슷해지거나 오히려 정상 프레임이 커집니다.
  정상인데 커지는 경우: 큰 이펙트, 명암이나 색조의 작은 변화(다른 인물보다 크게 나올 수도 있습니다).
- 파츠 위치를 스스로 찾지는 않습니다. `--rects`에 목록을 주어야 파츠별로 자릅니다. 회전해 담은 조각과 Spine `.atlas` 형식은 읽지 않습니다. `--parts` 없이는 한 칸에 큰 덩어리가 둘 이상이면 `several_figures`로 경고합니다.
  모두 잡지는 못합니다. 조각 하나가 훨씬 크거나(나머지가 그 20% 미만), 추정한 격자가 조각을 칸마다 하나씩 나누면 통과할 수 있습니다.
  몸에서 떨어진 큰 무기나 이펙트가 있는 정상 프레임은 같은 경고를 받습니다.
- 테두리가 대부분 투명한 그림의 초록·마젠타는 남기고 `key_colour_kept`로 알립니다. 지우려면 `--key green` 또는 `--key magenta`를 주세요.
  예외는 네 변이 모두 키색인 네모 판(테두리 선 없는 초록 네모 그림 포함)으로, 지우고 `key_plate_removed`로 알립니다.
  판의 변에 다른 색이 한 화소라도 걸치면 지우지 않습니다.
- `--key`가 실제 배경과 달라 배경이 남거나 아무것도 지워지지 않으면 `key_mismatch`(경고)로 알립니다. `--key transparent`인데 배경이 키색으로 보이면 `key_kept`(참고)로 알립니다.
- 테두리가 대부분 키색이면 투명한 곳이 있어도 배경으로 지웁니다. 이때는 `key_cut_with_clear_pixels`로 알립니다.
  가장자리에 꽉 차게 잘린 초록·마젠타 그림이 여기에 걸릴 수 있으니 `--key transparent`를 주세요.
- 배경색을 띤 `extra_seeds`는 배경색을 띤 이웃만 지웁니다(그 화소나 둘레 5x5 중앙값의 키색 우세 20 초과). 아주 어둡게 그늘진 배경은 남을 수 있으니
  `remove_boxes`로 지우세요. 배경색이 아닌 씨앗은 비슷한 색을 모두 지우므로 그림까지 번질 수 있습니다. 초록·마젠타 배경에서 그런 씨앗이 화소를 지우면 `seed_on_art`(경고)로 알립니다.
- `chroma_fringe`는 맨 바깥 1화소만 보며, 디스필이 고친 자리라 늘 0에 가깝습니다. 0이라고 테가 없는 것이 아닙니다.
  `chroma_fringe_band`는 가장자리 6화소를 봅니다(값만, 판정 없음). 그 색의 그림도 같이 셉니다. 디스필 뒤 붉거나 탁하게
  남은 테는 키색 우세가 20 이하라 둘 다 놓칩니다.
- 그늘진 갇힌 배경은 `key_leftover`로 알리지만 키색 우세가 80 이하면 말없이 남습니다. `--clean-gaps`는 그늘을 검은 막으로
  보아 반투명하게 남기고, 완전히 비우려면 `extra_seeds`를 씁니다.
- 별 마크 경고 자리가 별이 있기에 너무 어둡고(흰색을 섞으면 그만큼 밝아져야 함) 걷어 낼 윤곽도 없으면 `mark_too_dark`로
  알리고 `--remove-mark`로도 지우지 않습니다. 경고 자체는 남습니다. 별과 크기·모양이 거의 같은 밝은 그림은 가르지 못합니다.
- 배경색과 비슷한 색의 옷은 일부가 지워질 수 있습니다. `strip.png`를 확인하세요.
- 여백 96px의 48px 별 마크는 gemini-watermark-remover 릴리스의 2K 크기와, 직접 잰 1248x832·1152x864·1344x756에서만
  그 자리를 압니다. 그 밖의 크기에서는 놓치거나 `watermark_candidate`로만 알릴 수 있습니다. 파일 기록이 없으면(다시 저장한
  파일 등) 직접 잰 크기에서도 그림 위의 별은 점수가 낮아 지우지 않을 수 있고, 겹친 마크는 한 번만 지웁니다.
- 별 마크 진하기가 다른 변형은 지우면 흔적이 남을 수 있습니다(진하기 탐색 없음).
- 초록·마젠타 배경 위의 반투명 이펙트는 기본으로 불투명하게 남습니다. 투명 PNG로 받거나 `unmix_boxes`를 쓰세요. 한 가지
  배경만으로는 원래 색을 확정할 수 없어 되살린 색은 추정값입니다.
- 직접 잰 크기가 아니면 `--remove-mark`는 마크 아래에 그림이 있을 때 몇 px 어긋난 자리를 지울 수 있습니다
  (`mark_overlaps_art` 확인). 지운 자리에는 옅은 윤곽이 남을 수 있습니다.
- v2 항목(`prompt`, `merge`)은 없습니다.

## 라이선스

MIT. 가져다 쓴 코드와 파일은 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)를 보세요.
