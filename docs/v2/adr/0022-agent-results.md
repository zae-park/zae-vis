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

## P3-06 CLI

설치된 zaevis-agent --profile PATH는 표준 입력에서 한 건을 EOF까지 읽는다. 프로필은 운영자가 비공개 디렉터리에 소유자 전용 일반 파일로 준비한다. 필수 JSON 필드는 profile_id(UUID), generation(양의 정수), secrets(클라이언트 전용 디렉터리의 절대 경로)다. 선택 필드 port는 기본 8765, timeout은 기본 10초(소켓 작업당 최대 120초 설정)다. 키 교체 후 새 세대를 지정한다. 평문 키를 프로필에 적지 않는다.

127.0.0.1로만 직접 전송한다. stdout은 JSON 한 줄이며 stderr는 실패 코드만 출력한다. 종료 코드는 성공 0, 입력·프로필 2, 인증·대상 비공개 3, 멱등성 충돌 4, 기타 전송·서버 오류 5다. 프로필 오류는 INVALID_PROFILE, 잘못된 응답은 INVALID_RESPONSE다. 프록시·리디렉션·자동 재시도는 사용하지 않는다. 시간 초과는 서버 작업 취소를 뜻하지 않는다.

## P3-07 MCP

zaevis-mcp --profile PATH는 CLI와 같은 설정을 쓴다. stdio에서 한 줄당 JSON-RPC 메시지 하나(개행 포함 최대 512 KiB), 동시 실행 8건까지다. initialize에서 2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05 중 지원하는 요청 버전을 반환하고 미지원 버전에는 첫 버전을 제안한다. notifications/initialized 후 tools/list와 tools/call을 받는다.

도구 zaevis_request의 유일한 인수 request_json은 v1 원문 문자열이다. 응답 content의 text에 JSON 한 건을 제공하며 서비스 오류에는 isError를 표시한다. notifications/cancelled는 해당 요청의 후속 출력을 폐기한다. 진행 중인 HTTP 작업은 소켓 시간 제한까지 슬롯을 점유할 수 있다. 취소나 EOF가 이미 실행된 명령을 되돌리지 않는다. 서버는 EOF에 종료한다. 특정 제품 지원은 별도 검증한다.
