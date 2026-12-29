# 목표 기반 로드맵

일정은 설정하지 않는다. 각 단계는 산출물과 검증 기준을 충족하면 완료된다. Phase 0의 외부 서비스 제한은 우회 가능성 및 명시적 미지원 범위를 기록하면 나머지 개발을 막지 않는다.

| Phase | 목표 | 산출물 | 완료 기준 |
|---|---|---|---|
| 0 | 기존 구조와 목표의 차이 규명, 기술 선택 | audit, taxonomy, architecture, backlog, ADR, frontend 명세, baseline | 주요 위험/선택/미확정 사항에 처리 방안; 기준선 테스트 및 ChatGPT capability PoC 결과 기록 |
| 1 | 정본 지식·상태 모델 구축 | domain types, event/asset/task/project/artifact/policy repos, DB schema, import/backup, Architecture 페이지 MVP | LLM 없이 CRUD, revision, scope, 동시 수정 거절, 재시작 내구성, 복구; 6개 유형 설명 화면 |
| 2 | 지식 생명주기 | extraction port, proposal, validator, conflict/approval, audit, Evolution Center 수동 검토 | 에이전트 직접 정본 쓰기 금지; 실패·재시도·중복·출처·승인·정정 테스트 |
| 3 | 공통 에이전트 접근 | API/CLI/MCP 계약, 권한 및 client capability, import/export | 서로 다른 2개 이상 클라이언트가 동일 ID 조회/제안; 미허용 요청 거절; 실제 지원 범위 기록 |
| 4 | [Context Assembly](phase4-design.md) | scope resolution, mandatory context, optional retrieval, budget, provenance | 검색 없이 필수 규칙과 작업 상태 보장, [시작·갱신·복원](phase4-client.md) 및 범위 누출 검증 |
| 5 | [작업 인계](phase5-design.md) | [P5-00 근거 무결성 선행 보강](phase5-00-design.md) 및 독립 PASS 후 checkpoint, offer/accept, lease/revision, 입력 경로와 작업 유형에 독립적인 artifact links, UI | 두 실제 에이전트가 동일 task 이어받아 결과 검증; 비코딩 합성 근거로 동일 인계 계약 검증; ChatGPT는 지원되는 경로로 시험하고 제한 표기; 중복/실패/경합 테스트 |
| 6 | [자동 자산화 / 직접 수집 및 Agent 지식 가져오기](phase6-design.md) | 공통 Collector Port, 명시 제출 및 incremental collectors (Computer Use 등 지원되는 관찰 결과), event queue, 선택 보존/민감정보 필터, extraction/consolidation, checkpoints, retry/monitoring, concept drift/자연어 질문 | 중단 후 재개, 재처리 멱등성, 사용자 승인 정책, 원본/파생 출처 유지, 수집 전 권한·민감정보 검증; 부분 성공과 실행 누락 표시 |
| 7 | 원격 접근·동기화 | authenticated endpoint, transport, scope, sync, backup/restore, 기기·실행 환경 간 허가된 artifact 접근 | 여러 기기에서 일관된 정본 접근, 인증/충돌/오프라인/복구 테스트; 인터넷 노출 안전성 검증 |
| 8 | 품질 고도화 | retrieval, graph, multimodal extraction/locator, OCR, context optimization, eval datasets | 교체 가능한 처리 엔진; 텍스트·이미지 근거 연결, 추출 정확성, 근거 충실성, 검색/인계 품질 비교 실험 |

## 에이전트 실행과 수집의 확장 경계

[확장 경계 설계](agent-observation-boundary.md): zae-vis는 에이전트 실행/Computer Use 래퍼가 아니라 지식·상태 정본 인프라다. Computer Use는 수집 경로이며 신규 지식 유형이 아니다. P5는 기존 Event/Artifact의 명시적 참조와 작업 유형 독립성을 검증하고, P6는 공통 수집/검증 및 가능한 외부 관찰 어댑터를, P7은 인증된 원격 접근을, P8은 멀티모달 지식 처리 품질을 다룬다. 외부 제품의 자동화 지원 여부는 실측하며 미지원은 수동 제출로 대체한다.

## 의존성 및 MVP
Phase 1→2→3→4→5가 핵심 가치 경로. Phase 0에서 capability와 인터페이스 위험을 먼저 작은 실험으로 확인한다. Phase 6~8은 기본 인계 이후 고도화이며 원격 ChatGPT 검증에 필요한 경우 제한된 보안 연결 실험을 앞당긴다. 기존 UI/기능을 재현하는 작업은 핵심 경로에 강제하지 않는다.

