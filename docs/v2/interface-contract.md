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
| context | POST /v2/agent | zaevis_request | [v1.1 get_context](adr/0023-context.md) |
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

모든 외부 어댑터는 `CommandService`를 호출하도록 구성한다. HTTP 명령 라우팅은 P1-09에서 제공한다. MCP 라우팅은 후속 범위다. 동일 Actor·Scope·Operation·불투명 request key에 대해 서버가 타입이 있는 요청의 결정론적 JSON을 SHA-256으로 해시한다. 키 순서를 정규화하고 요청의 Revision, Fence, 참조 ID, Lease Duration, 옵션을 포함한다. 처리 시각, Grant, 서버 생성 Event ID는 요청 해시에 포함하지 않는다. ISO UTC 시각 및 정수 마이크로초 duration을 사용한다. 다른 내용으로 키를 재사용하면 `IDEMPOTENCY_CONFLICT`에 대응한다.

Receipt는 커밋된 결과의 참조이며 실패 예외는 Receipt를 만들지 않는다. 실처리와 replay 모두 잠금 획득 후 현재 Grant를 검사한다. Receipt만 조회할 때도 현재 권한을 먼저 평가하며 부재와 과거 실행 여부는 권한 없는 호출자에게 구분되지 않는다.

Handoff 수락에서 동일 키·동일 요청은 기존 Receipt를 반환한다. 같은 키에 다른 기간을 보내면 idempotency conflict다. 새 키에 이미 수락된 Offer를 제출하면 도메인 terminal conflict로 거절한다. 소비자는 Outbox의 Event ID로 중복을 처리한다. 전달 claim과 ACK는 내부 로컬 worker 계약이다. [ADR-0007](adr/0007-command-transaction.md).

## P1-09 실제 HTTP 계약

`backend/`에서 빈 전용 디렉터리에 `uv run --locked python -m zaevis.interfaces.local initialize --data-dir /absolute/v2`를 실행한다. 기존 v7 원본에 운영 등록이 필요하면 같은 경로에서 `adopt-v7`를 명시한다. 초기 Workspace/Project 생성은 기존 `CommandService.create_workspace`와 `create_project`를 로컬 운영 경계에서 사용한다.

`uv run --locked python -m zaevis.interfaces.local serve --data-dir /absolute/v2 --identity-file /absolute/identities.json`은 기본 포트 8765에서 loopback으로 실행한다. `identities.json`은 배열이다. 각 항목은 `actor_id`, `workspace_id`, `kind`, `token_sha256`, `grants`를 포함한다. Grant에는 `action`과 선택 `project_id`, `task_id`, `expires_at`, `revoked_at`이 있다. 운영자 전용 파일 권한(POSIX 0600 이하)을 사용하고 Bearer 원문은 파일에 저장하지 않는다. 실제 요청의 Bearer 자격은 최소 32자 ASCII의 충분히 무작위인 값을 사용한다. 레거시 Bearer 설정을 읽지 않는다.

| Method | Path | 기능 |
|---|---|---|
| GET | `/v2/health`, `/v2/readiness`, `/v2/capabilities` | 공개 상태 및 기능 메타데이터 |
| GET | `/v2/taxonomy` | 인증된 Principal에 대한 View, Schema ID/버전 및 정의, 관계·생명주기 정책 |
| GET | `W`, `W/projects/{project_id}` | Scope의 Workspace 또는 Project |
| POST, GET | `W/events`, `W/events/{event_id}` | Event 제출, 메타데이터 조회 |
| GET | `W/artifacts/{artifact_id}`, `W/artifact-versions/{version_id}` | Artifact와 Version 메타데이터 |
| GET | `W/knowledge`, `W/knowledge/{asset_id}` | 목록, 현재/지정 revision 또는 valid-time 조회 |
| POST | `W/proposals`, `W/proposals/{id}/review`, `W/proposals/{id}/withdraw` | 제출·검토·철회 |
| POST, GET | `P/tasks`, `P/tasks/{task_id}` | Task 생성, 현재/지정 revision 조회 |
| POST | `T/commands` | Task 상태 전이, Revision/Fence/Lease 검증 |
| POST, GET | `T/checkpoints`, `T/checkpoints/{checkpoint_id}` | Checkpoint |
| POST | `T/handoffs`, `T/handoffs/{offer_id}/accept`, `T/handoffs/{offer_id}/close` | Handoff 제안·수락·종료 |
| GET | `W/receipts/{operation}/{key}` | 현재 명령 Grant를 검사한 본인의 Receipt |

