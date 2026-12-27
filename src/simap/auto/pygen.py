"""4·5단계. 좌표 문서(coords.json)를 파이썬 코드로 적는다.

4단계 coords_py는 좌표 값만 있는 모듈을, 5단계 pages_py는 화면별 버튼과 화면 사이의 길을 만든다.
입력은 3단계가 남긴 문서 하나다.
"""

from __future__ import annotations

KIND_NOTE = {"stay": "화면이 그대로", "skip": "탐색 때 누르지 않음", "untried": "눌러 보지 않음",
             "external": "다른 앱으로 나감", "unreachable": "탐색 때 닿지 못함"}


SUPPORTED = (1,)


class GenError(Exception):
    pass


def _check(doc: dict) -> None:
    if doc.get("version") not in SUPPORTED:
        raise GenError(f"coords.json의 버전({doc.get('version')})을 읽을 수 없습니다. 좌표를 다시 찾으세요 (simap auto locate)")
    for key in ("app", "size", "screens", "stamp"):
        if key not in doc:
            raise GenError(f"coords.json에 {key}이(가) 없습니다. 좌표를 다시 찾으세요 (simap auto locate)")


def _num(v: float) -> str:
    return f"{v:g}"


def _line(text) -> str:
    """주석과 설명에 넣을 글자. 줄바꿈이 코드 밖으로 새지 않게 한 줄로 만든다."""
    return " ".join(str(text).split())


def _note(point: dict, names: dict) -> str:
    parts = []
    if point["kind"] == "go":
        parts.append(f"→ {names.get(point['to'], point['to'])}" + (" (추정)" if point.get("assumed") else ""))
    elif point["kind"] == "alike":
        parts.append(f"‘{point.get('like')}’과(와) 비슷한 것 (눌러 보지 않음)")
    elif point["kind"] in KIND_NOTE:
        reason = point.get("reason")
        if point["kind"] == "skip" and reason:
            reason = f"탐색 때 누르지 않음: {reason}"  # 탐색이 그랬다는 것이지, press가 막는다는 뜻이 아니다
        parts.append(reason or KIND_NOTE[point["kind"]])
    if point.get("swipes"):
        parts.append(f"{point['swipes']}번 내린 자리")
    if point.get("label") and point["label"] != point["name"]:
        parts.append(f"“{point['label']}”")
    return _line(" · ".join(parts))


def coords_py(doc: dict) -> str:
    """좌표만 담은 모듈. 다른 것을 불러오지 않는다."""
    _check(doc)
    names = {s["id"]: s["name"] for s in doc["screens"]}
    out = [
        '"""화면별 버튼 좌표. simap이 화면 지도에서 만든 파일이다 (simap auto coords).',
        "",
        f"앱 {doc['app']} · 화면 크기 {_num(doc['size'][0])} × {_num(doc['size'][1])} pt · 화면 {doc['stats']['screens']}개 · "
        f"좌표 {doc['stats']['points']}개",
        "좌표는 (x, y)이고 화면 왼쪽 위가 (0, 0)이다. 지도를 다시 만들면 이 파일도 다시 만든다.",
        '"""',
        "",
        f"APP = {doc['app']!r}",
        f"SIZE = ({_num(doc['size'][0])}, {_num(doc['size'][1])})",
        f"STAMP = {doc['stamp']!r}  # 이 좌표를 만든 coords.json의 표시. pages.py가 같은 것에서 나왔는지 본다",
    ]
    for s in doc["screens"]:
        out += ["", "", f"class {s['name']}:  # {s['id']} {_line(s['title'])}"]
        if not s["points"]:
            out.append("    pass")
        for p in s["points"]:
            note = _note(p, names)
            out.append(f"    {p['name']} = ({_num(p['x'])}, {_num(p['y'])})" + (f"  # {note}" if note else ""))
    out += ["", "", "PAGES = {" + ", ".join(f"{s['id']!r}: {s['name']}" for s in doc["screens"]) + "}", ""]
    return "\n".join(out)


