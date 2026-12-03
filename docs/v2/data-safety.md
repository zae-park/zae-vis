# 데이터 보호 및 전환 계획 v0.1

기존 코드 호환은 필수 아님. 기존 개인 worklog/원본의 안전은 필수. 공개 GitHub에는 합성 fixture만 기록한다.

## 전환
1. 기존 worklog 및 설정 경로를 읽기 전용으로 식별. 데이터 범위/용량/민감도 목록을 사용자에게 표시.
2. v2는 별도 data directory에 생성. 기존 자동 digest/collector가 v2 정본을 수정하지 못하도록 경계 분리.
3. 선택적 import dry run: sources, inbox, processed, log, projects, summaries를 원본/추출 기록/상태 후보로 매핑. 날짜별 파일은 artifact version과 source locator로 보존. 기존 로그의 '(src: ...)'는 검증된 참조로 자동 가정하지 않음.
4. import는 멱등 ID + hash 기반, 불명확한 프로젝트 매핑 및 과거 상태는 검토 대상. 기존 프로젝트 요약에서 현재 작업을 임의 생성하지 않는다.
5. DB/파일의 일관된 manifest 및 백업을 생성한 뒤 restore 검증. 실패하면 v2 import를 폐기/재시도; 기존 데이터 불변.
6. 실제 구버전 writer를 비활성화할 때 사용자 승인 및 rollback 경로 확보. 기존 파일 삭제는 별도 명시적 요청.

## 보안
- 신규 인터페이스는 기본 loopback 또는 인증된 transport; 기존 공유 토큰으로 외부 에이전트에 전체 데이터 제공 금지.
- ingest 전 secret masking 및 데이터 최소화, agent provider 외부 전송은 정책에 따름. source ref에는 원문 접근권한 적용.
- 범위/권한 변경 시 검색 및 캐시 무효화; 삭제 완료 상태는 실제 purge/backup 정책과 일치. 기존 백업에 남는 데이터는 보존기간 및 삭제 가능성 명시.
- 백업 파일과 artifact 암호화/권한은 운영 배치에서 검증. SQLite 트랜잭션만으로 파일 저장소까지 원자성이 확보되지 않으므로 staged artifact + checksum + orphan cleanup 사용.

## 검증
합성 fixture: duplicate event, malformed log, unknown source, same ID changed hash, stale state, disallowed secret, missing artifact, interrupted import, repeat import, restore corruption. 기대: 원본 불변, 실패 보고, no duplicate, unauthorized denied, checksum 검증, 복구 후 관계 보존. 실제 fixture 테스트는 아직 미실행.

## P1-04 원본과 파일의 커밋 경계

Event의 재처리 키는 `(workspace_id, source_instance, external_id)`이며 입력 scope가 기존과 같을 때만 replay로 처리한다. 같은 hash는 기존 Event를 반환하고 다른 hash는 충돌을 반환한다. 원본 교체는 새 식별자와 명시적 provenance로 표현한다. Artifact ID는 버전 간 동일하며, 각 버전은 독립 ID, SHA-256, media type, storage reference, 순서가 있는 출처 목록을 가진다. SourceRef의 observed hash는 locator로 관찰한 내용의 hash이며 대상 전체 파일의 digest와 다를 수 있다.

현재 SQLite 저장소는 메타데이터만 기록한다. 관리 파일 writer를 연결할 때에는 다음 순서를 적용한다.

1. v2 전용 디렉터리 안의 임시 파일에 기록한 뒤 SHA-256을 계산·검증한다. 공유 경로나 외부 URL을 관리 파일처럼 덮어쓰지 않는다.
2. 임시 파일을 flush하고 디스크에 동기화한 후, 같은 파일시스템의 content-addressed 최종 경로에 원자적으로 공개한다. 이미 존재하는 객체는 digest를 검증하고 재사용한다. DB에 기록하기 전에 최종 디렉터리 엔트리도 지원 플랫폼에서 동기화한다.
3. 최종 파일이 준비된 뒤 DB 트랜잭션에서 Event 또는 Artifact Version과 provenance를 커밋한다. 파일 단계 실패 시 DB를 기록하지 않고 writer가 만든 임시 파일만 정리한다.
4. DB 실패나 프로세스 중단으로 남은 최종 파일은 즉시 삭제하지 않는다. DB를 재조회해 replay나 다른 레코드가 참조하는지 확인한다. 정리 작업은 쓰기 작업과 조율하고 유예기간을 지난 미참조 객체만 삭제한다. 미확정 commit은 재시도 전에 DB에서 확인한다.
5. 스냅샷의 DB 참조와 파일 manifest를 함께 백업하고, 복구 시 파일 hash를 다시 확인한다. 변경 가능한 외부 URL은 참조 내역으로 관리하며 보존이 필요한 경우 별도 스냅샷을 만든다.

P1-08에서 파일 writer와 DB·파일 스냅샷을 구현했다. orphan 정리 도구는 후속 범위다.

### Event replay, correction, redaction, purge

- Replay는 동일한 식별자와 hash의 재수집이다. 첫 기록을 반환한다.
- Correction은 새 Event 또는 지식 revision에 정정 근거와 기존 기록 참조를 남긴다.
- Redaction은 접근 가능한 표현에서 민감 정보를 가리는 정책이다. 허가된 파생 표현과 원본의 접근 권한을 별도로 관리한다.
- Purge는 승인된 개인정보 삭제 절차로 처리한다. 원본, locator, 후보, revision, 파생 조회, 관리 파일과 백업의 참조 범위를 먼저 계산한다. 일반 쓰기 연결에는 불변성 예외를 제공하지 않는다. 향후 유지보수 경로에서 쓰기를 중지하고 보존 대상만 별도 v2 DB로 재구성한 뒤 참조와 무결성을 검증하고 전환할 수 있다. 보존 기간에 따라 제거 가능한 백업과 파일을 정리하고 미삭제 사본을 기록한다. 이 절차와 참조 전파 정책은 별도 설계 및 테스트가 필요하다.

