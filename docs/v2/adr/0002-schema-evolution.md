# ADR-0002 — 도메인 및 스키마 진화

상태: 채택할 설계 기준안. 기존 목표 아키텍처를 유지한다.

## 문제
Knowledge Lifecycle은 특정 지식의 생성·갱신·폐기를 관리하지만 지식 유형, 필드, 관계, 엔티티, 정책, API 자체의 변화는 관리하지 않는다. 이를 별도의 Schema & Domain Evolution 책임으로 둔다.

## 결정
1. 안정적인 core: identity, scope, provenance, revision, audit, authorization, transaction. Task/Handoff/Grant 등 강한 불변식은 명시적 엔티티와 관계형 제약으로 구현한다.
2. 확장 가능한 typed content: asset envelope와 payload를 분리한다. payload는 type_id와 schema_version을 갖는다. type registry는 ID, parent/facets, schema, validation, lifecycle policy reference, display metadata, compatibility를 정의한다. 자유 JSON은 검증 없이 저장하지 않는다.
3. 6가지 기존 분류는 초기 taxonomy/view이며 고정 enum이나 6개 테이블이 아니다. 신규 subtype이나 view는 registry/metadata를 확장한다. 기존 stable ID의 의미를 바꾸지 않는다.
4. 신규 독립 생명주기, 권한, 동시성, 참조 무결성이 필요한 개념은 명시적 엔티티로 승격한다. 모든 정보를 EAV/범용 노드/Graph에 넣지 않는다.
5. 도메인 모델, payload schema, taxonomy, API/package, DB migration, asset revision은 각각 독립 버전이다. 버전 번호를 하나로 합치지 않는다.
6. 기존 revision은 원본 schema와 함께 유지한다. read adapter는 지원하는 구버전을 현재 view로 변환한다. 의미 변경은 새로운 타입 또는 명시적 migration/revision 및 관계로 표현하고 불명확하면 review. 폐기된 ID를 재사용하지 않는다.
7. registry 변경은 사용자/관리 권한과 개발 검토를 거친다. 에이전트는 새 타입을 제안할 수 있지만 자동으로 스키마·권한·실행 코드를 변경할 수 없다.

## 변경 수준
| 변화 | 예 | 대응 |
|---|---|---|
| 데이터 값 | 선호 언어 변경 | asset revision, Knowledge Lifecycle |
| 선택 필드 | 실험의 환경 메타데이터 | compatible schema version + default/read adapter |
| 새로운 subtype | research.experiment | registry + validator + view, 필요시 index |
| 새로운 엔티티 | ExperimentRun with retries/ownership | domain service + repository + migration + API |
| 의미 재정의 | Project Memory에서 decision 분리 | 새 type ID, typed mapping, provenance, review |
| 상태 머신 변경 | task에 paused 추가 | 명시적 transition version, 기존 상태 매핑, 테스트 |

## 예시
asset A-01, type research.observation, schema 1, payload {metric:"accuracy",value:0.95}. schema 2에서 optional dataset_ref를 추가한다. 기존 A-01 rev1은 그대로 읽고 adapter가 dataset_ref:null을 반환한다(모름을 임의로 채우지 않음). 새로운 측정은 schema 2의 새 revision/별도 observation으로 기록한다. 나중에 반복 실행·취소·재시도가 필요한 ExperimentRun을 도입하면 별도 엔티티로 만들고 기존 observation에서 참조한다. 이전 사실과 근거를 잃지 않는다.

## 배포와 검증
Expand → backfill/dry-run → verify → switch readers/writers → contract. 신규 코드는 지원하지 않는 schema를 명시적으로 거절/격리하며 silent coercion 금지. DB migration은 ledger/checksum 및 backup, 트랜잭션 또는 재시도 가능한 단계, 실패 복구, 검증된 rollback/forward-fix 경로를 갖는다. 이전 reader 호환 기간 이후 deprecated 필드 제거. 원본/권한/출처 및 identity 보존 검증, projection/index 재생성. 신규 schema 테스트는 old fixture, new fixture, unknown version, malformed payload, migration replay, failure rollback 포함.

## 구현 경계
Phase 1에는 작은 코드 관리형 registry, JSON schema 검증, schema version, migration ledger, 구버전 fixture만 구축한다. 동적 사용자 스키마 편집기, 플러그인 런타임, 자동 ontology 생성, 범용 graph DB는 초기 범위 제외. 실제 사용 요구가 확인되면 별도 ADR로 확장한다.

## 사용자 정의 개념 및 승인 보완
[Concept Evolution 계약](../concept-evolution.md)에 따라 사용자 정의 선언형 registry와 AI proposal을 지원한다. 의미 변경/분리/통합은 사용자 승인 필요; Entity Promotion은 독립 실행/업무 동작 도입에만 적용하며 일반 개념 변경 수단이 아니다. Phase 1 registry 및 primitive, Phase 2 수동 승인, Phase 6 자동 탐지. 초기 registry는 코드 관리형이나 사용자 정의 UI/권한 모델과 호환되는 구조로 설계한다.
