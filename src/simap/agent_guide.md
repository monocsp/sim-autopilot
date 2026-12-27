# simap 에이전트 안내

simap은 iOS 시뮬레이터, 안드로이드 에뮬레이터, 웹 브라우저(Chrome)의 앱을 누르고 밀고 입력하는 명령줄 도구다. 실행에는 LLM이 끼지 않는다.
에이전트는 화면을 읽어 플로우(YAML)를 쓰고, simap이 그 플로우를 그대로 되풀이한다.

## 규칙

- 모든 명령에 `--json`을 붙인다(명령 앞이든 뒤든). stdout에는 JSON 한 줄만 나오고, 표나 진행 글은 나오지 않는다.
  - 성공: `{"ok": true, "exit": 0, ...}` / 실패: `{"ok": false, "exit": 1, "error": "이유"}`
  - 종료 코드: 0 성공, 1 실패, 2 인자 오류, 130 중단됨. `auto run`은 한도까지 돌고도 조건을 못 채우면 3.
- 실패하면 stderr에도 오류가 한 줄 나온다. stdout만 읽어 파싱한다(`2>&1`로 합치지 않는다).
- `--dir 폴더`로 작업 폴더를 정한다. 플로우는 `폴더/flows/이름.yaml`, 실행 기록은 `폴더/.simap/runs/`에 쌓인다.
- 묻는 명령은 쓰지 않는다: `simap record`, 옵션 없는 `simap loop add`, `--yes` 없는 `simap explore`.
- 조작은 실제로 일어나고 되돌릴 수 없다. simap은 눌렀는지 모를 때 다시 누르지 않는다. 에이전트도 실패한 `do`를
  화면을 다시 읽지 않고 되풀이하지 않는다.
- 삭제·결제·로그아웃처럼 되돌릴 수 없는 버튼은 사용자가 시킨 때에만 누른다.

## 1. 준비 확인

```
simap --json doctor          # axe, booted[], input_locked[]
simap --json devices --booted   # 켜진 기기. 없으면 --booted를 빼고 목록을 본 뒤 simap boot "기기 이름"
simap --json apps            # 설치한 앱의 name, bundle (--all이면 기본 앱도)
simap --json install 경로.app --launch
```

`doctor`가 실패하고 `axe`가 false이면 `simap setup`을 한 번 돌린다(도구를 내려받으므로 사용자에게 먼저 알린다).

## 2. 화면 읽기

```
simap --json tree --shot /절대/경로/now.png
```

`elements[]`의 각 항목: `n`, `type`, `id`, `label`, `value`, `enabled`, `frame [x, y, w, h]`, `on_screen`, `selector`.
`selector`는 지금 화면에서 그 요소 하나만 가리키도록 simap이 고른 것이니 플로우에 그대로 옮겨 적는다.
같은 요소라도 화면에 따라 추천이 달라질 수 있다(다른 화면에 같은 라벨이 또 있으면 id를 고른다). 여러 화면에서
누르는 요소는 `id`가 있으면 `id`를 쓴다. `on_screen`이 false이면 화면 밖에 있어 누를 수 없으니 `scroll_to`를 먼저 둔다.
`--shot`은 생략할 수 있다. 요소 목록으로 화면을 알 수 없을 때(이미지, 웹뷰, 게임)만 찍어서 본다.

## 3. 한 번 해 보기

```
simap --json do 'launch: dev.simap.demo'
simap --json do 'tap: {id: add-button}'
simap --json do 'type: 홍길동'
simap --json do 'swipe: up'
simap --json do 'expect_text: {id: count-label, equals: "횟수: 1"}' --timeout 5
```

스텝 문법은 플로우 파일의 한 줄과 같다(YAML이나 JSON). `do`는 그 스텝을 지금 화면에 한 번 실행하고 끝난다.
`--tree`를 붙이면 실행한 뒤의 화면(`screen`, `elements`)을 함께 주므로 `tree`를 따로 부르지 않아도 된다.
화면이 늦게 바뀌는 조작이면 바뀌기 전의 화면이 올 수 있으니, 기대한 요소가 없으면 `tree`로 다시 읽는다.
`launch`는 화면이 바뀔 때까지 최대 5초 기다린다. 그래도 그대로면 `stale: true`가 붙는다.

