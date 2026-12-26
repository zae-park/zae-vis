# P5-01 — Agent 1.2 작업 인계 계약 및 독립 검수 준비

상태: ACTIVE / 구현 대기 (2026-12-26 KST). 사용자 승인에 따라 **P5-01 계약 및 합성 테스트만** 활성화한다.

기준 코드 dev `29dd37ec43b645a3b700bba336d9bb9621033d1b` · 설계 등록 기준 `db109550593e5eae568f69ed3e46e253535529f2` · [P5-01 확정 상세 설계 / A01–A12](../v2/phase5-01-design.md) · [Phase 5 계획](../v2/phase5-design.md)

선행 P5-00 구현 `41e29bda0796aa28afe01714d270b069822b0e04` · [보관 지시](tasks/P5-00.md) · [구현 결과](results/P5-00-41e29bd.md) · [독립 재검수 PASS](reviews/P5-00-41e29bd.md). 양 CI 성공 및 P5-00 한계 확인. P4의 종료 판정 유지.

## 구현 지시

1. 최신 dev, AGENTS.md, context-handoff skill, 기존 계약·ADR 및 상세 설계 §1의 코드 대조. 기존 1.0/1.1·P4/P5-00·Task/Command/HTTP 회귀 기준 확인.
2. 독립 비실행 Agent 1.2 strict request parser/schema와 result DTO/schema, 합성 예제/fixtures 및 권한 매트릭스, 정규화/실패/receipt 정책의 계약 테스트를 구현. 상세 설계의 13개 신규 연산과 상속 7개, 정확 task 범위 6개 권한, current evidence·version ref, owner/lease/fence·USER-only recovery를 반영. ADR 작성(설계 채택과 Runtime 미구현 명시).
3. A01–A12 전부 검증; locked Ruff/Pyright Strict, Python 3.12/3.13 pytest, Chromium 및 레거시, 정확 구현 SHA 원격 양 CI; 실제 수행/미수행 구분. 기존 v1–11 SQL/checksum 및 별도 registry DB 스키마 보존. 별도 결과 문서 `results/P5-01-<implementation-short-sha>.md`에 기준/구현 SHA·변경 경로·검증·CI·제약 기록.
4. **실행 경로 금지:** 공개 parser/negotiation/operations/capabilities/transport에 1.2를 추가하지 않는다. 신규 Command adapter, 권한 부여/프로필 DDL, DB migration, 실제 task/lease/offer/evidence 명령 및 조회 공개, UI/외부 모델 실행 모두 제외. 계약 모듈과 fixture만. P5-02+에서 구현하며 실제 공개는 P5-06.
5. 결과 등록 후 독립 검수 대기. 리뷰어 PASS 전 P5-02를 시작하거나 CURRENT를 갱신하지 않는다. 실패/대기 CI는 통과 표시 금지. 기존 H01–H12 및 P5-09 실제 모델 실증 범위 유지.

[인계 규칙](README.md) · [P5-00 제한 사항](../v2/phase5-00-design.md#5-구현-시-선택한-경계)
