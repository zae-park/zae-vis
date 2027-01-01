# 개발 상태 및 의사결정

2026-11-29 | Phase 1 진행 중 | 기준 커밋 522c9305afd26e16b9fafe48eef1e5a8a9e125fa

## 확정 방향
- D001: 지식 및 작업 상태 자산화, 자동관리, 에이전트 간 공유 및 인계가 제품 목표.
- D002: 여섯 가지 논리 지식 유형을 기반으로 하되 물리 저장 방식과 분리.
- D003: 핵심 도메인 및 관리 계약을 자체 구축. Mem0/RAG/Graph 등은 교체 가능한 수단.
- D004: 기존 기능/스택의 호환성은 필수 아님. 필요하면 재작성. 실제 사용자 기록은 보호.
- D005: 프론트에 지식 계층/아키텍처 설명 페이지를 독립 기능으로 설계.
- D006: 일정 기반이 아니라 단계별 목표 및 완료 기준으로 진행.

## 제안 (미확정)
- SQLite local-first 초기 후보, PostgreSQL 대안. Node/Flutter 유지 여부는 비용과 구조 적합성으로 결정.
- (변경) dev 직접 push, 큰 업데이트 및 dev 테스트 완료 후에만 main PR.
- Phase 1에서 Architecture 화면 MVP. 실제 화면은 아직 구현하지 않음.

## 완료/진행
- [x] 기존 README 및 핵심 서버 모듈 정적 분석
- [x] Vision, taxonomy, architecture, audit, roadmap 초안
- [x] 기준선 CI 조회: main 522c9305 및 dev 048ee72 성공. 새 dev CI 별도 확인 필요
- [ ] ChatGPT 연동: 공식 문서 확인 및 GitHub 명시적 read/write 실측 완료; 직접 zae-vis 연동 미완료
- [ ] 저장소/스택: SQLite 기초 실험 3/3 통과(Node 22), ADR 초안; Node 24 CI 및 최종 스택 선택 미완료
- [ ] 데이터 보호/전환 테스트 계획과 화면 명세 확정
- [x] Phase 0 설계 종료 검토 (미실측 항목은 phase0-exit.md 참조)

## 다음 행동
1. 현재 CI의 기준 커밋 결과와 이 문서 PR의 CI를 확인한다. 기존 실패는 기록하고 v2의 요구에 맞는 테스트 경계를 정한다.
2. ChatGPT 앱에서 외부 지식 읽기/쓰기 및 자동 호출을 검증할 수 있는 최소 연결을 파악한다. 실제 개인 기록을 쓰지 말고 가짜 fixture를 사용한다.
3. 단일 writer 로컬 저장소와 원격 접근 후보를 비교하고 revision/transaction/backup PoC를 만든다.
4. 기술 선택 ADR과 신규 코드 배치, Phase 1 구현 backlog를 확정한다.

작업 종료 시 완료/미완료, 관련 commit/PR, 근거, 다음 행동을 갱신한다. 중요한 설계 변경은 ADR로 관리한다.

## 2026-11-29 dev 전환 및 Phase 0 후속 작업
- D007 확정(사용자 지시): 각 작업은 dev에 직접 push, 큰 업데이트 및 dev 테스트 완료 후 main PR. PR #3은 closed (main에 병합하지 않음).
- dev 048ee72의 기존 8개 커밋을 보존하여 문서 merge bde5a208 완료. CI 변경 12f77185로 dev push 테스트 및 main-only release 조건 추가.
- 기존 dev remote 구현 감사 보완. SQLite spike a42b9216 추가, 격리 환경 3/3 통과. 현재 전체 코드 테스트는 GitHub Actions 기준선 성공 확인까지만 완료.
- [capabilities.md](capabilities.md), [ADR-0001](adr/0001-storage-stack.md) 작성.
- 다음: 최신 dev CI 확인 → taxonomy와 API contract/데이터 안전 및 frontend 명세 확정 → 스택 ADR 확정. custom MCP의 실제 연결 제한은 명시적 fallback과 함께 추적한다.

