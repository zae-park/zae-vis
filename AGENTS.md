# zae-vis — 공통 에이전트 작업 안내

현재 v2 전환의 설계 기준은 [docs/v2/README.md](docs/v2/README.md), [roadmap](docs/v2/roadmap.md), [progress](docs/v2/progress.md)이다. 작업 시작 전 확인한다. 기존 README 및 CLAUDE.md는 현행 제품 설명과 검증 방법으로 참고하되, v2의 목표 및 신규 설계는 docs/v2를 우선한다.

- 현재 Phase의 완료 기준에 맞춰 작업한다. 미확정 설계는 실험과 근거를 남긴다.
- 6가지 지식 유형과 정본 모델, 지식 생명주기 및 task/handoff 계약을 핵심으로 한다.
- 검색, Graph, LLM, Mem0 등에 정본을 종속시키지 않는다.
- 기존 기능의 호환성은 강제하지 않으나 실제 사용자 데이터는 삭제하지 않는다.
- 공개 저장소에 개인 기록, 실제 세션, 자격 증명을 추가하지 않는다. 테스트는 합성 데이터로 한다.
- 작업 완료 시 변경 내용, 테스트 실행 여부 및 결과, 블로커, 다음 작업을 progress에 기록한다. 미실행 테스트를 통과로 표시하지 않는다.
- 모든 단위 작업은 dev에 직접 커밋/push한다. 기존 dev 커밋을 보존하고 force-push하지 않는다. 작업별 PR을 만들지 않는다. 큰 업데이트의 dev 테스트가 완료된 뒤 main으로 통합하는 PR만 생성한다. Release는 main에 한정한다.

- v2 backend는 Python(ADR-0004), 기존 Node는 레거시. Concept Evolution의 의미 변경은 사용자 승인 및 plan/revision 검증 없이 활성화 금지. Phase 1은 phase1-backlog.md를 따른다.

- 컨텍스트 인계 및 개발 검수에는 [.agents/skills/context-handoff/SKILL.md](.agents/skills/context-handoff/SKILL.md)를 사용한다. [현재 작업](docs/handoff/CURRENT.md)과 [인계 규칙](docs/handoff/README.md)을 확인하고, 구현 완료 시 commit SHA·CI·제약을 별도 결과에 기록한다. 리뷰어의 PASS를 대신 기록하거나 다음 Phase를 자동 시작하지 않는다. 공개 레포에는 정제된 프로젝트 정보만 남긴다.
