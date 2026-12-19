# P3-06

기준 2e47ecdc846522460d8e66cb9b8acee094348636 및 이후 검수·설계 문서. [P3-05 PASS](reviews/P3-05-b19fd82.md). [Phase 3](../v2/phase3-design.md)를 따른다.

운영자 설정 파일 하나에 profile_id·generation·비밀 디렉터리·loopback 포트·시간 제한을 둔다. 프로필 파일을 명시한 CLI는 stdin의 v1 원문을 보존해 전송하고 stdout에 JSON 한 건, stderr에는 고정 진단만 출력한다. 사용자 입력으로 목적지를 바꾸지 않는다. 프록시·리디렉션·자동 쓰기 재시도를 금지한다. 실제 subprocess로 성공·인증 실패·잘못된 입력·시간 초과와 종료 코드를 검증한다.

locked Python 3.12·3.13 전체와 해당 SHA의 두 CI 확인 후 [인계](README.md)하고 독립 검수한다.
