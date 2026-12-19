# ADR-0022 · 공통 결과 v1.0

P3-04 채택. [요청](0019-agent-contract.md)과 같은 version을 사용한다. 성공은 version, operation, result로 구성한다. 내부 모델을 통째로 직렬화하지 않는다.

| 연산 | result |
|---|---|
| get_capabilities | actions에 현재 범위의 허용 동작. 전송별 지원 정보는 P3-08에서 구분 |
| list_knowledge | items에 asset_id·revision·type_id·lifecycle, next에 마지막 반환 ID 또는 null |
| get_knowledge | asset_id·revision·type_id·schema_version·payload·epistemic_state·sources. 각 근거에는 대상 ID 하나와 locator·observed_hash |
| get_task | task_id·revision·status·objective·next_action·blockers·criteria. 기준에는 id·description·result·evidence |
| propose_knowledge, get_receipt | receipt_id·request_key·proposal_id·outcome·status. committed는 명령 기록 완료를 뜻하며 검토 결과와 구분한다 |

실패는 version, code, retryable만 반환한다. INVALID_REQUEST, UNSUPPORTED_VERSION, UNAUTHENTICATED, UNAVAILABLE, IDEMPOTENCY_CONFLICT, INTERNAL_ERROR는 자동 재시도하지 않는다. 숨은 대상·부재·접근 거부는 UNAVAILABLE로 통일한다. 일시적인 저장 오류 TEMPORARY_FAILURE만 재시도 가능하다. 진단 원문을 공개하지 않는다.

쓰기 응답 유실 또는 일시 실패 시 같은 프로필·범위·키로 get_receipt를 먼저 호출한다. 결과가 불명확할 때도 새 키를 만들지 않는다. 재전송 시 처음 제안 ID와 내용을 유지한다. 같은 키의 다른 요청은 충돌이다. 영수증에 지식 본문을 담지 않는다.

## P3-05 HTTP

기존 local serve에 --agent-registry와 --agent-secrets 두 전용 디렉터리를 지정하면 POST /v2/agent를 등록한다. 기본은 비활성이다. loopback에서 application/json과 Authorization Bearer, X-Zaevis-Profile UUID를 요구한다. 쿼리·중복 인증·압축은 거부한다. 관리 USER 설정은 전송에서 받지 않는다. 입력은 65536바이트, 목록은 100개, 출력은 1 MiB까지다. 초과는 413과 INVALID_REQUEST 또는 RESPONSE_TOO_LARGE다. 400은 계약 오류, 401은 신원 거부, 404는 대상 비공개, 409는 충돌, 503은 일시 실패, 500은 내부 오류다.
