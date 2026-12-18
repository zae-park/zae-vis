# Phase 1 통합 검증과 종료 기준

- P1-10 기준선 `3fae31664f09dec2e905632bfe5dc46f8ae5171e`. Python v2·레거시 CI 통과는 사용자 확인.
- 통합 실행 및 원격 검증 기준 코드 `6ea1c6044c8d05cf2e58d52eefff715522bb4b1d`. 최종 UI 안내문은 `07c8324f5dbf2ab94ee93bbf259d3fa7458ef701`에서 작은 화면의 세로 흐름에 맞추고 Chromium 통합 테스트를 재실행했다. SQLite Schema v7. v1–v7 SQL은 기준선과 동일하며 통합 테스트가 게시 체크섬 일곱 개를 별도로 고정해 검사한다.
- Exit Gate **PASS (로컬 Phase 1 범위)**. 통합 실행, 원격 Python/Architecture와 레거시 CI를 확인했다. Phase 2는 아래 안전성 선행 작업부터 진입할 수 있으며 구현 시작은 별도 검토와 지시에 따른다.

## 백로그 판정

PASS는 명시된 Phase 1 범위를 실행해 확인했다는 뜻이다. PARTIAL은 확인된 부분과 후속 범위가 함께 있는 경우다. PLANNED는 실행 구현이 없고, BLOCKED는 실행 시도를 했으나 검증을 완료하지 못한 경우다.

| 작업 | 상태 | 실행 근거 및 한계 |
|---|---|---|
| P1-01 Python 환경 | PASS | locked Python 3.12/3.13, Ruff, Pyright Strict, pytest, wheel |
| P1-02 Registry 및 승인 | PASS | Type·Schema version 거절 및 사용자/계획/Revision 검사. 개념 활성화 전용 서비스는 후속 |
| P1-03 SQLite | PASS | v1–v7 체크섬, 이전 DB 업그레이드, 롤백과 백업 |
| P1-04 Evidence | PASS | Event 중복과 충돌, 불변 ArtifactVersion, SourceRef 무결성. Task 전용 쓰기는 후속 |
| P1-05 Knowledge | PASS | 승인과 CAS, 근거·Revision, valid-time, 비검증 표시. 과거 transaction-time과 출처 금지 투영은 후속 |
| P1-06 Task / Handoff | PASS | 실제 HTTP의 Owner/Lease/Fence 인계와 두 SQLite 연결의 경쟁 테스트. 만료 후 회수는 후속 |
| P1-07 명령 이력 | PASS | Receipt/Audit/Outbox 원자성·멱등·롤백과 로컬 전달. 실패 Audit 정책은 후속 |
| P1-08 Backup / Legacy Import | PASS | 실제 합성 원본 승인, 동일 계획 재실행, v7 백업 및 격리 복구. 운영 전환은 후속 |
| P1-09 API / Package | PASS | 실제 loopback HTTP와 로컬 Principal, 제한된 Manual Package 검증. 인터넷 공개와 서명은 후속 |
| P1-10 Explorer | PASS | 고정 Playwright 의존성의 Chromium Desktop/Tablet/Mobile 렌더링. Flutter 통합·Safari/Firefox·네이티브는 미검증 |
| P1-11 Integration | PASS | 실제 loopback·Chromium 통합, 화면 9장, 원격 매트릭스 및 레거시 CI 통과 |

## 불변식 매트릭스