## 4. 플로우 쓰기

```yaml
app: dev.simap.demo        # launch가 실행할 앱
steps:
  - launch                 # 맨 앞에 둔다. 없으면 실행할 때의 화면에서 시작한다. `launch: 번들ID`로 다른 앱도 된다
  - tap: {id: add-button}
  - tap: {label: 확인, type: Button, nth: 2}
  - long_press: {id: photo, seconds: 2}
  - type: 홍길동 Test
  - swipe: up              # 손가락을 위로. down, left, right
  - scroll_to: {label: 이용 약관}       # 보일 때까지 아래로 내림. max: 10
  - wait_visible: {id: result, timeout: 20}
  - wait_gone: 불러오는 중              # 글자 하나는 label
  - expect_text: {id: count-label, equals: '횟수: 3'}   # contains도 가능
  - sleep: 1.5
  - press: home            # lock, enter, backspace, escape, tab
  - screenshot: 결과
```

- 요소는 `id` → `label` → `label`+`type` → `nth` → `point: [0.5, 0.8]`(화면 비율) 순으로 덜 깨진다.
- 조건에 맞는 요소가 없거나 둘 이상이면 그 스텝은 실패한다. 다른 방법으로 대신 누르지 않는다.
  예외 하나: 버튼과 그 안의 글자처럼 한 요소가 나머지를 모두 품고 있으면(화면 높이의 1/4 이하) 바깥 요소 하나로 본다.
  그래서 `tree`에 같은 라벨이 Button과 StaticText로 겹쳐 나와도 `label`만으로 눌린다.
- `launch`는 앱을 껐다 켠다. 메모리의 상태와 화면 위치는 처음으로 돌아가지만, 앱이 저장해 둔 데이터와 로그인은 남는다.
- 요소는 기본 10초까지 기다린다. 화면이 바뀌는 조작 뒤에는 `sleep` 대신 `wait_visible`을 둔다.
- `expect_text`는 요소의 `label`과 `value` 중 하나라도 맞으면 통과한다. 입력칸의 내용은 `value`에 있다.
- 끝에는 `expect_text`나 `wait_visible`을 두어 정말 됐는지 확인한다. `tap`과 `type`은 보내기만 하고 확인하지 않는다.
- `optional: true`는 요소가 없으면 건너뛰고, `on_success: done`은 그 스텝이 성공하면 루프를 완료로 끝낸다.

저장과 검사:

```
simap --json flow check 파일.yaml            # 문법만 검사. 기기를 건드리지 않음
simap --json flow add 파일.yaml --name 이름   # 작업 폴더에 저장 (--force로 덮어쓰기, 파일 대신 -는 표준 입력)
simap --json flow list | show 이름 | rm 이름      # show의 yaml이 파일 내용이다. 고쳐서 flow add --force로 다시 넣는다
```

`flow check`와 `flow add`의 `notes[]`는 문법은 맞지만 잘못 돌기 쉬운 곳이다(확인 없이 끝남, 조작 바로 뒤의 스크린샷 등).
비어 있지 않으면 고친다. `--name`을 주지 않으면 파일 이름이 플로우 이름이 된다.

## 5. 실행

```
simap --json run 이름                       # 1회
simap --json run 이름 --times 5 --pause 1   # 5회. --keep-going이면 실패해도 계속
simap --json run 이름 --until-visible "목표 달성" --max-minutes 10
```

