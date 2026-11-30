# 공통 인터페이스 계약 v0.1

Phase 0 초안. HTTP 경로와 MCP tool 이름은 구현 시 versioned contract로 확정한다. 모든 어댑터는 동일 Application Service를 호출하며 우회 writer가 아니다.

| 유스케이스 | HTTP 후보 | MCP/CLI 후보 | 필수 검증 |
|---|---|---|---|
| 이벤트 제출 | POST /v2/events | record_event | scope, source ID, idempotency |
| 지식 조회 | GET /v2/knowledge/:id | get_knowledge | read grant, revision |
| 지식 목록/검색 | GET /v2/knowledge | list_knowledge | scope, kind, pagination, optional search |
| 후보 제출 | POST /v2/proposals | propose_knowledge | source refs, expected revision |
| 검토 | POST /v2/proposals/:id/review | review_knowledge | approve grant, atomic commit |
| task 생성/조회 | POST /v2/tasks; GET /v2/tasks/:id | create_task/get_task | project grant |
| task 갱신 | POST /v2/tasks/:id/commands | update_task | transition, CAS, owner/lease/fence |
| checkpoint | POST /v2/tasks/:id/checkpoints | checkpoint_task | immutable revision refs |
| 인계 | POST /v2/handoffs; POST /v2/handoffs/:id/accept | offer_handoff/accept_handoff | target grant, expiry, transaction |
| context | POST /v2/context | get_context | scoped mandatory rules, budget, warnings |
| 지원 범위 | GET /v2/capabilities | get_capabilities | 검증 결과/버전 및 grant 별도 |
| 내보내기/가져오기 | /v2/packages | export/import_package | schema version, scope, explicit approval |

예시: agent B가 task revision 4를 받아 작업하되 이미 5로 변경된 경우:
```json
{"code":"REVISION_CONFLICT","expected_revision":4,"current_revision":5,"retryable":false}
```
최신 revision 조회 및 재계획이 필요하다. 권한 없는 actor에게는 현재 revision이나 존재 여부를 노출하지 않는다.
모든 command에 Idempotency-Key (MCP/CLI는 request_key)를 허용/필수화하고 actor+scope+operation+key와 canonical request hash로 기록한다. HTTP status 후보: 400 invalid input, 401 unauthenticated, 403 denied(또는 존재 은닉 404), 409 revision/idempotency conflict, 422 invalid transition, 429 rate limit. 오류에는 비밀 및 원문 제외.
파일 패키지는 명시적 수동 경로이며 signed provenance 또는 import actor를 기록한다. 패키지의 actor/권한 주장은 신뢰하지 않는다. Export 가능한 자료만 포함하고, 실제 수락/갱신은 정본 서버에서 명령으로 수행한다.

## Concept Evolution 계약 후보
GET /v2/evolution/proposals, POST /v2/evolution/proposals, GET /v2/evolution/proposals/:id/impact, POST /v2/evolution/proposals/:id/decision, GET /v2/evolution/runs/:id. 제안/조회와 사용자 승인 권한 분리; decision은 expected_registry_revision 및 plan_hash 필수; stale이면 409 및 재검토. 에이전트에 approval 권한을 기본 부여하지 않는다. 상세는 concept-evolution.md.

## P1-07 명령 구현 계약

모든 외부 어댑터는 `CommandService`를 호출하도록 구성한다. 현재 HTTP 및 MCP 명령 라우팅은 후속 범위다. 동일 Actor·Scope·Operation·불투명 request key에 대해 서버가 타입이 있는 요청의 결정론적 JSON을 SHA-256으로 해시한다. 키 순서를 정규화하고 요청의 Revision, Fence, 참조 ID, Lease Duration, 옵션을 포함한다. 처리 시각, Grant, 서버 생성 Event ID는 요청 해시에 포함하지 않는다. ISO UTC 시각 및 정수 마이크로초 duration을 사용한다. 다른 내용으로 키를 재사용하면 `IDEMPOTENCY_CONFLICT`에 대응한다.

Receipt는 커밋된 결과의 참조이며 실패 예외는 Receipt를 만들지 않는다. 실처리와 replay 모두 잠금 획득 후 현재 Grant를 검사한다. Receipt만 조회할 때도 현재 권한을 먼저 평가하며 부재와 과거 실행 여부는 권한 없는 호출자에게 구분되지 않는다.

Handoff 수락에서 동일 키·동일 요청은 기존 Receipt를 반환한다. 같은 키에 다른 기간을 보내면 idempotency conflict다. 새 키에 이미 수락된 Offer를 제출하면 도메인 terminal conflict로 거절한다. 소비자는 Outbox의 Event ID로 중복을 처리한다. 전달 claim과 ACK는 내부 로컬 worker 계약이다. [ADR-0007](adr/0007-command-transaction.md).