| ID · 요구사항 | 상태 및 실행 결과 | 구현 및 테스트 | 미검증 범위 / 의존성 |
|---|---|---|---|
| I01 Scope 밖 참조 거절 | PASS. Workspace/Project/Task 범위와 근거·Package 권한 위반 거절 | `domain/core.py`, `infrastructure/{evidence,knowledge,work,manual_package}.py`, `interfaces/http.py`. 신규 HTTP 통합과 기존 evidence, work, HTTP, manual-package 테스트 | 실제 외부 Agent와 권한 공급자 연동은 Phase 3 |
| I02 Event/Revision/Checkpoint/Artifact Version 불변 | PASS. SQL UPDATE/DELETE/REPLACE 거절, 전체 Revision과 복구 데이터 일치 | `infrastructure/{evidence_schema,knowledge_schema,work_schema}.py`. 기존 evidence/knowledge/work 테스트 및 신규 전체 이력 비교 | 운영상 개인정보 삭제는 별도의 승인·보존 정책 |
| I03 오래된 쓰기 무효 | PASS. stale Revision/Fence, 이전 Owner, 만료 Lease 차단과 경쟁 수락 | `domain/work.py`, `infrastructure/{work,knowledge}.py`. 신규 HTTP 통합과 기존 task/approval/두 연결 경쟁 테스트 | 만료 Lease 회수 및 Restore Epoch 후속 |
| I04 승인 및 변경 원자성 | PASS. 승인·인계 롤백 및 Receipt/Audit/Outbox 일치 | `infrastructure/{command,knowledge,work}.py`. 신규 실제 승인·인계와 기존 강제 실패 테스트 | Concept Evolution 적용 트랜잭션은 I11/I12 |
| I05 명령 멱등과 payload 충돌 | PASS. 같은 Receipt 복구, 변경된 Lease 인수 충돌, 동시 replay 및 롤백 복구 | `domain/command.py`, `infrastructure/command.py`. 신규 HTTP 재시도/Receipt, 기존 command와 legacy import 테스트 | 프로세스 강제 중단 후 네트워크 전송 경계는 § 통합 시나리오 참조 |
| I06 삭제/권한 회수 후 파생 조회 제한 | PARTIAL. 로컬 READ 회수 즉시 새 API 조회 차단 및 `no-store` 검증 | `interfaces/{http,local_auth}.py`, Inspector 응답 세대 검사. 신규 HTTP 통합, 기존 Scope 테스트 | Purge, 링크 철회 및 캐시/인덱스 무효화, 이미 전달된 자료의 삭제 증명은 후속. 실제 사용자·파생 처리 공개 전 우선 |
| I07 검색 없이 현재 Task 조회 | PASS. 인계 직후·완료·재기동 후 현재 Revision과 과거 Revision 직접 조회 | `infrastructure/work.py`, `interfaces/http.py`. 신규 HTTP 재기동 및 브라우저 Inspector | 실제 AI 실행 상태는 Phase 5 |
| I08 불명확·미검증 자료의 사실/완료 승격 방지 | PASS. 출처만 있는 승인에서 verified 미부여, 미충족·미검증 criterion으로 완료 차단 | `domain/{knowledge,work}.py`, `infrastructure/knowledge.py`. 신규 승인과 기존 review/work 전이 테스트 | 실제 LLM 추출 정확성·평가 기준은 Phase 2 이후 |
| I09 문서 지시에 의한 권한 상승 금지 | PASS. 명령 문장이 있는 원본을 바이트로 보존, AGENT의 사용자 승인과 필드 위조 거절 | `infrastructure/{legacy_import,manual_package}.py`, `interfaces/local_auth.py`. 신규 원본 명령 문장 + HTTP 위조 및 기존 Package 위조 테스트 | LLM 도구 호출·Prompt Injection 경계는 Phase 2/3에서 별도 검증 |
| I10 정본의 projection 재구성 | PARTIAL. 서버를 재기동하고 정본에서 Task/Inspector를 다시 읽음 | `infrastructure/{work,knowledge}.py`, `interfaces/architecture_ui/`. 신규 재기동 및 새 브라우저 세션 | 영속 검색/Graph/LLM projection이 구현되지 않아 삭제·재구성 계약 실증은 후속 |
| I11 사용자 승인/plan/revision 없는 의미 변경 금지 | PARTIAL. 승인 primitive의 사용자/plan hash/revision 거절, 활성화 서비스 미제공 | `domain/{concept,evolution,registry}.py`. 기존 `test_evolution_approval_and_stale_plan`, `test_evolution_draft_revision_and_decision` | durable immutable snapshot·실제 활성화 원자성은 Phase 2. 적용 실행 전에 별도 gate 필요 |
| I12 불확실한 재분류 및 미검증 migration의 정본 보호 | PARTIAL. 합성 원본은 Event/Artifact로만 보존, 변경 원본/충돌 거절, SQLite migration 실패 롤백 | `infrastructure/{legacy_import,sqlite,knowledge}.py`. 신규 import·복구 및 기존 migration/import/approval 테스트 | ontology dry-run·impact·staged migration과 불확실 대상 격리는 Phase 2 |

