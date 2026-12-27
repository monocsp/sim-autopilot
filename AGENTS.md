# 에이전트용 안내

## simap을 도구로 쓰려면

`simap guide`를 실행해 나오는 안내를 따른다. 설치된 버전에 맞는 내용이 나온다. 어느 명령에나 `--json`을 붙이면
결과가 stdout에 JSON 한 줄로 나온다.

```
uv tool install git+https://github.com/monocsp/sim-autopilot   # 또는 저장소에서 uv sync 뒤 .venv/bin/simap
simap --json doctor
simap guide
```

Claude Code에서는 `skills/simap` 폴더를 `~/.claude/skills/`나 프로젝트의 `.claude/skills/`에 복사하면 스킬로 잡힌다.

## 이 저장소를 고치려면

- 단위 테스트: `.venv/bin/python -m pytest tests -q` (시뮬레이터 없이 돈다)
- 실제 시뮬레이터 시나리오: `SIMAP_E2E=1 .venv/bin/python -m pytest tests/e2e -q` (켜진 시뮬레이터와 데모 앱 필요, 20분쯤)
- 안드로이드·웹 시나리오: `SIMAP_E2E=1 .venv/bin/python -m pytest tests/e2e/test_other_platforms.py -q` (웹은 Chrome만 있으면 되고,
  안드로이드는 켜진 에뮬레이터 한 대와 `./demo/android/build.sh`로 만든 APK가 필요하다). 켜진 기기가 여러 대면 iOS 시나리오에는
  `SIMAP_DEVICE=시뮬레이터UDID`를 붙인다.
- 기기를 다루는 층은 셋이다: `backend.py`(iOS, AXe), `backend_android.py`(adb), `backend_web.py`(Chrome 원격 디버깅). `MultiBackend`가
  기기 ID의 모양으로 고른다. `auto/simrun.py`에는 안드로이드·웹 조작의 복사본이 있다(다른 모듈을 불러오지 않는 규칙 때문). 한쪽을
  고치면 다른 쪽도 고친다.
- 웹 화면은 `src/simap/web/index.html` 한 파일이다.
- 에이전트 안내의 원본은 `src/simap/agent_guide.md`다. 명령을 바꾸면 함께 고친다.
- 좌표 자동화의 단계 모듈(`src/simap/auto/`의 locate, pygen, scriptgen, simrun)은 표준 라이브러리만 쓰고 서로를 불러오지
  않는다. 주고받는 것은 JSON 문서뿐이고, 잇는 일은 `src/simap/auto_cli.py`가 한다. 테스트가 이 규칙을 검사한다.
- 단계별 스킬은 `skills/simap-*`, 단계별 에이전트 정의는 `agents/simap-*.md`다. 명령이나 파일 이름을 바꾸면 함께 고친다.
- 단계별 스킬과 에이전트 정의에는 그 일의 받는 것, 남기는 것, 명령, 기준만 적는다. 몇 번째 단계인지, 다른 단계가 무엇을 하는지,
  남긴 파일이 어디에 쓰이는지는 적지 않는다(특히 앞쪽 다섯에는 자동화·스크립트·되풀이라는 말을 쓰지 않는다). 순서를 아는 것은
  `skills/simap-auto`뿐이다. 테스트가 이 규칙을 검사한다.
