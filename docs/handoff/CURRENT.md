# P3-09

기준 68cfb2ead9b51324b3ca50fcd618747037aba20f 및 이후 검수·설계 문서. [P3-08A PASS](reviews/P3-08A-977307a.md). [Phase 3](../v2/phase3-design.md)를 따른다.

기존 ManualPackageService와 명시적 USER 승인 해시를 재사용한다. 선택한 자료의 상위 계보 전체에 대한 READ·활성·보호 상태를 확인한다. 합성 DB에서 변조·중복 반입·숨은 조상과 USER 반입 후 독립 AGENT 제안을 검증한다. v1에 패키지 명령이나 파일 경로를 추가하지 않는다.

locked Python 3.12·3.13 전체와 해당 SHA의 두 CI 확인 후 [인계](README.md)하고 독립 검수한다.
