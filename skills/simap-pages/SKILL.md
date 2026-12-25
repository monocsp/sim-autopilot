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
for sid, page in PAGES.items():                      # 어떤 화면이 있는지. 화면 ID는 앱마다 다르다
    risky = [name for name, b in page.buttons().items() if b.danger]
    print(sid, page.title, "덮개" if getattr(page, "overlay", False) else "", risky or "")
try:
    goto(PAGES["S5"])        # 앱을 켜고 그 화면까지 간다. 도착을 확인한다
    print(current().title)
except SimError as e:        # 못 가면 SimError(화면이 다르면 그 하위의 NotThere). 문구를 그대로 보고한다
    print("못 감:", e)
PY
```
`auto pages`의 결과: `pages_py`(화면별 코드), `runtime`(실행기 `simrun.py`).
`press(화면.버튼)`은 좌표를 누르고 가는 화면이 있으면 도착을 확인한다. `goto(화면)`은 길을 찾아 간다.

## 끝났다고 보는 기준

처음 화면에서 가장 여러 번 눌러야 닿는 화면 두세 곳(시트나 알림창도 센다)에 `goto`로 실제로 가진다. 못 간 화면이 있으면 오류 문구와 함께 보고한다. 확인이 끝나면 `launch()`로 앱을 처음 화면에 돌려 둔다.

## 조심할 것

`danger=True`인 버튼은 `press`가 막는다. `force=True`는 사용자가 시킨 때에만 쓴다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다. `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 이 단계의 입력 파일과 출력 파일 말고는 읽거나 고치지 않는다.
- 다른 단계의 일은 하지 않는다. 입력 파일이 없으면 만들지 말고, 어느 단계가 빠졌는지 알리고 끝낸다.
