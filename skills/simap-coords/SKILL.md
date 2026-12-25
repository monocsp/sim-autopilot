---
name: simap-coords
description: coords.json의 좌표를 파이썬 값(coords.py)으로 적는다. 좌표 자동화의 4단계. 기기를 건드리지 않는다.
---

# 4단계. 좌표 코드

- **받는 것**: `작업폴더/auto/번들ID/coords.json`
- **남기는 것**: `작업폴더/auto/번들ID/coords.py` (화면마다 클래스, 버튼마다 `(x, y)`)

## 하는 법

```
simap --json --dir 작업폴더 auto coords --app 번들ID
python3 -c "import sys; sys.path.insert(0, '작업폴더/auto/번들ID'); import coords; print(coords.SIZE, len(coords.PAGES))"
python3 -c "import json; print(len(json.load(open('작업폴더/auto/번들ID/coords.json'))['screens']))"
grep -c '^import\|^from' 작업폴더/auto/번들ID/coords.py      # 0이어야 한다
```
`coords.PAGES`는 화면 ID(`S1`…)에서 클래스로 가는 dict다. 클래스와 버튼의 이름은 화면의 글자를 그대로 쓴 것이라 한글일 수 있다.

## 끝났다고 보는 기준

`coords.py`가 다른 것을 불러오지 않고(import 줄이 0개) import된다. `len(coords.PAGES)`가 coords.json의 `screens` 길이와 같다.
coords.json의 `complete`가 false여도 그대로 만든다. 빠진 화면이 있을 수 있다는 것만 보고한다.

## 조심할 것

만들어진 파일을 고치지 않는다(다시 만들면 덮어쓴다).

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다. `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 이 단계의 입력 파일과 출력 파일 말고는 읽거나 고치지 않는다.
- 다른 단계의 일은 하지 않는다. 입력 파일이 없으면 만들지 말고, 어느 단계가 빠졌는지 알리고 끝낸다.
