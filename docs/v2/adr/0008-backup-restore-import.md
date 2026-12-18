# ADR-0008 — 정본 스냅샷, 격리 복구와 레거시 원본 보존

상태: 채택 (Phase 1, 2026-11-30).

## 스냅샷과 파일 공개

신뢰 가능한 로컬 운영자만 전체 DB를 백업하거나 복구한다. 원본 디렉터리는 `canonical.sqlite3` 및 관리 객체를 가진 v2 전용 경로다. 기존 legacy worklog와 분리하고 백업과 복구는 원본과 겹치지 않는 새 경로에 작성한다. 일반 에이전트 WRITE Grant, API 키, MCP capability는 이 운영 권한을 부여하지 않는다. 향후 외부 어댑터에는 전체 DB 스냅샷이나 운영 파일 경로를 제공하지 않는다.

SQLite Backup API로 staging에 정본 DB를 복사한다. Manifest v1은 snapshot의 DB·파일 크기와 SHA-256, ledger, 생성 UTC 시각과 ID, 참조 상태를 포함한다. 스냅샷 기준으로 관리 객체를 복사하고 checksum, schema, 무결성, FK와 정본 이력 연결을 검사한다. 목적지 디렉터리 이름은 배타적으로 확보하고 manifest를 마지막에 공개한다. 중단으로 manifest가 없는 디렉터리는 완료본으로 취급하지 않는다. Manifest의 SHA-256은 바이트 무결성 검사용이다. 별도 서명 또는 제작자 인증은 제공하지 않는다.

관리 참조 `managed:sha256:<hex>`는 `objects/<첫 두 자리>/<digest>`로만 해석한다. 임시 파일을 검증·동기화한 뒤 같은 파일시스템에서 hard link로 최종 이름을 배타적으로 공개한다. 같은 digest의 기존 객체는 다시 검증한다. 지원 POSIX 시스템은 디렉터리도 동기화한다. Windows에서는 파일 flush를 사용하며 로컬 ACL과 hard link 지원이 필요하다. 절대 경로, 상위 디렉터리 이탈, symlink·junction을 거절한다. POSIX 관리 파일과 Import 파일 읽기는 각 경로 구성 요소를 no-follow로 연다. 운영 디렉터리는 다른 로컬 writer가 임의로 바꿀 수 없도록 보호한다.

HTTP(S), 명시적 `file:` 및 기타 opaque 참조는 네트워크나 원본 경로를 열지 않는다. Manifest에는 상태 및 레코드 ID만 기록한다. 이런 DB는 `references_only`로 표시하며 관리 파일과 정본 메타데이터를 복구할 수 있다. 관리 파일이 누락되거나 손상된 백업은 공개하지 않으며 복구도 거절한다. 파일을 먼저 공개하고 DB에서 명령을 커밋하므로 남은 orphan은 즉시 삭제하지 않는다. 정리 도구는 미구현이다. 후속 정리는 쓰기·백업과 조율하는 유지보수 구간에서 유예기간 후 전체 참조를 재검사해야 한다.

## 격리 복구와 향후 운영 전환

복구는 검증한 파일을 새 디렉터리에 복사한다. 완료 표시가 있는 복구 디렉터리에서 CommandExecutor와 Outbox 런타임 초기화를 거절한다. 운영 경로 교체, 서버 재기동, 세션 복원은 제공하지 않는다. 복구본은 snapshot 시점의 revision, fence, lease, handoff, claim token, ACK, receipt를 보존한다. 미확인 이벤트는 다시 전달될 수 있고, ACK 상태도 snapshot 시점으로 돌아간다. 소비자는 유지된 Event ID로 중복을 제거해야 한다. snapshot 이후 확정됐으나 없는 receipt의 요청은 기존 중복 검사만으로 탐지할 수 없다.

향후 활성화 시 운영자 승인 후 기존 런타임과 writer를 정지하고, snapshot에 포함되지 않는 운영 설정에서 재사용되지 않는 Restore Epoch를 생성한다. 세션과 명령 ingress, 소유권·인계, Outbox claim을 Epoch에 바인딩하고 이전 세션·lease·offer·claim을 무효화한다. 물리적으로 보존한 이전 토큰으로 명령을 재개하지 않는다. 이후 receipt가 없는 요청은 외부 결과 및 별도 이력과 대조하거나 사용자 재승인을 거친다. Outbox Event ID는 변경하지 않으며 receipt 및 ACK 대조와 복구 전 세션 거절을 운영 전환 시험에 포함한다.

## 선택적 원본 Import

기존 Node Worklog가 읽는 디렉터리와 파일 유형을 기준으로 파일당 원본 Event와 Artifact Version을 연결한다. 운영자가 하나의 stable dataset UUID, read-only legacy root 및 허용 workspace를 구성한다. 다른 workspace에서 유효한 Import Grant만으로 이 원본을 읽을 수 없다. identity는 dataset·workspace·POSIX 상대 경로이며 대상 project와 digest는 승인된 계획에서 별도로 고정한다. 같은 identity의 다른 digest나 scope는 자동 교체하지 않는다. inbox에서 processed로 옮겨진 경로는 자동으로 동일 문서로 병합하지 않는다.

Dry Run은 선택된 파일의 digest와 대상 Scope에 Plan Hash를 부여한다. 사용자만 `IMPORT_LEGACY`와 대상 READ Grant로 승인할 수 있다. Apply는 모든 선택 파일을 사전 검사하고 실제 공개 시 digest를 다시 확인한다. 파일별 공통 Command 트랜잭션으로 Event·Artifact·provenance 및 이력을 커밋한다. 실패 전 파일의 receipt와 실패 경로·사유 코드를 반환한다. 승인 계획과 같은 요청 키로 재실행하면 완료 파일의 기존 결과를 반환한다. 다른 요청 키에도 파일 identity가 중복 생성을 막는다.

Log의 프로젝트 링크 및 `(src: …)`는 검토 보조 정보로만 취급한다. 모호한 항목은 Event/Artifact의 원본 상태로 보관하고 현재 Task, 승인된 Knowledge 또는 검증 완료 표시를 자동 생성하지 않는다. 파일의 실행 코드나 지시를 실행하지 않는다.
