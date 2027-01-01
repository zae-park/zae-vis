# 중복·모순 후보 권고 — 참고 구현

2027-01-01 · 브랜치 `feat/proposal-advisories` · 이슈 [#7](https://github.com/zae-park/zae-vis/issues/7)(A10)

별도 세션의 구현이 참고할 수 있게 먼저 만든 **참고 구현**이다. `dev`에는 합치지 않는다. DB, migration, 공개 API, 기존 검증(`application/validation.py`)은 바꾸지 않았다.

## 왜

기존 검증은 구조화된 사실(`semantic.fact`)만 정확히 비교하고, 다른 유형은 모두 "불확실"로 둔다. 그래서 자유 글 유형(규칙·결정·문서)은 이미 있는 것과 같은 말인지, 반대되는 말인지 검토자가 직접 찾아야 한다. 이 모듈은 그런 후보를 **알려 주기만** 한다.

## 무엇을 만들었나

- `backend/src/zaevis/domain/advisory.py`(표준 라이브러리만): `hints(type_id, payload_json, existing)`가 같은 범위의 같은 유형 활성 지식과 비교해 다음을 준다(강한 것부터 최대 5개).
  - `near_duplicate`: 거의 같은 말
  - `possible_contradiction`: 내용은 비슷한데 한쪽만 금지·부정("하지 마라", "금지", "않는다", "never", "do not" …)
  - `same_topic_different_decision`: 결정의 topic이 같고 decision이 다름(대체 가능성)
- `backend/src/zaevis/infrastructure/advisory.py`
  - `advise(executor, actor, scope, type_id, payload_json)`: 제안하기 전 내용을 검사한다.
  - `advise_proposal(executor, actor, scope, proposal_id)`: 저장된 제안을 검사한다. 수정 제안이면 바꾸려는 원래 자산과는 비교하지 않는다.
  - 둘 다 권한 검사된 한 스냅샷에서 읽는다. READ 권한이 없으면 `PermissionError`다.

## 방법과 기준

- 비교 필드: `procedural.instruction`은 instruction, `project.decision`은 topic·decision, `reference.document`는 title·text·summary.
- 유사도: 정규화(NFKC, 소문자, 문장부호·공백 제거)한 글자 **바이그램 Dice**다. 형태소 분석기 없이 한국어에서 동작한다(조사 하나 차이는 바이그램 몇 개만 바꾼다). 한영 혼합 글도 된다.
  - 합성 문장 쌍으로 고른 기준이다. 같은 규칙에 조사만 다르면 0.88, 같은 주제의 다른 규칙(통합 테스트 ↔ 린트)은 0.70, 전혀 다른 규칙은 0.2 이하였다.
  - 기준값: 중복 0.8 이상, 모순은 부정형을 긍정형으로 바꾼 뒤(`하지 않는다`→`한다`, `do not run`→`run`) 0.75 이상, 같은 결정 주제 0.8 이상.
- Jaccard 트라이그램도 비교했지만, 조사 하나 차이에서 0.64로 떨어져 한국어에 맞지 않았다.

## 경계

- **권고일 뿐이다.** 거절, 병합, 제안 수정, 기존 recommendation 변경을 하지 않는다. 테스트가 제안이 그대로인지 확인한다.
- 같은 범위만 비교한다. 다른 프로젝트의 지식은 보지 않는다. 비교 대상은 최대 5,000개다.
- 구조화된 사실은 기존 검증에 맡기고, 여기서는 비교하지 않는다.
- 어휘가 다르게 바꿔 말한 중복("두 명" ↔ "2명", 0.67)은 놓친다. 잘못 표시하는 것보다 놓치는 쪽을 택했다.

## 검증

- `backend/tests/test_advisory.py` 12개
  - 중복 2쌍, 다른 규칙 3쌍(조용해야 함), 모순 3쌍(한국어 2·영어 1, 양방향)
  - 결정의 같은 주제·다른 선택, 유형·범위·형식 제한, 최대 5개와 정렬
  - 실제 SQLite에 승인된 지식으로 `advise`(다른 프로젝트 제외, 권한 없는 사용자 거절)
  - 저장된 제안에 `advise_proposal`(제안이 그대로인지, 수정 제안은 원래 자산과 비교 안 함)
- 로컬 전체 백엔드 999 passed / 10 skipped, Ruff·Pyright 0건, 도메인 경계 테스트 통과

## 남은 일 (연결 단계에서)

1. 검토 화면과 Agent `list_proposals` 응답에 힌트를 붙인다(예: "기존 규칙 X와 반대일 수 있음"). 공개 계약에 넣으려면 판을 올린다.
2. 실제 사용자 규칙 모음으로 기준값을 다시 잰다(B7 평가 세트와 함께).
3. 임베딩 유사도를 쓸 수 있게 되면(A13 색인) 바꿔 말한 중복도 잡는다. 이 함수는 그대로 두고 점수만 바꿔 끼운다.
