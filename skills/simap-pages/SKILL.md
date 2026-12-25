---
name: simap-pages
description: 화면별 버튼과 화면 사이의 길을 파이썬 코드(pages.py)로 만들고, 실제로 한 화면까지 가 본다. 좌표 자동화의 5단계.
---

# 5단계. 화면별 코드

- **받는 것**: `coords.json`, `coords.py`
- **남기는 것**: `pages.py`, `simrun.py` (같은 폴더)

## 하는 법

```
simap --json --dir 작업폴더 auto pages --app 번들ID
cd 작업폴더/auto/번들ID && python3 - <<'PY'
from pages import *
goto(PAGES["S3"])            # 앱을 켜고 그 화면까지 간다. 도착을 확인한다
print(current().title)
PY
```
`press(화면.버튼)`은 좌표를 누르고 가는 화면이 있으면 도착을 확인한다. `goto(화면)`은 길을 찾아 간다.

## 끝났다고 보는 기준

깊은 화면 두세 곳에 `goto`로 실제로 가진다. 못 간 화면이 있으면 오류 문구와 함께 보고한다.

## 조심할 것

`danger=True`인 버튼은 `press`가 막는다. `force=True`는 사용자가 시킨 때에만 쓴다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다. `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 이 단계의 입력 파일과 출력 파일 말고는 읽거나 고치지 않는다.
- 다른 단계의 일은 하지 않는다. 입력 파일이 없으면 만들지 말고, 어느 단계가 빠졌는지 알리고 끝낸다.
