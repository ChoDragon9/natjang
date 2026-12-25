# natjang

AI 에이전트가 부르는 스프라이트 시트 검수·후처리 CLI입니다. 시트(주로 제미나이 생성 원본)를 받아
검수 → 배경 제거 → 연결 요소로 프레임 분리 → 발 접지선 정렬 → 2x(DPR) 리사이즈·WebP 패킹 → `manifest.json`
까지 한 번에 처리합니다. 네트워크를 쓰지 않고 입력 파일은 바꾸지 않습니다.

## 먼저: 확인하지 못한 것

- **실제 제미나이 시트로는 시험하지 않았습니다.** 테스트와 숫자는 모두 합성 도형 결과입니다.
- **게임 엔진에서 읽어 보지 않았습니다.** manifest 형식도 특정 엔진에 맞춘 것이 아닙니다.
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
natjang guide        # 에이전트용 안내 (AGENTS.md와 같은 내용)
```

| 종료 코드 | 뜻 |
|---|---|
| 0 | pass |
| 1 | error: 처리하지 못함(파일·배경 판별 불가·옵션 값·출력 경로) |
| 2 | 사용법 오류 |
| 3 | warn: 결과는 있고 확인이 필요함 |
| 4 | fail: 확정 기준이나 요구 사항 위반 |

`process`의 출력: 시트별 `<이름>.webp`, `<이름>.meta.json`, `<이름>_strip.png`, 방향별 GIF, 그리고 `manifest.json`.

- 걷기·대기는 발 접지선(세로)과 머리 중심(가로)으로 프레임을 맞춥니다. 공격 등은 `--motion attack`으로 원래 움직임을 둡니다.
- 시트 하나에 배율 하나입니다. 회복 프레임 높이 맞춤은 `--match-height 열`로만 합니다.
- 기본은 손실 WebP(q85)입니다. 투명 픽셀 RGB=0은 `--lossless`에서만 보장합니다.
- 보이는 별 마크는 감지해 알리기만 합니다. `--remove-mark`를 주면 역계산으로 지웁니다. 손대지 않은 원본에서만 정확하고,
  SynthID 같은 보이지 않는 표식은 남습니다.

## 알려진 한계

- 왼발·오른발이 제대로 바뀌었는지는 판별하지 못합니다(`stride_check`, `stride_unjudged`). 완전히 같은 복사본만 잡습니다.
- 격자를 생략하면 추정합니다. 열이나 행이 절반 이상 비면 작게 읽을 수 있으니, 알면 `--grid`를 주세요.
- 폴더 입력은 바로 아래 이미지만 읽습니다(하위 폴더와 zip은 건너뜀).
- 발 아래로 내려온 칼끝이나 망토가 있으면 그것을 접지선으로 봅니다.
- 별 마크는 알려진 위치에서만 판정합니다. 다른 곳의 비슷한 모양은 `watermark_candidate`로만 알립니다.
- 배경색과 비슷한 색의 옷은 일부가 지워질 수 있습니다. `strip.png`를 확인하세요.
- v2 항목(`prompt`, `merge`)은 없습니다.

## 라이선스

MIT. 가져다 쓴 코드와 파일은 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)를 보세요.
