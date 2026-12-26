# P5-03 — Task 소유권, Lease/Fence 및 USER 실패 복구

상태: ACTIVE / 구현 대기. 기준 구현 `70e4ae641160bc33bd2c22ed3ca26f63eae30022` · 인계 기준 dev `0ae5cec40e42232ba186759ddc30bece142d97c5` · [P5-02 최종 독립 PASS](reviews/P5-02-70e4ae6.md) · [개발 결과](results/P5-02-70e4ae6.md) · [이전 지시](tasks/P5-02-F02a.md).
[Phase 5 목표 및 H01–H12](../v2/phase5-design.md) · [P5-01 확정 설계 §1–6](../v2/phase5-01-design.md) · [ADR-0024](../v2/adr/0024-agent-task-contract.md) · [ADR-0025](../v2/adr/0025-task-permissions.md) · ADR-0006/0007. 기존 목표·계약·v1–11/lock 유지. 신규 Agent 1.2의 공개 transport는 P5-06만.

## 구현 범위 및 정책

1. 내부 Application adapter의 allowlist에 claim_task/renew_task/reacquire_task와 읽기 전용 get_own_lease만 실제 연결. `TaskAdapter`의 pinned domain writer→registry 단일 잠금, 서버 UTC, 인증·현재 generation·정확 actor/scope/lineage, 조상·Task READ, exact task_claim을 매번 확인한다. get_own_lease는 여섯 TaskAction 중 하나의 현재 유효 권한과 READ, 정확 Task의 현재 in_progress owner만; 만료 owner 조회도 가능, 현재 UTC 기준 lease_active 계산, 조회는 상태 변경/쓰기 승인 아님. 다른 사람의 owner/lease/grant 및 fence를 노출하지 않는다. generic WRITE를 agent에게 발급/합성하지 않으며 command-specific 신뢰 저장소 경계만 사용. 실제 update/finish/checkpoint/handoff 등 P5-04/05 연산은 default deny 유지.

2. 상태와 판의 명시적 경계:
   - claim: READY, expected_revision 및 expected_fence 일치(0도 허용), owner 없음, 현재 유효 근거, lease_seconds=1..86400. IN_PROGRESS, owner=인증 actor, revision+1, fence+1, lease_until=now+duration.
   - renew: IN_PROGRESS, 현재 동일 owner, now<lease_until, exact revision/fence, 유효 근거. revision+1, fence 유지, lease_until=now+duration; TaskDetails/목표/기준/근거 변경 0.
   - reacquire: IN_PROGRESS, 동일 owner, now>=lease_until, exact revision/fence, 현재 권한/근거. revision+1, fence+1, 새로운 lease. 만료 자체는 상태 전이/소유권 이동/완료 아님. 완료/취소/blocked/proposed 등에서 위 세 명령으로 우회 전이 불가. 1.2 안전 정수 상한(MAX_INTEGER)과 UTC/overflow 경계 확인. 기존 USER/legacy TaskChange 계약은 유지하되 신규 에이전트 경로에 범용 TaskChange를 노출하지 않는다.

3. USER-only 명시 복구: §6의 `task.recover`를 좁은 로컬 관리 Application 명령으로 구현. 공개 Agent/CLI/MCP/HTTP dispatch 또는 UI는 아직 열지 않는다. 인증된 USER(기존 신뢰된 로컬 경로), 작업의 READ/WRITE, exact lineage, expected_revision/fence, nonblank reason(UTF-8 1..4096 bytes), request_key, target_profile_id, lease_seconds. 현재 IN_PROGRESS 및 만료, 이전 owner와 다른 활성 등록 대상 profile, 현재 승인 snapshot/generation/READ/정확 task_claim과 대상의 실제 근거 접근 확인. USER와 대상의 현재 권한을 같은 domain→registry pin에서 검증; 재진입/역순 잠금 금지. 기존 프로필 API가 단일 actor만 반환하면 필요한 대상 조회용 좁은 pinned 인터페이스를 추가하되 임의 callback/외부 profile secret/범용 WRITE 노출 금지. 대상 ID resolve는 서버가 한다. 새 owner/revision+1/fence+1/lease, 해당 Task의 기존 offered 전체 revoked(terminal 이력 유지), Receipt/Audit/Outbox 원자 저장. 활성 lease 중 강제 탈취 금지, 원 owner Grant 회수만으로 조기 takeover 금지. target의 권한 회수/키 회전/만료/다른 workspace 등은 차단. 복구본의 실행 차단 유지.

4. §6에서 허용한 `task.repair`도 P5-03 같이 구현한다(만료되어 무효 근거가 남은 작업에 recovery만 강제하면 교착되므로). 동일한 USER-only 신뢰 경계/READ+WRITE/만료 IN_PROGRESS/expected revision·fence/reason/key; exact criterion ID와 version ID 제거 목록, 실제로 기존에 포함된 무효 근거만 제거(유효하거나 모호한 항목/타 scope/위조 목록 거절). 해당 criterion은 not_run, 남아 있는 근거 전체 현재 검증, 기존 목표/기준 정의 보존, 명시 blocker, BLOCKED 및 owner/lease 제거, revision+1/fence+1, 이전 offered revoked, Receipt/Audit/Outbox 한 트랜잭션. USER만 기존 BLOCKED→READY 후 claim 가능. 원본·이력 삭제/자동 대체 금지. reason은 request hash 결합, audit/outbox에 민감한 원문 복사 금지. 기존 schema로 보존 불가한 새 요구가 생기면 차단/검토 요청(임의 migration 금지). recovery와 repair 모두 내부 테스트 가능한 명령까지만, 독립 검수 전 운영 노출 금지.

