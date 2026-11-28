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