구현 경로는 `backend/src/zaevis/`, 테스트는 `backend/tests/` 기준이다. `PASS` 판정은 로컬 Phase 1 계약에 한정한다.

## 실제 통합 시나리오

[통합 테스트](../../backend/tests/test_phase1_integration.py)는 합성 USER와 AGENT 두 명으로 등록한 v7 데이터 디렉터리에 Uvicorn을 loopback으로 실행한다.

1. Command Service로 Workspace/Project를 만든다. Legacy Import의 Dry Run 및 명시적 Plan Hash 승인을 거친다. 같은 키로 재시도하고 원본·관리 바이트를 대조한다.
2. HTTP에서 원본 Event·Artifact·provenance를 읽고, AGENT가 제출한 Proposal을 USER가 승인한다. 출처가 있는 비검증 상태를 확인한다. Actor 위조와 다른 Workspace/Project 참조, READ Grant 제거 후 재조회가 거절된다.
3. AGENT A가 Task를 생성·시작하고 Checkpoint 및 Offer를 제출한다. AGENT B가 수락하고 Lease와 Revision을 이어받는다. 이전 Owner와 stale Revision/Fence가 차단되고, B가 Artifact를 완료 근거로 Task를 완료한다. 동일 키로 수락 요청을 다시 보내면 같은 Receipt를 반환하고 변경 요청은 충돌한다. 전송 응답을 버리고 다시 요청하는 방식으로 재시도를 재현했다. 실제 네트워크 단절을 유발하는 테스트는 후속이다.
4. 동일 서버의 Explorer에서 브라우저가 완성된 Task Revision 6을 읽는다. 브라우저 단계에서 캡처한 화면을 확인했다. 서버를 재기동해 정본을 다시 읽는다.
5. Outbox 하나를 ACK한 뒤 전체 Backup/Restore를 실행한다. 정본, Revision/Proposal/Checkpoint/Handoff, Receipt/Audit/Outbox/Delivery와 원본 digest가 일치한다. 복구본 Command 및 Outbox 실행은 차단된다.

기존 회귀 테스트는 두 스레드/SQLite 연결의 Handoff·Command 경합, 주입된 승인·인계 후 롤백, WAL 동시 백업, Lease 만료, 원본 및 manifest 손상·경로 탈출·symlink, 미완료 복구본, Manual Package의 타 Scope·Redaction·서명 없는 권한 주장 거절을 검증한다. 이번 통합은 외부 AI Agent 연결 없이 합성 Actor와 실제 HTTP의 저장·인계 계약을 실증한다.

## 실행 근거와 재현

| 검증 | 결과 |
|---|---|
| Linux CPython 3.12.14 및 3.13.5 | locked Ruff, Pyright Strict, pytest 각 **99 통과** |
| Linux Node 24 | 레거시 **199 통과** |
| Python wheel | 5개 웹 자산 포함 **PASS** |
| Linux Chromium 156 + Playwright 1.62.1 | API 연결·권한 제한·빈 데이터·비연결, Desktop/Tablet/Mobile, L3 Knowledge Revision, Task Handoff, 새 요청·Resource·자격 변경·해제의 지연 응답 **PASS**. 화면 9장에서 화살표·텍스트·Inspector 배치를 확인하고 모바일 세로 흐름 설명을 수정했다. |
| 로컬 Flutter / Native | **BLOCKED**. Flutter 3.47.9의 Dart SDK 다운로드에서 proxy 403. 워크플로 결과는 아래 참조 |
| Safari, Firefox 및 실제 네이티브 화면 | **미검증** |

