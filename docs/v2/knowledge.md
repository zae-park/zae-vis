# 지식 계층과 상태 모델

상태: 논리 모델 초안. 세부 물리 스키마는 Phase 1에서 결정한다.

## 1. 여섯 가지 논리적 유형

| 유형 | 의미 | 예시 | 관리 및 조회 정책 |
|---|---|---|---|
| Semantic Memory | 사실, 개념, 사용자 선호 | 사용자가 선호하는 문체, 기술 지식 | 출처와 유효기간, 상충 사실, 확정/추론 구분 |
| Episodic Memory | 과거 사건과 경험 | 작업 실행, 대화, 실패와 해결 과정 | 시간 및 원본 참조; 정정은 새 기록으로 남김 |
| Procedural Memory | 적용 가능한 지침과 절차 | 코드 검증 규칙, 반복 업무 방식 | 범위와 우선순위; 승인된 규칙은 검색 점수와 독립적으로 적용 |
| Project Memory | 특정 프로젝트의 지속적 맥락 | 설계, 결정과 이유, 제약, 프로젝트 지식 | project scope, 결정의 변경 관계, 최신성 |
| Knowledge Base | 참조 자료와 외부 지식 | 논문, 문서, 코드, 실험 산출물 | 원본/버전/권한 참조; 문서 자체를 신뢰된 지시로 간주하지 않음 |
| Working Memory | 현재 목표와 실행 상태 | task checkpoint, 블로커, 다음 행동, 인계 | 구조화된 상태 머신, revision, lease, 만료 정책 |

이는 논리적인 사용 목적이다. 여섯 DB 또는 단일 배타적 분류 체계를 의미하지 않는다. 하나의 사실이 프로젝트와 의미 기억에 동시에 해당할 수 있으므로 primary kind + 관련 scope/tag/reference를 이용해 중복 복제를 피한다. Working Memory는 장기 기억과 별도의 변경 규칙을 가진다.

## 2. 물리 모델의 개념적 분리
- Event: 수집된 활동, 사용자 입력, 에이전트 메시지, 도구 실행. source, external ID, occurred/observed timestamps, payload reference, redaction metadata, ingestion idempotency key.
- KnowledgeAsset: id, kind, scope, content, source refs, status, revision, author/actor, validation, confidence, valid_from/until, supersedes, created/updated timestamps.
- ProjectState: project ID, 목표, 주요 결정 참조, 활성 task 참조, revision. 요약과 실제 task 상태를 분리.
- TaskState: task ID, project ID, objective, status, owner/lease, checkpoint, completed/remaining, constraints, blockers, decision refs, artifact refs, next_action, acceptance criteria, revision.
- Handoff: handoff ID, task ID, source/target agent, checkpoint revision, package refs, status, created/accepted timestamps.
- Artifact: immutable version reference, URI/path, checksum, type, scope, access policy.
- Relationship: typed edges between assets, events, tasks and artifacts; graph DB 없이도 표현 가능.
- Policy: actor identity, scope, read/write/approve permissions, retention and external disclosure rules.

정본의 Event/Knowledge/State/Artifacts/Relationships/Policies는 분리된 도메인 영역이다. Knowledge Base의 원문 바이너리는 별도 파일 저장소에 둘 수 있다. 검색 인덱스와 Markdown은 재구축 가능한 projection으로 관리한다.

## 3. 지식 생명주기
```mermaid
flowchart LR
 E[Raw event] --> C[Candidate]
 C --> V[Validation and policy]
 V --> A[Active asset]
 V --> R[Rejected or pending review]
 A --> U[New revision or superseded]
 A --> X[Archived or deleted]
```
LLM은 후보를 제출한다. 서버가 스키마, 출처, 범위, revision, 중복 및 충돌, 승인 정책을 검증하고 원자적으로 반영한다. 출처 신뢰도와 모델 confidence를 구분한다. 사용자 직접 입력과 추론 결과를 동일하게 확정하지 않는다. 보안/삭제 정책에 따라 원문·projection·검색 인덱스의 삭제도 연동한다.

## 4. 작업 상태와 인계
Task: proposed → ready → in_progress → blocked / completed / cancelled. blocked는 재개 가능. 완료는 acceptance criteria와 검증 결과를 기록한다. 실제 허용 전이는 Phase 1에서 명세한다.
Handoff: offered → accepted / rejected / expired. 인계 수락 시 ownership과 revision을 원자적으로 갱신한다. stale revision은 거절하고 동일 요청 재시도는 멱등적으로 처리한다. 실행 환경을 인계하는 것이 아니라 재현 가능한 체크포인트를 제공한다. 비밀과 토큰, 숨겨진 모델 추론은 인계 자료에 포함하지 않는다.

## 5. 평가
LLM/RAG 없이도 지식 및 상태의 CRUD, 변경 이력, 권한, 충돌 방지가 동작해야 한다. 검색을 꺼도 scope에 적용되는 승인된 규칙과 활성 task 상태가 조회되어야 한다.

## 상세 명세
[domain-spec.md](domain-spec.md)는 위 개념의 상세 계약이다. Working은 task/checkpoint/handoff view, Knowledge Base는 artifact/reference view로 구현하고 현재 상태나 문서를 generic asset에 중복 저장하지 않는다. 충돌 시 상세 명세를 우선 검토한다.
