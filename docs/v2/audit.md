# Phase 0 — 기존 구현 감사

기준: main commit 522c9305afd26e16b9fafe48eef1e5a8a9e125fa. GitHub에서 소스 정적 검토. 실행 검증 아님.

| ID | 소스 근거 | 차이 또는 위험 | 권장 조치 |
|---|---|---|---|
| A01 P0 | server/src/worklog.ts: parseLogLine, parseProject, Worklog; kit/templates/worklog/README.md | 파일/문자열 기반 정본, 고유 asset ID/revision 및 자산별 검증 모델 없음 | 정본 모델 신규 구축; Markdown은 import/export 또는 projection |
| A02 P0 | server/src/digest.ts: cliArgs, applyPlan, DigestRunner | CLI가 worklog를 직접 수정, OpenRouter는 JSON plan을 서버가 적용. 쓰기 경로 분리 불완전 | 후보 생성 계약으로 통합. 기존 writer 제거/격리 |
| A03 P0 | server/src/review.ts: takeSnapshot, restoreSnapshot, applyProposal(159~205) | 파일 비교·복원 및 전체 파일 overwrite, 예상 revision 검사 없음. 동시 변경 덮어쓰기 위험, 실제 사고 미확인 | 트랜잭션 및 optimistic concurrency 기반 review로 교체 |
| A04 P0 | server/src/config.ts, digest.ts, worklog.ts | state.json은 운영 상태; .state.md는 정리 날짜; 프로젝트 Markdown은 요약 | 업무 state 모델과 운영 상태 분리. task/handoff 신규 구현 |
| A05 P1 | server/src/sources/agents.ts: summarizeChatgpt(203), agentsSource(258~297) | ChatGPT export의 mapping을 시간순 처리; branch/메시지 ID 보존·실시간 연동 없음. Claude/Codex/Gemini 요약 수집, Cursor 수집 없음 | raw event IDs, lineage, branch, incremental cursor, adapters 설계 |
| A06 P1 | server/src/context.ts: HitContext, describeHit; ask.ts | 검색 결과 맥락은 관련 문단/출처 중심. 필수 규칙 및 현재 task 제공과 별개 | 검색 맥락 유지 가능, context assembler 신규 |
| A07 P1 | server/src/knowledge.ts: knowledgeStatus | 파일 및 처리 현황 집계. KnowledgeAsset 자체 관리 기능 아님 | 도메인과 모니터링 분리 |
| A08 P1 | server/src/main.ts:407; docs/customizing.md | localhost 바인딩 및 로컬 CORS. 외부 에이전트에 대한 인증된 인터페이스 미구축 | 별도 인증 경계; 원격 API는 명시적 설계 후 도입 |
| A09 P1 | server/package.json; autorag.ts | MCP SDK 의존성 존재가 zae-vis의 외부 MCP 서버 제공을 의미하지 않음 | tool contract와 client PoC 검증 |
| A10 P2 | app/lib/main.dart, screens/memory_screen.dart, widgets/knowledge_panel.dart (트리 및 문서 기반) | 현 UI는 검색/정리/리포트 위주 | taxonomy, 상태, 인계 중심 정보 구조로 재설계 |
| A11 P1 | .github/workflows/ci.yml | main push는 설치본 패키징 및 동일 버전 release 교체를 유발 | docs PR에서 CI 검증; 구현 전 release 전략 분리 검토 |

## 재사용 판단
- 재사용 후보: 수집 어댑터, 비밀 가림, AutoRAG 검색 어댑터, LLM 실행 및 fallback, Flutter의 공통 UI, ASR/전사, 플랫폼 배포 인프라.
- 교체 후보: Markdown 정본 writer, snapshot/restore 검토, 직접 파일을 수정하는 digest, 날짜 기반 진행 상태를 업무 상태로 사용하는 방식.
- 독립적으로 판단: 리포트, 녹음, 음성, 기존 외부 커넥터, 설치본 기능은 v2 핵심 경로 밖이다. 새 구조의 비용을 높이면 초기 범위에서 제외할 수 있다.
- 보존: 기존 개인 worklog 원본은 사용 여부와 관계없이 사용자 승인 없이 삭제하지 않는다. 선택적 read-only import 및 백업을 우선한다. 기존 애플리케이션 호환은 요구하지 않는다.

## 아직 검증하지 않은 사항
- 현재 기준 커밋의 서버·Flutter 테스트 실행 및 결과.
- 세션 원본/수집 결과의 실제 샘플 및 개인정보 처리 테스트.
- ChatGPT 앱의 실제 플랜별 외부 읽기/쓰기, 자동 호출/세션 수집 가능성.
- SQLite vs PostgreSQL 및 플랫폼 스택의 실제 비용/복잡성 비교.
- 전체 Flutter 화면 구현 및 서버 전체 모듈의 세부 감사. 위 A10은 정적 트리/문서 수준이다.

## dev 추가 감사 (2026-11-29)
실제 작업 브랜치는 dev이며 기존 dev 기준 048ee72f58f7aaab390c62787e345219a8c233c9는 main보다 8개 커밋 앞서 있었다. 이 기록은 main 기반 감사의 보완이다.
- A08 수정: dev에는 server/src/remote.ts와 docs/remote.md, app의 login gate 및 remote 테스트가 이미 있다. 기본 loopback, 선택적 LAN bind/HTTPS tunnel, host allowlist, shared bearer/cookie 인증을 제공한다. 다만 동일 토큰으로 전체 기록 접근이 가능하고 프록시/Host에 따른 로컬 우회 판별에 의존한다. 에이전트별 scope, 별도 MCP interface, OAuth 또는 actor identity는 추가 설계가 필요하다. 원격 기능 자체가 없다는 main 기반 판단을 dev에 적용하지 않는다.
- A11: dev push도 CI를 실행하도록 변경하되 main 외에는 release-needed를 건너뛰게 했다. 실행 결과는 별도로 확인한다.
- CI 기준선: main 522c9305의 run 46154987829와 dev 048ee72의 PR run 46157083894는 GitHub Actions에서 success 확인. 두 run 모두 Linux/macOS/Windows 서버, Flutter app, macOS/Windows desktop jobs 성공. 기존 dev의 PR run은 release 관련 job이 skipped였다. 새 dev 변경의 CI 결과와 로컬 전체 실행은 아직 미확인.
