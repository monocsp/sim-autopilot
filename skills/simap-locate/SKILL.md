---
name: simap-locate
description: 화면 지도(map.json)에서 화면마다 버튼의 자리와 좌표를 뽑아 좌표 문서(coords.json)로 적는다. 기기를 쓰지 않는다.
---

# 좌표 찾기

- **받는 것**: `작업폴더/.simap/maps/번들ID/map.json`
- **남기는 것**: `작업폴더/auto/번들ID/coords.json`

## 하는 법

```
simap --json --dir 작업폴더 auto locate --app 번들ID
```
기기를 쓰지 않는다. `coords.json`이 이미 있으면 덮어쓴다.
결과의 `stats`(모두 개수): `screens`, `points`, `go`(누르면 다른 화면으로 감), `stay`, `skip`(지도를 만들 때 누르지 않은 것), `untried`(한도 때문에 눌러 보지 못한 것), `alike`(번호만 다른 비슷한 것), `scrolled`(내려야 보임), `danger`(위험해 보이는 이름), `no_frame`(자리를 몰라 좌표를 못 잡은 것).
`points`는 `go`+`stay`+`skip`+`untried`+`alike`(+다른 앱으로 나가는 것, 닿지 못한 것)의 합이다. `scrolled`와 `danger`는 그 가운데 겹쳐 세는 수다.
`skip`은 스위치·입력칸·꺼진 버튼·위험한 이름·같은 것이 여럿이라 일부러 누르지 않은 것이라 정상이다. `untried`는 한도에 닿아 못 누른 것이다.
결과의 맨 바깥 `screens[]`는 화면 목록(`name`은 코드에서 쓸 이름, `title`은 화면의 제목)이고 `complete`는 지도가 끝까지 만들어진 것인지다.
받는 파일은 미리 열어 보지 않아도 된다. 없거나 깨졌으면 명령이 `ok: false`로 알린다. 남긴 `coords.json`은 확인하려고 읽어도 된다.

## 끝났다고 보는 기준

`stats.points`가 0보다 크고 `stats.no_frame`이 0이다. 화면마다 좌표 수(맨 바깥 `screens[].points`)를 보고한다. `complete`가 false여도 이 기준을 채우면 끝난 것이고, false라는 것을 함께 보고한다.

## 조심할 것

좌표를 손으로 고치지 않는다. `complete`가 false이거나 `untried`가 0보다 크면 지도가 덜 만들어진 것이니 그렇다고 알린다(지도를 다시 만들지는 않는다).
`danger`인 좌표도 그대로 둔다. 몇 개인지만 보고한다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다(진행 줄은 stderr로 나온다. 둘을 합쳐 받았다면 마지막 줄이 JSON이다). `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 여기에 적힌 받는 것과 남기는 것 말고는 읽거나 고치지 않는다.
- 이 일만 한다. 남긴 파일이 어디에 쓰이는지는 알 필요가 없고, 짐작해서 맞추지도 않는다. 받는 것이 없거나 이상하면 스스로 만들지 말고 무엇이 없는지 알리고 끝낸다.