`W`는 `/v2/workspaces/{workspace_id}`, `P`는 `W/projects/{project_id}`, `T`는 `P/tasks/{task_id}`다. Workspace 하위의 증거/지식 요청은 필요한 경우 `project_id`를 쿼리로 받으며, 조상 자료를 읽는 단건 조회는 `task_id`를 함께 지원한다. Knowledge 목록은 정확한 Workspace/Project 범위의 Asset 메타데이터를 ID 오름차순으로 최대 100개 반환한다. `after` 커서와 `next`를 사용한다. 본문과 출처가 포함된 단건 조회는 참조 READ 권한도 확인한다.

쓰기에는 `Idempotency-Key`가 필요하며 응답에는 `id`, `operation`, `status`, `outcome`, `target_id`, 전후 Revision, `result_ref` 및 처리 시각이 있다. 문서화된 요청과 응답 형식은 `/openapi.json`과 `/docs`에서 로컬로 확인할 수 있다. 오류 형식은 `{"error":{"code":"REVISION_CONFLICT","retryable":false}}`를 사용한다.

| HTTP | Error code |
|---|---|
| 401 | `UNAUTHENTICATED` |
| 403 | `PERMISSION_DENIED` |
| 404 | `RESOURCE_UNAVAILABLE` |
| 409 | `IDEMPOTENCY_CONFLICT`, `REVISION_CONFLICT`, `INVALID_STATE_TRANSITION`, `LEASE_EXPIRED`, `STALE_FENCE`, `EVENT_CONFLICT` |
| 422 | `INVALID_REQUEST`, `UNSUPPORTED_SCHEMA_VERSION` |
| 503 | `TEMPORARY_DATABASE_FAILURE`, `NOT_READY` |
| 500 | `INTERNAL_FAILURE` |

Knowledge 검토 충돌처럼 정본에 확정된 결정은 별도 성공 Receipt의 `outcome`으로 나타낸다. 일반 HTTP 경로에는 Backup/Restore, Legacy 경로, DB 파일 경로와 Package 관리 파일 경로를 전달하는 API가 없다.

### 로컬 Manual Package

같은 모듈의 `package-export`, `package-inspect`, `package-dry-run`, `package-apply`를 사용한다. 공통으로 `--data-dir`, `--identity-file`, `--package-dir`를 지정한다. Export는 `--workspace`, 선택 `--project`와 하나 이상의 `--event` 또는 `--version` ID를 받는다. Inspect는 스키마와 파일을 검사한다. Dry Run에는 대상 `--workspace` 및 선택 `--project`를 지정하고, Apply에서는 같은 대상과 Dry Run의 `--plan-hash`, 재시도에 사용할 `--request-key`를 입력한다. 인증이 필요한 Package 명령은 자격을 로컬 프롬프트에서 받는다. [ADR-0009](adr/0009-local-api-manual-package.md).

## P2-01 Evidence 효력 API

- `POST W/source-decisions?project_id=...`는 `Idempotency-Key` 및 `{"target":{"event_id":"UUID"},"replacement":{"artifact_version_id":"UUID"}}` 형식을 받는다. `replacement`를 생략하면 철회다. 각 대상에는 `event_id` 또는 `artifact_version_id` 중 하나만 지정한다. 원본과 대체 자료는 요청의 정확한 소유 Scope에 속해야 하며 USER에게 READ 및 `manage_evidence` Grant가 필요하다.
- `GET W/source-decisions?project_id=...&event_id=...` 또는 `artifact_version_id`는 현재 상태와 해당 원본의 직접 결정을 반환한다. 타 Scope는 조회할 수 없다. 직접 결정이 없으면 `decision`은 null이다. 상태는 `active`, `corrected`, `retracted`, `depends_on_inactive` 중 하나다.
- Knowledge 상세 응답에 `current_evidence`의 `availability` (`all_active`, `partial`, `none_active`)와 원래 참조 순서의 `source_statuses`, `recorded_epistemic_state`, `current_epistemic_state`를 추가했다. `epistemic_state`는 현재/valid-time 요청에서 현재 상태, 번호를 지정한 Revision 요청에서 기록된 상태다. 현재 상태가 필요한 소비자는 `current_epistemic_state`를 사용한다.
- 출처가 현재 무효인 Proposal 제출·승인, 무효한 대체 자료 지정 또는 이미 처리된 원본을 새 키로 재처리하면 `409 SOURCE_INACTIVE`를 반환한다. 권한 오류와 idempotency 충돌은 기존 계약을 따른다.
- 등록된 운영 DB를 v8로 전환하려면 백업과 서버 종료 후 `backend/`에서 `uv run --locked python -m zaevis.interfaces.local upgrade --data-dir /absolute/v2`를 실행한다.

