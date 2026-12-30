# P6-02 — 승인된 입력의 안전한 원자적 수집

상태: READY — 내부 구현 착수 가능. P6-01 [최종 독립 PASS](reviews/P6-01-12d9487.md), [보존 지시](tasks/P6-01.md). Runtime 기준 `12d9487d09725aab1c09385356390adea2d686f7`; 인계 직전 dev `bb038207fa66a8f759ec1ed9899099016b8b8d40` (CI/문서 변경). [확정 상세 설계 및 D01–D12](../v2/phase6-p6-02-design.md#9-구현-분할-및-독립-gate-d01d12), [Phase 6 설계](../v2/phase6-design.md), [ADR-0032](../v2/adr/0032-collector-contract.md).

## 구현 범위

- 최신 dev와 상세 설계 파일/심볼 대조. 내부 동기 1항목 prepare/approve/apply/receipt/cancel; 명시 선택 UTF-8 paste/TXT/Markdown만. RAM stage/TTL/quota, strict bytes 및 선택 범위/plan 검증, USER 명시 동의. 2개 이상 항목은 UNSUPPORTED. 임의 경로 접근 금지.
- 정확 project READ 및 별도 collector 권한, 운영자 등록 producer/정책, 권한·정책 변경과 apply 경쟁 검증. 기존 Grant/Agent contracts 및 일반 WRITE/PROPOSE/legacy/package 접근으로 우회 금지.
- Migration v12의 authority/producer/policy/effect/apply result 원장, v1–11 checksum 보존. 기존 SQLite command 경계 재사용, 승인 bytes publish 및 Event/Artifact/Version/Receipt/Audit/Outbox/effect/result 원자적 DB 기록. replay/duplicate/skip 구별, 권한 재검사, 기존 근거 redaction/철회·복구본 보호 유지.
- 실제 SQLite/관리 파일 및 별도 child process 종료 회귀, backup/restore 및 관계 검증. orphan은 미참조 상태로 관측만; 자동 삭제 금지. 상세 설계 D01–D12 전부 구현/검증. ADR, progress, 별도 result 기록.

## 독립 검수 및 제한

- D01–D12 필수. 기존 locked Ruff/Pyright Strict, Python 3.12/3.13, Architecture Chromium 및 정확 구현 SHA Python/Architecture 7/7 필수. Legacy 전체 diff 영향 별도 평가(기존 P6-01 한정 예외 자동 승계 금지). 실패/취소/미실행 구분. 최종 main 전체 CI 유지.
- Public HTTP/CLI/MCP/Agent 1.0–1.2/Capabilities/UI, durable jobs/worker/lease, 외부 export parser, 녹음/STT, 외부 API/LLM, 자동 Knowledge/Task, 네트워크·비용·실제 사용자 자료, main 배포 금지. P6-03은 독립 PASS 전 금지. 설계 변경 필요 시 중단 후 재설계 요청.
- 구현 SHA를 먼저 dev에 push, 후속 결과 문서/진행 기록을 [context-handoff 규칙](README.md)에 따라 등록하고 독립 검수 대기. reviewer PASS를 대신 기록하지 않는다.
