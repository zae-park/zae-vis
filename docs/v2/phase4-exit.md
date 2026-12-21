# Phase 4 · 로컬 맥락 조회 사용과 종료 검수

활성 로컬 서버와 사용자 전용 프로필이 필요하다. 프로필에 선택한 프로젝트와 상위 범위의 READ를 부여하고 사용자가 확인한 실제 ID를 사용한다. [공통 계약](adr/0023-context.md) · [복원 및 모델 전달 예시](phase4-client.md#p4-08-복원과-모델-전달)

```sh
zaevis-agent --profile "$PROFILE" <<EOF_REQUEST
{"version":"1.1","operation":"get_context","workspace_id":"$WORKSPACE_ID","project_id":"$PROJECT_ID"}
EOF_REQUEST
```

시작 시 필수 규칙과 현재 상태를 읽고 중요한 행동 직전에 다시 확인한다. 변경이 있으면 기존 계획을 중단하고 검토한다. 실패하면 이전 응답을 현재 상태로 표시하지 않는다. 작업을 지정하려면 task_id를 추가한다. 선택 검색은 초기 확인 후에만 요청한다.

## 재현

backend에서 `uv run --locked pytest -q tests/test_context_*.py tests/test_phase4_exit.py`를 실행한다. 프로필 저장 검증은 POSIX에서 실행한다. 외부 제품까지 재현하려면 [Phase 3 검증](phase3-exit.md)과 같은 P3_CLIENT_BIN을 지정한다. 실제 사용자의 지식이나 유료 모델을 사용하지 않는다.

| 항목 | 테스트 파일 | 확인 사항 |
| --- | --- | --- |
| C01–03, C06 | test_context_client.py, test_context_access.py | 선택 전 호출 없음, 300초 경계, 새 규칙 확인, 지연 응답 폐기와 회수 |
| C04–05, C10 | test_context_recovery.py | 신뢰된 선택, 판 변경, 수동 재선택, 동의와 연결 해제 |
| C07 | test_context_budget.py, test_context_recovery.py | UTF-8 경계, 전체 렌더링 재측정, 필수 재조회와 전달 중단 |
| C08 | test_context_optional.py, test_phase4_exit.py | 과거 성공과 문서 명령을 참고로 격리, 검색 장애 시 현재 NOT_RUN 유지 |
| C09 | test_context_transport.py, test_context_recovery.py | 구버전 안내, 불완전한 결과 폐기, 일시 오류 한 번만 재시도 |
| 종료 | test_phase4_exit.py | 프로필 두 개의 최초 조회, 규칙 승인, 한쪽 READ 회수, 프로필 폐기와 인증 저장소 재개방, HTTP 서버 재시작 |

종료 테스트는 HTTP와 참조 호출자, MCP Inspector와 MCPorter를 통해 합성 규칙을 읽고 각 조회 구간 전후에 SQLite 정본 전체의 논리 덤프를 비교한다. 승인과 권한 변경은 비교 구간 밖에서 실행한다. 자동 압축 알림은 호스트가 직접 연결해야 한다. 외부 제품의 모델 행동과 실제 사용자 화면은 이 검수에서 다루지 않는다.
