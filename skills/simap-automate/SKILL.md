---
name: simap-automate
description: 사용자가 바라는 조작 순서를 플로우(YAML)로 적어 저장하고 한 번 돌려 확인한다. 좌표 자동화의 6단계.
---

# 6단계. 순서 짜기

- **받는 것**: 사용자의 목표(무엇을 되풀이하고 언제 끝나는지), `작업폴더/auto/번들ID/coords.json`
- **남기는 것**: `작업폴더/flows/이름.yaml`

## 하는 법

사람이 직접 짤 때는 `simap ui`의 화면에서 누르며 만든다. 에이전트가 짤 때는 `coords.json`을 읽는다:
`screens[]`의 `title`과 `path`(그 화면까지 누르는 것), `points[]`의 `label`·`selector`·`kind`·`to`·`danger`.
플로우의 누르기 스텝에는 `points[].selector`를 그대로 옮겨 적는다. `kind`가 `alike`여도 `selector`가 있으면 넣어도 된다. `selector`가 없는 것(같은 이름이 여럿)은 플로우에 넣지 않는다.
```
simap guide                                              # 플로우 문법
simap --json --dir 작업폴더 flow add 파일.yaml --name 이름
simap --json --dir 작업폴더 run 이름                      # 한 번 돌려 확인
```
한 회차가 끝났을 때 다음 회차를 바로 시작할 수 있는 화면이어야 한다.
- 맨 앞에 `launch`를 두면 쉽다. 다만 앱을 껐다 켜면 쌓이던 것(점수, 장바구니)이 지워지는 앱이 있다. 이 단계에서는 `simap --json tree`와
  `simap --json do '스텝' --tree`로 화면을 직접 봐도 되니, 한 번 눌러 값을 바꾼 뒤 `launch`해서 값이 남는지 확인한다.
- 지워지는 앱이면 `launch`를 빼고, 어느 화면에서든 시작 화면으로 가는 스텝(탭 막대 누르기 같은 것)을 맨 앞에 둔다.
  이때 `flow add`의 "1번 스텝이 앱 실행(launch)이 아닙니다" note는 남아도 된다.
- 한 번 돌리기 전에 `do 'launch: 번들ID'`로 앱을 처음 화면에 둔다(앞 단계가 시트를 열어 둔 채 끝났을 수 있다).
- 끝나는 조건으로 쓸 요소는 목표에 닿아야 나타나서 `coords.json`에 없을 수 있다. 그때는 사용자가 말한 글자를 label로 보고하고,
  아직 직접 보지 못했다고 적는다. 조건 자체는 7단계가 `--until-visible`로 건다.

## 끝났다고 보는 기준

`run`의 `status`가 done이다. `flow add`의 `notes[]`가 비어 있거나, 남은 note가 위의 launch note뿐이다. 끝나는 조건으로 쓸 요소(id나 label)와, `launch`를 넣었는지 뺐는지를 함께 보고한다.

## 조심할 것

되돌릴 수 없는 버튼은 사용자가 시킨 때에만 넣는다.

## 규칙

- 명령에는 `--json`을 붙이고 stdout의 JSON 한 줄만 읽는다. `ok`가 false이면 `error`를 읽는다.
- 작업 폴더는 넘겨받은 것을 `--dir`로 준다. 이 단계의 입력 파일과 출력 파일 말고는 읽거나 고치지 않는다.
- 다른 단계의 일은 하지 않는다. 입력 파일이 없으면 만들지 말고, 어느 단계가 빠졌는지 알리고 끝낸다.
