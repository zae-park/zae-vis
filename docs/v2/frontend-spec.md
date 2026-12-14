# Architecture 페이지 및 프론트 정보 구조

Phase 0 화면 명세 v0.1. 실제 UI 구현 전 설계. 기존 UI를 유지할 의무 없음.

## 정보 구조
1차 메뉴: Overview, Knowledge, Projects, Tasks, Agents, Review, Evolution Center, Architecture, Settings.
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

## Semantic Zoom / View Modes (사용자 요청)
단순 확대·축소가 아니라 같은 모델을 상세 수준에 따라 펼친다.
| 단계 | 표시 범위 | 예 |
|---|---|---|
| L0 System | 전체 시스템과 외부 에이전트 | Agent → zae-vis → storage |
| L1 Layer | 계층별 책임 | Interface, Application, Domain, Repository, Infrastructure |
| L2 Component | 계층 내부 서비스/포트 | Knowledge Service, Context, Handoff |
| L3 Detail | entity/contract/상태 전이/예시 | KnowledgeAsset → Revision → SourceRef, 필드·제약·API |
모드: Structure(정적 계층/의존성), Knowledge Flow(수집/검증/반영), Data Model(entity 관계), Task Handoff(상태 전이), Capabilities(지원 여부). 같은 stable node ID와 versioned metadata를 공유하되 모드별 edge 의미와 legend를 분리한다. Graph 검색 엔진의 도입과 무관한 설명용 view다.
휠/pinch는 물리 zoom, 노드 더블클릭/탭 및 +/− detail 버튼은 semantic depth. breadcrumb, back, fit/reset, 선택 노드 inspector, 검색/강조, deep-link로 위치 복원. 화면 전체를 강제 가로 스크롤하지 않고 모바일에서 목록/세로 flow 및 텍스트 대안 제공. 키보드로 같은 동작 가능. 새 registry subtype/entity가 생기면 metadata와 관계만 갱신하여 해당 view에 노출하며 고정 카드 숫자를 실제 총 타입 수로 표시하지 않는다.
Phase 1 MVP 수용 기준: L0~L3 이동 및 breadcrumb, 모드 변경 시 선택 유지 가능한 경우 유지, 각 edge 의미 설명, 작은 화면/키보드 탐색, 예시와 실제 구현 상태 구분, unknown node 안전 처리. 초기에는 정적 versioned metadata로 구현하고 실제 telemetry는 이후 연결한다.

## Evolution Center (별도 페이지)
자연어 질문 중심의 개념 변경 검토. 이전 이해/최근 사용/제안/영향 및 선택지를 표시하고 근거/매핑/기술 변경은 펼침. 기존 유지, 분리, 의미 변경, 직접 설명, 보류를 제공한다. 승인과 적용 상태를 구분하며 stale plan은 재질문한다. [상세 UX 및 안전 정책](concept-evolution.md). Phase 2 수동 제안/검토 MVP, Phase 6 자동 탐지/질문. Architecture Data Model 및 Structure 모드에서 registry와 concept evolution을 표시한다.

## P1-10 실제 Explorer

동일 출처의 `/architecture/`에서 구현했다. Explorer는 L0–L3, Structure / Knowledge Flow / Data Model / Task Handoff / Capabilities의 다섯 모드와 모드별 범례를 제공한다. 노드의 **상세 보기**는 의미 수준을 전환한다. **＋ / 맞춤**은 그림 배율만 변경하고 **초기화**는 L0를 복원한다. Breadcrumb와 Back, 검색·강조, 키보드 Tab/Enter, 모드 전환 시 선택 유지 및 URL로 선택 복원을 지원한다. 모바일 흐름은 한 열에서 페이지와 함께 스크롤하며 Inspector는 아래 패널로 표시된다.

