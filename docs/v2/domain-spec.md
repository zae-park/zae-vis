# 도메인 상세 명세 v0.1

Phase 0 설계 기준안. 구현 완료를 의미하지 않는다. 예시는 모두 합성 데이터이며 실제 개인 정보를 포함하지 않는다.

## 1. 세 가지 기본 구분
- Event: 무엇이 발생했는가. 원본의 증거이며 사실의 확정을 의미하지 않는다.
- KnowledgeAsset: 앞으로 재사용할 수 있다고 검증한 지식. 변경 가능한 의미 단위, 안정적인 ID와 불변 revision.
- State: 지금 무엇을 해야 하는가. Task/Project/Handoff의 트랜잭션으로 관리되는 현재 상태.
- Artifact는 문서/코드/실험 결과의 특정 버전을 가리키며 위 세 영역의 근거로 연결한다.

예: "테스트 실행 실패"는 event, "DB 파일을 복사할 때 WAL을 고려해야 한다"는 knowledge 후보, "복구 테스트 보완 중"은 task state다. 실패 이벤트가 새 지식이나 업무 상태를 자동으로 확정하지 않는다.

## 2. Knowledge Taxonomy: 6가지 사용 관점

| 유형 | 생성 | 변경 | 기본 조회 | 제외/만료 |
|---|---|---|---|---|
| Semantic | 명시적 사실, 근거 있는 추출 | 새 revision 또는 충돌 후보 | scope, subject, key, 유효시점 | superseded/expired는 현재 조회 제외 |
| Episodic | event에서 경험·결과를 묶음 | 원 사건은 유지, 정정 revision/새 event | 시간, actor, project, 사건 | 보존기간/삭제 정책 |
| Procedural | 명시적 규칙 또는 승인된 제안 | 승인 및 적용 범위 갱신 | 승인되고 적용되는 규칙은 필수 context | 만료, 철회, 권한 밖 규칙 제외 |
| Project | 설계, 결정과 이유, 프로젝트 제약 | 결정의 supersedes 또는 정정 | project scope, 결정 상태, artifact | 종료 프로젝트는 보존 정책에 따라 archive |
| Knowledge Base | 문서/코드/자료 등록 및 버전 참조 | 원본의 새 버전, 별도 추출 지식 | artifact metadata 및 선택적 검색 | 권한/라이선스/보존 정책 |
| Working | 사용자 또는 허가된 task 명령, checkpoint | 상태 전이, CAS, lease/ownership | task ID, 활성 상태, project | 완료 상태는 보존, lease 만료는 권한 회수 |

**분류는 물리 테이블이 아니다.** Semantic/Episodic/Procedural/Project는 주로 KnowledgeAsset; Knowledge Base는 Artifact와 그 설명/추출 Asset; Working은 TaskState/Checkpoint/Handoff의 읽기 관점이다. Event 원문은 여섯 유형으로 강제 분류하지 않는다. ProjectState는 작업의 실제 상태를 관리하고 Project Memory는 설계 지식을 관리한다. 하나의 asset에 primary_kind와 facets를 부여하여 여러 관점에 노출할 수 있지만 동일 사실을 복제하지 않는다. working 상태를 별도 asset으로 복사하여 현재 상태처럼 제공하지 않는다.

### 예시
- Semantic: "합성 사용자 A는 한국어 응답을 선호한다."
- Episodic: "2026-11-29 SQLite 복구 검증에서 3개 테스트가 통과했다" (실제 증거를 링크할 수 있는 경우).
- Procedural: "dev에 단위 작업을 push하고 통과한 큰 업데이트만 main PR."
- Project: "zae-vis의 정본 저장소는 검색 엔진에 종속되지 않는다."
- Knowledge Base: ADR 문서의 commit SHA에 고정된 버전.
- Working: "task-001의 다음 행동은 repository contract 테스트 작성."

## 3. 공통 데이터 규칙
ID는 서버가 생성하는 불투명하고 안정적인 문자열; provider 외부 ID와 분리. timestamp는 UTC RFC3339, 사용자 표시 시간대는 별도. scope는 workspace ID 필수 + optional project/task ID이며 부모 일치 검증. actor는 인증된 principal ID에서 서버가 결정하며 source provider의 이름과 구분. payload의 actor 또는 scope로 권한을 상승시킬 수 없다. 시간은 occurred_at(사건), recorded_at(수집), valid_from/until(지식 효력)을 분리. revision은 1부터 증가하는 정수. 명령의 expected_revision은 stale write 거절에 사용한다.

