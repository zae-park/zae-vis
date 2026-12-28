# Phase 5 내부 Exit Gate 사전 검수 — 실제 제품 대기 중

2026-12-28 KST · 기준 구현 [bcce2c8858d46c26d95ad797a53b73ae05b6fe49](https://github.com/zae-park/zae-vis/commit/bcce2c8858d46c26d95ad797a53b73ae05b6fe49) · [P5-09 BLOCKED](P5-09-bcce2c8.md) · [H01–H12](../../v2/phase5-design.md#6-exit-gate-h01h12).

사용자 요청으로 실제 제품 실행 없이 가능한 내부 기준을 사전 점검했다. 공식 P5-10 착수 또는 Exit PASS가 아니다. 실제 제품 사용 승인·외부 전송·인증 없이 합성 로컬 작업만 수행했다.

## 기준별 사전 증거

| 기준 | 이번 독립 실행 및 기존 검수 증거 | 사전 판단 |
|---|---|---|
| H01 | 실제 1.0/1.1/1.2 capabilities, HTTP/CLI/MCP 공통 명령/현재 Context 및 권한 확인, [P5-06](P5-06-85e7820.md). 기존 read/propose 전체는 CI 대조. | 정상 관측 |
| H02 | 실제 profile별 READ, 사용자 아닌 Task UI 접근·외부 Origin·잘못된 cursor/권한 회수·scope 거절, 관리 권한 CAS, [P5-02](P5-02-70e4ae6.md), [P5-08](P5-08-04eb126.md). | 정상 관측 |
| H03 | 이번 실제 두 thread/SQLite claim 및 두 target accept 경쟁 각각 한 건 성공. renew/recovery 경계는 [P5-03](P5-03-b73f067.md)과 CI. | 정상 관측 |
| H04 | A 이전 owner 쓰기/lease 거절, expiry 29/30/31초, 역할별 18개 종료 조합, 철회된 peer 거절. | 정상 관측 |
| H05 | 실제 source/current checkpoint 및 successor revision/fence 연결, 동일 offer 수락 재시도/다른 key 차단, [P5-05](P5-05-94127ee.md). | 정상 관측 |
| H06 | 실제 수락 중 Outbox 이후 강제 SQL 실패, 전체 dump 동일 및 재시도 성공. claim process crash는 P5-03, checkpoint rollback은 [P5-04](P5-04-3d0e72d.md). | 정상 관측 |
| H07 | 실제 응답 유실 후 receipt-first 단일 효과, 전송 전 timeout 뒤 동일 bytes 명시 재시도, claim/checkpoint receipt 이후 재선택에서 경고 유지 및 정확 receipt lookup/ack. 키 충돌·재시작 기존 검수/CI. | 정상 관측 |
| H08 | 조기 완료, 존재하지 않는 evidence로 passed 요청을 독립 거절(정본 dump 불변), 관리 파일 손상 후 조회 차단, 합성 한글 자료 인계. [P5-00](P5-00-41e29bd.md), P5-04, P5-09 Git verifier 근거. 실제 모델 결과 검증은 미실측. | 내부 정상 관측 |
| H09 | 실제 인계 후 새 Context/lease, 299/300초 refresh, 선택 복구 최소 필드, 늦은 결과·잘못된 budget 차단, 실제 CLI/MCP 응답 위조 3건과 추가 pair 26건 검증. [P5-07](P5-07-d224bfa.md). | 정상 관측 |
| H10 | 정상 5종 projection, 기존 5개 및 추가 6개 malformed projection 거절, 관리 register/task grants 제거 응답 지연 경고 및 재실행 차단. UI DOM harness/CI 및 이전 검수; 직접 Chromium/restore 재실행은 미수행. | 내부 정상 관측, 일부 CI/기록 대조 |
| H11 | 두 실제 모델 기반 제품의 같은 Task 작업 및 인계 증거 없음. | BLOCKED |
| H12 | 실제 ChatGPT 직접 또는 manual bridge 응답 없음. | BLOCKED |

## 실행 경계

- 기존 독립 검수 소스 사본에서 실행했다. P5-08 최종 구현 이후 production 변경이 없음을 Git 비교로 확인. P5-07 보완된 task_client_v12.py의 정확 blob SHA를 대조하여 과거 파일 교체 후 claim/checkpoint 후속 응답 지연 반례를 재실행했다. 주요 adapter/result/client/identity/HTTP/manager/operations blob 대조(일부 이전 사본의 추가 EOF 개행 차이만 있음). 전체 checkout 및 모든 blob 검증은 아님.
- 실제 localhost/SQLite 및 HTTP/CLI/MCP subprocess, Node 최소 DOM harness에서 정상/부정/경합/실패 주입을 수행. 현재 사용자 데이터 및 실제 모델 호출 없음. UI 실제 Chromium 바이너리와 pytest 부재로 전체 locked suite, 직접 브라우저/복구본 시험, 모든 OS 재실행은 하지 않았다. 이전 검수 기록 및 정확 SHA의 [python-v2](https://github.com/zae-park/zae-vis/actions/runs/52203645339), [legacy CI](https://github.com/zae-park/zae-vis/actions/runs/52203645328) 성공을 따로 구분한다.
- 이번 내부 검수에서 신규 차단 결함을 확인하지 못했다. H01–H10의 최종 Exit 판정을 선행하지 않고, 실제 제품 실증 및 변경사항의 회귀를 P5-10에서 최종 대조한다.

## 재개 시

두 제품을 모두 설치·인증하고 사용할 수 있는 신뢰된 환경(동일 호스트 또는 USER가 명시 수동 중계하는 격리 경로)에 대해 기존 구독 사용량과 합성 자료 외부 전달 동의를 확인한다. Codex/Claude Code 후보를 실제 실행하고 별도 프로필, Git/test/Task evidence를 관측한다. ChatGPT 수동 경로도 별도 실측한다. [가이드](../../v2/phase5-product-proof.md) 사용. H11/H12가 충족되면 독립 재검수 및 공식 P5-10 Exit로 이어간다. CURRENT P5-09 BLOCKED 유지.
