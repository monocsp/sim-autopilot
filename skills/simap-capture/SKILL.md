---
name: simap-capture
description: 기기(iOS 시뮬레이터, 안드로이드 에뮬레이터, 웹 브라우저)에 띄운 앱을 돌아다니며 화면을 하나씩 찍어 화면 지도(map.json과 화면별 그림)를 만든다.
---

# 화면 찍기

- **받는 것**: 번들 ID, 작업 폴더, (있으면) 누르면 안 되는 버튼의 글자
- **남기는 것**: `작업폴더/.simap/maps/번들ID/map.json`과 화면별 PNG(`S1.png`…, 내리며 찍은 것은 `S6-1.png`…)

## 하는 법

```
simap --json --dir 작업폴더 auto capture --app 번들ID --yes --max-minutes 10
simap --json --dir 작업폴더 map show --brief --app 번들ID     # (선택) 만든 지도를 나중에 다시 볼 때. capture의 결과와 같은 내용
```
- 앱은 capture가 스스로 켠다.
- 누르면 안 되는 글자를 받았을 때만 `--skip 글자`를 글자마다 붙인다.
- 명령의 제한 시간을 `--max-minutes`보다 2분쯤 길게 잡는다. 도구의 제한 시간이 짧으면 `--max-minutes`를 그보다 작게 준다.
- stderr의 진행 줄은 읽지 않아도 된다. 실패했을 때만 본다.

## 끝났다고 보는 기준

`complete`가 true이고 `map.json`과 화면 수만큼의 `S*.png`가 폴더에 있다. false이면 `stop_reason`과 `pending[]`을 그대로 보고한다. 화면이 많은 앱이면 `--max-screens`(기본 30), `--max-actions`(기본 200), `--max-minutes`를 늘려 한 번 더 돌린다.

## 조심할 것

버튼을 실제로 누른다. 삭제·결제·로그아웃 같은 이름은 simap이 건너뛰지만, 그 밖에 누르면 안 되는 것은 `--skip`으로 준다. 눌러도 되는 앱이라는 말을 받지 못했으면 시작하기 전에 묻는다. 끝나면 `skipped[]`와 `external[]`을 보고한다.

`skipped[].kind`: `danger`(위험해 보이는 이름), `switch`, `textfield`, `disabled`(꺼진 버튼), `ambiguous`(같은 요소가 여럿이라 하나로 가리킬 수 없음), `twin`(모양이 같은 화면이라 하나만 눌러 봄).
`stats.omitted`는 번호만 다른 비슷한 줄(항목 1, 항목 2…)이라 하나만 눌러 본 수, `twins`는 모양이 같아 하나만 눌러 본 화면 수, `unreachable`은 다시 찾아가지 못한 화면 수다. `omitted`와 `twins`는 커도 정상이고, `skipped`와는 따로 센다. `screens[].actions`는 그 화면에서 찾은 누를 수 있는 것의 수다.
`ambiguous`나 `switch`처럼 눌러 보지 않은 것이 있어도 `complete`는 true일 수 있다. 풀려고 하지 말고 그대로 보고한다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다(진행 줄은 stderr로 나온다. 둘을 합쳐 받았다면 마지막 줄이 JSON이다). `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 여기에 적힌 받는 것과 남기는 것 말고는 읽거나 고치지 않는다.
- 이 일만 한다. 남긴 파일이 어디에 쓰이는지는 알 필요가 없고, 짐작해서 맞추지도 않는다. 받는 것이 없거나 이상하면 스스로 만들지 말고 무엇이 없는지 알리고 끝낸다.