## P2-02 내부 추출 API

`zaevis.ports.extraction`의 `ExtractionPort`는 `ExtractionInput`과 취소 체크포인트를 받아 `AdapterResult`를 반환한다. 내부 호출자는 `ExtractionService.run(actor, request, cancelled=...)`로 권한·바이트 검증과 정규화를 적용하고, 버전·방법·fingerprint·후보·실패 사유를 담은 `ExtractionResult`를 받는다. P2-02에서는 내부 Python API를 제공한다. HTTP·MCP 경로 및 저장 작업은 후속 범위다.

원본 선택은 관리 파일의 `whole` 또는 `bytes:<start>:<end>`만 지원한다. 동일 요청을 다시 실행해도 쓰기나 승인 상태 변화가 없다. 결과를 Proposal로 사용하려면 기존 CommandService에서 새 명령으로 제출한다. `source_unavailable`은 부재 또는 권한 거절을 함께 나타낸다. `source_inactive`, `integrity_mismatch`, `no_evidence`, `ambiguous`, `unsupported_schema`, `cancelled`, `adapter_failure`, `invalid_output` 등은 원문·어댑터 예외 메시지 없이 구조화된다. [ADR-0012](adr/0012-knowledge-extraction-port.md)

## P2-03 내부 검증 API

`ValidationService.validate(actor, request, extraction, previous=...)`는 P2-02 요청과 결과를 받아 정책 버전이 있는 `ValidationReport`를 반환한다. `CandidateValidation`은 fingerprint, 결합·스키마·참조·무결성 검사, 현재 출처 상태, 근거 판단, 사용자 검토 여부, 사유와 권고를 담는다. 정본 비교에 Asset ID, 선택 Revision, 현재 Revision, 유효기간과 참조 상태가 있으며 배치 비교에는 상대 후보 fingerprint가 있다.

권고는 `create`, `add_evidence`, `no_change`, `review_conflict`, `hold`, `block`이다. 내부 Python 읽기 API이며 정본 쓰기나 승인 권한을 제공하지 않는다. 이전 보고서는 변경 감지의 비교 입력으로만 사용한다. [ADR-0013](adr/0013-knowledge-validation.md)

## P2-04 내부 Knowledge Lifecycle API

`zaevis.infrastructure.lifecycle_reader.local_lifecycle(executor, registry)`로 구성한다. `preview(actor, request)`는 전체 관리 사실 원본을 미리 본다. `submit(actor, key, draft, selection)`에는 후보 fingerprint와 Proposal ID를 지정한다. 변경 제안에는 Asset ID와 Expected Revision을 함께 지정한다. `review`는 기존 승인·반려·철회에, `archive`는 이유가 있는 보관 제안에 사용한다.

`reader.pending(actor, scope, after=..., limit=...)`와 `reader.proposal(actor, scope, proposal_id)`는 현재 READ에 따라 검토 목록 및 단건을 반환한다. Proposal과 검토 기록은 재시작 이후 유지된다. 추출 결과와 미제출 보고서는 다시 계산한다. 기존 HTTP에서 적용 재검증이 필요하면 `409 LIFECYCLE_REVALIDATION_REQUIRED`를 반환한다. 운영 v7/v8 DB는 기존 로컬 `upgrade` 명령으로 v9을 적용할 수 있으며 스냅샷은 격리 상태를 유지한다. [ADR-0014](adr/0014-knowledge-lifecycle.md)

## P2-05 내부 Concept Evolution API

`EvolutionCommands`는 등록 Runtime의 공통 Executor에서 `bootstrap`, `stage`, `submit`, `review`, `plan_run`을 실행한다. `EvolutionReader`는 현재 workspace READ로 기준선, 정확한 Schema/Concept snapshot, Proposal/Decision과 planned Run을 조회한다. 검토 요청에는 서버가 계산한 hash v2를 전달한다. v7–v9 운영 DB는 기존 `upgrade` 명령으로 v10을 적용할 수 있으며 restore는 계속 격리된다. [ADR-0015](adr/0015-durable-concept-evolution.md)

## P2-06 내부 실행 API

