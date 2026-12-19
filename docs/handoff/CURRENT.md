# P3-07

기준 065b300de9497eaf0623639868b72dc0c93df0fb 및 이후 검수·설계 문서. [P3-06 PASS](reviews/P3-06-f40b81b.md). [Phase 3](../v2/phase3-design.md)를 따른다.

명시한 CLI 프로필을 재사용하는 로컬 MCP stdio 서버를 만든다. initialize와 initialized, ping, tools/list·call, notifications/cancelled, EOF 종료를 실제 프로세스로 검증한다. 원문 손실 방지를 위해 하나의 zaevis_request 도구에서 request_json 문자열만 받는다. 취소는 이후 응답을 버리며 이미 커밋된 쓰기는 영수증으로 확인한다. 임의 파일·명령·목적지 변경 경로는 제공하지 않는다.

locked Python 3.12·3.13 전체와 해당 SHA의 두 CI 확인 후 [인계](README.md)하고 독립 검수한다.
