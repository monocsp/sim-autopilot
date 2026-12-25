---
name: simap-auto
description: iOS 시뮬레이터 앱 하나를 좌표 코드로 자동화하는 여덟 단계를 차례로 맡긴다. "이 앱을 자동화해 줘", "앱을 돌아다니며 좌표를 뽑아 스크립트로 만들어 줘" 같은 요청에 쓴다.
---

# simap 좌표 자동화: 여덟 단계

단계는 파일로만 이어진다. 단계마다 다른 에이전트(`agents/simap-*.md`)에게 맡기고, 넘기는 것은 **작업 폴더와 번들 ID**뿐이다.
앞 단계의 대화나 판단은 넘기지 않는다. 다음 단계는 앞 단계가 남긴 파일만 읽는다.

| 단계 | 에이전트·스킬 | 받는 파일 | 남기는 파일 |
|---|---|---|---|
| 1 앱 켜기 | `simap-launch` | (번들 ID) | `auto/번들ID/launch.json` |
| 2 화면 찍기 | `simap-capture` | | `.simap/maps/번들ID/map.json`, PNG |
| 3 좌표 찾기 | `simap-locate` | map.json | `auto/번들ID/coords.json` |
| 4 좌표 코드 | `simap-coords` | coords.json | `coords.py` |
| 5 화면별 코드 | `simap-pages` | coords.json, coords.py | `pages.py`, `simrun.py` |
| 6 순서 짜기 | `simap-automate` (또는 사람이 `simap ui`) | coords.json, 목표 | `flows/이름.yaml` |
| 7 스크립트 | `simap-script` | flows/이름.yaml, 끝나는 조건 | `auto/번들ID/이름.py` |
| 8 되풀이 실행 | `simap-loop` | 이름.py | `runs/이름-시각.log` |

## 맡기는 법

1. `simap --json --dir 작업폴더 auto status --app 번들ID`로 어디까지 됐는지 본다. `stages[]`의 `done`·`stale`과, 맨 바깥의 `next`(다음에 돌릴 명령).
2. 안 된 첫 단계의 에이전트를 부른다. 프롬프트에는 작업 폴더, 번들 ID, 그 단계에만 필요한 것(6단계의 목표, 7단계의 끝나는 조건)만 적는다.
3. 에이전트의 보고에서 "끝났다고 보는 기준"을 채웠는지 확인하고, `auto status`로 파일이 생겼는지 본다. 그다음 단계로 간다.
4. 시뮬레이터가 한 대면 1·2·5·6·7·8단계는 한 번에 하나만 돌린다(기기를 쓴다). 3·4단계는 기기를 쓰지 않는다.

1~5단계를 한 번에 돌려도 되면 `simap --json --dir 작업폴더 auto all --app 번들ID --yes`가 같은 파일을 남긴다.

## 사용자에게 먼저 물을 것

- 2단계는 버튼을 실제로 누른다. 실제 계정이나 지우면 안 되는 데이터가 있는 앱인지.
- 6단계의 목표와 끝나는 조건(몇 번, 몇 분, 화면에 무엇이 보이면).