## 상세 도메인 설계 (2026-11-29)
- dev 6721ac64 push CI [46176054083](https://github.com/zae-park/zae-vis/actions/runs/46176054083) 성공: 서버 3 OS, Flutter app, desktop 2 OS, release skipped. 이전 dev push 2건은 cancelled.
- domain-spec.md: 여섯 유형의 생성/갱신/조회/만료, 엔티티/관계, 상태 전이, revision/fence, conflict/approval, context 및 예시를 상세화.
- interface-contract.md, frontend-spec.md, data-safety.md: 계약, 화면 및 안전한 전환 초안 완료.
- 설계 선택 제안: Working은 state view, Knowledge Base는 artifact/reference view; generic asset 중복 금지. 기본 자동 승인 범위 제한. 명령 멱등성/권한은 공통 서비스에서 처리.
- 남은 Phase 0: UI/실행 스택 최종 ADR, 실제 ChatGPT custom MCP/대체 package PoC 및 데이터 전환 fixture 검증; 상세 문서 검토. 이번 작업은 문서만 변경, 신규 구현 없음. 새 커밋 CI는 별도 확인.

## 도메인 확장성과 MVP 기술 선택 (2026-11-29)
- dev 6e27d43f push CI 46178025860 success 확인.
- 사용자 요청: 목표 아키텍처 유지, 확대 시 내부 상세가 보이는 Architecture view. semantic zoom L0~L3와 모드 요구사항 기록.
- ADR-0002: Knowledge Lifecycle과 schema/domain evolution 분리, stable core + typed registry + explicit entity promotion, versioned migration.
- ADR-0003: Node 24/TypeScript, SQLite single service, Flutter 우선 기준안. 별도 경쟁 스택 PoC/운영 호스팅 미검증.
- Phase 1 backlog 분해 완료. Phase 0 남은 실제 검증: manual package/legacy import fixtures, custom MCP account/endpoint capability, UI prototype; 외부 제약은 별도로 기록. 이번 변경은 설계 문서이며 실제 UI/registry 구현 없음.

## Phase 0 종료 (2026-11-29)
- D008 사용자 확정: Python 백엔드. ADR-0004가 ADR-0003의 백엔드 선택을 대체.
- D009 사용자 확정: 의미 변화는 AI 제안 + 이해하기 쉬운 자연어 질문 + 사용자 승인, 별도 Evolution Center. Concept Evolution 상세 계약 반영.
- 이전 dev 53881e6e push CI 46179271606 success 확인. Python 3.13.5 격리 환경 합성 spike pytest 3/3 통과. 신규 CI 미확인.
- Phase 0 설계 종료. 직접 MCP, 실제 legacy migration, UI PoC, Python production CI 등 미실측 항목은 phase0-exit.md 및 Phase 1 backlog로 이관. 다음 행동 P1-01 Python skeleton 및 CI. main 변경/신규 PR 없음.

## Phase 1 시작 (2026-11-30)
- Phase 0는 main merge c56dbf0 완료. dev 단위 push 유지.
- P1-01: Python 패키지/계층 skeleton, 별도 data path, health endpoint, boundary tests, Python 3.12/3.13 × 3 OS CI 추가. 레거시 CI/코드/데이터 유지.
- 신규 테스트 실행 및 CI 결과 미확인. uv.lock은 CI artifact 생성 후 검토/커밋해야 하므로 P1-01 검증 대기. 다음 P1-02 core/registry.

## P1-02 core/registry 첫 구현 (2026-11-30)
- P1-01 Python CI run 46283640769: 6개 OS/Python 조합 success. 레거시 CI 46283640651 Windows Node test 실패, 나머지 서버/app/desktop 성공. 원인 미확인. uv.lock 미커밋.
- UUID, scope containment, actor/grant 기본 거절 및 사용자 전용 evolution 승인 primitive. 코드 관리형 versioned registry 및 JSON Schema adapter, 6개 view/5개 초기 asset type (Working은 상태 view). unknown version/외부 schema ref 거절. 승인 plan hash/revision mismatch는 stale; 승인 자체는 registry 변경하지 않음.
- 신규 코드 CI 대기. 관계/정책/view metadata 상세 registry, concept definition, 부모 scope DB 검증, 인증 principal, durable proposal/decision, migration 실행은 미구현. P1-02 부분 구현으로 기록. 다음: CI/lockfile 확인 및 registry 상세 보완 후 P1-03.

## P1-01 잠긴 Python 개발 환경 (2026-11-30)

- dev 9e9cabe에서 [Python CI 46284543766](https://github.com/zae-park/zae-vis/actions/runs/46284543766) 실패, [레거시 CI 46284543959](https://github.com/zae-park/zae-vis/actions/runs/46284543959) 성공 확인. 로컬에서 Ruff import 정렬 3건과 예외 타입 1건, Pyright strict의 jsonschema 타입 경계 2건을 재현하고 수정했다.
- `backend/uv.lock`을 추가하고 CI에 `--locked`를 적용했다. Linux Python 3.12.14 및 3.13.5에서 Ruff, Pyright, pytest 10건 통과. 로컬 HTTP `/health` 응답 확인. 수정 후 Windows/macOS 원격 CI 미검증.

## P1-02 Registry 및 Concept Evolution 기반 (2026-11-30)

- 여섯 View의 표시·원천 메타데이터, 검토 필수 Lifecycle Policy, 타입과 scope를 검증하는 Relationship 카탈로그를 추가했다. Type은 Schema/Policy/View 참조를 검증하고 Working은 상태 view로 유지한다.
- 불변 ConceptDefinition과 versioned type/concept 참조, draft 제출, 영향 분석 및 stale 판정, 사용자 Decision을 추가했다. Hash는 proposal ID, scope, 변경 종류, revision, 대상, 증거, 영향 및 plan을 묶는다. 비호환 변경은 새 ID를 요구한다. 승인 결과는 registry를 변경하지 않는다(I01/I03/I09/I11의 primitive 범위).
- Linux Python 3.12 및 3.13 pytest 14건 통과, Ruff 및 Pyright strict 통과. 미구현 경계는 인증 principal 연동, 부모 scope 존재 검사, durable proposal/decision 저장, 대상 snapshot 검증과 staged activation 서비스, I12의 migration 통합 검증이다. 다음 P1-03에서 SQLite의 트랜잭션 및 migration 기반을 구축한다.

## P1-03 SQLite Repository 및 Migration 기반 (2026-11-30)

- SQLite workspace 저장소, revision CAS, project 부모 외래 키, 버전·SQL checksum·UTC 시각을 포함한 원장을 추가했다. 설계는 [ADR-0005](adr/0005-sqlite-migration-ledger.md)에 기록했다.
- 합성 v1 fixture의 업그레이드와 재실행, checksum 및 미래 버전 거절, 기존 비-v2 DB 보존, 실패 시 DDL·데이터·원장 rollback, SQLite 스냅샷 backup/restore 및 stale revision 거절을 검증했다. 실제 사용자 파일을 테스트에 사용하지 않았다.
- Linux Python 3.12.14와 3.13.5에서 각각 pytest 19건 통과. Ruff 및 Pyright strict 통과. 변경 전 원격 Python CI 실패 이후 [P1-01 수정 CI](https://github.com/zae-park/zae-vis/actions/runs/46287924868), [P1-02 CI](https://github.com/zae-park/zae-vis/actions/runs/46288181791)가 성공했다. P1-03 원격 실행은 push 후 확인한다.
- 다음 P1-04 event/source/artifact 정본 저장. 다중 프로세스 부하, 실제 legacy import, artifact 파일 포함 운영 복구, durable Concept Evolution 및 승인 후 staged activation은 미검증이다.

## P1-04 Event / SourceRef / Artifact (2026-11-30)

- 기준 `98f4ce6`의 Python 6개 환경 및 기존 Node/Flutter CI 통과는 사용자 확인. 마이그레이션 문장에 SQLite authorizer를 적용해 transaction/savepoint 제어, ATTACH/DETACH, PRAGMA를 막고 DDL과 원장이 함께 롤백되는 회귀 테스트를 추가했다. v1/v2 SQL은 유지하고 증거 저장용 v3만 추가했다.
- 불변 Event, SourceRef, Artifact, ArtifactVersion과 저장소 계약·SQLite 구현을 추가했다. workspace별 동일 source/external ID와 hash의 replay는 최초 레코드를 반환하고 다른 hash는 충돌한다. 버전과 provenance는 같은 트랜잭션에서 저장한다. 외래 키, 출처의 단일 대상 제약, scope 검사, 변경·삭제·교체 방어를 테스트했다.
- 구조적 scope 포함 검사와 DB 부모 확인을 분리했다. workspace/project scope를 지원하며 task scope는 P1-06 저장소가 생길 때까지 거절한다. Application은 인증된 Actor와 DB Grant를 전달해야 한다.
- Concept Plan Hash 검토 결과와 영구 저장의 불변 snapshot 키 및 동일 키·상이한 내용 거절 조건을 [Concept Evolution 계약](concept-evolution.md)에 기록했다. 영구 Concept/Schema 저장소와 승인 후 실행은 후속 작업이다. [데이터 보호 계획](data-safety.md)에 파일 공개와 DB 커밋 순서, 실패 및 orphan 정리 정책을 추가했다. 관리 파일 writer·정리·파일 포함 복구는 미구현이다.
- Linux Python 3.12.14 및 3.13.5에서 locked Ruff, Pyright Strict, pytest 각 31건 통과. 합성 DB만 사용했다. 새 원격 CI는 push 후 확인. 다음 P1-05 knowledge asset/revision/proposal에서 출처 검사 계약을 재사용한다.

## P1-05 Knowledge Asset / Revision / Proposal (2026-11-30)

- 기준 `9054a83`의 Python 3.12/3.13 × 3 OS CI 성공은 사용자 확인. v1–v3 SQL을 보존하고 v4를 추가했다. stable asset ID, immutable revision·후보·출처, 사용자 결정 및 상태, validity, 신뢰도·confidence·검증 상태를 저장한다. 승인과 새 revision, 현재 포인터 CAS를 함께 커밋하고 archive는 이력을 보존한다.
- 기존 Registry에서 Semantic v1을 유지하고 숫자·Boolean·문자열 및 선택 unit/qualifiers를 지원하는 v2를 추가했다. 알 수 없는 타입·버전과 잘못된 payload는 거절한다. 결정론적 비교는 scope와 유효기간을 구별하고, 기존 사실에 대한 근거 추가와 상충하는 값을 별도 결과로 기록한다.
- Reference Validity, Content Integrity, Evidence Support, User Review를 분리했다. 승인만으로 추론을 verified로 승격하지 않는다. Event replay, correction, redaction, purge 및 별도 유지보수 경계를 [데이터 보호 계획](data-safety.md)에 기록했다.
- Linux Python 3.12.14 및 3.13.5에서 locked Ruff, Pyright Strict, pytest 각 36건 통과. 합성 v3 원장·Event 보존, 불변성, 출처 권한, stale 승인, archive, 승인 시 강제 실패 rollback을 검증했다. 이 커밋의 원격 CI는 push 후 확인한다.
- 후속 범위는 파일 콘텐츠 무결성 검증, 의미적 동치/자동 병합, purge 도구, 인증 및 DB Grant 조회 연동이다. 다음 P1-06 Project / Task / Checkpoint / Handoff에서 실제 task 부모 검증을 연결한다.

## P1-06 Project / Task / Checkpoint / Handoff (2026-11-30)

- 기준 `10c0e78`의 Python 3.12/3.13 × Linux/macOS/Windows 및 기존 Node/Flutter/Desktop CI는 사용자 확인. 기존 v1–v4 SQL 및 Schema 버전을 보존하고 단일 sqlite3 원장에 v5/v6을 추가했다. v5는 별도 immutable 정책/충돌 테이블을 사용해 마이그레이션 authorizer와 기존 테이블을 유지했다.
- P1-05 보완으로 Semantic 정체성 변경을 거절하고, 최신 기록과 Valid Time 조회를 분리했다. 미래 시작·종료 경계 및 과거 유효 Revision의 충돌을 검증했다. 출처 제거는 명시적 정정/철회 사유와 승인이 필요하며 이전 출처는 보존한다. 충돌에 종류·Asset/Revision·Proposal·유효기간을 기록한다. 과거 Transaction Time 조회와 Fact Identity 인덱스는 후속 검토다.
- Project State, 현재 Task 포인터와 불변 Revision, 실제 Revision을 가리키는 Checkpoint, Lease/Fencing, Handoff의 저장 계약을 추가했다. Task Scope는 복합 부모 키로 검증한다. 기존 Evidence/Knowledge를 Task에서 상위 scope 참조 및 읽기에 사용할 수 있다. Task 자체 scope에서의 Evidence/Knowledge 쓰기는 미구현이다. 새 인계 상태와 owner·lease·revision·fence·checkpoint는 한 트랜잭션에서 커밋된다. [ADR-0006](adr/0006-task-revision-handoff.md).
- Linux Python 3.12.14 및 3.13.5에서 locked Ruff, Pyright Strict, pytest 각 46건 통과. 합성 DB만 사용했다. 순차 재수락과 별개로 Barrier로 시작을 맞춘 두 스레드·두 SQLite 연결에서 동일 Offer 재수락과 서로 다른 Offer의 수락 경쟁을 검증했다. 인계 상태 쓰기 직전 강제 실패에서 Task/Revision/Checkpoint/Offer 전체 롤백도 검증했다.
- 만료 후 명시적 재획득, 실사용 인증·DB Grant 연동, 실제 에이전트 연결·MCP·Context 조립·Git 공간 이전은 미구현이다. 다음은 P1-07 공통 Command Receipt / Audit / Outbox이며 이번 커밋의 원격 CI는 push 후 별도 확인한다.

## P1-07 Command Receipt / Audit / Outbox (2026-11-30)

- 기준 `514eec4`의 [Python v2 CI](https://github.com/zae-park/zae-vis/actions/runs/46293005986)와 [레거시 CI](https://github.com/zae-park/zae-vis/actions/runs/46293006016) 성공은 사용자 확인. P1-06 통과. v1–v6 SQL과 6개 기존 checksum을 보존하고 `sqlite3` 단일 원장에 v7을 추가했다.
- 공통 Application 경계에 Workspace 생성/이름 변경, Event ingest, Artifact 생성/버전 추가, Knowledge Proposal 제출/검토/철회, Project 및 Task 생성/변경, Checkpoint, Handoff 생성/수락/종료를 연결했다. 바인딩한 Repository는 같은 연결을 사용하며 현재 Grant와 시각은 writer 잠금 이후 평가한다. 범위별 요청 hash로 순차·동시 retry를 복구한다.
- 성공 Receipt·Audit·Outbox는 정본과 함께 기록한다. 승인의 명시적 거절/충돌 등 확정 결과와 롤백 예외를 구분한다. 감사·이벤트 본문은 append-only 메타데이터로 보존한다. 로컬 Outbox claim/lease/ACK/retry는 별도 전달 상태와 토큰을 사용한다. Handoff는 새 키로 이미 수락된 Offer를 재수락하면 거절한다. [ADR-0007](adr/0007-command-transaction.md).
- Linux Python 3.12 및 3.13에서 locked Ruff, Pyright Strict, pytest 56건씩 통과. 합성 v6 DB에서 기준 checksum·기존 Event/Task/Checkpoint를 보존했다. 두 스레드와 독립 연결로 Event 명령·Handoff 명령·Outbox claim 경합을 각각 실행했다. Knowledge/Handoff 정본 변경 뒤 Audit/Outbox 실패를 주입해 전체 롤백을 확인했다. 재연결을 통한 응답 손실 복구, Grant 회수 후 비공개 처리, 불변성, 민감 본문 제외도 검증했다.
- 기존 저수준 Repository는 내부 fixture와 유지보수에 사용할 수 있으며 명령 이력을 생성하지 않는다. HTTP/MCP 어댑터, 실제 인증과 DB Grant 스키마, 실패 Audit/보존 운영, 외부 Outbox 소비자, Concept Evolution 실행, 만료 Lease 회수는 후속 범위다. 과거 Valid Time 조회는 역사적 출처를 반환하며 출처 철회의 현재 유효성 투영은 후속 정책으로 둔다.
- 다음 P1-08은 기존 SQLite snapshot과 v7 정본·이력·전달 상태를 포함하는 파일 manifest 복구를 검증할 수 있다. Import dry run과 실제 importer는 이번 단계에서 구현하지 않았다. 최신 원격 CI는 push 후 확인한다.

## P1-08 Backup / Restore / Legacy Import (2026-11-30)

- 기준 `b21f955`의 [Python v2 CI](https://github.com/zae-park/zae-vis/actions/runs/46327302015)와 [레거시 CI](https://github.com/zae-park/zae-vis/actions/runs/46327302012) 성공은 사용자 확인. P1-07 통과. 기존 v1–v7 SQL·checksum을 보존하고 마이그레이션을 추가하지 않았다.
- SQLite Backup API로 v7 전체 정본·불변 이력·Receipt/Audit/Outbox/Delivery를 스냅샷에 포함한다. Manifest v1에 schema/ledger·DB/파일 상대 경로·크기·SHA-256·외부/미확인 상태를 기록한다. 격리 복구 디렉터리에서 런타임 명령과 Outbox 초기화를 차단한다. [ADR-0008](adr/0008-backup-restore-import.md).
- 선택적 Dry Run은 Sources, Inbox, Processed, 월별 Log, Projects, Summaries 및 지원 오디오 원본을 진단한다. Apply는 dataset에 설정한 Workspace, 사용자 Grant 및 Plan Hash, 원본 digest를 검증한 뒤 파일별 공통 명령으로 Event/Artifact를 보존한다. 두 스레드의 동시 Apply, 순차 replay, 변경된 identity 충돌, 오래된 계획 거절, 파일/DB 장애 후 같은 키 재개를 검증했다. 원본·정본의 Dry Run 비변경성을 확인했다. Knowledge나 Task 상태는 자동 생성하지 않는다. Artifact provenance는 실제 원본 scope의 READ Grant를 검증한다.
- Linux Python 3.12.14와 3.13.5에서 locked Ruff, Pyright Strict, pytest 각 81건 통과. 합성 v7 백업의 기존 데이터 및 ACK/미확인 상태 보존, WAL writer와 동시 스냅샷, 손상·누락·경로 이탈·symlink 거절, 파일 공개 및 DB 실패 주입과 원본 보존을 검증했다. 이 커밋의 원격 CI는 push 후 확인한다.
- 미구현 범위는 복구 활성화 및 Restore Epoch 적용, 암호화·서명·원격 백업, orphan 자동 정리, 의미 매핑과 실제 사용자 데이터 이전이다. P1-09는 공통 명령과 scope 검증을 재사용해 API / Manual Package를 구현할 수 있다. 전체 운영자 백업은 API 또는 MCP에 노출하지 않는다.

## P1-09 최소 HTTP API / Manual Package (2026-11-30)

- 기준 `535c807`의 [Python CI](https://github.com/zae-park/zae-vis/actions/runs/46331019846)와 [레거시 CI](https://github.com/zae-park/zae-vis/actions/runs/46331019836) 성공은 사용자 확인. P1-08 통과. 기존 v1–v7 SQL·checksum을 보존했으며 새 마이그레이션은 없다.
- FastAPI `/v2`, OpenAPI, 로컬 Bearer Principal·현재 Grant 및 공통 CommandService 연결을 추가했다. Health/Readiness/Capabilities, Taxonomy, Workspace/Project, Event, Artifact/Version, Knowledge/Proposal, Task, Checkpoint, Handoff, Receipt를 제공한다. 실제 목록과 오류·실행 계약은 [인터페이스 명세](interface-contract.md)에 있다.
- 운영 등록과 v7 명시 채택을 분리했다. 미등록 DB, backup/restore role, 불완전 snapshot 및 등록 불일치 경로에서 실행을 막는다. Legacy Import는 전체 계획 키를 먼저 예약하고 다른 프로젝트 충돌은 데이터를 드러내지 않고 보고한다. 관리 참조는 경로·파일 존재·실제 digest를 검증한다.
- 로컬 Manual Package v1은 선택 관리 Event와 Artifact Version을 unsigned manifest로 검사·전달한다. 대상 scope의 명시 승인, hash, 권한, 파일을 확인하고 하나의 공통 정본 트랜잭션으로 반영한다. 권한, 수신 측 승인·작업 상태는 package에서 복원하지 않는다. [ADR-0009](adr/0009-local-api-manual-package.md).
- Linux Python 3.12.14 및 3.13.5에서 locked Ruff, Pyright Strict, pytest 96개를 검증했다. 실제 localhost의 초기화·서버·readiness·무인증 차단을 합성 설정으로 스모크 테스트했다. scope 격리, 신원/승인 위조, stale revision/fence, lease, API와 Package 장애 롤백, 손상과 경로 검증, 반복 적용 및 권한 없는 export 거절을 포함한다. 최신 원격 CI는 push 후 확인한다.
- 미구현 범위는 전체 인증/DB Grant 관리, 실제 운영 복구 전환·Restore Epoch, Package 서명 및 Knowledge/Task round-trip, MCP·인터넷 공개·LLM/RAG다. P1-10 UI는 Taxonomy Registry와 권한이 적용된 Inspector 조회 계약을 사용할 수 있다.

## P1-10 Architecture UI MVP (2026-11-30)

- 기준 `945131e`의 [Python CI](https://github.com/zae-park/zae-vis/actions/runs/46340534048)와 [레거시 CI](https://github.com/zae-park/zae-vis/actions/runs/46340534017) 성공은 사용자 확인. P1-09 통과. v1–v7 SQL·checksum과 레거시 앱 소스는 보존했다.
- Flutter 우선안을 검토했다. CI 고정 Flutter 3.47.9의 엔진 Dart 다운로드가 환경의 네트워크 정책에서 403으로 거절되어 로컬 `flutter analyze`, `flutter test`, `flutter build web`은 시작 단계에서 차단됐다. 실제 화면을 검증할 수 있는 독립 브라우저 MVP를 FastAPI 동일 출처에 배치했다. [ADR-0010](adr/0010-architecture-explorer.md).
- 여섯 Registry View 카드, L0–L3 semantic zoom, 다섯 모드와 의미별 범례, 검색·강조·breadcrumb·Back·Fit·Reset·deep link, 모델 및 인증된 정본 Inspector를 추가했다. Workspace 및 Workspace READ 기반 Project 목록만 탐색에 연결했다. 다른 목록과 Flutter 제품 통합은 후속이다. 합성 Demo는 빈 v2 경로에서 명시적으로 생성한다.
- Manual Package v1은 Redaction 표시 Event 및 이를 직접 참조하는 Artifact Version을 제외한다. READ Grant와 같은 출처 제약을 유지했다.
- Linux Python 3.12.14와 3.13.5의 locked Ruff, Pyright Strict, pytest 각 98개 및 기존 Node 테스트 199개 통과. 웹 자산 포함 Python wheel을 확인했다. Chromium에서 1440×980, 820×1040, 390×844, 네 단계·다섯 모드, 키보드·deep link, long Type, 빈 Registry/연결 실패, 실제 인증 및 Scope 차단을 검증했다. 합성 화면 캡처는 현재 작업의 공유 출력에 보관했다. 네이티브 및 Safari/Firefox 렌더링은 미검증이다. 새 커밋 CI는 push 후 확인한다.
- P1-11에서 전체 Phase 1 불변식과 운영 제약을 통합 검증한다. 이번 작업에서는 착수하지 않았다.

## P1-11 Phase 1 통합 검증

- 기준 `3fae316`의 Python v2와 레거시 CI는 사용자 확인으로 통과했다. P1-10의 동일 출처 Web Explorer와 ADR-0010을 유지했다.
- 합성 사용자와 두 합성 Actor로 같은 loopback Runtime에서 Legacy Import, 지식 승인과 출처 조회, Task Lease·Checkpoint·Handoff, 중복 명령과 충돌, Inspector, 백업과 격리 복구를 검증했다. Inspector의 늦은 응답이 새 선택을 덮는 문제를 수정하고 `/v2/` 응답에 `Cache-Control: no-store`를 적용했다.
- Linux Python 3.12.14 및 3.13.5에서 locked Ruff, Pyright Strict 및 pytest 각 99건, 기존 Node 199건, wheel 내 웹 자산 검사와 Chromium 통합 시나리오를 통과했다. 합성 화면 9장과 원격 검증은 [Phase 1 종료 검증](phase1-exit.md)에 연결한다.
- v1–v7 SQL과 체크섬을 보존했다. 원격 Python/Architecture 및 레거시 CI 통과로 로컬 Phase 1 Exit Gate는 PASS다. 불변식 부분 충족 항목, 미검증 플랫폼, Phase 2 선행 작업 및 장기 운영 제약은 [종료 검증](phase1-exit.md)에 기록했다.

## P2-01 출처 정정·철회 및 현재 효력 (2026-12-03)

- Phase 1 기준 `2dab07428ca588cc7e395da88dd6967ecadb419f`에서 Phase 2를 시작했다. P2-01~09의 의존성, 재사용할 기존 구현, 수용 기준을 확정했다. [Phase 2 백로그](phase2-backlog.md)
- v8은 원본 소유 Scope의 USER가 READ 및 `manage_evidence` Grant로 결정한 정정·철회를 추가한다. 불변 원본과 Revision을 보존하고 현재 효력은 원본 ID 및 명시적인 Artifact provenance를 따라 평가한다. Proposal 제출과 승인에 재검증을 추가했다. 효력 결정은 Receipt/Audit/Outbox와 같은 트랜잭션으로 기록한다. [ADR-0011](adr/0011-evidence-current-validity.md)
- 지식 API는 기록된 검토와 현재 효력을 구분한다. Valid Time fallback에서도 현재 효력을 확인하며, 일부 무효로 인해 이전 검토를 자동 승계하지 않는다. 현재 유효한 참조는 독립적으로 표시한다. v7 운영 DB는 명시적 로컬 `upgrade`로 전환한다. v1–v7 SQL·checksum을 유지하며 v7/v8 백업을 격리 복구할 수 있다.
- Linux Python 3.12.14/3.13.5 locked Ruff, Pyright Strict, pytest 각 104건 및 레거시 Node 199건이 통과했다. localhost와 Chromium 회귀, 서버 재시작·복구 이력 보존, 두 동시 HTTP 쓰기, outbox 강제 실패 롤백 및 재시도를 확인했다. [dev 원격 CI](https://github.com/zae-park/zae-vis/actions?query=branch%3Adev)
- 예약·소급·철회 취소, 기존 배포 사본 회수, provenance 없는 복제본, 개인정보 Purge 및 과거 Transaction Time 재현은 후속 범위다. 다음 단계는 P2-02의 provider 독립 추출 포트와 합성 adapter다.

## P2-02 Knowledge Extraction Port (2026-12-04)

- P2-01 기준 `617e19c8fb89a44d0b923d739775907d0e3861b9`에서 provider 독립 추출 포트 v1과 내부 읽기 서비스를 구현했다. 기존 Candidate, Registry, SourceRef를 재사용하며 추출 방식·버전, 불확실성, 구조화된 abstention과 안정적인 후보 fingerprint를 반환한다. [ADR-0012](adr/0012-knowledge-extraction-port.md)
- 수동 어댑터 v1은 명시적 UTF-8 사실 레코드에서 `semantic.fact` Schema v2의 기본 필드를 추출한다. 그 외 타입·버전은 미지원이다. 관리 파일의 전체 digest와 locator 범위 관찰 hash를 검증하고, 호출 전후에 현재 READ와 출처 효력을 재확인한다. 원격 파일 다운로드, 정본 저장, 명령 실행 및 승인 상태 변경은 없다.
- Linux Python 3.12.14·3.13.5에서 locked Ruff, Pyright Strict, pytest 각각 119건 통과. 추출 재현, 후보 순서·fingerprint, 원본 손상, 범위 위반, 파생 철회, 권한 회수·취소 경쟁, 실패·재시도, Proposal 재검증 및 추출 무쓰기 테스트를 합성 자료로 실행했다. Chromium 통합과 레거시 Node 199건도 통과했다. v1–v8 SQL, 체크섬과 의존성 lock을 보존했다. [dev 원격 CI](https://github.com/zae-park/zae-vis/actions?query=branch%3Adev)
- 취소는 협력적이다. 나중에 Proposal로 사용할 때에는 기존 쓰기 권한 및 현재 근거 재검증을 거친다. 다음 P2-03은 후보 의미 검증과 충돌 사유를 다룬다. Lifecycle, LLM/MCP/RAG, Concept 활성화는 후속 범위다.

## P2-03 Knowledge Validation / Conflict Detection (2026-12-05)

- P2-02 기준 `155ab1f803e78a143662159c4d3d4b0d700c6798`에서 읽기 전용 검증 정책 v1을 구현했다. 기존 fingerprint, 관리 파일 로더, Registry, Fact Identity, compare_facts, SQLite Valid Time fallback을 재사용한다. 요청·후보·출처 결합을 재검증하며 원본의 명시적 사실과 일치, 불일치, 판단 불가, 근거 부족을 구분한다. [ADR-0013](adr/0013-knowledge-validation.md)
- 정본과 배치 비교를 따로 기록한다. 중복, 근거 추가, 상충 값, 기간 및 조건 차이를 분리하고 단위·조건 의미가 불확실하면 검토에 남긴다. 정본 관측은 선택 Revision, 현재 포인터, 기간 및 출처 상태를 포함한다. 이전 보고서와 달라진 경우 재검토를 표시하며 현재 볼 수 없는 정본을 공개하지 않는다.
- Linux Python 3.12.14·3.13.5에서 locked Ruff, Pyright Strict, pytest 각각 124건을 통과했다. fingerprint·locator·hash 위조, 전이 철회, READ 회수, 정본 포인터 변경, 무쓰기, 순서 독립성을 합성 데이터로 검증했다. Chromium 통합과 레거시 Node 199건을 통과했다. v1–v8 SQL·체크섬과 의존성 lock을 보존했다. [dev 원격 CI](https://github.com/zae-park/zae-vis/actions?query=branch%3Adev)
- 근거 판단은 명시적 수동 레코드의 claim에 한정되며 사용자 검토·verified 상태나 자동 적용을 제공하지 않는다. P2-04에서 권고를 기존 Proposal/Review 흐름에 연결하고 쓰기 시점에 Revision·출처를 재검증한다.

## P2-04 Knowledge Lifecycle (2026-12-05)

- 기준 `470fffa53701e16c5c3e8bda377d37a69d0878cb`에서 내부 Knowledge Lifecycle 및 검토 읽기 모델을 구현했다. 입력과 비교 대상의 Scope·READ·현재 효력을 보고서 반환 전 한 읽기 스냅샷에서 확인한다. 발췌 또는 변경된 Draft·보고서로 배치 충돌과 차단을 우회할 수 없다. [ADR-0014](adr/0014-knowledge-lifecycle.md)
- 기존 Proposal/Review, CAS, Command Receipt/Audit/Outbox를 재사용한다. 신규·근거 추가·명시적 정정·보관 및 반려/철회를 연결하고 원본·비교·배치·정책을 제출과 승인 시 다시 확인한다. v9의 불변 결합 레코드는 정책과 후보·배치·비교·Proposal digest만 추가한다. 미제출 보고서는 재계산하며 제출된 Proposal과 검토·처리 이력은 재기동 이후 보존된다.
- Linux Python 3.12·3.13에서 locked Ruff, Pyright Strict, pytest 각각 131건 통과. READ 회수 경쟁, 위조/분할 배치, 동시 생성 승인, Revision 변경, 원자적 롤백, 재시작, v7·v8 백업 복구 및 v9 전환을 합성 데이터로 확인했다. Chromium 통합 및 레거시 Node 199건 통과. 기존 v1–v8 SQL·체크섬과 의존성 lock을 보존했다. [dev 원격 CI](https://github.com/zae-park/zae-vis/actions?query=branch%3Adev)
- 전체 Evolution Center UI와 원격 추출 API, 자동 승인·병합, 실제 LLM/MCP/RAG, Concept Evolution 실행은 후속 범위다. 다음 작업은 P2-05의 불변 Concept/Schema snapshot과 영구 저장소다.

## P2-05 Durable Concept Evolution Repository (2026-12-07)

- 기준 구현 `5256b06f1a398f04afbf76c7260ef971550f453a`와 handoff 문서 기준 `ad16f3848743bea4d583a80fb57f029eb34d1aa2`에서 작업했다. v10에 불변 Schema와 Concept revision, 명시적으로 초기화하는 workspace Registry, Proposal/Decision 및 planned Run을 추가했다. 승인이나 Run 계획 기록은 활성 포인터와 런타임 Registry를 변경하지 않는다. [ADR-0015](adr/0015-durable-concept-evolution.md)
- 실제 전후 정의·스키마·관계와 provenance를 검증해 plan hash v2를 서버에서 계산한다. 기존 순수 승인 primitive의 hash 계약은 유지했다. 현재 Grant·Scope, 검토와 멱등 요청을 기존 Command/Receipt/Audit/Outbox에 연결했다.
- P2-04 후속 점검에서 관리 non-whole 설명형 locator의 전체 digest 확인을 추가했다. 명시 provenance로 연결된 Artifact가 원본 사실 배치를 좁혀 제출하는 경로를 차단하고 정상 수동 입력을 회귀 테스트했다.
- Linux Python 3.12.14·3.13.5 각각 locked Ruff, Pyright Strict, pytest 138건 통과. 실제 Chromium 통합 1건과 레거시 Node 199건 통과. v1–v9 SQL·체크섬, v9 등록 Runtime 업그레이드 및 v10 백업·격리 복구를 확인했다. [dev 원격 CI](https://github.com/zae-park/zae-vis/actions?query=branch%3Adev)
- 활성화 CAS, 실제 Migration Run 처리·재분류, impact 실측, HTTP·UI 및 외부 어댑터는 후속 범위다. 독립 리뷰는 handoff 결과에서 정확한 구현 SHA를 기준으로 진행한다.

## P2-06 Concept Evolution Service / Atomic Activation (2026-12-08 KST)

- 기준 구현 `b4c7818daeafb54eb8daacf484ae11d067ad3195`와 P2-06 인계에서 착수했다. 신규 사용자 정의 타입의 ADD만 실행한다. 현재 저장소의 영향 대상, 스냅샷, 원본, 정책 및 Registry revision을 계획에 결합하고 기존 v2 승인과 별도로 실행 승인을 기록한다. [ADR-0016](adr/0016-atomic-additive-concept-activation.md)
- v11은 불변 실행 계획·승인·이력과 workspace 활성 Schema를 추가한다. zero-conversion 적용과 Registry 포인터 CAS, Receipt·Audit·Outbox를 원자적으로 커밋한다. 모호함, 기존 대상, 무결성 실패는 새 검토가 필요하다. 기존 Registry에서 내장 Schema를 계속 해석하며 활성 사용자 Schema는 workspace별로 확인한다.
- Linux Python 3.12.14·3.13.5 locked Ruff와 Pyright Strict, pytest 각각 141건, Chromium 통합 1건과 레거시 Node 199건을 통과했다. v1–v10 체크섬 일치, v10 등록 DB 업그레이드, v11 백업 격리 복구를 검증했다. [원격 CI](https://github.com/zae-park/zae-vis/actions?query=branch%3Adev)
- 변환과 비호환 개념 변경, 장기 staging/reclassification, Evolution Center, 실제 LLM/MCP/RAG는 후속 범위다. 독립 검토 전까지 CURRENT를 전진시키지 않는다.

### P2-06 독립 검토 보완

- 기준 구현 `ea5187722a1281a49b13e910f21b9edacd6f1e5d`, 검토 인계 `0aa7d44249006eaea8d71893ac8cd5a9077afe02`. Registry 멤버십과 스키마 조회를 연결했다. 명시적 USER bootstrap은 v10 기준선과 신규 초기화에서 동일하게 해석하고 이후 ADD는 실행 승인 이력을 요구한다.
- 실행 정책 v2는 저장된 provenance의 조상까지 실제 managed digest 및 모든 관찰 locator를 확인한다. root 8개, 대상 64개, 참조 128개, 파일당 256 KiB·합계 1 MiB로 제한한다. 이전 실행 계획은 새 검토가 필요하다.
- scoped workflow 읽기에 legacy 제안 상태, 실행 승인과 실행 상태를 함께 제공한다. 기존 결정과 적용 이력을 보존한다. [ADR-0016](adr/0016-atomic-additive-concept-activation.md)
- Python 3.12.14·3.13.5 locked Ruff, Pyright Strict 및 pytest 각각 155건, Chromium 1건과 Node 199건을 통과했다. v1–v11 checksum 11개 일치. 추가 migration 없이 v10→v11, fresh bootstrap, workspace 격리와 ancestor 증거 실패를 확인했다. [원격 CI](https://github.com/zae-park/zae-vis/actions?query=branch%3Adev)

### P2-06 보완 재검토

- [feb58d7 재검토](../handoff/reviews/P2-06-feb58d7.md)에서 활성화 테스트 16건 통과. macOS Python 3.12와 데스크톱 CI 대기로 BLOCKED. 최종 결과 확인 후 재판정한다.

### P2-06 최종 PASS 및 P2-07 설계

- [보완 검토](../handoff/reviews/P2-06-feb58d7.md)에서 동일 SHA의 Python 2차 및 기존 CI 3차 성공을 확인했다. 실행 전 취소된 macOS 작업만 재시도했다.
- [P2-07 설계안](adr/0017-manual-review-ui.md)과 [인계](../handoff/CURRENT.md)를 작성했다. 문서 링크와 변경 형식을 검사했다. 화면·API 구현과 해당 테스트는 후속 작업이다.

### P2-07 수동 검토 구현

- 지식 후보 검토와 개념 변경 화면, 권한별 목록과 상세, 수동 제안 및 계획의 승인·적용 API를 추가했다. 기존 서비스와 승인 트랜잭션을 재사용한다. [HTTP 계약](interface-contract.md) 및 [실행 방법](frontend-spec.md)
- Python 3.12와 3.13에서 locked Ruff·strict Pyright 통과, pytest 각각 156건 통과와 브라우저 전용 1건 건너뜀. 별도 Chromium 실행은 Architecture와 수동 검토 2건 통과. 360·768·1440px에서 합성 화면을 확인하고 적용 응답 유실 시 영수증으로 복구했다. wheel 정적 파일 검사와 Node 199건 통과.
- 미리 준비한 정의의 ADD만 지원한다. 원본 수집, 정의 편집, 자동 탐지, 의미 변경, 데이터 변환은 포함하지 않는다. 다음 단계는 동일 구현 SHA의 CI 확인 및 독립 검토다.

### P2-07 독립 검토 · FAIL

- [검토 기록](../handoff/reviews/P2-07-7b9c42e.md)에서 기존 테스트 2건과 CI 성공을 확인했다. 충돌 승인 오표시와 후속 조회 실패 시 처리 결과 유실을 재현했다. 두 건 보완 및 회귀 검증 전까지 P2-08 전환을 보류한다.

### P2-07 R1·R2 보완 구현

- [검토 기준](../handoff/CURRENT.md)에 따라 기존 지시를 보존하고 영수증의 실제 처리 결과와 화면 갱신 오류를 분리했다. 충돌 시 정본 미변경과 사유를 표시한다. 조회 재시도는 읽기만 수행하고 범위 전환과 권한 상실 시 결과를 지운다. 서버 계약과 권한은 유지했다.
- 수정 전 Chromium 회귀 4건에서 오표시와 영수증 유실을 재현했다. 수정 후 합성 브라우저 검증을 켠 Python 3.12·3.13 전체 pytest 각 162건, Ruff·strict Pyright, Node 199건, wheel, 별도 브라우저 검사 7건이 통과했다.
- 구현 SHA의 CI와 재검수 자료는 별도 개발 결과에 기록한다. P2-08은 시작하지 않는다.

### P2-07 독립 검수 종료 및 P2-08 설계 등록

- [보완 독립 검수 PASS](../handoff/reviews/P2-07-ff02409.md)를 확인했다. [P2-08 설계](adr/0018-llm-extraction-evaluation.md)와 [작업 순서](../handoff/CURRENT.md)를 등록했다. 첫 단위는 제공자 계약과 Fake다.
- 문서 내부 링크와 JSON 예시, 변경 형식을 검사했다. 구현, 실제 모델 평가, 애플리케이션 테스트는 이번 문서 작업에 포함하지 않았다. 자연어 후보 직접 승격과 외부 호출은 별도 판단이 필요하다.

### P2-08 오프라인 추출 구현 · 독립 검수 대기

- a–b에서 불변 제공자 계약과 Fake, 엄격한 구조 검증 및 인용 대조를 구현했다. c에서 사용자 전용 미리보기와 기존 검증을 연결했다. 모델 후보는 미확정이며 제출은 수동 원본을 다시 확인한 뒤에만 가능하다.
- d–f에서 [합성 평가 24건과 재현 방법](../../backend/tests/fixtures/llm/README.md), 권한 회수·철회 및 실패 회귀, 메모리 기반 호환 코덱 비교를 추가했다. 외부 제공자와 실제 사용자 자료는 사용하지 않았다.
- 로컬 locked Python 3.12와 3.13에서 Ruff와 Pyright 통과, pytest 각 181건 통과. wheel 정적 자산 검사, 별도 Chromium 8건, 서버 199건 통과. 원격 CI는 구현 SHA별 개발 인계에 기록한다. 독립 검수 전 P2-09는 시작하지 않는다.

### P2-08 독립 검수 FAIL

- [bc2b855 검수](../handoff/reviews/P2-08-bc2b855.md)에서 원격 CI 성공과 로컬 Chromium 포함 181건 통과를 확인했다. 추가 반례에서 위조 인용의 보류 오채점과 호환 응답 index 타입 오류를 재현했다. 두 항목 보완 후 재검수한다.

### P2-08 보완 구현 · 독립 재검수 대기

- [R1·R2](../handoff/reviews/P2-08-bc2b855.md)를 보완했다. 평가기는 두 제공자의 명시적 보류만 채점하며 인용 검증으로 폐기된 예측이 있으면 평가를 중단한다. 호환 코덱은 정수 0만 index로 허용한다.
- 추가 회귀 9건 중 수정 전 6건 실패, 수정 후 9건 통과. Python 3.12와 3.13 각각 locked Ruff·Pyright 통과, Chromium 포함 pytest 각 190건 통과. wheel 자산 검사, 별도 Chromium 8건과 서버 199건도 통과했다.
- 공개 미리보기와 권한·수동 승인 경계를 유지했다. 원격 CI는 구현 SHA별 결과에 기록한다. 독립 재검수 전 P2-09는 보류한다.

### P2-08 보완 재검수 PASS 및 P2-09 설계 검토

- [1fd2021 재검수](../handoff/reviews/P2-08-1fd2021.md)에서 Chromium 포함 190건과 추가 반례 12건이 통과했다. 동일 SHA의 두 CI 성공을 확인했다.
- [P2-09 검토안](phase2-exit-design.md)에 승인 경계, 실패·재시도·격리 복원 절차와 I01–I12 검증 계획을 정리했다. P2-09 구현이나 종료 검증은 실행하지 않았다.

### P2-09 통합 구현 · 종합 검토 대기

- [통합 테스트](../../backend/tests/test_phase2_integration.py)에서 HTTP 검토·정정, 별도 ADD 승인, 실패 롤백과 재시도, 재기동 및 격리 복원을 연결했다. 다른 workspace와 철회·권한 회수, 정정 경쟁도 검증했다.
- 복원본은 명령 실행기 차단을 유지하고 읽기 전용으로 대조했다. 운영 API와 스키마는 변경하지 않았다.
- 로컬 Python 3.12·3.13 각각 locked Ruff·Pyright와 Chromium 포함 pytest 193건 통과. wheel 검사, 별도 Chromium 8건 및 서버 199건 통과. 구현 2e9ad20의 [원격 CI 13개 작업 성공](../handoff/results/P2-09-2e9ad20.md)과 [I01–I12 검증 범위](phase2-exit.md)를 기록했다. Phase 2 종료와 다음 Phase 진입은 결정하지 않았다.

### P2-09 종합 검수 FAIL · 보완 대기

- [종합 평가](../handoff/reviews/P2-09-2e9ad20.md)에서 Chromium 포함 193건 통과와 구현 SHA의 CI 성공을 확인했다. 별도 HTTP 대조에서 READ 회수 후 반려·작성자 철회가 기록됐고 승인 요청으로 제안 존재 여부가 구분됐다. 두 항목 보완 후 재검수한다.

### P2-09 권한 회수 보완 · 재검수 대기

- 새 승인·반려·작성자 철회에 범위와 계보 READ 검사를 적용했다. [I01·I06](phase2-exit.md)과 서비스·HTTP 회귀 11건을 갱신했다. 수정 전 7건 실패, 수정 후 11건 통과.
- 로컬 locked Python 3.12·3.13에서 각각 Ruff·Pyright 및 Chromium 포함 pytest 204건 통과. wheel 검사, 별도 Chromium 8건과 서버 199건 통과. 원격 CI는 구현 SHA별 인계 결과에 기록한다.

### P2-09 보완 재검수 PASS

- [개발 결과](../handoff/results/P2-09-dad58fe.md)와 [재검수](../handoff/reviews/P2-09-dad58fe.md)를 기록했다. 별도 대조에서 기준 5건 실패·2건 통과, 구현 7건 통과. 동일 구현 SHA의 두 CI가 성공했다. 제한 사항을 명시한 Phase 2 종료를 권고하며 단계 전환은 결정 대기다.

### Phase 2 종료 및 v0.2.0 준비

- 사용자 승인에 따라 [합성·로컬 범위에서 종료](phase2-exit.md)했다. [Phase 3 설계 초안](phase3-design.md)을 기록했다.
- 데스크톱 설치 파일과 별도로 Python wheel을 릴리스에 포함한다. 0.2.0 locked 동기화, wheel 빌드 및 브라우저 자산 검사를 통과했다. 배포 검증은 main의 CI와 릴리스 자산을 기준으로 한다.

### Phase 3 기획 확정 및 P3-01 구현 · 독립 검수 대기

- [12개 단위 기획서](phase3-design.md)와 [공통 요청](adr/0019-agent-contract.md), [신원](adr/0020-agent-identity.md), [권한](adr/0021-agent-grants.md) 결정을 기록했다. 인증·권한 구현은 P3-02와 P3-03에 남아 있다.
- v1.0 요청 여섯 종류, 엄격한 파서와 버전 선택, [JSON Schema](../../backend/tests/fixtures/agent-v1.0.schema.json) 및 기존 제안 변환을 추가했다. 실행 경로와 기존 HTTP·DB는 변경하지 않았다.
- 신규 31건 포함 Python 3.12·3.13 각각 locked Ruff·Pyright와 pytest 235건 통과. 서버 199건, 별도 Chromium 8건 및 wheel 검사도 통과했다. 원격 CI는 구현 SHA별 인계에서 기록한다. 지원 제품과 실제 연동은 아직 검증하지 않았다.

### P3-01 독립 검수 FAIL

- [06b89b6 검수](../handoff/reviews/P3-01-06b89b6.md)에서 기존 235건과 두 CI 성공을 확인했다. 별도 18건 중 8건이 Python 3.12와 3.13에서 동일하게 실패했다. 숫자 손실, JSON 왕복 후 제안 해시 충돌과 UUID 형식 차이를 보완한 뒤 재검수한다.

- P3-01 보완 · 첫 파싱에서 숫자 손실을 거부하고 정수형 사실을 정규화했다. UUID 문법과 협상 입력을 제한했다. Linux Python 3.12·3.13 각각 locked Ruff·Pyright 및 262건, Chromium 별도 8건, wheel과 Node 199건 통과. 구현 SHA의 CI 및 재검수 대기.

- [P3-01 재검수 PASS](../handoff/reviews/P3-01-0c170b8.md). 별도 31건과 두 CI 성공. [P3-02 설계](adr/0020-agent-identity.md) 및 [구현 지시](../handoff/CURRENT.md)를 등록했다. 신원 서비스는 구현 대기다.

- P3-02 · [로컬 신원 서비스](adr/0020-agent-identity.md)와 합성 검증 10건을 추가했다. Linux Python 3.12·3.13 각각 locked Ruff·Pyright·pytest 272건, Chromium 별도 8건, wheel, Node 199건 통과. POSIX만 발급하며 Windows는 ACL 확인 전 거부한다. 제품 연결은 미구현이다. 동일 SHA CI와 독립 검수 대기.

- [P3-02 구현 8d0d436 인계](../handoff/results/P3-02-8d0d436.md) · 동일 SHA 두 CI 13개 성공. 독립 검수 대기.

- [P3-02 독립 검수 FAIL](../handoff/reviews/P3-02-8d0d436.md) · 기존 신원 테스트 10건과 CI 성공. 별도 8건 중 3건에서 인증 이후 호출자 오류가 신원 거부로 바뀌었다. 오류 처리 범위 보완 및 재검수 대기.

- P3-02 R1 · 읽기 전용 등록부 잠금 해제 후 호출자 오류를 보존한다. Python 3.12·3.13 각각 locked Ruff·Pyright·pytest 277건 성공. 동일 SHA CI와 재검수 대기.

- [P3-02 재검수 PASS](../handoff/reviews/P3-02-3763b63.md). [P3-03 권한 설계](adr/0021-agent-grants.md) 확정.

- P3-03 · 서버 관리형 READ·PROPOSE, 쓰기 잠금 이후 인증과 계보 검사, 읽기 완료 시 권한 재확인을 구현했다. Linux 3.12·3.13 각각 locked Ruff·Pyright·pytest 282건 통과. 공개 전송은 미연결이다. CI와 독립 검수 대기.

- [P3-03 검수 PASS](../handoff/reviews/P3-03-0b678ff.md). P3-04 설계를 인계 지시서에 등록했다.

- P3-04 · [공개 결과 및 오류](adr/0022-agent-results.md)를 구현했다. Linux 3.12·3.13 각각 locked Ruff·Pyright·pytest 284건 성공. 전송 미연결. 동일 SHA CI와 독립 검수 대기.

- [P3-04 검수 PASS](../handoff/reviews/P3-04-4ea192f.md). P3-05 설계를 인계 지시서에 등록했다.

- P3-05 · 명시적 로컬 HTTP 경로 및 Uvicorn 통합 검증. Linux 3.12·3.13 각각 locked Ruff·Pyright·pytest 286건 통과. 클라이언트는 아직 미연결이며 CI와 검수 대기.

- [P3-05 검수 PASS](../handoff/reviews/P3-05-b19fd82.md). P3-06 설계를 인계 지시서에 등록했다.

- P3-06 · 프로필 기반 CLI와 실제 subprocess 테스트 구현. Linux 3.12·3.13 각각 locked Ruff·Pyright·pytest 288건 및 wheel 검증 성공. Windows 발급 제한 유지. CI와 검수 대기.

- [P3-06 검수 PASS](../handoff/reviews/P3-06-f40b81b.md). P3-07 설계를 인계 지시서에 등록했다.

- P3-07 · MCP stdio 어댑터와 취소·종료 테스트. Linux 3.12·3.13 각각 locked Ruff·Pyright·pytest 290건 및 wheel 통과. 제품별 검증과 CI·검수 대기.

- [P3-07 검수 PASS](../handoff/reviews/P3-07-682552a.md). P3-08 설계를 인계 지시서에 등록했다.

- P3-08 · 지원 연산·경로·제품별 근거·현재 권한을 분리했다. Linux 3.12·3.13 각각 locked Ruff·Pyright·pytest 291건 성공. 제품 목록은 실측 전까지 비워 둔다. CI 및 검수 대기.

- [P3-08 검수 PASS](../handoff/reviews/P3-08-298c9a4.md). P3-08A 설계를 인계 지시서에 등록했다.

- P3-08A · 데스크톱에 구독 계정 CLI 전용 선택을 추가했다. Linux Node 201건, Python 3.12·3.13 각각 locked Ruff·Pyright·pytest 291건 통과. Flutter는 CI 검증 대기다. 로그인 확인은 결제 자격 보증이 아니다.

- P3-08A 4afc065 CI · Flutter 99건 통과, 1건 실패. 상세 로그 접근 제한으로 원인 미확정. 설정 위젯 검사에 스크롤과 구독 모드 저장 요청 검증을 추가했다.

- [P3-08A 검수 PASS](../handoff/reviews/P3-08A-977307a.md). P3-09 설계를 인계 지시서에 등록했다.

- P3-09 · 패키지 내보내기에서 중첩 원본 READ와 보호 상태를 검사한다. USER 승인 반입과 AGENT 제안을 독립 검증했다. Linux Python 3.12·3.13 각각 locked Ruff·Pyright·pytest 293건 통과. CI와 독립 검수 대기.

- [P3-09 검수 PASS](../handoff/reviews/P3-09-febe0ad.md). P3-10 설계를 인계 지시서에 등록했다.

- P3-10 · 관리 USER 전용 연결 관리와 범위 변경 시 출력 폐기 구현. Linux Python 3.12·3.13 각각 locked Ruff·Pyright·Chromium 포함 295건 및 wheel 검사 성공. CI 및 독립 검수 대기.

- [P3-10 검수 PASS](../handoff/reviews/P3-10-3229ee1.md). P3-11 설계를 인계 지시서에 등록했다.

- P3-11 · [실제 두 MCP 제품](capabilities.md)으로 Linux 3.12·3.13 각각 locked Ruff·Pyright·pytest 296건 성공. Codex·Claude 구독은 별도 범위다. CI와 독립 검수 대기.

- [P3-11 검수 PASS](../handoff/reviews/P3-11-7109e92.md). P3-11A 설계를 인계 지시서에 등록했다.

- P3-11A · [양방향 계정 연결 안내](capabilities.md)와 앱별 설정 복사를 추가했다. Linux Python 3.12·3.13 각각 두 외부 MCP 제품과 Chromium 포함 locked Ruff·Pyright·pytest 296건 및 wheel 성공. 실제 구독 과금 미검증. CI와 독립 검수 대기.

- [P3-11A 검수 PASS](../handoff/reviews/P3-11A-70166c3.md). P3-12 설계를 인계 지시서에 등록했다.

- P3-12 · [I01–I12 종료 대조](phase3-exit.md)와 유실 응답 복구 테스트를 추가했다. Linux Python 3.12·3.13 각각 외부 제품 실측 포함 locked Ruff·Pyright·pytest 297건, Chromium 별도 9건, wheel, Node 201건 성공. 동일 SHA CI 및 독립 검수 대기.

- [P3-12 종료 검수 PASS](../handoff/reviews/P3-12-120bd29.md) · 구현 120bd29 양 CI 13개 성공, 재검증 각각 29건 성공. Phase 3 로컬 접근 범위 종료. 배포와 Phase 4는 미착수.

- [Phase 3 연결 UX 검토](../handoff/reviews/P3-UX-ae4bcd5.md) · 권한 범위 보존, 변경 결과 안내, 구독 모드 전환 보완 권고.

- P3-UX-01–04 · [검토](../handoff/reviews/P3-UX-ae4bcd5.md) 후 권한 행 편집과 변경 검토, 앱별 설정 안내, 구독 전용 순서 보존과 복구 안내를 구현했다. 로컬 Ruff·Pyright 성공, pytest 289건 성공 및 8건 생략, 별도 Chromium 9건과 Node 203건 성공. Flutter SDK 다운로드가 차단되어 위젯 검증은 CI 대기. 독립 검수 전.

- P3-UX-04 재검증 · 723d068 전체 로컬 pytest 297건 성공. GitHub Flutter 위젯 98건 통과, 2건 실패. 순서 펼침 상태를 명시적으로 유지하고 접힌 상태와 펼친 상태에서 선택 대상이 중복되지 않도록 변경. CI 실패 위치를 주석으로 남기고 다시 검증한다.

- [P3-UX 개발 결과](../handoff/results/P3-UX-a4bde6c.md) · a4bde6c에서 로컬 전체 pytest 297건, 양 CI 13개 성공. Flutter 분석·테스트 및 웹·Windows·macOS 빌드 성공. 독립 검수 대기.

- v0.3.0 배포 준비 · Phase 3 로컬 접근 및 연결 UX를 포함한다. 앱과 wheel 버전을 맞추고 uv lock 검사, wheel 빌드 및 자산 검증을 통과했다. main 통합 PR과 릴리스 CI 확인 대기.

- 배포 CI 최적화 · 동일 실행의 웹과 네이티브 결과를 사용해 설치 파일을 만들고 MinSync 바이너리가 있으면 Rust 빌드 도구 설치를 생략한다. YAML 및 macOS 셸 문법 확인. dev 수동 설치 검증은 릴리스를 게시하지 않는다.

- [v0.3.0](https://github.com/zae-park/zae-vis/releases/tag/v0.3.0) · main 04b33cf에서 macOS arm64, Windows x64 및 Python wheel 공개 확인. 후속 dev d2a8dd1 [설치 검증](https://github.com/zae-park/zae-vis/actions/runs/50632061801)에서 두 플랫폼 모두 기존 빌드 재사용, MinSync 도구 설치 생략 및 패키징 성공. 게시 작업은 제외했다. 설치 후 기기 실측은 미수행. 다음 main 통합 시 적용.

- [Phase 4 작업 맥락 조립 설계](phase4-design.md) · 검색 독립 필수 상태, 출처·권한 재검증, 예산 및 1.1 전송 계획을 7단계로 나눴다. [P4-01](../handoff/CURRENT.md) 구현 전. [개인 지식 서버 운영](../../TODO.md)은 Phase 7 검토로 보류했다. 문서 링크와 합성 JSON 형식 검증만 수행했다.

- Phase 4 상세 설계 · [호출 시점·압축 복원·수용량](phase4-client.md)과 검수 C01–C10을 추가했다. 미출시 예산 필드를 budget_bytes로 명확히 하고 [P4-01](../handoff/CURRENT.md) 범위를 갱신했다. 기존 종료 검수는 P4-09로 이동했다. 링크·예시 요청 일치·단계 및 검수 ID 대조 완료. 구현과 제품 실측은 미착수다.

- P4-01 · Application 내부 맥락 요청·조립물·실패 값과 합성 테스트를 추가했다. 공개 1.0 계약 유지. locked Ruff·Pyright, 맥락 및 기존 계약 테스트 80건 성공. 전체 회귀·동일 SHA CI 및 독립 검수 대기.

- [P4-01 개발 결과](../handoff/results/P4-01-a189c03.md) · a189c03 로컬 전체 319건 및 CI 13개 성공. 독립 검수 대기.

- [P4-01 검수 PASS](../handoff/reviews/P4-01-a189c03.md). [P3-UX 누락 검수 FAIL](../handoff/reviews/P3-UX-a4bde6c.md) 후 권한 교체의 기존 목록 확인과 중복 입력 차단을 추가했다. Chromium 두 창 회귀 성공. 전체 CI 및 재검수 대기.

- [P3 UX 재검수 PASS](../handoff/reviews/P3-UX-8d58de7.md) · 319건 및 양 CI 성공. P4-02 범위 해석 착수.

- P4-02 · 인증된 조상 READ, 정본 범위 및 판 검사와 반환 전 재조회 구현. SQLite 범위·회수·순환 3건 성공. 전체 CI 및 검수 대기.

- [P4-02 독립 검수 PASS](../handoff/reviews/P4-02-8227695.md) · 8227695 322 passed in 85.22s (0:01:25). 동일 SHA 양 CI 성공.

- P4-03 · 유효 규칙과 고정 결정 및 공개 상태 조립. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- P4-03 · 판 누락 거절과 정수 우선순위 정규화. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- [P4-03 독립 검수 PASS](../handoff/reviews/P4-03-12b253d.md) · 12b253d 326 passed in 90.39s (0:01:30). 동일 SHA 양 CI 성공.

- P4-04 · 정규 JSON 바이트와 필수·선택 묶음 경계 검증. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- P4-04 · 동일 고정 결정 중복 제거와 상충 거절. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- [P4-04 독립 검수 PASS](../handoff/reviews/P4-04-e853aab.md) · e853aab 328 passed in 87.78s (0:01:27). 동일 SHA 양 CI 성공.

- P4-05 · 선택 근거 및 체크포인트 조회와 재검증. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- P4-05 · 색인 장애와 개별 후보 손상 구분. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- [P4-05 독립 검수 PASS](../handoff/reviews/P4-05-562b485.md) · 562b485 330 passed in 87.85s (0:01:27). 동일 SHA 양 CI 성공.

- P4-06 · 공통 에이전트 요청 1.1 및 get_context 공개. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- P4-06 · MCP 오류 한도와 CLI 버전 및 최초 인증 처리 보완. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- [P4-06 독립 검수 PASS](../handoff/reviews/P4-06-1b06ca7.md) · 1b06ca7 334 passed in 90.50s (0:01:30). 동일 SHA 양 CI 성공.

- P4-07 · 시작과 갱신 및 변경 확인을 위한 로컬 참조 호출자. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- P4-07 · 첫 요청 제한 및 취소와 동시 조회 격리. 대상 회귀 성공. 전체 CI 및 독립 검수 대기.

- [P4-07 독립 검수 PASS](../handoff/reviews/P4-07-2cc02a1.md) · 2cc02a1 337 passed in 86.68s (0:01:26). 동일 SHA 양 CI 성공.

- P4-08 동의 기반 선택 복원과 모델 전달 전 토큰 검증

- P4-08 요청 범위와 복원 세대 대조 및 구버전 안내 보완

- [P4-08 독립 검수 PASS](../handoff/reviews/P4-08-9d9c74a.md) · 9d9c74a 342 passed in 94.00s (0:01:33). 동일 SHA 양 CI 성공.

- P4-09 두 프로필의 권한 회수와 재시작 및 정본 무변경 종료 검증

- [P4-09 독립 검수 PASS](../handoff/reviews/P4-09-21a4900.md) · 21a4900 345 passed in 104.86s (0:01:44). 동일 SHA 양 CI 성공.

### Phase 4 블로그 인계 및 Phase 5 설계 초안 (2026-12-22 KST)

- Phase 4 종료 검수 범위를 바탕으로 [블로그 제출 v4 #14](https://github.com/zae-park/zae-park.github.io/issues/14)를 등록했다. 필수/참고 맥락, 예산, 갱신과 복원 메커니즘 및 미검증 외부 모델 행동을 구분했다. 작성·배포는 별도 편집 단계다.
- [Phase 5 설계 초안](phase5-design.md)에 P5-01~P5-10, 기존 계약 재사용, 최소 작업 권한, lease/fence 복구, 근거·UI, 실제 모델 기반 두 에이전트 실증 및 H01~H12를 정리했다. 설계 검토 단계이며 구현은 승인 이후 CURRENT에 지정한다.
- 문서·블로그 제출만 변경했다. 애플리케이션 테스트는 실행하지 않았다. Phase 4 dev PASS 및 main 별도 승인 원칙을 유지한다.

### 에이전트 독립적 관찰 및 Computer Use 확장 경계

- 사용자 설계 요청에 따라 [확장 경계](agent-observation-boundary.md)를 추가하고 [Phase 5 설계](phase5-design.md), [로드맵](roadmap.md), [아키텍처](architecture.md)와 [설계 원칙](README.md)을 일치시켰다. Computer Use는 수집 경로이며 실행 엔진/래퍼 또는 신규 지식 유형이 아니다. Observation→Event, Evidence→Artifact Version, 의미→기존 Knowledge Lifecycle로 매핑한다.
- P5-01, P5-04 및 H08에 코드 외 합성 관찰/문서 근거와 동일 인계 계약 검증을 명시했다. 기존 P5-09/H11 실제 에이전트 PoC와 P4 종료 판정은 유지한다. P6는 공통 수집 포트/명시 제출, 권한·민감정보·선택 보존·계보·실패 검증, P7은 인증 원격 접근, P8은 멀티모달 locator/추출·검색 평가로 분리했다. 신규 API/DB/collector 및 실제 제품 자동 수집은 미구현이다.
- 문서만 보완했다. 애플리케이션 테스트는 실행하지 않았으며 활성 P5 작업은 사용자 착수 승인 이후 지정한다. main 변경 없음.

### Phase 5-00 선행 근거 검증 설계 (2026-12-22 KST)

- [P5-00 상세 설계](phase5-00-design.md), E00–E08 및 [Phase 5 백로그](phase5-design.md) 갱신. 정적 검토에서 Agent/Context의 storage 메타데이터와 실제 관리 바이트 검증의 차이, Task/Checkpoint/Handoff의 현재 근거 검증 경계를 선행 보완 대상으로 기록했다. 실제 결함 재현 및 구현은 P5-00 착수 후 수행한다.
- 기존 Phase 4 PASS와 P5-01~P5-10/H01~H12 유지. P5-00 구현 SHA의 전체 CI 및 별도 독립 PASS 후 P5-01 진입. 비코딩 합성 근거 검증 포함; Computer Use 수집 및 멀티모달은 기존 후속 범위 유지.
- 문서 변경만 수행, 애플리케이션 테스트 미실행. 사용자 착수 승인 전 활성 작업 없음. main 변경 없음.

- P5-00 E00 · 50c0b19에서 신규 test_current_evidence.py와 기존 test_extraction.py를 함께 실행했다. 기존 추출 검사 15건 통과. 수정 전 신규 9건 실패. 같은 크기로 바꾼 원본이 Context에 남았고 누락·동일 크기 변경·범위 해시 불일치·미지원 locator·외부 참조·redaction·철회·링크가 파생 작업에 허용됐다. 기존 verify_sources는 메타데이터, _validate_artifacts는 범위와 READ만 확인하며 offer는 checkpoint의 판만 대조했다.
- P5-00 · SQLite 현재 근거 검증과 관리 파일 범위 해시를 Context·Agent·Task·Checkpoint·Offer·Accept에 적용했다. 신규 legacy import의 관찰 범위를 whole로 명시하고 기존 재시도와 이력을 보존했다. 수정 전 재현 9건과 인계·HTTP·Chromium 대상 검증 통과. 동일 SHA 전체 검증 및 독립 검수 대기.
- P5-00 [469f6c4 독립 검수 FAIL](../handoff/reviews/P5-00-469f6c4.md) 후 artifact_version_source와 knowledge_source의 순번 검사를 공유했다. 누락 시 필수 규칙 차단, 선택 근거 제외, 완료 명령 전체 롤백 회귀를 추가했다. 동일 SHA 재검증 대기.

- [P5-00 보완 결과](../handoff/results/P5-00-41e29bd.md) · 41e29bd Python 3.12 및 3.13 각 367건, 서버 203건, 양 CI 성공. 독립 재검수 기록 대기.

- [P5-00 독립 재검수 PASS](../handoff/reviews/P5-00-41e29bd.md) · 41e29bd에서 계보 누락 반례와 회귀 107건이 통과했다. 동일 SHA의 양 CI 성공을 확인했다. P5-01 미착수.

### P5-01 상세 설계 확정 (2026-12-26 KST)

- 기준 dev `29dd37ec43b645a3b700bba336d9bb9621033d1b`, [P5-00 독립 PASS](../handoff/reviews/P5-00-41e29bd.md) 및 구현 동일 SHA의 양 CI 성공 확인. [P5-01 상세 계약](phase5-01-design.md): Agent 1.2 신규 13개 연산, 기존 7개 상속, strict 요청/결과 스키마, task 정확 범위 6개 권한, versioned evidence 및 제한 조회, owner/lease/fence/USER 복구, receipt/실패 정책과 A01–A12 수용 기준. 정본 migration v1–11 보존; 별도 private profile DB의 additive task_permissions는 P5-02 범위.
- 사용자 승인에 따라 P5-01 계약/fixture/합성 테스트 구현만 활성화한다. 현재 공개 1.0/1.1 및 Command/HTTP/CLI/MCP 실행 경로, Grant·DB와 cap 광고 변경 금지. P5-02는 독립 PASS 이후, 실제 1.2 공개는 P5-06. 기존 Phase 5 목표/범위와 H01–H12 유지. 이번 등록은 문서만 변경; 새로운 애플리케이션 테스트는 미실행. main 변경 없음.

- P5-01 · [ADR-0024](adr/0024-agent-task-contract.md)와 비실행 1.2 parser·결과 DTO, 스키마 두 개, 합성 예제 및 권한·재시도 정책 표를 작성했다. 대상 pytest 101건과 locked Ruff/Pyright 통과. 공개 버전·실행 경로·DB·lock 변경 없음. 정확 SHA의 전체 테스트와 CI 확인 후 결과 등록 및 독립 검수 대기. P5-02 미착수.

- [P5-01 구현 결과](../handoff/results/P5-01-ce74cf0.md) · ce74cf0의 locked Ruff·Pyright, Python 3.12·3.13 각 468건, 서버 203건과 동일 SHA 양 CI 성공. 독립 검수 대기. CURRENT 유지, P5-02 미착수.

- [P5-01 독립 검수 FAIL](../handoff/reviews/P5-01-ce74cf0.md) · ce74cf0 동일 SHA 양 CI 성공, 독립 정상 22쌍 통과. 성공 receipt에서 revision 생략/불일치 허용 및 exact task 범위 없는 capability action 반례 확인. F01–F03 보완 후 재검수; 신규 실행 경로 미개방 유지. 독립 환경 pytest 미설치 및 Pydantic lock 버전 차이로 전체 독립 재실행하지 못했다. P5-02 착수 금지.

- P5-01 보완 · [F01–F03](../handoff/reviews/P5-01-ce74cf0.md) 수정 전 반례 8건 재현. 작업 영수증 판 결합, 작업 범위별 권한 표시, 수락 가능 인계의 체크포인트 상세를 보완했다. [ADR-0024](adr/0024-agent-task-contract.md)와 스키마·예제를 갱신했다. 계약 147건 및 locked Ruff·Pyright 성공. 동일 SHA 전체 검증과 독립 재검수 대기.

- [P5-01 보완 개발 결과](../handoff/results/P5-01-e271a42.md) · e271a42에서 F01–F03 반례 8건 차단, Python 3.12·3.13 각 514건, 서버 203건, 양 CI 성공. 공개 실행 경로 변경 없음. 독립 재검수 대기, P5-02 미착수.

- [P5-01 독립 재검수 PASS](../handoff/reviews/P5-01-e271a42.md) · e271a42의 양 CI 성공. 정상 계약 30쌍, 이전 반례 8개 차단, 추가 104개 사례 독립 검증. F01–F03 해소, 비실행 계약 및 공개 1.0/1.1 유지. 전체 locked 독립 재실행은 환경 제약으로 미수행(정확 SHA CI 대조). P5-02 내부 Application adapter/좁은 task 권한 및 receipt 조회 착수 가능. 실제 공개는 P5-06.

### P5-02 내부 Task 권한과 영수증

[ADR-0025](adr/0025-task-permissions.md)에 정확한 여섯 권한, 관리 USER의 전체 교체 및 재시작 후 재승인, SQLite 잠금 순서를 기록했다. 신규 전이는 거부하고 실제 쓰기 검증은 테스트에 격리했다. 전체 시험과 구현 SHA별 CI 결과는 별도 인계에 기록한다. 독립 검수 전 P5-03은 대기한다.

[P5-02 개발 결과](../handoff/results/P5-02-8878731.md) — 구현 `8878731`의 Python 3.12·3.13 각 534개, 레거시 서버 203개 및 두 CI 워크플로가 통과했다. 독립 검수 대기.

- [P5-02 독립 검수 FAIL](../handoff/reviews/P5-02-8878731.md) · 8878731 동일 SHA 양 CI 성공. 실제 v11 SQLite/private registry 독립 합성 검증에서 정상 승인·receipt 재조회 성공, F01(무효 근거 제거/교체의 전·후단 차단), F02(metadata-only 인계 종료 롤백), F03(무관한 최신 판 때문에 과거 정상 receipt 재생 불가) 확인. B05/B06/B08 보완과 재검수 필요. 전체 locked 독립 재실행은 환경 제약으로 미수행. 기존 설계 §3–6 유지, P5-03 및 실제 1.2 실행 미개방. 보완 지시는 CURRENT.md.

### P5-02 독립 검수 보완

F01–F03 반례 15개가 기존 구현에서 실패하는 것을 확인했다. [ADR-0025](adr/0025-task-permissions.md)에 갱신 결과의 근거 검증, 인계 종료 메타데이터 검사, 과거 영수증의 참조 범위를 구분했다. 실제 쓰기는 합성 테스트에 한정하며 구현 SHA별 전체 검사 결과는 별도 인계에 기록한다. 독립 재검수 대기.

[P5-02 보완 결과](../handoff/results/P5-02-89daa5d.md) — 구현 `89daa5d`의 관련 테스트 38개, Python 3.12·3.13 전체 각 552개, Node 203개와 두 CI가 통과했다. 독립 재검수 대기.

- [P5-02 독립 재검수 FAIL (F02a 한정)](../handoff/reviews/P5-02-89daa5d.md) · 89daa5d 양 CI 성공. 원 F01–F03 반례 독립 SQLite 재실행 성공(권한 회수 포함). 추가 요청 역할×만료 시각 18건 중 4건에서 만료 시각/이후 source의 rejected와 target의 revoked가 expired receipt를 생성하는 계약 불일치. 실제 실행 미개방이며 expired는 양 당사자 허용이므로 효과 자체의 무단 탈취는 아님. 요청 역할 검사를 만료 판단과 분리하는 좁은 보완 후 재검수. 전체 locked 독립 재실행은 환경 제약으로 미수행. P5-03 미착수.

### P5-02 F02a 만료 시각의 인계 종료 권한

[재검수 반례](../handoff/reviews/P5-02-89daa5d.md)의 요청 역할 검사와 명시적 만료 시각 검사를 분리했다. 고정 UTC와 실제 SQLite 등록부를 사용한 18개 조합에서 수정 전 4개 실패를 재현했고 수정 후 18개가 통과했다. 실제 신규 전이는 계속 차단한다. 전체 회귀와 CI는 별도 인계에 기록하며 P5-03은 독립 재검수까지 대기한다.

[F02a 개발 인계](../handoff/results/P5-02-70e4ae6.md) — 구현 `70e4ae6`에서 Python 3.12·3.13 각 570개, Node 203개와 양 CI가 통과했다. 독립 재검수 대기.

- [P5-02 최종 독립 재검수 PASS](../handoff/reviews/P5-02-70e4ae6.md) · 70e4ae6 정확 SHA 양 CI 성공. 독립 SQLite/profile 18개 만료 경계 모두 통과(기존 4개 반례 차단, 거부 8개 dump 불변, 허용 10개 replay 및 회수 검증), 기존 F01–F03 재현 통과. 독립 전체 locked suite는 환경 제약으로 미실행. 공개 1.2 미개방. P5-03 내부 claim/renew/reacquire/own lease 및 명시 USER recovery/repair 착수 가능; P5-04 이후 실제 진행/인계 및 공개는 기존 계획대로 대기.

### P5-03 소유권, 임대와 로컬 USER 복구

[ADR-0026](adr/0026-task-lease-recovery.md)에 내부 획득·갱신·재획득과 본인 조회, 만료 후 담당자 재배정 및 무효 근거 제거 정책을 기록했다. 실제 SQLite와 사설 등록부를 사용하는 전용 테스트 41개와 레거시 Node 203개가 통과했다. 전체 회귀와 구현 SHA의 두 CI는 별도 인계에 기록한다. 독립 검수 전 P5-04는 대기한다.

[P5-03 개발 결과](../handoff/results/P5-03-b73f067.md) — 구현 `b73f067`의 Python 3.12·3.13 각 611개, Node 203개 및 양 CI 통과. C01–C10 독립 검수 대기.

- [P5-03 독립 검수 PASS](../handoff/reviews/P5-03-b73f067.md) · b73f067 정확 SHA 양 CI 성공. 독립 실제 SQLite Claim 경쟁, Lease 만료 경계, USER recovery/repair·receipt·권한 회수·강제 rollback 통과. Linux 별도 child의 Claim record 후 COMMIT 전 강제 종료에서도 dump 동일 및 같은 key 재시도 성공(단일 경계). 기존 F01–F03/F02a 18개 회귀 통과. 전체 locked suite는 독립 환경 제약으로 미실행. P5-04 내부 progress/finish/checkpoint/get_evidence 착수 가능; P5-05 인계 및 P5-06 공개 대기.

### P5-04 작업 진행·완료·체크포인트와 근거 조회

[ADR-0027](adr/0027-task-progress-evidence.md)에 내부 명령별 권한, 저장 결과 대조와 원자성, 기존 READ만 사용하는 근거 조회의 단일 파일 읽기 및 크기 제한을 기록했다. 신규 전용 테스트 65개와 Node 203개가 통과했다. 전체 검사와 구현 SHA의 CI는 별도 인계에 기록한다. 공개 1.2 및 실제 인계 전이는 닫아 두고 독립 검수까지 P5-05를 대기한다.

P5-04 최초 전체 회귀에서 새 근거 복원 시험의 백업 경로가 기존 임대 복원 시험과 겹쳤다. 전용 임시 디렉터리로 격리해 두 시험의 연속 통과를 확인했다. 최종 검수 대상은 이 수정을 포함한 구현 SHA다.

[P5-04 개발 결과](../handoff/results/P5-04-3d0e72d.md) — 최종 구현 `3d0e72d`의 Python 3.12·3.13 각 676개, Node 203개 및 양 CI가 통과했다. D01–D10 독립 검수 대기.

- [P5-04 독립 검수 PASS](../handoff/reviews/P5-04-3d0e72d.md) · 정확 SHA 양 CI 성공. 별도 실제 SQLite/등록부/관리 파일 검증에서 READ-only 조회·65536 bytes 경계·hash/철회, 동시 update 단일 성공, 체크포인트 Outbox 강제 실패 rollback, 완료 및 과거 receipt 재생 통과. 전체 locked suite는 독립 환경 제약으로 미실행, 정확 SHA CI 대조. P5-05 내부 인계 offer/accept/end/list/get 착수 가능; 공개 1.2 및 UI는 기존 단계까지 대기.

### P5-05 내부 작업 인계

[ADR-0028](adr/0028-task-handoff.md)에 따라 제안·수락·종료 및 목록·단건을 내부 TaskAdapter에 연결했다. 동일 등록부 잠금에서 양측 권한을 확인하고 수락 시 후속 판과 체크포인트를 원자적으로 기록한다. 공개 1.2와 복구본 실행 제한은 유지한다. E01–E10 독립 검수 대기.

[P5-05 개발 결과](../handoff/results/P5-05-94127ee.md) — 최종 구현 `94127ee`에서 Python 3.12·3.13 각각 731개, Node 203개 및 양 CI 통과. 독립 검수 대기.

- [P5-05 독립 검수 PASS](../handoff/reviews/P5-05-94127ee.md) — 정확 구현 SHA 양 CI 성공. 별도 SQLite/사설 등록부/관리 자료에서 두 수신자 동시 수락 단일 성공, Outbox 강제 rollback, source 권한 회수, 만료 경계 및 F02a 18개 실제 종료(원본 누락 포함), 가시 페이지/cursor, 완료 및 receipt replay 검증 통과. 전체 locked suite 및 강제 프로세스 종료 독립 재실행은 미수행(개발 기록/정확 SHA CI 확인). P5-06 opt-in loopback Agent 1.2 HTTP/CLI/MCP 공개 착수 가능; 실제 모델/client/UI 및 외부 실행은 기존 계획 대기.

### P5-06 Agent 1.2 로컬 HTTP·CLI·MCP

[ADR-0029](adr/0029-agent-loopback.md)에 따라 opt-in loopback에 20개 연산을 연결했다. 공개 버전 협상과 범위별 capabilities를 추가하고 CLI와 서버에서 1.2 결과를 요청과 대조한다. 합성 자료로 HTTP 제안, MCP 수락과 완료, CLI 영수증 재생, 쓰기 대기 중 권한 및 근거 변경과 재시작 후 재승인을 검증했다. 실제 모델 제품 검증과 P5-07은 대기한다.

[P5-06 개발 결과](../handoff/results/P5-06-cc10441.md) — 구현 `cc10441`에서 Python 3.12·3.13 각각 743개, Node 203개 및 양 CI가 통과했다. macOS 3.12 실행기 배정 실패는 해당 작업 재실행으로 해소했다. F01–F10 독립 검수 대기.

- [P5-06 독립 검수 FAIL](../handoff/reviews/P5-06-cc10441.md) — 정확 구현 SHA 양 CI 성공 및 별도 실제 SQLite/localhost HTTP/CLI/MCP 정상 인계·완료·동일 영수증 재생, 3개 버전/권한/근거 조회 통과. 실제 부정 응답 서버에서 Context 예산(8192 한도, 선언 1, 실제 10516 bytes), 다른 checkpoint ID, list_knowledge limit/cursor 위반을 CLI exit 0 및 MCP isError=false로 수용하는 3개 반례 확인. F06/F07 차단 결함, 공통 1.2 응답 검증 보완 후 재검수. 전체 locked 독립 재실행은 환경 제약으로 미수행. P5-07 미착수.

### P5-06 응답 검증 보완 F01–F03

[독립 검수 반례](../handoff/reviews/P5-06-cc10441.md)를 수정 전 실제 CLI·MCP에서 재현했다. 1.2 공통 응답 검사에서 P4 content_bytes로 사용량을 다시 계산하고, History를 요청한 체크포인트 최대 한 건으로 제한했다. 지식·인계 목록은 정렬, 중복, 요청 범위와 다음 페이지 커서를 함께 검증한다. 실제 서버의 이력 생략과 잘못된 결과 거절, CLI·MCP 부정 응답 회귀를 추가했다. 기존 producer, 1.0·1.1과 권한·저장 경계는 유지한다. 독립 재검수 대기.

[P5-06 보완 결과](../handoff/results/P5-06-85e7820.md) — `85e7820`에서 수정 전 세 반례 재현 후 거절 확인. 신규 70건 포함 Python 3.12·3.13 각 813개, Node 203개와 양 CI 통과. 독립 재검수 대기.

- [P5-06 최종 독립 재검수 PASS](../handoff/reviews/P5-06-85e7820.md) — 정확 보완 SHA 양 CI 성공. 기존 세 부정 응답의 CLI exit 5/INVALID_RESPONSE 및 MCP isError=true 직접 확인, Context 예산/History와 지식·인계 cursor 추가 경계 및 정상 실제 HTTP/CLI/MCP 인계·완료·영수증 재생 통과. 전체 locked suite 독립 재실행은 환경 제약으로 미수행. P5-07 참조 client/Context 연결 착수 가능, UI·실제 모델·원격 접근은 후속 단계.

### P5-07 작업 참조 클라이언트

[ADR-0030](adr/0030-task-client.md) · [가격표 검토 예제](phase5-client.md). 기존 1.2 loopback과 P4 비교·선택 저장·Window를 이용해 명시적 선택과 계획 확인, 변경 승인, 최신 임대 검증, 인계와 응답 유실 복구를 구현했다. 원문 영속화 없이 불확정 명령을 영수증부터 조회한다. 두 프로필의 합성 자료 시험에서 정상 완료와 지연·만료·철회·충돌 시 중단을 확인했다. 실제 모델·외부 실행과 P5-08은 미착수다.

[P5-07 개발 결과](../handoff/results/P5-07-36d4c06.md) — `36d4c06`에서 신규 31건 포함 Python 3.12·3.13 각각 844개, Node 203개 및 양 CI 통과. macOS 실행기 배정 실패는 동일 SHA 실패 작업 재실행으로 해소했다. G01–G10 독립 검수 대기.

- [P5-07 독립 검수 FAIL (F01 한정)](../handoff/reviews/P5-07-36d4c06.md) — 정확 구현 SHA 양 CI 성공, 독립 실제 SQLite/localhost 두 프로필 인계·완료, 응답 유실 receipt-first와 동일 bytes 재시도, 299/300초·최소 선택 복원·예산 및 늦은 read 차단 성공. receipt 확정 후 후속 관찰 중 선택 전환에서 manual_check=False, 기존 receipt 소실 및 동일 의도 새 키 checkpoint 재생성 위험의 실제 반례 확인. G05/G06 보완 및 재검수 필요. 전체 locked suite 독립 재실행 미수행(개발/정확 CI 대조). CURRENT에 F01 등록, P5-08 미착수.

### P5-07 F01 완료 전달 경고 보완

[독립 검수 반례](../handoff/reviews/P5-07-36d4c06.md)를 실제 SQLite·HTTP의 선점과 동일 판 체크포인트로 재현했다. 영수증 수신 뒤 후속 조회가 끝나기 전에 선택을 바꾸거나 조회가 실패·취소되면 본문과 별도로 수동 확인 경고를 보존한다. 원 명령 영수증을 수동 조회해 확인한 건만 해제한다. [ADR-0030](adr/0030-task-client.md)과 [호출 절차](phase5-client.md)를 갱신했다. 신규 회귀 21개 통과, 독립 재검수 대기.

[P5-07 F01 보완 결과](../handoff/results/P5-07-d224bfa.md) — `d224bfa`에서 Python 3.12·3.13 각 865개, Node 203개와 양 CI 통과. macOS 실행기 배정 실패는 동일 SHA 실패 작업 재실행으로 해소했다. 독립 재검수 대기.

- [P5-07 최종 독립 재검수 PASS](../handoff/reviews/P5-07-d224bfa.md) — 정확 보완 SHA 두 CI 성공. 실제 SQLite/localhost claim·checkpoint 24개 전달 경합, 다중 경고와 정확 과거 receipt 수동 확인, 기존 두 프로필/복구/선택/예산 회귀 독립 통과. 전체 locked 독립 재실행 미수행(개발/CI 대조). F01 해소, P5-08 로컬 운영 UI 착수 가능.
- Phase 6 상세 설계 입력: [직접 녹음·파일/텍스트·외부 앱/에이전트 제출 연결](agent-observation-boundary.md#5-phase-6-상세-설계-입력--직접-수집과-외부-수집의-연결-2026-12-28-kst). 공통 Collector Port, 동의/선택 보존/원본·전사 계보, 수집 권한과 Knowledge 승인의 분리, 실제 지원/미지원 명시. 현재 P5 구현에 추가하지 않고 P6 승인 후 상세 설계; P7 원격 및 P8 고급 멀티모달 유지. 문서만 변경.

## P5-08 · 로컬 작업 운영 화면

[ADR-0031](adr/0031-task-operations.md) · [사용 절차](phase5-ui.md). USER 전용 작업·판·체크포인트·인계 조회와 관리자 전체 권한 검토를 추가했다. 실행은 기존 TaskClient와 TaskRecovery에 유지했다. 합성 2개 프로필 및 Chromium 검증을 추가했고 독립 검수를 기다린다.

[P5-08 개발 인계](../handoff/results/P5-08-a626053.md) — 구현 `a626053`에서 Python 3.12·3.13 각 869개, Node 203개와 두 원격 CI 통과. macOS 실행기 미배정 작업은 동일 SHA에서 재실행했다. 독립 검수 대기.

- [P5-08 독립 검수 FAIL (F01/F02)](../handoff/reviews/P5-08-a626053.md) — 정확 구현 SHA 양 CI 성공, 별도 실제 SQLite/HTTP USER 조회·권한 CAS·두 프로필 인계·손상 은닉 정상. 원본 JS/DOM harness에서 부정 projection 5건 수용(F01), 실제 register/전체 6 task 권한 제거 후 연결 해제 경고 소실 및 잘못된 성공 응답 수용(F02). 실제 독립 Chromium은 바이너리 부재로 미수행, 전체 locked suite도 미수행(개발/CI 대조). I02/I03/I06/I07 보완 및 재검수 필요, CURRENT 유지, P5-09 미착수.

### P5-08 독립 검수 F01/F02 보완

[두 반례](../handoff/reviews/P5-08-a626053.md)에 따라 작업 목록·상세 표시 전 응답 전체와 인계 연결을 검사한다. 관리 변경은 대상과 전체 권한을 별도 최신 조회로 대조하고 전달 유실 시 건별 확인 경고를 유지한다. [운영 절차](phase5-ui.md)와 [ADR-0031](adr/0031-task-operations.md)을 갱신했다. 합성 Chromium 재현과 회귀를 추가했다. 독립 재검수 전이며 P5-09는 착수하지 않았다.

[P5-08 F01/F02 보완 결과](../handoff/results/P5-08-04eb126.md) — 구현 `04eb126`에서 Python 3.12·3.13 각 870개, Node 203개, Chromium과 양 CI 통과. macOS 데스크톱 실행기 미배정은 동일 SHA 재실행으로 해소했다. 독립 재검수 대기.

- [P5-08 최종 독립 재검수 PASS](../handoff/reviews/P5-08-04eb126.md) — 정확 SHA 양 CI success; 실제 SQLite/localhost 두 프로필 및 권한 CAS, 5종 정상 projection/기존 5개·추가 6개 부정 projection, 실제 register·6권한 제거 응답 지연과 해제 경고/재전송 차단, 허위 성공 거절 및 건별 관리 확인 독립 통과. Chromium 및 전체 locked 독립 재실행은 환경 제약으로 미수행(정확 SHA CI와 개발 기록 대조). P5-09 실제 모델 두 제품 PoC 및 ChatGPT 지원 경로 실측 착수 가능; 합성 전송만으로 H11 PASS 금지, 사용자 동의 없는 비용/로그인/원격 공개 금지. P5-10 및 P6 대기.

## P5-09 · 실제 제품 인계 실증 BLOCKED

[합성 Git 검증기와 수동 재현 가이드](phase5-product-proof.md)를 추가했다. 독립 프로필 두 개와 TaskClient를 이용해 커밋·근거·인계 및 영수증 기록을 로컬에서 대조했다. Codex CLI 로그인 상태만 확인했고 Claude Code 미설치와 외부 전달·제품 사용 동의 미확보로 실제 제품 호출을 보류했다. ChatGPT 직접 연결과 실제 수동 응답도 미실측이다. H11/H12와 P5-10은 대기한다.

[P5-09 중간 인계](../handoff/results/P5-09-bcce2c8.md) — 검증 도구 `bcce2c8`에서 Python 두 버전 각 875개, Node 203개와 양 CI 통과. 합성 작업의 7개 영수증과 감사·Outbox 일치를 확인했다. 실제 제품 실행 증거와 ChatGPT 응답이 없어 **BLOCKED** 유지.

- [P5-09 독립 검수 BLOCKED](../handoff/reviews/P5-09-bcce2c8.md) — 정확 SHA 양 CI 및 합성 Git 독립 검증 성공(2/5 테스트와 commit/diff/blob/stdout digest 일치, 부정 10건 거절). 실제 두 제품 호출/H11 및 ChatGPT 응답/H12 없음. 독립 전체 pytest 미실행(환경 제약). 사용자 동의·인증된 두 제품 확보 및 실제 관측 기록 필요. P5-09 유지; P5-10 착수 금지.

- [Phase 5 내부 Exit 사전 검수](../handoff/reviews/P5-09-bcce2c8-internal-precheck.md) — H01–H10 기존 검수/정확 SHA CI 대조 및 실제 SQLite/HTTP/CLI/MCP, claim/accept 경쟁, 조기 완료/근거 오류, 응답 유실·경고 복구, UI projection 회귀 독립 재실행에서 신규 차단 결함 미발견. 일부 전체 suite/Chromium/restore 자체 재실행 미수행. 공식 P5-10 미착수, H11/H12 실제 제품 검증 대기로 P5-09 BLOCKED 유지.

- P5-09 제품 실증 재개 시도 (2026-12-28 KST): 사용자가 합성 자료의 실제 제품 호출과 기존 구독 사용량 사용을 승인했다. API 과금/추가 결제는 금지다. 현재 연결된 실행기에서 Codex CLI의 ChatGPT 인증을 확인하고 별도 빈 합성 작업공간에서 읽기 전용·일회성 호출을 한 번 시도했으나 초기화 단계에서 read-only filesystem 오류(exit 1, 모델 이벤트/응답 0)가 발생했다. Claude Code 실행 파일 또한 확인되지 않았다. 합성 Git/Agent 1.2/Manual Package 회귀 6개는 재실행 통과했지만 실제 모델 A/B 및 ChatGPT bridge는 미실측이다. 사용자 PC 등 실제 두 제품이 실행되는 환경에서 기존 [실행 절차](phase5-product-proof.md)를 진행해야 한다. CURRENT/P5-10 및 runtime은 변경하지 않는다. P5-09 BLOCKED 유지.

- P5-09 Windows 재개 점검 (2026-12-28 UTC) — Codex CLI 0.180.0-alpha.5.1 ChatGPT 로그인과 Claude Code 2.1.358 claude.ai Pro 인증 확인. WSL에는 Docker 전용 배포판만 있고 Docker Desktop이 Windows Hypervisor 부재를 보고해 [실증 절차](phase5-product-proof.md)의 POSIX 실행 환경을 확보하지 못했다. Windows Python 3.12.10에서 고정 합성 입력으로 p5_probe.seed/verify만 실행해 A 2건, B 누적 5건 통과. 새 Task 점유 전 중단해 모델 호출, 인계, 완료, ChatGPT 수동 중계는 미실행이다. 별도 과금 없이 사용 가능한 구독 범위 확인 및 POSIX 환경 확보 후 재개 필요. H11/H12 BLOCKED, 독립 검수 대기. P5-10 미착수.

## P5-09 · 실제 제품 중계 실행 및 독립 검수 대기

2026-12-28 UTC · [재현 조건](phase5-product-proof.md) · [합성 근거](phase5-product-proof-20261228.json). 임시 Ubuntu WSL 1에서 별도 프로필과 loopback TaskClient를 사용했다. Windows의 기존 구독으로 Codex와 Claude Code를 각각 호출했다. A 일반 2건, B 경계 포함 누적 5건을 별도 Git 검증기로 재확인했다. 원본 4판/fence 1 → 수락 후 5판/fence 2 → 완료 7판, 두 Event/Version 및 영수증·감사·Outbox 7건 일치. 이전 A의 lease 조회·범위 외 조회·stale 쓰기 거절 확인. 사용자가 중계한 ChatGPT 응답은 4개 필드 일치, 화면과 모델은 독립 미관측이다. Ruff, 지정 회귀 6건과 대화형 실증 1건 통과. 제품이 직접 Git/TaskClient를 실행하지 않았으며 직접 MCP는 미측정이다. 전체 회귀와 CI 상태는 별도 인계 결과에 기록한다. H11/H12 판정은 독립 검수에 맡기며 CURRENT 및 P5-10은 유지한다.

- [P5-09 최종 독립 재검수 PASS](../handoff/reviews/P5-09-7261402.md) — 사용자 중계 범위. 실제 두 구독 CLI 실행 관측 및 ChatGPT 수동 중계 결과, 동일 Task의 상태/근거와 7 receipt 기록 확인. 독립 Git/oracle 재실행으로 commit·테스트 2/5·blob/diff/stdout/report 및 prompt/bridge hash 일치, 정확 실증 SHA 양 CI 성공. 외부 제품 실행 자체는 운영자 관측, 직접 MCP/자동 동기화 및 실증 DB 독립 재조회 미입증. P5-10 최종 종료 검수 착수 가능, Phase 6 자동 착수 금지.

## P5-10 Phase 5 종료 검증 (독립 판정 대기)

[종료 검증 문서](phase5-exit.md)에 P5-00~09 최종 PASS와 H01~H12 근거, 실제 제품 증거 수준, 운영 재현·복구·지원 제한 및 블로그용 정제 도식을 통합했다. 기존 운영 통합 테스트에서 동일 TaskClient/CLI/MCP 및 7개 receipt/audit/outbox 연결까지 검증을 확장했다. 실제 관측 JSON의 두 제품 Git/oracle 및 prompt/report/bridge digest 재계산 일치. 모델 재호출 및 Runtime/migration/lock 변경 없음. 전체 로컬/최종 CI 결과는 별도 결과 문서에 기록한다. Chromium 로컬 다운로드 403 및 바이너리 부재; 최종 원격 architecture 필수. CURRENT 유지, 독립 PASS 전 Phase 5 종료 및 다음 Phase/배포/블로그 미착수.

- [P5-10 독립 종료 검수 BLOCKED](../handoff/reviews/P5-10-a9e341e.md) — 정확 `a9e341e`의 Runtime 불변/통합 테스트/이전 독립 실증 및 architecture 로그(Chromium 14 pass, wheel/캡처 성공) 대조. 두 원격 CI 첫 실행 macOS 3개 취소로 failure; 동일 SHA 실패 작업 재실행 요청 완료, queued. K04 미충족으로 공식 Exit PASS 보류, CURRENT 유지. 블로그 제출/P6/main 미착수. 현재 검수에서 전체 suite 및 제품 별도 재실행 없음.

- P5-10 CI 재검수: 동일 SHA 첫 재실행에서도 같은 macOS 3개 취소, 10개 성공/3개 release skip. 취소 job step 없음 및 로그 404로 원인 미확정. 두 workflow 두 번째 실패 작업 재실행 요청 성공(queued). K04 BLOCKED 유지, 반복 취소 시 runner/cancellation 원인 점검 우선. Runtime과 CURRENT 변경 없음.

- P5-10 두 번째 CI 재실행: 정확 a9e341e Python/Architecture 7/7 success. Legacy macOS desktop 성공, macOS server만 취소(5 success/1 cancelled/3 release skip). 남은 server 단일 job 재실행 요청 성공, queued. K04 BLOCKED 유지, Phase 5 종료/블로그/P6 보류.

## Phase 5 공식 종료 — PASS (2026-12-29 KST)

[최종 독립 검수](../handoff/reviews/P5-10-a9e341e.md) 및 [종료 검증](phase5-exit.md): 정확 a9e341e의 python-v2/legacy ci 모두 completed/success, 13 필수 job 성공, release 관련 3 skip. 마지막 macOS server 203 pass/0 fail 확인; 기존 취소를 예외 없이 해소. H01–H12 및 K01–K08 완료(로컬 Runtime/사용자 중계 실증 한정). 직접 제품 MCP/무인 인계/원격/Restore Epoch 미입증. 검수는 이전 독립 실행과 이번 CI/기록 대조이며 전체 suite 및 모델 재실행은 하지 않았다. 블로그 제출 및 Phase 6 상세 설계/구현, main 배포는 사용자 승인 대기.

## Phase 6 설계 및 Phase 5 블로그 인계 (2026-12-29 KST)

사용자 요청에 따라 [Phase 5 블로그 인계 이슈 #16](https://github.com/zae-park/zae-park.github.io/issues/16) 등록(공개 근거 기반 v4, readiness ready, Figure 명세 4개; 블로그 원고/배포는 별도 편집). [Phase 6 설계](phase6-design.md)는 기존 계획의 Collector/queue/retry/incremental/consolidation/drift/질문을 유지하며 직접 녹음 및 STT, 텍스트·파일, 이전 Agent의 사용자 제공 export/portable knowledge import, 외부 Agent 관찰을 공통 수집 경계로 연결한다. 원본/파생/후보/정본 분리, 명시 동의·권한·비용·보존·부분 실패, P7 원격/P8 멀티모달 경계 유지. P6-01은 기준 코드 대조 및 비실행 타입/contract·합성 검증만 착수 가능. 실제 provider export/STT/platform 지원, 구체 schema/migration은 단계별 검수에서 확정; P6 Runtime 미구현. Legacy CI는 정확 diff 기반 조건부 단계 gate 정책안, main 배포 전 전체 CI 필수 유지; workflow 자체 미변경.

## P6-01 · 수집과 Agent Import 내부 계약

[ADR-0032](adr/0032-collector-contract.md)에 기준 코드와 재사용 경계, 권한·생산자 식별, 영속화 검토안과 다음 검수 조건을 기록했다. backend/src/zaevis/ports 아래 collector.py, collector_job.py, transcription.py 및 backend/tests/test_collector_contract.py에서 비실행 타입과 합성 검증을 추가했다. 신규 계약 44개 통과. 실제 수집·파서·워커·STT·공개 API·DB·Legacy CI 정책 변경은 없다. 독립 검수 전 P6-02는 대기한다.

[P6-01 개발 인계](../handoff/results/P6-01-de9f57d.md) — `de9f57d`에서 Python 3.12·3.13 각 919개, Node 203개, Ruff·Pyright와 python-v2/Architecture 성공. Legacy ci는 macOS 서버 hosted runner 미배정으로 5회 취소되어 failure다. 해당 테스트 미실행, 정책 면제 없음. 동일 SHA CI 재확인과 독립 검수 대기.

- [P6-01 독립 검수 FAIL (F01/F02)](../handoff/reviews/P6-01-de9f57d.md) — 정확 SHA Python/Architecture 7/7 성공(원격 Ubuntu 각 909 pass/10 skip, Chromium 14 pass); Legacy macOS server 취소, step 없음/로그 404. 정확 코드 별도 Python/Pydantic 실행에서 동일 항목 collect→duplicate가 conflict이고 duplicate/no-op 완료 표현 불가(F01), 유효 승인 중 worker lease 만료 후 확정된 재개 경로 없음(F02). 전체 locked suite 독립 미실행(pytest 미설치), 개발/CI 기록 대조. Legacy 관련 변경 없음; 조건부 단계 CI 정책안의 이 diff 적용 권고, 미통과를 success로 표시하지 않고 main 전 전체 CI 유지. P6-01 보완 및 독립 재검수만 허용, P6-02 미착수.

### P6-01 F01/F02 보완

[ADR-0032](adr/0032-collector-contract.md)의 효과 비교와 명령 승인을 분리하고 기존 영수증 재사용, 명시 제외, 만료 임대 조정과 재획득을 내부 계약에 반영했다. 합성 계약 58건 통과. 실제 worker·영수증 조회·DB CAS는 미구현이다. 전체 회귀와 구현 SHA CI는 후속 인계에 기록하며 독립 재검수 전 P6-02는 대기한다.

[P6-01 F01/F02 개발 인계](../handoff/results/P6-01-12d9487.md) — 12d9487 로컬 Python 3.12·3.13 각 933개, Node 203개와 CI 범위 Ruff·Pyright 통과. 원격 Architecture 포함 6/7 성공. macOS Python 3.13 및 Legacy desktop이 재시도에서도 runner 미배정으로 취소되어 두 workflow failure. 정확 SHA 검증 및 독립 재검수 대기.

- [P6-01 독립 재검수 — 계약 보완 PASS / CI BLOCKED](../handoff/reviews/P6-01-12d9487.md) — 정확 12d9487의 독립 합성 207개 판정에서 F01/F02 해소. 원격 Python/Architecture 6/7 성공(Ubuntu 각 923 pass/10 skip, Chromium 14 pass); macOS Python 3.13 및 Legacy desktop 취소(steps 없음/logs 404). 두 취소 작업 단일 재실행 요청 후 queued 확인. Legacy는 이 diff에 한해 조건부 단계 gate 적용 승인, workflow/보호 및 최종 main 전체 CI 유지. 독립 locked 전체 suite 미실행. 필수 Python CI 성공 전 최종 PASS/P6-02 인계 금지.

- P6-01 CI 추가 확인: 양 취소 작업의 추가 재실행도 cancelled(steps 없음). Legacy package/release도 cancelled. 재실행 반복 중단, 필수 Python CI BLOCKED 유지. 코드 보완 추가 요청 없음.

## P6-02 상세 설계 사전 확정 — 구현 보류 (2026-12-30 KST)

[상세 설계 및 D01–D12](phase6-p6-02-design.md) (설계 commit b73a1dc, 기준 Runtime 12d9487). P6-01의 독립 계약 검수 결과를 반영해 내부 단일 항목 텍스트/TXT/Markdown 수집, RAM stage/USER 승인/별도 producer 및 최소 권한, v12 효과·영수증 원장, 관리 파일과 원자적 DB 기록/복구/backup 경계를 결정했다. 다항목 durable job은 P6-03, 외부 export parser는 P6-04, 음성은 P6-05 이후. 코드/SQL/API/worker 미변경, 설계 검토만 수행하고 테스트 실행 없음. 정확 P6-01 Python/Architecture CI 6/7, macOS 3.13 cancelled 유지, Legacy 5/6; 이미 반복 재실행하여 추가 요청 없음. CURRENT P6-01 BLOCKED 유지, 필수 CI 성공과 reviewer 인계 이후 P6-02 착수.


## CI 운영 개선 (2026-12-30 KST)

기존 P6-01 정확 SHA의 추가 취소 job annotations에서 `Canceling since a higher priority waiting request` (python-v2/legacy dev concurrency group)를 관측했다. 이후 문서 SHA 7617c92 Python macOS에서는 별도로 hosted runner 미배정 및 `Internal server error`도 관측했다. 전자는 dev SHA/event별 concurrency 분리로 예방하고, 후자는 GitHub 실행기 상황에 의존한다. 두 workflow의 `main`/PR 취소 정책, 전체 테스트 matrix, trigger, 권한, release 및 필수 gate 유지. 관련 기록은 한 커밋에 모으며 정확 SHA의 취소 job만 선별 재실행한다. 기존 구현 SHA의 실제 CI 성공으로만 차단 해제한다. [운영 규칙](../handoff/README.md#ci-operation-exact-sha).


## P6-01 최종 독립 재검수 PASS / P6-02 인계 (2026-12-30 KST)

[최종 검수](../handoff/reviews/P6-01-12d9487.md): 정확 구현 12d9487 Python/Architecture 필수 7/7 성공, 마지막 macOS Python 3.13 실제 로그 Ruff/Pyright 성공, 922 passed/11 skipped. 기존 독립 207개 판정과 결합해 C01–C10 PASS. 같은 SHA Legacy 5/6 및 기존 한정 예외 유지(취소를 성공 표시하지 않음), CI 운영 개선 bb03820은 Python 7/7 및 Legacy 6/6 성공, release 3 skip. 전체 suite 독립 재실행 없음. [P6-02 상세 설계 D01–D12](phase6-p6-02-design.md) 내부 단일 항목 수집 및 v12 구현 착수 가능; CURRENT 인계, P6-02 실제 구현은 미착수. P6-03/public/main 금지.

### P6-02 내부 단일 항목 수집

[ADR-0033](adr/0033-collector-apply.md)에 운영자 권한, RAM 승인과 내부 명령, SQLite v12 원장 및 파일·백업 장애 경계를 기록했다. 실제 임시 DB와 합성 입력으로 신규 63건 및 기존 계약 58건 통과. locked Ruff와 Pyright 통과. 실제 로그인·공개 API·UI, 다항목 worker와 자동 GC는 제공하지 않는다. 전체 회귀와 정확 SHA CI는 별도 결과에 기록한다. 독립 검수 전 P6-03 대기.

[P6-02 개발 결과](../handoff/results/P6-02-cde6f69.md) — 구현 cde6f69에서 로컬 Python 3.12·3.13 각 997개, Node 203개, Chromium 14개와 wheel·Ruff·Pyright 통과. 인계 시점 정확 SHA의 Python/Architecture와 Legacy 모두 첫 실행 queued. 중복 요청 없이 원격 검증 및 독립 검수 대기.

### 참고 구현 · 자동 수집 정제와 범위 필터 (2027-01-01, 이슈 #6·#7)

- 사용자 요청으로 별도 브랜치 `feat/capture-sanitize`(d2f8fd8)에 만들어 dev에 합쳤다. 별도 세션 구현이 참고할 **참고 구현**이며 P6 작업 순서(CURRENT)를 바꾸지 않는다. [설계 메모](capture-sanitize.md).
- `domain/sanitize.py`(비밀 마스킹·제어 문자 제거·크기 등급 자르기·`Sanitized` 봉인), `domain/capture_scope.py`와 `infrastructure/capture_scope.py`(`.zaevis.toml` marker, ignore, 링크 이탈, `capture.off`). 수집 경로·DB·migration·공개 계약에는 연결하지 않았다. P6-02 `collector_input.screen`(직접 입력은 거절)과 별개로, 자동 수집은 가리고 통과시킨다.
- 테스트: 신규 50개, 로컬 전체 백엔드 1,037 passed / 10 skipped(Linux, Python 3.13). Ruff·Pyright 0건. 브랜치 d2f8fd8의 python-v2 workflow_dispatch [53173650074](https://github.com/zae-park/zae-vis/actions/runs/53173650074) 성공(ubuntu·macos·windows × 3.12·3.13, architecture). 독립 검수는 받지 않았다.
- 다음: 이슈 #7 2번 묶음(세션 시작 자동 주입, A7·C5). 연결 단계의 남은 일은 설계 메모 끝에 적었다.
