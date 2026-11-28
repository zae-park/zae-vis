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
