# P3-05

기준 0847f3eeb997edd078e216bfd0f770f962cbfe45 및 이후 검수·설계 문서. [P3-04 PASS](reviews/P3-04-4ea192f.md). [Phase 3](../v2/phase3-design.md)를 따른다.

명시적으로 구성한 로컬 서버에만 POST /v2/agent를 연다. 직접 loopback과 기존 Host 제한을 적용하고 Authorization Bearer와 X-Zaevis-Profile을 각각 하나만 허용한다. 원문 JSON 65536바이트, 목록 100개, 응답 1 MiB, no-store를 적용한다. 기존 HTTP와 내부 서비스의 결과를 대조하고 거부·중복 헤더·과대 입력·회수 후 재접속과 DB 무변경을 검증한다. 관리 경로는 열지 않는다.

locked Python 3.12·3.13 전체와 해당 SHA의 두 CI 확인 후 [인계](README.md)하고 독립 검수한다.
