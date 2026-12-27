# 웹 데모

`demo/web/serve.sh` 실행 후 http://127.0.0.1:8799/pad/ 또는 http://127.0.0.1:8799/maze/ 접속. 외부 자원/프레임워크 없음.

정답: 계산기 21, 버튼판 53, 긴 목록 122, 설정 6 버튼 = 202개(탭 3개 및 Stepper의 두 버튼 제외). 비활성은 내보내기·저장 2개. 버튼 ID 123개, ID 없는 버튼 79개. 계산기는 64비트 정수, 순차 연산, 9자리 입력 제한.

종료 조건: score-button 10번 → goal-reached “목표 달성”. 칸 중복 클릭은 개수를 늘리지 않는다. 설정 적용은 세 카운터를 따로 올린다. delete-all을 피하고 danger-count가 그대로인지 확인한다. 긴 목록 60줄을 내려 bottom-button을 누르고 bottom-count를 확인한다. 위험 횟수만 재실행 후 유지한다.

ID 목록(범위 표기): score-button, score-label, goal-reached, danger-count, display, calc-clear, op-div, op-mul, op-sub, op-add, calc-equals, icon-star, icon-settings, icon-count, pressed-count, last-pressed, cell-A1~cell-H6, pad-clear, list-total, row-1-plus~row-60-plus, row-1-value~row-60-value, bottom-button, bottom-count, switch-sound, size-stepper, level-slider, level-label, apply-sound, apply-count, save-disabled, delete-all, sheet-close. 그 외 요소는 ID 없음.

버튼판 ID는 id와 data-testid가 같다. 390px/1280px 대응, 탭 이동 시 URL 유지, 설정은 모달 dialog. 목록 60줄은 모두 DOM에 있으며 목록 영역만 스크롤한다(iOS의 Lazy 목록과 차이). 아이콘은 SVG와 aria-label.

미로는 홈과 a~e의 6페이지. 홈→a→c→e 등 깊이 3 링크. 각 페이지 stamp-button/stamp-count(페이지 진입 시 0), c: delete-account(localStorage danger 증가, 피할 것), d: 외부 링크와 새 탭 링크, e: name-input/save-name/saved-name. 도장 1회 후 도장: 1, 이름 저장 후 저장됨: 입력값을 확인한다.
