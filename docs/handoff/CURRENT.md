# P5-02 — 만료된 인계의 요청 역할 검사 보완 (F02a)

상태: ACTIVE / 좁은 보완 구현 대기. P5-03 착수 금지.

기준 구현 `89daa5d600f7044290ac8a84ffc689bc382b1652` · [보완 개발 결과](results/P5-02-89daa5d.md) · [독립 재검수](reviews/P5-02-89daa5d.md) · [최초 검수](reviews/P5-02-8878731.md) · [원 B01–B10](tasks/P5-02.md) · [F01–F03 지시](tasks/P5-02-corrections.md).
[P5-01 확정 설계 §3·6](../v2/phase5-01-design.md) · [ADR-0025](../v2/adr/0025-task-permissions.md).

## 보완 범위

기존 F01/F03과 F02 metadata-only 종료·replay는 독립 반례 통과했다. 남은 F02a만 수정한다. `TaskAdapter._admit` End 분기에서 요청 outcome 별 역할 검증을 시각 비교와 분리한다. rejected는 target, revoked는 source, expired는 두 당사자 중 하나만. 정확한 scope/offer/expected revision/현재 권한/열린 상태 검증은 유지한다. 명시 expired는 서버 now>=expires_at일 때만 허용. 역할이 맞는 rejected/revoked 요청의 만료 시 expired outcome 기록은 기존 의미대로 유지한다. 잘못된 역할은 만료 전·정확 시각·이후 모두 UNAVAILABLE, handler 진입 0. `_visible`의 terminal 역할·처리 시각·checkpoint metadata 및 결과 가시성 정책 유지. 필요 시 ADR-0025 문구를 명료화하되 확정 설계 변경 없음.

## 수용 기준

- 실제 v11 SQLite 및 프로필 등록부, 고정 서버 UTC로 source/target × rejected/revoked/expired × expiry-1초/정확 시각/+1초 18건 독립 재현 가능한 회귀를 추가. 이전 4개 반례(source rejected, target revoked의 at/after)는 handler 호출 0 및 Task/Offer/Receipt/Audit/Outbox 포함 SQLite dump 불변. 나머지 14개 정상 허용·거부 동작 유지.
- 허용된 만료 결과의 동일 receipt replay, 다른 키 재종료/권한 회수/타 actor·scope·offer·잘못된 판·terminal outcome은 거부. 무효 연결 근거의 metadata-only END 및 OFFER/ACCEPT/CHECKPOINT 엄격 검증 유지. F01/F03 및 원 B01–B10 전체 회귀 유지.
- 합성 쓰기는 시험 harness에만. 미구현 실제 Task 전이, 공개 Agent 1.2 HTTP/CLI/MCP, UI, migration/lock, 외부 모델/Computer Use 및 기타 단계는 변경 금지.
- locked Ruff/Pyright, Python 3.12/3.13 전체 pytest, Chromium, Node 및 정확 SHA 양 CI 성공. `results/P5-02-<implementation-short-sha>.md`에 실행/미실행과 수정 전후 18건 matrix 기록. 독립 PASS 후에만 P5-03 착수.

[인계 규칙](README.md).