결과의 `run`: `status`(done 완료, failed 실패, stopped 중단, exhausted 조건 미충족), `iteration`, `ok`, `failed`,
`failures[]`(`iteration`, `step`, `label`, `error`, `target`, `candidates[]`, `screenshot_path`, `elements_path`),
`last_steps[]`, `run_dir`, `screenshots[]`.
`candidates`는 실패한 순간의 화면에서 `target`과 이름이 비슷했던 요소다(`type`, `id`, `label`, `selector`). 띄어쓰기나
오타 때문에 못 찾은 것이면 그 `selector`로 바꾼다. 비어 있으면 그 화면에 비슷한 것이 없었다는 뜻이니 화면부터 다시 본다.
`last_steps`는 마지막 회차의 스텝별 기록이다(`step`, `label`, `result` ok·fail·skip, `seconds`, `expect_text`가 읽은 `read`).
`screenshots`는 `screenshot` 스텝이 남긴 PNG의 경로다. `elements_path`의 JSON은 실패한 순간의 요소 배열이다
(`type`, `id`, `label`, `value`, 위치. `selector`는 없다). `status`가 done이어도 화면이 맞는지는 플로우의
확인 스텝만큼만 보장되니, 중요한 결과는 `expect_text`로 확인하거나 스크린샷을 열어 본다.
실패하면 `run_dir` 안의 `screenshot`(PNG)과 `elements`(JSON)가 실패한 순간의 화면이다. `error`와 함께 읽고
그 스텝을 고친 뒤 `flow add --force`로 다시 저장해 돌린다.

오래 도는 것은 루프로 등록해 백그라운드로 돌린다.

```
simap --json loop add 루프이름 --flow 플로우이름 --times 200 --keep-going
simap --json start 루프이름 -b      # run.run_id, run.run_dir
simap --json status 루프이름 --wait 120   # 끝날 때까지 최대 120초 기다렸다가 알려 줌. 아직이면 run.status가 running
simap --json stop 루프이름 --now
simap --json loop list | show 루프이름 | edit 루프이름 --times 50 | rm 루프이름
```

멈춘 루프를 다시 `start`하면 이어서가 아니라 처음(0회)부터 새 실행으로 돈다. `status`는 가장 최근 실행만 보여 주고,
지난 실행은 `loop show`의 `runs[]`에 있다. 루프 이름은 플로우 이름과 따로 관리된다(같아도 된다). `loop add`에는 `--times`나 `--max-minutes` 중 하나가 꼭 있어야 한다.

기기 하나에서는 한 번에 하나만 실행된다. 다른 실행이 있으면 오류로 알려 준다.

## 6. 앱을 모를 때: 탐색

```
simap --json explore --app 번들ID --yes --max-minutes 5 --skip 저장 --skip 공유
simap --json map show --brief --app 번들ID          # 화면 목록(id, title, path), skipped[], external[], pending[], complete
simap --json map show --screen S3 --app 번들ID      # 화면 하나: 무엇을 누르면 어디로 가는지 (제목으로도 찾음)
simap --json map show --app 번들ID                  # 지도 전체 (수십 KB)
simap --json map flow S3 이름 --app 번들ID           # S3 화면까지 가는 플로우를 저장
```

탐색은 버튼을 실제로 누른다. 이름이 위험해 보이는 버튼(삭제, 결제, 로그아웃 등)만 누르지 않고 기록한다.
"저장", "공유", 외부 링크처럼 이름으로 걸러지지 않는 버튼은 눌린다. 누르면 안 되는 것이 더 있으면
`--skip 글자`를 여러 번 준다(이름이나 id에 그 글자가 들면 누르지 않는다). 실제 계정이나 지우면 안 되는 데이터가
있는 앱이면 사용자에게 먼저 묻는다. 탐색 뒤에는 `skipped[]`(누르지 않은 것과 이유)와 `external[]`(다른 앱으로 나간 것)을 확인한다.

- `explore`는 `--max-minutes`를 거의 다 쓴다. 명령의 제한 시간을 그보다 길게 잡는다. 도는 동안 stdout은 비어 있고,
  새 화면을 찾을 때마다 stderr에 한 줄씩 나온다. 탐색은 루프가 아니어서 `status`에 나오지 않는다.
- `map show`의 `map.screens[]`: `id`(S1…), `title`, `actions[]`. 각 action의 `result`는 도착한 화면의 id이거나
  `same`(화면이 그대로), `skipped`(누르지 않음. `reason`에 이유), `external`(다른 앱으로 나감), `unreachable`,
  `pending`(한도 때문에 아직 안 눌러 봄)이다. `skipped`에는 `selector`가 없을 수 있다.
- `complete`가 true이면 눌러 보기로 한 것을 모두 눌러 본 지도다. false이면 한도나 오류로 도중에 끝났고,
  `stop_reason`에 이유가, `pending[]`에 아직 못 눌러 본 것이 있다.
