# 목표 아키텍처

상태: 논리 설계 초안. Python backend 확정, Flutter 초기 후보. ADR-0004 참조.

```mermaid
flowchart TD
 U[User / Frontend] --> I[Agent and application interfaces]
 A[ChatGPT / Claude / Cursor / Codex / Open LLM] <--> I
 I[REST / MCP / CLI / Hooks / Import Export] <--> S[Application services]
 S[Event / Knowledge / Review / Context / Task / Handoff / Concept Evolution] <--> D[Stable core / Extensible domain / Registries / Policies]
 D --> R[Repository contracts]
 R --> T[(Canonical store)]
 T --> P[Read projections: Markdown / Index / UI]
 S --> X[Processing ports]
 X --> L[LLM / Extraction / RAG / Graph / Embedding / Concept analysis]
 P --> S
```

## 책임 경계
| 계층 | 책임 |
|---|---|
| Presentation | 지식, 원본, 상태, 인계, 검토, Evolution Center, 설정, 아키텍처 설명 화면 |
| Agent Interface | 인증된 공통 계약, 입력 검증, client capability, REST/MCP/CLI와 수집 어댑터 |
| Application | 유스케이스, 트랜잭션 경계, 정책 적용, context 조립, 인계 |
| Domain | 지식 유형, 이벤트, 자산, 상태 전이, revision 및 검증 규칙 |
| Repository | 저장소 독립적인 조회/변경 계약, transaction 및 멱등성 |
| Infrastructure | DB, 파일, 검색 엔진, 모델 제공자, 배치 및 동기화 |

외부 에이전트가 실행/추론/Computer Use를 직접 수행하며 zae-vis는 실행 래퍼가 아니다. Agent Interface의 수집 어댑터는 허용된 관찰 결과만 정규화하여 정본 명령 경계로 연결한다. 채널별 수집은 P6, 인증된 원격 접근은 P7, 멀티모달 추출/검색 확장은 P8이며 P5는 기존 참조를 재사용한 작업 유형 독립 인계를 검증한다. [관찰 자산화 확장 경계](agent-observation-boundary.md).

의존성은 외부 계층에서 내부 계약 방향으로 흐른다. LLM과 검색 엔진은 application의 포트를 통해 사용하고 정본 저장소 직접 쓰기를 금지한다. 읽기 projection은 파생 데이터이며 정본과 불일치할 경우 재생성한다.

## 실행 흐름
1. 수집 어댑터가 이벤트를 정규화하고 중복을 방지한다.
2. 추출기가 원본을 근거로 후보 지식을 제안한다.
3. 서버가 검증/승인/충돌 해결 후 정본에 기록하고 인덱스를 갱신한다.
4. 에이전트가 task 또는 query를 제출한다. 서버는 scope 및 권한을 해석하고 필수 규칙/현재 상태를 먼저 제공한다.
5. 선택적으로 검색·재정렬로 관련 근거를 추가하고 토큰 예산 안에 Context Package를 조립한다.
6. 에이전트가 결과와 체크포인트를 제출하고 작업을 인계한다.

## 공통 API 초안
list/get/search knowledge, propose/review knowledge, get_context, list/get/create task, update_task(expected_revision), checkpoint_task, offer_handoff, accept_handoff, record_event.
실제 이름과 schema는 Phase 3에서 결정. 서버 측 권한 및 감사가 모든 경로에 동일하게 적용되어야 한다. 문서 및 도구 출력은 신뢰되지 않은 자료로 처리하고 외부 prompt injection이 권한 또는 정책을 바꾸지 못하게 한다.

## 저장 및 배치
초기 후보는 단일 writer 기반 로컬 SQLite(트랜잭션/revision) + 파일 원본 저장소. PostgreSQL은 중앙 서버 및 동시 접근 요구에 따라 비교한다. DB 선택은 Phase 0 스파이크 후 확정하며 RAG/Graph는 의존하지 않는다. Local-first와 원격 접근은 양립 가능하나 동일 데이터를 여러 기기에서 수정하는 경우 authoritative writer, 충돌 정책, 백업/복구를 정의한다. 현 localhost API를 그대로 인터넷에 노출하지 않는다.

## 프론트엔드의 Architecture / How it works 페이지
사용자 요청에 따라 제품 자체에서 지식 계층과 구조를 설명하는 독립 화면을 제품 요구사항으로 둔다. 단순 README 링크가 아니라 사용자와 에이전트에게 동일한 개념을 보여주는 화면이다.
- 6가지 지식 유형 카드: 정의, 사례, 수명, 실제 조회/관리 화면 링크.
- 전체 계층 및 데이터 흐름: 수집 → 이벤트 → 후보 → 검증 → 정본 → context → 에이전트 → 결과/인계.
- 지식 생명주기와 Task/Handoff 상태 전이 다이어그램.
- 정본과 원본·Markdown·검색 인덱스의 차이, 자동 갱신/권한 설명.
- 클라이언트별 지원 범위: 읽기, 쓰기, 자동 수집, 자동 조회/인계의 실제 검증 상태. 계획과 구현 완료를 혼동하지 않는다.
- 모바일/웹/데스크톱의 가독성과 접근성, 한국어 우선, 버전 표시.
Phase 0에서 정보 구조와 화면 명세 확정, Phase 1에서 읽기 전용 MVP 구현, 후속 단계에 기능/상태 연결. 문서와 UI의 설명이 어긋나지 않도록 공통 구조화된 taxonomy 정의/테스트를 Phase 1에서 도입한다.

## Phase 0 보완
실제 dev에는 remote.ts 기반 브라우저 원격 접속 기능이 존재한다. 재사용 후보이나, 기존의 공유 토큰은 에이전트별 권한 모델이 아니므로 새 인터페이스에 그대로 적용하지 않는다. [클라이언트 지원 검증](capabilities.md), [저장소 실험](adr/0001-storage-stack.md)을 참조한다.

## 상세 계약
[Domain specification](domain-spec.md), [interface contract](interface-contract.md), [frontend specification](frontend-spec.md), [data safety](data-safety.md)를 구현 기준 초안으로 사용한다. 모든 입력 경로는 동일 application command 및 policy를 거친다.

## 스키마 진화의 위치
기존 계층을 유지한다. Domain은 type registry와 불변식, Application은 schema validation 및 migration orchestration, Repository/Infrastructure는 versioned storage migration 및 projection rebuild를 담당한다. Presentation은 registry와 architecture metadata로 변경된 타입/관계를 표현한다. 별도 전역 범용 entity 엔진은 도입하지 않는다. [ADR-0002](adr/0002-schema-evolution.md). Architecture 페이지는 semantic zoom 및 view mode를 제공한다([화면 명세](frontend-spec.md)).

## Concept Evolution
[Concept Evolution Service](concept-evolution.md)는 Application의 별도 서비스로, AI 분석은 processing port, 사용자 승인 및 결정론적 migration은 service/registry/ledger를 통해 실행한다. UI는 Evolution Center로 개념 변경을 자연어 검토하며 Architecture Explorer에서 개념/registry 관계를 탐색한다. Python 실행 스택은 [ADR-0004](adr/0004-python-backend.md).
