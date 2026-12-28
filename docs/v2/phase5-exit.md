# Phase 5 종료 검증 — 로컬 Agent 작업 상태와 인계

2026-12-28 KST. **최종 독립 PASS (2026-12-29 KST, 로컬 Runtime 및 사용자 중계 실증 범위)**. [P5-10 지시](../handoff/tasks/P5-10.md), [H01–H12 설계](phase5-design.md#6-exit-gate-h01h12). 검증 시작 dev `5908fab5c9a8a32d363a0fb570a899063fe0ff1e`. Runtime 최종 구현 `04eb126f653a1d2831cd82a90df3d7d5a19b0450`, 검증 도구 `bcce2c8858d46c26d95ad797a53b73ae05b6fe49`, 실제 제품 관측 `72614025ad2b8958566c1895b54bf6b97ae2f698`. 이 문서는 검증 근거와 지원 범위를 통합하며 최종 검증 SHA `a9e341e4b142866570a5a084698272c40d863aad`의 두 CI 모두 성공(13 필수 job 성공, 3 release 관련 skip). [독립 종료 검수](../handoff/reviews/P5-10-a9e341e.md)에서 재실행 이력 및 한계를 확인한다.

## 목표와 구현 경계

zae-vis의 정본 Task와 근거를 다른 Agent가 이어받을 수 있도록 한다. 기존 지식 모델/권한/P4 Context에 정확 작업 권한, revision, lease, fencing, immutable checkpoint, handoff, 명령 receipt를 연결한다. 외부 모델의 작업 실행기는 아니다. USER는 권한과 결과를 명시 승인한다. Agent별 프로필의 읽기 및 쓰기 범위를 분리한다.

## 선행 최종 독립 판정

| 단계 | 정확 검수 구현(링크) | 해소/범위 |
|---|---|---|
| P5-00 | [41e29bd PASS](../handoff/reviews/P5-00-41e29bd.md) | 근거 순번/유효성 |
| P5-01 | [e271a42 PASS](../handoff/reviews/P5-01-e271a42.md) | 1.2 strict 계약, receipt revision/capability |
| P5-02 | [70e4ae6 PASS](../handoff/reviews/P5-02-70e4ae6.md) | 정확 task grant, 종료 역할/만료, receipt |
| P5-03 | [b73f067 PASS](../handoff/reviews/P5-03-b73f067.md) | lease, fence, recovery |
| P5-04 | [3d0e72d PASS](../handoff/reviews/P5-04-3d0e72d.md) | 진행/완료/체크포인트, 근거 |
| P5-05 | [94127ee PASS](../handoff/reviews/P5-05-94127ee.md) | 두 Agent 인계 |
| P5-06 | [85e7820 PASS](../handoff/reviews/P5-06-85e7820.md) | HTTP/CLI/MCP, 응답 budget/pair 검증 |
| P5-07 | [d224bfa PASS](../handoff/reviews/P5-07-d224bfa.md) | TaskClient 응답 유실·선택 변경 경고 |
| P5-08 | [04eb126 PASS](../handoff/reviews/P5-08-04eb126.md) | 운영 UI projection/권한 관리 경고 |
| P5-09 | [7261402 PASS](../handoff/reviews/P5-09-7261402.md) | 사용자 중계 실제 제품 범위 |

이전 FAIL/BLOCKED 문서는 그대로 보존한다. 위 정확 SHA의 두 CI 성공을 직접 다시 조회했다(P5-02만 workflow_dispatch, 나머지 push). P5-00 착수 기준 50c0b194d489bea63ca62635deb9851a8a2f369a→검증 시작 dev 비교 139개 경로 중 migration/SQL/lock 변경 없음. P5-08 최종 구현→검증 시작 dev 비교 18개 경로는 검증기 3개와 문서/합성 JSON뿐. Runtime 불변. 현재 P5-10 변경은 테스트와 문서뿐이다.

## 수용 기준 매트릭스

아래는 기존 독립 PASS 및 [사전 내부 검수](../handoff/reviews/P5-09-bcce2c8-internal-precheck.md), 이번 테스트 재실행의 합성 검증 범위를 연결한다. 이번 전체 suite의 실제 결과는 별도 결과 문서에 기록한다.

| H | 관측 및 재현 테스트 (backend/tests/) | 근거와 한계 |
|---|---|---|
| H01 | test_agent_http, test_agent_wire_v12 (all_transports/inherited_and_actions), test_phase4_exit, test_context_required | legacy read/propose, 기존 P4 권한/필수 맥락, 동일 Task의 1.0/1.1 읽기 재확인. 구버전 제품 바이너리 전체는 별도 미실증. |
| H02 | test_agent_access/identity, test_task_visibility, test_task_operations의 visibility/management_cas | actor/scope/조상/정확 task grant, USER 전용 UI, 숨은 결과·관리 CAS 거절. POSIX 저장 경계. |
| H03 | test_task_lease::test_compete, test_task_handoff::test_race/test_recovery_race, test_agent_wire_v12::test_claim_race_and_restart | 독립 연결/SQLite 경합과 유효 전이 한 건. |
| H04 | test_task_lease, test_task_handoff, test_p5_probe | 시간/fence/revision/회수 및 이전 owner 거절. 부정 요청 dump 불변, 명시 복구. |
| H05 | test_task_handoff, test_task_operations::test_operations_browser, test_p5_probe | 원 checkpoint와 offer/successor 연결, target/scope 및 stale/terminal 검증. |
| H06 | test_task_handoff::test_rollback/test_crash, test_task_lease::test_atomic, test_task_progress | 저장 중 실패 주입과 전체 rollback, process crash 회귀. |
| H07 | test_task_client_v12, test_task_handoff::test_restart_historical, test_agent_wire_v12 | 응답 유실 receipt-first 및 키 충돌/재시작/선택 변경 경고. |
| H08 | test_current_evidence, test_task_evidence/progress/handoff, test_p5_probe | 잘못된 근거/미완료 기준 차단. 합성 문서와 비코딩 관찰, 파일/provenance/철회 검사. 실제 모델 Git 결과는 아래 별도 재계산. |
| H09 | test_context_budget/required/client/recovery, test_response_pairs_v12, test_task_client_v12 | 최신 Context와 권한 재검증, 과거/악성 메모·예산·늦은 응답 차단. |
| H10 | test_task_operations, test_backup_restore, test_task_lease::test_restart_and_restore | UI projection/CAS/복구본 차단, v11 backup/manifest와 정본/이력/command/outbox 보존. 이번 로컬 Chromium 다운로드 403 및 설치 바이너리 부재; 최종 CI architecture 필수. |
| H11 | P5-09 제품 관측 JSON, p5_probe.py 독립 재계산 | 두 실제 제품의 합성 응답은 운영자 관측, Git/test oracle 재현 성공. 직접 제품 도구 실행/서명된 출처 미입증. |
| H12 | P5-09 사용자 ChatGPT 한 줄 응답 및 Manual Package 회귀 | 수동 bridge 양방향 hash 일치. 독립 화면/모델/호출 시간, 직접 MCP/동기화 미입증. |

## 동일 Task 통합 및 실제 제품 실증

기존 test_operations_browser를 강화했다. 한 실제 loopback/SQLite Task에서 USER와 두 프로필, TaskClient claim/progress/checkpoint/offer/accept/progress/finish, B의 별도 실행 CLI receipt 및 MCP Context/evidence·구버전 read, 만료 및 회수에 따른 availability, A의 권한 상실, USER 현재/과거 projection, 7개 Receipt/Audit/Outbox 조인을 확인한다. 기존 test_all_transports는 HTTP·MCP 변이 및 CLI replay도 수행한다. 별도 test_p5_probe는 최소 권한, Git oracle 및 현재/과거 근거 차이를 검증한다. 전체 suite의 rollback/restore/legacy propose 등 부정 시험은 별도 fixture이며 모두 같은 DB에서 시험했다고 주장하지 않는다.

[실제 제품 관측](phase5-product-proof-20261228.json), [실행 방법](phase5-product-proof.md), [독립 검수](../handoff/reviews/P5-09-7261402.md). 기록된 배열로 새로운 임시 Git 저장소에서 독립 재현했다.

- A Codex CLI 0.180.0-alpha.5.1 / ChatGPT, gpt-6.3-astra, 일반 입력 2건: b6dc64f5f0239be4ccf31f97ee54ac6976ef001d
- B Claude Code 2.1.358 / claude.ai Pro, claude-sonnet-5-6, 추가 경계 입력 3건/누적 5건: b6a7038cc8083f5dd0c0f455793c5400cf3058f8
- 양 commit/parent/blob/diff/stdout/report SHA-256, exit 0, 두 prompt(가이드의 suffix 포함) 및 bridge 입력/응답 SHA-256 모두 일치. 동일 Task에서 checkpoint r4/f1 → successor r5/f2 → completed r7. 2개 profile, 2개 근거 version, 7개 receipt 고유 ID 및 순서 기록 대조. 기존 실증 DB는 정리되어 새로 조회 불가; 실제 ledger 조인은 운영자 기록과 검증기/CI 근거. 이번 새 합성 통합 ledger 조인과 구분한다.
- 제품 실행·모델명·시각은 운영자 관측이며 독립 호출 또는 제품 서명 증명은 아니다. 사용자 승인 기존 구독 범위, 추가 API 키/과금/원격 공개 없음(청구내역 독립 미조회). 이번 P5-10 모델 재호출 0회.

## 운영 재현·보안·실패 복구

1. [등록과 서버](interface-contract.md), [TaskClient](phase5-client.md), [운영 UI](phase5-ui.md), [제품 실증](phase5-product-proof.md)을 따른다. POSIX의 사설 프로필/비밀 저장소, 등록된 운영 DB와 127.0.0.1 opt-in만 사용. 실제 업무 파일 대신 합성 자료로 예시 실행.
2. USER가 Task 정의/기준/최소 grant를 승인한다. 조상 READ 및 정확 Task scope. A: claim/update/checkpoint/offer, B: accept/update. 다른 대상이나 새 scope에 자동 확대 금지. 회전/restart/회수 시 다시 승인한다.
3. 현재 Context/판/fence/lease와 Intent 전체를 대조한 후 각각 승인한다. 근거는 관리 artifact의 version/digest/locator/출처 및 현재 가시성으로 판단한다. 해시는 의미나 사람의 승인 자체를 증명하지 않는다.
4. 불명확 응답은 동일 키 receipt-first 조회, 원문과 일치할 때만 명시 재시도. commit 후 refresh 실패는 별도 표시한다. 이전 소유자 쓰기 금지. 만료/손상은 기존 USER recovery/repair, 정확 판/fence/사유를 확인한다. 복구본 명령과 Outbox 발행 금지; Restore Epoch 및 활성화 미지원.
5. 사용자 승인 기존 구독 내 호출만. 제품/계정 인증, 모델과 비용을 확인하지 못하면 중단한다. 추가 API 키/과금/터널/원격 공개 금지. 비밀 및 실제 세션을 레포로 보내지 않는다.

## 블로그 인계용 정제 도식 (게시 아님)

```mermaid
flowchart LR
 A["제품 A 합성 응답"] --> U["USER 승인 / 검증기"]
 U --> C["r4 / fence 1<br/>Checkpoint + offer"]
 C --> B["제품 B 별도 세션<br/>r5 / fence 2"]
 B --> V["USER 근거 검증"]
 V --> F["r7 completed"]
 C -. "과거 기록" .-> R["ChatGPT 수동 조회"]
 F -. "현재 상태" .-> R
```

그림은 구현된 로컬 Task 상태와 **수동 중계**만 표현한다. 모델 직접 화살표를 자율 API 호출로 해석하지 않는다. 공개 설명 수치: 2개 제품, A 2건 + B 3건(누적 5), 2개 프로필/근거, 7개 Agent 영수증. 검증된 상태 변화와 제품 관측의 증거 수준을 분리한다.

| 지원 | 미입증/범위 밖 |
|---|---|
| 로컬 USER 및 분리 Agent 프로필; Agent 1.0/1.1/1.2 계약, loopback HTTP/CLI/MCP, TaskClient | 직접 ChatGPT MCP, 자동 모델 호출/동기화, 무인 인계, Windows native POSIX 저장 |
| 수동 제품 응답/근거 등록, 작업 인계/완료와 이력 운영 UI | 원격/인터넷 서버, 운영 복구본 활성화, Computer Use 실행 엔진 |
| 정본 관리 자료의 권한/해시/이력 및 실패 복구 | 외부 Git/파일/도구의 부수효과 자체를 차단·취소하는 보장 없음; 악성 외부 모델 행동 일반 보장 없음 |

[Phase 6 입력](agent-observation-boundary.md) 보존: 직접 녹음/STT·텍스트/파일·외부 앱/Agent 제출, Collector Port, 동의와 원본/전사 계보, 수집 권한과 승인 분리. 구현/상세 설계는 별도 승인 후. P7 원격 및 P8 고급 멀티모달 유지. main 배포, 실제 블로그 게시/이슈, 새 Phase 착수 없음.
