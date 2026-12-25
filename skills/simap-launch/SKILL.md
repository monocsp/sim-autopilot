---
name: simap-launch
description: iOS 시뮬레이터에서 자동화할 앱을 켜고 화면 크기를 적어 둔다. 좌표 자동화의 1단계. 번들 ID와 작업 폴더를 받았을 때 쓴다.
---

# 1단계. 앱 켜기

- **받는 것**: 번들 ID, 작업 폴더
- **남기는 것**: `작업폴더/auto/번들ID/launch.json` (app, device, size, front, elements, at)

## 하는 법

```
simap --json --dir 작업폴더 doctor                      # axe가 false이거나 input_locked가 비어 있지 않으면 멈추고 알린다
simap --json --dir 작업폴더 apps                        # 번들 ID가 있는지
simap --json --dir 작업폴더 auto launch --app 번들ID     # 켜진 기기가 여럿이면 --device 이름이나UDID
```
앱이 없고 `.app` 경로를 받았으면 `simap --json install 경로.app`을 먼저 한다.

## 끝났다고 보는 기준

`ok`가 true이고 `elements`(화면에서 읽은 요소의 개수)가 0보다 크다. `front`(맨 앞에 떠 있는 앱의 이름)가 `apps` 결과에서 그 번들 ID의 `name`과 같다.

## 조심할 것

버튼을 누르지 않는다. 켜진 시뮬레이터가 없으면(`doctor`의 `booted`가 비어 있음) 켜지 말고 알린다(사용자가 고를 일이다).

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다. `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 이 단계의 입력 파일과 출력 파일 말고는 읽거나 고치지 않는다.
- 다른 단계의 일은 하지 않는다. 입력 파일이 없으면 만들지 말고, 어느 단계가 빠졌는지 알리고 끝낸다.