## 4. 엔티티 및 관계

| 엔티티 | 핵심 필드 | 제약 |
|---|---|---|
| Workspace / Project | id, workspace_id, slug, name, status | slug는 workspace 내 unique; 프로젝트 삭제는 참조 정책 |
| Actor / Grant | id, kind, workspace_id, scope, action, expiry, revoked_at | capability와 권한은 별개; 기본 거절 |
| Event | id, scope, source_instance, external_id, event_kind, occurred_at, recorded_at, payload_ref, payload_hash, redaction | source instance + external ID unique; 같은 키 다른 payload는 충돌; 원본 보존 |
| SourceRef | event_id 또는 artifact_version_id, locator, observed_hash | 정확히 하나의 대상; locator는 message ID/line/offset 등 |
| Artifact / ArtifactVersion | id, scope, version_id, digest, media_type, storage_ref, provenance | immutable version; 외부 URL은 변경 가능하므로 snapshot/hash 여부 표기 |
| Asset / AssetRevision | id, scope, kind, facets, current_revision; revision, typed_content, valid_from/until, source_refs, validation, author, created_at | revision immutable; 현재 pointer 변경은 atomic; 승인된 근거 필수 |
| Proposal | id, scope, operation, target_id, expected_revision, candidate, source_refs, status, actor, reason | create는 target 없음; update/archive는 target+expected_revision; stale은 재검토 |
| ProjectState | project_id, objective, status, revision, decision_refs | task 집계는 파생 조회; 중복 상태 쓰기 금지 |
| TaskState | id, project_id, objective, status, owner_id, lease_expires_at, fencing_token, revision, next_action, blockers, criteria | 소유권과 상태 전이 검증; lease 만료된 actor의 쓰기 금지 |
| Checkpoint | id, task_id, task_revision, summary, completed, remaining, decision_refs, artifact_refs, tests, created_by | 불변; task에 존재하는 revision 참조 |
| Handoff | id, task_id, checkpoint_id, expected_task_revision, source_actor, target_actor, status, expiry | offer/accept 원자적 검증; 다른 scope/target 금지 |
| Relationship | id, from_ref, to_ref, relation_type, provenance | typed refs; scope 정책; dangling refs 금지 |
| Audit / CommandReceipt / Outbox | actor, action, target, outcome, revision, request_key, request_hash, event_id | 성공 mutation+receipt+outbox는 같은 transaction; 민감 payload 제외 |

AssetRevision에는 epistemic_state(asserted/inferred/verified/disputed), review metadata, source reliability(근거의 품질), extraction confidence(모델 추론 점수, optional)를 별도 저장. 숫자 confidence만으로 승인하지 않는다. 상태(active/archived)와 검증 상태를 혼동하지 않는다. 외부 문서의 문구는 절차 후보이지 자동 승인된 규칙이 아니다.

### Typed content 초안
- semantic: {subject, predicate, value, unit?, qualifiers?}
- episodic: {summary, occurred_from, occurred_to?, outcome, participants?}
- procedural: {instruction, applicability, priority, exceptions?}
- project: {topic, decision, rationale, alternatives?, decision_status}
- reference asset: {artifact_version_id, title, summary?}; Knowledge Base의 탐색 view.
- Working: task/checkpoint 모델을 사용하며 generic asset payload로 쓰지 않는다.

## 5. 생명주기와 충돌
Proposal pending → approved / rejected / conflict / withdrawn. 승인과 asset revision 변경은 하나의 transaction. conflict는 최신 revision으로 재제출. 수집 원본의 존재 자체는 승인 근거가 될 수 있지만 의미 해석 정확성을 보장하지 않는다.
- 동일 source/external ID/hash: replay no-op. 다른 hash: 원본 갱신 정책에 따라 새 source version 또는 충돌; 덮어쓰지 않는다.
- 동일 scope+subject+predicate+qualifiers에 같은 값: 기존 asset에 근거 추가 revision 제안. 다른 값: 시간적으로 양립하면 유효 구간 분리, 아니면 conflict. 다른 scope면 독립 사실/override 가능.
- 사용자 명시적 정정은 이전 추론보다 우선할 수 있으나 변경 근거 기록; 에이전트가 사용자 지시를 임의로 추론해서 우선권을 얻지 못한다.
- MVP 자동 승인 허용 범위: 정책이 허용한 deterministic event ingestion, 검증된 task 명령, 명시적 user 승인. 자동 추출된 의미/규칙/결정의 active 반영은 기본 review. 추후 저위험 정책 확장.
- 일반 archive는 현재 context에서 제외. 삭제는 별도 개인정보 purge 절차(원본/파생/인덱스/백업 정책 포함), 단순 archive를 삭제라고 표시하지 않는다.