검증 기준 코드에서 원격 Python 6개 환경 및 Architecture job과 레거시 Node·Flutter·Desktop CI가 모두 통과했다. 실행과 화면 산출물은 [Python/Architecture CI](https://github.com/zae-park/zae-vis/actions/runs/46375456542)와 [레거시 CI](https://github.com/zae-park/zae-vis/actions/runs/46375456550)에 연결한다. 독립 검토용으로 업로드한 `phase1-architecture-screenshots`에는 PNG만 포함한다. 테스트 자격 및 DB는 업로드 대상에서 제외한다.

저장소 루트에서 다음을 실행하면 검사와 캡처를 재현할 수 있다.

```sh
cd backend
uv sync --locked
npm ci --prefix tests/browser
(cd tests/browser && npx --no-install playwright install --with-deps chromium)
bash tests/browser/check.sh /absolute/path/to/screenshots
```

설치된 Chromium을 사용하려면 `CHROMIUM_PATH`에 실행 파일을 지정한다. Python 검사와 wheel 빌드는 `uv run --locked ruff check src tests`, `uv run --locked pyright`, `uv run --locked pytest`, `uv build --wheel`로 재현한다. Browser job은 정본 통합 시나리오 안에서 같은 Runtime을 사용한다.

## 미구현 항목과 선행 조건

| 분류 | 항목과 판단 |
|---|---|
| Phase 1 종료 차단 | 기존 계약의 회귀, 데이터 손실/권한 누출, 원격 CI 실패 또는 독립 검토에서 확인한 중요 화면 결함. 제품 코드에 남은 확정 차단 결함은 확인되지 않았다. |
| Phase 2 진입 전 우선 보완 | 철회된 출처의 현재 유효성 판정. 사용자가 승인하더라도 철회된 historical fallback이 신규 지식의 현재 근거로 재사용되지 않도록 테스트한다. Concept Evolution의 durable snapshot, revision/hash 재검증, atomic activation/rollback은 개념 적용 공개 전에 필요하다. |
| Phase 3 에이전트 연동 전 | 인증·Grant DB 관리와 권한 회수, Lease 만료 후 명시적 회수·재획득 및 이전 Offer 무효화. 실제 MCP/CLI Agent 연동과 capability·scope denial 검증. |
| 운영 배포 전 | Restore Epoch와 운영 복구 활성화 및 세션/Claim 무효화, 개인정보 Purge·파생 데이터 무효화, Failed Command Audit의 최소 기록과 접근/보관 정책, orphan cleanup과 동시성 정책, Package 서명 및 다단계 Redaction. |
| 향후 성능 및 사용성 | 과거 Transaction Time 조회, Task 전용 Evidence/Knowledge 쓰기, Knowledge/Task Manual Package 교환, Flutter 통합, Task/Checkpoint/Handoff/Proposal 관리 목록. |
| 후속 기능 | LLM 추출은 Phase 2 backlog의 후단, Context Assembly는 Phase 4, RAG는 교체 가능한 후속 검색 기능으로 다룬다. |

## Phase 2 의존성 초안

1. 출처 철회 및 현재 유효성 규칙을 정하고 실패 fixture를 만든다. 기본 권한과 직접 정본 쓰기 금지, 사용자 승인 및 Scope를 수용 기준으로 유지한다.
2. 결정론적 수동 추출 후보 → 검증 → conflict/review를 구성한다. 오래된 source·retry/replay·중복·검증 미완료·rollback을 시험한다.
3. Concept 후보 및 정의 snapshot, scope, plan hash, registry revision의 durable 계약을 만든다. 미확정 재분류는 보류하고 적용 실패 시 기존 활성 정의를 보존한다.
4. 수동 검토 및 감사 화면을 검증한다. 이후 LLM 추출 port를 별도 승인과 평가 아래 연결한다.
5. 실제 MCP/CLI 및 Context, RAG는 해당 후속 단계에서 통합한다.
