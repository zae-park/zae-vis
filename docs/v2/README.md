# zae-vis v2 — 설계 기준

[Phase 4 사용 예시와 검증 범위](phase4-exit.md) · [현재 진행 기록](progress.md)

상태: Phase 0 설계 종료 / Phase 1 준비 / 2026-11-29 / 기준 소스: 522c9305afd26e16b9fafe48eef1e5a8a9e125fa

## Vision
개인의 지식, 개념 체계와 작업 상태를 소유 가능한 자산으로 만들고, ChatGPT, Claude, Cursor, Codex, 오픈 LLM 등 서로 다른 에이전트가 동일한 정본을 참조하고 작업을 인계하도록 하는 개인용 Knowledge & Agent State Infrastructure.

기존 zae-vis는 개인 작업 기록의 수집·정리·검색 앱이다. v2는 이를 에이전트가 지식을 생산하고 소비하는 순환 시스템으로 발전시킨다. 기존 기능 호환은 필수 조건이 아니다. 사용자가 없고 재구축 비용이 낮다는 프로젝트 소유자의 판단에 따라, 신규 설계에 맞지 않는 기능은 제거하거나 재작성할 수 있다. 단, 실제 개인 기록은 코드와 별개이며 임의 삭제하지 않는다.

## 설계 원칙
- 정본은 zae-vis가 소유한다. 에이전트 내장 메모리는 외부 입력 또는 캐시일 뿐이다.
- 지식 및 상태의 데이터 모델, 생명주기, 권한, 작업 인계 계약은 자체 구축한다.
- zae-vis는 에이전트 실행 래퍼나 Computer Use 엔진이 아니다. 외부 실행 환경의 허용된 관찰/결과만 Event·Artifact로 받고 의미와 상태를 기존 정본 정책으로 관리한다. 수집 방식은 지식 유형 및 권한과 독립이다. [확장 경계](agent-observation-boundary.md).
- 검색, 임베딩, 그래프, LLM, Mem0 등은 교체 가능한 구현 기술이다. 정본을 소유하거나 직접 수정하지 않는다.
- 자동화는 검증과 추적 가능성을 전제로 한다. 추론과 사실, 지침과 자료, 현재 상태와 과거 사건을 구분한다.
- 중앙화는 논리적 단일 정본을 의미하며 클라우드 배치를 강제하지 않는다.
- 실제로 지원되는 클라이언트 기능만 약속한다. ChatGPT 웹/앱 연동을 조기에 검증하되 GPT에 종속되지 않는다.
- 기존 UI 및 스택 유지 자체를 목표로 삼지 않는다. 단순하고 검증 가능한 구조를 우선한다.

## 문서
- [지식 계층과 데이터 모델](knowledge.md)
- [목표 아키텍처와 프론트 설명 화면](architecture.md)
- [Phase 0 기존 구현 분석](audit.md)
- [단계별 로드맵 및 검증 기준](roadmap.md)
- [진행 상태, 의사결정, 다음 작업](progress.md)

이 문서 집합은 구현 목표의 정본이다. 기존 README와 CLAUDE.md는 현재 제품의 동작을 설명하는 문서이며 v2 목표와 구분한다. 공개 저장소이므로 개인 메모리, 실제 대화, 토큰을 문서에 넣지 않는다.

## 브랜치 운영
일상적인 작업은 dev에 직접 커밋/push한다. dev 테스트를 통과한 큰 업데이트만 main PR로 통합한다. 기존 dev의 변경을 보존하고, main만 릴리스한다. 관련 진행 기록은 progress.md에서 관리한다.

## Phase 0 실험 및 ADR
- [클라이언트 연동 검증 매트릭스](capabilities.md)
- [저장소/스택 비교 및 SQLite 실험](adr/0001-storage-stack.md)

## 상세 설계 v0.1
- [도메인 상세 명세 및 예시](domain-spec.md)
- [공통 인터페이스 계약](interface-contract.md)
- [프론트 화면 명세](frontend-spec.md)
- [데이터 보호 및 전환 계획](data-safety.md)

## 확장 및 구현 기준
- [ADR-0002 도메인/스키마 진화](adr/0002-schema-evolution.md)
- [ADR-0003 MVP 실행 스택](adr/0003-mvp-stack.md)
- [Phase 1 실행 백로그](phase1-backlog.md)
- [Phase 2 실행 백로그](phase2-backlog.md)

## 확정된 후속 설계
- [Concept Evolution Service 및 승인 계약](concept-evolution.md)
- [ADR-0004 Python 백엔드 확정](adr/0004-python-backend.md) (ADR-0003 백엔드 선택 대체)
- [Phase 0 종료 기록](phase0-exit.md)

- [Phase 3 로컬 접근과 종료 검증](phase3-exit.md)
- [Phase 4 작업 맥락 조립 설계](phase4-design.md)
- [Phase 4 작업 시작·갱신·압축 후 복원과 검수 사례](phase4-client.md)
- [Phase 5 작업 인계 설계 초안](phase5-design.md)
- [외부 에이전트 실행과 관찰 자산화의 확장 경계 (P5~P8)](agent-observation-boundary.md)
- [Phase 6 자동 자산화 / 수집과 Agent 지식 가져오기 설계](phase6-design.md)