def _kwargs(sel: dict) -> str:
    return "".join(f", {k}={v!r}" for k, v in sel.items() if k in ("id", "label", "label_contains", "type", "value", "nth"))


def _example(doc: dict) -> str:
    """예로 들 화면: 시트나 알림창이 아닌 것 가운데 가장 깊은 곳."""
    plain = [s for s in doc["screens"] if not s.get("overlay")] or doc["screens"]
    return max(plain, key=lambda s: len(s.get("path") or []))["name"]


def pages_py(doc: dict) -> str:
    """화면마다 클래스 하나. 버튼은 좌표(coords.py)와 가는 화면을 안다."""
    _check(doc)
    names = {s["id"]: s["name"] for s in doc["screens"]}
    out = [
        '"""화면별 버튼과 화면 사이의 길. simap이 화면 지도에서 만든 파일이다 (simap auto pages).',
        "",
        "    from pages import *",
        f"    goto({_example(doc)})          # 그 화면까지 알아서 간다 (앱이 이미 어느 화면에 있으면 거기서부터)",
        "    press(어느화면.어느버튼)   # 누르고, 가는 화면이 있으면 도착을 확인한다",
        "    print(read(id='요소id'), visible(label='글자'))        # 화면의 글자 읽기, 보이는지",
        "    loop(lambda: press(어느화면.어느버튼), until=lambda: visible(label='끝'), times=10)",
        "",
        "버튼 옆 주석의 (추정)과 assumed=True는 탐색이 눌러 보지 않고 모양이 같은 화면에서 미루어 적은 길이다.",
        "goto는 그런 길을 쓰지 않는다(goto(화면, assumed=True)로만). danger=True는 press(버튼, force=True)로만 눌린다.",
        "화면에 있는 요소의 id와 글자는 elements()로 본다.",
        "좌표는 coords.py에, 누르고 기다리는 일은 simrun.py에 있다.",
        '"""',
        "",
        "import coords as XY",
        "from simrun import *  # noqa: F401,F403",
        "from simrun import Button, Page, use",
        "",
        f"if XY.STAMP != {doc['stamp']!r}:",
        '    raise ImportError("coords.py와 pages.py가 서로 다른 지도에서 만들어졌습니다. 둘 다 다시 만드세요: "',
        '                      "simap auto coords, simap auto pages")',
        "use(app=XY.APP, size=XY.SIZE" + (f", platform={doc['platform']!r}" if doc.get("platform") in ("android", "web") else "") + ")",
    ]
    for s in doc["screens"]:
        out += ["", "", f"class {s['name']}(Page):",
                f"    id, title = {s['id']!r}, {s['title']!r}",
                f"    anchor = {s.get('anchor')!r}"]
        if s.get("overlay"):
            out.append("    overlay = True  # 시트나 알림창처럼 다른 화면 위에 뜬다")
        out.append(f"    depth = {len(s.get('path') or [])}  # 처음 화면에서 몇 번 눌러야 닿는지")
        if s["id"] == doc["screens"][0]["id"]:
            out.append("    start = True  # 앱을 켜면 처음 나오는 화면")
        for p in s["points"]:
            args = f"XY.{s['name']}.{p['name']}"
            if p["kind"] == "go":
                args += f", to={names[p['to']]!r}"
            if p.get("swipes"):
                args += f", swipes={p['swipes']}"
            if p.get("danger"):
                args += ", danger=True"
            if p.get("assumed") and p["kind"] == "go" and not p.get("tab"):
                # 탭 막대의 단추는 어느 화면에서 눌러도 같은 곳으로 간다. 미루어 적은 것이어도 길로 쓴다
                args += ", assumed=True"
            args += _kwargs(p.get("selector") or p.get("check") or {})
            note = _note(p, names)
            out.append(f"    {p['name']} = Button({args})" + (f"  # {note}" if note else ""))
    out += ["", "", "PAGES = {" + ", ".join(f"{s['id']!r}: {s['name']}" for s in doc["screens"]) + "}", ""]
    return "\n".join(out)
