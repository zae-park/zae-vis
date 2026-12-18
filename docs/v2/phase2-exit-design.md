# P2-09 · Phase 2 통합 및 종료 기준 설계 검토안

[백로그](phase2-backlog.md)의 P2-01–08을 한 사용자 흐름에서 검증한다. [P2-08 재검수](../handoff/reviews/P2-08-1fd2021.md) 이후의 제안이며 아직 실행 결과는 없다.

## 설계 판단

기존 단위별 테스트에는 정정, 활성화, 복구 검사가 각각 있다. 남은 질문은 같은 저장소에서 철회와 실패가 발생하고 프로세스가 재시작된 뒤에도 어떤 기록과 권한이 유효한가이다. 제품 API나 DB 스키마를 확장할 필요는 없다.

[수동 승인](adr/0014-knowledge-lifecycle.md)과 [신규 타입 ADD](adr/0016-atomic-additive-concept-activation.md)는 별개다. 기존 Fact를 새 타입으로 옮기면 지원 범위를 벗어난다. 동일 workspace에서 같은 유효 근거를 참조하되 별도 제안과 USER 승인을 사용한다. [모델 후보](adr/0018-llm-extraction-evaluation.md)는 읽기 전용이다.

## 제안하는 실행 순서

1. **정상 경로.** backend/tests/test_phase2_integration.py에 임시 SQLite와 관리 파일을 갖춘 합성 환경을 만든다. Phase 1의 실제 HTTP 서버와 인증 도우미를 재사용한다. USER, 제한된 AGENT, 다른 workspace를 두고 원본 A와 정정 원본 B를 등록한다. 모델 미리보기 전후 정본·제안·명령 수가 같아야 한다. 수동 전체 배치 제출과 USER 승인 후 B로 명시적 정정을 수행한다. 이전 Revision과 검토 이력, 현재 값, valid-time 조회를 함께 비교한다.
2. **차단 경로.** 독립 fixture에서 중복, 상충, 자연어 보류, 결재 직전 A 철회, READ 회수, 다른 scope, 오래된 revision을 각각 재현한다. 예상 사유와 저장 상태를 대조한다. 철회 자체의 기록과 거부된 후속 명령의 영향을 구분한다. 실제 Chromium에서 지연 응답이 범위 변경 후 화면에 돌아오지 않는지 기존 검사를 재실행한다.
3. **활성화와 복구.** 유효한 B로 신규 타입의 영향 분석, 계획 등록, 실행 승인, 적용을 분리한다. 대상 0건을 확인한다. 모호한 매핑·이미 존재하는 대상·변경된 plan hash·오래된 Registry revision은 활성 포인터를 바꿀 수 없다. 서비스 계층에서 적용 도중 실패를 주입하고 트랜잭션 전후 포인터·실행 이력·Receipt·Audit·Outbox를 대조한다. 정상 재시도와 동일 키 재전송 뒤 활성화 효과는 한 번이어야 한다.
4. **재기동과 격리 복원.** 성공 직후 새 연결과 새 서버에서 같은 정본을 조회한다. 별도 빈 경로로 백업을 복원하고 Registry 멤버십·포인터, 정정 이력, 근거 해시와 명령 관계를 비교한다. 복원본에는 별도 테스트 권한을 부여한다. 손상된 사본은 거부하고 원본 보존을 확인한다. 운영 데이터는 사용하지 않는다.

## I01–I12 재검증 계획

[Phase 1 판정](phase1-exit.md)을 출발점으로 한다. 아래 파일은 backend/tests 기준 기존 근거다. 종료 보고서에는 실행한 테스트 함수, 구현 SHA, 관찰 결과와 잔여 제한을 항목별로 남긴다.

| 항목 | 기존 근거 | 추가 확인 또는 유지할 제한 |
|---|---|---|
| I01 범위 | test_http_api.py | 다른 workspace의 근거·후보·계획 접근 차단 |
| I02 불변성 | test_evidence_repository.py | 정정·복원 후 과거 Revision과 원본 해시 보존 |
| I03 오래된 쓰기 | test_lifecycle.py | 정정과 활성화 각각의 revision 경쟁에서 단일 성공 |
| I04 원자성 | test_activation.py | 강제 실패 후 부분 정본·포인터·성공 기록 없음 |
| I05 멱등성 | test_command_service.py | 동일 키 재전송과 변경 payload 충돌 구분 |
| I06 접근 회수 | test_llm_preview.py | 재조회 차단과 화면 잔존 확인. Purge와 이미 전달된 사본 회수는 미검증 |
| I07 Task 직접 조회 | test_phase1_integration.py | 검색 없는 재기동 조회 회귀 유지 |
| I08 승격 제한 | test_validation.py | 보류·반려·철회가 승인이나 완료로 이어지지 않음 |
| I09 문서 내 지시 | test_llm_provider.py | 도구 실행·외부 전송·승인 권한 획득 없음 |
| I10 재구성 | test_backup_restore.py | 정본 재조회와 복원 검증. 영속 검색·Graph 재구성은 미검증 |
| I11 의미 변경 승인 | test_activation_corrections.py | ADD에 한해 현재 USER 권한·계획·revision 결합 확인 |
| I12 재분류 보호 | test_activation.py | 대상이 있으면 적용 차단. 실제 재분류·변환은 미검증 |

## 종료 판정 제안

- 결과는 docs/v2/phase2-exit.md에 기록한다. 전체 locked Python 3.12·3.13, Ruff, Pyright, wheel, Chromium, 서버 회귀 및 구현 SHA의 두 CI를 대조한다. OS별 미실행과 건너뛴 작업을 구분한다. 합성 자료만 사용하고 원문과 자격 증명을 산출물에서 제외한다.
- 승인 우회, 정보 노출, 중복 효과, 부분 적용, 복원 불일치는 FAIL이다. 필수 시나리오나 동일 SHA CI 근거가 없으면 BLOCKED다. 성공한 단위 테스트 수만으로 통합 판정을 대체하지 않는다.
- I06·I10·I12의 미지원 범위는 부분 검증으로 명시하고 I11은 ADD 범위만 판단한다. 잔여 제한의 수용 여부를 종료 검토에서 결정한다. Purge, 운영 인증·Grant, Restore Epoch, 외부 모델 연동과 다음 Phase는 별도 결정이다.
