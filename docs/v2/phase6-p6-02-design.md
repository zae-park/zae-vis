# P6-02 — 승인된 입력의 안전한 원자적 수집 (상세 설계)

2026-12-30 KST | **설계 확정 / 구현 착수 보류**. 기준 Runtime [12d9487](https://github.com/zae-park/zae-vis/commit/12d9487d09725aab1c09385356390adea2d686f7). [Phase 6 설계](phase6-design.md), [ADR-0032](adr/0032-collector-contract.md), [P6-01 독립 재검수](../handoff/reviews/P6-01-12d9487.md). P6-01 F01/F02 계약 보완 독립 검증 207개 통과, 필수 Python macOS 3.13 CI 미통과. 이 문서는 구현 가능한 명세이지 실행 허가가 아니다. 정확 SHA CI 성공과 P6-01 최종 PASS 및 CURRENT 승계 이전에 코드/SQL/공개 경로 변경 금지. 최신 dev runtime 차이가 생기면 설계와 기준 SHA를 다시 대조한다.

## 1. 목표와 단위 경계

사용자가 명시 선택한 UTF-8 텍스트 또는 TXT/Markdown 파일에서 승인한 내용만 수집한다. 새 정보는 **Event + Artifact + 불변 ArtifactVersion + 수집 결과 원장 + Command Receipt/Audit/Outbox**로 기록한다. 저장과 지식 승인, Task 상태는 별개다.

- P6-02는 실제 SQLite/관리 파일에서 내부 동기식 **1항목 prepare / approve / apply / receipt 조회 / staging 취소**를 구현한다. 단일 원자적 적용 단위에 집중한다. P6-01의 최대 64개 Envelope/Job 타입은 그대로 유지하고, P6-02에서 2개 이상 항목 요청은 UNSUPPORTED로 거절한다(조용한 누락 금지). P6-03에서 동일 내부 적용 경계를 재사용하여 다항목 job/queue/worker/cursor/retry/recovery를 연결한다.
- 사용자가 직접 선택한 TXT 및 Markdown의 전체/UTF-8 byte 반열린 범위만 지원. P6-02에서 서버가 내부 collector.v1 Envelope를 생성한다. 합성 normalized Item으로 검증하되 외부 portable JSON/export parser, provider별 형식, attachment 처리, Agent submit/observation, 등록 source 자동 poll은 P6-04/P6-07에서 개방한다.
- 오디오·녹음·STT는 P6-05~06, extraction/Proposal 자동 후보와 drift는 P6-08, Collection Center UI는 P6-09. 공개 HTTP/CLI/MCP/Agent capabilities/Flutter/웹 화면 변경 금지. 네트워크 0, 비용 0, 임의 경로·계정·세션 탐색 없음.
- P6-02는 내부 application service와 운영자만 구성 가능한 신뢰 권한 어댑터, 실제 저장 테스트까지만 지원한다. 일반 사용자 UI/Agent의 새 capability 활성화 또는 USER 권한 자동 부여는 주장하지 않는다.

## 2. 흐름 및 신뢰 경계

```mermaid
flowchart TD
  A["명시 선택한 텍스트 / TXT / Markdown"] --> S["일시 메모리 staging<br/>바이트·형식·비밀 검사"]
  S --> P["서버 Plan<br/>정확 Scope · 선택 범위 · 보존"]
  P --> U{"USER 명시 승인"}
  U -->|거절 / 만료| X["stage 폐기<br/>정본 변경 없음"]
  U -->|승인| L["현재 권한 재검사<br/>SQLite BEGIN IMMEDIATE"]
  L --> R{"원장·영수증 확인"}
  R -->|이미 처리| H["기존 결과 조회 / replay"]
  R -->|충돌 / 불확정| B["거절 또는 중단"]
  R -->|신규| F["승인된 바이트만<br/>관리 파일 publish"]
  F --> D["한 DB transaction<br/>Event + ArtifactVersion<br/>원장 + Receipt + Audit + Outbox"]
  D --> E["저장 결과 / 근거 참조"]
  E -. 후속 P6-08 .-> K["추출 후보 → USER Review → Knowledge"]
```

계획도. 파일은 DB와 동일한 물리 트랜잭션이 아니다. publish 뒤 DB rollback이면 비참조 orphan이 남을 수 있으나 조회/검색/백업에서는 존재하지 않아야 한다. 승인되지 않은 본문은 publish하지 않는다.

## 3. 기존 구현과 재사용/수정 계약

기준 SHA의 파일/심볼 대조(경로는 backend/src/zaevis 기준).

| 기존 구현 | P6-02 결정 |
|---|---|
| ports/collector.py: Envelope/Item, Plan.bind, Plan.item_key, Approval.check_current, Current.authorize | 입력/계획/동의 binding 그대로 사용. 서버가 Principal/Stage/Current를 생성. 외부 model_construct/model_copy로 검사를 우회하지 않도록 full validation. P6-01 계약 및 F01/F02 회귀 보존. |
| ports/collector_job.py: replay_key, compare_item, Receipt, Result | logical effect/command 분리. P6-02는 한 apply_id당 하나의 영수증. 실제 Job, 임대, reconcile 저장은 미구현. P6-03에서 영속 Job에 기존 결과 원장을 연결할 수 있어야 한다. |
| domain/core.py: Actor/Grant/Action/authorize, interfaces/local_auth.py: LocalIdentities | 기존 READ/조상 확인 사용. 기존 Actor에 generation 없고 local config는 reload 방식, P5 legacy grants는 별도이므로 collector 권한을 기존 WRITE/PROPOSE/IMPORT 또는 TaskAction에서 추론하지 않는다. §4 별도 내부 권한 어댑터 필수. |
| infrastructure/command.py: SQLiteCommandExecutor.execute/lookup, _permit/_lookup/_record, transaction, CommandSession | 기존 원자적 실행 경계 재사용. 새 내부 전용 collector.apply.v1 operation을 일반 execute/lookup의 WRITE fallback에 넣지 말고 명시 거절. collector 전용 wrapper에서 현재 권한·scope 검사 후 기존 _lookup/_record와 bound repositories를 공동 transaction에서 사용. receipt 기록 후 collector result binding을 같은 transaction에서 삽입하는 내부 hook/공통 함수 추가 가능. 별도 DB commit 또는 nested CommandService.ingest_event/create_artifact/append 호출 금지. |
| application/commands.py: CommandService.ingest_event | collector: prefix 예약. 일반 ingest 경로에서 대소문자 변형·앞뒤 공백으로 namespace 사칭 차단. legacy:/package: 기존 동작 보존. 기존 DB에 collector:가 있다면 신뢰된 producer/원장으로 입증되기 전 충돌 거절, 자동 소유권 편입 금지. |
| infrastructure/evidence.py: ingest_event, create_artifact, append_version, verify_current | 정확 Scope에서 동일 SQLite connection의 저장소 호출. Event의 기존 key는 payload_hash만 비교하므로 별도 identity/item_digest/effect 원장 필요. |
| infrastructure/managed_files.py: checked_path/open_relative/measure/ManagedFiles.publish | 이미 승인된 immutable bytes만 publish. 경로는 서버가 digest로 계산. 파일 선택은 신뢰된 local picker/adapter의 bounded handle 또는 지정된 root의 안전한 no-follow opener. Windows의 check→open 경합 주의, 안전 handle 확인 불가 시 해당 경로 입력은 fail closed. |
| infrastructure/current_evidence.py: check_bytes/_verify/verify, infrastructure/manual_package.py: _protected_lineage | 저장한 바이트만 whole/bytes로 검증. redaction 표식이 있는 Event와 provenance Artifact는 현재 검증 경로에서 거절, 패키지 제외를 회귀 검증. 보고 전용 자료를 원본으로 검증하지 않음. |
| infrastructure/settings.py: require_runtime_database; infrastructure/backup.py: _inspect/_verify_schema/_relation_checks | 등록된 운영 DB만 사용, 복구본/백업 실행 차단. v12 원장 검증 추가, 기존 v7~11 백업 호환 유지. |
| P1 legacy import/manual package, P2 extraction/review, P4 Context, P5 Agent/Task | 기존 권한/형식/연산 비변경. collector는 raw evidence만 생산. source의 정정/철회, Knowledge/Task/Grant 수정은 기존 별도 승인 경로. |

## 4. 권한, producer, 정책 버전

정확 project Scope만 허용(collector.Target의 workspace/project 필수). workspace 단독/task Scope 금지. Task 참조는 P6-02에서 null만 허용; 자동 연결/완료 금지.

| 주체 | 허용 범위 | 금지 |
|---|---|---|
| 인증된 local USER 제출자 | workspace 및 정확 project READ, 명시 collector submit, 해당 producer 사용, 본인 stage | 다른 사람 stage/임의 source ID, 권한 승계 |
| 동일 USER 검토자(P6-02) | READ + submit + approve + retention, 해당 stage의 승인 및 apply. cancel은 별도 cancel 권한. receipt 조회는 현재 READ와 collector read 및 동일 원 reviewer | 승인 없는 apply, stale 권한·정책, 타 project 조회, 타인 승인. 두 USER 위임은 미구현 |
| AGENT / SYSTEM / worker | P6-02 신규 실행 없음 | 기존 WRITE/PROPOSE/Task/legacy 권한으로 stage/apply/조회/승인 불가 |
| 신뢰된 local 운영자 | 내부 collector 권한/producer/policy 초기 등록·회수. 기존 운영자와 동일 신뢰 경계, 명시 별도 구성 | 공개 endpoint, 일반 USER 또는 Agent가 권리 자체 부여 |

- 별도 내부 collector 권한 등록부(§7)와 현재 인증 USER의 기존 READ를 **교집합**으로 사용한다. 권한 등록은 명시적 운영자 초기화/갱신 또는 합성 테스트 어댑터로 한정. 일반 설정 API와 P5 Grant 목록은 변경하지 않는다. 생성자 actor UUID, 세대, grant revision, 표준화된 원 권한 snapshot 식별값, expiry/revoke, 정확 Scope, 권한 집합을 server-owned으로 유지. 초기 값 1은 운영자 발급이지 하드코딩 성공이 아니다. 인증 해석 불가/파일 오류/권한 source 불명확이면 fail closed.
- USER 인증은 실제 LocalIdentities의 credential/current snapshot을 읽는 내부 adapter 혹은 같은 보안 계약의 injected fixture. bearer/credential 원문이나 digest를 collector DB/로그/영수증에 넣지 않는다. credential 교체/권한 삭제·변경 시 기존 세대/권한 snapshot을 stale 처리하고 새 명시 구성/승인 요구. 권한 snapshot에는 순서 정규화와 expiry, revoked 및 kind 포함. 현재 권한은 prepare/approve/apply/receipt 각각, 적용은 SQLite write-lock 이후와 결과 공개 직전 재확인. collector 권한/producer/policy 변경과 apply는 같은 DB 잠금으로 선형화. 기존 LocalIdentities는 외부 파일 편집이므로 별도 잠금 없는 임의 편집과 원자적 선형화까지 보장한다고 주장하지 않는다. 바뀐 snapshot 감지 시 중단, 내부 동기화·검증 가능한 어댑터만 지원. 실제 외부 파일 권한 변경 경쟁을 원자적으로 보장해야 하는 공개 실행은 별도 gate에서 확정한다.
- producer registry는 UUID를 서버가 발급하고 workspace/project/owner actor, product(초기는 local-manual), active/revision에 고정. 다른 producer UUID, scope, product를 입력으로 지정하여 사칭 금지. 동일 producer의 원본 ID는 기존 선택을 다시 제출할 때 유지된다. 새 수동 소스의 최초 등록/발급은 명시 운영자 작업이며 prepare 중 DB 등록하지 않는다.
- 정책 및 redaction revision은 현재 DB 등록 스냅샷에서 로드, 허위 boolean/source_active/operational/now나 요청 제공 Principal을 신뢰하지 않는다. 엄격한 현재 시간의 만료 경계(now >= expiry는 거절), operational role, source 등록 활성 상태, 현재 input digest 검증. 접근 불가·타 scope·누락은 동일 UNAVAILABLE 형태, scope 확인 전 ID/hash/건수/경로 유출 금지.

## 5. 입력, staging, plan, approval

- P6-02 bounded stream: 읽기 전/중 바이트 제한 1,048,576 bytes, 단일 Item content 65,536 Unicode 문자, 0 byte 거부, UTF-8 strict 및 NUL 거부. 선택 범위는 UTF-8 문자 경계의 [start,end), digest 두 개(전체 accepted input과 selected bytes) 독립 검사. BOM/개행/Unicode normalization을 임의 변경하지 않는다. 파일 확장/명시 media type TXT·Markdown만, 바이너리·zip·PDF·audio·URL 미지원, Markdown은 절대 실행/render active HTML 하지 않음. raw portable JSON 미지원. P6-04에서 bytes/depth/중복 JSON key/NaN 등 parser 검사를 구현하되 이번 단계에는 parser를 노출하지 않고 거절 시험.
- 신뢰 local stream/선택 파일만 허용. 사용자 제공 절대/상대 경로 문자열, symlink/junction/special file/traversal, UNC/network, directory scan은 public request/Envelope에 없음. 안전한 선택 handle에서 한 번 읽은 bytes를 snapshot하여 이후 원본 경로를 다시 열지 않는다. 입력 변경 후 같은 plan으로 다른 bytes 저장 불가. 선택 변경은 stage/plan 재발급. 파일 읽기 경합·짧은 읽기·limit 초과 검사. 외부 파일 원문 선택/비승인 bytes 로그/DB/managed object 금지.
- staging은 **메모리 전용** bounded registry(최대 16 active stage/runtime, 총 16 MiB, subject별 최대 4; TTL 최대 1시간). restart 시 소실, 승인 전 DB/objects/backup/search/Outbox 생성 없음. token은 random UUID4, backend RAM에서 owner+scope+producer+input hash에 고정, token만으로 권한 부여 금지. approve/apply/cancel 및 purge 경쟁은 stage lock으로 직렬화, 잠금 순서 stage→DB 고정. 만료/취소/권한 회수는 접근 즉시 차단 및 cleanup, 종료/재시작으로 폐기. 보안 메모리 zeroization/OS swap의 완전한 삭제 보장 없음. 메타데이터만 반환하며 승인 확인용 선택 본문은 동일 USER에게 내부 read-only 제한 응답(최대 65,536 bytes, 더 크면 잘림 명시 및 전체 승인 요구 전 제한). 원문 길이/해시와 선택 범위 UI는 후속.
- known-secret heuristic(기존 screened의 token/password/API key/private key/agent credential 패턴 포함)을 전체 accepted input 및 저장할 바이트, 외부 label/metadata에 적용: 발견 시 전체 stage 거절 후 사용자가 외부에서 정제한 새 입력 제출. 탐지 완전성은 보장하지 않으므로 명시 민감정보 검토 동의 필수. 오류는 고정 INVALID/LIMIT/UNSUPPORTED/UNAVAILABLE/CONFLICT 등, 예외 객체/model_dump/repr/raw path/원문 출력 금지.
- prepare는 기존 원장을 read-only 조회한 뒤 collect/duplicate/conflict/excluded 분류. 서버 생성 Plan.bind, fingerprint, item_key 사용. 비교할 수 없는 history는 성공/duplicate로 처리하지 않는다. 승인 hash는 순서/분류/Scope/submitter+reviewer/retention/max bytes/processor/policy 및 redaction revision/원본·선택 hash를 포함. processor 초기 local-text-v1 같은 고정 서버 값. approve는 동일 인증 USER의 명시 consent와 plan_hash, request_key, 유효 기간에 고정. 승인 토큰/plan 원본은 RAM에만 두고 직접 apply 요청으로 새 Approval을 구성 못한다. 요청 key는 P6-01 Label(1~64) 준수. TTL 안에서만 실행, 승인·stage 소비는 DB commit 확인 이후. commit 불확정 시 재적용 전에 receipt 조회만 허용.

## 6. 적용/저장/영수증 및 원본 보존

### 6.1 새 명령

- 내부 `collector.apply.v1`과 별도 trusted collector executor 메서드. 입력은 reviewer 인증 컨텍스트, stage_handle 및 원 request_key/approved plan_hash. 일반 operation, 외부 ID, arbitrary storage_ref, 사용자 제공 receipt/result/Current/worker를 받지 않는다. canonical request hash는 승인 plan_hash + 고정 operation/version 및 선택 effect를 묶되 시간/랜덤 DB ID를 포함하지 않는다. 동일 request_key에 다른 plan/request hash는 CONFLICT.
- DB BEGIN IMMEDIATE 이후 운영 role/identity/READ/collector grant/producer/policy/expiry·plan/input 재검증 → prior receipt를 현재 권한에서 조회 → producer/identity/effect 현재 상태 및 분류 재대조. 미리보기 collect였는데 그 사이 타 명령이 commit하면 기존 동의의 분류가 바뀌었으므로 새 preview/승인 요구(자동 적용 금지), 원 key의 commit receipt가 있으면 원 결과 조회만 허용.
- 신규 collect: 승인된 bytes만 ManagedFiles.publish 및 size/digest 재검증 → Event, Artifact, ArtifactVersion 및 현재 source/lineage 검사(같은 connection) → 기존 _record로 Receipt/Audit/Outbox 기록 → 수집 원장/승인 결과 행 삽입 → COMMIT. 모든 DB 행은 하나의 transaction. 파일이 성공하지 않으면 DB commit 금지. 승인/file/registry 검사 실패, 강제 주입 또는 receipt/원장/outbox 실패 모두 전체 DB rollback. 동일 effect의 다른 승인 plan은 신규 효과가 아니라 독립 기존 영수증 검증을 통해 replay 또는 conflict. 동일 key의 동시 호출은 단일 commit; 후발자는 같은 receipt. DB 잠금 중 원 권한 회수/만료 재검증 포함. 예산은 실제 승인 bytes 한도를 넘기지 않는다.
- 별도 receipt 조회: stage/approval이 소실·만료되어도 이미 commit된 원 key는 현재 인증 owner/READ/collector read 및 정확 scope에서 조회 가능. 현재 권한이 사라지면 UNAVAILABLE. **과거 처리 사실**과 **현재 근거 효력**을 구분(철회 후 historical receipt를 숨기거나 신규 효과로 재생하지 않음). 신규 duplicate 적용은 참조 Event/Artifact/파일의 current validity 및 원 receipt+plan+effect를 모두 확인해야 한다. 손상/철회/미확정은 블록 또는 fresh review. 재실행 없이 결과 확인 가능. receipt를 추측한 UUID, 과거 원 결과의 payload나 임의 source ID는 받지 않는다.
- result ledger: collect의 CommandResult.target_id=Event ID, result_ref=ArtifactVersion ID, aggregate_id=Artifact ID. duplicate는 신규 command receipt에 Outcome.REPLAYED, 원 collect receipt 참조, 새 Event/Artifact/Outbox 없음. skip은 새 명시 USER 제외 receipt(collector result disposition=skipped), base Outcome.REPLAYED는 '정본 효과 0건'의 내부 호환 매핑으로만 사용; collector 화면/응답에서는 skipped와 replayed를 분리(신규 적용/원 collect 영수증 아님), Event/Artifact/Outbox 없음. 기존 _record/backup 관계 검사의 REPLAYED 규칙 유지. 같은 승인 key 자체의 재시도는 새 receipt/audit도 만들지 않음. all-excluded/duplicate 단일 항목은 정상 종료 가능. missing/unsupported/conflict는 성공 receipt 없음.
- P6-01 collector_job.Receipt는 raw core Receipt의 이름이 같지만 다른 타입이다. collect/skip의 job은 logical apply_id, command는 replay_key(plan,approval), plan_hash는 승인 plan_hash로 연결. duplicate 결과는 신뢰된 원 collect receipt를 별도 참조하며 현재 command receipt와 혼동 금지. P6-03에서 이 함수를 재사용할 것.

### 6.2 데이터 표현

- Event.source_instance = "collector:" + 등록 UUID(정규 형식). external_id는 서버 계산한 immutable Envelope.identity(item). Event.kind는 "collector.received.v1"; occurred_at과 recorded_at은 **수신 관찰/저장 시각**으로 표시(UNKNOWN 외부 시각을 수신 시각으로 바꾸지 않음). 외부 reported_at은 별도 nullable metadata(unknown flag), role/종류/출처 등 허용한 최소 metadata만 원장에 저장. P6-04에서 structured metadata/branch import 확장. Event.payload_ref/hash는 실제 승인된 bytes. ArtifactVersion은 media type text/plain 또는 text/markdown, 동일 승인 bytes에 대한 managed ref, provenance=(SourceRef("whole", actual_digest, event_id=event.id),). 외부 locator는 원장에 별도 기록하며 내부 whole/bytes 참조와 혼동하지 않음.
- original: 전체가 승인되면 전체, 부분 승인 시 **선택된 원본 구간만** 저장. 나머지 원문은 publish/복원하지 않음. 원장에 원본 전체 digest와 selection locator/selected digest 기록(전체 원본 보존/검증 주장 금지). 실제 보존된 바이트는 unverified. 기존 P2 USER Review 전에는 Knowledge verified로 표기하지 않는다.
- redacted: 사용자가 미리 정제한 derived bytes만 수집, 원본 digest/source_locator는 외부의 보고 메타데이터일 뿐 실제 원본 저장·검증을 보장하지 않음. report-only: 명시 보고/요약만 저장. 두 경우 Event.redaction에 고정 보호값을 넣고 ArtifactVersion에는 해당 Event provenance를 강제. current_evidence._verify가 redaction Event에서 거절하는 현재 경로와 Manual Package redaction 제외를 검증. P6-02는 이 자료를 원본 근거로 사용할 수 있게 우회하지 않는다. 보고 자료를 활용하는 후속 정책은 P6-08의 별도 설계. 다른 일반 경로에서 redaction 표시/lineage를 무력화할 수 있는지 확인하고 차단한다.
- 범위별 권한 장벽은 DB reference 조회 기반이며 content-addressed 물리 파일은 같을 수 있다. digest로 직접 읽기/존재 조회 금지. 동일 hash를 타 project가 정당하게 별도 저장해도 상대의 존재/ID/저장 여부를 노출하지 않음. 철회는 기존 source disposition; 취소나 보존 옵션 변경으로 이미 commit된 증거를 삭제하지 않음.

## 7. Migration v12 결정: 최소 영속 권한/producer/결과 원장

기존 command_receipt 하나는 item metadata, 원본/선택 hash, 신뢰 producer, 보존 정책, 원 collect와 replay/skip 관계를 모두 담지 못한다. 따라서 P6-02에서는 **새 v12 migration을 추가하는 것으로 설계 확정**(실제 SQL 작성은 착수 후). 기존 v1–11 SQL 및 checksum 변경 금지, 기준 checksum 목록 canonical_hash=a9415953ecaead58717a38faf084b136ac1cc17b362f4ee82ac1cdd8d08677b5.

| 논리 테이블(명칭 고정안) | 필수 컬럼/불변식 |
|---|---|
| collector_authority | workspace/project/actor, generation, grants_revision, explicit rights bitset/strict flags, active/expiry, 별도 인증 snapshot 식별값(비밀/credential digest 아님). 정확 scope composite PK, project FK, revision CAS, 명시 변경은 monotonic, 비활성 상태도 보존. |
| collector_producer | producer UUID PK, workspace/project, owner actor, product, revision, active; scope/owner 불변. 권한/producer lifecycle은 운영자만 접근. 다른 scope에서 동일 UUID 사칭 불가. |
| collector_policy | project exact key, policy_revision, redaction_revision, 정책 식별값, monotonic CAS; 기본 deny, 명시 운영자 설정. |
| collector_effect | effect_key PK, workspace/project/producer, item_identity, item_digest, input/selected_digest, selection locator, processor, retention, assurance, source_version/허용 reported timestamp metadata, submitter/reviewer, policy revisions, Event/Artifact/Version FK, origin apply ID/receipt ID. UNIQUE(producer, item_identity), exact scope FK/checks; immutable. 같은 identity의 다른 item/hash/selection/effect는 CONFLICT, 다른 원본 ID/version은 새 명시 입력. |
| collector_apply_result | apply UUID PK, command_receipt FK UNIQUE, reviewer/submitter/target/producer, command replay key, plan_hash, request_hash, approval time/expiry, authority/policy versions, selected effect/id, disposition(collect/replayed/skipped), origin collect receipt/effect nullable iff skip, selected bounded hashes/metadata만. collect 및 replay는 같은 scope의 effect와 origin receipt를 가리킴. skip에는 evidence/effect FK 없음. immutable. |

테이블은 SQLite STRICT, 필수 NOT NULL, CHECK, FK/unique/index와 immutable trigger(기존 command_schema/evidence_schema 패턴)가 필요. mutable registry만 갱신 가능, history 삭제/재사용 금지. Effect↔result 참조 순서는 receipt _record 후 result/effect 삽입 및 필요한 deferred FK로 해결(구현에서 FK 방향/순서 명확화), commit 전 foreign_key 및 관계 검사. DB 부패/타 scope FK/receipt operation/plan/effect 불일치를 fail closed. 승인된 메타데이터/해시만 보존; 스테이징 token, 원문, 파일 이름/경로, credential, 비밀, exception 없음. P6-03이 durable Job/lease/cursor schema를 별도 migration으로 확장, v12를 수정하지 않는다.

## 8. 장애, 보존 및 백업

| 실패 지점 | 보장 |
|---|---|
| prepare / 승인 전 취소 또는 restart | DB/managed publish 없음, RAM 소실. 새 선택/승인 필요. |
| 승인 후 apply 전 / 현재 권한·정책 변경 | 정본 없음. 재승인 필요, 이전 plan/권한 사용 금지. |
| 파일 publish 전·중 오류 | DB rollback, 부분 파일은 참조되지 않음. 기존 객체 보존. |
| 파일 publish 후 DB commit 전 중단 | DB 전체 rollback. 이미 공개된 digest 파일은 orphan 가능. search/export/backup에 나타나지 않음. |
| DB commit 후 응답 유실 / restart | receipt-first 조회, 원 key 재요청은 동일 receipt, 신규 효과 없음. |
| 입력 손상 / 기존 객체 손상 / 원 영수증 불일치 | UNAVAILABLE/CONFLICT/UNCERTAIN, 자동 신규 쓰기 금지. |
| 취소와 apply 경합 | stage→DB 잠금 순서로 승자 하나. commit 이전 취소 성공 시 저장 안 함. commit 이후 취소는 이미 저장된 결과를 지우지 않음. |

- P6-02 자동 orphan 삭제 미구현. 참조 없는 publish residue를 임의로 unlink하지 않는다(동일 digest에 기존 타 범위 참조/다른 writer/backup 있을 수 있음). staging은 RAM만 cleanup. 운영자 가이드와 fault fixture로 orphan 관측/구별, 실제 GC는 전역 참조·backup·in-flight coordination 이후 후속 설계.
- backup 기존 참조 기반 파일 집계 재사용. v12 relation 검사는 version>=12에서만: collector apply→receipt→effect→event/artifact/version의 scope/owner, 원 receipt 파생, digest/ref/lineage, disposition/outbox mapping 및 정책/승인 역사 일치. metadata 불변성 및 schema migration checksum 검사. 현재 inactive registry는 과거 commit을 무효화하지 않는다. 미승인 stage는 snapshot 없음. 백업 및 복구본은 collector prepare/approve/apply/receipt 운영 경로 차단; 운영 복구 활성화/Restore Epoch 없음. v11 이전 정상 backup 검사 보존.
- 실제 프로세스 종료(독립 child process)에서 publish 직후/DB commit 전/후를 분리 검증. SQLite BEGIN IMMEDIATE/rollback은 DB 정합성을 보장, 파일 fsync/dir sync는 기존 구현·OS 지원 범위만 주장. 실제 전원 손실·모든 파일시스템 내구성은 별도 한계.

## 9. 구현 분할 및 독립 Gate D01–D12

| ID | 필수 구현/독립 재현 |
|---|---|
| D01 | 위 파일/심볼 대조 후 내부 service, explicit operation/permit/receipt gate. 공개 Agent 1.0/1.1/1.2 HTTP/CLI/MCP/Capabilities/UI 표면 및 기존 grants 불변. 일반 WRITE/legacy/package/PROPOSE로 collector namespace/operation 우회 시 거절. |
| D02 | 실제 v12 새 DB 및 v11→v12 migration, 기존 checksum 목록 비교, bad schema/ledger 거절. FK/UNIQUE/trigger 및 cross-scope tampering 검사. 기존 v7~11 backup 호환. |
| D03 | USER submit/read/approve/retention/cancel/receipt 권한 각각 분리, 정확 project/ancestor READ, 다른 USER/AGENT/SYSTEM/producer spoof 및 stale auth snapshot 거절. scope별 existence leakage 부재. grant/producer/policy 변경와 apply의 실제 두 connection lock 경쟁. 외부 config 경쟁의 제한 명시. |
| D04 | TXT/Markdown paste/선택 file, byte/Unicode/UTF-8 구간 경계, empty/BOM handling, NUL/secret, oversized/unsupported/binary/JSON·path traversal/symlink/junction/FIFO/파일 교체·경합. 숨은 입력/로그/주소/path 없음. |
| D05 | prepare read-only canonical DB dump 및 object tree 동일; TTL, quota, stage owner, tampered plan/approval/bytes/selection/processor/policy/grants/producer, cancel/expiry/restart, consent 명시, stage 재사용 거절. |
| D06 | 정상 실제 SQLite Event+Artifact+Version+provenance+Receipt/Audit/Outbox+effect/result를 정확히 대조. 원본/선택 digest, 원본 unknown time, UTF-8 선택 bytes 및 정본 Knowledge/Task/Grant/Context 미변경. |
| D07 | 같은 key/같은 plan 재생, 같은 key 다른 hash conflict, 새로운 key 동일 effect duplicate (원 receipt 입증), 다른 selected digest/metadata/scope/producer/policy conflict·은닉, skip/no-op, stale collect→duplicate 재승인. 실제 두 thread/connection 단일 commit. receipt/plan/effect 위조·타 범위·중복 UUID reject. |
| D08 | file publish 및 DB mutation/receipt/audit/outbox/effect/commit 각 오류 주입 후 데이터/row 비교, 파일 publish 이후 별도 child 강제종료, commit 직후 응답 유실/restart receipt-first. 기존 성공 원본/공용 object 보존. |
| D09 | original 전체/부분, redacted/report-only metadata 및 실제 파일 내용, 비승인 원문 부재, current_evidence·legacy/manual package/P2 근거 경로에서 보호 표시 우회 거절. 정정/철회·파일 손상 후 새 duplicate/근거 거절, historical receipt만 현재 허용 권한에서 조회. |
| D10 | v11 및 v12 저장본 backup/restore, snapshot 중 file publish/commit 안전성, orphan 미포함, metadata 관계 변조/누락 검출, 복구본 apply/receipt/Outbox 실행 차단. 자동 GC 없음. |
| D11 | P6-01 C01–C10 및 F01/F02 회귀, 기존 P1–P5 locked Python 3.12/3.13, Ruff/Pyright Strict, Architecture 실제 Chromium, 정확 구현 SHA Python matrix/Architecture 성공. Legacy 영향 전체 diff 검토(공유/공개 영향시 해당 CI 필수). 실패/취소/미실행 분리. |
| D12 | ADR 신규(번호는 최신 dev 확인), migration/경계 및 테스트 fixture 매트릭스, 실제 실행 명령/정확 SHA CI/지원·미지원/잔여 한계, progress/result 별도 문서. 독립 PASS 전 P6-03 금지. |

개발자는 내부 구현을 완료한 뒤 구현 SHA를 먼저 dev에 push, 별도 result 파일 작성. reviewer는 정확 SHA에서 실제 SQLite/파일/권한/프로세스 반례를 독립 재현하며 CI를 직접 확인한다. 현재 v12 구현, public 실행, provider 호출/설치, 실제 사용자 데이터, main 배포는 모두 미착수. 계약 또는 범위 변경이 필요하면 작업 중단 후 reviewer로 재설계 요청한다.
