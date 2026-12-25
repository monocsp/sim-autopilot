---
name: simap-coords
description: 좌표 문서(coords.json)를 좌표만 담은 파이썬 파일(coords.py)로 적는다. 기기를 쓰지 않는다.
---

# 좌표를 파이썬 값으로

- **받는 것**: `작업폴더/auto/번들ID/coords.json`
- **남기는 것**: `작업폴더/auto/번들ID/coords.py` (화면마다 클래스, 버튼마다 `(x, y)`)

## 하는 법

```
simap --json --dir 작업폴더 auto coords --app 번들ID
python3 -B -c "import sys; sys.path.insert(0, '작업폴더/auto/번들ID'); import coords; print(coords.SIZE, len(coords.PAGES))"
python3 -c "import json; d = json.load(open('작업폴더/auto/번들ID/coords.json')); print(d['size'], len(d['screens']), d['complete'])"
grep -c '^import\|^from' 작업폴더/auto/번들ID/coords.py      # 0이어야 한다 (0이면 grep의 종료 코드는 1이다. 정상)
```
`coords.PAGES`는 화면 ID(`S1`…)에서 클래스로 가는 dict다. 클래스와 버튼의 이름은 화면의 글자를 그대로 쓴 것이라 한글일 수 있다.

## 끝났다고 보는 기준

`coords.py`가 다른 것을 불러오지 않고(import 줄이 0개) import된다. `len(coords.PAGES)`가 coords.json의 `screens` 길이와 같고 `coords.SIZE`가 coords.json의 `size`와 같다. `screens`가 비어 있으면 받은 것이 이상한 것이니 만들지 말고 알린다.
coords.json의 `complete`가 false여도 그대로 만든다. 그렇다는 것만 보고한다.

## 조심할 것

만들어진 파일을 고치지 않는다(다시 만들면 덮어쓴다).

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다(진행 줄은 stderr로 나온다. 둘을 합쳐 받았다면 마지막 줄이 JSON이다). `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 여기에 적힌 받는 것과 남기는 것 말고는 읽거나 고치지 않는다.
- 이 일만 한다. 남긴 파일이 어디에 쓰이는지는 알 필요가 없고, 짐작해서 맞추지도 않는다. 받는 것이 없거나 이상하면 스스로 만들지 말고 무엇이 없는지 알리고 끝낸다.