- `skipped[].kind`: `danger`(이름이 위험해 보이거나 `--skip`에 걸림. `word`가 걸린 글자), `switch`, `textfield`,
  `disabled`, `ambiguous`(같은 요소가 여럿), `other`.
- `stats.omitted`는 번호만 다른 비슷한 줄(항목 1, 항목 2…)이라 하나만 눌러 보고 생략한 수다.
- action의 `scroll: true`는 내려야 보이는 요소, `tab: true`는 탭 막대의 단추, `assumed: true`는 눌러 보지 않고
  같은 단추가 다른 화면에서 간 곳으로 미루어 적은 것이다(탭 막대에 주로 붙는다).

## 7. 좌표 코드로 자동화: `simap auto`

앱 하나를 여덟 단계로 자동화한다. 단계는 파일로만 이어져서, 앞 단계의 파일이 있으면 그 단계만 따로 돌릴 수 있다.

```
simap --json auto status --app 번들ID      # stages[]의 done·stale과 next(다음에 돌릴 명령)
simap --json auto launch --app 번들ID      # 1. 앱 켜기            → auto/번들ID/launch.json
simap --json auto capture --app 번들ID --yes   # 2. 화면 찍기 (explore와 같음. 버튼을 실제로 누름)
simap --json auto locate --app 번들ID      # 3. 버튼의 자리와 좌표  → coords.json
simap --json auto coords --app 번들ID      # 4. 좌표를 파이썬 값으로 → coords.py
simap --json auto pages --app 번들ID       # 5. 화면별 버튼과 길    → pages.py, simrun.py
                                           # 6. 순서 짜기: 플로우를 저장한다 (4절, 또는 사람이 simap ui)
simap --json auto script 플로우이름 --until-visible id=goal --times 50   # 7. 좌표를 재서 → 플로우이름.py
simap --json auto run 플로우이름           # 8. 끝나는 조건까지 되풀이 (iterations, passed, failed)
simap --json auto stop [스크립트이름]      # 돌고 있는 스크립트 멈추기 (하던 누르기까지만 하고 끝 줄을 남김. python3로 직접 돌린 것도 멈춘다)
simap --json auto all --app 번들ID --yes   # 1~5를 한 번에
```

- `coords.json`의 `screens[].points[]`: `name`(코드에서 쓰는 이름), `label`, `x`, `y`, `frame`, `swipes`(맨 위에서 몇 번 내린
  자리인지), `kind`(go 다른 화면으로, stay 그대로, skip 탐색이 누르지 않음, alike 번호만 다른 비슷한 것, untried), `to`, `selector`,
  `danger`, `check`(selector가 없을 때 그 자리에 있어야 할 것). 같은 이름의 버튼이 여럿이어도 자리마다 하나씩 들어 있다.
- `pages.py`를 쓰는 코드는 그 폴더에서 돌린다: `from pages import *` 뒤에 `goto(화면)`, `press(화면.버튼)`, `tap(x, y, id=…)`,
  `visible(id=…)`, `read(id=…)`, `loop(once, until=…, times=…, minutes=…)`. `press`는 `danger=True`인 버튼을 막고, 확인 없는 `tap(x, y)`도 그 버튼의 자리(적어 둔 좌표의 22pt 안, 또는 지금 화면에 보이는 그 버튼의 안)는 누르지 않는다(`force=True`로만).
  `goto`는 앱이 이미 어느 화면에 있는지 알아보고(`whereami()`) 거기서부터 간다. 알 수 없으면 앱을 다시 켠다.
- `auto script`는 좌표를 재려고 플로우를 실제로 한 번 돌린다. 끝나는 조건(`--times`, `--max-minutes`, `--until-visible`,
  `--until-gone`, `--loop 루프이름`)이 없으면 만들지 않는다.
- 만든 스크립트는 simap 없이 `python3 이름.py`로도 돈다(`simrun.py`와 AXe만 필요). 좌표 옆의 `id=`·`label=`은 그 자리에
  있어야 할 요소다. 화면이 다르면 누르지 않고 실패하고, 요소가 다른 자리로 옮겨 갔으면 따라가 누른 뒤 알린다(`--strict`면 실패).
