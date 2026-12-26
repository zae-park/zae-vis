# P5-01 — Agent 1.2 작업 계약, 권한 및 복구 정책

확정 설계 (2026-12-26 KST). 기준 dev `29dd37ec43b645a3b700bba336d9bb9621033d1b`. P5-00 구현 `41e29bda0796aa28afe01714d270b069822b0e04` [결과](../handoff/results/P5-00-41e29bd.md), [독립 PASS](../handoff/reviews/P5-00-41e29bd.md). 독립 107건, 구현 보고 Python 3.12/3.13 각각 367건, Node 203건. [python-v2](https://github.com/zae-park/zae-vis/actions/runs/51715287866), [ci](https://github.com/zae-park/zae-vis/actions/runs/51715287820) 동일 구현 SHA 성공 확인. P5-01은 계약/스키마/합성 테스트만 구현한다. **실행 경로, 공개 지원 버전·capabilities, 권한 등록, 실제 명령·DB 변경은 열지 않는다.**

[Phase 5](phase5-design.md) · [P5-00](phase5-00-design.md) · [ADR-0019](adr/0019-agent-contract.md) · [ADR-0021](adr/0021-agent-grants.md) · [ADR-0022](adr/0022-agent-results.md) · [ADR-0023](adr/0023-context.md) · [ADR-0006](adr/0006-task-revision-handoff.md) · [ADR-0007](adr/0007-command-transaction.md)

## 1. 기준선 충돌 분석과 결정

| 기존 경계 (backend/src/zaevis/) | 충돌 및 설계 결정 |
|---|---|
| interfaces/agent_contract.py: Version, SUPPORTED_VERSIONS, negotiate, parse_request, operation_names | 현재 1.0/1.1만 공개; 1.2 문법을 별도 비실행 모듈로 작성. 기존 parser/negotiation/공개 schema/tools/list/HTTP/CLI 및 1.0/1.1 fixture 변경 금지. 1.2 release 시 P5-06에서 명시 연결. |
| interfaces/agent_result.py: _project | Receipt를 모두 proposal_id로 투영; TaskState는 owner/fence 미노출. 1.2 신규 결과 전용 DTO/schema, 기존 결과 변경·도메인 객체 직렬화 금지. |
| interfaces/agent_access.py, infrastructure/command.py | 공개 쓰기는 ProposeKnowledge만 허용; executor _permit은 기존 task 명령에 WRITE를 요구. 새 작업 권한을 실제 CommandService와 저장소의 좁은 operation policy에 연결(P5-02); 일반 WRITE Grant 발급/합성/노출 금지. |
| interfaces/agent_identity.py: permissions | 별도 private profiles.sqlite3의 CHECK(action IN ('read','propose')), task 범위 READ만 가능. 확장 시 별도 additive table 필요(§5); P5-01 DB 변경 없음. |
| domain/work.py, ports/work.py, infrastructure/work.py | TaskChange가 전체 TaskDetails와 상태를 받으며 objective 변경 가능, checkpoint는 역사 판 허용, accept는 caller expected revision 없음. 신규 계약은 변경 가능한 필드만 받고 현재 Task에서 서버가 병합; current checkpoint만, accept 입력과 저장 offer/current 판 대조. 기존 로컬 계약 유지. |
| domain/work.py: lease_expiration, advance, require_owner | 최대 1일, 만료 시 owner 유지, 만료 후 재획득 누락. READY claim, renew, expired reacquire/recovery 분리(P5-03). 새 owner 필요 없으면 기존 전이 사용. |
| infrastructure/current_evidence.py, work.py, agent_access.py | P5-00의 verify_current, SourceTarget/SourceRef, 실제 digest, 현재 출처/READ·계보 검증과 notes/criterion 검증을 재사용. 기존 이력 조회 의미를 현재 검증으로 바꾸지 않는다. |
| infrastructure/work_schema.py v6 및 command_schema.py v7, sqlite.py v1–11 | task revision/owner/lease/fence, checkpoint FK, offer terminal status, receipt op TEXT 및 audit/outbox 보존; 신규 operation 문자열을 append할 수 있다. 정본 migration 필요 없음. |

## 2. Agent 1.2 문법 (계획 계약, 공개 미지원)

1.2는 1.1의 모든 7개 연산을 동일 필드/결과/오류 의미로 상속한다. 단 get_capabilities와 get_receipt의 **1.2 전용 확장**은 아래에 한정한다. 기존 v1.0/1.1은 그대로 유지. HTTP /v2/agent, CLI stdin, MCP zaevis_request는 P5-06에서 같은 원문 문법과 결과를 사용한다. 앱 버전, DB/schema_version과 독립. 1.2 요청을 1.1로 내려서 자동 재실행하지 않는다.

공통: UTF-8 JSON 객체 하나, 65536 bytes, strict/frozen/extra forbid, duplicate keys 및 nonfinite/정밀도 손실 금지, 기존 UUID ASCII pattern과 소문자 정규화, 문자열 version="1.2"; 모든 신규 연산은 workspace_id, project_id, task_id(UUID) 필수. 예외: 상속된 get_capabilities는 기존 project_id 선택 + 1.2에서 task_id 선택(project_id 필수); get_receipt는 아래 구분. 정수는 JSON 정수 토큰만, 1..9007199254740991 revision, fence 0..동일 상한(claim만 0 가능), lease_seconds/offer_seconds 1..86400 필수. 키는 기존 ASCII 1–128자. 요청에 자기 actor_id, owner_id, Grant, clock/lease_until, status 이외 임의 수정 필드, 경로/URL, body 실행문 등을 받지 않는다. target_profile_id는 명시적 수신자 지명이지 인증 주체가 아니다. JSON Schema draft 2020-12와 원문 parser의 추가 검사를 나눠 검증한다.

공통 W(쓰기): request_key, expected_revision. F: expected_fence (claim 0 허용, 나머지 양수). 모든 필드는 필수로 표기한 것 외에는 명시하지 않는다. 쓰기 연산별 생략 불가 필드는 아래 표. 값이 없는 nullable 필드 외 null 금지. 배열 순서는 보존하며 중복 ID 거부. 새 값의 검증 상한: next_action 최대 4096 UTF-8 bytes(빈 문자열 가능), blocker/summary/completed/remaining 각 1..4096 bytes, blocker/completed/remaining 각 최대 32개, criterion_results 최대 64개, criterion ID 1..256 UTF-8 bytes(기존 ID 정확 비교, trim/case folding 금지), 각 criterion evidence 최대 32개, notes artifacts 최대 64개, decisions 최대 32개, tests 최대 32개. 전체 64 KiB 입력 상한 우선. No truncation; 기존 큰 Task는 USER 관리 경로 안내, 무단 재계획 금지.

| 1.2 신규 operation | 필드(공통 3 scope ID 외) | 결과 / 적용 구간 |
|---|---|---|
| get_own_lease | 없음 | task_id, revision, status, fence, lease_until(UTC), lease_active(bool); 현재 in_progress owner 자신만, 만료돼도 조회 가능. 비소유자는 UNAVAILABLE. P5-03 |
| claim_task | W, F, lease_seconds | receipt, READY→IN_PROGRESS; fence 현재 값 일치. P5-03 |
| renew_task | W, F, lease_seconds | receipt, 활성 owner만 새 lease 및 revision; fence 유지. P5-03 |
| reacquire_task | W, F, lease_seconds | receipt, 동일 owner의 만료 lease만; fence 증가. P5-03 |
| update_task | W, F, status(in_progress/blocked), next_action, blockers, criterion_results | receipt; criterion_results 전부 현재 ID 1회씩, 각 {criterion_id,result(passed/failed/not_run),evidence_artifact_version_ids}; 목표/설명/순서/추가·삭제 불가. blocked에는 blocker 필수. P5-04 |
| finish_task | W, F | receipt; 현재 기준 모두 passed, 근거 현재 유효, blocker 없음, 기준 비어있지 않음. P5-04 |
| create_checkpoint | W, F, notes | receipt, 현재 불변 Task revision에 고정. notes={summary,completed,remaining,decisions,artifacts,tests}, summary 필수 나머지 배열 생략→[]; decisions=[{asset_id,revision}], artifacts=version UUID 배열, tests=[{name,result}] (선택적 일반 보고, 근거 대체 아님). P5-04 |
| offer_handoff | W, F, checkpoint_id, target_profile_id, offer_seconds | receipt; 현재 판 checkpoint, 서버 계산한 expiry <= owner lease_until, target 별도 등록 profile. P5-05 |
| list_handoffs | after(UUID optional), limit(default 25,1..100) | items, next(UUID/null), 정확한 Task의 자신 수신 offer만 UUID 정렬; 읽기 전 한정 필터/페이지. P5-05 |
| get_handoff | offer_id | 권한 있는 source/target의 offer DTO(§3). P5-05 |
| accept_handoff | W, offer_id, lease_seconds | receipt; target 인증, 저장된 source fence와 expected_revision 일치; caller에 source fence 요구/노출 금지. P5-05 |
| end_handoff | W, offer_id, outcome(rejected/revoked/expired) | receipt; W의 revision은 확정 종료에는 offer.expected_revision와 일치, stale offer도 종료 가능; 역할/서버 시각 검사. P5-05 |
| get_evidence | artifact_version_id, locator(whole 또는 bytes:start:end), observed_hash(선택), mode(metadata/content, default metadata) | 계획된 제한 조회, P5-04 Application/P5-06 전송. §4 |

get_receipt 1.2: 기존 workspace/project + request_key만(knowledge.submit 의미 그대로) 또는 신규 task scope 3 IDs + command(위 쓰기 operation 이름 정확히 하나) + request_key. 두 분기는 disjoint; task_id와 command 둘 중 하나만 금지; 임의 내부 Operation 문자열이나 다른 actor 필드 금지. get_capabilities 1.2: 기존 필드 유지, server_operations는 **실제 배포된** 연산만, actions는 현 범위 권한, grant_eligible은 정적 권한 가능성(현재 owner/lease/근거 유효·실행 승인 아님). 정확 task_id 없으면 작업 변경 가능성 광고 금지. P5-01~05 공개 1.2 지원/광고 없음.

### 합성 요청 예

```json
{"version":"1.2","operation":"claim_task","workspace_id":"10000000-0000-4000-8000-000000000001","project_id":"20000000-0000-4000-8000-000000000002","task_id":"30000000-0000-4000-8000-000000000003","request_key":"claim-001","expected_revision":2,"expected_fence":0,"lease_seconds":900}
```

```json
{"version":"1.2","operation":"update_task","workspace_id":"10000000-0000-4000-8000-000000000001","project_id":"20000000-0000-4000-8000-000000000002","task_id":"30000000-0000-4000-8000-000000000003","request_key":"observe-001","expected_revision":3,"expected_fence":1,"status":"in_progress","next_action":"Review the synthetic price observation","blockers":[],"criterion_results":[{"criterion_id":"document-reviewed","result":"passed","evidence_artifact_version_ids":["40000000-0000-4000-8000-000000000004"]}]}
```

계획 문법 예시일 뿐 실행 가능한 현재 API가 아니다. 구체적 ID/내용 모두 합성.

## 3. 권한, 결과 및 멱등성

모든 신규 operation은 정확한 Task 계보와 Task 및 조상 workspace/project READ(상속 포함) 요구. 각 증거/decision 소유 Scope의 별도 READ, 실제 lineage 및 현재 권한 확인. 신규 managed profile task 권한은 **정확 task scope에만** 부여하며 workspace/project wildcard 상속 금지. 기존 READ/PROPOSE의 상속과 권한은 그대로. 기본 거부, 서버가 인증된 profile -> Actor를 결정한다. USER는 기존 로컬 관리 경로에서 Grant를 명시 부여/회수; Agent는 자신의 Grant를 부여/변경할 수 없다. 신규 권한은 다음 6개로 제한한다(이름 고정).

| 연산 | 신규 권한 (READ 공통) | 추가 조건 |
|---|---|---|
| get_own_lease | task_claim 또는 task_update 또는 task_checkpoint 또는 task_offer 또는 task_accept 또는 task_end | 현재 자신 owner; 만료 읽기만 |
| claim_task, renew_task, reacquire_task | task_claim | 각각 READY, 활성 owner, 만료 동일 owner |
| update_task, finish_task | task_update | 활성 owner; 유효 criteria/근거; 목표/기준 변경 금지 |
| create_checkpoint | task_checkpoint | 활성 owner + 현재 판 |
| offer_handoff | task_offer | 활성 owner; target이 같은 workspace의 다른 활성 profile, 해당 task READ+task_accept 및 현재 인계 근거 READ; 서버 해석, grant details 비공개 |
| list_handoffs, get_handoff | task_accept(수신) 또는 task_offer(송신 단건) | list는 target 자신만; get은 해당 source/target; 현재 READ/근거 |
| accept_handoff | task_accept | target 자신, 활성 source lease 및 stored/current 판/fence, target READ/근거; source profile가 비활성 또는 READ/task_offer 회수·만료되었으면 거절(사용자 복구로) |
| end_handoff | task_end | rejected target, revoked source, expired 둘 중 하나; active owner가 아니더라도 자신의 offer 종료 가능 |
| get_evidence | READ만 (기존 grant) | task와 조상 및 실제 자료 소유 Scope, 현재 검증; 파일 경로·임의 외부 조회 금지 |
| get_receipt | 원 명령 권한 + READ | 동일 actor·정확 scope·command, 현재 결과 참조 가시성 재검사; 과거 owner/lease는 요구하지 않음 |
| Task 생성/목표·기준 변경/취소/복구, Grant 관리, 지식 승인 | USER만 기존 신뢰 경로 또는 §6의 사용자 복구 | Agent 신규 계약에 없음; PROPOSE는 기존 지식 제안만 |

P5-02 구현 시 exact task grant와 auth 확인은 권한 lookup 이전과 mutation 이전에 같은 정책으로 적용. executor BEGIN IMMEDIATE → registry identity/generation/Grant 잠금 → 서버 UTC 시각 → READ/operation 권한 → receipt lookup → 새 요청만 domain owner/revision/evidence 검사 → 실제 mutation + Receipt/Audit/Outbox → commit → registry 잠금 해제. receipt replay도 현재 권한/공개 범위가 없으면 차단. 다른 교차 락 순서 금지. source/target profile 확인은 동일 pin된 registry transaction에서 처리(재진입 lock 금지). 기존 local USER/HTTP WRITE 계약 유지; 신규 agent에 일반 WRITE 전달하거나 다른 저장소에 사용 가능한 임시 WRITE를 생성하지 않는다. 새 operation별 permission/command 경계를 구현하고 저장소에 narrow action/operation-bound trusted interface를 사용한다.

신규 command receipt DTO: {receipt_id,request_key,command,target_id,outcome,status:"committed",before_revision,after_revision,result_ref,aggregate_id,processed_at}. 마지막 revision/ID 필드는 nullable (모두 명시), UTC RFC3339 timestamp. result_ref는 offer→checkpoint, accept→후속 checkpoint 등 기존 의미. target_id는 task/checkpoint/offer ID; aggregate_id는 task ID(새 adapter에서 명시), legacy에 해당하지 않는 경우 null. commit 상태는 완료/현재 소유권/실행 승인이 아니다. get_receipt의 부재와 숨은 참조는 UNAVAILABLE. 신규 receipt는 operation별 distinct 내부 이름 task.claim/task.renew/task.reacquire/task.progress/task.finish/task.checkpoint/task.offer/task.accept/task.end; 기존 task.change, checkpoint.create, handoff.offer/accept/close 및 knowledge.submit의 키 공간/해시를 변경하지 않는다. USER 복구는 task.recover, 무효 근거 복구는 task.repair. CommandEnvelope 기존 hash helper로 정규화된 1.2 operation+scope+정확 입력(키 제외, 날짜·server-generated ID/target actor resolution 제외)을 해시, defaults 명시 정규화, 배열 순서 보존. 동일 의미 UUID case/객체 key order 동일 해시; 다른 expected revision/lease/target/payload 동일 키는 충돌. 한 요청 한 커밋; 새 키 재수락 금지.

get_handoff/list_handoffs item DTO: {offer_id,task_id,expected_revision,checkpoint_id,status,expires_at,accepted_checkpoint_id,availability}. status는 저장 상태, availability=available/stale/expired/closed, 서버 현재 판과 lease로 계산하며 읽기는 저장 변경 없음. 현재 READ 및 연결 근거가 부족하면 단건 UNAVAILABLE, 목록에서 제외(숨은 개수·cursor 없음); source/target ID, grant, source fence, 다른 owner lease 미노출. 정확 Task의 수신자로 검색, 이미 볼 수 있는 item만 cursor에 반영. 필요 시 수신자가 checkpoint 내용을 검토할 수 있도록 get_handoff에만 authorized checkpoint={checkpoint_id,task_revision,notes} 추가(1.2 신규 projection; notes evidence/decision 검증, historical 상태 구분; 현재 Task context는 get_context). 만료/stale historical view는 검증 불가한 자료를 현 근거로 표시하지 않으며 불가하면 전체 UNAVAILABLE. 종료는 연결 근거 손상 때문에 자기 offer 종료를 못 하는 상황을 방지하기 위해 scope/role 검증 후 metadata-only 허용.

실패 envelope 기존 {version,code,retryable}, HTTP 및 CLI/MCP 매핑 ADR-0022. 신규 명세: 상태·역할·참조 부재/회수·근거 무효·stale revision/fence·만료·지원되지 않는 전이는 UNAVAILABLE(404, retryable=false), 정보 누출 없는 범위에서 기존 코드 유지. INVALID_REQUEST(400), UNSUPPORTED_VERSION(400), UNAUTHENTICATED(401), IDEMPOTENCY_CONFLICT(409), TEMPORARY_FAILURE(503, true), INTERNAL_ERROR(500), RESPONSE_TOO_LARGE(413) 및 상속된 Context 실패 코드 유지. 실패에 예외 원문/ID/경로/Grant/스택/숨은 개수 금지. 기존 expire 처리처럼 실제 terminal close된 outcome=expired는 committed receipt(성공적 종료)이며 수락 성공 아님. P5-01 결과 DTO는 합성 입력 검증만, 실제 응답 wiring 없음.

## 4. 근거 참조 및 제한 조회

기존 AcceptanceCriterion.evidence 및 CheckpointNotes.artifacts는 ArtifactVersion UUID만 저장한다. 직접 Event/부분 범위를 criterion에 새 컬럼으로 저장하지 않는다. Event와 관찰 locator/hash가 필요하면 기존 허가된 USER 경로로 관리 Artifact Version을 만들어 SourceRef provenance(event_id 또는 artifact_version_id 하나, locator, observed_hash)를 연결한다. 기존 fact proposal source는 whole만 유지. decision은 승인된 project.decision asset_id+revision, current revision 및 SourceRef 검증. source 종류/파일 유형/모델 제품은 권한 또는 Knowledge type이 아니다. 비코딩 자료도 동일 계약.

P5-00 verify_current를 모든 retained/new criterion/notes/offer/accept 및 현재 조회에서 공유한다. 관리 파일 전체 SHA-256, 지원 locator(whole 또는 bytes:0:7 등 시작 포함/끝 제외, 7자리 이하, 정규 무부호), observed_hash, 계보(깊이 32, 참조 256), redaction/정정/철회·Scope/READ. 외부/opaque는 허가된 과거 이력만, 증거로 승격 금지. 순번 검사만으로 마지막 출처 행 소실/순번 재작성은 발견 불가; 외부 파일 동시 변경을 SQLite가 원자화하지 않음. source 해시 일치는 관찰 바이트이지 실제 사실/의미 검증이나 USER 승인 아님. 무효 근거를 제거·교체하는 update는 허용, 제거된 과거 근거를 새 상태 검증에 강제하지 않는다.

get_evidence: 명시 task scope에서 접근 가능한 실제 조상 소유 ArtifactVersion ID 하나, enumeration 없음. metadata result={artifact_version_id,media_type,digest,locator,observed_hash,byte_length,content_base64:null}; mode=content는 동일 필드 + 선택 범위 실제 base64 bytes(최대 65536 raw bytes, 전체 응답 <=1 MiB); binary도 동일, MIME은 문자열 metadata로만 취급하고 실행/렌더링하지 않는다. whole이 cap 초과면 metadata만 요청하거나 지원 range로 명시 요청; content 모드 초과 RESPONSE_TOO_LARGE, 자동 자르기 금지. observed_hash 생략 시 서버 계산, 지정 시 불일치 UNAVAILABLE. 관리 파일 descriptor에서 전체 해시 및 선택 범위 해시/bytes를 함께 확인하고 반환할 정확한 bytes를 bounded buffer로 유지(검증 뒤 다른 open으로 파일 변경 우회 금지). 원본 전체는 streaming; P5-00 limits 및 안전한 open 유지. 권한·현재효력 반환 전 재확인. 외부 fetch, storage_ref/path/secret/credential, 신규 upload/ingestion, 이미지 OCR/새 locator 없음. 참조 조회는 작업 완료 승인이 아니며 사본 회수 불가.

## 5. Migration 결정 (P5-01은 불변)

정본 v1–v11 SQL/checksum 및 schema 그대로. task_revision의 상태/owner/lease/fence와 details JSON, work_task CAS, task_checkpoint/handoff FK, command_receipt.operation TEXT 및 outbox event_type 활용. 새 operation enum/코드만 후속 추가; migration v12 요구 없음. 기존 historical receipt/offer/notes/criteria 수정 금지. Task 전용 Evidence 쓰기/새 Observation 테이블 없음.

프로필 DB는 정본 ledger와 별개. 현재 permissions CHECK가 read/propose에 한정되므로 P5-02에 **additive task_permissions table** 필요(기존 permissions 변경 없음). 제안 확정 DDL 형태: profile TEXT NOT NULL REFERENCES profiles(profile), project TEXT NOT NULL CHECK(project<>''), task TEXT NOT NULL CHECK(task<>''), action TEXT NOT NULL CHECK(action IN('task_claim','task_update','task_checkpoint','task_offer','task_accept','task_end')), expiry TEXT nullable, PRIMARY KEY(profile,project,task,action), STRICT. 기존 profile id hex 및 scope UUID 저장 관례 재사용. 기존 DB에는 table 없음=새 권한 0; 자동 승격 금지. USER 명시 관리 시 트랜잭션으로 CREATE IF NOT EXISTS 및 두 권한 집합 CAS/교체, 실패 전체 롤백, 현재 profile generation/active 및 실제 task parent 조회 확인. 기존 replace_grants의 빈 집합은 기존 의미대로 전체 회수(두 집합 삭제)한다. task_permissions가 있는 프로필의 nonempty legacy 권한 교체는 새 전체 권한 snapshot CAS 관리 경로로 안내하며 변경 없이 거절한다(권한이 숨은 상태로 유지·부활하지 않도록). 새 관리 경로는 READ/PROPOSE와 task 권한을 모두 명시 검토/편집하며 두 집합을 단일 transaction에서 CAS·교체한다. profile revoke 시 두 집합 모두 효력 상실. P5-02부터 기존 1.0/1.1 capability projection에는 신규 task actions를 필터링하고, 실제 1.2 공개 전에는 관리 UI의 신규 권한을 일반 사용자에게 광고하지 않는다. 운영자 명시 등록 시만 schema 확장; 읽기/실행 자동 생성 금지. 기존 버전 서버로 rollback 시 agent 1.2는 지원되지 않으며 추가 권한은 사용되지 않음; 업그레이드 후 재승인 정책·관리 화면 표시 P5-02/08에서 시험. private DB 보안/backup 별도 정책 유지; 도메인 백업에 프로필 DB를 새로 포함하지 않는다. P5-01은 DDL 실행/enum·runtime wiring 금지; 문서/합성 schema contract만.

## 6. 소유권 및 실패 복구 (P5-03~07 구현)

```mermaid
stateDiagram-v2
    READY --> IN_PROGRESS: claim / revision+1 fence+1
    IN_PROGRESS --> IN_PROGRESS: renew or progress / revision+1
    IN_PROGRESS --> IN_PROGRESS: expired same-owner reacquire / revision+1 fence+1
    IN_PROGRESS --> IN_PROGRESS: accept or USER recovery / revision+1 fence+1
    IN_PROGRESS --> BLOCKED: owner reports blockers
    IN_PROGRESS --> COMPLETED: all criteria passed and evidence valid
    BLOCKED --> READY: USER resolves blockers
```

서버 UTC, 1..86400 seconds 제한, now>=lease_until 만료. claim requires READY 및 current fence, renew 활성 동일 owner만(새 expiry=now+duration; 기존 upper bound), 일반 update는 lease/fence 불변. expiry 자체 상태/owner 변경 없음. expired reacquire 동일 owner + 현 Grant + exact revision/fence 및 남는 현재 근거 검증, fence+1; 근거가 무효하면 재획득과 동시에 실행을 허가하지 않고 USER 복구/근거 정정 경로로 처리한다. Agent block/finish owner 및 lease 제거, fence 유지. terminal completed/cancelled 금지. 오래된 fence로 쓰기 0; revision/fence overflow 안전 정수 경계에서 거절.

USER recovery는 별도 **로컬 USER 관리** 기능(P5-03), Agent 계약 및 MCP에 없음. USER의 정확 Task READ와 WRITE, 인증된 USER 및 명시적 조작, expected_revision/fence, reason(1..4096 UTF-8 bytes), request_key, target_profile_id, lease_seconds. 기존 ADR-0007의 만료 후 회수만 허용(활성 lease의 강제 탈취 금지; Grant 회수 즉시 쓰기 차단하되 만료까지 기다림). current in_progress / expired, 대상 활성 등록 profile, task_claim+READ 및 현재 유효 근거 확인, 새 owner·revision·fence·lease 및 이전 offered 무효화·Receipt/Audit/Outbox 단일 트랜잭션. 보존된 근거가 무효하여 recovery 불가하면 P5-03/04의 별도 USER-only task.repair(로컬 관리, 만료 in_progress에 한정, 현재 READ/WRITE, expected revision/fence, request_key, 명시 reason, 제거할 criterion ID와 근거 version ID의 정확 목록)를 통해 해당 criterion을 not_run으로 낮추고 지정된 무효 근거만 제거한다. 새 revision/fence+1, BLOCKED/owner·lease 해제, 명시 blocker 및 이전 offered revoked, Receipt/Audit/Outbox를 원자적으로 저장한다. 남은 근거 검증 필수; 이후 USER READY→claim. 기존 목표·기준 정의 변경 금지. 이 명령 역시 P5-01에는 구현하지 않는다. 결함 있는 근거를 숨기거나 source 대체 자동화 금지. reason은 민감정보 금지; 원문을 audit/outbox에 복사하지 않으며 필요하다면 기존 checkpoint notes에 명시 기록, receipt hash로 request 결합; 새 migration 없이 불가하면 별도 검토. Recovery 시 이전 offered는 revoked로 기록하고 새 offer 필요; 다른 revision 갱신에서는 status 저장 변경 없이 stale 판정. expire/reject/revoke는 source/target role과 현재 시각, terminal replay 정책을 따르고 이미 accepted 새 키 실패. 새로운 복구 기능은 P5-03 검수 전 절대 활성화하지 않는다.

Offer는 owner 변경 아님. 현재 checkpoint만 허용. renew나 update로 판 변경 시 기존 offer stale; 수락 시 expected_revision==stored offer/current, stored source fence/owner/lease 및 target 권한/근거 모두 검증. source profile/current identity 권한은 target에 공개하지 않고 서버 내 확인. acceptance atomic 후속 checkpoint+new owner/fence/lease/revision+accepted status+Receipt/Audit/Outbox. 같은 판 두 수락/claim/renew/recovery 독립 연결 최대 1 성공. 기존 저장 명세상 만료가 먼저 판정되어 expired terminal outcome이면 새 owner 0; 새 키의 이미 accepted 재수락 0.

응답 유실/timeout/cancel/restart: 같은 profile/정확 scope/command/key로 get_receipt 먼저 조회. UNAVAILABLE은 없음과 권한 회수 구분 못하므로 새 키 생성/외부 작업 재실행 금지. 현재 인증/권한을 확인한 후 동일 원 요청+key 재시도 가능, 이미 성공은 동일 receipt, 변경 입력 키 재사용은 충돌. stale/expiry/revoke 시 현재 Task/own lease 및 P4 Context 재조회, 명시 reacquire/recovery 또는 새 승인 전 작업 중단. receipt 성공 이후 화면 갱신 실패는 별도로 표시. 인계 수락 후 B는 최신 Context와 own lease 재조회 후에만 작업, 과거 checkpoint/agent 보고를 현재 실행 허가로 해석하지 않는다. 외부 Git/파일/컴퓨터의 부수효과는 fence로 취소 불가. Restore Epoch/복구본 Command·Outbox 실행 차단 유지. 본 단계는 계약 검증이지 경합/실행 실증 완료가 아니다.

## 7. P5-01 구현 산출물과 독립 검수 (A01–A12)

P5-01은 신규 **비실행** agent 1.2 grammar/result DTO와 생성 schema, 승인된 문법 fixtures, 권한 정책 순수 매트릭스 fixture, 설계 ADR(본 결정 참조), 합성 contract 테스트만. 권장 파일 interfaces/agent_contract_v12.py 및 interfaces/agent_result_v12.py 또는 전용 contract package; 기존 실행 진입점에서 import/dispatch하지 않음. 독립 schema export 함수/개발용 모듈 실행만 가능, 서비스 시작·DB 접근·권한 등록·production CLI/HTTP/MCP 연결·capability 광고 금지. 이전 grammar의 원문 검증 utility를 안전하게 재사용하되 1.0/1.1 공용 계약/스키마 출력과 transport 동작 변경 금지. 1.2 schema와 result schema fixture를 backend/tests/fixtures에 commit, parser/schema differential tests; JSON 숫자/duplicate/byte 상한은 schema가 표현 못 하는 차이를 문서화. ADR은 채택된 설계/미구현 범위 분리. 권한 매트릭스는 순수 긍정/부정 샘플만, runtime enforcement는 P5-02+.

| ID | 독립 검수 수용 기준 |
|---|---|
| A01 | 최신 dev 및 P5-00 exact SHA, 리뷰/CI 대조; §1의 각 code path와 migration v1–11, private profile DB CHECK 실제 대조; 누락/충돌 문서화. |
| A02 | 신규 13개 operation + 상속 7개에 version discriminator, required/optional/nullable type/result fixture 및 generated schema 일치. 합성 예시 전부 parse; 잘못된 조합 거절. |
| A03 | 원문 duplicate keys(중첩 포함), invalid UTF-8, JSON 비객체, NaN/Infinity, numeric precision, bool-as-int/float-as-int, UUID alias, extra fields, 범위·길이·배열/byte 한도, unsupported version/operation 거절. |
| A04 | 1.0/1.1 schema fixtures·negotiation·result·HTTP/CLI/MCP 기존 계약 그대로. 공개 1.2 요청은 UNSUPPORTED_VERSION, 신규 op를 구버전 요청에 넣으면 INVALID_REQUEST. 공개 capabilities/transport/tools/list/권한 목록 증가 0. |
| A05 | matrix positive/negative fixture: 정확 task scope/조상 READ, 권한별 allowlist, 교차 workspace/project/task, actor/Grant 위조, 임의 target/owner/fence, USER 전용 operation, read/propose-only agent 금지. scope-dependent 판단은 응용 단계에서 실측할 것으로 표시. |
| A06 | update/finish/claim/renew/reacquire/checkpoint/offer/accept/end 문법이 §6 필드/상태 정책과 일치. 전체 TaskDetails, 목표/기준 정의, target actor, expiry 시각, 임의 status/operation 주입 거절. |
| A07 | 근거는 version UUID, current evidence 사용 경계 및 SourceRef 형식과 기존 codec 호환; 비코딩 JSON/text/Artifact 예시, 잘못된 locator/hash/외부 경로 및 content 한도 fixture; 무결성/의미/승인 분리. |
| A08 | 결과 allowlist schema: receipt target/ref, own lease scope, offer projection, content_base64 cap, error envelope; secret/path/내부 grant/owner 및 source fence/exception 원문 없음. 기존 proposal receipt 불변. |
| A09 | operation별 key/request hash 정규화 fixture: UUID case/key order/default, changed input conflict 예상, 같은 actor/scope/command/key receipt identity; response-loss/terminal/expired/replay truth table. 실제 트랜잭션 실증은 후속. |
| A10 | v1–11 SQL/checksum, 기존 정본/registry schema, dependencies lock 변경 없음. 별도 task_permissions 필요성, fail-closed upgrade/rollback/revoke 및 USER 관리 정책 문서 근거. |
| A11 | 정적 import/dispatch·public schema/capabilities diff와 실행 regression: 전체 production entrypoint에서 1.2 비실행, parser/result generator가 DB/파일/네트워크/명령 쓰기 없음. 기존 P5-00 구현 테스트 회귀, H01–H12 유지. |
| A12 | locked Ruff/Pyright Strict, Linux Python 3.12/3.13 pytest, Chromium, 레거시, 정확 구현 SHA 양 CI 성공, 별도 result/review 기록. 실행/누락 명시; pending·실패·미검증 핵심 기준은 PASS 불가. |

P5-01의 PASS는 설계 계약 및 비실행 검증 PASS다. P5-02 Application adapter/권한 관리, P5-03 Lease/recovery, P5-04 progress/evidence/checkpoint, P5-05 Handoff, P5-06 실제 공개, P5-07 client, P5-08 UI, P5-09 실제 두 모델 실증 및 P5-10 Exit Gate H01–H12 유지. Computer Use 수집, 신규 모델 래퍼, 원격 실행/동기화, 멀티모달은 기존 후속 범위. 구현 결과는 docs/handoff/results/P5-01-<implementation-short-sha>.md, 독립 리뷰 별도. P5-02는 독립 PASS 이후만 활성화한다.
