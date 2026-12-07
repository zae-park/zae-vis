# ADR-0015 영구 Concept Evolution 및 승인 계획 결합

상태 **Accepted for implementation** · P2-05

## 저장과 권한

v10 SQLite Ledger에 immutable Schema, Concept Revision, Registry Revision, 활성 포인터, Proposal, Decision 및 Migration Run 레코드를 추가한다. Schema 키는 workspace registry namespace·type ID·version, Concept 키는 workspace·stable ID·revision이다. 내장 Schema를 각 workspace의 기준선에 보존하고 이미 게시된 내장 이름 및 version은 변경할 수 없다. 사용자 Schema는 자기 workspace에 명시적으로 스테이징하며 기존 Registry의 스키마, facet과 lifecycle policy 검증을 사용한다. 기존 앱의 Registry와 Knowledge 역직렬화는 그 상태로 유지된다.

USER는 현재 workspace READ와 `approve_evolution` Grant로 내장 Registry 및 명시적인 기존 Concept 목록을 한 번 bootstrap할 수 있다. 명시한 활성 baseline에는 실제 존재하는 활성 정의만 올릴 수 있다. 후보 스테이징·제출에는 READ 및 PROPOSE를, 검토·Run 계획에는 READ 및 USER 전용 `approve_evolution`을 요구한다. 모든 쓰기는 CommandExecutor를 통해 Receipt·Audit·Outbox와 함께 커밋된다. 승인 및 Run 계획은 활성 포인터와 런타임 Registry를 수정할 수 없다. v10 SQL에도 포인터 변경·덮어쓰기를 차단하는 제약을 둔다.

## 계획 해시와 이력

v2 해시는 Proposal을 pending으로 정규화한 전체 내용, workspace, 변경 종류, 예상 Registry revision, 기준선, 전후 Concept ID/revision, 실제 Concept와 Schema의 정규화된 내용 digest, 관계 전이 스냅샷, plan, 예상 영향과 ambiguous target, typed SourceRef provenance를 묶는다. 저장소가 참조를 해석하여 생성하고, 검토는 제출자의 해시 주장이나 호출자의 revision 추정에 의존하지 않는다. 입력 provenance의 접근 권한과 효력을 검토 직전에 다시 확인한다. 기록된 과거 Proposal은 허가된 역사적 조회로 보존된다. 이전 `EvolutionProposal.plan_hash`는 호환성을 위해 순수 primitive에 남기고 영구 검토 API에서는 v2 해시만 승인한다.

Stale 또는 바뀐 해시 요청은 새 성공 Receipt나 Decision을 생성하지 않는다. 유효한 APPROVE·KEEP·DEFER는 terminal Decision을 한 번 추가한다. Migration Run은 Approved Decision과 동일 계획 hash, 기준 revision 및 기록 시각이 고정된 planned 레코드다. 적용, CAS, 재분류, 실행 SQL 및 계획 impact의 실측은 P2-06 이후에 별도로 설계한다. API는 내부 Python이며 HTTP·UI 경로는 제공하지 않는다.

## P2-04 후속 확인

관리 Semantic Fact의 수동 입력에서 묘사형 non-whole locator는 whole 원본 해시를 제공하는 경우에 허용한다. 범위 locator는 기존대로 수동 쓰기에 사용할 수 없다. 또한 명시 provenance가 수동 사실 배치를 가리키는 파생 Artifact가 원본의 일부만 가져와 배치 경계를 우회하지 못하도록 수동 제출과 Lifecycle 쓰기 양쪽에서 확인한다. 원본을 직접 검토하는 흐름을 지원한다.
