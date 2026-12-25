---
name: simap-capture
description: 켜 둔 앱을 알아서 돌아다니며 화면마다 스크린샷과 요소를 모아 화면 지도를 만든다. 좌표 자동화의 2단계.
---

# 2단계. 화면 찍기

- **받는 것**: 번들 ID, 작업 폴더, (있으면) 누르면 안 되는 버튼의 글자
- **남기는 것**: `작업폴더/.simap/maps/번들ID/map.json`과 화면별 PNG(`S1.png`…, 내리며 찍은 것은 `S6-1.png`…)

## 하는 법

```
simap --json --dir 작업폴더 auto capture --app 번들ID --yes --max-minutes 10
simap --json --dir 작업폴더 map show --brief --app 번들ID     # 나중에 지도를 다시 볼 때 (capture의 결과와 같은 내용)
```
- 앱은 capture가 스스로 켠다. 1단계가 끝났는지는 `auto/번들ID/launch.json`이 있는지로 본다.
- 누르면 안 되는 글자를 받았을 때만 `--skip 글자`를 글자마다 붙인다.
- 명령의 제한 시간을 `--max-minutes`보다 길게 잡는다. 진행 줄("새 화면 S1: …")은 stderr로 나오고, stdout에는 끝날 때 JSON 한 줄만 나온다. 둘을 합쳐 받았다면 마지막 줄이 JSON이다.

## 끝났다고 보는 기준

`complete`가 true다. false이면 `stop_reason`과 `pending[]`을 그대로 보고한다. 화면이 많은 앱이면 `--max-screens`(기본 30), `--max-actions`(기본 200), `--max-minutes`를 늘려 한 번 더 돌린다.

## 조심할 것

탐색은 버튼을 실제로 누른다. 삭제·결제·로그아웃 같은 이름은 simap이 건너뛰지만, 그 밖에 누르면 안 되는 것은 `--skip`으로 준다. 실제 계정이 있는 앱이면 시작하기 전에 사용자에게 묻는다. 끝나면 `skipped[]`와 `external[]`을 보고한다.

`skipped[].kind`: `danger`(위험해 보이는 이름), `switch`, `textfield`, `disabled`(꺼진 버튼), `ambiguous`(같은 요소가 여럿이라 하나로 가리킬 수 없음. 좌표는 다음 단계가 자리마다 따로 잡는다), `twin`(모양이 같은 화면이라 하나만 눌러 봄).
`stats.omitted`는 번호만 다른 비슷한 줄(항목 1, 항목 2…)이라 하나만 눌러 본 수, `twins`는 모양이 같아 하나만 눌러 본 화면 수, `unreachable`은 다시 찾아가지 못한 화면 수다. `omitted`와 `twins`는 커도 정상이다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다. `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 이 단계의 입력 파일과 출력 파일 말고는 읽거나 고치지 않는다.
- 다른 단계의 일은 하지 않는다. 입력 파일이 없으면 만들지 말고, 어느 단계가 빠졌는지 알리고 끝낸다.