## Phase 0 실행 백로그
| ID | 작업 | 상태/출력 |
|---|---|---|
| P0-01 | Vision 및 불변 원칙 | 문서화 초안 완료 |
| P0-02 | 소스 분석 및 충돌 위험 | 정적 1차 분석 완료; audit |
| P0-03 | 논리 지식 모델 및 목표 구조 | 문서화 초안 완료 |
| P0-04 | 현재 테스트 기준선 | 기존 main/dev CI 성공 확인; 신규 dev CI 및 로컬 전체 실행 미확인 |
| P0-05 | ChatGPT capability PoC | 부분 완료; capabilities.md: GitHub 명시적 read/write 및 공식 문서 확인; 직접 MCP/자동 호출/수집 미실측 |
| P0-06 | 기술 스택 및 저장소 선택 | 부분 완료; ADR-0001, SQLite 기초 테스트 3/3, Node 24 CI 및 최종 UI/서버 선택 미확정 |
| P0-07 | 전환 및 데이터 안전 계획 | 초안: 원본 보존, 선택적 import, 신규 모델 기준; fixtures와 백업 복구 시험 필요 |
| P0-08 | Architecture 화면 정보 구조 | 초안 완료; layout 및 공통 taxonomy 스펙 확정 필요 |
| P0-09 | ADR 및 구현 경계 확정 | 미완료; 위 결과 반영, Phase 1 작업 분해 |

## Phase 1 예정 백로그
P1-01 taxonomy/schema → P1-02 event/source refs → P1-03 knowledge/revision → P1-04 task/project/handoff primitives → P1-05 transactional repositories → P1-06 backup/import → P1-07 domain tests → P1-08 Architecture UI. 구현 스택과 순서는 Phase 0 결과로 확정한다.

## 실증 시나리오
zae-vis 자신의 개발을 테스트 사례로 사용한다. 설계 결정과 작업 상태를 정본에 저장하고 두 에이전트가 작업을 인계받는다. Git commit/PR/test 결과를 artifact로 연결한다. 개인 대화 원문은 공개 저장소에 넣지 않는다.

## 상세 설계 및 검증 업데이트
P0-03 상세 계약 초안 완료: domain-spec.md 및 interface-contract.md. P0-04 dev 6721ac64 CI success 확인. P0-06 Node 24 CI success 확인, 스택 ADR은 미확정. P0-07 data-safety.md, P0-08 frontend-spec.md 명세 초안 완료, 실제 fixture/UI 검증 미완료. Phase 1의 테스트는 domain-spec의 I01~I10을 기준으로 분해한다. Phase 0 종료 전 최종 ADR 및 검증 범위/제약 기록 필요.

## 확장성 및 구현 백로그
Phase 1에 최소 type registry/schema version/migration ledger와 Architecture semantic zoom/modes를 추가한다. [ADR-0002](adr/0002-schema-evolution.md), [ADR-0003](adr/0003-mvp-stack.md), [Phase 1 실행 백로그](phase1-backlog.md) 참조. 외부 연동 및 migration fixture 실증은 아직 미완료.

## Phase 0 종료 결정 (최신 상태)
설계 종료, Phase 1 진입. 이전 표의 미확정/미완료 항목은 역사적 상태이며 [종료 기록](phase0-exit.md)을 현재 기준으로 사용한다. Python 백엔드 확정(ADR-0004), Concept Evolution 계약 추가. 실제 직접 MCP/전환/UI 검증은 Phase 1~3 작업에 이관. 구현 순서는 [Phase 1 백로그](phase1-backlog.md)를 따른다.

## Phase 1 검증 및 Phase 2 진입

[Phase 1 종료 검증](phase1-exit.md)에 판정, 불변식 매트릭스 및 Phase 2 의존성 순서를 기록한다. 출처 철회 가시성과 현재 근거 판정을 먼저 다루고 승인 경계를 확정한 뒤 추출 기능을 연결한다. Phase 2는 P2-01부터 시작했으며 단계별 진행 결과는 progress.md에 기록한다.

Phase 2 착수 순서와 수용 기준은 [Phase 2 실행 백로그](phase2-backlog.md)에 기록한다.

## Phase 3 공통 에이전트 접근

[확정 기획서와 12개 작업 단위](phase3-design.md) 및 [공통 요청 계약](adr/0019-agent-contract.md)을 따른다. 실제 클라이언트 지원 여부는 버전별 실행 근거로 판단한다.

## Phase 6 수집과 자동 자산화

[Phase 5 최종 Exit PASS](phase5-exit.md) 후 [Phase 6 상세 설계와 P6-01~10](phase6-design.md)를 확정한다. 앱 직접 녹음/오디오 전사, 텍스트·파일, 이전 Agent 사용자 제공 export/portable knowledge import, 외부 Agent 관찰 제출, 승인된 incremental 수집을 Collector Port로 연결한다. 정본 Event/Artifact와 P2 후보·검토 및 P4/P5 접근/인계 계약 유지. 실제 adapter별 능력 검증과 비용·동의 요구 유지. P7/P8 범위 변경 없음.