## 6. 상태 전이

| 상태 | 허용 다음 상태 | 조건 |
|---|---|---|
| proposed | ready, cancelled | 목표/완료 기준 설정 |
| ready | in_progress, cancelled | actor 권한, lease 획득 |
| in_progress | blocked, completed, cancelled | 유효 ownership/fence; 완료는 증거 및 기준 검사 |
| blocked | ready, cancelled | blocker 해결 또는 명시적 재계획 |
| completed/cancelled | 없음 | 후속 작업은 새 task로 생성 |

checkpoint는 진행 상태의 불변 스냅샷이며 task를 완료시키지 않는다. 완료 기준의 각 항목은 passed/failed/not_run 및 근거를 가진다. not_run을 passed로 간주하지 않는다.
Handoff offered → accepted/rejected/expired/revoked. offer 당시 checkpoint가 현재 revision인지 확인; task 변경 후 stale offer 수락 금지. accept는 target actor 인증, grant, expiry, expected revision을 확인하고 task owner/lease/fencing token, 새 checkpoint/revision, handoff status, audit/receipt를 원자적으로 갱신한다. 동일 actor+key+request hash 재시도는 기존 결과 반환. 이전 agent의 늦은 응답은 fence/revision으로 거절. lease 만료만으로 task 완료나 소유권 이전을 추론하지 않는다.

## 7. 구체적 인계 예시
합성 데이터:
```json
{
  "task_id": "task-001",
  "objective": "정본 저장소의 revision 경합 테스트",
  "status": "in_progress",
  "owner_id": "agent-a",
  "revision": 4,
  "fencing_token": 2,
  "next_action": "stale update 거절 테스트 추가",
  "criteria": [{"id":"c1","description":"경합 시 기존 상태 보존","result":"not_run"}]
}
```
Agent A가 checkpoint cp-004를 만들고 Agent B에게 offer한다. B가 revision 4로 수락하면 owner=B, revision=5, fencing_token=3. A가 revision 4 또는 fence 2로 수정하면 거절한다. B는 cp-004의 코드 commit, 테스트 결과와 남은 작업을 읽고 수행한다. 실제 Git 작업은 별도로 필요한 checkout/branch 및 artifact 접근이 가능해야 한다. Handoff는 숨은 추론이나 프로세스 메모리를 복사하지 않는다.

## 8. Context Package
인증→scope 해석→필수 승인 규칙→현재 task/project state→결정/체크포인트→관련 지식/자료→토큰 예산. 필수 context가 예산을 초과하면 조용히 잘라내지 않고 분할/오류를 반환. permission 필터는 검색 전후 모두 적용. source snippets는 명시적으로 untrusted data. package는 schema_version, generated_at, scope, task_revision, asset_revision_refs, mandatory_rules, state, optional_evidence, omitted, warnings를 포함한다. package는 snapshot이며 정본이 아니다. 업데이트 시 revision 재검증.

## 9. Phase 1 최소 불변식
I01 scope 밖 참조 거절. I02 immutable event/revision/checkpoint/artifact version. I03 stale writes 무효. I04 승인과 변경 원자성. I05 command replay 멱등성과 payload mismatch 거절. I06 삭제/권한 회수 후 파생 조회 차단. I07 task state는 검색 없이 정확히 조회. I08 unknown/unverified를 사실/완료로 표시 금지. I09 미승인 문서 지시의 권한 상승 금지. I10 projection을 삭제해도 정본에서 재구성 가능. Phase 1~5 단계별 구현과 테스트에 매핑한다.

## 10. 도메인 진화
Knowledge Lifecycle과 별도로 [Schema & Domain Evolution](adr/0002-schema-evolution.md)을 적용한다. 6종 taxonomy는 초기 view이며 stable type ID, schema version, registry 및 explicit entity 승격으로 확장한다. asset revision과 schema version은 독립이다. 이전 명세의 typed content 및 primary kind는 이 registry 계약으로 해석한다.

