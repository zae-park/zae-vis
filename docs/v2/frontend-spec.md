# Architecture 페이지 및 프론트 정보 구조

Phase 0 화면 명세 v0.1. 실제 UI 구현 전 설계. 기존 UI를 유지할 의무 없음.

## 정보 구조
1차 메뉴: Overview, Knowledge, Projects, Tasks, Agents, Review, Architecture, Settings.
Events/Artifacts는 Knowledge에서 원본으로 drill-down, Handoffs는 Tasks에서 탭/필터로 접근. 별도 메뉴 분리는 데이터 규모에 따라 결정. 초기 화면이 비어 있어도 사용자가 개념을 이해하고 예시를 볼 수 있어야 한다.

## Architecture 화면
```text
┌ Architecture ─────────────── Spec v0.1 / 구현 상태 ┐
│ 지식과 작업 상태를 소유하고, 에이전트를 교체해도 이어갑니다. │
│ [지식 계층] [아키텍처] [생명주기] [인계] [연동 상태]     │
│ Semantic     Episodic     Procedural                 │
│ Project      Knowledge    Working                    │
│    카드: 뜻 / 예시 / 변경 방식 / 실제 지식 보기        │
│                                                     │
│ Agent → Interface → Services → Domain → Canonical  │
│                     ↓ Processing (교체 가능)         │
│ Raw → Candidate → Review → Active → Context → Agent│
│                                                     │
│ Task A ─ checkpoint ─ offer ─ accept ─ Task B       │
│ 지원 범위 표: read/write/auto/ingest/handoff           │
└─────────────────────────────────────────────────────┘
```

- 카드 6개: 한국어 정의, 영문 명칭, 예시, source/수명/갱신/조회 방식. Working은 현재 task view로 연결하며 자산 개수로 오해하지 않게 한다.
- 레이어 그림: interface/application/domain/repository/infrastructure; 데이터 흐름과 코드 의존성 방향을 별도 표시. RAG/Graph는 선택적 processing port.
- 단계별 클릭: 원본 이벤트 → 후보 → 검증 → 정본 → context → 작업 인계. Phase 1 MVP에서는 예시 및 설명을 표시하고 실제 동작 미구현 시 명시.
- 정본/원본/파생 인덱스 차이 및 권한/삭제 설명.
- Agent capability matrix: planned / documented / verified / unavailable / unknown; read/write/auto context/ingest/handoff 별도. capability는 grant를 보장하지 않는다.
- 3열(넓은 창), 2열 또는 1열(좁은 창), 다이어그램은 모바일에서 세로 흐름/텍스트 대안, 키보드 탐색, 명확한 포커스, 상태 색상 외 텍스트.
- 데이터는 versioned taxonomy/architecture metadata를 단일 정본 정의에서 생성. 번역은 ID를 키로 관리. 문서와 실제 UI drift 검증은 Phase 1.

## Phase 1 수용 기준
6종 카드/관계/생명주기/인계 설명 및 모바일 가독성. 실데이터와 합성 예시 명확 구분. 미구현 기능을 동작하는 버튼처럼 제공하지 않음. 다른 view가 구현되면 실제 ID 기반 deep link 제공. 접근성 및 화면 테스트. 실제 UI 스택 선택은 ADR에 남긴다.
