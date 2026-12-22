# simap

iOS 시뮬레이터에 띄운 앱을 탭·스와이프·입력으로 조작하는 순서를 만들어 두고, 스크립트로 반복 실행하는 도구입니다. 실행할 때 AI 에이전트는 쓰지 않습니다. 저장된 YAML을 파이썬이 그대로 재생합니다.

![플로우 만들기 화면](docs/report/img/u01-popover.png)

## 준비

macOS, Xcode(시뮬레이터 포함), Python 3.11 이상, [uv](https://docs.astral.sh/uv/)가 필요합니다.

```bash
git clone https://github.com/monocsp/sim-autopilot.git
cd sim-autopilot
uv sync
uv run simap setup     # AXe 2.3.0을 ~/.simap/tools에 내려받고 환경을 확인
```

`simap setup`은 시뮬레이터 입력에 쓰는 [AXe](https://github.com/cameroncooke/AXe)를 내려받습니다. 체크섬이 다르면 설치하지 않습니다.

켜진 시뮬레이터가 없으면 하나 켭니다.

```bash
uv run simap devices
uv run simap boot "iPhone 18 Pro"
```

## 데모 앱으로 첫 루프 돌리기

위 준비가 끝났다면 명령 세 개와 클릭 몇 번이면 됩니다.

```bash
./demo/build.sh
uv run simap install demo/build/SimapDemo.app --launch
uv run simap ui
```

브라우저에 화면이 열리면:

1. 왼쪽 시뮬레이터 화면에서 **더하기** 버튼을 누르고 **탭**을 고릅니다. 시뮬레이터에서 실제로 눌리고, 오른쪽에 스텝이 하나 쌓입니다.
2. 이름을 적고 **저장**을 누릅니다. `flows/이름.yaml` 파일이 생깁니다.
3. **이 플로우로 루프 등록…**을 누르고 횟수를 정한 뒤 **저장하고 시작**을 누릅니다.

루프 화면에서 진행률을 보고, 멈추고, 다시 시작할 수 있습니다.

![루프 등록 폼](docs/report/img/u06-loop-form.png)

## 세 가지 개념

| 이름 | 뜻 | 저장 위치 |
|---|---|---|
| 플로우 | 한 번 수행할 동작의 순서 | `flows/이름.yaml` |
| 루프 | 어떤 플로우를 어떤 규칙으로 반복할지 | `loops.yaml` |
| 실행 | 루프를 한 번 시작한 기록 | `.simap/runs/` |

플로우와 루프는 명령을 실행한 폴더(작업 폴더)에 저장됩니다. 다른 폴더를 쓰려면 `simap --dir 폴더 …`로 지정합니다. 플로우 하나로 루프를 여러 개 만들 수 있습니다.

## 루프 등록

웹 화면 말고 명령으로도 등록합니다. 여기부터는 `uv run simap`을 줄여 `simap`으로 적습니다.

```bash
# 20번 반복, 회차 사이 2초 쉬기
simap loop add 새로고침 --flow refresh --times 20 --pause 2

# "완료"가 보일 때까지, 최대 50번
simap loop add 완료까지 --flow refresh --until-visible 완료 --times 50

# 10분 동안 계속, 실패한 회차는 기록만 남기고 다음으로
simap loop add 십분 --flow refresh --max-minutes 10 --keep-going

# 옵션 없이 실행하면 하나씩 묻습니다
simap loop add
```

등록하지 않고 바로 돌릴 수도 있습니다. `--save-as`를 붙이면 그 설정을 루프로 등록한 다음 실행합니다. 이미 끝난 실행을 나중에 등록해 주는 옵션은 아닙니다.

```bash
simap run refresh --times 5
simap run refresh --times 5 --save-as 다섯번
```

### 반복 규칙의 뜻

- `--times N`: N번 시도합니다. 실패한 회차도 한 번으로 셉니다.
- `--until-visible`, `--until-gone`: 매 회차를 시작하기 전에 확인합니다. 처음부터 조건이 맞으면 한 번도 돌지 않고 끝납니다.
- `--pause 초`: 한 회차가 끝난 뒤 다음 회차를 시작하기까지 쉬는 시간입니다. "30초마다 시작"이 아닙니다.
- `--max-minutes 분`: 이 시간이 지나면 새 회차를 시작하지 않습니다. 돌고 있던 회차는 끝까지 돕니다.
- `--times`와 `--max-minutes` 중 하나는 꼭 있어야 합니다. 조건만 있고 끝이 없는 루프는 등록되지 않습니다.
- 조건을 걸었는데 횟수나 시간을 다 쓰도록 조건이 안 되면 "조건 미충족"으로 끝나고 종료 코드가 1입니다.

### 예약

루프에 예약을 붙이면 때가 됐을 때 백그라운드로 시작합니다. 웹 화면에서는 루프 등록 폼의 "예약"에서 고릅니다.

```bash
simap loop add 아침점검 --flow 점검 --times 3 --daily 09:00          # 매일 09:00
simap loop add 한번만 --flow 점검 --times 1 --at "2026-12-24 09:00"   # 한 번. --at 09:00은 다음에 오는 09:00
simap loop edit 아침점검 --every-minutes 30                           # 30분마다로 바꾸기
simap loop edit 아침점검 --no-schedule                                # 예약 없애기
simap scheduler                                                       # 예약을 실행하는 프로그램. 켜 두는 동안만 동작
```

예약은 `simap ui`나 `simap scheduler` 중 하나가 켜져 있고 컴퓨터가 깨어 있을 때만 실행됩니다. 둘을 같이 켜도 같은 예약이 두 번 시작되지는 않습니다.

- 예약 시각에 스케줄러가 꺼져 있었다면 나중에 몰아서 실행하지 않습니다. 5분 안에 켜졌을 때만 늦게라도 시작합니다.
- 그 시각에 기기가 다른 실행에 쓰이고 있으면 그 차례는 건너뛰고 이유를 남깁니다. `simap loop show 이름`이나 카드에서 봅니다.
- "N분마다"는 스케줄러가 그 예약을 처음 본 때부터 셉니다.
- 시각은 이 컴퓨터의 현지 시각입니다. 요일 지정은 없습니다.

## 실행과 중단

```bash
simap start 새로고침          # 터미널에서 진행을 보며 실행
simap start 새로고침 -b       # 백그라운드. 터미널을 닫아도 계속 돕니다
simap status 새로고침         # 몇 회차, 어느 스텝인지
simap stop 새로고침           # 이번 회차가 끝나면 멈춤
simap stop 새로고침 --now     # 회차 도중이라도 바로 멈춤
simap ls                      # 모든 루프와 최근 결과
```

터미널에서 돌릴 때는 Ctrl-C 한 번이 "이번 회차 후 멈춤", 두 번이 "지금 멈춤"입니다. 이미 보낸 탭은 되돌릴 수 없습니다.

한 기기에서는 실행 하나만 돕니다. 이미 도는 중이면 두 번째 시작은 거부되고 어떤 루프가 돌고 있는지 알려 줍니다.

실패한 회차가 하나라도 있으면 종료 코드가 1입니다. 실패하면 `.simap/runs/실행ID/`에 그 순간의 스크린샷(`fail-0003.png`)과 화면 요소 목록(`fail-0003.json`)이 남습니다.

## 플로우 파일

```yaml
app: dev.simap.demo        # launch가 실행할 앱의 번들 ID
steps:
  - launch
  - tap: 더하기                          # 글자 하나는 라벨
  - tap: {id: add-button}                # 접근성 id
  - tap: {label: 확인, type: Button, nth: 2}
  - long_press: {id: photo, seconds: 2}
  - type: 홍길동 Test
  - swipe: up                            # 손가락을 위로. down, left, right
  - swipe: {from: [0.5, 0.7], to: [0.5, 0.3], seconds: 0.5}   # 화면 비율
  - wait_visible: {id: result, timeout: 20}
  - wait_gone: 불러오는 중
  - expect_text: {id: count-label, equals: '횟수: 3'}         # contains도 가능
  - sleep: 1.5
  - press: home                          # lock, side-button, siri
  - press: enter                         # 키보드의 엔터. backspace, escape, tab
  - screenshot: 결과
```

요소를 못 찾으면 기본 10초까지 기다립니다. 파일 맨 위 `timeout:`이나 스텝의 `timeout:`으로 바꿉니다.

### 어떤 스텝이 성공하면 루프 끝내기

요소를 가리키는 스텝(`tap`, `long_press`, `wait_visible`, `wait_gone`, `expect_text`)에 두 가지를 붙일 수 있습니다.

```yaml
steps:
  - tap: 새로 고침
  - tap: {label: 예약하기, type: Button, optional: true, on_success: done}
```

- `optional: true`: 요소가 없으면 회차를 실패시키지 않고 이 스텝만 건너뜁니다. 따로 `timeout`을 적지 않으면 2초만 기다립니다. 요소가 여러 개라 고르지 못한 경우는 건너뛰지 않고 실패합니다.
- `on_success: done`: 이 스텝이 성공하면 남은 스텝과 회차를 돌지 않고 루프를 완료로 끝냅니다.
- `on_success: stop`: 성공하면 루프를 중단으로 끝냅니다. 오류 화면이 뜨면 멈추는 감시에 씁니다.

위 플로우를 `--times 100`으로 돌리면 "예약하기"가 나타나 눌린 회차에서 완료됩니다. 100회를 다 돌 때까지 한 번도 성공하지 못하면 "조건 미충족"으로 끝나고 종료 코드는 1입니다. 중단으로 끝나면 130입니다.

웹 화면에서는 스텝을 눌러 "요소가 없으면"과 "이 스텝이 성공하면"을 고릅니다.

`--until-visible`과의 차이: 그쪽은 회차를 시작하기 전에 화면만 확인하고, 이쪽은 회차 도중의 동작이 성공했는지로 끝냅니다.

### 요소를 가리키는 법

`id`가 가장 덜 깨집니다. 그다음이 `label`, 여럿일 때 `nth`, 마지막이 화면 비율 좌표 `point: [0.5, 0.8]`입니다. 웹 화면과 `simap tree`는 이 순서로 가장 나은 것을 추천합니다.

실행할 때는 적힌 조건만 봅니다. 조건에 맞는 요소가 없거나 둘 이상이면 그 스텝은 실패합니다. id로 못 찾았다고 좌표를 대신 누르는 일은 없습니다. 탭이나 입력도 한 번만 보냅니다. 눌렸는지 모르는 상태에서 다시 누르면 결제나 등록 버튼이 두 번 눌릴 수 있기 때문입니다.

터미널에서 플로우를 만들려면 `simap record 이름 --app 번들ID`를 씁니다. 화면 요소가 번호와 함께 나오고, 번호를 입력하면 탭합니다.

## 알아 둘 점

- iOS 시뮬레이터만 됩니다. 실제 기기와 Android는 지원하지 않습니다.
- 접근성 정보가 없는 화면(게임, 직접 그린 캔버스)은 요소가 잡히지 않아 좌표로만 조작할 수 있습니다.
- 한글 입력은 시뮬레이터 키보드에 한국어(두벌식)가 추가돼 있어야 합니다.
- `launch` 스텝(앱 실행)은 앱을 껐다 켤 뿐 상태를 초기화하지 않습니다. 로그인 상태나 저장된 데이터는 남습니다. 매 회차가 같은 상태에서 시작해야 하면 플로우 안에 되돌리는 스텝을 넣으세요.
- 예상하지 못한 팝업이 뜨면 그 회차는 실패합니다. 뜰 줄 아는 팝업은 `wait_visible`과 `tap`으로 닫는 스텝을 넣으세요.
- 시스템 권한 팝업은 여러 개가 이어서 뜨기도 합니다. "허용 안 함"을 누르는 플로우를 `--until-gone "허용 안 함" --times 5`로 돌리면 몇 개든 닫힙니다.
- 남이 만든 앱에서는 버튼과 그 안의 글자가 같은 라벨로 따로 잡히는 일이 흔합니다. 라벨만 쓰면 "2개입니다"로 실패하니 `id`나 `type: Button`을 함께 쓰세요.
- Safari나 웹뷰가 보여 주는 페이지 안의 요소는 잡히지 않습니다. 좌표로만 누를 수 있습니다.
- `type`은 키 입력만 보내고 입력칸에 들어갔는지는 확인하지 않습니다. 입력 뒤에 `wait_visible`이나 `expect_text`를 두세요.
- 웹 화면은 이 컴퓨터(127.0.0.1)에서만 열립니다.

## 테스트

```bash
uv run pytest                        # 단위 테스트 (시뮬레이터 불필요)

./demo/build.sh                      # 아래는 켜진 시뮬레이터 1대가 필요
SIMAP_E2E=1 uv run pytest tests/e2e -v
```

E2E에는 데모 앱 시나리오와 설정·미리 알림·지도·Safari 시나리오가 있습니다. 요구사항별 목록은 [docs/test-scenarios.md](docs/test-scenarios.md)에 있습니다.
