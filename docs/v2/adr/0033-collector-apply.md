# ADR-0033 · 단일 선택 자료의 내부 수집과 SQLite v12

[P6-02 설계 D01–D12](../phase6-p6-02-design.md)와 [ADR-0032](0032-collector-contract.md)를 따른다. 기준 dev b98d1ce, 런타임 12d9487. 내부 구현, 독립 검수 대기.

## 저장 경계

- D01. domain/command.py에서 CollectorOperation을 공개 Operation과 분리했다. infrastructure/command.py의 일반 execute와 _permit은 기존 타입 검사로 이를 거절한다. application/commands.py의 ingest_event는 양끝 공백과 대소문자를 정규화한 collector:를 예약한다. 일반 명령은 같은 범위의 별도 비보호 Event 없이 collector의 관리 파일을 digest만으로 재등록할 수 없다. 기존 legacy와 package는 자체 namespace를 사용한다. HTTP, CLI, MCP, Agent와 UI를 연결하지 않았다.
- D02. infrastructure/sqlite.py가 collector_schema.py의 다섯 STRICT 테이블을 v12로 설치한다. v1–11의 (버전, checksum) 목록 해시는 a9415953ecaead58717a38faf084b136ac1cc17b362f4ee82ac1cdd8d08677b5다. authority, policy, producer는 삭제·교체 금지와 revision CAS를 적용하고 effect와 apply_result는 추가만 허용한다. 제출자와 검토자는 같은 USER다. producer의 actor와 project는 불변이다. 보존 행은 자격 증명, stage token, 파일명, 본문을 포함하지 않는다.
- D03. collector_auth.Operator가 정책, 명시적 권리와 만료, 서버 발행 producer를 등록한다. 인증 어댑터는 신뢰된 동기식 Session을 다시 로드한다. 테스트는 credential 교체 시 갱신하는 불투명 epoch와 정렬된 Grant 및 Actor 스냅샷을 주입한다. workspace와 정확 project READ를 각각 요구한다. 미리보기는 Plan 생성에 필요한 submit/read/approve/retention 전부를 요구한다. 취소는 cancel, 과거 조회는 read를 따로 검사한다. 일반 WRITE/PROPOSE는 이 권리를 부여하지 않는다. LocalIdentities 외부 파일을 동기화하는 실제 로그인 연결은 없다.
- D04–05. collector_input.pick은 신뢰한 로컬 root의 단일 TXT/Markdown 이름만 POSIX no-follow로 연다. Windows 경로 열기는 거절한다. 선택 전후 크기와 변경 시각을 확인하고 경로를 다시 열지 않는다. Collector.prepare는 불변 bytes 한 건을 엄격한 UTF-8로 검사한다. 본문 1 MiB 및 65,536자, 선택 65,536 bytes 한도다. 긴 선택은 잘린 승인 대신 거절한다. 1 producer는 한 수동 자료의 계보다. 다른 자료는 운영자가 새 producer를 발급하며 새 판은 명시한 source_version으로 구별한다. 파일 경로와 외부 ID를 식별자로 쓰지 않는다.
- 한 Collector 인스턴스가 한 런타임의 RAM 레지스트리다. 16건과 주체별 4건, 건당 1 MiB로 입력 총량을 제한한다. TTL 한 시간, 진입 시 만료 정리, 접근 시 권한 검증, 종료 시 폐기다. 객체 메모리 총량과 OS swap 소거를 보장하지 않는다. 알려진 비밀 패턴 검사는 완전하지 않다. 승인에는 선택 본문 검토와 민감정보 검토 동의 모두 필요하다.
- D06–07. collector.Collector는 stage 잠금 뒤 BEGIN IMMEDIATE를 획득한다. prepare와 approve는 정본을 쓰지 않는다. apply는 인증과 기존 영수증을 대조하고 새 반영에만 승인과 현재 분류를 요구한다. approved plan hash와 항목 효과로 요청을 구분한다. 재시도는 원 명령 결과만 돌려주며 분류가 바뀐 미리보기는 새 승인이 필요하다. 수신과 반영 시각을 구분하며 외부 시각은 NULL이다.
- 신규 저장은 ManagedFiles.publish, 같은 연결의 SQLiteEvidenceRepository, command._record, effect, apply_result 순이다. effect의 apply_id FK만 지연하여 결과의 복합 FK를 연결한다. 커밋 전에 스키마, FK, 관계, 실제 파일과 권한을 다시 검사한다. 기존 효과의 중복과 명시적 제외는 각각 replayed와 skipped로 기록하며 둘 다 Outbox가 없다. 중복은 새 명령 영수증과 원 collect의 collector_job.Receipt를 함께 반환한다. 명령 자체 재시도에는 새 감사 행도 없다.
- D08–10. redacted와 report-only는 승인한 정제본 또는 보고만 저장한다. Event 보호 표시와 Version의 whole 계보를 따라 current_evidence 및 manual_package가 원본 사용을 거절한다. 외부 원본 digest는 보고값이다. 철회 후 현재 중복 반영은 막고 과거 영수증은 현재 권한에서 조회한다. backup._inspect는 v12부터 collector_history.check_history를 더해 receipt, 명령, 승인, 원 효과, 메타데이터, 보호 표시와 계보를 대조한다. 메타데이터 해시는 일관성 검사이며 임의 DB 재작성에 대한 서명이 아니다. v7–11 복구 검사는 기존 규칙을 사용한다.
- 파일과 DB는 물리적으로 별개다. 응답 유실은 정확한 프로젝트와 원 키의 receipt로 먼저 확인한다. 운영자는 objects의 digest와 Event 및 ArtifactVersion 참조를 읽기 전용으로 대조한다. 미참조 파일은 진행 중인 쓰기나 다른 범위, 백업에서 필요할 수 있어 삭제하지 않는다. GC, 전원 손실 내구성, 복원본 활성화, worker와 durable job은 제공하지 않는다.

## 재현

backend에서 uv run --locked pytest -q tests/test_collector_apply.py tests/test_collector_contract.py 를 실행한다. 신규 fixture는 임시 운영 DB와 합성 자료만 사용한다.

| 기준 | 대표 시험 |
|---|---|
| D01–03 | general_command, schema_owner_and_history_guards, access, rights, lock, same_digest_other_project 및 test_backup_restore의 v7–11 등록본 |
| D04–05 | invalid, ranges, picker, stage, quota_across_users, tampered_stage, lost_access_during_execution |
| D06–07 | atomic, duplicate, concurrent_sources, race, cancel_race, policy_and_producer_history |
| D08 | rollback, commit_failure, publish_failure, crash의 publish 전후 및 commit 전후 독립 프로세스 종료 |
| D09–10 | protected, withdraw, snapshot_during_publish, tamper, atomic과 crash의 복구본 및 비참조 파일 검사 |
| D11–12 | 전체 locked suite, Architecture, Legacy 영향과 정확 구현 SHA 결과는 별도 개발 인계에서 관리한다. |

독립 PASS 전 P6-03에 착수하지 않는다.
