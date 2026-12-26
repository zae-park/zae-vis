# P5-02 — 권한·Receipt 공통 경계 보완 (F01–F03)

상태: ACTIVE / 독립 검수 FAIL에 따른 보완 구현 대기. P5-03 착수 금지.

기준 구현 `8878731cf906d9c91d287f56274c712a7aa47ad4` · [개발 결과](results/P5-02-8878731.md) · [독립 검수 FAIL 및 구체 반례](reviews/P5-02-8878731.md) · [기존 지시 B01–B10](tasks/P5-02.md).
[Phase 5](../v2/phase5-design.md) · [P5-01 확정 설계 §3–6](../v2/phase5-01-design.md) · [ADR-0024](../v2/adr/0024-agent-task-contract.md) · [ADR-0025](../v2/adr/0025-task-permissions.md).

## 구현 지시

- F01: common adapter의 현재 전체 Task evidence 사전 검증과 receipt before/after 검증이 무효 근거를 제거/교체하는 update를 일률 차단하지 않도록 command-specific 정책을 분리한다. 현재 인증, profile 세대, exact scope/실제 lineage/READ 및 operation grant는 항상 잠금 내 확인한다. retained/new evidence는 기존 검증기로 검증하고 제거된 invalid evidence를 역사적으로 참조하는 before revision의 존재·권한·metadata는 유지한다. 허용되는 제거/교체 외에 근거 검증 약화·우회 금지. 이번 단계에서 실제 Task mutation 구현 금지.
- F02: scope/role/offer identity/terminal outcome을 검사하는 END metadata-only 경계를 설계대로 마련한다. 현재 Task 또는 연결 checkpoint 근거가 무효여도 정상적인 자기 offer 종료는 가능해야 한다. source/target/expiry/terminal 및 revision 정책은 유지하되 실제 상태 전이는 P5-05. OFFER/ACCEPT/CHECKPOINT의 엄격한 evidence 검증 유지. 결과 receipt에는 숨은 checkpoint/자료 내용이나 ID의 추가 노출 없음.
- F03: 현재 권한과 exact lineage 확인 후 receipt lookup을 먼저 수행하고 원 결과 참조에 대한 operation별 visibility 검증을 적용한다. 무관한 최신 판의 근거 오류, 현재 owner/lease 변경으로 과거 정상 receipt 재생을 차단하지 않는다. 실제 결과 참조 무효/회수는 기존 UNAVAILABLE, 허용된 metadata 예외는 근거 승인/유효성 주장 아님. 정상 동일 요청 replay, 다른 payload IDEMPOTENCY_CONFLICT, 숨은 참조에는 정보 노출 0. 원래 operation/actor/scope/key/해시, Receipt/Audit/Outbox 원자성 유지.
- 위 정책을 ADR-0025에 구체화하여 새 write와 replay, metadata-only와 current-evidence-required operation을 구별한다. P5-01 확정 설계 변경 없음. 내부 명령 allowlist와 일반 WRITE 분리, profile 재승인 및 domain→registry pin 순서, v1–11/lock 유지. 공개 1.2/CLI/HTTP/MCP 개방 및 실제 전이 구현 금지. 합성 쓰기는 테스트 harness에서만.

## 독립 재검수 수용 기준

1. 기존 B01–B10 및 P5-01 F01–F03/P5-00 회귀 전부 유지.
2. F01: 실제 SQLite의 정상 근거 → 철회/정정/파일 손상 또는 부재 fixture → 명시 제거/교체 요청으로 합성 handler와 결과 투영이 성공, 같은 receipt replay. 무효 retained/new, 위조·다른 scope·회수는 거부; before 판 보존 및 failure dump 검증. 결과 revision 정확성, 신규 근거의 현재 검증 유지.
3. F02: current task 또는 연결 checkpoint의 무효 근거에서 정확 scope·역할·권한을 pin한 합성 END revoked/rejected/expired metadata-only 결과 성공 및 replay, wrong role/target/lineage, Grant 회수, 잘못된 terminal outcome은 거부. OFFER/ACCEPT/CHECKPOINT에서 invalid evidence 차단 유지. 강제 실패 전체 롤백.
4. F03: 이전 유효 receipt 생성 → 이후 무관한 판의 근거 오류/owner/lease 변경 → 원 receipt 동일 재생과 관련 없는 새 write 0. 현재 권한 회수·해당 결과 참조 숨김/무효는 차단; 다른 actor/scope/command/key는 UNAVAILABLE, 정상 가시성 아래 동일 키 다른 payload는 IDEMPOTENCY_CONFLICT. receipt 재생이 새 실행 승인 아님을 유지.
5. 실제 미구현 mutation은 default deny. 테스트 harness만 쓰기, 임의 공개 callback/dispatch 없음. 동시성, exact profile/expiry, transaction order와 기존 public 1.0/1.1 회귀 포함. locked Ruff/Pyright, Python 3.12/3.13 전체 pytest, Chromium, Node 및 정확 SHA 두 CI 성공. 결과 `results/P5-02-<new-implementation-short-sha>.md`에 변경·실행/미실행·반례 수정 전후·CI 기록. 독립 재검수 전 P5-03 금지.

범위 밖: 신규 Task 상태 전이/Lease/Fence/recovery, 실제 progress/checkpoint/evidence/handoff 동작, 1.2 transport, UI, migration, 모델/Computer Use. [인계 규칙](README.md).
