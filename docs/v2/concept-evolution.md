# Concept Evolution Service 및 사용자 승인 계약

Phase 0 확정 설계. AI는 의미 변화를 발견하고 제안하며, 사용자 승인과 결정론적 실행기가 정본 변경을 통제한다. Knowledge Lifecycle(내용), Schema Evolution(형식), Ontology Evolution(의미/관계), Entity Promotion(독립 업무 동작)은 별개의 책임이다.

## Registry
논리적으로 Type(개념 ID/정의/facets), Schema(버전별 JSON Schema), Relationship(관계 의미 및 허용 대상), Lifecycle Policy(승인/만료 규칙 참조), View(표시 메타데이터)로 구분한다. 초기에는 하나의 모듈로 구현 가능하다. 사용자 정의 타입은 workspace scope의 선언적 데이터로 관리하고, AI는 정의/관계/재분류를 제안한다. Core 타입 및 실행 코드, 권한, 트랜잭션 불변식은 사용자 스키마 또는 LLM이 변경할 수 없다. 신규 독립 상태/업무 동작은 Entity Promotion과 개발자 Domain Extension을 거친다.

## 흐름
```mermaid
flowchart TD
 E[New events] --> D[Drift detection]
 D --> P[Concept proposal]
 P --> I[Impact analysis and dry run]
 I --> Q[Plain language clarification]
 Q --> A{Authorized user decision}
 A -->|Keep or defer| R[Record decision; no migration]
 A -->|Split or redefine| V[Validate approved plan]
 V --> M[Staged migration]
 M --> C[Atomic activation and audit]
 C --> X[Projection refresh]
 V -->|Stale or invalid| I
```
AI detector/planner/question generator는 교체 가능한 processing port. Application의 Concept Evolution Service가 proposal, impact, approval, migration orchestration을 소유한다. Domain은 불변식과 type/relationship 정의, infrastructure는 ledger/staging/backup을 담당한다.

## 데이터 계약
ConceptDefinition: stable concept ID, scope, definition revision, type/schema refs, aliases, status, relations.
EvolutionProposal: ID, scope, kind(add/redefine/split/merge/retire/relationship/schema), expected_registry_revision, old/new definition refs, evidence refs, confidence(optional), impact counts, ambiguous refs, plan_hash, status.
EvolutionDecision: proposal ID, exact plan hash, actor, selected option, optional explanation, timestamp. 승인자는 authenticated principal에서 확인한다.
MigrationRun: proposal/decision ref, plan hash, source snapshot/version, stage, checkpoint, counts, validation, error, audit. 독립적인 실행 상태를 갖는다.
기존 의미의 stable ID를 덮어쓰지 않는다. 비호환 의미 변경에는 새 concept/type ID와 supersedes/split_from/merged_from 관계를 사용하고 이전 revision과 provenance를 유지한다. 의미가 불확실한 자산은 pending review로 남긴다.

## 위험 및 승인
| 위험 | 예 | 정책 |
|---|---|---|
| L0 | 동일 event replay | deterministic 자동 |
| L1 | 동일 의미에 근거 추가 | 명시적으로 설정된 저위험 정책만 자동, 기본 검토 |
| L2 | 호환 가능한 선택 필드 | 허용 목록과 검증이 있는 경우만 자동, 없으면 검토 |
| L3 | 의미 재정의, 새 사용자 정의 개념 | 사용자 승인 |
| L4 | 분리/통합/대량 재분류 | 사용자 승인 + impact preview |
| L5 | core 상태/권한/실행 코드 변경 | 개발 검토 및 배포 절차; UI 승인만으로 실행 금지 |

질문을 만들기 전에 다수 근거/최근 변화/상충 사례를 비교한다. 횟수나 confidence만으로 진화를 확정하지 않는다. 제안은 묶어서 중복 질문을 줄이고 거절/보류 이유 및 재검토 조건을 기록한다.

## Evolution Center 질문 예시 (합성)
"이전에는 'Agent'를 ChatGPT나 Claude 같은 AI 서비스 자체로 이해했습니다. 최근 기록에서는 같은 서비스 안의 서로 다른 작업 수행 주체도 Agent라고 부르고 있습니다. 앞으로 AI 서비스와 작업 수행 주체를 별개 개념으로 관리할까요, 아니면 기존 의미를 유지할까요?"
선택: 두 개념으로 구분 / 기존 의미 유지 / 새로운 의미로 변경 / 직접 설명 / 나중에.
기본 화면에는 이전 이해, 최근 근거, 제안 의미, 영향 요약, 선택지. 상세 펼침에 근거와 영향 자산, 불확실한 매핑, 기술 계획, 복구 가능성. 선택지에 실제 효과를 표시하며 승인 전 변경 없음. 사용자 자유 서술은 새 제안으로 변환하고 다시 확인한다. 자연어 답을 실행 코드나 임의 SQL로 취급하지 않는다.

