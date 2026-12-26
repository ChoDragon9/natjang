# 재생 모듈 (`web/natjang-player.js`)

`natjang process`가 만든 `manifest.json`과 시트 WebP를 2D canvas에서 재생합니다. 의존성이 없는 ES 모듈 한 파일입니다.

```js
import { load, Player, run } from "./natjang-player.js";

const sheets = await load("out/manifest.json");
const { sheet, image } = sheets.get("knight.webp");
const knight = new Player(sheet, image, { direction: "S" });
run((ms) => {
  knight.update(ms);
  context.clearRect(0, 0, canvas.width, canvas.height);
  knight.draw(context, 320, 400);   // (320, 400)에 기준점이 놓입니다
});
```

기준점은 `baseline_align`에 따라 다릅니다. `bottom`(걷기·대기)은 발, `row`는 그 행의 바닥선과 칸 가운데, `center`는 그림
가운데입니다. natjang은 게임 화소 하나를 2화소로 내보내므로 게임 크기는 `scale: 0.5`입니다.

`bounce: true`는 natjang이 발을 한 선에 맞추며 뺀 높낮이를 되돌립니다. 그 높낮이는 원본의 흔들림(`baseline_jitter`)일 때가
많아 기본은 끔입니다.

**실제 브라우저에서는 열어 보지 않았습니다.** 자동 시험은 Node에서 가짜 canvas로 돌리며, `load()`와 `demo.html`은 자동
시험이 없습니다.

눈으로 볼 때는 저장소에서 `python3 -m http.server`를 띄우고 `web/demo.html?manifest=../out/manifest.json`을 엽니다.
파일을 더블클릭해서 여는 방식(`file://`)은 브라우저가 모듈과 `fetch`를 막아 동작하지 않습니다.

## 기준과 출처

| # | 기준 | 출처 | 일부러 틀린 예 |
|---|---|---|---|
| P1 | 보여 줄 프레임은 호출 횟수가 아니라 흐른 시간으로 정함 | [MDN requestAnimationFrame](https://developer.mozilla.org/docs/Web/API/Window/requestAnimationFrame): 그러지 않으면 주사율이 높은 화면에서 빨라짐 | 60Hz와 144Hz에서 같은 시각의 프레임 비교 |
| P2 | 속도는 manifest의 `fps`(초당 프레임) | [Phaser frameRate](https://phaser.io/oss/docs/phaser/concepts/animations) | fps 0 |
| P3 | 반복과 한 번 재생 | Phaser `repeat` (위와 같은 문서) | 한 번 재생이 처음으로 돌아감 |
| P4 | 배율과 상관없이 기준점(`ax`, `by`)은 같은 화면 자리 | natjang manifest의 `anchor_units`(칸 왼쪽 위에서 잰 화소) | 배율 2에서 발이 밀림 |
| P5 | 높낮이(`bounce`)는 기본으로 되돌리지 않고, 켜도 `row` 시트에는 더하지 않음 | natjang `anchor.py` | `row` 시트의 점프를 두 번 올림, `baseline_align`이 없는 0.1.0 manifest |
| P6 | 픽셀 그림은 `smooth: false`로 또렷하게 | [MDN imageSmoothingEnabled](https://developer.mozilla.org/en/docs/Web/API/CanvasRenderingContext2D/imageSmoothingEnabled) (기본 true) | - |
| P7 | natjang schema 1이 아니면 거절 | natjang `manifest.py` | 다른 도구의 JSON, 값이 빠진 프레임 |

## 하지 않는 것

- `pack`의 `atlas.json`은 읽지 않습니다.
- 프레임마다 다른 시간, 거꾸로 돌기(yoyo), 좌우 뒤집기, 동작 전환은 없습니다.
