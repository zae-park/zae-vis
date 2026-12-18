# Phase 2 Knowledge Lifecycle 실행 백로그

Phase 1 종료 기준은 `2dab07428ca588cc7e395da88dd6967ecadb419f`와 [종료 검증](phase1-exit.md)에서 확인한다. 단계별 합성 fixture와 실행 결과를 `progress.md`에 기록한다. P2-01 이후 작업은 아래 의존성에 따라 검토한다.

| 작업 | 선행 | 범위 및 완료 기준 |
|---|---|---|
| P2-01 Evidence Correction / Retraction / Current Validity | Phase 1 Exit | 원본·Revision은 보존한다. 출처의 현재 효력과 기록된 검토를 별도로 읽고, 철회 이후 신규 후보 제출·승인을 거절한다. valid-time fallback, 일부 철회, 동시 승인, 롤백·복구를 검증한다. [ADR-0011](adr/0011-evidence-current-validity.md) |
| P2-02 Knowledge Extraction Port | P2-01 | 명시적 scope·출처와 관찰 hash가 포함된 버전 계약을 정의한다. 결정론적 수동/합성 adapter가 구조화된 후보와 실패 사유를 반환한다. DB writer 및 provider SDK 의존성 없이 retry, 불명확한 후보, 취소, 권한·유효성 경계를 검증한다. 기존 Candidate/Registry를 재사용한다. [ADR-0012](adr/0012-knowledge-extraction-port.md) |
| P2-03 Knowledge Validation / Conflict Detection | P2-02 | 기존 Schema 검증, Fact Identity, Evidence/Scope, CAS, valid-time 충돌 검사를 추출 후보 pipeline에서 재사용한다. 중복·상충·불명확·철회 사유를 분리하고 후보 순서 및 재시도에서 결정론적 결과를 검증한다. [ADR-0013](adr/0013-knowledge-validation.md) |
| P2-04 Knowledge Lifecycle Service | P2-03 | 기존 Proposal/Review 및 CommandService를 연결해 후보 검토, 정정, 반려, 보관 흐름을 제공한다. USER 승인, 멱등성, 출처 재검증, 실패 원자성 및 읽기 모델을 확인한다. 후보 처리기에는 정본 승인 권한을 부여하지 않는다. [ADR-0014](adr/0014-knowledge-lifecycle.md) |
| P2-05 Durable Concept Evolution Repository | Phase 1 Registry/승인 primitive | 기존 타입과 계약 위에 불변 Concept·Schema snapshot, Proposal/Decision/Run 및 활성 포인터를 저장한다. 동일 키·다른 내용 충돌, scope, plan hash 대상 결합, 재기동과 migration을 검증한다. [ADR-0015](adr/0015-durable-concept-evolution.md) |
| P2-06 Concept Evolution Service / Atomic Activation | P2-05, P2-04 검토 경계 | 신뢰된 USER·현재 grant·plan hash·expected registry revision을 확인한다. 영향/dry run과 검증된 변경 계획을 사용하고, 모호한 대상은 검토에 남긴다. activation CAS, rollback, audit/outbox, 동시 승인/활성화와 재실행을 검증한다. [ADR-0016](adr/0016-atomic-additive-concept-activation.md) |
| P2-07 Evolution Center / Manual Review UI | P2-04, P2-06 | 동일 출처 API에서 후보·근거·충돌·영향·계획을 확인하고 USER가 명시적으로 결정한다. 미확정 항목, scope 격리, 권한 오류, stale plan과 브라우저 가독성을 검증한다. [설계안](adr/0017-manual-review-ui.md) |
| P2-08 LLM Extraction Adapter / Evaluation | P2-02–04, P2-07 검토 흐름 | provider adapter를 포트 뒤에 연결한다. 합성 gold fixture로 근거 충실성·abstention·충돌·공격적 문서의 권한 한계를 평가한다. 모델 출력은 후보이며 외부 전송과 사용자의 승인·정본 쓰기를 분리한다. [ADR-0018](adr/0018-llm-extraction-evaluation.md) · [작업 지시](../handoff/tasks/P2-08.md) |
| P2-09 Phase 2 Integration / Exit Gate | P2-01–08 | 권한과 출처 → 추출 → 검증 → 검토·정정 → Concept 활성화·실패 복원까지 실행한다. I01–I12 범위를 다시 매핑하고 실패/중복/보류, 데이터 보호, CI 및 플랫폼 제한을 기록한다. [설계 검토안](phase2-exit-design.md) |

첫 수동 검토까지 deterministic fixture를 기준으로 사용한다. 실제 MCP/CLI Agent는 Phase 3, Context Assembly는 Phase 4, RAG는 후속 범위다. 운영 배포에는 Phase 1에서 정리한 Purge, 인증·Grant 관리 및 Restore Epoch 선행 조건이 계속 적용된다.