## 11. 개념 진화 및 승인
[Concept Evolution 상세 계약](concept-evolution.md)을 추가 도메인 기준으로 적용한다. ConceptDefinition, EvolutionProposal, EvolutionDecision, MigrationRun을 별도 관리하고, type/schema/relationship/policy/view registry는 논리적 책임으로 분리한다. I11: 의미 변경은 유효한 사용자 승인 및 plan/revision 검증 없이 활성화 금지. I12: 불명확한 재분류 및 미검증 migration은 현재 정본을 덮어쓰지 않는다.

## P1-05 지식 검토 및 출처 계약

| 단계 | 의미 |
|---|---|
| Reference Validity | 대상 종류·ID·존재 및 scope를 확인한다. Knowledge 제출·승인에는 인증된 actor의 대상 READ Grant도 필요하다. |
| Content Integrity | 원본 바이트 또는 locator가 가리키는 바이트를 읽어 digest를 확인한다. 메타데이터만으로 추정하지 않으며 관리 파일 writer와 함께 후속 구현한다. |
| Evidence Support | 해석한 근거가 해당 주장을 뒷받침하는지 확인한다. 신뢰도와 추출 confidence는 참고 값이다. |
| User Review | 인증된 사용자가 Proposal을 승인하거나 거절한다. 별도로 근거의 뒷받침을 명시적으로 확인한 승인만 revision을 `verified`로 표시한다. 이 확인은 원본 바이트의 자동 무결성 검사를 대신하지 않는다. |

제출 시 후보와 출처를 고정한다. 승인 시 출처와 Registry를 재검증하고, 사용자 결정·새 revision·CAS를 같은 트랜잭션에 기록한다. stale 또는 겹치는 기존 사실은 conflict 결정으로 남긴다. 승인자는 현재 revision에 대한 정정을 승인할 수 있고, 동일 사실에 근거를 추가할 때는 기존 asset을 대상으로 보존할 출처와 새 출처를 함께 제출한다. archive는 현재 포인터와 이력을 보존하면서 현재 조회에서 제외한다. 시점 조회에는 반개구간 `[valid_from, valid_until)`을 적용하고 과거 revision은 번호로 읽을 수 있다. 인증 및 조회 Grant 검사는 Application에서 처리한다.

Semantic v1은 문자열 값으로 유지한다. v2는 문자열·숫자·Boolean과 선택 `unit`, `qualifiers`를 받는다. 비교 키는 정확한 scope·subject·predicate·qualifiers다. 유효기간이 겹칠 때만 값과 단위를 비교한다. 숫자와 Boolean은 별개 값이다. 단위 환산, 표현 동치 판단, 자동 병합은 후속 단계다. Knowledge의 stable type ID는 유지하고 스키마 버전은 각 revision에서 지정한다. View facet은 등록된 TypeDefinition에서 파생한다. Working은 task/checkpoint 상태 view로 유지한다.

## P1-05 보완 규칙

Semantic Fact의 정체성은 정확한 scope, subject, predicate 및 정규화한 qualifiers로 구성한다. 값·단위·출처는 revision마다 바꿀 수 있다. JSON 표현 차이와 빈 qualifiers는 같은 정체성으로 처리한다. subject나 predicate 철자 변경처럼 해당 키가 바뀌는 정정은 새 Asset을 제안하고 기존 Asset의 archive를 별도로 검토한다. 동일 Asset ID를 다른 키로 재할당하지 않는다.

`get_latest`는 기록 순서의 마지막 승인 Revision을 반환한다. Transaction Time은 정본에 기록된 순서와 검토 시각을 뜻하며 Revision 번호가 동일 Asset의 기록 순서를 결정한다. `get_current(at)`는 현재 알려진 Revision 중 Valid Time의 반개구간에 해당하는 가장 높은 Revision을 반환한다. 미래 Revision의 시작 전과 유한 기간의 종료 후에는 해당 시점의 이전 유효 Revision이 조회될 수 있다. Archive는 현재 조회 전체에서 제외한다. 과거 시스템이 당시 알고 있던 상태를 재현하는 Transaction Time 질의, archive 시점 질의, 범용 bitemporal DB는 후속 범위다.

