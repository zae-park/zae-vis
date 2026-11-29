# ADR-0006 — Task Revision과 원자적 Handoff

상태: 채택 (Phase 1, 2026-11-30).

Project State는 기존 project 식별자에 연결되고 승인된 Project Memory의 revision을 참조한다. 프로젝트 보관은 새 Task 생성을 차단하며 기존 Task에 상태를 전파하지 않는다. 집계가 필요한 경우 현재 Task 상태에서 계산한다.

Task의 현재 포인터와 불변 revision 행을 함께 저장한다. revision에는 objective, status, owner, lease, fence, next action, blockers 및 criteria를 기록한다. Checkpoint는 `(task_id, revision)` 외래 키로 실제 스냅샷을 고정한다. 과거 revision의 checkpoint도 생성할 수 있으나 Offer에는 현 revision의 checkpoint가 필요하다. Checkpoint의 출처는 versioned artifact와 승인된 Project Memory revision을 가리키며, 존재와 scope 및 READ Grant를 같은 저장 트랜잭션에서 확인한다.

작업 시작에서 인증된 principal이 owner가 되고 서버 시간과 제한된 기간에서 lease를 계산한다. 시작과 인계마다 fence가 증가한다. 완료나 차단 등 in-progress 종료 시 소유권을 해제한다. 만료는 쓰기를 거절하며 현재 owner나 상태를 자동 전이하지 않는다. 만료 뒤 명시적 재획득 정책은 후속 범위다. 진행 정보 갱신과 owner의 lease 갱신은 in-progress 상태를 유지하면서 새 revision을 만든다. 완료에는 모든 criterion의 passed 및 해석 가능한 artifact version 참조가 필요하다.

Offer는 신뢰 가능한 Application에서 해석한 대상 Actor를 받는다. 같은 workspace의 다른 Actor에 한해 생성하며 대상의 적용 가능한 WRITE Grant를 수락 시 검증한다. 수락 시 Task owner, lease, fence, revision, checkpoint를 다시 확인한다. accepted 결과와 새 owner·lease·fence·revision 및 후속 checkpoint는 단일 SQLite writer 트랜잭션으로 기록한다. 동일 대상의 accepted Offer 재수락은 저장 결과를 반환한다. 동일 Offer에서 서로 다른 요청의 해시 비교, 공통 receipt, audit, outbox는 P1-07의 트랜잭션 경계에서 추가한다.

복합 키로 workspace/project/task 부모 관계를 확인한다. Evidence와 Knowledge는 실제 Task scope에서 상위 workspace/project 자료를 읽거나 검증할 수 있다. Task 전용 레코드 쓰기는 기존 테이블의 scope 및 provenance를 재설계해야 하므로 후속 범위다. 읽기와 쓰기의 principal, clock 및 Grant는 Application의 신뢰 경계를 통해 공급한다.