- `auto run`의 `status`: done, exhausted(한도까지 돌았지만 조건을 못 채움), failed, stopped. 기록은 `log`, 마지막 줄들은 `tail`.
  끝나는 규칙은 루프(5절)와 같다: 화면 조건은 회차 전마다 보고, 화면 조건이나 끝내기 스텝이 있을 때 한도에 닿으면 exhausted,
  한도만 있으면 한도까지 돈 것이 done이다. 로그에는 누른 좌표가 `누름 (x, y)`로 남는다.
- 누르기 전에 확인하는 것: 그 화면인지(`anchor`), 그 자리에 그 요소가 있는지, 시트나 알림창에 덮이지 않았는지, 화면 크기가 잰 때와
  같은지. 하나라도 아니면 누르지 않고 실패한다. `goto`는 탐색이 실제로 눌러 본 길만 쓴다(`assumed=True`인 길은 `goto(화면, assumed=True)`).
- 조건만 바꿔 다시 만들 때는 `auto script 이름 --reuse`(기기를 쓰지 않음).
- `python3 이름.py`로 직접 돌려도 simap과 같은 기기 잠금을 잡는다. 도는 동안 다른 simap 명령은 그 기기를 쓰지 못한다.
- 단계마다 다른 에이전트에게 맡기려면 저장소의 `skills/simap-auto`와 `agents/simap-*.md`를 쓴다.

## 8. 기기의 종류: iOS, 안드로이드, 웹

명령은 같고 기기 ID와 앱 자리에 적는 것만 다르다. `devices`의 `platform`이 `ios`, `android`, `web` 가운데 하나다.

| 종류 | `--device` | 앱 | 더 쓰는 `press` 버튼 |
| --- | --- | --- | --- |
| iOS 시뮬레이터 | UDID나 이름 | 번들 ID | `home`, `lock`, `side-button`, `siri` |
| 안드로이드 에뮬레이터 | `emulator-5554`, 꺼진 것은 `avd:이름` | 패키지 이름 | `home`, `back`, `recent`, `lock` |
| 웹 브라우저 | `web:desktop`, `web:mobile` | 주소 (`example.com/page`) | `back`, `reload`, `home` |

```
simap --json boot web:desktop                 # 전용 프로필의 Chrome을 연다. 창 없이: 환경 변수 SIMAP_WEB_HEADLESS=1
simap --json do "launch: example.com/page" --device web:desktop
simap --json tree --device emulator-5554
simap --json shutdown web:desktop             # 켠 것은 끝나면 끈다. 사용자가 켜 둔 기기는 끄지 않는다
```

- 켜진 기기가 여러 대면 명령마다 `--device`를 붙이거나 환경 변수 `SIMAP_DEVICE`에 기기 ID를 넣어 둔다.
- 웹의 플로우는 `app: "주소"`로 적는다. `auto`의 `--app`에도 주소를 적는다.
- 안드로이드의 `type`은 영문·숫자·기호만 된다. 요소의 `id`는 resource-id의 `:id/` 뒷부분이다.
- 웹 요소의 `id`는 `data-testid`, `id`, `name` 순으로 처음 있는 것이다. 탭(`role=tab`)과 라디오는 `RadioButton`,
  `<dialog>`는 `Sheet`, 링크는 `Link`로 읽힌다.

## 막혔을 때

- `error`에 "입력이 잠겨"가 있으면: `tree --shot`으로 화면이 멀쩡한지 본 뒤 `simap doctor --unlock-input`.
  되풀이되면 사용자에게 시뮬레이터를 껐다 켜 달라고 한다.
- "조건에 맞는 요소가 N개": `tree`의 `selector`를 쓰거나 `type`, `nth`를 더한다.
- "요소가 없습니다": `tree`로 지금 화면을 읽는다. 아래에 있으면 `scroll_to`, 늦게 뜨면 `timeout`을 늘린다.
- Safari나 웹뷰 안의 요소는 잡히지 않는다. 스크린샷을 보고 `point`로 누른다.
- 한글 입력에는 시뮬레이터 키보드에 한국어(두벌식)가 추가돼 있어야 한다.