`EvolutionReader.preview_activation`이 저장된 Proposal에서 실제 영향을 계산한다. `EvolutionCommands.prepare_activation`으로 계획을 저장한 뒤 `approve_activation`과 `apply_activation`에 정확한 실행 hash를 각각 전달한다. `EvolutionReader.activation_events`에서 실행 이벤트를, `active_schema`에서 현재 workspace에 적용된 사용자 Schema를 읽는다. 기존 v7–v10 운영 DB는 로컬 `upgrade`로 v11을 적용할 수 있으며 백업 복구본은 계속 격리된다. [ADR-0016](adr/0016-atomic-additive-concept-activation.md)

`EvolutionReader.activation_workflow(actor, scope, plan)`는 workspace READ와 provenance 접근을 확인한 뒤 원래 제안 상태, 실행 승인(사용자·시각·hash), 이벤트 및 유효 상태를 반환한다. P2-07에서는 실행 현황 표시에 이 상태를 사용한다. `active_schema_origin`은 등록 Runtime에서 스키마의 bootstrap 또는 실행 승인 출처를 확인할 수 있다. 정책 v2 이전 실행을 다시 적용하려면 새로운 계획과 승인 절차를 거친다.

## P2-07 수동 검토 HTTP

[ADR-0017](adr/0017-manual-review-ui.md)의 경로 표를 따른다. 구성된 로컬 서버의 OpenAPI에서 요청 모델을 확인할 수 있다. 모든 API 요청에는 현재 로컬 Bearer 인증이 필요하며 변경 요청마다 별도 `Idempotency-Key`를 보낸다. 예시 경로는 `/v2/workspaces/{workspace_id}` 아래에 있다.

- `GET /review/sources`는 선택한 범위에 직접 등록된 유효한 관리 Event와 ArtifactVersion의 전체 관찰 참조와 앞 480바이트 이내의 인용문을 반환한다. 보호·외부·손상·권한 밖 자료를 제외한다. 검토용 목록의 limit은 기본 20, 최대 50이다. 다음 요청은 같은 사용자·범위·목록의 next 값을 after에 전달한다.
- `POST /review/preview`에는 요청 UUID와 source를 보낸다. 제출에는 같은 입력, 서버가 반환한 digest와 selection을 보낸다. 전체 배치는 서버에서 다시 계산한다. 비교 변경이나 배치 충돌 시 409를 반환한다. 승인 전에 제출한 Proposal과 현재 비교 대상을 다시 읽는다.
- 개념 변경 경로는 프로젝트 범위를 허용하지 않는다. `GET /evolution/definitions`의 준비된 정의 ref와 현재 revision, 변경 사유, source, 새 UUID를 제출한다. 기존 제안 결정에는 제안 plan_hash를 사용한다. 미리보기와 계획 저장에는 같은 계획 UUID를 사용한다. 실행 승인과 적용은 저장된 계획의 hash를 digest로 전달한다.
- 계획별 실제 상태는 plans에 보존한다. 목록 대표 상태는 적용됨, 적용 가능, 가장 최근 저장 계획 순으로 정한다. 계획이 없고 기준이 바뀐 미결 제안은 stale이다. 저장된 제안 상태는 변경하지 않는다.
- 응답 유실 시 동일 범위의 `GET /receipts/{operation}/{key}`를 조회한다. 결과를 확인할 수 없으면 자동 재전송하지 않는다. 권한이나 근거를 잃은 경우 기존 화면의 조작을 중단하고 다시 조회한다.

### P2-08 오프라인 모델 미리보기

서버의 `create_app(..., offline_fixture=...)`에 합성 자료용 `OfflineFixture`를 주입한 경우에만 사용한다. 기본값은 비활성이다. 원본 전체와 범위가 일치하는 USER에게 수동 미리보기의 `offline_preview`가 참으로 반환된다. 이 표시는 권한을 부여하지 않는다.

`POST /v2/workspaces/{workspace_id}/review/llm-preview`는 기존 미리보기와 같은 인증, 선택적 `project_id`, 본문 `id`와 `source`를 사용한다. 서버가 READ와 원본 효력을 재검사한다. 클라이언트는 모델, 목적지, 프롬프트를 지정할 수 없다.

응답의 `extraction`과 `report`에는 미확정 후보 및 검증 결과가 담긴다. `citations`는 후보 fingerprint별 원문 인용, UTF-8 바이트 범위와 해시를 담는다. `duplicates`는 제거한 반복 수다. `versions`와 `digest`는 결과 비교용이다. 모델 후보는 제출할 수 없다. 사용자가 수동 미리보기를 다시 열고 전체 배치를 확인해야 기존 제출과 승인 절차로 이어진다. [세부 설계](adr/0018-llm-extraction-evaluation.md)

