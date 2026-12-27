---
name: simap-launch
description: 기기(iOS 시뮬레이터, 안드로이드 에뮬레이터, 웹 브라우저)에서 앱 하나를 켜고, 켜졌는지와 화면 크기를 파일로 적어 둔다.
---

# 앱 켜기

- **받는 것**: 번들 ID, 작업 폴더, (앱이 깔려 있지 않을 때만) `.app` 경로
- **남기는 것**: `작업폴더/auto/번들ID/launch.json` (app, device{udid, name, os}, size[가로, 세로] pt, front, elements, at)

## 하는 법

```
simap --json --dir 작업폴더 doctor                      # axe가 false이거나 input_locked가 비어 있지 않으면 멈추고 알린다
simap --json --dir 작업폴더 apps                        # 번들 ID가 있는지
simap --json --dir 작업폴더 auto launch --app 번들ID     # 켜진 기기가 여럿이면 --device 이름이나UDID
```
앱이 없고 `.app` 경로를 받았으면 `simap --json --dir 작업폴더 install 경로.app`을 먼저 한다. 경로도 받지 못했으면 앱이 없다고 알리고 끝낸다.
명령의 결과에는 파일의 내용에 더해 `path`(남긴 파일)가 있다.

## 끝났다고 보는 기준

`ok`가 true이고 `elements`(화면에서 읽은 요소의 개수)가 0보다 크다. `front`(맨 앞에 떠 있는 앱의 이름)가 `apps` 결과에서 그 번들 ID의 `name`과 같다.
기준에 못 미치면 한 번만 다시 켜 보고, 그래도 아니면 받은 값을 그대로 보고하고 끝낸다.

## 조심할 것

버튼을 누르지 않는다. 켜진 기기가 없으면(`doctor`의 `booted`가 비어 있음) 켜지 말고 알린다(사용자가 고를 일이다).

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다(진행 줄은 stderr로 나온다. 둘을 합쳐 받았다면 마지막 줄이 JSON이다). `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 여기에 적힌 받는 것과 남기는 것 말고는 읽거나 고치지 않는다.
- 이 일만 한다. 남긴 파일이 어디에 쓰이는지는 알 필요가 없고, 짐작해서 맞추지도 않는다. 받는 것이 없거나 이상하면 스스로 만들지 말고 무엇이 없는지 알리고 끝낸다.
