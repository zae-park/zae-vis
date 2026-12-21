# Phase 0 — ChatGPT 및 에이전트 연동 검증

2026-11-29. 공개 공식 문서 및 현재 ChatGPT 대화의 GitHub 연결 실측을 구분한다. 계정에서 실제 custom MCP 설치나 zae-vis endpoint 연결은 아직 실험하지 않았다.

## 검증 매트릭스

| 경로 | 조회/변경 | 자동 수집/호출 | 상태 |
|---|---|---|---|
| ChatGPT 앱 → GitHub plugin | 공개 프로젝트 설계 문서 조회, commit/branch 변경 실제 성공 | 자동 메모리 동기화 아님 | 명시적 read/write 실측; 개발 메타데이터에만 사용 |
| ChatGPT custom MCP | 공식 문서상 Business/Enterprise/Edu full, Pro read/fetch | 자동 조회 및 작업 종료 hook은 별도 검증 | 문서 확인; Plus의 직접 custom MCP 권한 미확인, 계정 실측 아님 |
| ChatGPT export → zae-vis | 기존 agents.ts가 conversations.json을 일자별로 요약 | export 공급은 수동; 내장 memory API 아님 | 소스 확인; branch/메시지 lineage 보존은 신규 importer 필요 |
| ChatGPT → 파일/텍스트 handoff | 사람이 export/import 및 인계 패키지 전달 가능 | 수동 fallback | 형식/왕복 테스트 필요 |
| OpenAI API → zae-vis | 자체 클라이언트에서 도구 호출 구현 가능 | 자체 orchestration 가능 | ChatGPT 앱과 별개; PoC 미실행 |
| Claude Code / Cursor / Codex / Open LLM | MCP 또는 CLI/REST adapter 후보 | 클라이언트별 hook/permission 검증 필요 | 미실측 |

공식 근거:
- https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt — 지원 플랜, 권한, secure tunnel.
- https://help.openai.com/en/articles/12584461-developer-mode-and-full-mcp-connectors-in-chatgpt-beta — 원격 MCP 및 localhost 직접 연결 제약.
- https://help.openai.com/en/articles/11487775-connectors-in-chatgpt — 앱별/플랜별 기능 차이.

## 설계 결정
1. 클라이언트 지원 기능을 read, propose/write, event ingestion, automatic context, checkpoint/handoff로 독립 표기한다.
2. 외부 제품 내부 메모리를 읽거나 지속적으로 동기화할 수 있다고 가정하지 않는다.
3. ChatGPT 앱의 GitHub plugin을 개발 진행 정보 접근/인계에 활용 가능하지만 공개 repo를 개인 지식 정본으로 사용하지 않는다.
4. custom MCP 연동이 미지원이어도 Phase 1~5를 진행한다. 구조화된 context/handoff JSON 및 Markdown의 수동 import/export가 최소 공통 경로다.
5. 직접 MCP 실험은 합성 데이터와 최소 권한으로 진행한다. 기존 shared remote token 또는 전체 worklog를 노출하지 않는다.

## PoC 통과 기준
합성 asset 생성 → 새 대화/다른 에이전트 조회 → 변경 제안 → task checkpoint → 인계 → 결과 조회. 읽기/쓰기 각 권한 거절 사례를 별도 시험하고 호출이 명시적인지 자동인지 기록한다. 공식 지원 여부와 실측 결과가 다르면 둘 다 기록한다. 현재는 GitHub의 명시적 경로만 검증되었으며 실제 zae-vis 연동과 두 에이전트 인계는 미완료.

## P1-09 로컬 REST

Python FastAPI `/v2`에서 로컬 Bearer Principal 기반 Scope 조회, Event/Proposal/Task/Checkpoint/Handoff 명령 및 Receipt 조회를 검증했다. Taxonomy는 여섯 View와 versioned Type/Schema를 제공한다. Event 및 Artifact Version의 관리 콘텐츠는 별도 로컬 Manual Package에서 명시적 선택으로 교환한다. 실제 ChatGPT 앱·Custom MCP, 자동 호출, LLM/RAG 및 외부 공개 연결은 이 검증에 포함하지 않는다. [인터페이스 명세](interface-contract.md).

## P1-10 Architecture Explorer