## P1-08 로컬 운영과 지원 형식

백업은 v7 SQLite 정본과 snapshot이 참조하는 관리 객체를 staging에서 검증한다. `manifest.json`이 마지막으로 공개되며, 복구는 검증된 새 디렉터리만 만든다. 현재 코드가 등록한 v7 schema와 ledger를 요구한다. `references_only`는 외부·미확인 참조가 남아 있음을 뜻하며, 관리 파일 누락은 별도 오류다. 전체 DB에는 이력, 감사 및 전달 상태가 포함되므로 별도 보호된 로컬 디렉터리와 최소 권한 ACL을 사용한다. POSIX의 새 백업 및 복구 디렉터리는 소유자 전용으로 생성한다. 보관 기간과 폐기는 운영자 책임이다. 백업 암호화, 서명, 자동 업로드와 원격 저장은 제공하지 않는다. Purge 후 기존 백업 사본에 남을 수 있는 자료를 별도로 식별하고 보관 정책에 따라 폐기해야 한다.

Import는 기존 `server/src/worklog.ts`와 `kit/templates/worklog/README.md`의 구조를 사용한다.

| 경로 | 지원 |
|---|---|
| `sources/<name>/YYYY-MM-DD.md` | UTF-8 Markdown |
| `inbox/`, `processed/`의 `transcripts`, `claude-sessions` | UTF-8 Markdown 및 TXT |
| `inbox/audio`, `processed/audio` | WAV, MP3, M4A, FLAC, Ogg의 확장자와 최소 헤더 확인. 디코딩·전사는 후속 범위 |
| `log/YYYY-MM.md`, `summaries/YYYY-MM.md`, `projects/<slug>.md` | UTF-8 Markdown 원본. Log 날짜·링크 및 일부 src 표식 진단 |
| 템플릿·설정·인덱스·임의 외부 경로·실행 파일 | 가져오기 제외 |

텍스트 파일은 8 MiB, 오디오는 128 MiB까지 검사한다. 일부 자격 증명 패턴을 감지하면 해당 파일을 제외한다. 일반 개인정보 자동 식별이나 가림을 보장하지 않으므로 사용자가 대상 파일을 검토하고 선택한다. 날짜별 source 및 일부 transcript 표식의 존재를 확인하지만 Git commit 단축 hash와 복잡한 표식은 미해결로 보고한다. 손상된 Log 줄은 보고하며 사용자가 선택하면 파일 전체를 원본으로 보존할 수 있다. 운영자의 명시적인 대상 scope로 저장하고 과거 Project 링크의 의미 매핑은 보류한다. 명확한 텍스트 문서만 Dry Run에서 reference proposal 후보로 표시한다. 자동 Knowledge Proposal, Task 또는 Project 상태는 생성하지 않는다. Event 발생 시각을 원본에서 확정하지 못하므로 기록 시각을 사용하며 파일명과 원문은 보존한다.

[ADR-0008](adr/0008-backup-restore-import.md)에 실패 처리, orphan 보존, 격리 복구와 Restore Epoch의 후속 계약을 기록했다.

## P1-09 운영 등록 및 선택적 전달

운영 디렉터리 확인에는 운영 marker와 SQLite 등록 ID, v7 ledger를 함께 사용한다. 백업 및 복구 공개는 별도 role marker를 DB보다 먼저 기록한다. 조회 API에서 관리 파일의 로컬 경로와 Backup/Restore, Legacy 경로는 공개하지 않는다. 새 운영 등록과 v7 원본의 명시적 채택을 구분한다. 운영 복구 전환이나 기존 세션 무효화를 수행하지 않는다.

Manual Package는 별도 권한으로 선택한 관리 Event 및 Artifact Version을 전달하는 unsigned 형식이다. 사용자가 선택한 바이트에는 민감한 내용이 있을 수 있으므로 내보내기 전에 검토한다. Grant, 작업 소유권과 lease, 감사 및 전달 상태는 package에 포함하지 않는다. 쓰기 전 digest와 대상 scope 재검증 후 하나의 정본 명령에서 적용한다. Legacy Import는 전체 계획 키를 파일 실행 전에 따로 예약한다. 다른 프로젝트에 있는 충돌은 상충한 Project나 데이터를 공개하지 않고 표시한다. [ADR-0009](adr/0009-local-api-manual-package.md).

## P2-01 철회와 v8 전환

정정·철회는 출처 ID와 명시적 provenance의 미래 이용에 적용한다. 승인된 원본·Revision 기록, 파일, 기존 사본 및 백업은 보존한다. 선택된 원본이나 명시된 계보가 현재 무효인 경우 Package v1 export는 거절한다. 이미 생성된 Package나 밖으로 전달된 자료는 별도로 관리해야 한다.

등록된 v7 운영 DB는 서버를 멈추고 백업을 만든 후 로컬 `upgrade` 명령으로 v8을 적용한다. 등록 ID와 v1–v7 checksum은 보존한다. v7/v8 백업은 격리 디렉터리로 복구할 수 있다. 복구 폴더는 운영 업그레이드 대상으로 사용할 수 없다. [ADR-0011](adr/0011-evidence-current-validity.md)
