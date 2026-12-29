# ADR-0032 · 수집 입력, 승인과 처리 결과의 분리

[P6-01 지시](../../handoff/CURRENT.md) · [Phase 6 설계 C01–C10](../phase6-design.md#p6-01-구체-수용-기준-c01c10) · [관찰 경계](../agent-observation-boundary.md)

결정 범위는 비실행 내부 계약과 합성 시험이다. 기준 Runtime `51da42601cdf048ec588bca6261dfde168fe74db`, 설계 인계 `0f2ecef5f5ed508b8281d63a4c31a3c40b77f86f`, 지시 `dfd107a68795e6a48118c861b8380a3db957bab8` 사이 backend diff는 비어 있다. 아래 경로는 backend/src/zaevis 기준이다.

## C01 · 실제 구현 대조

| 경계 | 기준 구현과 결정 |
|---|---|
| 원본과 식별 | domain/evidence.py의 Event, SourceRef, ArtifactVersion과 infrastructure/evidence.py의 SQLiteEvidenceRepository.ingest_event는 workspace_id, source_instance, external_id를 대조한다. 프로젝트가 다르면 거부하고 같은 ID의 payload_hash가 바뀌면 EventConflict를 낸다. 메타데이터 변경은 이 비교만으로 잡히지 않으므로 별도의 정규화 입력 해시도 비교한다. |
| 시각과 생성자 | application/commands.py의 CommandService.ingest_event는 legacy: 및 package:를 예약하고 서버가 ID와 recorded_at을 설정한다. Event.occurred_at은 시간대가 있는 값이 필수다. unknown을 서버 시각으로 채우지 않는다. 다음 설계에서 수신 관찰 Event와 원본의 nullable 보고 시각을 분리하고 collector: 예약 및 사칭 거절을 먼저 확정한다. 현재는 예약하지 않았다. |
| 파일 | infrastructure/managed_files.py의 checked_path, open_relative, ManagedFiles.publish는 관리 경로, 임시 파일, 크기·digest, fsync, hard link와 기존 내용 대조를 제공한다. 도메인 트랜잭션의 rollback은 파일 공개를 되돌리지 않는다. 임의 path/URL을 계약에 넣지 않으며 미승인 본문을 publish하지 않는다. |
| 권한 | domain/core.py의 ActorKind, Action, Grant, authorize와 interfaces/local_auth.py의 LocalIdentities, interfaces/agent_identity.py의 AgentIdentities.task_access를 대조했다. 현재 일반 WRITE와 PROPOSE, IMPORT_LEGACY, IMPORT_PACKAGE, TaskAction은 intake 승인 권한을 표현하지 않는다. USER 세대 및 Grant revision은 새 신뢰 입력이 필요하다. |
| 명령 | domain/command.py의 canonical_hash, CommandEnvelope, Receipt와 infrastructure/command.py의 _permit, _lookup, _record, SQLiteCommandExecutor.execute를 기준으로 한다. CommandService.ingest_event, create_artifact, append_artifact 개별 호출은 한 묶음의 원자성을 제공하지 않는다. 별도 명령과 동일 트랜잭션 안의 저장소 호출이 필요하다. SQLiteOutbox.claim의 delivery 임대는 수집 Job 임대가 아니다. |
| 현재 근거 | infrastructure/current_evidence.py의 observation_range, check_bytes, verify, observe_version은 whole/bytes, 전체 파일·조상·권한을 검사한다. 시간 구간과 외부 digest만으로 SourceRef를 발급할 수 없다. infrastructure/knowledge.py의 current_revision은 과거 보고와 현재 효력을 구분한다. |
| P1·복구 | infrastructure/legacy_import.py의 LegacyImportService.dry_run/apply 및 manual_package.py의 ManualPackageService는 별도 형식·권한을 유지한다. backup.py의 BackupService.backup/restore, _inspect, _verify_schema와 settings.py의 require_runtime_database, _exclude_snapshot이 등록과 복원 격리 경계다. |
| P2·P4 | ports/extraction.py의 ExtractionPort, application/extraction.py의 ExtractionService, application/validation.py의 ValidationService, ports/llm.py의 Provider와 infrastructure/llm_preview.py의 OfflineFixture, preview_model은 검토 후보 경로다. application/context.py의 ContextPackage와 interfaces/context_access.py의 read_context는 기존 승인·현재 근거 규칙을 적용한다. |
| P5 공개 경로 | interfaces/agent_contract.py의 parse_request, operation_names, agent_wire_v12.py의 parse/validate, agent_result_v12.py의 Capabilities, AgentAccess, agent_cli.py의 send, agent_mcp.py의 Server에 연산을 추가하지 않는다. Agent 1.0/1.1/1.2와 새 내부 버전은 독립적이다. |
| 작업과 UI | domain/task_access.py의 Permissions.require, interfaces/task_adapter_v12.py의 TaskAdapter, handoff_v12.py의 Handoffs, task_recovery.py의 TaskRecovery, task_operations.py의 install_operations, tasks_ui와 connections_ui는 그대로다. task_ref는 외부 제출자의 참고 UUID다. 연결 시 조상 READ·현재 task 권한과 별도 명령이 필요하다. |

## C02–C04 · 수집과 승인

[collector.py](../../../backend/src/zaevis/ports/collector.py)의 Collector는 capabilities, inspect, plan, materialize, normalize, checkpoint 시그니처만 제공한다. collector.v1의 Envelope와 Item은 외부 자료, Stage·Principal·Current는 서버의 신뢰 경계, Plan은 본문 없는 검토안, Approval은 별도 동의, Material은 정규화한 참조다. 어느 타입도 인증 수단이 아니다. 실제 parser 및 writer가 없으므로 이 단계에서 사용자 JSON을 포트에 직접 연결하지 않는다. 버전·추가 필드·잘못된 타입을 거절하고 중첩 값을 다시 검증한다. 외부 바이트 수·중복 JSON 키·깊이 제한은 향후 파서가 타입 생성 전에 검사한다.

| 주체 | 최소 조건과 제한 |
|---|---|
| 제출자 | 정확한 workspace/project, 현재 세대·Grant 판·조상 READ와 submit. Agent는 agent-submit 또는 observation만 허용한다. 외부 role=user도 서비스 계정이 아니다. |
| 검토 USER | 같은 범위의 read, approve, retention과 별도 동의가 필요하다. cancel은 같은 검토자에게 추가 권한을 요구한다. 결과는 현재 확인된 검토자의 범위에서만 보인다. |
| 내부 worker | 운영 DB에서만 원 승인·제출자·검토자·현재 정책·원본 효력·만료를 재확인한다. job, plan hash, worker, fence, until이 일치해야 한다. 외부 프로필에서 임대를 제출할 수 없다. |

계약의 입력 상한은 64개, 개별 문자열 65,536자, 총 UTF-8 본문 1 MiB다. 전체 원문과 선택 구간의 digest를 따로 대조한다. bytes는 UTF-8 경계에 맞는 반열린 구간이다. 미리보기는 객체 비교만 수행한다. 알려진 합성 비밀 패턴을 거부하지만 탐지 완전성은 보장하지 않는다. 실제 입력 전 별도의 비밀 검사·삭제·명시 선택이 필요하다. Pydantic 오류 객체와 model_dump에는 원문이 남을 수 있으므로 로그나 응답에 전달하지 않는다. 운영 오류는 Code 또는 UNAVAILABLE로 축약한다.

- 서버가 확정할 producer namespace는 product와 등록된 source_instance로 분리한다. Envelope.identity는 대화, 외부 ID 또는 구조·내용·선택 해시, source_version을 포함한다. 외부 ID와 fallback은 별도 태그로 분리한다. 이후 producer 등록 없이는 입력의 source_instance를 신뢰하지 않는다.
- canonical_hash에 JSON 모드 덤프를 넣는다. 필드 순서는 정렬하고 배열 순서는 유지한다. 원문을 유니코드 정규화하지 않는다. Plan.item_key는 target, 제출자·검토자 ID, 항목 식별자, 계보 포함 항목 digest, 선택 digest, assurance, 처리 버전, 보존과 정책·정제 판을 결합한다. 선택 index와 분류는 효과 비교에서만 제외한다. 전체 승인 해시는 순서와 분류까지 고정한다. 동일 외부 ID·버전에서 내용·구조가 달라지면 conflict다. 다른 범위는 비교 전에 거부한다.
- Stage의 UUID4는 일시적 내부 선택 식별자다. 서버 발행·접근 제한·일회성 소비는 아직 없다. 최대 1시간 안에서 승인 유효기간을 제한한다. 승인 대상에는 submitter, reviewer, 정확한 target, 입력 해시, 선택·제외, 보존, 정책 판, 예산이 포함된다. 네트워크와 비용은 0으로 고정했다. 현재 정책 또는 권한이 변하면 기존 승인을 사용하지 않는다.
- replay_key는 actor, scope, operation, request key로 찾고 승인 plan hash를 따로 비교한다. 같은 요청이면 기존 영수증 조회만 허용하고 다른 계획이면 충돌이다. lookup은 반영 사실을 뜻하지 않는다. 결과 미확정은 차단하고 원 키로 조회한다.

- compare_item의 replay는 기존 효과 조회 후보일 뿐이다. 서버는 원 명령·계획과 영수증의 연결 및 현재 유효성을 독립 조회해 check_next의 confirmed에 신규 결과 순서대로 제공한다. 제안자 입력에서 복사하지 않는다. duplicate는 다른 작업·명령·계획의 동일 효과 collect 영수증만 replayed로 참조한다. 신규 collect 및 명시적 USER 제외는 이번 작업·명령·계획의 collect 또는 skip이 필요하다. UUID 단독 및 배치 내 재사용은 거절한다.
- counts는 committed/replayed/skipped/failed/pending을 분리한다. 전부 영수증으로 해결하면 신규 반영 0건이어도 succeeded, 해결과 실패가 섞이고 대기가 없으면 partial이 가능하다. missing/unsupported/conflict에는 성공 영수증을 붙일 수 없다.

## C05 · 장애와 저장 결정안

[collector_job.py](../../../backend/src/zaevis/ports/collector_job.py)의 Job.check_next는 두 스냅샷을 비교한다. 비영속 선택 후 preview-ready → approved → queued → running 순서다. 성공과 부분 성공, 차단, 취소는 종료 상태다. 일시 오류만 최대 5회, 1·2·4·8·16초와 최대 1초 jitter 후 다시 대기할 수 있다. 재개 시 fence가 증가한다. cursor는 committed, replayed 또는 USER가 제외 승인하고 skip 영수증이 있는 연속 prefix 길이다. 실패 뒤의 성공은 표시하며 취소로 삭제하지 않는다. 미확정은 일반 재시도와 분리한다. 실제 영수증의 존재, 시계, worker 신원과 CAS는 향후 서버가 검증한다.

- SQL 변경 없음. infrastructure/sqlite.py의 MIGRATIONS v1–11 순서대로 (version, checksum) 목록에 canonical_hash를 적용한 기준값은 `a9415953ecaead58717a38faf084b136ac1cc17b362f4ee82ac1cdd8d08677b5`이다.
- 제안 단계에서 수신 Event와 원본 시각의 분리, 원자적 명령으로 충분한지 P6-02가 먼저 판단한다. 내구성 Job·항목별 효과·동의 및 보존 판·cursor·임대·재시도에는 별도 저장이 필요하다. 첫 신규 migration 후보는 v12다. 기존 v1–11은 고치지 않는다. job과 item 효과에 범위별 unique key, receipt 참조, fence CAS 및 처리 버전을 두고 원문·임시 토큰·오류 전문은 제외한다. 미리보기만으로 행을 만들지 않는다.
- Job.reconcile은 운영 서버 전용 교체안이다. 만료 시각부터 원 임대와 전체 스냅샷 해시를 대조하고 Current.authorize를 다시 거친다. 기존 영수증과 영구 실패를 유지하며 미결 항목마다 순서대로 found(동일 검증), absent(미실행 확정), uncertain(조회 불능 포함)을 요구한다. 하나라도 불확실하면 blocked다. 미실행만 기존 backoff 후 재개하며 한도 소진 또는 승인 만료 시각 이상이면 차단한다. queued에서 재시도 횟수, 다음 claim에서 fence를 하나씩 올린다.
- 후속 운영 구현에서는 이전 worker 쓰기를 차단한 동일 트랜잭션 안에서 원 명령과 항목별 효과를 조회하고 권한과 시각을 재확인한다. running·임대·fence·전체 예상 스냅샷 CAS로 한 회수만 반영하고 패자는 폐기 후 다시 읽는다. 단순 조회 누락은 미실행 증명이 아니다. 순수 함수는 동시성 제어나 증명 발급을 수행하지 않는다.
- 재시작은 등록된 운영 역할에서 승인된 항목만 재검사한다. 임대 만료 시 영수증부터 조정하고 확인할 수 없는 상태는 차단한다. 복원본의 실행과 Outbox 전달은 금지한다. Restore Epoch는 미구현이다. 백업은 승인된 내구 상태와 그 참조만 포함하도록 스키마·계보 검사를 갱신해야 한다.
- 미승인 staging은 검색·백업·Outbox에서 격리하고 거절·만료·회수 시 정리한다. 이미 성공한 원본은 취소로 삭제하지 않는다. 파일 공개 뒤 DB 실패로 남은 객체는 다른 참조·진행 중인 쓰기·백업을 확인하기 전 삭제하지 않는다. 즉시 purge를 보장하지 않는다.

## C06–C08 · 형식, 전사와 지식 검토

[transcription.py](../../../backend/src/zaevis/ports/transcription.py)의 stt.v1은 승인된 원본 버전과 digest, 범위, plan hash, 언어·모델·processor 판 및 시간·비용 상한을 결합한다. foreground 입력은 마이크 허용과 참가자 동의, 사용자 검토가 필요하다. 선택 오디오와 직접 녹음을 분리한다. WAV PCM은 합성 계약의 라벨이다. 구간은 밀리초 단위 [start, end) 메타데이터다. 미확인 화자와 confidence는 null이며 검증 상태로 승격하지 않는다. 원본을 검토 뒤 폐기하기로 한 출력은 report-only다. 보존 시에도 파생 자료는 미검증이다. 실제 어댑터는 별도 동의 후 OS·장치·권한 거부·중단, 코덱·해제 크기, 모델 라이선스·메모리·지연·비용·전송 대상과 품질을 측정해야 한다.

| 입력 | 계약 상태 / 시험 경계 |
|---|---|
| manual v1 portable-json, markdown, txt | 합성 값만 검증. format_version 1과 MIME을 일치시킨다. 실제 파일·본문 파싱은 열지 않았다. |
| 대화와 메모리·규칙·요약 | 외부 role·버전·발화자, 분기 내 순서, 앞선 부모 참조와 unknown 시각을 보존한다. 첨부 누락은 missing으로 표시한다. 출처 없는 요약은 보고 전용이다. 파생 자료는 원본 digest·locator가 필요하며 직접 검증을 주장하지 않는다. |
| ChatGPT, Claude/Claude Code, Codex, Cursor | 제품별 export 버전과 플랫폼 미검증. candidate 또는 unsupported로 남겨 둔다. 해당 형식을 자동 탐지하지 않는다. 향후 대체 입력은 사용자가 선택한 공통 형식이다. |
| 도구 결과와 외부 관찰 | 도구·버전이 필요한 비신뢰 입력이다. 브라우저 실행, 계정 접근, 세션 수집 또는 화면 제어가 없다. |
| STT | 결정론적 합성 구간만 시험한다. 실제 녹음·전사·모델 설치·외부 호출은 지원하지 않는다. |

입력의 완료 선언과 명령문은 자료로만 다룬다. 정제 자료나 요약은 원문을 복원하지 않는다. P2 추출 이후에도 검증·충돌·근거 철회·신뢰도를 분리하고 CommandService.submit_knowledge와 review_knowledge의 권한과 판 일치를 요구한다. drift와 질문은 향후 허용된 범위의 진단·읽기와 근거 부족 응답까지만 허용한다. 지식·Grant·규칙·Task 완료·lease·Context를 포트가 직접 바꾸지 않는다.

## C09–C10 · 검증과 다음 검수

[합성 계약 시험](../../../backend/tests/test_collector_contract.py)은 manual 3종, 잘못된 버전·권한 필드와 비밀 표식, UTF-8 경계, 분기·요약·첨부, 권한·정책·원본 변경, 동일 ID 충돌, 두 항목의 모든 완료 순서, 취소·skip·재시작·만료·retry·미확정·다른 임대, 합성 STT 동의·출처·예산·구간과 제품별 미지원 상태를 다룬다.

단계별 Legacy 조건부 정책은 제안으로 유지한다. 기준 SHA와 구현 SHA의 전체 경로 diff를 먼저 분류하고 server, app, 공유 설정·빌드·lock·공개 인터페이스 영향이 있거나 판정이 불명확하면 관련 CI를 필수로 본다. 독립 승인 전에는 예외를 적용하지 않는다. 현재 두 workflow와 보호 정책을 유지하고 최종 main 배포 전 전체 필수 CI를 요구한다. 실패·취소·미실행을 통과로 바꾸지 않는다.

독립 검수 후 P6-02 설계에서 producer 사칭·중복 JSON·상한·경로 이탈, 동의 후 입력 교체, Grant 회수와 DB 잠금 경합, 동시 동일 키, 파일 공개 직전·직후 중단, DB commit 전후 응답 유실, 다른 범위 존재 은닉, 백업 중 고아 정리, 복원본 실행 금지와 원자적 Receipt/Audit/Outbox를 각각 검증 계획에 넣는다. 실제 권한·보존·스키마를 확정하기 전 실행 경로를 열지 않는다.
