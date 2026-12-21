# ADR-0023 · 로컬 맥락 조회

Phase 4 채택. [요청](0019-agent-contract.md)과 [결과](0022-agent-results.md)의 1.0 계약을 유지하고 1.1에 get_context를 추가한다. [요청 스키마](../../../backend/tests/fixtures/agent-v1.1.schema.json)와 [출력 계약](../phase4-design.md)을 함께 사용한다. 요청 버전은 1.1이고 패키지 schema_version은 1.0이다.

- POST /v2/agent, zaevis-agent 표준 입력과 MCP zaevis_request가 같은 JSON 요청을 사용한다. 1.0 전용 서버에서는 업데이트를 안내한다.
- 인증된 프로필에 선택 범위와 상위 범위의 READ가 필요하다. 매 요청에서 승인과 근거를 다시 확인한다. 읽기는 권한이나 실행 승인을 부여하지 않는다.
- 필수 항목을 모두 담지 못하면 CONTEXT_BUDGET_EXCEEDED로 중단한다. 선택 검색 실패는 SEARCH_UNAVAILABLE로 표시한다. 내용 예산은 UTF-8 바이트 단위이며 실제 모델 창과 전송 제한은 별도로 검사한다.
- [참조 호출자](../phase4-client.md)는 변경 확인과 복원 절차를 담당한다. 서버에는 조립물을 저장하지 않는다.