로컬 브라우저에서 합성 모드와 인증된 Registry/Inspector를 구현했다. Scope READ가 있는 Workspace 및 Project 탐색과 ID로 한정한 정본 조회를 제공한다. Browser 기반 UI를 검증했다. Flutter 앱의 v2 연동, 네이티브 플랫폼 렌더링, 외부 MCP·자동 Context·백그라운드 처리 기능은 이 MVP의 지원 범위 밖이다. [실행 및 Demo](frontend-spec.md#실행-및-합성-demo).

## P1-11 통합 실측

등록된 한 로컬 Runtime에서 관리 Event·Artifact, USER의 지식 검토, 두 합성 Actor의 Task 인계와 완료, Chromium Inspector의 완료 상태 조회, 백업과 격리 복구를 실측했다. 인증된 실제 외부 Agent 클라이언트와 MCP 호출은 예정 범위다. [Phase 1 종료 검증](phase1-exit.md)

## P3-08 · 로컬 지원 범위

get_capabilities는 READ가 있는 범위에서만 반환한다. server_operations는 구현된 v1 연산, transport는 서버 경로, adapters는 배포하는 클라이언트 진입점, verified_clients는 실제 실행 근거가 있는 제품·버전 목록이다. actions와 grant_eligible은 현재 요청 범위의 권한에 한정한다. 실제 대상의 계보·활성 상태·하위 Task 범위는 실행 시 별도 검사한다. 권한은 연결마다 다시 읽는다.

| 경로 | 근거 | 한계 |
|---|---|---|
| loopback HTTP | [P3-05](../handoff/reviews/P3-05-b19fd82.md) | 명시적으로 설정한 서버 |
| zaevis-agent | [P3-06](../handoff/reviews/P3-06-f40b81b.md) | 프로필 기반 단일 요청 |
| zaevis-mcp | [P3-07](../handoff/reviews/P3-07-682552a.md) | stdio 단일 도구 |

제품 설치, 계정 로그인, 구독 사용 가능 여부, 실제 상호운용 검증은 서로 별개다. P3-11 실측 전에는 제품 목록을 비워 둔다.

## P3-11 · 실제 제품 대조

Linux와 Node.js 24.22.3에서 서로 다른 두 MCP 클라이언트를 별도 프로필로 연결했다. 각 호출은 제품의 실제 실행 파일 → zaevis-mcp stdio → loopback HTTP → SQLite를 거친다.

| 클라이언트 | 설치 버전 | 진입점 | 검증 범위 |
|---|---|---|---|
| @modelcontextprotocol/inspector | 2.20.0 | mcp-inspector --cli --config … --server zaevis --method tools/call | 목록, 최신·과거 조회, 제안·영수증, 동일 재시도, 상충 및 금지 연산, READ 회수 후 거부 |
| mcporter | 0.18.0 | mcporter call --stdio … --tool zaevis_request | 동일 비교, 다른 프로필 회수 후 조회·제안 유지 |

두 프로필은 같은 합성 자료의 Revision 2와 Revision 1 및 Event 근거를 동일하게 읽었다. 같은 요청 키로 각자 제안해 서로 다른 영수증을 받았다. 동일 재전송·상충·승인 시도와 회수 후 거부는 정본·영수증·감사·outbox를 변경하지 않았다. 테스트 자료 생성에만 합성 USER를 사용한다.

재현하려면 별도 임시 디렉터리에 npm install --ignore-scripts --no-audit --no-fund @modelcontextprotocol/inspector@2.20.0 mcporter@0.18.0을 실행한다. backend에서 P3_CLIENT_BIN을 해당 node_modules/.bin의 절대 경로로 지정하고 uv run --locked pytest -q tests/test_agent_interop.py를 실행한다. 환경 변수가 없으면 이 검사는 건너뛰므로 일반 CI 성공만으로 결과를 대체하지 않는다.

제품 기록은 이 조합의 실행 근거다. 요청 중인 클라이언트 식별, 모델의 판단 품질, 특정 구독 플랜 또는 Codex·Claude Code의 실제 MCP 연결을 보증하지 않는다. 두 제품은 각각 새 프로세스로 시작한다. 열린 연결에서의 회수와 취소는 P3-05·07에서 별도로 확인했다.

## P3-11A · 계정 기반 도구 연결

- 앱에서 계정 사용은 [설정 안내](../../README.md)를 따른다. 서버가 실행되는 컴퓨터에 지원 CLI와 해당 계정 로그인이 필요하다. 질문·정리·리포트에 구독 계정 모드를 사용해도 검색 재정렬은 별도다.
- 반대 방향은 [연결 관리](adr/0020-agent-identity.md)에서 활성 프로필의 **앱 연결 안내**을 연다. 프로필마다 별도 파일을 쓴다. 로컬 클라이언트의 비밀 디렉터리와 프로필 파일 절대 경로를 입력하고 JSON을 비공개로 저장한다. 앱별 명령을 복사해 해당 컴퓨터의 터미널에서 실행한다. PATH에 zaevis-mcp가 필요하다. 명령은 해당 사용자의 전역 도구 설정을 변경한다. 기존 같은 이름의 설정은 먼저 확인한다.
- 등록 후 Codex는 codex mcp get zaevis, Claude Code는 claude mcp get zaevis로 상태를 확인한다. 권한은 서버에서 별도로 부여한다. 사용 중지 시 서버 연결을 폐기한 뒤 codex mcp remove zaevis 또는 claude mcp remove zaevis -s user로 등록을 제거한다.
- Linux 임시 설정에서 Codex CLI 0.172.0-alpha.2 등록과 설정 조회, Claude Code 2.1.353 등록과 stdio Connected를 확인했다. 모델 호출·실제 구독 결제·두 제품의 end-to-end 지식 조회는 미검증이므로 verified_clients 목록에는 추가하지 않는다. 로컬 stdio를 지원하지 않는 웹 앱에는 적용되지 않는다.

## Phase 4 로컬 맥락 조회

[종료 검수](phase4-exit.md)의 Linux 합성 데이터로 MCP Inspector와 MCPorter의 명시적 get_context 호출을 검증했다. Codex CLI와 Claude Code의 자동 시작·복원, ChatGPT 앱 연결, 기존 데스크톱 질문에 자동 삽입하는 동작은 검증 범위 밖이다.
