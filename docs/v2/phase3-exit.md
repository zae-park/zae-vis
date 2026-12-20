# Phase 3 · 로컬 에이전트 접근 종료 검증

[계획과 통과 기준](phase3-design.md) · [검증 제품과 경로](capabilities.md) · [권한](adr/0021-agent-grants.md) · [운영과 전송](adr/0022-agent-results.md)

이번 검증의 대상은 같은 컴퓨터의 관리형 프로필을 통한 정본 조회와 제안이다. 활성화된 지식 변경은 USER 결정 경로를 거친다. 합성 자료만 사용했다. 테스트 파일은 [backend/tests](../../backend/tests/) 기준이다. 전체 건수와 실제 CI는 별도 개발 인계와 검수 문서에 기록한다.

## 통합 시나리오

1. test_agent_interop.py는 MCP Inspector CLI 2.20.0과 MCPorter 0.18.0을 독립 프로필로 구동한다. 두 제품이 같은 최신·과거 Revision과 근거를 읽고 제안한다. 서로 다른 영수증과 동일 제출 재시도, 키 충돌과 승인 거부, 한쪽 회수 이후의 격리를 비교한다.
2. test_phase3_exit.py는 서버의 성공 헤더를 받은 후 응답 본문을 읽지 않고 닫는다. 서버를 다시 시작하고 키를 교체한 뒤 새 키로 원래 영수증을 확인한다. 문서 속 승인 지시는 문자열로 보존된다. USER 승인 전에는 정본이 없으며 승인 후에도 근거 검증을 임의로 승격하지 않는다. READ를 회수하면 본문을 읽지 못하며 PROPOSE까지 회수하면 영수증 조회도 차단된다.
3. test_connections.py와 browser/connections.cjs는 실제 Chromium에서 관리자 인증, 권한·만료 표시, 회수, 키 교체·폐기, 새 발급, 설정 생성 및 지연 응답 폐기를 검증한다. test_manual_package.py는 수동 적용 후 제안과 검토 경계를 비교한다.

## 불변 조건 대조

| 조건 | 근거 | 관찰 범위 |
|---|---|---|
| I01 범위 | test_agent_access.py, test_manual_package.py | 타 프로젝트, 숨은 상위 Event와 중첩 계보를 차단한다. |
| I02 불변성 | test_agent_interop.py, test_evidence_repository.py | 최신과 과거를 구분하고 기존 Revision과 근거를 보존한다. |
| I03 오래된 쓰기 | test_agent_identity.py, test_activation_corrections.py | 동일 세대의 경쟁 교체는 최대 한 건이다. 기존 승인 계획의 변경 검사도 유지한다. |
| I04 원자성 | test_agent_identity.py, test_manual_package.py | 쓰기 실패 시 효과·영수증 롤백 및 저장 중단 후 활성 세대 구분을 확인한다. 전원 장애와 백업 복원 간 세대 결합은 제외한다. |
| I05 멱등성 | test_agent_contract.py, test_phase3_exit.py | 표기 차이, 응답 유실, 키 교체 후 같은 명령 영수증, 내용 변경 충돌을 구분한다. |
| I06 회수 | test_agent_access.py, test_connections.py | 쓰기 대기 중 회수·읽기 중 만료·화면 전환을 확인한다. 이미 전달된 사본 회수와 Purge는 제외한다. |
| I07 Task | test_agent_result.py, test_phase1_integration.py | 검색 없이 정확한 Task 범위를 직접 조회한다. |
| I08 승격 | test_phase3_exit.py, test_validation.py | 생성은 보류 제안으로 제한하고 AGENT의 승인을 허용하지 않는다. |
| I09 문서 내 지시 | test_phase3_exit.py, test_agent_mcp.py | 내용 속 JSON은 데이터로 유지한다. 파일·셸 도구는 제공하지 않는다. 외부 모델의 판단 품질은 측정하지 않았다. |
| I10 재구성 | test_backup_restore.py, test_phase2_integration.py | 기존 정본 복원·재기동 검증 범위를 유지한다. 영속 검색·Graph 재구성과 별도 등록부 복원은 미검증이다. |
| I11 의미 변경 | test_agent_access.py, test_activation.py | 에이전트는 적용 명령을 호출할 수 없다. 기존 USER 승인 기반 ADD 검증 범위만 유지한다. |
| I12 재분류 | test_activation_corrections.py, test_phase2_integration.py | 기존 재분류 대상이 있는 변경을 차단한다. 자동 변환은 제공하지 않는다. |

## 지원 한계

- 관리형 발급은 소유자 전용 POSIX 저장소에 한정한다. Windows 앱 빌드 성공과 Windows 키 발급 가능 여부는 구분한다. 같은 OS 사용자의 임의 코드 실행을 격리하지 않는다.
- 두 실제 클라이언트의 검증은 로컬 stdio와 HTTP 경로다. Codex CLI와 Claude Code의 등록 근거, 데스크톱에서 구독 로그인을 확인하는 선택 기능은 [별도 기록](capabilities.md)을 따른다. 플랜 자격, 추가 요금, 실제 모델 호출 및 원격 OAuth는 검증하지 않았다.
- 재실행 시 P3_CLIENT_BIN과 Chromium 환경을 준비한다. 일반 CI에서 선택 실행이 빠진 경우 그 결과만으로 제품 호환을 확정하지 않는다. Phase 4와 배포는 별도 승인 대상이다.

[개발 인계](../handoff/results/P3-12-120bd29.md) · [P3-12 종료 검수 PASS](../handoff/reviews/P3-12-120bd29.md)
