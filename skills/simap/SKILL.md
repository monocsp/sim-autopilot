---
name: simap
description: iOS 시뮬레이터의 앱을 누르고 밀고 입력하는 일을 simap 명령줄로 한다. 화면 요소를 읽고, 플로우(YAML)를 써서 저장하고, 여러 번 반복해 돌리고, 실패한 화면을 조사한다. "시뮬레이터에서 눌러 봐", "앱 자동으로 반복 실행", "simap", "플로우 만들어 돌려", "iOS 시뮬레이터 UI 자동화" 같은 요청에 쓴다. 실제 기기와 Android에는 쓰지 않는다.
---

# simap

설치된 버전에 맞는 안내를 먼저 읽는다.

```
simap guide
```

`simap`이 없으면 사용자에게 알리고, 허락을 받아 `uv tool install git+https://github.com/monocsp/sim-autopilot`로 설치한다.

안내를 읽기 전에도 지켜야 할 것:

- 모든 명령에 `--json`을 붙인다. stdout의 JSON 한 줄(`ok`, `exit`, `error`)로 결과를 판단한다.
- `simap record`처럼 묻는 명령은 쓰지 않는다.
- 조작은 실제로 일어난다. 실패한 조작을 화면을 다시 읽지 않고 되풀이하지 않는다.
- 삭제·결제·로그아웃 같은 버튼은 사용자가 시킨 때에만 누른다.
