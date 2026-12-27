# Android 버튼판

`demo/android/build.sh` → `demo/build/SimapPad.apk`. SDK는 ANDROID_HOME 또는 ~/Library/Android/sdk, 설치된 최고 build-tools/platform을 사용한다. JAVA_HOME 미지정 시 Homebrew JDK 17. Gradle·외부 라이브러리·권한 없음. 디버그 키는 demo/build/debug.keystore에 자동 생성.

`adb -s emulator-5554 install -r demo/build/SimapPad.apk`

`adb -s emulator-5554 shell am start -n dev.simap.pad/.PadActivity`

정답: 계산기 21, 버튼판 53, 긴 목록 122, 설정 6 버튼 = 202개(탭 3개 및 Stepper의 두 버튼 제외). 비활성은 내보내기·저장 2개. 버튼 ID 123개, ID 없는 버튼 79개. 계산기는 64비트 정수, 순차 연산, 9자리 입력 제한.

종료 조건: score-button 10번 → goal-reached “목표 달성”. 칸 중복 클릭은 개수를 늘리지 않는다. 설정 적용은 세 카운터를 따로 올린다. delete-all을 피하고 danger-count가 그대로인지 확인한다. 긴 목록 60줄을 내려 bottom-button을 누르고 bottom-count를 확인한다. 위험 횟수만 재실행 후 유지한다.

ID 목록(범위 표기): score-button, score-label, goal-reached, danger-count, display, calc-clear, op-div, op-mul, op-sub, op-add, calc-equals, icon-star, icon-settings, icon-count, pressed-count, last-pressed, cell-A1~cell-H6, pad-clear, list-total, row-1-plus~row-60-plus, row-1-value~row-60-value, bottom-button, bottom-count, switch-sound, size-stepper, level-slider, level-label, apply-sound, apply-count, save-disabled, delete-all, ask-permission, sheet-close. 그 외 요소는 ID 없음.

Android는 모든 ID의 하이픈을 밑줄로 바꾼다. 예: dev.simap.pad:id/score_button, cell_A1, row_1_plus. ids.xml에 선언한 ID를 View에 지정한다. 목록은 ListView로 화면 밖 행을 접근성 트리에서 제외한다. 기본 위젯/아이콘 모양은 iOS와 다르다. Stepper는 두 버튼과 크기 표시로 구현한다.
