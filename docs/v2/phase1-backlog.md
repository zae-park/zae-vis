# Phase 1 실행 백로그

의존성 순서. 일정 없음. 각 작업은 dev push, 테스트, progress 갱신.

| ID | 작업 | 완료 기준 |
|---|---|---|
| P1-01 | Python v2 skeleton, uv, CI 및 test harness | 기존 데이터 디렉터리와 격리; 내부 domain이 외부 SDK를 import하지 않음 |
| P1-02 | core IDs/scope/actor/grant 및 taxonomy registry | 6개 view, logical registries, versioned schema, unknown type/version 거절, scope 테스트, evolution proposal/decision primitive |
| P1-03 | migration ledger 및 SQLite repository | schema version/checksum, transaction, old fixture, rollback/restore |
| P1-04 | event/source/artifact | replay, changed hash, immutable version 및 scope 참조 |
| P1-05 | knowledge asset/revision/proposal primitives | revision, source validity, typed payload, conflict, old schema read |
| P1-06 | project/task/checkpoint/handoff primitives | state transition, CAS, fence, ownership, immutable checkpoint |
| P1-07 | command receipt/audit/outbox | 주요 쓰기 경로의 공통 트랜잭션, 순차·동시 replay, 권한 재검증, atomic rollback, 메타데이터 감사, 로컬 outbox claim/ACK |
| P1-08 | backup 및 선택적 import | v7 전체 스냅샷, 관리 파일 manifest, 격리 복구, 합성 legacy dry run·승인·재개, 원본 불변 |
| P1-09 | 최소 read/write API + manual package | loopback FastAPI/OpenAPI, 현재 Principal/Grant 및 공통 command, 관리 파일 검사와 선택적 Event/Artifact round-trip |
| P1-10 | Architecture UI MVP | 동일 출처 웹 Explorer, Registry 카드, semantic zoom 4단계와 5개 모드, 인증된 Inspector, 반응형·키보드·브라우저 검증 |
| P1-11 | 통합 검증 | domain I01–I12의 Phase 1 범위 매핑, CI 통과, 미구현/제약 기록. [검증 결과](phase1-exit.md) |

Phase 2 이후: LLM extraction/approval automation, 실제 MCP/CLI adapters, context assembly, full handoff workflows. Phase 1의 handoff는 저장/전이 primitive이며 두 실제 agent 연동 완료를 뜻하지 않는다.

## Phase 0 종료 및 진입
[종료 기록](phase0-exit.md), [Python ADR](adr/0004-python-backend.md). Phase 1 시작 가능. 합성 import/package 기본 실험 통과; production contract/legacy fixture/UI 검증은 위 작업에서 수행. 실제 ChatGPT MCP는 Phase 3에서 연결 환경 확보 시 검증. Phase 2에는 수동 Evolution Center 및 승인/적용, Phase 6 자동 탐지 추가.

P1-08은 DB snapshot과 파일 manifest를 함께 검증한다. v7 복구에는 Receipt, Audit, Outbox 및 전달 상태를 포함하며, 미확인 Outbox는 재전달될 수 있다. Import 명령은 공통 실행 경계와 idempotency 계약을 사용한다.

P1-09는 scoped API와 manual package에서 공통 명령 경계, 현재 Grant 및 versioned payload 검사를 사용한다. 전체 운영자 백업이나 원본 파일 경로는 API/MCP package에 노출하지 않는다.

P1-10은 `GET /v2/taxonomy`와 범위가 제한된 Project/Knowledge/Task/Checkpoint/Artifact 조회를 Inspector의 데이터 계약으로 사용할 수 있다. 여섯 View와 semantic zoom을 동일 출처 Explorer에서 제공한다.
