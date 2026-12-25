"""앱 하나를 좌표 코드로 자동화하는 여덟 단계.

단계는 서로를 부르지 않고 파일로만 이어진다. 앞 단계가 남긴 파일이 있으면 그 단계만 따로 돌릴 수 있다.

    1 launch   앱을 켠다                          → launch.json
    2 capture  돌아다니며 화면을 찍는다           → .simap/maps/번들ID/map.json, S*.png
    3 locate   버튼의 자리와 좌표를 찾는다        → coords.json
    4 coords   좌표를 파이썬 값으로 적는다        → coords.py
    5 pages    화면별 버튼과 화면 사이의 길       → pages.py (+ simrun.py)
    6 automate 사람이 순서를 짠다                 → flows/이름.yaml
    7 script   순서를 좌표와 되풀이 조건의 코드로 → 이름.py
    8 run      끝나는 조건까지 되풀이             → runs/이름-시각.log

이 폴더의 모듈(locate, pygen, scriptgen, simrun)은 표준 라이브러리만 쓰고 서로도, simap의 다른
모듈도 불러오지 않는다. 주고받는 것은 JSON 문서뿐이다.
"""

STAGES = (
    ("launch", "앱 켜기", "launch.json"),
    ("capture", "화면 찍기", ".simap/maps/번들ID/map.json"),
    ("locate", "좌표 찾기", "coords.json"),
    ("coords", "좌표 코드", "coords.py"),
    ("pages", "화면별 코드", "pages.py"),
    ("automate", "순서 짜기", None),
    ("script", "스크립트", None),
    ("run", "되풀이 실행", None),
)
