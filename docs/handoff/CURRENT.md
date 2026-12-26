# P5-02 — 좁은 Task 권한 및 내부 Application Adapter / Receipt

상태: ACTIVE / 구현 대기.

기준 구현 `e271a42543948a05a5f7c2d78d632f07c3c75650` · 인계 기준 dev `4de3f5ca6a53e2939550bfefacb49e3106617fcb` · [P5-01 개발 결과](results/P5-01-e271a42.md) · [독립 재검수 PASS](reviews/P5-01-e271a42.md) · [보관 지시](tasks/P5-01-corrections.md).

[Phase 5 계획](../v2/phase5-design.md) · [P5-01 확정 설계 §1–6](../v2/phase5-01-design.md) · [ADR-0024](../v2/adr/0024-agent-task-contract.md) · [P5-00 PASS](reviews/P5-00-41e29bd.md). P5-01 F01–F03 해소. H01–H12 유지.

## 구현 범위

1. 최신 dev 및 skill 규칙을 읽고 P5-01 계약/ADR과 기존 registry, SQLite executor, Action/Grant/WorkAccess, 기존 USER/HTTP WRITE 및 receipt 경계 대조. 신규 정확 Task scope 권한 6개(task_claim/update/checkpoint/offer/accept/end), READ와 조상/소유 자료 범위, 실제 부모 lineage, actor/profile 세대, 만료·회수를 검사하는 내부 Application adapter 및 연산별 권한 정책을 작성한다. 기존 범용 WRITE를 생성/합성/노출하지 않고 명령 한정된 신뢰 인터페이스만 사용한다. 미구현 연산은 기본 거부하며 임의 문자열 dispatch 금지.
2. private profiles.sqlite3에 설계 §5의 additive task_permissions table을 명시 USER 관리 트랜잭션에서만 추가한다(테이블 부재=권한 0). 기존 permissions SQL/데이터 보존, 기존 빈 집합 전체 회수, 신규 권한이 있을 때 nonempty legacy replace는 변경 없이 거절, 통합 snapshot CAS/교체와 전부 롤백, profile revoke/세대/만료 검증. exact task parent를 신뢰 DB에서 확인; 읽기/실행으로 자동 DDL 생성 금지. 기존 버전 rollback/재업그레이드에서 권한의 묵시적 재활성화를 방지하는 재승인 정책/검증을 명시한다. 설계 변경 없이 보장 불가 시 차단 및 보고한다. 도메인 migration v1–11/SQL/checksum 변경 금지.
3. 기존 command/receipt 경계를 재사용: BEGIN IMMEDIATE domain writer → registry 단일 pinned transaction → 서버 UTC와 현재 profile generation/Grant 검증 → exact scope/action/READ 및 lineage → receipt 확인 → 신규 요청에 한해 허용된 mutation 경계 → Receipt/Audit/Outbox와 원자 커밋 → registry 잠금 해제. lock 역순/재진입 금지. scope·actor·command·request_key 네임스페이스 및 P5-01 request hash/결과 DTO를 사용하며 기존 task.change, handoff.*, checkpoint.create, knowledge.submit 등 기존 명령의 hash/key 공간 유지. receipt lookup/replay는 현재 권한 및 결과 참조 가시성 검증, 소유권/lease는 replay 전제 아님; 기존 성공 재생은 새 쓰기 아님. 충돌은 IDEMPOTENCY_CONFLICT, 숨은/부재/권한 회수/만료는 UNAVAILABLE, 원문/Grant/다른 주체 정보 노출 금지.
4. 권한 계층과 receipt 조회까지 실제 SQLite 및 합성 테스트로 구현한다. 아직 구현되지 않은 Task 상태 전이는 실행할 수 없어야 한다. P5-03 claim/renew/reacquire/recovery, P5-04 progress/checkpoint/evidence, P5-05 offer/accept/end semantics는 선행 구현하지 않는다. 공통 executor 경계의 새 mutation·rollback 검증은 격리된 테스트 전용 harness로만 수행하고 실제 미구현 Task 명령이나 임의 callback을 production에 공개하지 않는다.
5. 1.0/1.1 공개 요청/결과/schema/negotiation/operations/capabilities에서 신규 task 권한 필터링, 기존 USER/legacy 경로 회귀. 1.2 HTTP/CLI/MCP dispatch/광고/외부 모델 연결은 P5-06, 관리 UI는 P5-08에 한정. 기존 P4/P5-00 현재 근거 검증 및 P5-01 F01–F03 재검수 조건 유지.

