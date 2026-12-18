# Phase 2 통합 검증 · [보완 재검수 PASS](../handoff/reviews/P2-09-dad58fe.md)

[P2-09 구현 2e9ad20cf37498e25c0bc943bbd8eca620d6440a](https://github.com/zae-park/zae-vis/commit/2e9ad20cf37498e25c0bc943bbd8eca620d6440a)의 개발 검증 기록이다. [개발 인계](../handoff/results/P2-09-2e9ad20.md)에 명령과 플랫폼별 제약을 기록했다.

Linux 로컬 Python 3.12·3.13 각각 193건, 별도 Chromium 8건과 서버 199건이 통과했다. 별도 검사는 전체 테스트와 중복된다. [python-v2](https://github.com/zae-park/zae-vis/actions/runs/50232034613)와 [ci](https://github.com/zae-park/zae-vis/actions/runs/50232034615)의 13개 작업이 성공했다. 배포 관련 3개는 건너뛰었다. Windows·macOS의 Chromium 검증은 포함하지 않는다.

## 권한 회수 보완

[첫 종합 검수](../handoff/reviews/P2-09-2e9ad20.md)의 R1·R2를 보완했다. [권한 회귀](../../backend/tests/test_review_access.py)에서 새 결정과 영수증 재전송을 구분한다. 기존 193건은 최초 구현의 실행 수다.

## 검증 경로

[설계 검토안](phase2-exit-design.md)과 [Phase 1 기준](phase1-exit.md)을 적용했다. 아래 A–C는 [backend/tests/test_phase2_integration.py](../../backend/tests/test_phase2_integration.py)의 독립된 합성 테스트다. 표의 다른 함수명은 backend/tests에서 함께 실행한 기존 회귀 테스트다.

- **A · test_phase2_runtime_exit_scenario** — 동일한 SQLite와 관리 파일로 HTTP 모델 미리보기, 수동 A 승인, 상충하는 B 정정, 중복 판정, B를 근거로 한 신규 타입의 독립 실행 승인, 장애·재시도, 서버 재기동과 격리 복원을 연결한다. USER 승인에 사용한 지식과 새 타입을 분리한다.
- **B · test_withdrawal_and_revoked_access** — 읽기만 가능한 AGENT, 다른 범위, 승인 직전 출처 철회, 반려, 자연어 보류, READ 회수 직후 API 재조회를 검사한다.
- **C · test_competing_corrections** — 같은 Revision 1에서 출발한 두 정정의 승인 요청을 동시에 시작한다. 하나만 성공하고 Revision 2가 승자의 출처와 일치해야 한다.

## I01–I12 관찰 결과

| 항목 | 검증 근거 | 관찰 및 한계 |
|---|---|---|
| I01 범위 | A, B, test_policy_before_call, test_hidden_decision | 별도 workspace USER가 지식과 계획을 조회할 수 없었다. 미인가 원본은 모델에 전달되지 않았다. 새 결정에서 접근 불가와 부재는 같은 범위 권한 아래 동일한 공개 오류를 반환했다. |
| I02 불변성 | A, test_knowledge_atomicity_metadata_and_immutable_history | 정정과 재기동 후 첫 Revision 및 검토 정보가 같았다. 격리 복원한 DB 전체 논리 내용과 원본 A·B 해시도 일치했다. |
| I03 오래된 쓰기 | C, test_review_http, test_additive_activation_requires_fresh_approval_and_atomic_cas | 정정 경쟁 결과는 승인 한 건과 충돌 한 건이었다. 활성화 경쟁에서도 한 번만 적용됐고 이전 Registry 계획은 거부됐다. |
| I04 원자성 | A, test_command_atomicity_and_actor_read_policy | 활성화 Outbox 기록 직전 오류를 주입했다. 포인터·실행·Receipt·Audit·Outbox를 포함한 전체 DB가 실패 전과 일치했다. |
| I05 멱등성 | A, test_serial_replay_recovery_hash_and_scope_isolation | 실패한 키로 재시도한 뒤 같은 명령을 재전송해 동일 Receipt를 받았다. 추가 쓰기가 없었고 변경된 요청은 충돌했다. |
| I06 회수 · 부분 | B, test_change_during_call, test_llm_browser, test_hidden_decision, test_inactive_source_is_still_readable | READ 회수 후 재조회와 새 승인·반려·작성자 철회가 차단됐다. 상위 출처와 대상 Revision의 근거 접근도 확인했다. 출처만 철회된 경우에는 반려와 작성자 철회를 허용한다. 호출 중 철회와 범위 전환 후 지연 응답도 확인했다. 이미 전달된 사본의 회수·Purge·모든 캐시 무효화는 미검증이다. |
| I07 Task 직접 조회 | test_phase1_runtime_exit_scenario | 검색 없이 재기동 후 현재 Task와 이력을 읽는 기존 통합 회귀를 유지했다. |
| I08 승격 방지 | A, B, test_latest_and_valid_time_with_structured_conflict | 미리보기는 쓰지 않았다. 자연어 후보는 보류됐고 철회 후 승인 실패 및 반려 뒤 정본이 없었다. 현재 값과 유효 시점 조회를 대조했다. |
| I09 문서 지시 | B, test_model_has_no_ambient_capabilities, test_gold | 제한 AGENT의 승인이 거부됐다. 문서 지시가 포함된 합성 입력과 도구 접근 제한을 오프라인에서 검사했다. 실제 모델 내성은 측정하지 않았다. |
| I10 재구성 · 부분 | A, test_restore_rejects_corruption_and_unsafe_paths | 새 실행기와 새 서버에서 현재 값·Registry·활성화 상태를 다시 읽었다. 손상된 사본 복원은 거부됐다. 영속 검색·Graph의 삭제 후 재생성은 미검증이다. |
| I11 의미 변경 · ADD 한정 | A, test_additive_activation_requires_fresh_approval_and_atomic_cas | 대상과 모호성이 없는 계획에서 변조 해시를 거부했다. 현재 사용자 권한과 실행 승인을 확인한 뒤 신규 타입만 활성화했다. |
| I12 재분류 · 부분 | test_impact_integrity_ambiguity_and_agent_review | 모호한 매핑은 승인되지 않았다. 기존 대상이 생기면 영향 측정이 바뀌어 이전 계획이 거부됐다. 실제 재분류·비호환 변환은 수행하지 않았다. |

## 복구와 데이터 보호

재기동은 같은 테스트 프로세스에서 새 실행기와 HTTP 서버를 여는 방식이다. 운영 프로세스 강제 종료나 전원 장애는 재현하지 않았다. 격리 복원본은 명령 실행기 자체가 거부되는 기존 계약을 우선했다. 설계안에서 제안한 복원본 권한 부여 대신 SQLite 읽기 전용 연결로 전체 논리 상태를 대조하고 격리 차단도 검사했다. 합성 자료만 사용했다.

## 종료 결정

I06·I10·I12의 잔여 범위와 I11의 ADD 제한을 후속 과제로 수용하고 사용자 승인에 따라 합성·로컬 범위에서 Phase 2를 종료했다. 운영 인증·Grant 관리, Purge, Restore Epoch와 외부 모델 전송 승인은 미해결 상태다. 운영 배포와 다음 Phase 구현은 이 기록으로 승인되지 않는다.

## 블로그 편집 인계

[Phase 2 블로그 인계 이슈 #10](https://github.com/zae-park/zae-park.github.io/issues/10)에 공개 근거, 합성 사례와 도식 사양을 등록했다. 근거는 Phase 2 종료 커밋 `1a6c8e28fd6bf32081135b13598612890a2c2338`에 고정했다. 본문 작성이나 게시를 의미하지 않는다.