## 안전한 반영
Proposal draft→pending→approved/rejected/deferred/stale. 승인 후 MigrationRun planned→running→validated→applied 또는 failed. 승인과 적용 상태를 분리 표시. 승인 시점과 적용 시점에 registry revision, 대상 revision, plan hash, scope/grant를 재검증한다. 달라지면 stale 처리하고 다시 질문. staged 결과를 검증한 뒤 짧은 트랜잭션으로 활성 pointer를 전환; projection은 outbox 기반 갱신, 기존 index는 정책상 부적합하면 조회 차단. 실패 시 활성 정의 유지, 재시도 멱등성, backup 및 검증된 복구/forward fix. 승인/거절 및 결과를 감사에 기록; 승인된 개념 정의는 이후 Context에 사용하되 권한을 부여하지 않는다.

## 구현 순서
Phase 1: registry, schema version, migration ledger, proposal/decision primitive, 합성 fixture.
Phase 2: 공통 승인/검증 및 deterministic apply, Evolution Center 최소 수동 제안/검토 화면.
Phase 3: 제안/조회 interface; agent는 승인 권한 없음이 기본.
Phase 4: 승인된 concept refs를 context에 포함.
Phase 6: drift detector, 자연어 질문 자동 생성, impact 분석, 자동 수집과 연계.
Phase 8: 의미 변화 탐지/재분류 정확도 및 사용자 질문 부담 평가.

### 영구 저장 시 revision과 승인 대상의 결합

Concept revision은 `(workspace_id, concept_id, revision)`, Schema version은 `(registry namespace, type_id, schema_version)`으로 식별한다. 각 키는 정규화된 내용 하나만 가리킨다. 영구 저장소는 두 키에 각각 유일 제약을 두고 append-only로 구현한다. 동일 키·동일 내용의 retry는 기존 레코드를 반환할 수 있으며, 동일 키·다른 내용은 충돌로 거절한다. 새 revision을 만들 때도 개념의 workspace와 stable ID를 재할당하지 않는다.

현재 plan hash는 workspace와 개념 revision 참조를 묶는다. 참조가 실제 내용을 고정하려면 리뷰 전에 이전·후보 개념 revision 및 각 schema version을 신뢰 가능한 저장소에 불변 스냅샷으로 보관해야 한다. 승인 및 실행 서비스는 같은 workspace에서 그 스냅샷을 해석하고, 현재 활성 revision 및 승인 hash를 다시 확인한다. 구조적 scope 포함 관계와 DB의 부모 존재 검사는 별개다. Actor는 인증된 principal로부터, Grant는 DB에서 조회한다. 요청 payload로 권한이나 현재 revision을 정할 수 없다. 영구 저장은 아래 P2-05 계약에 따르며, 실행 경로는 후속 작업이다.

## P2-05 저장 계약

`EvolutionCommands`와 `EvolutionReader`가 immutable Concept/Schema snapshot, workspace Registry baseline과 포인터, 제안/검토 기록 및 planned Run을 제공한다. 기준선 설정만 활성 포인터를 최초 기록하며, 현재 앱의 Registry는 기존 코드로 계속 읽는다. 승인 대상은 스냅샷을 해석해 서버가 생성한 plan hash v2에서 확인한다. 이전 primitive hash는 순수 호출의 호환성을 위해 보존한다. Proof 및 impact validation, 활성화 CAS, 데이터 재분류는 P2-06 이후 범위다. [ADR-0015](adr/0015-durable-concept-evolution.md)

## P2-06 실행 계약

실행 정책 v1은 변환 대상이 없는 신규 사용자 정의 타입의 ADD를 지원한다. 계획의 실제 영향과 원본 무결성을 확인하고, 예전 v2 승인과 별개인 실행 승인을 기록한다. v11의 포인터 전환은 실행 이벤트, 새 Registry revision, Receipt·Audit·Outbox와 함께 원자적으로 반영한다. 기존 스냅샷과 Knowledge 해석을 보존한다. [ADR-0016](adr/0016-atomic-additive-concept-activation.md)
