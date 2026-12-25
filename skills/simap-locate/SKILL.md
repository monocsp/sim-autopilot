---
name: simap-locate
description: 화면 지도에서 버튼마다 자리와 좌표를 뽑아 coords.json을 만든다. 좌표 자동화의 3단계. 기기를 건드리지 않는다.
---

# 3단계. 좌표 찾기

- **받는 것**: `작업폴더/.simap/maps/번들ID/map.json`
- **남기는 것**: `작업폴더/auto/번들ID/coords.json`

## 하는 법

```
simap --json --dir 작업폴더 auto locate --app 번들ID
```
기기를 쓰지 않는다. `coords.json`이 이미 있으면 덮어쓴다.
결과의 `stats`(모두 개수): `screens`, `points`, `go`(다른 화면으로 감), `stay`, `skip`(탐색이 누르지 않음), `untried`(한도 때문에 아직 못 눌러 봄), `alike`(번호만 다른 비슷한 것), `scrolled`(내려야 보임), `danger`(위험해 보여 누르지 않음), `no_frame`(자리를 몰라 좌표를 못 잡은 것).
결과의 맨 바깥 `screens[]`는 화면 목록이고 `complete`는 지도가 끝까지 만들어진 것인지다.

## 끝났다고 보는 기준

`stats.points`가 0보다 크고 `stats.no_frame`이 0이다. 화면마다 좌표 수(맨 바깥 `screens[].points`)를 보고한다.

## 조심할 것

좌표를 손으로 고치지 않는다. `complete`가 false이거나 `untried`가 0보다 크면 빠진 화면이 있을 수 있으니 2단계를 한도를 늘려 다시 돌려야 한다고 알린다.
`danger`인 좌표는 그대로 넘긴다(5단계의 코드가 누르지 못하게 막는다). 몇 개인지만 보고한다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다. `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 이 단계의 입력 파일과 출력 파일 말고는 읽거나 고치지 않는다.
- 다른 단계의 일은 하지 않는다. 입력 파일이 없으면 만들지 말고, 어느 단계가 빠졌는지 알리고 끝낸다.
