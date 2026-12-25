---
name: simap-pages
description: 좌표 문서와 좌표 파일에서 화면별 버튼과 화면 사이의 길을 담은 파이썬 코드(pages.py)를 만들고, 그 코드로 실제로 몇 화면까지 가 본다.
---

# 화면별 코드

- **받는 것**: `작업폴더/auto/번들ID/coords.json`, `coords.py`
- **남기는 것**: `pages.py`, `simrun.py` (같은 폴더)

## 하는 법

```
simap --json --dir 작업폴더 auto pages --app 번들ID
cd 작업폴더/auto/번들ID && python3 - <<'PY'
from pages import *
for sid, page in PAGES.items():                      # 어떤 화면이 있는지. 화면 ID는 앱마다 다르다
    risky = [name for name, b in page.buttons().items() if b.danger]
    print(sid, page.title, f"{page.depth}번 눌러 닿음", "덮개" if getattr(page, "overlay", False) else "", risky or "")
far = sorted(PAGES.values(), key=lambda p: -p.depth)[:3]       # 가장 여러 번 눌러야 닿는 화면들
for page in far:
    try:
        goto(page)           # 그 화면까지 간다. 도착을 확인한다
        print("도착:", current().title)
    except SimError as e:    # 못 가면 SimError(화면이 다르면 그 하위의 NotThere). 문구를 그대로 보고한다
        print("못 감:", page.title, e)
launch()
print("끝난 화면:", current().title if current() else "알 수 없음")   # current()는 알 수 없으면 None
PY
```
`goto`와 `press`는 누른 버튼과 좌표를 한 줄씩 찍는다(`print`와 섞여 보일 수 있다). 남긴 `pages.py`는 읽어도 된다.
`auto pages`의 결과: `pages_py`(화면별 코드), `runtime`(그 코드가 쓰는 실행기 `simrun.py`).
`press(화면.버튼)`은 좌표를 누르고 가는 화면이 있으면 도착을 확인한다. `goto(화면)`은 길을 찾아 간다. 앱이 이미 어느 화면에 있으면 거기서부터 가고, 어디인지 알 수 없으면 앱을 다시 켠다.

## 끝났다고 보는 기준

처음 화면에서 가장 여러 번 눌러야 닿는 화면 두세 곳(시트나 알림창도 센다)에 `goto`로 실제로 가진다. 못 간 화면이 있으면 오류 문구와 함께 보고한다. 확인이 끝나면 `launch()`로 앱을 처음 화면에 돌려 둔다.

## 조심할 것

`danger=True`인 버튼은 `press`가 막는다. `force=True`는 사용자가 시킨 때에만 쓴다. 확인하려고 화면을 오가는 것 말고는 버튼을 누르지 않는다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다(진행 줄은 stderr로 나온다. 둘을 합쳐 받았다면 마지막 줄이 JSON이다). `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 여기에 적힌 받는 것과 남기는 것 말고는 읽거나 고치지 않는다.
- 이 일만 한다. 남긴 파일이 어디에 쓰이는지는 알 필요가 없고, 짐작해서 맞추지도 않는다. 받는 것이 없거나 이상하면 스스로 만들지 말고 무엇이 없는지 알리고 끝낸다.
