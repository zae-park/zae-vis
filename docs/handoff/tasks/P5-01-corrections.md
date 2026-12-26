# P5-01 — Agent 1.2 계약 보완 및 독립 재검수

상태: ACTIVE / 수정 필요 (독립 검수 FAIL).

기준 구현 `ce74cf0f65ec2c584d4eabfbc510334d44507f4a` · [원 지시](P5-01.md) · [구현 결과](../results/P5-01-ce74cf0.md) · **[독립 검수 F01–F03](../reviews/P5-01-ce74cf0.md)** · [상세 설계 A01–A12](../../v2/phase5-01-design.md).

정확 구현 SHA 양 CI 성공, 독립 정상 22쌍 검증. 성공 receipt revision 누락/불일치, exact task scope 없는 capability action 반환 반례로 계약 검수 FAIL. P5-00과 Phase 4 PASS 유지.

## 수정 작업

1. F01: 성공 상태 전이 receipt에 before/after revision 필수, +1 관계 및 요청 expected_revision 결합. Checkpoint 성공의 after_revision은 고정한 요청 revision. 비전이 outcome은 명시 null 정책. get_receipt 결과 자체도 검증. 저장 schema로 표현 가능한 조건 및 기존 예시/정상·부정 fixture 업데이트.
2. F02: workspace/project-only get_capabilities 응답에서 신규 task 권한 actions 허용 금지; 정확 task scope/READ/task 권한과 grant_eligible 관계를 합성 테스트. 1.0/1.1 유지.
3. F03: available offer의 수락 전 조회에서 허가된 checkpoint 상세를 요구하고 historical/closed metadata-only 조건 및 UNAVAILABLE을 명확히 구분. 결과 schema와 테스트 및 ADR 정합성 검증.
4. 원 지시의 A01–A12, P5-00 기존 회귀 및 locked Ruff/Pyright, Python 3.12/3.13 pytest, Chromium/legacy와 정확 수정 SHA 양 CI를 재검증. F01–F03 반례 및 실제 수행 결과를 새 result 문서에 기록한다.
5. **P5-01 비실행 범위 유지.** Agent 1.2 공개 parser/negotiation/capabilities/HTTP/CLI/MCP dispatch, 신규 권한 등록/DDL, 실제 Task 명령/DB 변경 및 P5-02 착수 금지. 새 결과 푸시 후 독립 재검수 대기.

[인계 규칙](../README.md)