Taxonomy 연결 전에는 합성 Registry snapshot의 여섯 View를 표시한다. 실제 API가 연결되면 View별 Type·Schema 버전이 인증된 `/v2/taxonomy` 응답에 따라 갱신된다. Working은 Task 상태 View다. Inspector의 **정본 조회**는 Workspace, Project, Knowledge Asset/Revision, Task, Checkpoint, Event, Artifact Version을 조회한다. 값이 없는 경우와 연결 실패, 읽기 권한 부족을 구분한다. 관련 Endpoint와 규칙은 선택한 노드에서 확인할 수 있다. [ADR-0010](adr/0010-architecture-explorer.md).

### 실행 및 합성 Demo

`backend/`에서 등록된 v2 서버를 실행하고 브라우저에서 `http://127.0.0.1:8765/architecture/`를 연다. 서버 실행은 [HTTP 계약](interface-contract.md#p1-09-실제-http-계약)을 따른다. 자격을 입력하기 전에도 전체 도식과 합성 예시를 탐색할 수 있다.

```sh
uv sync --locked
demo_dir=$(mktemp -d)
demo_dir=$(cd "$demo_dir" && pwd -P)
uv run --locked python -m zaevis.interfaces.local architecture-demo --data-dir "$demo_dir" > "$demo_dir-ids.json"
uv run --locked python -m zaevis.interfaces.local serve --data-dir "$demo_dir" --identity-file "$demo_dir/demo-identities.json"
```

**API 연결** 대화 상자에 전용 디렉터리의 `demo-token` 값을 입력한다. 합성 Resource ID는 `"$demo_dir-ids.json"`에 기록된다. 초기 데이터 생성은 기존 Command Service로 한 번만 수행된다. 실제 자료 디렉터리를 지정하지 않는다.

브라우저 검증에는 `backend/tests/browser/architecture.cjs`를 사용한다. Playwright와 Chromium을 준비한 뒤 저장소 루트에서 `ARCH_URL`, `ARCH_DEMO`(위 ID JSON), `ARCH_SCREENSHOTS`와 필요 시 `CHROMIUM_PATH`를 지정해 Node로 실행한다. 기본 위치, Diagram detail, 다섯 모드, 응답 상태 및 세 가지 뷰포트를 검증한다.

### P1-11 브라우저 통합 검증

`backend/`에서 `npm ci --prefix tests/browser`로 고정된 Playwright를 설치하고 `bash tests/browser/check.sh` 뒤에 캡처 출력 디렉터리를 전달한다. 브라우저 설치 및 전체 실행 절차는 [Phase 1 종료 검증](phase1-exit.md)에 있다. 테스트는 같은 로컬 Runtime의 Task 완료 결과, 권한 부족, 연결 해제, 빈 Registry와 지연 응답 순서 역전을 검증한다. CI는 합성 화면만 PNG로 보관한다.

## P2-07 수동 검토 설계

[ADR-0017 설계안](adr/0017-manual-review-ui.md)에 지식 검토와 Evolution Center의 화면·상태·API·수용 기준을 정의했다. 초기 적용 대상은 기존 기록을 변환하지 않는 ADD로 한정한다. 상위 명세의 분리·의미 변경은 후속 범위다.

### P2-07 로컬 실행과 검증

인증 파일과 초기화된 데이터가 있는 환경에서 backend 디렉터리의 `uv run --locked python -m zaevis.interfaces.local serve --data-dir <데이터 디렉터리> --identity-file <인증 파일>`로 실행한다. 기본 포트 8765의 /review/ 또는 /evolution/을 열고 현재 사용자 토큰을 입력한다. 토큰은 메모리에만 유지하며 페이지를 새로 열면 재인증한다.

지식 검토의 원본 탭은 수동 사실 문법에 맞는 전체 관리 원본을 사용한다. 개념 변경의 새 제안 탭은 초기화된 Registry와 미리 준비한 정의가 필요하다. 원본 수집과 정의 편집은 이 화면의 기능이 아니다. 데이터 없이 검증하려면 합성 fixture를 사용하는 `bash tests/browser/check.sh <출력 디렉터리>`를 실행한다. Chromium이 시스템에 설치돼 있으면 CHROMIUM_PATH로 지정한다.
