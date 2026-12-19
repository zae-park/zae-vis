# P3-11A

기준 a908aa3cccbf9157b32bc0e0dc51a955c6ed517f 및 이후 검수·설계 문서. [P3-11 PASS](reviews/P3-11-7109e92.md). [Phase 3](../v2/phase3-design.md)를 따른다.

양방향 연결 추가 요청에 따라 연결 관리 화면에서 Codex와 Claude Code에 등록할 로컬 MCP 설정 및 명령을 생성한다. 키와 실제 서버 경로를 내려주지 않고 사용자가 로컬에서 입력하는 절대 경로만 사용한다. Chromium과 격리된 임시 CLI 설정으로 등록 명령을 검증한다. 실제 과금이나 계정 연결을 추정하지 않는다. 이후 P3-12 종료 검수를 진행한다.

locked Python 3.12·3.13 전체와 해당 SHA의 두 CI 확인 후 [인계](README.md)하고 독립 검수한다.
