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

파일 writer, orphan 정리 도구, DB와 파일을 묶는 백업은 후속 작업이며 여기서는 구현하지 않는다.

### Event replay, correction, redaction, purge

- Replay는 동일한 식별자와 hash의 재수집이다. 첫 기록을 반환한다.
- Correction은 새 Event 또는 지식 revision에 정정 근거와 기존 기록 참조를 남긴다.
- Redaction은 접근 가능한 표현에서 민감 정보를 가리는 정책이다. 허가된 파생 표현과 원본의 접근 권한을 별도로 관리한다.
- Purge는 승인된 개인정보 삭제 절차로 처리한다. 원본, locator, 후보, revision, 파생 조회, 관리 파일과 백업의 참조 범위를 먼저 계산한다. 일반 쓰기 연결에는 불변성 예외를 제공하지 않는다. 향후 유지보수 경로에서 쓰기를 중지하고 보존 대상만 별도 v2 DB로 재구성한 뒤 참조와 무결성을 검증하고 전환할 수 있다. 보존 기간에 따라 제거 가능한 백업과 파일을 정리하고 미삭제 사본을 기록한다. 이 절차와 참조 전파 정책은 별도 설계 및 테스트가 필요하다.