## 독립 검수 수용 기준 (B01–B10)

- B01 기준선·P5-01 결과/ADR 및 정확 SHA 대조. 신규 권한/명령 allowlist, 정확 범위, 기존 grant와의 매핑 문서화. 일반 WRITE나 USER-only 명령을 에이전트가 획득하는 경로 없음.
- B02 실제 기존 private registry fixture에서 table absent=deny, USER 명시 추가, 기존 권한/데이터 보존, 정확 부모/프로필/expiry 검사, 비USER의 부여/변경 거부. 두 집합 CAS 경쟁·부분 실패 롤백·전체 회수·profile revoke 및 재승인 정책 검증. 정본 v1–11/lock 보존.
- B03 권한 6개 각각 허용/거부 matrix, 부모/조상 READ 부재, 다른 workspace/project/task, 존재하지 않는 task, 잘못된 lineage, 프로필 inactive/세대 불일치/회수/만료, 위조 actor·scope·action·grant, 임의 명령/경로 차단. 존재·권한·숨은 ref 정보 누출 없음.
- B04 두 독립 SQLite 연결 및 동시 실행 검증. domain writer → registry lock 순서와 pinned 현재 권한 확인, 대기 중 세대/Grant 변경 및 만료, 권한 철회와 쓰기의 직렬화. clock 경계와 오류 시 잠금 해제, deadlock/재진입 금지.
- B05 exact receipt actor/scope/operation/key 조회와 request hash, 현재 권한 및 all result references visibility 검사. 동등 요청 재생과 다른 payload 충돌·다른 actor/scope/command/key 거절, 응답 유실/재시작 시 동일 receipt. replay 시 owner/lease 불필요, 현재 READ와 original operation grant는 필수. 비전이 outcome·revision 검증 F01 유지.
- B06 실제 SQLite의 무권한·무효 요청 및 강제 실패 전후 동일 정본/Receipt/Audit/Outbox, 소유권 상태 전이 미구현 연산 fail-closed. 허용된 executor 동작 검증은 격리된 테스트 harness 한정, 생산용 임의 쓰기 callback 없음. 원래 명령의 권한·트랜잭션·receipt 의미 유지.
- B07 공개 1.0/1.1 response/schema/capabilities/CLI/MCP tool 목록 및 지원 negotiation에서 신규 권한·연산 비노출. 공개 1.2 UNSUPPORTED_VERSION, 기존 버전 신규 op INVALID_REQUEST, DB 정본 무변경. 공개 경로 미개방.
- B08 P5-00 현재 evidence·정정/철회/권한·계보 회귀, P5-01 F01–F03 및 A01–A12 계약 회귀. 실제 근거 첨부·인계 권한 집행은 후속; 허용된 이력/실패 의미를 변경하지 않는다.
- B09 private registry upgrade/rollback/reupgrade·재승인 경계, v1–11 checksum 및 dependency lock 대조, thread/독립 프로세스 가능한 범위 명시. 신규 권한을 도메인 backup에 포함하지 않음. 구현/검증/미지원 경계를 ADR에 기록.
- B10 locked Ruff/Pyright Strict, Python 3.12/3.13 pytest, Chromium 및 legacy, 정확 구현 SHA python-v2/ci 성공. 실제 수행·미수행과 변경 파일/결정/제약을 별도 `results/P5-02-<implementation-short-sha>.md`에 기록. 독립 PASS 전 P5-03 금지.

범위 밖: 신규 실제 Task 상태 전이/Lease/Fence/recovery, checkpoint/evidence/handoff 동작, Agent 1.2 transport 등록/배포, UI, 모델/Computer Use/collector/원격 실행, 새 domain migration. [인계 규칙](README.md).