## Phase 3 에이전트 공통 요청

[ADR-0019](adr/0019-agent-contract.md)의 여섯 연산이 에이전트 v1.0 요청 기준이다. 문서 첫머리의 Phase 0 후보 목록은 설계 이력이다. 기존 HTTP 경로는 유지한다.

## Agent 1.2

[ADR-0029](adr/0029-agent-loopback.md) · [요청 스키마](../../backend/tests/fixtures/agent-v1.2.schema.json) · [결과 스키마](../../backend/tests/fixtures/agent-v1.2.result.schema.json) · [합성 예시](../../backend/tests/fixtures/agent-v1.2.examples.json)

POSIX 환경에서 등록부 초기화와 관리자의 프로필·권한 설정 후 기존 local serve에 `--agent-registry`와 `--agent-secrets`를 함께 지정한다. 기본은 비활성이다. Windows의 Agent 비밀 저장소는 지원하지 않는다. 사용자 관리 및 복구 권한은 별개다.

- HTTP는 `POST http://127.0.0.1:8765/v2/agent`가 기본이다. Content-Type은 application/json, Authorization은 Bearer, X-Zaevis-Profile은 프로필 UUID다. 쿼리와 압축은 허용하지 않는다. 응답은 no-store다.
- `zaevis-agent --profile <설정 파일>`은 소유자 전용 설정과 비밀 저장소를 사용한다. stdin에 원문 하나를 전달하면 stdout에 JSON 하나를 출력한다. 실패 시 stderr에는 코드만 쓴다. 종료 값은 성공 0, 입력·프로필·버전 2, 인증·접근 3, 키 충돌 4, 기타 5다. 응답 검증 실패는 INVALID_RESPONSE다.
- `zaevis-mcp --profile <설정 파일>`의 stdio 도구 `zaevis_request`에는 request_json 문자열을 전달한다. MCP 버전은 별도로 협상한다. 한 줄은 개행 포함 512 KiB, 동시 대기는 8개까지다. 서비스 실패는 isError, 출력 줄 초과는 JSON-RPC RESPONSE_TOO_LARGE다. 취소·EOF·시간 초과가 서버 커밋을 취소하지 않는다.

요청은 64 KiB 이하 UTF-8 JSON 객체 하나다. 중첩 중복 키, 비유한 수, 정밀도 손실 및 추가 필드를 거절한다. HTTP 결과는 1 MiB 이하다. get_evidence의 content는 디코딩 후 최대 65,536 bytes다.

| 버전 | 지원 연산 |
|---|---|
| 1.0 | get_capabilities, list_knowledge, get_knowledge, get_task, propose_knowledge, get_receipt |
| 1.1 | 1.0 전체와 get_context |
| 1.2 | 1.1 전체와 get_own_lease, claim_task, renew_task, reacquire_task, update_task, finish_task, create_checkpoint, offer_handoff, list_handoffs, get_handoff, accept_handoff, end_handoff, get_evidence |

공통 최고 버전부터 선택한다. 버전 자동 하향과 재전송은 없다. get_capabilities에서 server_operations는 배포 목록이며 actions와 grant_eligible은 요청 범위의 현재 권한을 나타낸다. 작업 권한은 정확한 project_id·task_id와 조상 READ가 필요하다. 실제 소유권·임대·근거·관계는 실행 시 재검증한다. verified_clients는 빈 배열이다. 전송 검증은 모델 제품 인증을 포함하지 않는다.

성공은 HTTP 200과 version, operation, result다. 실패는 version, code, retryable만 반환한다. 400 INVALID_REQUEST 또는 UNSUPPORTED_VERSION, 401 UNAUTHENTICATED, 404 UNAVAILABLE, 409 IDEMPOTENCY_CONFLICT, 413 RESPONSE_TOO_LARGE 또는 CONTEXT_BUDGET_EXCEEDED, 503 TEMPORARY_FAILURE, 500 INTERNAL_ERROR를 사용한다. 원문 크기 초과는 413 INVALID_REQUEST다. 버전 확인 전 프레이밍 실패는 기본 1.0 오류를 사용한다. TEMPORARY_FAILURE만 retryable이다.

응답 유실 시 같은 프로필·범위·request_key로 get_receipt를 조회한다. 작업 명령에는 task_id와 원래 command를 함께 넣고 지식 제안에는 두 필드를 생략한다. 재생에는 원 권한과 참조 가시성이 필요하다. 새 키로 재실행하면 별도 명령이 된다.
