# P3-04

기준 d1832ac177a6afea290e059109b900e356bce355 및 이후 검수·설계 문서. [P3-03 PASS](reviews/P3-03-0b678ff.md). [Phase 3](../v2/phase3-design.md)를 따른다.

v1.0 공통 응답에 version과 성공 시 operation·result, 실패 시 고정 code·retryable만 제공한다. 여섯 연산의 공개 필드를 명시적으로 선택하고 내부 actor·토큰·경로·예외를 제외한다. 숨은 ID와 부재는 UNAVAILABLE로 통일한다. 같은 키의 다른 내용은 IDEMPOTENCY_CONFLICT다. 응답 유실 시 같은 주체·범위의 get_receipt로 먼저 확인하고 동일 요청만 같은 키로 재전송한다. 실제 DB로 성공·거부·유실·충돌을 대조한다. 전송은 제외한다.

locked Python 3.12·3.13 전체와 해당 SHA의 두 CI 확인 후 [인계](README.md)하고 독립 검수한다.