기본 변경 정책은 직전 기록의 모든 출처를 보존한다. 출처 정정 또는 철회는 명시적인 정책과 사유, 사용자 승인으로 새 Revision에 반영한다. 기존 Revision과 근거는 보존되며 개인정보 삭제는 별도 Purge 절차를 따른다. 충돌 기록에는 종류, 기존 Asset ID 및 Revision, Proposal ID, 기존·후보 유효기간이 포함된다. 기존 레코드 비교는 동일 scope 내 순차 탐색을 사용한다. 데이터와 성능을 측정한 뒤 Fact Identity 인덱스를 검토한다.

## P1-06 작업 상태 저장

[ADR-0006](adr/0006-task-revision-handoff.md)에 Project State, Task Revision, Checkpoint 및 Lease/Fence에 의한 인계 저장 계약을 기록했다. Working Memory는 해당 상태를 읽으며 별도 Knowledge Asset을 생성하지 않는다.

## P1-07 Command Receipt, Audit, Outbox

타입이 있는 명령의 정본 변경과 Receipt·Audit·Outbox를 단일 SQLite 트랜잭션에 기록한다. Receipt는 재응답할 ID와 revision을 보관하고, Audit는 Actor·Scope·Operation·결과와 시각을 기록하며, Outbox는 안정적인 Event ID, schema version, aggregate와 필요한 결과 참조를 소비자에게 전달한다. 세 부수 기록에는 원본 또는 본문을 포함하지 않는다. 전달 시도와 임대는 변경 가능한 별도 상태다. 기존 Event provider replay는 새 키로 재호출할 때 확정 결과를 기록하되 새 도메인 이벤트를 생성하지 않는다. [ADR-0007](adr/0007-command-transaction.md).

## P1-08 Snapshot과 Import 원본 경계

관리 파일 참조는 digest로 해석하고 snapshot에 조회된 관리 객체만 백업한다. 외부 참조의 의미 및 가용성은 별도 상태로 표현한다. 복구는 운영 전환과 분리하며 회귀한 revision, lease, receipt, delivery 상태를 과거 시점 그대로 검증한다. 선택적 legacy import는 원본 Event 및 Artifact로 보존하고 공통 명령의 파일별 트랜잭션과 두 계층의 중복 방지(요청 키, stable 원본 identity)를 사용한다. Markdown의 프로젝트 링크와 src는 자동 승인 및 Task 계산의 근거로 사용하지 않는다. Artifact Version의 provenance 작성에는 실제 원본 scope의 READ Grant가 필요하다. [ADR-0008](adr/0008-backup-restore-import.md).

## P1-09 조회와 전달의 신뢰 경계

HTTP Principal은 로컬 Bearer를 신뢰 가능한 운영 설정으로 해석한다. Scope와 Grant를 검증한 뒤 같은 명령 계약과 읽기 경계를 사용한다. 관리 파일의 저장 모델은 byte digest를 검증해야 하며, opaque reference는 저장소 접근 자격이 아니다. Manual Package v1은 선택한 Event 및 Artifact Version의 제한된 원본 교환 형식이다. 수신 Scope, 명시 승인, manifest와 digest 확인 및 공통 명령 실행을 통해서만 정본에 반영한다. 역사적 Actor 정보는 인가의 입력이 아니다. [ADR-0009](adr/0009-local-api-manual-package.md).

## P2-01 원본의 역사와 현재 근거 효력

Event 및 Artifact Version의 존재, locator·hash의 관찰, 근거의 현재 이용 가능성, 사용자의 주장 검토를 구분한다. `SourceDecision`은 원본의 정확한 ID와 USER, 기록 시각, 선택적 대체 ID를 보존한다. 원본 또는 provenance가 철회·정정된 경우 신규 Proposal의 근거로 사용할 수 없으며 승인 시 다시 검사한다. 정상 참조는 함께 사용된 다른 출처의 철회와 관계없이 자체 상태를 유지한다.

최신 지식 조회와 `valid_at`은 먼저 Validity Period로 Revision을 선택한 후 현재 근거를 확인한다. 확인 당시의 상태와 현재 상태를 별도로 반환한다. 일부 근거가 무효가 되면 남은 자료만으로 확인을 자동 승계하지 않는다. 확인했던 Revision은 불변으로 보존하며 허용된 범위에서 역사적으로 조회할 수 있다. [ADR-0011](adr/0011-evidence-current-validity.md)
