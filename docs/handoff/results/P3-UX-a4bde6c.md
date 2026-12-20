# P3-UX-01–04 연결 사용성 보완 개발 인계

기준 8a09136 · [검토 기준](../reviews/P3-UX-ae4bcd5.md) → [최종 구현 a4bde6ca550af01016fb769f2b3c831ff64e2564](https://github.com/zae-park/zae-vis/compare/8a09136...a4bde6c).

## 변경 범위

- P3-UX-01 · backend/src/zaevis/interfaces/connections_ui에서 권한 행별 범위와 만료를 불러온다. 전체 범위는 직접 선택하고, 변경 전후를 확인한 뒤 기존 전체 교체 API를 호출한다. 작업 단위 제한이 있으면 편집을 차단한다. 형식 오류는 입력란에 포커스를 돌려준다. 인증 실패 또는 결과 불명 시 초기화 후 다시 로그인해 확인한다.
- P3-UX-02 · server/src/config.ts와 main.ts에서 일반·구독 전용의 순서, 고정 대상과 제외 목록을 분리했다. 처음 전환할 때 기존 순서와 제외 목록을 이어받고 자동 선택으로 시작한다. 과거 버전에서 이미 사라진 설정은 복원할 수 없다. 서버 digest.ts와 app/lib의 질문·정리·리포트 안내를 정리했다. 실행 순서는 설정에서 펼쳐 편집한다.
- P3-UX-03 · 관리자 로그아웃과 영구 폐기를 분리했다. 선택한 앱의 설정 명령만 보여 준다. 이름은 현재 관리 화면의 메모리에만 남는다. 외부 앱 설치·로그인·도구 실행 성공은 자동 판정하지 않는다. 두 화면은 목적을 서로 안내하며 인증과 권한 체계를 분리해 유지한다.
- P3-UX-04 · backend/tests/browser/connections.cjs, server/test/agent-selection.test.ts, app/test/widget_test.dart를 보완했다. 첫 CI에서 Flutter 테스트 2건이 실패했다. 순서 편집을 펼친 동안 중복으로 표시되던 선택 이름을 제거하고 펼침 상태를 유지했다. .github/workflows/ci.yml에서 실패 시 Flutter 테스트 위치를 확인할 수 있도록 했다.

## 개발 검증

- Linux Python 3.12에서 Chromium과 외부 MCP 제품을 함께 지정해 pytest 297건 통과. Node 24에서 npm test 203건 통과. Chromium 검사에는 변경 취소, 무변경, 서로 다른 만료·범위 보존, 잘못된 ID, 응답 유실 후 재조회와 지연 응답 차단이 포함된다.
- 별도 합성 확인에서 잘못된 관리자 키를 거부하고 작업 제한이 있는 응답의 편집을 차단했다. 프로필 하나와 권한 하나를 펼친 1280px 화면에서 변경 검토 버튼 상단은 731px, 390px 화면에서 1057px였다. 320·390·768·1280px에서 가로 넘침이 없었다.
- 로컬 Flutter SDK 배포처 접근이 차단되어 Flutter는 원격 CI로 검증했다. 유료 계정 실사용과 실제 사용자 조사는 수행하지 않았다. 두 탭에서 동시 변경할 때의 충돌 감지는 기존 API 범위에 따른다.
- 동일 구현 SHA에서 [python-v2](https://github.com/zae-park/zae-vis/actions/runs/50627212948) 7개와 [ci](https://github.com/zae-park/zae-vis/actions/runs/50627212958) 6개가 성공했다. Flutter 분석·테스트·웹 빌드와 Windows·macOS 빌드가 포함된다. 릴리스 3개는 제외됐다.

다음 단계는 독립 검수다. 관리자 작업공간 전환, 전체 범위 변경, 모드 전환 후 고정 대상 복원을 우선 확인한다. main과 블로그는 변경하지 않았다.