5. P5-02 replay/visibility 경계 유지. 기존 성공 Receipt는 현재 권한/정확 namespace/해당 불변 결과 참조 가시성만 확인해 동일 반환, 최신 owner/lease/무관한 근거 오류에 의존하지 않음. recovery/repair의 USER receipt는 기존 신뢰 executor 경계와 operation별 해시, 필요한 현재 권한 및 결과 참조 visibility를 적용. repair의 제거된 before 근거는 현재 유효 강제 대상 아님; 과거 판 보존 및 결과 판 retained evidence 확인. 새 요청 시만 state/revision/fence/expiry 검사. 응답 유실 때 조회·같은 key 재시도, 다른 payload conflict, 숨김/부재/권한 회수 generic failure. 실제 실패 중간에는 정본/Task Revision/Offer/Receipt/Audit/Outbox 전부 롤백. 새 operation 명칭(계약의 task.recover/task.repair 포함)만 추가 가능, 기존 keys/hash/schema/migration v1–11/lock 및 공개 1.0/1.1 계약 보존. P5-03 상세 구현 결정과 test boundary를 신규 ADR에 기록한다.

## 독립 검수 수용 기준 (C01–C10)

- C01: 정확 P5-02 PASS SHA, 계약·ADR·현재 구현 대조. production allowlist는 claim/renew/reacquire/own lease와 별도 USER 내부 recovery/repair만. 기존 public 1.0/1.1 negotiation/schema/capabilities/CLI/MCP/HTTP 결과 불변, 1.2 미지원, 후속 operation default deny.
- C02: 상태×owner×판/fence×UTC 경계 매트릭스. READY claim, IN_PROGRESS active renew, expired 동일 actor reacquire 각각 정확한 revision/fence/owner/expiry, 1초 전/정확/후와 1/86400초·invalid/overflow. stale fence/revision, 타 actor, terminal/blocked/proposed/만료 renew/활성 reacquire 차단; details 불변, 조회만으로 상태 변경 0.
- C03: get_own_lease 현재 자신 owner 및 여섯 권한 중 하나, READ/lineage/current profile generation, 활성/만료 결과 및 다른 actor/scope/회수/만료 grant 거절, 타 owner 정보 0. 조회 결과가 실행 허가나 완료로 해석되지 않음.
- C04: 실제 SQLite 두 독립 연결/스레드의 같은 판 claim/renew/reacquire/USER recovery 경쟁을 각각 검증. 최대 1 성공, 두 번째 stale 및 효과 0. domain→registry pin에서 대기 중 generation/Grant/expiry 변경, 대상 권한 회수 및 잠금 직렬화, 오류 해제와 deadlock 방지. clock은 잠금 획득 후 서버 값. 프로세스 강제 종료 유무 명시.
- C05: USER recovery 정상/비USER/Agent·활성 lease·타 scope/비활성/회수/만료/비승인 target·동일 owner·stale fence/판·무효 근거·복구본 거절. 이전 offered만 revoked, 기존 terminal과 checkpoint/history 보존, owner/revision/fence/lease/Receipt/Audit/Outbox 원자성. 기존 owner stale 쓰기 0. 새 offered는 후속 단계 필요.
- C06: USER repair 정상, 정확 제거 목록/criterion not_run·remaining evidence 검증·BLOCKED·owner/lease 제거·fence 증가/offer revoke·이력 보존. 무효 자료 retained, 유효/없는/다른 scope 자료 제거, 비USER, stale/active/empty/위조 입력 차단 및 dump 불변. 이전 무효 근거는 복구 후 성공 Receipt 재생을 막지 않음. 새로운 knowledge/event 자동 변경 없음.
- C07: 실제 저장된 receipt 조회/replay, 응답 유실/재시작 후 재승인, 같은 key 다른 payload conflict, 타 scope/actor/command/key·현재 권한 상실·실제 결과 참조 무효 차단, 새로운 최신 판 무관 오류/owner 변경에서 원 receipt 정상. recovery/repair 포함 강제 실패(판/offer/receipt/outbox 기록 후) 전후 전체 논리 덤프 일치. 새 key 중복 전이 금지.
- C08: P5-00 evidence current 검증, P5-01 A01–A12, P5-02 B01–B10/F01–F03/F02a(18건) 회귀. 저장 영역·기존 명령/backup v1–11/checksum/lock 유지. 실제 신규 checkpoint/progress/handoff/transport 연결 0.
- C09: ADR에 채택된 권한/소유권/clock/overflow/offer/recovery/repair/receipt 모델과 실행·미지원 범위 기록. 합성 데이터/실제 SQLite, 독립 연결, 회귀 및 운영 실행 경계 명확화. 외부 Git/파일/컴퓨터 부수효과는 fence로 취소되지 않음.
- C10: locked Ruff/Pyright Strict, Python 3.12/3.13 전체 pytest, Chromium, 레거시 Node 및 정확 구현 SHA python-v2/ci 성공. `results/P5-03-<implementation-short-sha>.md`에 B/F 회귀 포함 실행/미실행, SHA CI, 변경 경로 및 제약 별도 인계. 독립 PASS 전 P5-04 미착수. CI는 정상 허용 브랜치/dispatch 절차 사용; branch protection 우회 금지.

범위 밖: P5-04 progress/finish/checkpoint/evidence 조회, P5-05 실제 offer/accept/end, P5-06 1.2 공개, UI, 외부 Agent/Computer Use, 새 domain migration, restore activation. [인계 규칙](README.md).
