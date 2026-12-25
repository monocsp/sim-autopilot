---
name: simap-capture
description: 켜 둔 앱을 알아서 돌아다니며 화면마다 스크린샷과 요소를 모아 화면 지도를 만든다. 좌표 자동화의 2단계.
---

# 2단계. 화면 찍기

- **받는 것**: 번들 ID, 작업 폴더, (있으면) 누르면 안 되는 버튼의 글자
- **남기는 것**: `작업폴더/.simap/maps/번들ID/map.json`과 화면별 PNG

## 하는 법

```
simap --json --dir 작업폴더 auto capture --app 번들ID --yes --max-minutes 10 --skip 저장 --skip 공유
simap --json --dir 작업폴더 map show --brief --app 번들ID
```
명령의 제한 시간을 `--max-minutes`보다 길게 잡는다. 도는 동안 stdout은 비어 있다.

## 끝났다고 보는 기준

`complete`가 true다. false이면 `stop_reason`과 `pending[]`을 그대로 보고한다. 화면이 많은 앱이면 `--max-screens`(기본 30), `--max-actions`(기본 200), `--max-minutes`를 늘려 한 번 더 돌린다.

## 조심할 것

탐색은 버튼을 실제로 누른다. 삭제·결제·로그아웃 같은 이름은 simap이 건너뛰지만, 그 밖에 누르면 안 되는 것은 `--skip`으로 준다. 실제 계정이 있는 앱이면 시작하기 전에 사용자에게 묻는다. 끝나면 `skipped[]`와 `external[]`을 보고한다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다. `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 이 단계의 입력 파일과 출력 파일 말고는 읽거나 고치지 않는다.
- 다른 단계의 일은 하지 않는다. 입력 파일이 없으면 만들지 말고, 어느 단계가 빠졌는지 알리고 끝낸다.
